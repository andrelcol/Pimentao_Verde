#!/usr/bin/env python3
"""
P9U10PhysicalFeasibleSlotSweepDryRun — offline virtual slot/target sweep with physical gate proxies.

Does NOT change runtime behavior. Replays logged batches only.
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

DEFAULT_BATCHES = [
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213",
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_cap6_sanity_20260627_140351",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_escape_score_sanity_20260627_095558",
    (
        "/tmp/pv_debug/batch_runs/p9_presupport_u10_slot_escape_sanity_20260627_091600"
        "/arm_a_aligned_dx0_in8"
    ),
]

GOAL_X = 52.5
BALL_DECAY = 0.94
MARK_OK = 5.0
MIN_FORWARD_DX = 0.0
MAX_RECEIVER_CYCLE = 6
MAX_PASS_ANGLE_ABS = 110.0
MIN_CARRIER_OPP = 5.0
SCORE_GAP_CAP = 6.0
SLOT_REACH_M = 18.0
TARGET_MATCH_M = 6.0

FAMILY_A = [(dx, inn) for dx in (0, 1) for inn in (6, 8, 10)]
FAMILY_B = [(dx, inn) for dx in (1, 2, 3) for inn in (5, 6, 7, 8)]
FAMILY_C = [(dx, inn) for dx in (2, 3, 4) for inn in (4, 5, 6)]
FAMILY_D = [(3, inn) for inn in (9, 10, 11)]
FAMILY_E = [(dx, inn) for dx in (2, 3, 4, 5) for inn in (3, 4, 5)]

REF_DX0_IN8 = (0, 8)
REF_DX3_IN11 = (3, 11)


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
        return float(v["x"]), float(v["y"])
    return None


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def inward_y(p9y: float, delta: float) -> float:
    if p9y < -0.5:
        return min(p9y + delta, -0.5)
    if p9y > 0.5:
        return max(p9y - delta, 0.5)
    return p9y


def estimate_inward(p9y: float, sloty: float) -> float:
    if abs(p9y) < 0.5:
        return 0.0
    return max(0.0, abs(p9y) - abs(sloty))


def compute_u10_slot(p9: tuple[float, float], dx: float, inward: float) -> tuple[float, float]:
    x = p9[0] + dx
    y = inward_y(p9[1], inward)
    if abs(y) > 18.0:
        y = inward_y(p9[1], inward + 3.0)
    if abs(y) > 17.0:
        y = 14.0 if p9[1] > 0.0 else -14.0
    x = max(-52.0, min(52.0, x))
    y = max(-33.0, min(33.0, y))
    return (x, y)


def ball_speed_for_pass(distance: float) -> float:
    d = 0.0
    v = 1.3
    while d < distance and v < 3.5:
        v /= BALL_DECAY
        d += v
    return min(v, 3.0)


def ball_toward_steps(
    ball: tuple[float, float], target: tuple[float, float], speed: float, steps: int = 3
) -> list[bool]:
    bx, by = ball
    tx, ty = target
    dx, dy = tx - bx, ty - by
    norm = math.hypot(dx, dy)
    if norm < 1e-6:
        return [False] * steps
    ux, uy = dx / norm, dy / norm
    pos = [bx, by]
    v = speed
    out: list[bool] = []
    for _ in range(steps):
        prev = math.hypot(tx - pos[0], ty - pos[1])
        step = min(v, prev)
        pos[0] += ux * step
        pos[1] += uy * step
        v *= BALL_DECAY
        out.append(math.hypot(tx - pos[0], ty - pos[1]) < prev - 0.05)
    return out


def pass_angle_abs(ball: tuple[float, float], target: tuple[float, float]) -> float:
    return abs(math.degrees(math.atan2(target[1] - ball[1], target[0] - ball[0])))


def pass_target_proxy(
    slot: tuple[float, float],
    u10: tuple[float, float] | None,
    gen_target: tuple[float, float] | None,
) -> tuple[float, float]:
    if u10 and gen_target:
        return (slot[0] + gen_target[0] - u10[0], slot[1] + gen_target[1] - u10[1])
    return slot


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def slot_family(dx: float, inward: float, family_f: set[tuple[float, float]]) -> str:
    key = (dx, inward)
    if key in family_f:
        return "F"
    if key in FAMILY_A:
        return "A"
    if key in FAMILY_B:
        return "B"
    if key in FAMILY_C:
        return "C"
    if key in FAMILY_D:
        return "D"
    if key in FAMILY_E:
        return "E"
    return "other"


@dataclass
class EvalWindow:
    batch: str
    match: str
    cycle: int

    p9_pos: tuple[float, float]
    ball_pos: tuple[float, float]
    u10_pos: tuple[float, float] | None
    gen_target: tuple[float, float] | None

    has_generated: bool = False
    pass_safe: bool = False
    not_considered: bool = False
    score_gap: float | None = None
    ball_x_gap: float | None = None
    pass_score: float | None = None
    selected_score: float | None = None

    selected_action: str = ""
    selected_wing_dribble: bool = False
    presupport_active: bool = False
    isolation_context: bool = False

    u10_mark_dist: float = -1.0
    target_mark_dist: float = -1.0
    intercept_margin: int = -1
    receiver_cycle: int = -1
    carrier_opp_dist: float = -1.0
    nearest_opp_path: float = -1.0

    carrier_abs_y: float = 0.0
    p9_dist_to_goal: float = 0.0


@dataclass
class SlotEval:
    dx: float
    inward: float
    family: str

    generated_like: float = 0.0
    not_considered: bool = False
    strict_pass: bool = False
    safe_candidate: bool = False
    score_gap_est: float | None = None
    needs_cap_gt6: bool = False

    backward: bool = True
    pass_dx: float = 0.0
    pass_dy: float = 0.0
    pass_angle: float = 0.0
    ball_toward_1: bool = False
    ball_toward_2: bool = False
    ball_toward_3: bool = False
    one_step_feasible: bool = False
    receiver_cycle: int = -1
    carrier_pressure: bool = False
    target_marked: bool = False
    opponent_intercept: bool = False
    physical_gate_pass: bool = False

    target_lane: str = "unknown"
    left_wing: bool = False
    reduced_abs_y: bool = False
    moved_center: bool = False
    forward_x_ok: bool = False
    p9_congestion_risk: bool = False
    dist_p9_u10: float = -1.0

    discard_lateral_bad: bool = False


def wing_u10_from_audit(recv: dict) -> dict[str, Any]:
    out: dict[str, Any] = {
        "has_generated": bool(recv.get("has_generated_pass")),
        "gen_target": None,
        "safe": False,
        "strict": False,
        "target_mark": -1.0,
        "intercept_margin": -1,
        "receiver_cycle": -1,
        "nearest_opp_path": -1.0,
    }
    bg = recv.get("best_generated_pass")
    if isinstance(bg, dict):
        out["gen_target"] = vec_xy(bg.get("target"))
        out["safe"] = bool(bg.get("safe_with_noise") or bg.get("safe_with_noise_proxy"))
        out["strict"] = bool(bg.get("simple_pass_check_ok"))
        out["target_mark"] = float(bg.get("receiver_mark_dist") or -1)
        out["intercept_margin"] = int(bg.get("normalized_intercept_margin") or -1)
        out["nearest_opp_path"] = float(bg.get("nearest_opp_to_path") or -1)
        if bg.get("chain_score") is not None and out["receiver_cycle"] < 0:
            out["receiver_cycle"] = int(bg.get("normalized_intercept_margin") or -1)
    return out


def load_match_context(match_dir: str) -> dict[str, Any]:
    dec = load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
    support = load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))
    prog_path = os.path.join(match_dir, "progression_analysis.jsonl")
    prog_rows = load_jsonl(prog_path)

    by_type: dict[tuple[int, str], dict] = {}
    for r in dec:
        by_type[(int(r.get("cycle", -1)), r.get("type", ""))] = r

    chain_by: dict[int, dict] = {}
    for r in dec:
        if r.get("type") == "chain_action_candidates":
            chain_by[int(r["cycle"])] = r

    presupport_by: dict[int, dict] = {}
    for r in support:
        if r.get("type") == "p9_presupport_u10_state":
            presupport_by[int(r["cycle"])] = r

    snap_by: dict[int, dict] = {}
    for r in support:
        if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9:
            snap_by[int(r["cycle"])] = r

    prog_by: dict[int, dict] = {}
    for r in prog_rows:
        prog_by[int(r.get("cycle", -1))] = r

    return {
        "match": os.path.basename(match_dir),
        "by_type": by_type,
        "chain_by": chain_by,
        "presupport_by": presupport_by,
        "snap_by": snap_by,
        "prog_by": prog_by,
        "dec": dec,
    }


def carrier_opp_from_snap(snap: dict | None) -> float:
    if not snap:
        return -1.0
    for tm in snap.get("teammates") or []:
        if tm.get("unum") == 9:
            return float(tm.get("nearest_opponent_dist") or -1)
    return -1.0


def u10_pos_from_snap(snap: dict | None) -> tuple[float, float] | None:
    if not snap:
        return None
    for tm in snap.get("teammates") or []:
        if tm.get("unum") == 10:
            return vec_xy(tm.get("pos"))
    return None


def chain_u10_info(chain: dict | None) -> dict[str, Any]:
    out = {
        "pass_score": None,
        "selected_score": None,
        "selected_action": "",
        "wing_dribble": False,
        "not_considered": True,
        "in_top": False,
    }
    if not chain:
        return out
    out["selected_score"] = chain.get("selected_score")
    out["selected_action"] = str(chain.get("selected_action") or "")
    sa = out["selected_action"].lower()
    out["wing_dribble"] = "dribble" in sa and "wing" in sa
    for tc in chain.get("top_candidates") or []:
        if int(tc.get("receiver_unum") or 0) == 10 and "pass" in str(tc.get("action_type", "")).lower():
            out["in_top"] = True
            out["not_considered"] = False
            if out["pass_score"] is None:
                out["pass_score"] = tc.get("score")
    return out


def build_windows(batch_label: str, root: str) -> list[EvalWindow]:
    if not os.path.isdir(root):
        return []

    windows: dict[tuple[str, int], EvalWindow] = {}

    for match_dir in sorted(glob.glob(os.path.join(root, "match_*"))):
        ctx = load_match_context(match_dir)
        match = ctx["match"]

        for r in ctx["dec"]:
            t = r.get("type")
            cyc = int(r.get("cycle", -1))
            key = (match, cyc)

            if t == "wing_support_pass_target_audit":
                dgoal = float(r.get("carrier_dist_to_goal") or 0)
                if not (35.0 < dgoal <= 60.0):
                    continue
                if str(r.get("lane", "")) != "wing":
                    continue
                p9 = vec_xy(r.get("carrier_pos"))
                if not p9:
                    continue
                snap = ctx["snap_by"].get(cyc)
                u10 = u10_pos_from_snap(snap)
                ball = vec_xy((snap or {}).get("ball_pos")) or p9

                for recv in r.get("receivers") or []:
                    if int(recv.get("unum") or 0) != 10:
                        continue
                    wu = wing_u10_from_audit(recv)
                    chain = ctx["chain_by"].get(cyc)
                    ci = chain_u10_info(chain)
                    score_row = ctx["by_type"].get((cyc, "p9_to_u10_escape_chain_score_audit"))
                    pref = ctx["by_type"].get((cyc, "p9_u10_wing_escape_preference_audit"))
                    ps = ctx["presupport_by"].get(cyc, {})

                    gen_tgt = wu["gen_target"]
                    gap = None
                    ball_x_gap = None
                    pass_score = ci["pass_score"]
                    sel_score = ci["selected_score"]
                    if score_row:
                        if score_row.get("score_gap") is not None:
                            gap = float(score_row["score_gap"])
                        if score_row.get("ball_x_gap") is not None:
                            ball_x_gap = float(score_row["ball_x_gap"])
                        if score_row.get("pass_score") is not None:
                            pass_score = float(score_row["pass_score"])
                        if score_row.get("selected_score") is not None:
                            sel_score = float(score_row["selected_score"])
                        if score_row.get("pass_not_considered"):
                            ci["not_considered"] = True

                    if gap is None and pass_score is not None and sel_score is not None:
                        gap = float(sel_score) - float(pass_score)

                    w = EvalWindow(
                        batch=batch_label,
                        match=match,
                        cycle=cyc,
                        p9_pos=p9,
                        ball_pos=ball,
                        u10_pos=u10,
                        gen_target=gen_tgt,
                        has_generated=wu["has_generated"],
                        pass_safe=wu["safe"],
                        not_considered=ci["not_considered"],
                        score_gap=gap,
                        ball_x_gap=ball_x_gap,
                        pass_score=float(pass_score) if pass_score is not None else None,
                        selected_score=float(sel_score) if sel_score is not None else None,
                        selected_action=ci["selected_action"],
                        selected_wing_dribble=ci["wing_dribble"],
                        presupport_active=bool(ps.get("active")),
                        isolation_context=bool(ps.get("isolation_context") or ps.get("wing_trap")),
                        u10_mark_dist=float(recv.get("mark_dist") or wu["target_mark"]),
                        target_mark_dist=float(wu["target_mark"]),
                        intercept_margin=int(wu["intercept_margin"]),
                        receiver_cycle=int(wu["receiver_cycle"]),
                        carrier_opp_dist=carrier_opp_from_snap(snap),
                        nearest_opp_path=float(wu["nearest_opp_path"]),
                        carrier_abs_y=float(r.get("carrier_abs_y") or abs(p9[1])),
                        p9_dist_to_goal=dgoal,
                    )
                    if pref:
                        w.presupport_active = w.presupport_active or bool(pref.get("presupport_active"))
                    windows[key] = w
                    break

            elif t == "p9_to_u10_escape_chain_score_audit":
                dgoal = float(r.get("p9_dist_to_goal") or r.get("carrier_dist_to_goal") or 0)
                if not (35.0 < dgoal <= 60.0):
                    continue
                if not r.get("p9_wing", True):
                    lane = str(r.get("p9_lane") or "")
                    if lane and lane != "wing":
                        continue
                p9 = vec_xy(r.get("p9_pos"))
                if not p9:
                    continue
                snap = ctx["snap_by"].get(cyc)
                u10 = vec_xy(r.get("u10_pos")) or u10_pos_from_snap(snap)
                ball = vec_xy(r.get("ball_pos")) or vec_xy((snap or {}).get("ball_pos")) or p9
                gen_tgt = vec_xy(r.get("pass_target_pos") or r.get("target_pos"))
                chain = ctx["chain_by"].get(cyc)
                ci = chain_u10_info(chain)
                ps = ctx["presupport_by"].get(cyc, {})

                gap = r.get("score_gap")
                if gap is not None:
                    gap = float(gap)
                elif r.get("selected_score") is not None and r.get("pass_score") is not None:
                    gap = float(r["selected_score"]) - float(r["pass_score"])

                w = EvalWindow(
                    batch=batch_label,
                    match=match,
                    cycle=cyc,
                    p9_pos=p9,
                    ball_pos=ball,
                    u10_pos=u10,
                    gen_target=gen_tgt,
                    has_generated=bool(r.get("pass_generated") or r.get("has_generated_pass")),
                    pass_safe=bool(r.get("pass_safe")),
                    not_considered=bool(r.get("pass_not_considered") or ci["not_considered"]),
                    score_gap=gap,
                    ball_x_gap=float(r["ball_x_gap"]) if r.get("ball_x_gap") is not None else None,
                    pass_score=float(r["pass_score"]) if r.get("pass_score") is not None else None,
                    selected_score=float(r["selected_score"]) if r.get("selected_score") is not None else None,
                    selected_action=ci["selected_action"],
                    selected_wing_dribble=ci["wing_dribble"],
                    presupport_active=bool(ps.get("active")),
                    isolation_context=bool(ps.get("isolation_context") or ps.get("wing_trap")),
                    u10_mark_dist=float(r.get("u10_mark_dist") or -1),
                    target_mark_dist=float(r.get("target_mark_dist") or -1),
                    intercept_margin=int(r.get("normalized_intercept_margin") or -1),
                    receiver_cycle=int(r.get("receiver_cycle") or -1),
                    carrier_opp_dist=carrier_opp_from_snap(snap),
                    carrier_abs_y=abs(p9[1]),
                    p9_dist_to_goal=dgoal,
                )
                if key not in windows:
                    windows[key] = w

    # Prefer wing-dribble / presupport / generated contexts but keep all wing windows
    out = list(windows.values())
    return out


def build_family_f(windows: list[EvalWindow]) -> set[tuple[float, float]]:
    slots: Counter[tuple[float, float]] = Counter()
    for w in windows:
        if not w.has_generated or not w.gen_target or not w.u10_pos:
            continue
        tgt = pass_target_proxy(
            compute_u10_slot(w.p9_pos, w.u10_pos[0] - w.p9_pos[0], estimate_inward(w.p9_pos[1], w.u10_pos[1])),
            w.u10_pos,
            w.gen_target,
        )
        ball = w.ball_pos
        p9 = w.p9_pos
        pass_dx = tgt[0] - ball[0]
        if tgt[0] < ball[0] - 1e-6 or tgt[0] < p9[0] - 1e-6 or pass_dx < MIN_FORWARD_DX:
            continue
        toward = ball_toward_steps(ball, tgt, ball_speed_for_pass(dist(ball, tgt)))
        if not (toward[0] or (len(toward) > 1 and toward[1])):
            continue
        if not w.pass_safe:
            continue
        dx = round(w.u10_pos[0] - w.p9_pos[0])
        inward = round(estimate_inward(w.p9_pos[1], w.u10_pos[1]))
        slots[(float(dx), float(inward))] += 1
        # also cluster gen target offset as slot hint
        dx2 = round(w.gen_target[0] - w.p9_pos[0])
        inward2 = round(estimate_inward(w.p9_pos[1], w.gen_target[1]))
        slots[(float(dx2), float(inward2))] += 1

    return {s for s, c in slots.items() if c >= 1}


def generated_like_score(
    w: EvalWindow, slot: tuple[float, float], pass_target: tuple[float, float]
) -> float:
    if not w.has_generated:
        return 0.15 if w.presupport_active else 0.05
    score = 0.35
    if w.u10_pos:
        d_slot_u10 = dist(slot, w.u10_pos)
        if d_slot_u10 <= SLOT_REACH_M:
            score += 0.25 * (1.0 - min(d_slot_u10, SLOT_REACH_M) / SLOT_REACH_M)
    if w.gen_target:
        d_tgt = dist(pass_target, w.gen_target)
        if d_tgt <= TARGET_MATCH_M:
            score += 0.4 * (1.0 - d_tgt / TARGET_MATCH_M)
        elif d_tgt <= TARGET_MATCH_M * 2:
            score += 0.15
    if w.pass_safe:
        score = min(1.0, score + 0.1)
    return min(1.0, score)


def estimate_score_gap(w: EvalWindow, new_target: tuple[float, float]) -> float | None:
    if w.score_gap is None:
        return None
    base = w.score_gap
    if w.gen_target:
        x_shift = new_target[0] - w.gen_target[0]
        # forward target lowers gap (~field evaluator ball_x term)
        base = base - x_shift * 0.06
    elif w.ball_x_gap is not None:
        base = w.ball_x_gap - (GOAL_X - new_target[0]) * 0.0 + (w.ball_x_gap - (w.p9_pos[0] - new_target[0]) * 0.05)
    return base


def evaluate_slot(w: EvalWindow, dx: float, inward: float, family: str) -> SlotEval:
    slot = compute_u10_slot(w.p9_pos, dx, inward)
    pass_target = pass_target_proxy(slot, w.u10_pos, w.gen_target)
    ball = w.ball_pos
    p9 = w.p9_pos

    se = SlotEval(dx=dx, inward=inward, family=family)
    se.generated_like = generated_like_score(w, slot, pass_target)
    se.not_considered = w.not_considered

    se.pass_dx = pass_target[0] - ball[0]
    se.pass_dy = pass_target[1] - ball[1]
    se.pass_angle = pass_angle_abs(ball, pass_target)
    se.backward = (
        pass_target[0] < ball[0] - 1e-6
        or pass_target[0] < p9[0] - 1e-6
        or se.pass_dx < MIN_FORWARD_DX - 1e-6
    )
    lateral_bad = abs(se.pass_dy) > abs(se.pass_dx) + 1.0 and se.pass_dx < 1.5
    se.discard_lateral_bad = se.backward or lateral_bad

    pass_dist = dist(ball, pass_target)
    speed = ball_speed_for_pass(pass_dist)
    toward = ball_toward_steps(ball, pass_target, speed, 3)
    se.ball_toward_1 = toward[0] if toward else False
    se.ball_toward_2 = toward[1] if len(toward) > 1 else False
    se.ball_toward_3 = toward[2] if len(toward) > 2 else False

    se.one_step_feasible = pass_dist < 28.0 and se.pass_angle < 100.0 and not se.backward
    se.receiver_cycle = w.receiver_cycle if w.receiver_cycle >= 0 else w.intercept_margin
    se.carrier_pressure = w.carrier_opp_dist >= 0 and w.carrier_opp_dist < MIN_CARRIER_OPP
    se.target_marked = w.target_mark_dist >= 0 and w.target_mark_dist < MARK_OK
    se.opponent_intercept = w.nearest_opp_path >= 0 and w.nearest_opp_path < 3.0

    se.strict_pass = (
        not se.backward
        and se.pass_angle <= MAX_PASS_ANGLE_ABS
        and pass_dist < 32.0
        and not se.opponent_intercept
    )
    se.safe_candidate = se.strict_pass and not se.target_marked and (w.pass_safe or se.generated_like >= 0.55)

    se.score_gap_est = estimate_score_gap(w, pass_target)
    se.needs_cap_gt6 = se.score_gap_est is not None and se.score_gap_est > SCORE_GAP_CAP + 0.25

    ball_toward_ok = se.ball_toward_1 or se.ball_toward_2
    recv_ok = se.receiver_cycle < 0 or se.receiver_cycle <= MAX_RECEIVER_CYCLE
    se.physical_gate_pass = (
        not se.backward
        and ball_toward_ok
        and se.pass_angle <= MAX_PASS_ANGLE_ABS
        and not lateral_bad
        and recv_ok
        and not se.carrier_pressure
        and se.one_step_feasible
    )

    se.target_lane = lane_from_y(pass_target[1])
    se.left_wing = lane_from_y(pass_target[1]) != "wing" or abs(pass_target[1]) < abs(p9[1]) - 0.5
    se.reduced_abs_y = abs(pass_target[1]) < abs(p9[1]) - 0.3
    se.moved_center = abs(pass_target[1]) < abs(p9[1]) - 2.0
    se.forward_x_ok = pass_target[0] >= p9[0] - 0.5
    se.dist_p9_u10 = dist(p9, slot)
    se.p9_congestion_risk = se.dist_p9_u10 < 6.0 and se.target_lane == "wing"

    return se


def combined_rank_score(agg: dict[str, Any]) -> float:
    return (
        2.5 * agg["physical_gate_pass_rate"]
        + 2.0 * agg["generated_like_mean"]
        + 1.5 * agg["safe_rate"]
        + 1.0 * agg["ball_toward_rate"]
        - 2.0 * agg["backward_rate"]
        - 0.5 * max(0.0, agg["score_gap_mean"] - SCORE_GAP_CAP)
        - 0.3 * agg["needs_cap_gt6_rate"]
    )


def aggregate_slot_evals(evals: list[SlotEval]) -> dict[str, Any]:
    n = len(evals)
    if not n:
        return {}
    gaps = [e.score_gap_est for e in evals if e.score_gap_est is not None]
    return {
        "n": n,
        "generated_like_mean": statistics.mean(e.generated_like for e in evals),
        "not_considered_rate": sum(e.not_considered for e in evals) / n,
        "strict_rate": sum(e.strict_pass for e in evals) / n,
        "safe_rate": sum(e.safe_candidate for e in evals) / n,
        "physical_gate_pass_rate": sum(e.physical_gate_pass for e in evals) / n,
        "backward_rate": sum(e.backward for e in evals) / n,
        "ball_toward_rate": sum(e.ball_toward_1 or e.ball_toward_2 for e in evals) / n,
        "receiver_cycle_mean": statistics.mean(
            [e.receiver_cycle for e in evals if e.receiver_cycle >= 0] or [0]
        ),
        "score_gap_mean": statistics.mean(gaps) if gaps else float("nan"),
        "needs_cap_gt6_rate": sum(e.needs_cap_gt6 for e in evals) / n,
        "left_wing_rate": sum(e.left_wing for e in evals) / n,
        "reduced_abs_y_rate": sum(e.reduced_abs_y for e in evals) / n,
        "lateral_bad_rate": sum(e.discard_lateral_bad for e in evals) / n,
        "combined": 0.0,
    }


def run_sweep(batches: list[str]) -> dict[str, Any]:
    all_windows: list[EvalWindow] = []
    batch_meta: list[dict[str, Any]] = []

    for path in batches:
        label = os.path.basename(path.rstrip("/"))
        if "/" in path.rstrip("/"):
            parent = os.path.basename(os.path.dirname(path.rstrip("/")))
            if parent.startswith("p9_"):
                label = f"{parent}/{label}"
        wins = build_windows(label, path)
        batch_meta.append(
            {
                "path": path,
                "label": label,
                "exists": os.path.isdir(path),
                "windows": len(wins),
                "generated": sum(1 for w in wins if w.has_generated),
                "safe": sum(1 for w in wins if w.pass_safe),
            }
        )
        all_windows.extend(wins)

    # dedupe windows by batch+match+cycle
    dedup: dict[tuple[str, str, int], EvalWindow] = {}
    for w in all_windows:
        dedup[(w.batch, w.match, w.cycle)] = w
    all_windows = list(dedup.values())

    family_f = build_family_f(all_windows)
    slot_keys: list[tuple[float, float, str]] = []
    seen: set[tuple[float, float]] = set()
    for fam_name, fam_slots in (
        ("A", FAMILY_A),
        ("B", FAMILY_B),
        ("C", FAMILY_C),
        ("D", FAMILY_D),
        ("E", FAMILY_E),
        ("F", sorted(family_f)),
    ):
        for dx, inward in fam_slots:
            key = (float(dx), float(inward))
            if key in seen:
                continue
            seen.add(key)
            slot_keys.append((key[0], key[1], fam_name if fam_name != "F" or key in family_f else "F"))

    per_slot: dict[tuple[float, float], list[SlotEval]] = defaultdict(list)
    per_family: dict[str, list[SlotEval]] = defaultdict(list)

    for w in all_windows:
        for dx, inward, fam in slot_keys:
            se = evaluate_slot(w, dx, inward, fam)
            key = (dx, inward)
            per_slot[key].append(se)
            per_family[fam].append(se)

    slot_agg: dict[tuple[float, float], dict[str, Any]] = {}
    for key, evs in per_slot.items():
        agg = aggregate_slot_evals(evs)
        agg["dx"], agg["inward"] = key
        agg["family"] = slot_family(key[0], key[1], family_f)
        agg["combined"] = combined_rank_score(agg)
        slot_agg[key] = agg

    family_agg: dict[str, dict[str, Any]] = {}
    for fam, evs in per_family.items():
        family_agg[fam] = aggregate_slot_evals(evs)
        if family_agg[fam]:
            family_agg[fam]["combined"] = combined_rank_score(family_agg[fam])

    ranked_phys = sorted(slot_agg.values(), key=lambda a: (-a["physical_gate_pass_rate"], -a["generated_like_mean"]))
    ranked_combo = sorted(slot_agg.values(), key=lambda a: -a["combined"])
    ranked_bad = sorted(slot_agg.values(), key=lambda a: (-a["lateral_bad_rate"], -a["backward_rate"]))

    ref0 = slot_agg.get(REF_DX0_IN8)
    ref3 = slot_agg.get(REF_DX3_IN11)

    best = ranked_combo[0] if ranked_combo else None
    sanity_candidates = [
        a
        for a in ranked_combo
        if a["physical_gate_pass_rate"] >= 0.20
        and a["backward_rate"] <= 0.35
        and (math.isnan(a["score_gap_mean"]) or a["score_gap_mean"] <= SCORE_GAP_CAP + 0.5)
        and a["lateral_bad_rate"] <= 0.55
    ]

    return {
        "batch_meta": batch_meta,
        "windows": all_windows,
        "family_f": family_f,
        "slot_agg": slot_agg,
        "family_agg": family_agg,
        "ranked_phys": ranked_phys,
        "ranked_combo": ranked_combo,
        "ranked_bad": ranked_bad,
        "ref0": ref0,
        "ref3": ref3,
        "sanity_candidates": sanity_candidates,
        "best": best,
    }


def print_report(result: dict[str, Any]) -> None:
    print("=" * 72)
    print("P9U10PhysicalFeasibleSlotSweepDryRun")
    print("=" * 72)

    print("\nA. Lotes analisados")
    for b in result["batch_meta"]:
        status = "OK" if b["exists"] else "MISSING"
        print(
            f"  [{status}] {b['label']}\n"
            f"       path: {b['path']}\n"
            f"       janelas: {b['windows']} | generated: {b['generated']} | safe: {b['safe']}"
        )

    windows = result["windows"]
    print(f"\nB. Janelas avaliadas (dedup): {len(windows)}")
    print(f"    com generated: {sum(1 for w in windows if w.has_generated)}")
    print(f"    safe: {sum(1 for w in windows if w.pass_safe)}")
    print(f"    wing dribble selected: {sum(1 for w in windows if w.selected_wing_dribble)}")
    print(f"    presupport/isolation: {sum(1 for w in windows if w.presupport_active or w.isolation_context)}")

    print("\nC. Resultado por família")
    for fam in ("A", "B", "C", "D", "E", "F"):
        agg = result["family_agg"].get(fam)
        if not agg:
            print(f"  {fam}: (sem slots)")
            continue
        sg = agg["score_gap_mean"]
        sg_s = f"{sg:.2f}" if not math.isnan(sg) else "n/a"
        print(
            f"  {fam}: n={agg['n']} | gen_like={agg['generated_like_mean']:.2f} | "
            f"strict={pct(int(agg['strict_rate']*agg['n']), agg['n'])} | "
            f"safe={pct(int(agg['safe_rate']*agg['n']), agg['n'])} | "
            f"phys_gate={pct(int(agg['physical_gate_pass_rate']*agg['n']), agg['n'])} | "
            f"backward={pct(int(agg['backward_rate']*agg['n']), agg['n'])} | "
            f"ball_toward={pct(int(agg['ball_toward_rate']*agg['n']), agg['n'])} | "
            f"recv_cycle={agg['receiver_cycle_mean']:.1f} | "
            f"score_gap={sg_s}"
        )

    def slot_line(a: dict[str, Any], i: int) -> str:
        sg = a["score_gap_mean"]
        sg_s = f"{sg:.2f}" if not math.isnan(sg) else "n/a"
        return (
            f"  {i:2d}. dx={a['dx']:+.0f} inward={a['inward']:.0f} fam={a['family']} | "
            f"phys={pct(int(a['physical_gate_pass_rate']*a['n']), a['n'])} | "
            f"gen={a['generated_like_mean']:.2f} | safe={pct(int(a['safe_rate']*a['n']), a['n'])} | "
            f"backward={pct(int(a['backward_rate']*a['n']), a['n'])} | "
            f"ball_toward={pct(int(a['ball_toward_rate']*a['n']), a['n'])} | "
            f"score_gap={sg_s} | combined={a['combined']:.2f}"
        )

    print("\nD. Top 10 slots por physical_gate_pass")
    for i, a in enumerate(result["ranked_phys"][:10], 1):
        print(slot_line(a, i))

    print("\nE. Top 10 slots por generated+physical combinado")
    for i, a in enumerate(result["ranked_combo"][:10], 1):
        print(slot_line(a, i))

    print("\nF. Top 10 slots descartados por backward/lateral ruim")
    for i, a in enumerate(result["ranked_bad"][:10], 1):
        print(
            f"  {i:2d}. dx={a['dx']:+.0f} inward={a['inward']:.0f} fam={a['family']} | "
            f"lateral_bad={pct(int(a['lateral_bad_rate']*a['n']), a['n'])} | "
            f"backward={pct(int(a['backward_rate']*a['n']), a['n'])} | "
            f"phys={pct(int(a['physical_gate_pass_rate']*a['n']), a['n'])}"
        )

    print("\nG. Comparação com dx=0/inward=8 (arm_a aligned)")
    ref0 = result["ref0"]
    if ref0:
        print(slot_line(ref0, 1))
    else:
        print("  (slot não avaliado)")

    print("\nH. Comparação com dx=+3/inward=11 (old forward)")
    ref3 = result["ref3"]
    if ref3:
        print(slot_line(ref3, 1))
    else:
        print("  (slot não avaliado)")

    print("\nI. Melhor candidato para novo sanity")
    cands = result["sanity_candidates"]
    if cands:
        c = cands[0]
        lane_hint = "half_space"
        if c["reduced_abs_y_rate"] > 0.5:
            lane_hint = "half_space/center"
        sg = c["score_gap_mean"]
        sg_s = f"{sg:.2f}" if not math.isnan(sg) else "n/a"
        print(
            f"  dx={c['dx']:+.0f}, inward={c['inward']:.0f} (fam {c['family']})\n"
            f"  lane esperada: {lane_hint}\n"
            f"  phys_gate={pct(int(c['physical_gate_pass_rate']*c['n']), c['n'])}, "
            f"backward={pct(int(c['backward_rate']*c['n']), c['n'])}, "
            f"gen_like={c['generated_like_mean']:.2f}, score_gap={sg_s}"
        )
        if ref0 and c["physical_gate_pass_rate"] > ref0["physical_gate_pass_rate"]:
            print("  Melhor que dx=0/in8 em physical_gate_pass e menos lateral/backward.")
    else:
        print("  Nenhum slot atinge critérios mínimos combinados.")

    print("\nJ. Recomendação se nenhum slot for bom")
    best = result["best"]
    good_enough = (
        best
        and best["physical_gate_pass_rate"] >= 0.25
        and best["backward_rate"] <= 0.30
        and (math.isnan(best["score_gap_mean"]) or best["score_gap_mean"] <= SCORE_GAP_CAP)
    )
    if not good_enough:
        print("  Pausar preferência p9→u10 (manter presupport/logs apenas).")
        print("  Não subir cap; não rodar A/B.")
        print("  Voltar foco para suporte alternativo (u8/u7) ou outra saída de wing trap.")
    else:
        print("  Há slot promissor — ver seção I; preferência permanece pausada até sanity físico.")

    print("\nK. Próximo passo recomendado")
    if cands and cands[0]["physical_gate_pass_rate"] >= 0.25:
        c = cands[0]
        print(
            f"  1) Sanity offline+runtime com slot dx={c['dx']:+.0f}/inward={c['inward']:.0f} "
            f"(sem preferência, só presupport)."
        )
        print("  2) Revalidar physical_gate_pass em batch pequeno antes de reativar flip.")
    elif not good_enough:
        print("  1) Pausar linha p9→u10 (preferência off).")
        print("  2) Investigar outro receptor (u8 central trailer) ou dribble cut-in.")
    else:
        print("  1) Ampliar lotes (cap6/escape_score ausentes nesta máquina).")
        print("  2) Reexecutar sweep; se persistir 0 phys_gate, pausar linha.")

    if result["family_f"]:
        print(f"\n  Família F empírica ({len(result['family_f'])} slots): {sorted(result['family_f'])[:12]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="P9U10 physical feasible slot sweep dry-run")
    parser.add_argument(
        "batches",
        nargs="*",
        default=DEFAULT_BATCHES,
        help="Batch directories (default: known sanity lots)",
    )
    args = parser.parse_args()
    result = run_sweep(args.batches)
    print_report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
