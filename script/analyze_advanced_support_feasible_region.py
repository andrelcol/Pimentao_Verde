#!/usr/bin/env python3
"""Offline feasible-region analysis for Advanced Support NRS / V2.2.1 pocket search.

Reconstructs world state from RCG + support logs. Does NOT modify C++/JSON or run matches.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Constants matching C++ (bhv_offensive_move.cpp / setting defaults)
# ---------------------------------------------------------------------------
POCKET_MAX_ASSIGN_DIST = 8.0
MAX_RUNNER_CARRIER_DIST = 18.0
MIN_OPP_DIST = 3.0
SLOT_OCCUPIED_RADIUS = 3.0
HALF_SPACE_Y = 12.0
CENTER_Y = 0.0
POCKET_FORWARD_STEP = 2.0
POCKET_CENTER_BLEND = 0.5
FORWARD_OFFSET = 5.0
SMALL_FORWARD_MARGIN = 1.5
MAX_SAFE_X_CAP = 42.0
PITCH_HALF_LENGTH = 52.5
PITCH_HALF_WIDTH = 34.0
OFFSIDE_MARGIN = 1.0
EPS = 1.0e-6

V221_ANGLES = [0.0, 15.0, -15.0, 30.0, -30.0]
V221_RADIALS = [1.0, 0.85, 0.70]

Vec = Tuple[float, float]


def dist(a: Vec, b: Vec) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def attack_lane(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def is_central_or_hs(pos: Vec) -> bool:
    return attack_lane(pos[1]) in ("center", "half_space")


def slot_not_wing(pos: Vec) -> bool:
    return attack_lane(pos[1]) != "wing"


def inside_pitch(pos: Vec) -> bool:
    return abs(pos[0]) <= PITCH_HALF_LENGTH + EPS and abs(pos[1]) <= PITCH_HALF_WIDTH + EPS


def pocket_desired_y(carrier_y: float, ideal_slot: str) -> float:
    sgn = 1.0 if carrier_y >= 0.0 else -1.0
    if ideal_slot == "central_ahead":
        return CENTER_Y
    if ideal_slot == "opposite_half_space_ahead":
        return -sgn * HALF_SPACE_Y
    return sgn * HALF_SPACE_Y


def preserves_semantics(ideal_slot: str, carrier_y: float, pos: Vec) -> bool:
    lane = attack_lane(pos[1])
    sgn = 1.0 if carrier_y >= 0.0 else -1.0
    if ideal_slot == "central_ahead":
        return lane == "center"
    if ideal_slot == "opposite_half_space_ahead":
        return lane == "half_space" and pos[1] * sgn < -EPS
    return lane == "half_space" and pos[1] * sgn > EPS


def improves_support_lane(runner: Vec, pocket: Vec) -> bool:
    if not is_central_or_hs(pocket):
        return False
    if not is_central_or_hs(runner):
        return True
    rl, pl = attack_lane(runner[1]), attack_lane(pocket[1])
    if rl == "wing" and pl != "wing":
        return True
    return pl == "center" and rl != "center"


def reduces_abs_y(runner: Vec, pocket: Vec) -> bool:
    return abs(pocket[1]) + EPS < abs(runner[1])


def compute_primary_pocket(
    runner: Vec,
    carrier: Vec,
    ideal_slot: str,
    max_safe_x: float,
) -> Vec:
    cx, cy = carrier
    rx, ry = runner
    desired_y = pocket_desired_y(cy, ideal_slot)
    new_y = ry * (1.0 - POCKET_CENTER_BLEND) + desired_y * POCKET_CENTER_BLEND
    new_x = min(max(rx + POCKET_FORWARD_STEP, cx - 1.0), cx + FORWARD_OFFSET)
    new_x = clamp(new_x, rx, max_safe_x)
    return (new_x, new_y)


def compute_ideal_target(carrier: Vec, ideal_slot: str, max_safe_x: float) -> Vec:
    cx, cy = carrier
    sgn = 1.0 if cy >= 0.0 else -1.0
    margin, offset = SMALL_FORWARD_MARGIN, FORWARD_OFFSET
    if ideal_slot == "central_ahead":
        return (clamp(cx + 0.55 * offset, cx + margin, max_safe_x), CENTER_Y)
    if ideal_slot == "opposite_half_space_ahead":
        return (clamp(cx + 0.45 * offset, cx + margin, max_safe_x), -sgn * HALF_SPACE_Y)
    return (clamp(cx + 0.7 * offset, cx + margin, max_safe_x), sgn * HALF_SPACE_Y)


def rotate_scale(offset: Vec, angle_deg: float, radial: float) -> Vec:
    rad = angle_deg * math.pi / 180.0
    c, s = math.cos(rad), math.sin(rad)
    return (
        (offset[0] * c - offset[1] * s) * radial,
        (offset[0] * s + offset[1] * c) * radial,
    )


def gen_v221_candidates(runner: Vec, primary: Vec, max_safe_x: float, max_cands: int = 15) -> List[Dict[str, Any]]:
    offset = (primary[0] - runner[0], primary[1] - runner[1])
    out = []
    idx = 0
    for radial in V221_RADIALS:
        for angle in V221_ANGLES:
            if abs(radial - 1.0) < 1e-12 and abs(angle) < 1e-12:
                continue
            if len(out) >= max_cands:
                return out
            ox, oy = rotate_scale(offset, angle, radial)
            cand = (clamp(runner[0] + ox, runner[0], max_safe_x), runner[1] + oy)
            out.append({"index": idx, "angle_deg": angle, "radial": radial, "pos": cand})
            idx += 1
    return out


# ---------------------------------------------------------------------------
# World reconstruction from RCG
# ---------------------------------------------------------------------------
@dataclass
class WorldCycle:
    cycle: int
    ball: Optional[Vec] = None
    left: Dict[int, Vec] = field(default_factory=dict)  # server coords
    right: Dict[int, Vec] = field(default_factory=dict)

    def team_frame(self, our_side: str) -> Dict[str, Any]:
        """Map to team-attack +x frame (flip both axes if our_side==right)."""
        flip = our_side == "right"
        def tf(p: Vec) -> Vec:
            return (-p[0], -p[1]) if flip else p

        our = self.right if our_side == "right" else self.left
        their = self.left if our_side == "right" else self.right
        teammates = {u: tf(p) for u, p in our.items()}
        opponents = {u: tf(p) for u, p in their.items()}
        ball = tf(self.ball) if self.ball else None
        # offside line: second-largest opponent x (attacking +x)
        oxs = sorted((p[0] for p in opponents.values()), reverse=True)
        if len(oxs) >= 2:
            offside = oxs[1]
        elif oxs:
            offside = oxs[0]
        else:
            offside = 0.0
        max_safe_x = min(MAX_SAFE_X_CAP, offside - OFFSIDE_MARGIN)
        return {
            "ball": ball,
            "teammates": teammates,
            "opponents": opponents,
            "offside_line_x": offside,
            "max_safe_x": max_safe_x,
        }


_SHOW_RE = re.compile(
    r"\(\(([lr])\s+(\d+)\)\s+\S+\s+\S+\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)"
)
_BALL_RE = re.compile(r"\(\(b\)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)")
_SHOW_HEAD = re.compile(r"^\(show\s+(\d+)\s")


class RcgIndex:
    def __init__(self, path: Path):
        self.path = path
        self._by_cycle: Dict[int, int] = {}  # cycle -> file offset
        self._built = False

    def build(self) -> None:
        if self._built:
            return
        with open(self.path, "rb") as f:
            while True:
                pos = f.tell()
                line = f.readline()
                if not line:
                    break
                if not line.startswith(b"(show "):
                    continue
                m = re.match(br"\(show\s+(\d+)\s", line)
                if m:
                    self._by_cycle[int(m.group(1))] = pos
        self._built = True

    def get(self, cycle: int) -> Optional[WorldCycle]:
        self.build()
        off = self._by_cycle.get(cycle)
        if off is None:
            # nearest within ±2
            for d in range(1, 3):
                if cycle - d in self._by_cycle:
                    off = self._by_cycle[cycle - d]
                    cycle = cycle - d
                    break
                if cycle + d in self._by_cycle:
                    off = self._by_cycle[cycle + d]
                    cycle = cycle + d
                    break
        if off is None:
            return None
        with open(self.path, "rb") as f:
            f.seek(off)
            line = f.readline().decode("utf-8", errors="replace")
        wc = WorldCycle(cycle=cycle)
        bm = _BALL_RE.search(line)
        if bm:
            wc.ball = (float(bm.group(1)), float(bm.group(2)))
        for m in _SHOW_RE.finditer(line):
            side, unum, x, y = m.group(1), int(m.group(2)), float(m.group(3)), float(m.group(4))
            (wc.left if side == "l" else wc.right)[unum] = (x, y)
        return wc


# ---------------------------------------------------------------------------
# Validators (parity with C++)
# ---------------------------------------------------------------------------
def nearest_opponent(opponents: Dict[int, Vec], point: Vec) -> float:
    if not opponents:
        return 1.0e9
    return min(dist(point, p) for p in opponents.values())


def slot_occupied(teammates: Dict[int, Vec], self_unum: int, point: Vec) -> bool:
    for u, p in teammates.items():
        if u == self_unum:
            continue
        if dist(p, point) <= SLOT_OCCUPIED_RADIUS:
            return True
    return False


def target_onside(point: Vec, offside_line_x: float) -> bool:
    return point[0] <= offside_line_x - OFFSIDE_MARGIN + EPS


def validate_primary(
    point: Vec,
    runner: Vec,
    teammates: Dict[int, Vec],
    opponents: Dict[int, Vec],
    self_unum: int,
    offside_line_x: float,
) -> Tuple[Optional[str], List[str]]:
    """Primary pocket first_failure + all_violations."""
    all_v: List[str] = []
    d = dist(runner, point)
    red = reduces_abs_y(runner, point)
    imp = improves_support_lane(runner, point)

    if d > POCKET_MAX_ASSIGN_DIST + EPS:
        all_v.append("target_too_far")
    if not slot_not_wing(point):
        all_v.append("wing_lane")
    if not is_central_or_hs(point):
        all_v.append("not_center_or_half_space")
    if slot_occupied(teammates, self_unum, point):
        all_v.append("slot_occupied")
    opp = nearest_opponent(opponents, point)
    if opp < MIN_OPP_DIST:
        all_v.append("opponent_too_close")
    if not target_onside(point, offside_line_x):
        all_v.append("offside_risk")
    if not red and not imp:
        all_v.append("no_lane_improvement")

    # first failure order
    first = None
    if d > POCKET_MAX_ASSIGN_DIST + EPS:
        first = "target_too_far"
    elif not slot_not_wing(point):
        first = "wing_lane"
    elif not is_central_or_hs(point):
        first = "not_center_or_half_space"
    elif slot_occupied(teammates, self_unum, point):
        first = "slot_occupied"
    elif opp < MIN_OPP_DIST:
        first = "opponent_too_close"
    elif not target_onside(point, offside_line_x):
        first = "offside_risk"
    elif not red and not imp:
        first = "no_lane_improvement"
    return first, all_v


def validate_v221_alt(
    point: Vec,
    runner: Vec,
    carrier: Vec,
    ideal_slot: str,
    teammates: Dict[int, Vec],
    opponents: Dict[int, Vec],
    self_unum: int,
    offside_line_x: float,
) -> Tuple[Optional[str], List[str], float]:
    all_v: List[str] = []
    opp = nearest_opponent(opponents, point)
    red = reduces_abs_y(runner, point)
    imp = improves_support_lane(runner, point)

    if not inside_pitch(point):
        all_v.append("outside_pitch")
    rt = dist(runner, point)
    if rt > POCKET_MAX_ASSIGN_DIST + EPS:
        all_v.append("runner_target_too_far")
    if dist(runner, carrier) > MAX_RUNNER_CARRIER_DIST + EPS:
        all_v.append("runner_carrier_too_far")
    if not preserves_semantics(ideal_slot, carrier[1], point):
        all_v.append("slot_semantics_violation")
    if not slot_not_wing(point) or not is_central_or_hs(point):
        if "slot_semantics_violation" not in all_v:
            all_v.append("slot_semantics_violation")
    if slot_occupied(teammates, self_unum, point):
        all_v.append("teammate_congestion")
    if opp < MIN_OPP_DIST:
        all_v.append("opponent_too_close")
    if not target_onside(point, offside_line_x):
        all_v.append("offside_risk")
    if not red and not imp:
        all_v.append("other")

    first = None
    if not inside_pitch(point):
        first = "outside_pitch"
    elif rt > POCKET_MAX_ASSIGN_DIST + EPS:
        first = "runner_target_too_far"
    elif dist(runner, carrier) > MAX_RUNNER_CARRIER_DIST + EPS:
        first = "runner_carrier_too_far"
    elif not preserves_semantics(ideal_slot, carrier[1], point):
        first = "slot_semantics_violation"
    elif not slot_not_wing(point) or not is_central_or_hs(point):
        first = "slot_semantics_violation"
    elif slot_occupied(teammates, self_unum, point):
        first = "teammate_congestion"
    elif opp < MIN_OPP_DIST:
        first = "opponent_too_close"
    elif not target_onside(point, offside_line_x):
        first = "offside_risk"
    elif not red and not imp:
        first = "other"
    return first, all_v, opp


# ---------------------------------------------------------------------------
# Canonical states
# ---------------------------------------------------------------------------
@dataclass
class CanonicalState:
    key: str
    source: str  # acquire | ab_control | ab_experiment
    match_id: str
    match_dir: str
    side: str
    cycle: int
    self_unum: int
    carrier_unum: int
    ideal_slot: str
    runner: Vec
    carrier: Vec
    pocket_target: Optional[Vec]
    pocket_rejected_reason: Optional[str]
    pocket_search_attempted: bool
    search_candidates: List[Dict[str, Any]] = field(default_factory=list)
    ball: Optional[Vec] = None
    reconstructable: bool = False
    missing: List[str] = field(default_factory=list)


def find_match_dirs(root: Path) -> List[Path]:
    out = []
    for p in root.rglob("support_analysis.jsonl"):
        out.append(p.parent)
    return sorted(set(out))


def read_side(match_dir: Path) -> str:
    meta = match_dir / "match_meta.jsonl"
    if meta.is_file():
        for line in open(meta, encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") == "match_meta":
                return str(r.get("side") or "right")
    return "right"


def match_label(match_dir: Path) -> str:
    # .../pair_2/control/match_... or .../match_5/match_...
    parts = match_dir.parts
    for i, p in enumerate(parts):
        if p.startswith("pair_") and i + 1 < len(parts):
            return f"{p}/{parts[i+1]}"
        if re.match(r"match_\d+$", p):
            return p
    return match_dir.name


def classify_source(match_dir: Path, archive_kind: str) -> str:
    s = str(match_dir)
    if archive_kind == "acquire":
        return "acquire"
    if "/control/" in s or s.endswith("/control") or "/control/" in s + "/":
        return "ab_control"
    if "experiment" in s:
        return "ab_experiment"
    # pair_smoke etc.
    if "control" in s:
        return "ab_control"
    if "experiment" in s:
        return "ab_experiment"
    return "ab_other"


def extract_states(archive_root: Path, archive_kind: str) -> List[CanonicalState]:
    states: Dict[str, CanonicalState] = {}
    for md in find_match_dirs(archive_root):
        side = read_side(md)
        mid = match_label(md)
        src = classify_source(md, archive_kind)
        path = md / "support_analysis.jsonl"
        if not path.is_file():
            continue
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") != "advanced_offensive_support":
                continue
            search = bool(r.get("pocket_search_attempted"))
            nrs = r.get("skip_reason") == "no_reachable_slot"
            ideal_far = r.get("ideal_slot_rejected_reason") == "target_too_far"
            pocket_att = bool(r.get("pocket_attempted"))
            if not (nrs or search):
                continue
            if nrs and not (ideal_far and pocket_att):
                # still include if search attempted
                if not search:
                    continue
            pp = r.get("player_pos") or {}
            cp = r.get("carrier_pos") or {}
            if not isinstance(pp.get("x"), (int, float)) or not isinstance(cp.get("x"), (int, float)):
                continue
            runner = (float(pp["x"]), float(pp["y"]))
            carrier = (float(cp["x"]), float(cp["y"]))
            ideal = r.get("ideal_slot") or r.get("pocket_origin_slot") or "same_side_half_space_ahead"
            pt = r.get("pocket_target")
            pocket = None
            if isinstance(pt, dict) and isinstance(pt.get("x"), (int, float)):
                pocket = (float(pt["x"]), float(pt["y"]))
            key = f"{mid}|{r.get('player_unum')}|{r.get('cycle')}|{ideal}"
            st = CanonicalState(
                key=key,
                source=src,
                match_id=mid,
                match_dir=str(md),
                side=side,
                cycle=int(r["cycle"]),
                self_unum=int(r["player_unum"]),
                carrier_unum=int(r.get("carrier_unum") or 0),
                ideal_slot=str(ideal),
                runner=runner,
                carrier=carrier,
                pocket_target=pocket,
                pocket_rejected_reason=r.get("pocket_rejected_reason"),
                pocket_search_attempted=search,
                search_candidates=list(r.get("pocket_search_candidates") or []),
            )
            # prefer keeping search-richer duplicate
            prev = states.get(key)
            if prev is None or (search and not prev.pocket_search_attempted):
                states[key] = st
    return list(states.values())


# ---------------------------------------------------------------------------
# Grid search
# ---------------------------------------------------------------------------
def search_region_bounds(runner: Vec, carrier: Vec, ideal: Vec, max_safe_x: float) -> Tuple[float, float, float, float]:
    xs = [runner[0], carrier[0], ideal[0], max_safe_x]
    ys = [runner[1], carrier[1], ideal[1], pocket_desired_y(carrier[1], "same_side_half_space_ahead")]
    pad = POCKET_MAX_ASSIGN_DIST + 1.0
    x0 = max(-PITCH_HALF_LENGTH, min(xs) - pad)
    x1 = min(PITCH_HALF_LENGTH, max(xs) + pad, max_safe_x + 0.5)
    # also within runner reach circle AABB
    x0 = max(x0, runner[0] - POCKET_MAX_ASSIGN_DIST - 0.5)
    x1 = min(x1, runner[0] + POCKET_MAX_ASSIGN_DIST + 0.5)
    y0 = max(-PITCH_HALF_WIDTH, min(ys) - pad)
    y1 = min(PITCH_HALF_WIDTH, max(ys) + pad)
    y0 = max(y0, runner[1] - POCKET_MAX_ASSIGN_DIST - 0.5)
    y1 = min(y1, runner[1] + POCKET_MAX_ASSIGN_DIST + 0.5)
    return x0, x1, y0, y1


def grid_search(
    runner: Vec,
    carrier: Vec,
    ideal_slot: str,
    ideal: Vec,
    teammates: Dict[int, Vec],
    opponents: Dict[int, Vec],
    self_unum: int,
    offside_line_x: float,
    max_safe_x: float,
    step: float = 0.5,
) -> Dict[str, Any]:
    x0, x1, y0, y1 = search_region_bounds(runner, carrier, ideal, max_safe_x)
    first_fail = Counter()
    all_fail = Counter()
    combo = Counter()
    valid_pts: List[Dict[str, Any]] = []
    n_tested = 0
    x = x0
    while x <= x1 + EPS:
        y = y0
        while y <= y1 + EPS:
            pt = (x, y)
            n_tested += 1
            first, all_v, opp = validate_v221_alt(
                pt, runner, carrier, ideal_slot, teammates, opponents, self_unum, offside_line_x
            )
            if first is None:
                valid_pts.append(
                    {
                        "pos": pt,
                        "dist_runner": dist(runner, pt),
                        "dist_ideal": dist(ideal, pt),
                        "dist_carrier": dist(carrier, pt),
                        "nearest_opp": opp,
                        "lane": attack_lane(pt[1]),
                    }
                )
            else:
                first_fail[first] += 1
                for v in all_v:
                    all_fail[v] += 1
                key = "+".join(sorted(all_v)) if all_v else first
                if len(all_v) >= 2:
                    combo[key] += 1
            y += step
        x += step

    area = len(valid_pts) * (step ** 2)
    best_ideal = min(valid_pts, key=lambda p: p["dist_ideal"]) if valid_pts else None
    best_runner = min(valid_pts, key=lambda p: p["dist_runner"]) if valid_pts else None
    primary = compute_primary_pocket(runner, carrier, ideal_slot, max_safe_x)
    best_primary = min(valid_pts, key=lambda p: dist(p["pos"], primary)) if valid_pts else None

    return {
        "step": step,
        "bounds": {"x0": x0, "x1": x1, "y0": y0, "y1": y1},
        "n_tested": n_tested,
        "n_valid": len(valid_pts),
        "area_approx_m2": area,
        "first_failure": dict(first_fail),
        "all_violations": dict(all_fail),
        "combos_top": combo.most_common(12),
        "best_to_ideal": best_ideal,
        "best_to_runner": best_runner,
        "best_to_primary": (
            {"pos": best_primary["pos"], "dist_primary": dist(best_primary["pos"], primary), **{k: best_primary[k] for k in ("dist_runner", "dist_ideal", "nearest_opp", "lane")}}
            if best_primary
            else None
        ),
        "primary_pocket": primary,
        "valid_sample": valid_pts[:20],
        "valid_pts": valid_pts,
    }


def classify_utility(pt: Dict[str, Any], carrier: Vec, opponents: Dict[int, Vec]) -> str:
    pos = pt["pos"]
    dx = pos[0] - carrier[0]
    dy = abs(pos[1] - carrier[1])
    d_c = pt["dist_carrier"]
    if d_c < 3.0:
        return "feasible_but_too_close_to_carrier"
    if d_c > 22.0:
        return "feasible_but_too_far_from_carrier"
    # pass corridor rough: sample midpoints
    blocked = False
    for t in (0.25, 0.5, 0.75):
        mx = carrier[0] + t * (pos[0] - carrier[0])
        my = carrier[1] + t * (pos[1] - carrier[1])
        if nearest_opponent(opponents, (mx, my)) < 1.5:
            blocked = True
            break
    if blocked:
        return "feasible_but_pass_lane_blocked"
    if dx > 1.0 or (abs(dx) <= 1.0 and dy > 1.0):
        return "feasible_and_potentially_useful"
    if dx < -1.0:
        return "feasible_but_not_forward_option"
    return "utility_not_observable"


def sensitivity(
    runner: Vec,
    carrier: Vec,
    ideal_slot: str,
    ideal: Vec,
    teammates: Dict[int, Vec],
    opponents: Dict[int, Vec],
    self_unum: int,
    offside_line_x: float,
    max_safe_x: float,
    step: float = 0.5,
) -> Dict[str, Any]:
    scenarios = {
        "BASE": {},
        "NO_OPPONENT_CONSTRAINT": {"skip": {"opponent_too_close"}},
        "NO_SEMANTICS_CONSTRAINT": {"skip": {"slot_semantics_violation"}},
        "NO_REACH_CONSTRAINT": {"skip": {"runner_target_too_far"}},
        "NO_OCCUPANCY_CONSTRAINT": {"skip": {"teammate_congestion"}},
    }
    out = {}
    x0, x1, y0, y1 = search_region_bounds(runner, carrier, ideal, max_safe_x)
    for name, cfg in scenarios.items():
        skip = cfg.get("skip") or set()
        n_valid = 0
        x = x0
        while x <= x1 + EPS:
            y = y0
            while y <= y1 + EPS:
                pt = (x, y)
                first, all_v, _ = validate_v221_alt(
                    pt, runner, carrier, ideal_slot, teammates, opponents, self_unum, offside_line_x
                )
                rem = [v for v in all_v if v not in skip]
                # recompute first ignoring skipped
                if not rem:
                    n_valid += 1
                y += step
            x += step
        out[name] = {"n_valid": n_valid, "area_approx_m2": n_valid * step * step}
    base = out["BASE"]["n_valid"]
    for name, v in out.items():
        v["gain_vs_base"] = v["n_valid"] - base
    return out


def v221_miss_geometry(
    valid_pts: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    runner: Vec,
    primary: Vec,
) -> Dict[str, Any]:
    if not valid_pts:
        return {"has_valid": False}
    if not candidates:
        # regenerate
        candidates = gen_v221_candidates(runner, primary, MAX_SAFE_X_CAP)
    min_d = 1e9
    nearest_pair = None
    for vp in valid_pts:
        for c in candidates:
            pos = c.get("pos")
            if isinstance(pos, dict):
                cp = (float(pos["x"]), float(pos["y"]))
            else:
                cp = tuple(pos)  # type: ignore
            d = dist(vp["pos"], cp)
            if d < min_d:
                min_d = d
                # angular/radial vs primary offset
                off = (primary[0] - runner[0], primary[1] - runner[1])
                need = (vp["pos"][0] - runner[0], vp["pos"][1] - runner[1])
                off_len = math.hypot(*off) or 1e-9
                need_len = math.hypot(*need)
                # angle between off and need
                dot = (off[0] * need[0] + off[1] * need[1]) / (off_len * (need_len or 1e-9))
                ang = math.degrees(math.acos(clamp(dot, -1.0, 1.0)))
                radial_needed = need_len / off_len
                nearest_pair = {
                    "min_dist_to_valid": min_d,
                    "valid_pos": vp["pos"],
                    "cand_pos": cp,
                    "angle_gap_deg": ang,
                    "radial_needed": radial_needed,
                    "lateral_shift": abs(
                        (need[0] * off[1] - need[1] * off[0]) / off_len
                    ),
                }
    return {"has_valid": True, **(nearest_pair or {})}


# ---------------------------------------------------------------------------
# Parity
# ---------------------------------------------------------------------------
def run_parity(states: List[CanonicalState], rcg_cache: Dict[str, RcgIndex]) -> Dict[str, Any]:
    rows = []
    for st in states:
        rcg_path = next(Path(st.match_dir).rglob("*.rcg"), None)
        if not rcg_path:
            st.missing.append("no_rcg")
            continue
        key = str(rcg_path)
        if key not in rcg_cache:
            rcg_cache[key] = RcgIndex(rcg_path)
        wc = rcg_cache[key].get(st.cycle)
        if not wc:
            st.missing.append("no_show_cycle")
            continue
        frame = wc.team_frame(st.side)
        st.reconstructable = True
        st.ball = frame["ball"]
        teammates = frame["teammates"]
        opponents = frame["opponents"]
        offside = frame["offside_line_x"]
        max_safe = frame["max_safe_x"]

        # primary pocket parity
        if st.pocket_target:
            offline_primary = compute_primary_pocket(st.runner, st.carrier, st.ideal_slot, max_safe)
            geom_err = dist(offline_primary, st.pocket_target)
            first, _ = validate_primary(
                st.pocket_target, st.runner, teammates, opponents, st.self_unum, offside
            )
            rows.append(
                {
                    "kind": "primary_pocket",
                    "key": st.key,
                    "runtime": st.pocket_rejected_reason,
                    "offline": first,
                    "equal": (st.pocket_rejected_reason == first)
                    or (st.pocket_rejected_reason is None and first is None),
                    "geom_err": geom_err,
                }
            )

        # V221 candidates
        for c in st.search_candidates:
            pos = c.get("pos")
            if not isinstance(pos, dict):
                continue
            pt = (float(pos["x"]), float(pos["y"]))
            runtime = c.get("reject_reason")
            valid = bool(c.get("valid"))
            first, _, opp = validate_v221_alt(
                pt, st.runner, st.carrier, st.ideal_slot, teammates, opponents, st.self_unum, offside
            )
            if valid:
                runtime_reason = None
            else:
                runtime_reason = runtime
            rows.append(
                {
                    "kind": "v221_candidate",
                    "key": st.key,
                    "runtime": runtime_reason,
                    "offline": first,
                    "equal": runtime_reason == first,
                    "reject_runtime": runtime,
                    "nearest_opp_log": c.get("nearest_opp"),
                    "nearest_opp_offline": opp,
                }
            )

    by_kind = defaultdict(list)
    for r in rows:
        by_kind[r["kind"]].append(r)

    def summary(kind: str) -> Dict[str, Any]:
        rs = by_kind.get(kind) or []
        if not rs:
            return {"n": 0, "agree": 0, "rate": None}
        agree = sum(1 for r in rs if r["equal"])
        return {"n": len(rs), "agree": agree, "rate": agree / len(rs)}

    # reason-specific
    def reason_rate(reason: str) -> Dict[str, Any]:
        rs = [r for r in rows if r.get("runtime") == reason or r.get("offline") == reason]
        if not rs:
            return {"n": 0, "agree": 0, "rate": None}
        # among those where runtime claimed this reason
        claimed = [r for r in rows if r.get("runtime") == reason]
        if not claimed:
            return {"n": 0, "agree": 0, "rate": None}
        agree = sum(1 for r in claimed if r["equal"])
        return {"n": len(claimed), "agree": agree, "rate": agree / len(claimed)}

    overall = sum(1 for r in rows if r["equal"])
    return {
        "n_comparisons": len(rows),
        "n_agree": overall,
        "rate": (overall / len(rows)) if rows else None,
        "by_kind": {k: summary(k) for k in by_kind},
        "runner_target_too_far": reason_rate("runner_target_too_far"),
        "slot_semantics_violation": reason_rate("slot_semantics_violation"),
        "mismatches": [r for r in rows if not r["equal"]][:40],
        "matrix_rows": rows[:200],
    }


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------
def analyze_state(st: CanonicalState, rcg_cache: Dict[str, RcgIndex]) -> Dict[str, Any]:
    rcg_path = next(Path(st.match_dir).rglob("*.rcg"), None)
    out: Dict[str, Any] = {
        "key": st.key,
        "source": st.source,
        "match_id": st.match_id,
        "cycle": st.cycle,
        "self_unum": st.self_unum,
        "carrier_unum": st.carrier_unum,
        "ideal_slot": st.ideal_slot,
        "runner": st.runner,
        "carrier": st.carrier,
        "pocket_search_attempted": st.pocket_search_attempted,
        "reconstructable": False,
    }
    if not rcg_path:
        out["missing"] = ["no_rcg"]
        return out
    key = str(rcg_path)
    if key not in rcg_cache:
        rcg_cache[key] = RcgIndex(rcg_path)
    wc = rcg_cache[key].get(st.cycle)
    if not wc:
        out["missing"] = ["no_show_cycle"]
        return out
    frame = wc.team_frame(st.side)
    teammates = dict(frame["teammates"])
    # prefer logged runner/carrier positions for validation consistency with decision
    teammates[st.self_unum] = st.runner
    if st.carrier_unum:
        teammates[st.carrier_unum] = st.carrier
    opponents = frame["opponents"]
    offside = frame["offside_line_x"]
    max_safe = frame["max_safe_x"]
    ideal = compute_ideal_target(st.carrier, st.ideal_slot, max_safe)
    primary = st.pocket_target or compute_primary_pocket(st.runner, st.carrier, st.ideal_slot, max_safe)

    grid = grid_search(
        st.runner, st.carrier, st.ideal_slot, ideal, teammates, opponents, st.self_unum, offside, max_safe, 0.5
    )
    if grid["n_valid"] == 0:
        # refine locally around primary/runner with 0.25
        grid25 = grid_search(
            st.runner, st.carrier, st.ideal_slot, ideal, teammates, opponents, st.self_unum, offside, max_safe, 0.25
        )
        if grid25["n_valid"] > 0:
            grid = grid25
            grid["refined"] = True

    sens = sensitivity(
        st.runner, st.carrier, st.ideal_slot, ideal, teammates, opponents, st.self_unum, offside, max_safe, 0.5
    )
    miss = v221_miss_geometry(grid.get("valid_pts") or [], st.search_candidates, st.runner, primary)

    utilities = Counter()
    for vp in (grid.get("valid_pts") or [])[:200]:
        utilities[classify_utility(vp, st.carrier, opponents)] += 1

    # empty-cause label
    cause = "empty_unknown"
    if grid["n_valid"] > 0:
        cause = "nonempty"
    else:
        ff = grid["first_failure"]
        av = grid["all_violations"]
        # dominant all_violation among reach/semantics/opp/occ
        focus = {
            "reach": av.get("runner_target_too_far", 0),
            "semantics": av.get("slot_semantics_violation", 0),
            "opponent": av.get("opponent_too_close", 0),
            "occupancy": av.get("teammate_congestion", 0),
            "offside_pitch": av.get("offside_risk", 0) + av.get("outside_pitch", 0),
        }
        cause = "empty_by_" + max(focus, key=focus.get)

    n_opp_3 = sum(1 for p in opponents.values() if dist(p, st.runner) <= 3)
    n_opp_5 = sum(1 for p in opponents.values() if dist(p, st.runner) <= 5)
    n_opp_8 = sum(1 for p in opponents.values() if dist(p, st.runner) <= 8)

    out.update(
        {
            "reconstructable": True,
            "ball": frame["ball"],
            "offside_line_x": offside,
            "max_safe_x": max_safe,
            "ideal_target": ideal,
            "primary_pocket": primary,
            "n_teammates": len(teammates),
            "n_opponents": len(opponents),
            "opp_near_runner": {"le3": n_opp_3, "le5": n_opp_5, "le8": n_opp_8},
            "runner_carrier_dist": dist(st.runner, st.carrier),
            "grid": {k: v for k, v in grid.items() if k != "valid_pts"},
            "sensitivity": sens,
            "v221_miss": miss,
            "utility_counts": dict(utilities),
            "empty_cause": cause,
            "n_valid": grid["n_valid"],
            # keep few valid pts for maps
            "valid_pts_plot": [p["pos"] for p in (grid.get("valid_pts") or [])[:: max(1, len(grid.get("valid_pts") or []) // 40)]][:40],
            "opponents_plot": list(opponents.values()),
            "teammates_plot": list(teammates.values()),
        }
    )
    return out


def decide(results: List[Dict[str, Any]], parity: Dict[str, Any]) -> Dict[str, Any]:
    rate = parity.get("rate")
    rtf = (parity.get("runner_target_too_far") or {}).get("rate")
    sem = (parity.get("slot_semantics_violation") or {}).get("rate")
    if rate is None or parity.get("n_comparisons", 0) < 10:
        return {"code": "F", "name": "DATA_INSUFFICIENT", "reason": "parity_or_reconstruction_insufficient"}
    if rate < 0.95 or (rtf is not None and rtf < 1.0 - 1e-9) or (sem is not None and sem < 1.0 - 1e-9):
        # allow tiny float on empty reason sets
        if (rtf is not None and rtf < 0.999) or (sem is not None and sem < 0.999) or rate < 0.95:
            return {
                "code": "F",
                "name": "DATA_INSUFFICIENT",
                "subtype": "VALIDATOR_MISMATCH",
                "reason": f"parity rate={rate} rtf={rtf} sem={sem}",
                "parity": parity,
            }

    recon = [r for r in results if r.get("reconstructable")]
    nonempty = [r for r in recon if r.get("n_valid", 0) > 0]
    empty = [r for r in recon if r.get("n_valid", 0) == 0]
    causes = Counter(r.get("empty_cause") for r in empty)
    frac_nonempty = len(nonempty) / len(recon) if recon else 0.0

    # among nonempty, did V221 miss?
    missed = [
        r
        for r in nonempty
        if r.get("pocket_search_attempted")
        and (r.get("v221_miss") or {}).get("has_valid")
        and (r.get("v221_miss") or {}).get("min_dist_to_valid", 0) > 0.5
    ]

    if frac_nonempty >= 0.25 and len(missed) >= max(1, int(0.5 * len([r for r in nonempty if r.get("pocket_search_attempted")]))):
        return {
            "code": "A",
            "name": "FEASIBLE_REGION_EXISTS_SEARCH_MISSED",
            "frac_nonempty": frac_nonempty,
            "n_nonempty": len(nonempty),
            "n_recon": len(recon),
        }

    if frac_nonempty >= 0.25:
        return {
            "code": "A",
            "name": "FEASIBLE_REGION_EXISTS_SEARCH_MISSED",
            "frac_nonempty": frac_nonempty,
            "n_nonempty": len(nonempty),
            "note": "valid points exist in material share of states",
        }

    # empty dominant cause via sensitivity gains
    sens_gains = Counter()
    for r in empty:
        s = r.get("sensitivity") or {}
        for name, info in s.items():
            if name == "BASE":
                continue
            if info.get("n_valid", 0) > 0:
                sens_gains[name] += 1

    if sens_gains:
        top = sens_gains.most_common(1)[0]
        if top[1] >= 0.5 * len(empty):
            if top[0] == "NO_REACH_CONSTRAINT" and causes.get("empty_by_reach", 0) >= causes.get("empty_by_semantics", 0):
                # check joint: if removing only semantics OR only reach unlocks many → conflict
                both = sum(
                    1
                    for r in empty
                    if (r.get("sensitivity") or {}).get("NO_REACH_CONSTRAINT", {}).get("n_valid", 0) > 0
                    and (r.get("sensitivity") or {}).get("NO_SEMANTICS_CONSTRAINT", {}).get("n_valid", 0) > 0
                )
                if both >= 0.4 * len(empty):
                    return {"code": "B", "name": "REACH_SEMANTICS_CONFLICT", "sens_gains": dict(sens_gains), "causes": dict(causes)}
            mapping = {
                "NO_OPPONENT_CONSTRAINT": ("C", "OPPONENT_SATURATION"),
                "NO_SEMANTICS_CONSTRAINT": ("B", "REACH_SEMANTICS_CONFLICT"),
                "NO_REACH_CONSTRAINT": ("B", "REACH_SEMANTICS_CONFLICT"),
                "NO_OCCUPANCY_CONSTRAINT": ("D", "TEAMMATE_OCCUPANCY"),
            }
            code, name = mapping.get(top[0], ("E", "MIXED_NO_DOMINANT"))
            return {"code": code, "name": name, "sens_gains": dict(sens_gains), "causes": dict(causes), "top_relax": top}

    if len(causes) >= 3 and max(causes.values()) < 0.5 * max(len(empty), 1):
        return {"code": "E", "name": "MIXED_NO_DOMINANT", "causes": dict(causes)}

    # fallback by empty_cause majority
    if empty:
        top_cause = causes.most_common(1)[0][0]
        if top_cause == "empty_by_opponent":
            return {"code": "C", "name": "OPPONENT_SATURATION", "causes": dict(causes)}
        if top_cause == "empty_by_occupancy":
            return {"code": "D", "name": "TEAMMATE_OCCUPANCY", "causes": dict(causes)}
        if top_cause in ("empty_by_reach", "empty_by_semantics"):
            return {"code": "B", "name": "REACH_SEMANTICS_CONFLICT", "causes": dict(causes)}

    return {"code": "E", "name": "MIXED_NO_DOMINANT", "causes": dict(causes), "frac_nonempty": frac_nonempty}


def render_maps(results: List[Dict[str, Any]], out_dir: Path) -> List[str]:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Circle, Rectangle
    except ImportError:
        return []

    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []

    def pick(pred, n=3):
        got = [r for r in results if r.get("reconstructable") and pred(r)]
        return got[:n]

    buckets = [
        ("nonempty", lambda r: r.get("n_valid", 0) > 0),
        ("empty_opponent", lambda r: r.get("empty_cause") == "empty_by_opponent"),
        ("empty_reach", lambda r: r.get("empty_cause") == "empty_by_reach"),
        ("empty_semantics", lambda r: r.get("empty_cause") == "empty_by_semantics"),
        ("carrier9", lambda r: r.get("carrier_unum") == 9 and r.get("n_valid", 0) >= 0),
    ]
    for label, pred in buckets:
        for i, r in enumerate(pick(pred, 3)):
            fig, ax = plt.subplots(figsize=(7, 6))
            runner, carrier = r["runner"], r["carrier"]
            primary = r.get("primary_pocket")
            ideal = r.get("ideal_target")
            # field local window
            xs = [runner[0], carrier[0]]
            ys = [runner[1], carrier[1]]
            for p in r.get("opponents_plot") or []:
                xs.append(p[0]); ys.append(p[1])
            pad = 12
            ax.set_xlim(min(xs) - pad, max(xs) + pad)
            ax.set_ylim(min(ys) - pad, max(ys) + pad)
            ax.set_aspect("equal")
            ax.add_patch(Circle(runner, POCKET_MAX_ASSIGN_DIST, fill=False, linestyle="--", color="gray", label="reach"))
            ax.scatter(*zip(*(r.get("opponents_plot") or [(0, 0)])), c="#c44", s=30, marker="x", label="opp")
            ax.scatter(*zip(*(r.get("teammates_plot") or [(0, 0)])), c="#4a4", s=20, marker="o", label="tm")
            ax.scatter([runner[0]], [runner[1]], c="blue", s=80, label="runner")
            ax.scatter([carrier[0]], [carrier[1]], c="black", s=80, label="carrier")
            if ideal:
                ax.scatter([ideal[0]], [ideal[1]], c="purple", s=60, marker="*", label="ideal")
            if primary:
                ax.scatter([primary[0]], [primary[1]], c="orange", s=60, marker="s", label="primary")
            vps = r.get("valid_pts_plot") or []
            if vps:
                ax.scatter([p[0] for p in vps], [p[1] for p in vps], c="cyan", s=12, alpha=0.7, label="valid")
            # semantic band half-space same side
            sgn = 1 if carrier[1] >= 0 else -1
            ax.axhspan(sgn * 10, sgn * 20, color="green", alpha=0.08, label="HS band")
            ax.set_title(f"{label} #{i} {r.get('key','')[:40]}")
            ax.legend(fontsize=7, loc="best")
            fp = out_dir / f"map_{label}_{i}.png"
            fig.tight_layout()
            fig.savefig(fp, dpi=120)
            plt.close(fig)
            paths.append(str(fp))
    return paths


def write_report(
    path: Path,
    decision: Dict[str, Any],
    parity: Dict[str, Any],
    states: List[CanonicalState],
    results: List[Dict[str, Any]],
    map_paths: List[str],
) -> None:
    recon = [r for r in results if r.get("reconstructable")]
    nonempty = [r for r in recon if r.get("n_valid", 0) > 0]
    by_src = Counter(s.source for s in states)
    by_slot = Counter(s.ideal_slot for s in states)
    group_rows = []
    for name, pred in [
        ("all_recon", lambda r: True),
        ("acquire", lambda r: r.get("source") == "acquire"),
        ("ab_control", lambda r: r.get("source") == "ab_control"),
        ("ab_experiment", lambda r: r.get("source") == "ab_experiment"),
        ("runner_10", lambda r: r.get("self_unum") == 10),
        ("runner_11", lambda r: r.get("self_unum") == 11),
        ("carrier_9", lambda r: r.get("carrier_unum") == 9),
        ("same_side_hs", lambda r: r.get("ideal_slot") == "same_side_half_space_ahead"),
    ]:
        subset = [r for r in recon if pred(r)]
        nv = sum(1 for r in subset if r.get("n_valid", 0) > 0)
        group_rows.append((name, len(subset), nv, (nv / len(subset) if subset else None)))

    lines = []
    lines.append("# Advanced Support — Feasible Region Offline Analysis")
    lines.append("")
    lines.append(f"**Decision:** `{decision.get('code')}` — **{decision.get('name')}**")
    lines.append(f"**Reason:** {decision.get('reason') or decision.get('note') or decision}")
    lines.append("")
    lines.append("## Canonical states")
    lines.append(f"- Total unique: **{len(states)}**")
    lines.append(f"- By source: `{dict(by_src)}`")
    lines.append(f"- By ideal_slot: `{dict(by_slot)}`")
    lines.append(f"- Reconstructable via RCG: **{len(recon)}** / {len(results)}")
    lines.append(f"- With nonempty valid region (0.5 m / refined 0.25 m): **{len(nonempty)}**")
    lines.append("")
    lines.append("## Validator parity (runtime vs offline)")
    lines.append("")
    lines.append("| Check | n | agree | rate |")
    lines.append("|---|---:|---:|---:|")
    lines.append(f"| overall | {parity.get('n_comparisons')} | {parity.get('n_agree')} | {parity.get('rate')} |")
    for k, v in (parity.get("by_kind") or {}).items():
        lines.append(f"| {k} | {v.get('n')} | {v.get('agree')} | {v.get('rate')} |")
    for reason in ("runner_target_too_far", "slot_semantics_violation"):
        v = parity.get(reason) or {}
        lines.append(f"| claimed `{reason}` | {v.get('n')} | {v.get('agree')} | {v.get('rate')} |")
    lines.append("")
    lines.append("Gate thresholds (offline mirrors of C++ defaults): "
                 f"pocket_max={POCKET_MAX_ASSIGN_DIST}, opp_min={MIN_OPP_DIST}, "
                 f"occupy_r={SLOT_OCCUPIED_RADIUS}, offside_margin={OFFSIDE_MARGIN}, "
                 f"pitch=±{PITCH_HALF_LENGTH}/±{PITCH_HALF_WIDTH}.")
    lines.append("")
    lines.append("## Feasibility by group")
    lines.append("")
    lines.append("| Group | States | With valid point | Rate |")
    lines.append("|---|---:|---:|---:|")
    for name, n, nv, rate in group_rows:
        lines.append(f"| {name} | {n} | {nv} | {rate} |")
    lines.append("")
    causes = Counter(r.get("empty_cause") for r in recon if r.get("n_valid", 0) == 0)
    lines.append("## Empty-cause distribution (all_violations-informed label)")
    lines.append(f"`{dict(causes)}`")
    lines.append("")
    # first failure aggregate
    ff = Counter()
    av = Counter()
    for r in recon:
        g = r.get("grid") or {}
        ff.update(g.get("first_failure") or {})
        av.update(g.get("all_violations") or {})
    lines.append("## Grid gate tallies (aggregated tested points)")
    lines.append(f"- first_failure top: `{ff.most_common(8)}`")
    lines.append(f"- all_violations top: `{av.most_common(8)}`")
    lines.append("")
    lines.append("## Sensitivity (states unlocked by removing one constraint)")
    unlock = Counter()
    for r in recon:
        if r.get("n_valid", 0) > 0:
            continue
        for name, info in (r.get("sensitivity") or {}).items():
            if name != "BASE" and info.get("n_valid", 0) > 0:
                unlock[name] += 1
    lines.append(f"`{dict(unlock)}` (count of previously-empty states that become nonempty)")
    lines.append("")
    lines.append("## V2.2.1 sampling vs valid region")
    miss_d = [
        (r.get("v221_miss") or {}).get("min_dist_to_valid")
        for r in recon
        if r.get("pocket_search_attempted") and r.get("n_valid", 0) > 0
    ]
    miss_d = [d for d in miss_d if isinstance(d, (int, float))]
    lines.append(f"- Search-attempted states with nonempty region: {len(miss_d)}")
    if miss_d:
        lines.append(f"- min distance candidate→valid: mean={statistics.mean(miss_d):.3f} median={statistics.median(miss_d):.3f}")
    lines.append("")
    lines.append("## Utility of valid points (sampled)")
    util = Counter()
    for r in nonempty:
        util.update(r.get("utility_counts") or {})
    lines.append(f"`{dict(util)}`")
    lines.append("")
    lines.append("## Maps")
    for p in map_paths:
        lines.append(f"- `{p}`")
    lines.append("")
    lines.append("## Recommendation (no implementation)")
    rec = {
        "A": "New generator based on valid-region geometry (not more angular offsets of the blocked primary).",
        "B": "Revise spatial slot definition / reach–semantics intersection; do not add more V2.2.1-style offsets.",
        "C": "Review activation timing/context; do not blindly reduce opponent distance.",
        "D": "Runner coordination / occupancy conflict.",
        "E": "No single global fix; segment by failure mode.",
        "F": "Improve logging (opponents on support events) before new behaviour.",
    }
    lines.append(rec.get(decision.get("code", "F"), ""))
    lines.append("")
    lines.append("## Limitations")
    lines.append("- Opponent/teammate positions from RCG (ground truth), while runtime used perceived WM (~5–20 cm error observed).")
    lines.append("- Offside line reconstructed as second-max opponent x in team frame.")
    lines.append("- Exhaustive search is local AABB ∩ reach disk, not full pitch.")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--acquire",
        type=Path,
        default=Path("/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_acquire_20260926_223748"),
    )
    ap.add_argument(
        "--ab",
        type=Path,
        default=Path("/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v221_pocket_search_ab_20260926_235229"),
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path("/home/andrelcol/Desktop/pimentaoVerde/docs/game_analysis/advanced_support_feasible_region"),
    )
    ap.add_argument(
        "--report",
        type=Path,
        default=Path("/home/andrelcol/Desktop/pimentaoVerde/docs/game_analysis/advanced_support_feasible_region_analysis.md"),
    )
    args = ap.parse_args(argv)

    states = extract_states(args.acquire, "acquire") + extract_states(args.ab, "ab")
    print(f"canonical_states={len(states)} sources={Counter(s.source for s in states)}")

    rcg_cache: Dict[str, RcgIndex] = {}
    print("Running parity...")
    parity = run_parity(states, rcg_cache)
    print(
        f"parity overall={parity.get('rate')} n={parity.get('n_comparisons')} "
        f"rtf={parity.get('runner_target_too_far')} sem={parity.get('slot_semantics_violation')}"
    )

    results = []
    for i, st in enumerate(states):
        results.append(analyze_state(st, rcg_cache))
        if (i + 1) % 25 == 0:
            print(f"  analyzed {i+1}/{len(states)}")

    decision = decide(results, parity)
    print("decision", decision)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / "feasible_region_results.json"
    payload = {
        "decision": decision,
        "parity": {k: v for k, v in parity.items() if k != "matrix_rows"},
        "parity_mismatches": parity.get("mismatches"),
        "n_states": len(states),
        "results": results,
    }
    # shrink valid_pts already stripped
    json_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    map_paths = render_maps(results, args.out_dir / "maps")
    write_report(args.report, decision, parity, states, results, map_paths)
    print(f"report={args.report}")
    print(f"json={json_path}")
    print(f"maps={len(map_paths)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
