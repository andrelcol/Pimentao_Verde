#!/usr/bin/env python3
"""P9PreSupportTimingDryRun — offline pre-support trigger / lookback timing diagnosis."""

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
from typing import Any, Callable

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_advance_support_audit as p9audit  # noqa: E402
import analyze_p9_half_space_support_activation_audit as actaudit  # noqa: E402

DEFAULT_ROOT = "/tmp/pv_debug/batch_runs/p9_half_space_support_ab_20260627_030520"
GOAL_X = 52.5
MARK_THRESHOLD = 5.0
REACH_M = 3.0
MAX_SHIFT_M = 15.0
MOVE_M_PER_CYCLE = 0.9
LOOKBACKS = (2, 3, 5, 8, 10)
HOLD_V1 = 5
HOLD_TEST = 8

POCKETS: dict[str, tuple[int, Callable[[float, float], tuple[float, float]]]] = {
    "u10_more_inside": (10, lambda px, py: actaudit.pocket(px, py, 3.0, 11.0)),
    "u11_short_escape": (11, lambda px, py: actaudit.pocket(px, py, 0.0, 10.0)),
}

TRIGGERS = (
    "pass_to_9_imminent",
    "p9_progression_imminent",
    "ball_wing_progression",
    "p9_in_wing_without_ball",
)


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


def dist_to_goal(x: float) -> float:
    return GOAL_X - x


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def nearest_prog_cycle(prog_cycles: set[int], target: int, max_delta: int = 2) -> int | None:
    best: int | None = None
    best_d = max_delta + 1
    for c in prog_cycles:
        d = abs(c - target)
        if d <= max_delta and d < best_d:
            best_d = d
            best = c
    return best


def load_match_timing_index(match_dir: str) -> dict[str, Any]:
    idx = p9audit.load_match_index(match_dir)
    all_prog = [
        r
        for r in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl"))
        if r.get("type") == "offensive_progression_snapshot"
    ]
    idx["all_prog_by_cycle"] = p9audit.index_by_cycle(all_prog)
    idx["prog_cycles"] = set(idx["all_prog_by_cycle"].keys())

    target_audit: dict[int, dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl")):
        if r.get("type") == "wing_support_pass_target_audit":
            target_audit[int(r["cycle"])] = r
    idx["target_audit"] = target_audit

    chain_pass_to_9: set[int] = set()
    chain_select_pass_to_9: set[int] = set()
    for f in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
        for r in load_jsonl(f):
            if r.get("type") != "chain_action_candidates":
                continue
            cyc = int(r.get("cycle", 0))
            tops = r.get("top_candidates") or []
            for i, c in enumerate(tops[:5]):
                if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
                    continue
                if int(c.get("receiver_unum") or c.get("target_receiver") or 0) == 9:
                    chain_pass_to_9.add(cyc)
                    if i == 0:
                        chain_select_pass_to_9.add(cyc)
                    break
    idx["chain_pass_to_9"] = chain_pass_to_9
    idx["chain_select_pass_to_9"] = chain_select_pass_to_9

    support_any = [
        r
        for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))
        if r.get("type") == "offensive_support_snapshot"
    ]
    idx["support_any_by_cycle"] = p9audit.index_by_cycle(support_any)
    return idx


@dataclass
class CycleState:
    cycle: int
    ball_carrier: int | None = None
    ball_pos: tuple[float, float] | None = None
    p9_pos: tuple[float, float] | None = None
    p9_lane: str = ""
    p9_dist_goal: float = -1.0
    p9_kickable: bool = False
    u10_pos: tuple[float, float] | None = None
    u11_pos: tuple[float, float] | None = None
    u10_mark: float = -1.0
    u11_mark: float = -1.0
    nearest_presser_pos: tuple[float, float] | None = None
    source: str = ""


def tm_from_pass_options(prog: dict, unum: int) -> tuple[tuple[float, float] | None, float]:
    for p in prog.get("pass_options") or []:
        if p.get("receiver_unum") == unum:
            pos = vec_xy(p.get("receiver_pos"))
            mark = float(p.get("nearest_opponent_dist") or -1)
            return pos, mark
    return None, -1.0


def cycle_state(idx: dict, cycle: int) -> CycleState | None:
    prog_c = nearest_prog_cycle(idx["prog_cycles"], cycle)
    if prog_c is None:
        snap = idx["support_any_by_cycle"].get(cycle)
        if not snap:
            return None
        carrier = int(snap.get("ball_carrier_unum") or 0)
        ball = vec_xy(snap.get("ball_pos") or snap.get("ball_carrier_pos"))
        p9 = ball if carrier == 9 else None
        mates = {int(t["unum"]): t for t in snap.get("teammates") or [] if isinstance(t.get("unum"), int)}
        u10 = vec_xy((mates.get(10) or {}).get("pos"))
        u11 = vec_xy((mates.get(11) or {}).get("pos"))
        u10m = float((mates.get(10) or {}).get("nearest_opponent_dist") or -1)
        u11m = float((mates.get(11) or {}).get("nearest_opponent_dist") or -1)
        if carrier != 9 and p9 is None:
            return None
        st = CycleState(
            cycle=cycle,
            ball_carrier=carrier or None,
            ball_pos=ball,
            p9_pos=p9,
            p9_lane=str(snap.get("ball_carrier_lane") or "") if carrier == 9 else "",
            p9_dist_goal=float(snap.get("ball_carrier_dist_to_goal") or -1) if carrier == 9 else -1,
            p9_kickable=bool(snap.get("kickable_by_us")) and carrier == 9,
            u10_pos=u10,
            u11_pos=u11,
            u10_mark=u10m,
            u11_mark=u11m,
            source="support",
        )
        return st

    prog = idx["all_prog_by_cycle"][prog_c]
    carrier = int(prog.get("ball_carrier_unum") or 0)
    ball = vec_xy(prog.get("ball_carrier_pos"))
    p9_pos = ball if carrier == 9 else None
    p9_lane = str(prog.get("ball_carrier_lane") or "") if carrier == 9 else ""
    p9_dist = float(prog.get("ball_carrier_dist_to_goal") or -1) if carrier == 9 else -1.0
    if carrier != 9:
        p9_pos, _ = tm_from_pass_options(prog, 9)
        if p9_pos:
            p9_lane = lane_from_y(p9_pos[1])
            p9_dist = dist_to_goal(p9_pos[0])
    u10, u10m = tm_from_pass_options(prog, 10)
    u11, u11m = tm_from_pass_options(prog, 11)
    press = vec_xy(prog.get("nearest_presser_pos"))
    return CycleState(
        cycle=prog_c,
        ball_carrier=carrier or None,
        ball_pos=ball,
        p9_pos=p9_pos,
        p9_lane=p9_lane,
        p9_dist_goal=p9_dist,
        p9_kickable=bool(prog.get("kickable_by_us")) and carrier == 9,
        u10_pos=u10,
        u11_pos=u11,
        u10_mark=u10m,
        u11_mark=u11m,
        nearest_presser_pos=press,
        source="prog",
    )


def estimate_pocket_mark(
    pocket: tuple[float, float],
    st: CycleState,
    unum: int,
) -> float:
    best = 999.0
    if unum == 10 and st.u10_mark >= 0:
        up = st.u10_pos
        if up and dist(up, pocket) < 8:
            best = min(best, st.u10_mark + dist(up, pocket) * 0.25)
    if unum == 11 and st.u11_mark >= 0:
        up = st.u11_pos
        if up and dist(up, pocket) < 8:
            best = min(best, st.u11_mark + dist(up, pocket) * 0.25)
    if st.nearest_presser_pos:
        best = min(best, dist(st.nearest_presser_pos, pocket))
    return best if best < 900 else 8.0


def can_arrive(
    start: tuple[float, float] | None,
    pocket: tuple[float, float],
    cycles: int,
) -> tuple[bool, float, bool]:
    if not start:
        return False, 999.0, False
    shift = dist(start, pocket)
    if shift > MAX_SHIFT_M:
        return False, shift, True
    budget = cycles * MOVE_M_PER_CYCLE
    return shift <= budget + REACH_M, shift, shift > MAX_SHIFT_M


def recv_audit_row(audit: dict | None, unum: int) -> dict | None:
    if not audit:
        return None
    for recv in audit.get("receivers", []):
        if recv.get("receiver_unum") == unum:
            return recv
    return None


def pass_estimates(idx: dict, cycle: int, unum: int) -> dict[str, bool]:
    out = {
        "has_generated_pass": False,
        "strict_pass": False,
        "bad_angle_risk": False,
        "intercept_risk": False,
        "congestion_risk": False,
    }
    ta = idx["target_audit"].get(cycle)
    recv = recv_audit_row(ta, unum)
    if recv:
        out["has_generated_pass"] = bool(recv.get("has_generated_pass"))
        gen = recv.get("best_generated_pass") or {}
        out["strict_pass"] = bool(
            gen.get("safe_with_noise") or gen.get("safe_with_noise_proxy")
        )
        if out["has_generated_pass"] and not out["strict_pass"]:
            if gen.get("simple_pass_check_ok") is False:
                cone = float(gen.get("simple_pass_course_cone_deg") or 0)
                thr = float(gen.get("simple_eval_threshold_deg") or 0)
                if thr > 0 and cone > thr:
                    out["bad_angle_risk"] = True
                else:
                    out["intercept_risk"] = True
            else:
                out["intercept_risk"] = True
        alts = recv.get("alternative_targets") or []
        if not out["strict_pass"] and alts:
            for a in alts:
                if a.get("safe_with_noise_proxy"):
                    out["strict_pass"] = True
                    break
            if not out["strict_pass"]:
                for a in alts:
                    if not a.get("simple_pass_check_ok"):
                        if float(a.get("nearest_opp_to_path") or 99) < 2.5:
                            out["intercept_risk"] = True
                        else:
                            out["bad_angle_risk"] = True
                    elif not a.get("safe_with_noise_proxy"):
                        out["intercept_risk"] = True
        return out

    chain = idx["chain_by_cycle"].get(cycle)
    if chain:
        for c in chain.get("top_candidates") or []:
            if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
                continue
            if int(c.get("receiver_unum") or c.get("target_receiver") or 0) != unum:
                continue
            out["has_generated_pass"] = True
            out["strict_pass"] = bool(c.get("safe_candidate") or c.get("safe_with_noise"))
            if not out["strict_pass"]:
                out["intercept_risk"] = True
            return out

    prog = idx["all_prog_by_cycle"].get(nearest_prog_cycle(idx["prog_cycles"], cycle) or -1)
    if prog and int(prog.get("ball_carrier_unum") or 0) == 9:
        for p in prog.get("pass_options") or []:
            if p.get("receiver_unum") != unum:
                continue
            out["has_generated_pass"] = True
            mark = float(p.get("nearest_opponent_dist") or 0)
            out["strict_pass"] = mark >= MARK_THRESHOLD and not p.get("marked")
            if p.get("marked"):
                out["congestion_risk"] = True
            elif not out["strict_pass"]:
                out["intercept_risk"] = True
    return out


def sustained_pass(idx: dict, anchor: int, unum: int) -> bool:
    pe0 = pass_estimates(idx, anchor, unum)
    pe1 = pass_estimates(idx, anchor + 1, unum)
    pe3 = pass_estimates(idx, anchor + 3, unum)
    return pe0["has_generated_pass"] and pe1["has_generated_pass"] and pe3["has_generated_pass"]


def trigger_fired(idx: dict, lb_cycle: int, trigger: str, anchor: CycleState) -> bool:
    st = cycle_state(idx, lb_cycle)
    if not st or not st.p9_pos:
        return False
    px, py = st.p9_pos

    if trigger == "pass_to_9_imminent":
        for dc in range(lb_cycle, lb_cycle + 3):
            if dc in idx["chain_pass_to_9"]:
                return True
        return p9audit.recent_pass_to_9(lb_cycle + 3, idx["pass_to_9"], 3)

    if trigger == "p9_progression_imminent":
        prog = idx["all_prog_by_cycle"].get(nearest_prog_cycle(idx["prog_cycles"], lb_cycle) or -1)
        if not prog:
            return False
        for p in prog.get("pass_options") or []:
            if p.get("receiver_unum") != 9:
                continue
            lane = str(p.get("receiver_lane") or "")
            if lane in ("wing", "half_space") and (
                p.get("receiver_ahead_of_carrier")
                or p.get("receiver_between_lines")
                or p.get("pass_direction") in ("forward", "lateral_forward")
            ):
                return True
        return st.p9_dist_goal > 0 and 35 < st.p9_dist_goal <= 60 and lane_from_y(py) == "wing"

    if trigger == "ball_wing_progression":
        if not st.ball_pos:
            return False
        ball_dg = dist_to_goal(st.ball_pos[0])
        ball_wing = lane_from_y(st.ball_pos[1]) == "wing" and 35 < ball_dg <= 60
        if not ball_wing:
            return False
        if st.p9_pos and dist(st.p9_pos, st.ball_pos) <= 18.0:
            return True
        return False

    if trigger == "p9_in_wing_without_ball":
        p9_wing = (
            st.p9_dist_goal > 0
            and 35 < st.p9_dist_goal <= 60
            and (st.p9_lane == "wing" or lane_from_y(py) == "wing")
        )
        if not p9_wing:
            return False
        if st.ball_carrier == 9:
            return False
        if st.ball_pos and st.p9_pos:
            return dist(st.ball_pos, st.p9_pos) <= 12.0
        return False

    return False


def anchor_category(
    snap: dict,
    cls: str,
    idx: dict,
    cycle: int,
) -> str:
    if p9audit.recent_pass_to_9(cycle, idx["pass_to_9"], 2):
        return "p9_receives_pass"
    if p9audit.recent_flag(cycle, idx["dribble_p9"], 2):
        return "p9_dribble_progression"
    if cls == "support_not_generated":
        return "support_not_generated"
    if cls == "lateral_support_only":
        return "lateral_support_only"
    if cls == "under_pressure_no_escape":
        return "under_pressure_no_escape"
    if snap.get("kickable_by_us") and int(snap.get("ball_carrier_unum") or 0) == 9:
        return "p9_wing_carrier"
    return "p9_wing_carrier"


def insufficient_support(metrics: dict[str, float]) -> bool:
    return metrics.get("forward_support_count", 0) < 1 or metrics.get("central_support_count", 0) < 1


def stagnant_risk(idx: dict, anchor: int) -> bool:
    pos = p9audit.possession_at(idx["possessions"], anchor)
    if not pos:
        return False
    fu = p9audit.enrich_followup(anchor, idx)
    return bool(fu.get(5, {}).get("stagnant_possession"))


@dataclass
class SimRow:
    match: str
    anchor_cycle: int
    category: str
    lookback: int
    trigger: str
    pocket: str
    unum: int
    arrival_by_t: bool = False
    arrival_by_t1: bool = False
    arrival_by_t3: bool = False
    too_far: bool = False
    marked_at_t: bool = False
    pass_line_ok: bool = False
    generated_pass: bool = False
    strict_pass: bool = False
    sustained: bool = False
    stagnant: bool = False
    shift_at_lb: float = -1.0


def build_anchors(idx: dict) -> list[dict]:
    anchors: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for snap in idx["support"]:
        if int(snap.get("ball_carrier_unum") or 0) != 9:
            continue
        T = int(snap.get("cycle", 0))
        dgoal = float(snap.get("ball_carrier_dist_to_goal") or 0)
        lane = str(snap.get("ball_carrier_lane") or "")
        if not (35.0 < dgoal <= 60.0 and lane == "wing"):
            continue
        prog = idx["prog_by_cycle"].get(T)
        chain = idx["chain_by_cycle"].get(T)
        mates = p9audit.audit_teammates(snap, prog, chain)
        metrics = p9audit.compute_metrics(snap, mates, chain, prog)
        cls = p9audit.classify_situation(snap, mates, metrics, chain, prog)
        if not (
            insufficient_support(metrics)
            or cls in ("support_not_generated", "lateral_support_only", "under_pressure_no_escape")
        ):
            continue
        key = (idx["match"], T)
        if key in seen:
            continue
        seen.add(key)
        p9 = vec_xy(snap.get("ball_carrier_pos") or snap.get("ball_pos"))
        anchors.append(
            {
                "match": idx["match"],
                "cycle": T,
                "class": cls,
                "category": anchor_category(snap, cls, idx, T),
                "p9_pos": p9,
                "metrics": metrics,
                "kickable": bool(snap.get("kickable_by_us")),
            }
        )
    return anchors


def simulate_arm(arm_root: str) -> dict[str, Any]:
    all_anchors: list[dict] = []
    sim_rows: list[SimRow] = []
    match_indices: dict[str, dict] = {}

    for md in sorted(glob.glob(os.path.join(arm_root, "match_*"))):
        idx = load_match_timing_index(md)
        match_indices[idx["match"]] = idx
        all_anchors.extend(build_anchors(idx))

    for anc in all_anchors:
        idx = match_indices[anc["match"]]
        T = anc["cycle"]
        st_t = cycle_state(idx, T)
        if not st_t or not st_t.p9_pos:
            continue
        px, py = st_t.p9_pos
        stag = stagnant_risk(idx, T)

        for lb in LOOKBACKS:
            lb_c = T - lb
            st_lb = cycle_state(idx, lb_c)
            if not st_lb:
                continue

            active_triggers = [tr for tr in TRIGGERS if trigger_fired(idx, lb_c, tr, st_t)]
            if not active_triggers:
                active_triggers = ["reactive_v1_baseline"]

            for pocket_name, (unum, pocket_fn) in POCKETS.items():
                pocket_t = pocket_fn(px, py)
                start = st_lb.u10_pos if unum == 10 else st_lb.u11_pos
                arr_t, shift, too_far = can_arrive(start, pocket_t, lb)
                arr_t1, _, _ = can_arrive(start, pocket_t, lb + 1)
                arr_t3, _, _ = can_arrive(start, pocket_t, lb + 3)
                mark_t = estimate_pocket_mark(pocket_t, st_t, unum)
                marked = mark_t >= 0 and mark_t < MARK_THRESHOLD
                pe = pass_estimates(idx, T, unum)
                pass_line = pe["has_generated_pass"] or (
                    not pe["bad_angle_risk"] and not too_far and mark_t >= MARK_THRESHOLD
                )

                for tr in active_triggers:
                    sim_rows.append(
                        SimRow(
                            match=anc["match"],
                            anchor_cycle=T,
                            category=anc["category"],
                            lookback=lb,
                            trigger=tr,
                            pocket=pocket_name,
                            unum=unum,
                            arrival_by_t=arr_t,
                            arrival_by_t1=arr_t1,
                            arrival_by_t3=arr_t3,
                            too_far=too_far,
                            marked_at_t=marked,
                            pass_line_ok=pass_line,
                            generated_pass=pe["has_generated_pass"],
                            strict_pass=pe["strict_pass"],
                            sustained=sustained_pass(idx, T, unum),
                            stagnant=stag,
                            shift_at_lb=shift,
                        )
                    )

        # v1 reactive at T (lookback=0 proxy)
        for pocket_name, (unum, pocket_fn) in POCKETS.items():
            pocket_t = pocket_fn(px, py)
            start = st_t.u10_pos if unum == 10 else st_t.u11_pos
            shift = dist(start, pocket_t) if start else 999.0
            pe = pass_estimates(idx, T, unum)
            sim_rows.append(
                SimRow(
                    match=anc["match"],
                    anchor_cycle=T,
                    category=anc["category"],
                    lookback=0,
                    trigger="reactive_v1_baseline",
                    pocket=pocket_name,
                    unum=unum,
                    arrival_by_t=shift <= REACH_M,
                    arrival_by_t1=shift <= REACH_M,
                    arrival_by_t3=shift <= REACH_M,
                    too_far=shift > MAX_SHIFT_M,
                    marked_at_t=estimate_pocket_mark(pocket_t, st_t, unum) < MARK_THRESHOLD,
                    pass_line_ok=pe["has_generated_pass"],
                    generated_pass=pe["has_generated_pass"],
                    strict_pass=pe["strict_pass"],
                    sustained=sustained_pass(idx, T, unum),
                    stagnant=stag,
                    shift_at_lb=shift,
                )
            )

    return {
        "arm_root": arm_root,
        "anchors": all_anchors,
        "sim_rows": sim_rows,
        "matches": len(match_indices),
    }


def agg_rows(rows: list[SimRow], *, conditional_arrival: bool = False) -> dict[str, float]:
    sub = [r for r in rows if r.arrival_by_t1] if conditional_arrival else rows
    n = len(sub)
    if not n:
        return {"n": 0, "conditional": conditional_arrival}
    return {
        "n": n,
        "conditional": conditional_arrival,
        "activation_count": n,
        "arrival_by_t": sum(1 for r in sub if r.arrival_by_t),
        "arrival_by_t1": sum(1 for r in sub if r.arrival_by_t1),
        "arrival_by_t3": sum(1 for r in sub if r.arrival_by_t3),
        "target_marked_rate": 100.0 * sum(1 for r in sub if r.marked_at_t) / n,
        "target_too_far_rate": 100.0 * sum(1 for r in sub if r.too_far) / n,
        "generated_pass_est": sum(1 for r in sub if r.generated_pass),
        "strict_pass_est": sum(1 for r in sub if r.strict_pass),
        "sustained_candidate_est": sum(1 for r in sub if r.sustained),
        "stagnant_risk_rate": 100.0 * sum(1 for r in sub if r.stagnant) / n,
        "avg_shift_lb": statistics.mean(r.shift_at_lb for r in sub if r.shift_at_lb >= 0),
    }


def fmt_agg(a: dict[str, float]) -> str:
    if not a.get("n"):
        return "n=0"
    return (
        f"n={a['n']} arrT={pct(int(a['arrival_by_t']), int(a['n']))} "
        f"arrT+1={pct(int(a['arrival_by_t1']), int(a['n']))} "
        f"arrT+3={pct(int(a['arrival_by_t3']), int(a['n']))} "
        f"marked={a['target_marked_rate']:.0f}% too_far={a['target_too_far_rate']:.0f}% "
        f"gen_pass={pct(int(a['generated_pass_est']), int(a['n']))} "
        f"strict={pct(int(a['strict_pass_est']), int(a['n']))} "
        f"sustained={pct(int(a['sustained_candidate_est']), int(a['n']))} "
        f"stagnant={a['stagnant_risk_rate']:.0f}%"
    )


def diagnose(rep: dict) -> tuple[str, list[str], list[str]]:
    rows = rep["sim_rows"]
    lines: list[str] = []

    u10_lb5 = [r for r in rows if r.pocket == "u10_more_inside" and r.lookback == 5]
    u10_v1 = [r for r in rows if r.pocket == "u10_more_inside" and r.trigger == "reactive_v1_baseline"]
    a5 = agg_rows(u10_lb5)
    a5c = agg_rows(u10_lb5, conditional_arrival=True)
    av1 = agg_rows(u10_v1)
    av1c = agg_rows(u10_v1, conditional_arrival=True)

    if a5.get("n") and av1.get("n"):
        lines.append(
            f"u10 T-5 vs v1 reactive arrT+1: {pct(int(a5['arrival_by_t1']), int(a5['n']))} "
            f"vs {pct(int(av1['arrival_by_t1']), int(av1['n']))}."
        )
        lines.append(
            f"Condicional (só se chega T+1): gen_pass T-5 {pct(int(a5c.get('generated_pass_est',0)), max(int(a5c.get('n',1)),1))} "
            f"strict {pct(int(a5c.get('strict_pass_est',0)), max(int(a5c.get('n',1)),1))} "
            f"sustained {pct(int(a5c.get('sustained_candidate_est',0)), max(int(a5c.get('n',1)),1))}."
        )

    lb_scores = []
    for lb in LOOKBACKS:
        sub = [r for r in rows if r.lookback == lb and r.pocket == "u10_more_inside"]
        a = agg_rows(sub)
        if a.get("n"):
            lb_scores.append((lb, a["arrival_by_t1"] / a["n"], a.get("stagnant_risk_rate", 0)))
    lb_scores.sort(key=lambda x: -x[1])
    best_lb = lb_scores[0][0] if lb_scores else 5
    lines.append(f"Melhor lookback u10 por arrT+1: T-{best_lb}.")

    tr_scores = []
    for tr in TRIGGERS:
        sub = [r for r in rows if r.trigger == tr and r.pocket == "u10_more_inside" and r.lookback == 5]
        a = agg_rows(sub)
        if a.get("n"):
            tr_scores.append((tr, a["arrival_by_t1"] / a["n"]))
    tr_scores.sort(key=lambda x: -x[1])
    lines.append(f"Melhor trigger u10 @ T-5: {tr_scores[0][0] if tr_scores else 'ball_wing_progression'}.")

    arr5 = a5["arrival_by_t1"] / max(a5["n"], 1)
    strict5c = a5c.get("strict_pass_est", 0) / max(a5c.get("n", 1), 1)
    sust5c = a5c.get("sustained_candidate_est", 0) / max(a5c.get("n", 1), 1)

    if arr5 > 0.35 and strict5c < 0.2:
        root = "timing_partial_generator_blocks"
    elif arr5 > 0.35 and sust5c < 0.15:
        root = "timing_helps_arrival_not_sustained"
    elif arr5 > 0.35:
        root = "timing_helps_u10_viable"
    elif arr5 > 0.2:
        root = "timing_partial"
    else:
        root = "timing_insufficient"

    rec: list[str] = []
    if root in ("timing_helps_u10_viable", "timing_partial"):
        rec.append("Sanity de pre-support u10-only com trigger ball_wing_progression ou p9_progression @ T-5/T-8.")
        rec.append(f"hold={HOLD_TEST} + release dinâmico (p9 sai wing / pocket marcado).")
    elif root == "timing_helps_arrival_not_sustained":
        rec.append("Pre-support melhora chegada mas candidato não sustenta +3 — logging C++ em ciclos pós-reach.")
        rec.append("Auditar pass generator separadamente; timing necessário mas não suficiente.")
    elif root == "timing_partial_generator_blocks":
        rec.append("Chegada melhora com T-5/T-8 mas strict pass condicional baixo — não implementar v2 ainda.")
        rec.append("Etapa separada: pass generator / StrictCheck antes de pre-support comportamental.")
    else:
        rec.append("Timing T-3 insuficiente; testar sanity T-5/T-8 só com logging diagnóstico.")
        rec.append("Pausar linha v2 até sanity confirmar arrival+gen_pass condicional.")

    u11 = agg_rows([r for r in rows if r.pocket == "u11_short_escape" and r.lookback == 5], conditional_arrival=True)
    if u11.get("n") and u11.get("strict_pass_est", 0) / u11["n"] < 0.25:
        rec.append("u11_short_escape: strict condicional baixo — escape marginal, não combo com u10.")

    rec.append("Manter UseP9HalfSpaceSupport=false; sem A/B comportamental neste passo.")
    return root, lines, rec


def print_report(root: str, rep: dict) -> None:
    anchors = rep["anchors"]
    rows = rep["sim_rows"]
    cat_ctr = Counter(a["category"] for a in anchors)

    print("=== P9PreSupportTimingDryRun ===\n")

    print("A. Lote analisado")
    print(f"  root: {root}")
    print(f"  braço: experiment | matches: {rep['matches']}")

    print("\nB. Eventos âncora T")
    print(f"  total: {len(anchors)}")
    print("  (p9 carrier wing 35–60 + suporte insuficiente ou classe crítica)")

    print("\nC. Distribuição dos eventos")
    for k, v in cat_ctr.most_common():
        print(f"  {k}: {v} ({pct(v, len(anchors))})")

    print("\nD. Resultado por lookback (u10_more_inside, todos triggers)")
    for lb in LOOKBACKS:
        sub = [r for r in rows if r.lookback == lb and r.pocket == "u10_more_inside"]
        print(f"  T-{lb}: {fmt_agg(agg_rows(sub))}")

    print("\nE. Resultado por trigger (u10_more_inside, lookback=3)")
    for tr in TRIGGERS:
        sub = [r for r in rows if r.trigger == tr and r.pocket == "u10_more_inside" and r.lookback == 3]
        print(f"  {tr}: {fmt_agg(agg_rows(sub))}")

    print("\n  v1 reactive baseline (lookback=0 @ T):")
    sub_v1 = [r for r in rows if r.trigger == "reactive_v1_baseline" and r.pocket == "u10_more_inside"]
    print(f"  reactive_v1: {fmt_agg(agg_rows(sub_v1))}")

    print("\nF. u10_more_inside (T-5, condicional se chega T+1)")
    a5all = agg_rows([r for r in rows if r.lookback == 5 and r.pocket == "u10_more_inside"])
    a5cond = agg_rows([r for r in rows if r.lookback == 5 and r.pocket == "u10_more_inside"], conditional_arrival=True)
    print(f"  all: {fmt_agg(a5all)}")
    print(f"  if arrival@T+1: {fmt_agg(a5cond)}")

    print("\nG. u11_short_escape (T-5)")
    u11all = agg_rows([r for r in rows if r.lookback == 5 and r.pocket == "u11_short_escape"])
    u11cond = agg_rows([r for r in rows if r.lookback == 5 and r.pocket == "u11_short_escape"], conditional_arrival=True)
    print(f"  all: {fmt_agg(u11all)}")
    print(f"  if arrival@T+1: {fmt_agg(u11cond)}")

    print("\nH. Melhor janela de pre-support")
    lb_scores = []
    for lb in LOOKBACKS:
        a = agg_rows([r for r in rows if r.lookback == lb and r.pocket == "u10_more_inside"])
        if a.get("n"):
            lb_scores.append((lb, a["arrival_by_t1"] / a["n"], a.get("stagnant_risk_rate", 0)))
    lb_scores.sort(key=lambda x: -x[1])
    for lb, arr, stag in lb_scores:
        print(f"  T-{lb}: arrT+1={100*arr:.1f}% stagnant_risk={stag:.0f}%")

    print("\nI. Melhor trigger")
    tr_scores = []
    for tr in TRIGGERS:
        a = agg_rows([r for r in rows if r.trigger == tr and r.pocket == "u10_more_inside" and r.lookback == 3])
        if a.get("n"):
            tr_scores.append((tr, a["arrival_by_t1"] / a["n"], a.get("generated_pass_est", 0) / a["n"]))
    tr_scores.sort(key=lambda x: -x[1])
    for tr, arr, gen in tr_scores:
        print(f"  {tr}: arrT+1={100*arr:.1f}% gen_pass={100*gen:.1f}%")

    print("\nJ. hold=8 vs hold=5 (offline proxy)")
    v1_arr = agg_rows(sub_v1)
    lb5 = agg_rows([r for r in rows if r.lookback == 5 and r.pocket == "u10_more_inside"])
    lb3 = agg_rows([r for r in rows if r.lookback == 3 and r.pocket == "u10_more_inside"])
    print(f"  v1 hold={HOLD_V1} reactive: arrT={pct(int(v1_arr.get('arrival_by_t',0)), int(v1_arr.get('n',1)))}")
    print(f"  pre-support T-5 (~hold 5 antecipado): arrT+1={pct(int(lb5.get('arrival_by_t1',0)), int(lb5.get('n',1)))}")
    print(f"  pre-support T-3 + hold={HOLD_TEST} implícito: arrT+1={pct(int(lb3.get('arrival_by_t1',0)), int(lb3.get('n',1)))}")
    print("  release dinâmico recomendado: p9 sai wing / pocket marcado / hold expirado (como v2 design).")

    print("\nK. Comparativo v1 actual (activation audit)")
    print("  v1: 9 assignments, 4 reached, 6/9 never_in_graph, 0/9 sustained +3")
    print(
        f"  dry-run reactive: arrT={pct(int(v1_arr.get('arrival_by_t',0)), int(v1_arr.get('n',1)))} "
        f"gen_pass={pct(int(v1_arr.get('generated_pass_est',0)), int(v1_arr.get('n',1)))} "
        f"sustained={pct(int(v1_arr.get('sustained_candidate_est',0)), int(v1_arr.get('n',1)))}"
    )

    root, diag_lines, rec = diagnose(rep)
    print("\nL. Diagnóstico")
    print(f"  root_cause: {root}")
    for line in diag_lines:
        print(f"  - {line}")

    print("\n  Respostas principais:")
    lb3a = agg_rows([r for r in rows if r.lookback == 3 and r.pocket == "u10_more_inside"])
    lb5a = agg_rows([r for r in rows if r.lookback == 5 and r.pocket == "u10_more_inside"])
    lb10a = agg_rows([r for r in rows if r.lookback == 10 and r.pocket == "u10_more_inside"])
    n3 = max(int(lb3a.get("n", 1)), 1)
    n5 = max(int(lb5a.get("n", 1)), 1)
    n10 = max(int(lb10a.get("n", 1)), 1)
    print(f"  1. T-3 → u10 arrT={pct(int(lb3a.get('arrival_by_t',0)), n3)} arrT+1={pct(int(lb3a.get('arrival_by_t1',0)), n3)}")
    print(f"  2. T-5 → arrT+1={pct(int(lb5a.get('arrival_by_t1',0)), n5)} stagnant={lb5a.get('stagnant_risk_rate',0):.0f}%")
    print(f"  3. T-10 → arrT+1={pct(int(lb10a.get('arrival_by_t1',0)), n10)} (cedo demais se << T-3)")
    print(f"  4. Melhor trigger: {tr_scores[0][0] if tr_scores else 'n/a'}")
    print(f"  5. u10 marked se chega antes: T-3 marked={lb3a.get('target_marked_rate',0):.0f}% vs v1={v1_arr.get('target_marked_rate',0):.0f}%")
    u11a = agg_rows([r for r in rows if r.pocket == "u11_short_escape" and r.lookback == 3])
    print(
        f"  6. u11 escape: arrT+1={pct(int(u11a.get('arrival_by_t1',0)), max(int(u11a.get('n',1)),1))} "
        f"stagnant={u11a.get('stagnant_risk_rate',0):.0f}%"
    )
    print(
        f"  7. gen_pass @ T com pre T-3: {pct(int(lb3a.get('generated_pass_est',0)), n3)} "
        f"(timing não cria candidato se gerador não considera)"
    )
    print(f"  8. Problema mix: timing + generator/strict (ver root_cause)")

    print("\nM. Próximo passo recomendado")
    for line in rec:
        print(f"  - {line}")


def main() -> None:
    ap = argparse.ArgumentParser(description="P9 pre-support timing dry-run (offline only)")
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--arm", default="experiment", choices=("baseline", "experiment"))
    args = ap.parse_args()
    arm_root = os.path.join(args.root, args.arm)
    if not os.path.isdir(arm_root):
        print(f"Missing arm root: {arm_root}", file=sys.stderr)
        sys.exit(1)
    rep = simulate_arm(arm_root)
    print_report(args.root, rep)


if __name__ == "__main__":
    main()
