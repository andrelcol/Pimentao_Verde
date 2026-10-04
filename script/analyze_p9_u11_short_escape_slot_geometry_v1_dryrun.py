#!/usr/bin/env python3
"""
P9 u11 short escape — slot_geometry_v1 offline dry-run.

Reads logged u11 short escape events (no runtime changes, no matches).
Estimates which windows would benefit from expanded inward candidates + scored selection.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_unmark_sanity_20260629_135706"
)

# Mirrors setting defaults (pimentao_verde.json / p9_half_space_support.cpp)
BASE_DX = 3.0
BASE_INWARD = 8.0
MIN_P9_DIST = 7.0
MAX_P9_DIST = 18.0
MAX_SHIFT = 18.0
UNMARK_SHIFT_LIMIT = MAX_SHIFT + 4.0
HEAVY_MARK = 3.0
MARK_OK = 5.0
HOLD_CYCLES = 8
MAX_U11_SPEED = 1.05  # m/cycle rough jog
BALL_DECAY = 0.94
MAX_PASS_ANGLE = 110.0

CURRENT_CREATE_CANDS = [
    (3.0, 8.0, "base"),
    (3.0, 10.0, "inward_plus2"),
    (3.0, 6.0, "inward_minus2"),
    (5.0, 8.0, "dx_plus2"),
    (4.0, 8.0, "dx_plus1"),
    (0.0, 8.0, "dx_zero"),
]

CURRENT_UNMARK_CANDS = [
    (3.0, 8.0, "u_base"),
    (3.0, 10.0, "u_in10"),
    (3.0, 6.0, "u_in6"),
    (4.0, 8.0, "u_dx4_in8"),
    (2.0, 8.0, "u_dx2_in8"),
    (4.0, 6.0, "u_dx4_in6"),
    (2.0, 10.0, "u_dx2_in10"),
]

V1_INWARD_DELTAS = (6.0, 8.0, 10.0, 12.0)


def load_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def vec_xy(v: Any) -> tuple[float, float] | None:
    if isinstance(v, dict) and "x" in v and "y" in v:
        return (float(v["x"]), float(v["y"]))
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        return (float(v[0]), float(v[1]))
    return None


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def inward_y(p9y: float, delta: float) -> float:
    if p9y < -0.5:
        return min(p9y + delta, -0.5)
    if p9y > 0.5:
        return max(p9y - delta, 0.5)
    return p9y


def clamp_pos(x: float, y: float) -> tuple[float, float]:
    return (max(-52.0, min(52.0, x)), max(-33.0, min(33.0, y)))


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay >= 20.0:
        return "wing"
    if ay >= 12.0:
        return "half_space"
    if ay >= 4.0:
        return "center"
    return "central_lane"


def compute_slot(p9: tuple[float, float], dx: float, inward: float) -> tuple[float, float]:
    x = p9[0] + dx
    y = inward_y(p9[1], inward)
    if abs(y) >= abs(p9[1]) - 0.5:
        y = inward_y(p9[1], inward + 2.0)
    if abs(y) > 18.0:
        y = inward_y(p9[1], inward + 3.0)
    return clamp_pos(x, y)


def build_v1_unmark_candidates() -> list[tuple[float, float, str]]:
    out = list(CURRENT_UNMARK_CANDS)
    seen = {(dx, inn) for dx, inn, _ in out}
    for delta in V1_INWARD_DELTAS:
        inn = BASE_INWARD + delta
        for dx, tag in ((3.0, f"v1_in+{int(delta)}"), (4.0, f"v1_dx4_in+{int(delta)}"), (2.0, f"v1_dx2_in+{int(delta)}")):
            key = (dx, inn)
            if key not in seen:
                out.append((dx, inn, tag))
                seen.add(key)
    return out


def build_v1_create_candidates() -> list[tuple[float, float, str]]:
    out = list(CURRENT_CREATE_CANDS)
    seen = {(dx, inn) for dx, inn, _ in out}
    for delta in V1_INWARD_DELTAS:
        inn = BASE_INWARD + delta
        key = (3.0, inn)
        if key not in seen:
            out.append((3.0, inn, f"v1_in+{int(delta)}"))
            seen.add(key)
    return out


def pass_direction(pass_dx: float) -> str:
    if pass_dx < -0.5:
        return "backward"
    if pass_dx < 1.0:
        return "lateral"
    return "forward"


def ball_toward(ball: tuple[float, float], target: tuple[float, float], steps: int = 2) -> bool:
    bx, by = ball
    tx, ty = target
    dx, dy = tx - bx, ty - by
    norm = math.hypot(dx, dy)
    if norm < 1e-6:
        return False
    ux, uy = dx / norm, dy / norm
    px, py = bx, by
    v = 1.3
    for _ in range(steps):
        prev = math.hypot(tx - px, ty - py)
        step = min(v, prev)
        px += ux * step
        py += uy * step
        v *= BALL_DECAY
        if math.hypot(tx - px, ty - py) < prev - 0.05:
            return True
    return False


def mark_proxy_at_slot(
    slot: tuple[float, float],
    p9: tuple[float, float],
    observed_mark: float,
    ref_slot: tuple[float, float] | None,
) -> float:
    """Offline mark estimate: inward shift away from wing improves mark dist."""
    if observed_mark < 0:
        return -1.0
    if ref_slot is None:
        ref_slot = slot
    inward_gain = max(0.0, abs(p9[1]) - abs(slot[1]))
    lateral_shift = dist(slot, ref_slot)
    return observed_mark + 0.35 * inward_gain + 0.08 * lateral_shift


@dataclass
class EvalWindow:
    window_id: str
    source_type: str
    match: str
    cycle: int
    p9_pos: tuple[float, float]
    u11_pos: tuple[float, float]
    ball_pos: tuple[float, float]
    target_pos: tuple[float, float] | None
    target_base: tuple[float, float] | None
    observed_mark: float
    u11_mark: float
    release_reason: str = ""
    reject_reason: str = ""
    horizon: int = -1
    pass_generated: bool = False
    pass_safe: bool = False
    pass_selected: bool = False
    u11_in_pocket: bool = False
    handoff_window: bool = False
    chosen_index: int = -1
    candidate_count: int = 0
    cycles_to_reach: int = -1


@dataclass
class SlotScore:
    tag: str
    dx: float
    inward: float
    slot: tuple[float, float]
    valid: bool
    reject_reason: str
    mark_dist: float
    dist_p9: float
    shift: float
    pass_dx: float
    pass_dir: str
    lateral_bad: bool
    physical_gate: bool
    wing_trap: bool
    reach_cycles: float
    reachable: bool
    composite: float = 0.0
    chain_unmarked_proxy: bool = False


def slot_valid_unmark(
    slot: tuple[float, float],
    p9: tuple[float, float],
    u11: tuple[float, float],
    current_mark: float,
    mark_dist: float,
) -> tuple[bool, str]:
    if lane_from_y(slot[1]) != "half_space":
        return False, "not_half_space"
    d_p9 = dist(p9, slot)
    if d_p9 < MIN_P9_DIST or d_p9 > MAX_P9_DIST:
        return False, "p9_dist"
    if slot[0] < p9[0] - 0.5:
        return False, "backward_x"
    if abs(slot[1]) >= abs(p9[1]) - 0.5:
        return False, "same_wing"
    if dist(u11, slot) > UNMARK_SHIFT_LIMIT:
        return False, "shift_absurd"
    if dist(p9, slot) < 4.0:
        return False, "congestion"
    if mark_dist >= 0 and mark_dist < HEAVY_MARK:
        return False, "heavily_marked"
    if mark_dist <= current_mark + 0.05:
        return False, "not_better_mark"
    return True, ""


def slot_valid_create(
    slot: tuple[float, float],
    p9: tuple[float, float],
    u11: tuple[float, float],
    mark_dist: float,
) -> tuple[bool, str]:
    lane = lane_from_y(slot[1])
    if lane not in ("half_space", "center"):
        return False, "lane"
    d_p9 = dist(p9, slot)
    if d_p9 < MIN_P9_DIST or d_p9 > MAX_P9_DIST:
        return False, "p9_dist"
    if slot[0] < p9[0] - 0.5:
        return False, "backward_x"
    if dist(u11, slot) > MAX_SHIFT:
        return False, "shift"
    if mark_dist >= 0 and mark_dist < HEAVY_MARK:
        return False, "heavily_marked"
    return True, ""


def score_slot_v1(
    slot: tuple[float, float],
    p9: tuple[float, float],
    u11: tuple[float, float],
    ball: tuple[float, float],
    mark_dist: float,
) -> tuple[float, dict[str, float]]:
    d_p9 = dist(p9, slot)
    shift = dist(u11, slot)
    pass_dx = slot[0] - ball[0]
    pass_dy = slot[1] - ball[1]
    pdir = pass_direction(pass_dx)
    angle = abs(math.degrees(math.atan2(pass_dy, pass_dx))) if abs(pass_dx) + abs(pass_dy) > 1e-6 else 0.0
    lateral_bad = abs(pass_dy) > abs(pass_dx) + 1.0 and pass_dx < 1.5
    toward = ball_toward(ball, slot)
    reach_cycles = shift / MAX_U11_SPEED if MAX_U11_SPEED > 0 else 99.0
    wing_trap = abs(slot[1]) >= abs(p9[1]) - 1.5 and abs(p9[1]) > 15.0

    mark_score = min(1.0, mark_dist / 8.0) if mark_dist >= MARK_OK else max(0.0, mark_dist / MARK_OK) * 0.5
    pass_util = math.exp(-((d_p9 - 12.0) ** 2) / (2 * 4.0 ** 2))
    forward_bonus = 1.0 if pdir == "forward" else (-1.5 if pdir == "backward" else 0.2)
    lateral_pen = min(1.5, abs(pass_dy) / (abs(pass_dx) + 1.0)) if pass_dx < 1.5 else 0.0
    lane_clear = 1.0 if toward and angle <= MAX_PASS_ANGLE else 0.0
    wing_pen = 1.0 if wing_trap else 0.0
    reach_bonus = 1.0 if reach_cycles <= HOLD_CYCLES else max(0.0, 1.0 - (reach_cycles - HOLD_CYCLES) / 6.0)

    composite = (
        2.5 * mark_score
        + 1.5 * pass_util
        + 1.2 * forward_bonus
        + 1.0 * lane_clear
        + 0.8 * reach_bonus
        - 1.5 * lateral_pen
        - 1.0 * wing_pen
        - 2.0 * (1.0 if pdir == "backward" else 0.0)
    )
    parts = {
        "mark_score": mark_score,
        "pass_util": pass_util,
        "forward_bonus": forward_bonus,
        "lane_clear": lane_clear,
        "reach_bonus": reach_bonus,
        "lateral_pen": lateral_pen,
        "wing_pen": wing_pen,
    }
    return composite, parts


def evaluate_candidates(
    w: EvalWindow,
    candidates: list[tuple[float, float, str]],
    mode: str,
) -> list[SlotScore]:
    ref = w.target_pos or w.target_base
    obs = w.observed_mark if w.observed_mark >= 0 else w.u11_mark
    results: list[SlotScore] = []
    for dx, inward, tag in candidates:
        slot = compute_slot(w.p9_pos, dx, inward)
        mark = mark_proxy_at_slot(slot, w.p9_pos, obs, ref)
        valid, rej = (False, "")
        if mode == "unmark":
            valid, rej = slot_valid_unmark(slot, w.p9_pos, w.u11_pos, obs, mark)
        else:
            valid, rej = slot_valid_create(slot, w.p9_pos, w.u11_pos, mark)
        pass_dx = slot[0] - w.ball_pos[0]
        pdir = pass_direction(pass_dx)
        lateral_bad = abs(slot[1] - w.ball_pos[1]) > abs(pass_dx) + 1.0 and pass_dx < 1.5
        toward = ball_toward(w.ball_pos, slot)
        reach = dist(w.u11_pos, slot) / MAX_U11_SPEED
        phys = (
            pdir != "backward"
            and slot[0] >= w.p9_pos[0] - 0.5
            and toward
            and not lateral_bad
            and reach <= HOLD_CYCLES + 2
        )
        sc, _ = score_slot_v1(slot, w.p9_pos, w.u11_pos, w.ball_pos, mark)
        if not valid:
            sc = -999.0
        results.append(
            SlotScore(
                tag=tag,
                dx=dx,
                inward=inward,
                slot=slot,
                valid=valid,
                reject_reason=rej,
                mark_dist=mark,
                dist_p9=dist(w.p9_pos, slot),
                shift=dist(w.u11_pos, slot),
                pass_dx=pass_dx,
                pass_dir=pdir,
                lateral_bad=lateral_bad,
                physical_gate=phys,
                wing_trap=abs(slot[1]) >= abs(w.p9_pos[1]) - 1.5,
                reach_cycles=reach,
                reachable=reach <= HOLD_CYCLES,
                composite=sc,
                chain_unmarked_proxy=mark >= MARK_OK,
            )
        )
    return results


def pick_best(scores: list[SlotScore], current_only_mark: bool = False) -> SlotScore | None:
    pool = [s for s in scores if s.valid]
    if not pool:
        return None
    if current_only_mark:
        return max(pool, key=lambda s: s.mark_dist)
    return max(pool, key=lambda s: (s.composite, s.mark_dist))


def load_events(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            rows.extend(load_jsonl(f))
    return rows


def build_windows(rows: list[dict]) -> list[EvalWindow]:
    windows: list[EvalWindow] = []
    seen: set[tuple[str, int, str]] = set()

    def add(w: EvalWindow) -> None:
        key = (w.match, w.cycle, w.source_type)
        if key in seen:
            return
        seen.add(key)
        windows.append(w)

    by_match: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        path = r.get("_path", "")
        match = "unknown"
        for part in path.split(os.sep):
            if part.startswith("match_"):
                match = part
                break
        by_match[match].append(r)

    for match, match_rows in sorted(by_match.items()):
        for r in match_rows:
            t = r.get("type", "")
            p9 = vec_xy(r.get("p9_pos"))
            u11 = vec_xy(r.get("u11_pos"))
            ball = vec_xy(r.get("ball_pos")) or p9
            if not p9 or not u11 or not ball:
                continue
            target = vec_xy(r.get("target_pos") or r.get("target_final"))
            base = vec_xy(r.get("target_base"))
            obs_mark = float(r.get("target_mark_dist", r.get("base_mark_dist", -1)) or -1)
            u11_mark = float(r.get("u11_mark_dist", -1) or -1)

            if t == "p9_u11_short_escape_assignment_released" and r.get("release_reason") == "no_unmark_candidate":
                add(
                    EvalWindow(
                        window_id=f"{match}:{r['cycle']}:no_unmark",
                        source_type="no_unmark_candidate",
                        match=match,
                        cycle=int(r["cycle"]),
                        p9_pos=p9,
                        u11_pos=u11,
                        ball_pos=ball,
                        target_pos=target,
                        target_base=base,
                        observed_mark=obs_mark,
                        u11_mark=u11_mark,
                        release_reason="no_unmark_candidate",
                        handoff_window=bool(r.get("handoff_window_active")),
                        candidate_count=int(r.get("candidate_count") or 0),
                    )
                )

            if t == "p9_u11_short_escape_chain_followup":
                rej = str(r.get("reject_reason") or "")
                if rej == "receiver_marked" or (not r.get("pass_safe") and u11_mark >= 0 and u11_mark < MARK_OK):
                    add(
                        EvalWindow(
                            window_id=f"{match}:{r['cycle']}:chain_marked",
                            source_type="chain_receiver_marked",
                            match=match,
                            cycle=int(r["cycle"]),
                            p9_pos=p9,
                            u11_pos=u11,
                            ball_pos=ball,
                            target_pos=target,
                            target_base=base,
                            observed_mark=obs_mark if obs_mark >= 0 else u11_mark,
                            u11_mark=u11_mark,
                            reject_reason=rej,
                            horizon=int(r.get("horizon", -1)),
                            pass_generated=bool(r.get("pass_generated")),
                            pass_safe=bool(r.get("pass_safe")),
                            pass_selected=bool(r.get("pass_selected")),
                            u11_in_pocket=bool(r.get("u11_in_pocket")),
                            handoff_window=int(r.get("horizon", -1)) in (0, 1, 2, 3),
                        )
                    )

            if t == "p9_u11_short_escape_assignment_created" and r.get("mark_escape_retargeted"):
                add(
                    EvalWindow(
                        window_id=f"{match}:{r['cycle']}:retarget",
                        source_type="mark_escape_retargeted",
                        match=match,
                        cycle=int(r["cycle"]),
                        p9_pos=p9,
                        u11_pos=u11,
                        ball_pos=ball,
                        target_pos=target,
                        target_base=base,
                        observed_mark=float(r.get("base_mark_dist", obs_mark) or obs_mark),
                        u11_mark=u11_mark,
                        chosen_index=int(r.get("chosen_candidate_index", -1)),
                        candidate_count=int(r.get("candidate_count") or 0),
                    )
                )

            if t == "p9_u11_short_escape_assignment_created":
                if obs_mark >= 0 and obs_mark < MARK_OK:
                    add(
                        EvalWindow(
                            window_id=f"{match}:{r['cycle']}:create_marked",
                            source_type="assignment_created_low_mark",
                            match=match,
                            cycle=int(r["cycle"]),
                            p9_pos=p9,
                            u11_pos=u11,
                            ball_pos=ball,
                            target_pos=target,
                            target_base=base,
                            observed_mark=obs_mark,
                            u11_mark=u11_mark,
                        )
                    )

            if t == "p9_u11_short_escape_chain_followup":
                h = int(r.get("horizon", -1))
                if h == 3 and not r.get("u11_in_pocket") and r.get("handoff_extended"):
                    add(
                        EvalWindow(
                            window_id=f"{match}:{r['cycle']}:pocket_miss_p3",
                            source_type="pocket_miss_p9_plus_3",
                            match=match,
                            cycle=int(r["cycle"]),
                            p9_pos=p9,
                            u11_pos=u11,
                            ball_pos=ball,
                            target_pos=target,
                            target_base=base,
                            observed_mark=obs_mark,
                            u11_mark=u11_mark,
                            horizon=3,
                            handoff_window=True,
                        )
                    )

    return windows


def load_rows_with_paths(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                if "p9_u11_short_escape" in r.get("type", ""):
                    r = dict(r)
                    r["_path"] = f
                    rows.append(r)
    return rows


def analyze_batch(root: str) -> dict[str, Any]:
    rows = load_rows_with_paths(root)
    windows = build_windows(rows)
    v1_unmark = build_v1_unmark_candidates()
    v1_create = build_v1_create_candidates()

    by_source: dict[str, list[dict]] = defaultdict(list)
    improvement_ctr = Counter()
    v1_wins = Counter()
    current_valid = Counter()
    v1_valid = Counter()

    for w in windows:
        cur_scores = evaluate_candidates(w, CURRENT_UNMARK_CANDS, "unmark")
        v1_scores = evaluate_candidates(w, v1_unmark, "unmark")
        cur_best = pick_best(cur_scores, current_only_mark=True)
        v1_best_mark = pick_best(v1_scores, current_only_mark=True)
        v1_best_score = pick_best(v1_scores, current_only_mark=False)

        cur_ok = cur_best is not None and cur_best.chain_unmarked_proxy
        v1_ok = v1_best_score is not None and v1_best_score.chain_unmarked_proxy
        current_valid[w.source_type] += int(cur_best is not None)
        v1_valid[w.source_type] += int(v1_best_score is not None)

        rec: dict[str, Any] = {
            "window": w.window_id,
            "source": w.source_type,
            "cycle": w.cycle,
            "observed_mark": w.observed_mark,
            "u11_mark": w.u11_mark,
            "cur_valid": cur_best is not None,
            "v1_valid": v1_best_score is not None,
            "cur_mark": cur_best.mark_dist if cur_best else None,
            "v1_mark": v1_best_score.mark_dist if v1_best_score else None,
            "v1_tag": v1_best_score.tag if v1_best_score else None,
            "v1_inward": v1_best_score.inward if v1_best_score else None,
            "v1_composite": v1_best_score.composite if v1_best_score else None,
            "cur_chain_ok": cur_ok,
            "v1_chain_ok": v1_ok,
            "improved_mark": (
                v1_best_score is not None
                and cur_best is not None
                and v1_best_score.mark_dist > cur_best.mark_dist + 0.2
            ),
            "newly_valid": v1_best_score is not None and cur_best is None,
            "newly_chain_ok": v1_ok and not cur_ok,
        }
        by_source[w.source_type].append(rec)

        if rec["newly_valid"]:
            improvement_ctr["newly_valid"] += 1
            v1_wins["newly_valid"] += 1
        if rec["improved_mark"]:
            improvement_ctr["improved_mark"] += 1
        if rec["newly_chain_ok"]:
            improvement_ctr["newly_chain_ok"] += 1
            v1_wins["chain_unmarked"] += 1

    # Aggregate candidate tag wins on v1 windows
    tag_wins = Counter()
    inward_wins = Counter()
    for w in windows:
        v1_scores = evaluate_candidates(w, v1_unmark, "unmark")
        best = pick_best(v1_scores)
        if best:
            tag_wins[best.tag] += 1
            inward_wins[f"in={best.inward:.0f}"] += 1

    # Create-path dry-run on assignment_created_low_mark
    create_wins = Counter()
    create_improved = 0
    create_windows = [w for w in windows if w.source_type == "assignment_created_low_mark"]

    retarget_logged = Counter()
    mark_vs_score_diff = 0
    retarget_total = 0
    for r in rows:
        if not r.get("mark_escape_retargeted"):
            continue
        if r.get("type") not in (
            "p9_u11_short_escape_assignment_executed",
            "p9_u11_short_escape_assignment_reached",
        ):
            continue
        retarget_logged[r.get("chosen_candidate_index")] += 1
        p9 = vec_xy(r.get("p9_pos"))
        u11 = vec_xy(r.get("u11_pos"))
        ball = vec_xy(r.get("ball_pos")) or p9
        if not p9 or not u11 or not ball:
            continue
        w = EvalWindow(
            window_id="retarget",
            source_type="logged_retarget",
            match="",
            cycle=int(r["cycle"]),
            p9_pos=p9,
            u11_pos=u11,
            ball_pos=ball,
            target_pos=vec_xy(r.get("target_pos")),
            target_base=vec_xy(r.get("target_base")),
            observed_mark=float(r.get("base_mark_dist", -1) or -1),
            u11_mark=float(r.get("u11_mark_dist", -1) or -1),
            chosen_index=int(r.get("chosen_candidate_index", -1)),
        )
        scores = evaluate_candidates(w, CURRENT_UNMARK_CANDS, "unmark")
        mb = pick_best(scores, current_only_mark=True)
        sb = pick_best(scores, current_only_mark=False)
        retarget_total += 1
        if mb and sb and mb.tag != sb.tag:
            mark_vs_score_diff += 1

    for w in create_windows:
        cur = evaluate_candidates(w, CURRENT_CREATE_CANDS, "create")
        v1 = evaluate_candidates(w, v1_create, "create")
        cb = pick_best(cur, current_only_mark=True)
        vb = pick_best(v1, current_only_mark=False)
        if vb and (not cb or vb.mark_dist > cb.mark_dist + 0.2):
            create_improved += 1
            create_wins[vb.tag] += 1

    event_counts = Counter(r.get("type") for r in rows)
    release_counts = Counter(
        r.get("release_reason")
        for r in rows
        if r.get("type") == "p9_u11_short_escape_assignment_released"
    )

    return {
        "root": root,
        "event_counts": event_counts,
        "release_counts": release_counts,
        "windows": windows,
        "by_source": dict(by_source),
        "improvement_ctr": improvement_ctr,
        "v1_wins": v1_wins,
        "current_valid": dict(current_valid),
        "v1_valid": dict(v1_valid),
        "tag_wins": tag_wins,
        "inward_wins": inward_wins,
        "create_improved": create_improved,
        "create_wins": create_wins,
        "retarget_logged": dict(retarget_logged),
        "mark_vs_score_diff": mark_vs_score_diff,
        "retarget_total": retarget_total,
        "v1_unmark_count": len(v1_unmark),
        "v1_create_count": len(v1_create),
    }


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def print_report(result: dict[str, Any]) -> None:
    print("=" * 72)
    print("P9U11ShortEscapeSlotGeometryV1DryRun")
    print("=" * 72)

    print(f"\nBatch: {result['root']}")
    print(f"V1 unmark candidates: {result['v1_unmark_count']} (current {len(CURRENT_UNMARK_CANDS)})")
    print(f"V1 create candidates: {result['v1_create_count']} (current {len(CURRENT_CREATE_CANDS)})")

    print("\nA. Event inventory")
    for t, c in sorted(result["event_counts"].items()):
        print(f"  {t}: {c}")
    print(f"  releases: {dict(result['release_counts'])}")

    windows = result["windows"]
    src_ctr = Counter(w.source_type for w in windows)
    print(f"\nB. Improvement windows: {len(windows)}")
    for s, c in src_ctr.most_common():
        print(f"  {s}: {c}")

    print("\nC. Valid candidate rate by source (unmark path)")
    for src in sorted(src_ctr):
        n = src_ctr[src]
        cv = result["current_valid"].get(src, 0)
        vv = result["v1_valid"].get(src, 0)
        print(f"  {src}: current_valid={cv}/{n} ({pct(cv,n)}) | v1_valid={vv}/{n} ({pct(vv,n)})")

    imp = result["improvement_ctr"]
    n = len(windows) or 1
    print("\nD. Estimated improvement (offline proxy)")
    print(f"  newly_valid (v1 finds slot, current none): {imp.get('newly_valid', 0)}/{len(windows)} ({pct(imp.get('newly_valid',0), len(windows))})")
    print(f"  improved_mark (>0.2m vs current best): {imp.get('improved_mark', 0)}/{len(windows)}")
    print(f"  newly_chain_ok (mark≥5m proxy): {imp.get('newly_chain_ok', 0)}/{len(windows)} ({pct(imp.get('newly_chain_ok',0), len(windows))})")

    no_unmark = result["by_source"].get("no_unmark_candidate", [])
    if no_unmark:
        nv = sum(1 for r in no_unmark if r["newly_valid"])
        print(f"\n  no_unmark_candidate subset ({len(no_unmark)}): v1 newly_valid={nv} ({pct(nv, len(no_unmark))})")

    chain = result["by_source"].get("chain_receiver_marked", [])
    if chain:
        nco = sum(1 for r in chain if r["newly_chain_ok"])
        print(f"  chain_receiver_marked subset ({len(chain)}): newly_chain_ok={nco} ({pct(nco, len(chain))})")

    print("\nE. V1 best candidate tags (unmark windows)")
    for tag, c in result["tag_wins"].most_common(12):
        print(f"  {tag}: {c}")

    print("\nF. V1 inward distribution (best tag wins)")
    for inn, c in sorted(result["inward_wins"].items(), key=lambda x: -x[1])[:8]:
        print(f"  {inn}: {c}")

    print("\nG. Logged retarget picks (runtime)")
    idx_map = ["3/8", "3/10", "3/6", "4/8", "2/8", "4/6", "2/10"]
    for i, c in sorted((int(k), v) for k, v in result["retarget_logged"].items() if k is not None):
        label = idx_map[i] if 0 <= i < len(idx_map) else str(i)
        print(f"  index {i} ({label}): {c}")
    rt = result["retarget_total"] or 1
    print(
        f"  mark-only vs v1 composite would differ: "
        f"{result['mark_vs_score_diff']}/{result['retarget_total']} ({pct(result['mark_vs_score_diff'], rt)})"
    )

    print("\nH. Create-path (assignment_created_low_mark)")
    cw = len(result["by_source"].get("assignment_created_low_mark", []))
    print(f"  windows: {cw} | improved vs current create grid: {result['create_improved']}/{cw}")
    for tag, c in result["create_wins"].most_common(6):
        print(f"    {tag}: {c}")

    print("\nI. Hypotheses (offline)")
    deep_in = sum(result["inward_wins"].get(f"in={BASE_INWARD + d:.0f}", 0) for d in V1_INWARD_DELTAS)
    total_wins = sum(result["inward_wins"].values()) or 1
    print(f"  deep inward (+6..+12) wins {deep_in}/{total_wins} ({pct(deep_in, total_wins)}) of scored best picks")
    print("  mark-only selection (current) underweights pass forward / wing-trap vs v1 composite")

    print("\nJ. Missing log fields (for implementation validation)")
    missing = [
        "candidate_scores[] per retarget attempt",
        "candidate_reject_reason per grid cell",
        "nearest_opp_to_pass_path at slot",
        "u11_reach_cycle_estimate at assignment create",
        "opponent_positions snapshot at retarget",
        "chosen_by=mark|score flag",
    ]
    for m in missing:
        print(f"  - {m}")

    print("\nK. Acceptance criteria (next implementation)")
    criteria = [
        "no_unmark_candidate rate ↓ ≥30% vs unmark sanity baseline (51 events)",
        "releases target_marked remain 0",
        "reached ≥17 (maintain) with pocket@+3 ≥3",
        "chain receiver_marked rejections ↓ vs 66 (target −20%)",
        "generated/safe not regress >5pp vs 20.2%/8.5%",
        "selected natural ≥2 (maintain)",
        "zero preference/scoring flags active",
    ]
    for c in criteria:
        print(f"  - {c}")

    print("\nL. Risks")
    risks = [
        "mark proxy without opponent positions may overestimate inward benefit",
        "deep inward slots may pass p9_dist max (18m) on wide p9_y",
        "scored selection may pick passable-but-unreachable slots (need reach gate)",
        "wing-trap proxy weak — trap@+3 rose to 18 in prior sanity",
        "v1 dx variants × inward grid increases shift_absurd rejects",
    ]
    for r in risks:
        print(f"  - {r}")


def main() -> int:
    parser = argparse.ArgumentParser(description="P9 u11 slot geometry v1 dry-run")
    parser.add_argument("root", nargs="?", default=DEFAULT_BATCH)
    args = parser.parse_args()
    if not os.path.isdir(args.root):
        print(f"Batch not found: {args.root}", file=sys.stderr)
        return 1
    result = analyze_batch(args.root)
    print_report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
