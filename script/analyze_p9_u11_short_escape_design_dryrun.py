#!/usr/bin/env python3
"""
P9U11ShortEscapeDesignDryRun — offline virtual slot design for u11 short escape.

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
from typing import Any, Callable

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_p9_wing_advance_companion_audit import (  # noqa: E402
    DEFAULT_ROOT,
    NEARBY_M,
    MARK_OK,
    build_events,
    discover_match_dirs,
    load_match_index,
    pct,
    vec_xy,
    dist,
    lane_from_y,
    rel_pos,
    WingAdvanceEvent,
)

GOAL_X = 52.5
BALL_DECAY = 0.94
MIN_FORWARD_DX = 0.0
MAX_RECEIVER_CYCLE = 6
MAX_PASS_ANGLE_ABS = 110.0
MIN_CARRIER_OPP = 5.0
SLOT_REACH_M = 18.0
TARGET_MATCH_M = 6.0
USEFUL_DIST_LO = 8.0
USEFUL_DIST_HI = 16.0

FOCUS_CLASSES = frozenset(
    {
        "p9_has_visual_but_not_passable_support",
        "p9_under_pressure_no_escape",
        "p9_with_only_lateral_support",
        "support_generated_but_not_selected",
    }
)

FAMILY_A = [(dx, inn) for dx in (-1, 0, 1) for inn in (4, 6, 8)]
FAMILY_B = [(dx, inn) for dx in (0, 1, 2) for inn in (6, 8, 10)]
FAMILY_C = [(dx, inn) for dx in (2, 3) for inn in (4, 6, 8)]
U10_BASELINES = ((0, 8), (3, 5), (4, 3))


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


def inward_y(p9y: float, delta: float) -> float:
    if p9y < -0.5:
        return min(p9y + delta, -0.5)
    if p9y > 0.5:
        return max(p9y - delta, 0.5)
    return p9y


def clamp_pos(x: float, y: float) -> tuple[float, float]:
    return (max(-52.0, min(52.0, x)), max(-33.0, min(33.0, y)))


def compute_p9_slot(p9: tuple[float, float], dx: float, inward: float) -> tuple[float, float]:
    x = p9[0] + dx
    y = inward_y(p9[1], inward)
    if abs(y) > 18.0:
        y = inward_y(p9[1], inward + 3.0)
    if abs(y) > 17.0:
        y = 14.0 if p9[1] > 0.0 else -14.0
    return clamp_pos(x, y)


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


def pass_direction(pass_dx: float) -> str:
    if pass_dx < -0.5:
        return "backward"
    if pass_dx < 1.0:
        return "lateral"
    return "forward"


def pass_target_proxy(
    slot: tuple[float, float],
    recv_pos: tuple[float, float] | None,
    gen_target: tuple[float, float] | None,
) -> tuple[float, float]:
    if recv_pos and gen_target:
        return (slot[0] + gen_target[0] - recv_pos[0], slot[1] + gen_target[1] - recv_pos[1])
    return slot


def wing_recv_from_audit(recv: dict) -> dict[str, Any]:
    out: dict[str, Any] = {
        "has_generated": bool(recv.get("has_generated_pass")),
        "gen_target": None,
        "safe": False,
        "strict": False,
        "target_mark": -1.0,
        "intercept_margin": -1,
        "receiver_cycle": -1,
        "nearest_opp_path": -1.0,
        "reject": str(recv.get("reject_reason") or recv.get("primary_reject") or ""),
    }
    bg = recv.get("best_generated_pass")
    if isinstance(bg, dict):
        out["gen_target"] = vec_xy(bg.get("target"))
        out["safe"] = bool(bg.get("safe_with_noise") or bg.get("safe_with_noise_proxy"))
        out["strict"] = bool(bg.get("simple_pass_check_ok"))
        out["target_mark"] = float(bg.get("receiver_mark_dist") or -1)
        out["intercept_margin"] = int(bg.get("normalized_intercept_margin") or -1)
        out["nearest_opp_path"] = float(bg.get("nearest_opp_to_path") or -1)
        out["receiver_cycle"] = int(bg.get("normalized_intercept_margin") or -1)
    return out


def chain_recv_info(chain: dict | None, unum: int) -> dict[str, Any]:
    out = {
        "pass_score": None,
        "selected_score": None,
        "selected_action": "",
        "not_considered": True,
        "in_top": False,
        "wing_kept": False,
    }
    if not chain:
        return out
    out["selected_score"] = chain.get("selected_score")
    out["selected_action"] = str(chain.get("selected_action") or "")
    sa = out["selected_action"].lower()
    out["wing_kept"] = "dribble" in sa or "hold" in sa or (
        "pass" in sa and str(chain.get("selected_lane") or "") in ("wing", "")
    )
    for tc in chain.get("top_candidates") or []:
        if int(tc.get("receiver_unum") or 0) == unum and "pass" in str(tc.get("action_type", "")).lower():
            out["in_top"] = True
            out["not_considered"] = False
            if out["pass_score"] is None:
                out["pass_score"] = tc.get("score")
    return out


def family_d_slot(
    p9: tuple[float, float], u11: tuple[float, float], inward_m: float
) -> tuple[float, float]:
    sign = 1.0 if p9[1] > 0.0 else -1.0
    x = u11[0]
    y = u11[1] - sign * inward_m
    d = dist((x, y), p9)
    if d < USEFUL_DIST_LO:
        x += 1.5
    elif d > USEFUL_DIST_HI:
        x = p9[0] + max(0.0, u11[0] - p9[0]) * 0.5 + 1.0
    return clamp_pos(x, y)


def family_e_slot(
    p9: tuple[float, float], u11: tuple[float, float], inward_m: float, dx_nudge: float
) -> tuple[float, float]:
    sign = 1.0 if p9[1] > 0.0 else -1.0
    x = u11[0] + dx_nudge
    y = u11[1] - sign * inward_m
    if abs(y) >= abs(p9[1]) - 0.5:
        y = inward_y(p9[1], inward_m + 2.0)
    return clamp_pos(x, y)


@dataclass
class SlotSpec:
    slot_id: str
    family: str
    dx: float | None = None
    inward: float | None = None
    compute: Callable[..., tuple[float, float]] | None = None
    variant: str = ""


def build_slot_catalog() -> list[SlotSpec]:
    specs: list[SlotSpec] = []
    for dx, inn in FAMILY_A:
        specs.append(SlotSpec(f"A_dx{dx:+d}_in{inn}", "A", dx, inn))
    for dx, inn in FAMILY_B:
        specs.append(SlotSpec(f"B_dx{dx:+d}_in{inn}", "B", dx, inn))
    for dx, inn in FAMILY_C:
        specs.append(SlotSpec(f"C_dx{dx:+d}_in{inn}", "C", dx, inn))
    for inn in (3, 4, 5, 6):
        sid = f"D_unmark_in{inn}"

        def _d(p9, u11, _inn=inn):
            return family_d_slot(p9, u11, _inn)

        specs.append(SlotSpec(sid, "D", inward=inn, compute=_d))
    for inn in (2, 3, 4):
        for dx in (0.0, 1.0):
            sid = f"E_adj_in{inn}_dx{int(dx)}"

            def _e(p9, u11, _inn=inn, _dx=dx):
                return family_e_slot(p9, u11, _inn, _dx)

            specs.append(SlotSpec(sid, "E", dx=dx, inward=inn, compute=_e))
    for dx, inn in U10_BASELINES:
        specs.append(SlotSpec(f"U10_dx{dx:+d}_in{inn}", "U10", dx, inn))
    return specs


def slot_position(spec: SlotSpec, p9: tuple[float, float], u11: tuple[float, float]) -> tuple[float, float]:
    if spec.compute:
        return spec.compute(p9, u11)
    assert spec.dx is not None and spec.inward is not None
    return compute_p9_slot(p9, spec.dx, spec.inward)


@dataclass
class EvalWindow:
    batch: str
    match: str
    cycle: int
    event_class: str
    trap_imminent: bool

    p9_pos: tuple[float, float]
    ball_pos: tuple[float, float]
    u11_pos: tuple[float, float]
    u10_pos: tuple[float, float] | None

    u11_rel: str = ""
    u11_lane: str = ""
    u11_dist_p9: float = -1.0
    u11_mark: float = -1.0
    u11_free: bool = False

    has_generated: bool = False
    pass_safe: bool = False
    not_considered: bool = True
    reject_reason: str = ""
    pass_dir: str = ""
    physical_feasible_current: bool = False

    gen_target: tuple[float, float] | None = None
    score_gap: float | None = None
    ball_x_gap: float | None = None
    pass_score: float | None = None
    selected_score: float | None = None
    selected_wing_kept: bool = False

    target_mark: float = -1.0
    intercept_margin: int = -1
    receiver_cycle: int = -1
    carrier_opp_dist: float = -1.0
    nearest_opp_path: float = -1.0
    p9_dist_goal: float = 0.0


@dataclass
class SlotEval:
    spec: SlotSpec
    slot: tuple[float, float]
    pass_target: tuple[float, float]

    shift_required: float = 0.0
    reachable_p1: bool = False
    reachable_p3: bool = False
    reachable_p5: bool = False
    target_too_far: bool = False
    congestion_p9: bool = False

    generated_like: float = 0.0
    not_considered: bool = False
    recv_pos_bad: bool = False
    safe_proxy: bool = False
    bad_angle: bool = False
    opponent_intercept: bool = False
    receiver_marked: bool = False
    receiver_too_far: bool = False
    congestion: bool = False

    backward: bool = True
    lateral_bad: bool = False
    pass_dx: float = 0.0
    pass_dy: float = 0.0
    pass_angle: float = 0.0
    ball_toward_1: bool = False
    ball_toward_2: bool = False
    ball_toward_3: bool = False
    receiver_cycle: int = -1
    physical_gate_pass: bool = False
    blocked_backward: bool = False
    blocked_ball_not_toward: bool = False
    blocked_recv_cycle: bool = False
    blocked_carrier_pressure: bool = False

    target_lane: str = ""
    reduced_abs_y: bool = False
    leaves_wing: bool = False
    short_escape: bool = False
    useless_recuo: bool = False
    slot_marked: bool = False
    opens_p9_space: bool = False
    trap_help: bool = False

    score_gap_est: float | None = None
    needs_cap5: bool = False
    needs_cap6: bool = False
    needs_cap7: bool = False
    dist_p9_slot: float = -1.0


def trap_imminent(ev: WingAdvanceEvent) -> bool:
    fu = ev.followup.get(3, {})
    return bool(fu.get("trap") or fu.get("stagnant"))


def event_in_scope(ev: WingAdvanceEvent) -> bool:
    if ev.event_class in FOCUS_CLASSES:
        return True
    return trap_imminent(ev)


def build_windows_from_events(events: list[WingAdvanceEvent], idx: dict) -> list[EvalWindow]:
    windows: list[EvalWindow] = []
    for ev in events:
        if not event_in_scope(ev):
            continue
        m11 = ev.mates.get(11)
        if not m11 or not m11.pos or not ev.p9_pos:
            continue
        u11 = m11.pos
        u10 = ev.mates.get(10)
        u10_pos = u10.pos if u10 and u10.pos else None
        ball = ev.ball_pos or ev.p9_pos

        audit = idx["target_by"].get(ev.cycle)
        recv11 = {}
        if audit:
            for r in audit.get("receivers") or []:
                if int(r.get("unum") or 0) == 11:
                    recv11 = wing_recv_from_audit(r)
                    break
        chain = idx["chain_by"].get(ev.cycle)
        ci = chain_recv_info(chain, 11)
        wu = recv11 or {}

        gen_tgt = wu.get("gen_target")
        gap = None
        ps = ci["pass_score"]
        ss = ci["selected_score"]
        if ps is not None and ss is not None:
            gap = float(ss) - float(ps)

        pass_target_cur = pass_target_proxy(u11, u11, gen_tgt)
        pass_dx = pass_target_cur[0] - ball[0]
        pdir = pass_direction(pass_dx)
        toward = ball_toward_steps(ball, pass_target_cur, ball_speed_for_pass(dist(ball, pass_target_cur)), 2)
        phys_cur = (
            pass_target_cur[0] >= ev.p9_pos[0] - 0.5
            and pass_dx >= MIN_FORWARD_DX
            and (toward[0] or (len(toward) > 1 and toward[1]))
        )

        w = EvalWindow(
            batch=ev.batch,
            match=ev.match,
            cycle=ev.cycle,
            event_class=ev.event_class,
            trap_imminent=trap_imminent(ev),
            p9_pos=ev.p9_pos,
            ball_pos=ball,
            u11_pos=u11,
            u10_pos=u10_pos,
            u11_rel=m11.rel,
            u11_lane=m11.lane,
            u11_dist_p9=m11.dist_p9,
            u11_mark=m11.mark_dist,
            u11_free=m11.free,
            has_generated=bool(wu.get("has_generated")) or m11.pass_generated,
            pass_safe=bool(wu.get("safe")) or m11.pass_safe,
            not_considered=ci["not_considered"] and not m11.pass_generated,
            reject_reason=m11.reject_reason or str(wu.get("reject") or ""),
            pass_dir=pdir,
            physical_feasible_current=phys_cur,
            gen_target=gen_tgt,
            score_gap=gap,
            pass_score=float(ps) if ps is not None else None,
            selected_score=float(ss) if ss is not None else None,
            selected_wing_kept=ci["wing_kept"],
            target_mark=float(wu.get("target_mark") or m11.mark_dist or -1),
            intercept_margin=int(wu.get("intercept_margin") or -1),
            receiver_cycle=int(wu.get("receiver_cycle") or -1),
            carrier_opp_dist=ev.p9_pressure,
            nearest_opp_path=float(wu.get("nearest_opp_path") or -1),
            p9_dist_goal=ev.p9_dist_goal,
        )
        windows.append(w)
    return windows


def generated_like_score(
    w: EvalWindow, slot: tuple[float, float], pass_target: tuple[float, float]
) -> float:
    score = 0.1
    if w.has_generated:
        score = 0.35
        if w.gen_target:
            d_tgt = dist(pass_target, w.gen_target)
            if d_tgt <= TARGET_MATCH_M:
                score += 0.4 * (1.0 - d_tgt / TARGET_MATCH_M)
            elif d_tgt <= TARGET_MATCH_M * 2:
                score += 0.15
    d_slot = dist(slot, w.u11_pos)
    if d_slot <= SLOT_REACH_M:
        score += 0.2 * (1.0 - min(d_slot, SLOT_REACH_M) / SLOT_REACH_M)
    d_useful = dist(slot, w.p9_pos)
    if USEFUL_DIST_LO <= d_useful <= USEFUL_DIST_HI:
        score += 0.15
    if w.pass_safe:
        score = min(1.0, score + 0.1)
    return min(1.0, score)


def estimate_score_gap(w: EvalWindow, new_target: tuple[float, float]) -> float | None:
    if w.score_gap is None:
        return None
    base = w.score_gap
    if w.gen_target:
        base = base - (new_target[0] - w.gen_target[0]) * 0.06
    return base


def evaluate_slot(w: EvalWindow, spec: SlotSpec) -> SlotEval:
    recv_pos = w.u11_pos
    gen_tgt = w.gen_target
    if spec.family == "U10" and w.u10_pos:
        recv_pos = w.u10_pos
        gen_tgt = None
    slot = slot_position(spec, w.p9_pos, w.u11_pos)
    pt = pass_target_proxy(slot, recv_pos, gen_tgt)
    ball = w.ball_pos
    p9 = w.p9_pos

    se = SlotEval(spec=spec, slot=slot, pass_target=pt)
    se.shift_required = dist(slot, w.u11_pos)
    se.dist_p9_slot = dist(p9, slot)
    se.reachable_p1 = se.shift_required <= 6.0
    se.reachable_p3 = se.shift_required <= 12.0
    se.reachable_p5 = se.shift_required <= 18.0
    se.target_too_far = se.shift_required > SLOT_REACH_M or not (
        USEFUL_DIST_LO <= se.dist_p9_slot <= USEFUL_DIST_HI + 4.0
    )

    se.generated_like = generated_like_score(w, slot, pt)
    se.not_considered = w.not_considered

    se.pass_dx = pt[0] - ball[0]
    se.pass_dy = pt[1] - ball[1]
    se.pass_angle = pass_angle_abs(ball, pt)
    se.backward = pt[0] < ball[0] - 1e-6 or pt[0] < p9[0] - 1e-6 or se.pass_dx < MIN_FORWARD_DX - 1e-6
    se.lateral_bad = abs(se.pass_dy) > abs(se.pass_dx) + 1.0 and se.pass_dx < 1.5

    pass_dist = dist(ball, pt)
    speed = ball_speed_for_pass(pass_dist)
    toward = ball_toward_steps(ball, pt, speed, 3)
    se.ball_toward_1 = toward[0] if toward else False
    se.ball_toward_2 = toward[1] if len(toward) > 1 else False
    se.ball_toward_3 = toward[2] if len(toward) > 2 else False

  # Virtual slot inward shift may reduce marking pressure (offline proxy).
    mark_proxy = w.target_mark if w.target_mark >= 0 else w.u11_mark
    if mark_proxy >= 0 and se.reduced_abs_y:
        mark_proxy = mark_proxy + min(3.0, se.shift_required * 0.25)
    se.receiver_marked = mark_proxy >= 0 and mark_proxy < MARK_OK
    se.opponent_intercept = w.nearest_opp_path >= 0 and w.nearest_opp_path < 3.0
    se.receiver_too_far = pass_dist > 30.0
    se.bad_angle = se.pass_angle > MAX_PASS_ANGLE_ABS
    se.recv_pos_bad = se.backward or se.lateral_bad or se.receiver_too_far
    se.congestion = se.dist_p9_slot < 5.5 and lane_from_y(pt[1]) == "wing"
    se.congestion_p9 = se.congestion

    se.safe_proxy = (
        not se.backward
        and not se.bad_angle
        and not se.opponent_intercept
        and not se.receiver_marked
        and pass_dist < 28.0
        and (w.pass_safe or se.generated_like >= 0.5)
    )

    recv_ok = w.receiver_cycle < 0 or w.receiver_cycle <= MAX_RECEIVER_CYCLE
    carrier_pressure = w.carrier_opp_dist >= 0 and w.carrier_opp_dist < MIN_CARRIER_OPP
    ball_toward_ok = se.ball_toward_1 or se.ball_toward_2

    se.blocked_backward = se.backward
    se.blocked_ball_not_toward = not ball_toward_ok
    se.blocked_recv_cycle = not recv_ok
    se.blocked_carrier_pressure = carrier_pressure

    se.physical_gate_pass = (
        not se.backward
        and ball_toward_ok
        and se.pass_angle <= MAX_PASS_ANGLE_ABS
        and not se.lateral_bad
        and recv_ok
        and not carrier_pressure
        and pass_dist < 32.0
    )

    se.target_lane = lane_from_y(pt[1])
    se.reduced_abs_y = abs(pt[1]) < abs(p9[1]) - 0.3
    se.leaves_wing = abs(pt[1]) < abs(p9[1]) - 1.0
    se.short_escape = se.leaves_wing and not se.backward and USEFUL_DIST_LO <= se.dist_p9_slot <= USEFUL_DIST_HI
    se.useless_recuo = se.backward or (se.pass_dx < 0.5 and se.dist_p9_slot > 18.0)
    se.slot_marked = se.receiver_marked
    se.opens_p9_space = se.reduced_abs_y and pt[0] >= p9[0] - 1.0
    se.trap_help = se.short_escape and se.reduced_abs_y and not se.backward

    se.score_gap_est = estimate_score_gap(w, pt)
    if se.score_gap_est is not None:
        se.needs_cap5 = se.score_gap_est > 5.0
        se.needs_cap6 = se.score_gap_est > 6.0
        se.needs_cap7 = se.score_gap_est > 7.0

    return se


def combined_rank(agg: dict[str, Any]) -> float:
    return (
        2.5 * agg["physical_gate_pass_rate"]
        + 2.0 * agg["generated_like_mean"]
        + 1.5 * agg["safe_proxy_rate"]
        + 1.0 * agg["short_escape_rate"]
        + 0.8 * agg["trap_help_rate"]
        - 2.0 * agg["backward_rate"]
        - 1.0 * agg["slot_marked_rate"]
        - 0.5 * agg["target_too_far_rate"]
    )


def aggregate_evals(evals: list[SlotEval]) -> dict[str, Any]:
    n = len(evals)
    if not n:
        return {}
    gaps = [e.score_gap_est for e in evals if e.score_gap_est is not None]
    return {
        "n": n,
        "generated_like_mean": statistics.mean(e.generated_like for e in evals),
        "not_considered_rate": sum(e.not_considered for e in evals) / n,
        "safe_proxy_rate": sum(e.safe_proxy for e in evals) / n,
        "physical_gate_pass_rate": sum(e.physical_gate_pass for e in evals) / n,
        "backward_rate": sum(e.backward for e in evals) / n,
        "lateral_bad_rate": sum(e.lateral_bad for e in evals) / n,
        "ball_toward_rate": sum(e.ball_toward_1 or e.ball_toward_2 for e in evals) / n,
        "slot_marked_rate": sum(e.slot_marked for e in evals) / n,
        "target_too_far_rate": sum(e.target_too_far for e in evals) / n,
        "short_escape_rate": sum(e.short_escape for e in evals) / n,
        "trap_help_rate": sum(e.trap_help for e in evals) / n,
        "shift_mean": statistics.mean(e.shift_required for e in evals),
        "dist_p9_mean": statistics.mean(e.dist_p9_slot for e in evals),
        "score_gap_mean": statistics.mean(gaps) if gaps else float("nan"),
        "needs_cap6_rate": sum(e.needs_cap6 for e in evals) / n,
        "combined": 0.0,
    }


def discard_reason(e: SlotEval) -> str | None:
    if e.slot_marked:
        return "marked"
    if e.backward:
        return "backward"
    if e.not_considered and e.generated_like < 0.25:
        return "not_considered"
    if e.target_too_far:
        return "too_far"
    if e.opponent_intercept:
        return "intercept"
    if e.congestion:
        return "congestion"
    return None


def run_dryrun(roots: list[str]) -> dict[str, Any]:
    match_dirs: list[tuple[str, str, dict]] = []
    for root in roots:
        if os.path.isdir(root) and glob.glob(os.path.join(root, "match_*")):
            label = os.path.basename(root.rstrip("/"))
            for md in sorted(glob.glob(os.path.join(root, "match_*"))):
                idx = load_match_index(md, label)
                match_dirs.append((label, md, idx))
        else:
            for bl, md in discover_match_dirs(root):
                idx = load_match_index(md, bl)
                match_dirs.append((bl, md, idx))

    all_events: list[WingAdvanceEvent] = []
    indices: dict[tuple[str, int], dict] = {}
    batch_meta: Counter = Counter()
    for bl, md, idx in match_dirs:
        evs = build_events(idx)
        all_events.extend(evs)
        batch_meta[bl] += len(evs)
        for e in evs:
            indices[(e.match, e.cycle)] = idx

    windows: list[EvalWindow] = []
    for ev in all_events:
        idx = indices.get((ev.match, ev.cycle))
        if idx:
            windows.extend(build_windows_from_events([ev], idx))

    specs = build_slot_catalog()
    per_spec: dict[str, list[SlotEval]] = defaultdict(list)
    per_family: dict[str, list[SlotEval]] = defaultdict(list)
    discard_ctr: Counter = Counter()

    for w in windows:
        for spec in specs:
            se = evaluate_slot(w, spec)
            per_spec[spec.slot_id].append(se)
            per_family[spec.family].append(se)
            dr = discard_reason(se)
            if dr and not se.physical_gate_pass:
                discard_ctr[dr] += 1

    spec_agg: dict[str, dict[str, Any]] = {}
    for sid, evs in per_spec.items():
        agg = aggregate_evals(evs)
        agg["slot_id"] = sid
        agg["family"] = evs[0].spec.family
        agg["dx"] = evs[0].spec.dx
        agg["inward"] = evs[0].spec.inward
        agg["combined"] = combined_rank(agg)
        spec_agg[sid] = agg

    family_agg: dict[str, dict[str, Any]] = {}
    for fam, evs in per_family.items():
        if fam == "U10":
            continue
        family_agg[fam] = aggregate_evals(evs)
        if family_agg[fam]:
            family_agg[fam]["combined"] = combined_rank(family_agg[fam])

    u11_specs = [a for a in spec_agg.values() if a["family"] != "U10"]
    ranked_gen = sorted(u11_specs, key=lambda a: (-a["generated_like_mean"], -a["safe_proxy_rate"]))
    ranked_phys = sorted(u11_specs, key=lambda a: (-a["physical_gate_pass_rate"], -a["generated_like_mean"]))
    ranked_mark = sorted(u11_specs, key=lambda a: (a["slot_marked_rate"], -a["physical_gate_pass_rate"]))
    ranked_combo = sorted(u11_specs, key=lambda a: -a["combined"])

    u10_baselines = {a["slot_id"]: a for a in spec_agg.values() if a["family"] == "U10"}

    sanity = [
        a
        for a in ranked_combo
        if a["physical_gate_pass_rate"] >= 0.15
        and a["backward_rate"] <= 0.40
        and a["slot_marked_rate"] <= 0.55
    ]

    u11_current = {
        "near": sum(1 for w in windows if w.u11_dist_p9 <= NEARBY_M),
        "marked": sum(1 for w in windows if w.u11_mark >= 0 and w.u11_mark < MARK_OK),
        "behind": sum(1 for w in windows if w.u11_rel == "behind"),
        "aligned": sum(1 for w in windows if w.u11_rel == "aligned"),
        "ahead": sum(1 for w in windows if w.u11_rel == "ahead"),
        "gen": sum(1 for w in windows if w.has_generated),
        "safe": sum(1 for w in windows if w.pass_safe),
        "reject": Counter(w.reject_reason for w in windows if w.reject_reason),
        "pass_dir": Counter(w.pass_dir for w in windows if w.pass_dir),
    }

    return {
        "batch_meta": batch_meta,
        "all_events": len(all_events),
        "windows": windows,
        "u11_current": u11_current,
        "family_agg": family_agg,
        "spec_agg": spec_agg,
        "ranked_gen": ranked_gen,
        "ranked_phys": ranked_phys,
        "ranked_mark": ranked_mark,
        "ranked_combo": ranked_combo,
        "u10_baselines": u10_baselines,
        "discard_ctr": discard_ctr,
        "sanity": sanity,
    }


def slot_line(a: dict[str, Any], i: int) -> str:
    sg = a["score_gap_mean"]
    sg_s = f"{sg:.2f}" if not math.isnan(sg) else "n/a"
    return (
        f"  {i:2d}. {a['slot_id']} fam={a['family']} | "
        f"phys={pct(int(a['physical_gate_pass_rate'] * a['n']), a['n'])} | "
        f"gen={a['generated_like_mean']:.2f} | safe={pct(int(a['safe_proxy_rate'] * a['n']), a['n'])} | "
        f"backward={pct(int(a['backward_rate'] * a['n']), a['n'])} | "
        f"marked={pct(int(a['slot_marked_rate'] * a['n']), a['n'])} | "
        f"trap_help={pct(int(a['trap_help_rate'] * a['n']), a['n'])} | "
        f"dist_p9={a['dist_p9_mean']:.1f}m | score_gap={sg_s} | comb={a['combined']:.2f}"
    )


def print_report(result: dict[str, Any]) -> None:
    print("=" * 72)
    print("P9U11ShortEscapeDesignDryRun")
    print("=" * 72)

    print("\nA. Lotes analisados")
    for bl, n in sorted(result["batch_meta"].items()):
        print(f"  {bl}: {n} eventos wing advance (total bruto)")

    windows = result["windows"]
    print(f"\nB. Eventos em escopo (problema + trap iminente): {len(windows)}")
    print(f"    de {result['all_events']} wing advance totais")
    if not windows:
        print("  (nenhum — verificar lotes com offensive_support_snapshot)")
        return

    cls_ctr = Counter(w.event_class for w in windows)
    print("    classes:", dict(cls_ctr.most_common()))
    print(f"    trap_imminent: {sum(1 for w in windows if w.trap_imminent)}")

    u = result["u11_current"]
    n = len(windows)
    print("\nC. Estado atual do u11")
    print(f"  perto (≤15m): {u['near']}/{n} ({pct(u['near'], n)})")
    print(f"  marcado: {u['marked']}/{n} ({pct(u['marked'], n)})")
    print(f"  ahead/aligned/behind: {u['ahead']}/{u['aligned']}/{u['behind']}")
    print(f"  generated: {u['gen']}/{n} ({pct(u['gen'], n)}) | safe: {u['safe']}/{n} ({pct(u['safe'], n)})")
    print(f"  rejection reasons: {dict(u['reject'].most_common(6))}")
    print(f"  pass direction (atual): {dict(u['pass_dir'].most_common())}")
    print(f"  physical_feasible_proxy (atual): {sum(1 for w in windows if w.physical_feasible_current)}/{n}")

    print("\nD. Resultado por família de slot (u11)")
    for fam in ("A", "B", "C", "D", "E"):
        agg = result["family_agg"].get(fam)
        if not agg:
            print(f"  {fam}: (vazio)")
            continue
        print(
            f"  {fam}: phys={pct(int(agg['physical_gate_pass_rate'] * agg['n']), agg['n'])} | "
            f"gen={agg['generated_like_mean']:.2f} | safe={pct(int(agg['safe_proxy_rate'] * agg['n']), agg['n'])} | "
            f"backward={pct(int(agg['backward_rate'] * agg['n']), agg['n'])} | "
            f"marked={pct(int(agg['slot_marked_rate'] * agg['n']), agg['n'])} | "
            f"trap_help={pct(int(agg['trap_help_rate'] * agg['n']), agg['n'])} | "
            f"shift={agg['shift_mean']:.1f}m | comb={agg['combined']:.2f}"
        )

    print("\nE. Top 10 slots por generated/safe")
    for i, a in enumerate(result["ranked_gen"][:10], 1):
        print(slot_line(a, i))

    print("\nF. Top 10 slots por physical_gate_pass")
    for i, a in enumerate(result["ranked_phys"][:10], 1):
        print(slot_line(a, i))

    print("\nG. Top 10 slots por menor marcação")
    for i, a in enumerate(result["ranked_mark"][:10], 1):
        print(slot_line(a, i))

    print("\nH. Top 10 slots por ranking combinado")
    for i, a in enumerate(result["ranked_combo"][:10], 1):
        print(slot_line(a, i))

    print("\nI. Slots descartados (proxy, sem phys_gate)")
    for reason, cnt in result["discard_ctr"].most_common(10):
        print(f"  {reason}: {cnt}")

    print("\n  Baseline u10 (mesmos eventos, receptor u10 virtual)")
    for sid, a in sorted(result["u10_baselines"].items()):
        print(
            f"  {sid}: phys={pct(int(a['physical_gate_pass_rate'] * a['n']), a['n'])} | "
            f"backward={pct(int(a['backward_rate'] * a['n']), a['n'])} | "
            f"gen={a['generated_like_mean']:.2f}"
        )

    print("\nJ. Melhor candidato para sanity")
    if result["sanity"]:
        c = result["sanity"][0]
        print(
            f"  slot: {c['slot_id']} (fam {c['family']})\n"
            f"  lane esperada: half_space adjacente à wing\n"
            f"  distância esperada p9→slot: {c['dist_p9_mean']:.1f}m\n"
            f"  phys_gate={pct(int(c['physical_gate_pass_rate'] * c['n']), c['n'])}, "
            f"backward={pct(int(c['backward_rate'] * c['n']), c['n'])}, "
            f"marked={pct(int(c['slot_marked_rate'] * c['n']), c['n'])}"
        )
        u10_ref = result["u10_baselines"].get("U10_dx+0_in8")
        if u10_ref and c["physical_gate_pass_rate"] > u10_ref["physical_gate_pass_rate"]:
            print("  Melhor que u10 dx=0/in8 em physical_gate (baseline histórico).")
        else:
            print("  Comparável ou pior que u10 baseline — u11 precisa unmark, não só slot.")
    else:
        print("  Nenhum slot u11 atinge critérios mínimos combinados.")

    print("\nK. Diagnóstico")
    behind_pct = 100.0 * u["behind"] / n if n else 0
    marked_pct = 100.0 * u["marked"] / n if n else 0
    best = result["ranked_combo"][0] if result["ranked_combo"] else None
    viable = best and best["physical_gate_pass_rate"] >= 0.20 and best["backward_rate"] <= 0.35
    print(f"  u11 viável como short escape? {'sim (slot promissor)' if viable else 'parcial — slot sozinho insuficiente'}")
    print(f"  problema principal marcação? {'sim' if marked_pct > 40 else 'moderado'} ({marked_pct:.0f}% marcado)")
    print(f"  problema ficar atrás? {'sim' if behind_pct > 50 else 'moderado'} ({behind_pct:.0f}% atrás)")
    slot_only = best and best["shift_mean"] < 10 and best["physical_gate_pass_rate"] >= 0.25
    print(f"  resolve só com slot? {'talvez' if slot_only else 'não — precisa unmark/scape'}")
    fam_d = result["family_agg"].get("D", {})
    fam_e = result["family_agg"].get("E", {})
    if fam_d and fam_e:
        unmark_better = fam_d.get("physical_gate_pass_rate", 0) > fam_e.get("physical_gate_pass_rate", 0)
        print(f"  unmark-away (D) vs current-adjust (E): D {'>' if unmark_better else '<='} E em phys_gate")

    print("\nL. Próximo passo recomendado")
    if viable and result["sanity"]:
        c = result["sanity"][0]
        if c["family"] in ("D", "E"):
            print(f"  1) Sanity posicional com u11 unmark-away ({c['slot_id']}) — sem preferência/scoring.")
            print("  2) Validar pass_generated real em batch pequeno.")
        elif c["slot_marked_rate"] > 0.4:
            print(f"  1) Sanity u11 short escape ({c['slot_id']}) + unmark específico — sem preferência.")
            print("  2) Slot melhora geometria; marcação exige scape/unmark antes de flip.")
        else:
            print(f"  1) Sanity posicional u11 short escape ({c['slot_id']}) — sem preferência.")
            print("  2) Validar pass_generated real em batch pequeno.")
    elif marked_pct > 50:
        print("  1) Sanity com u11 unmark-away (família D) antes de slot fixo.")
        print("  2) Manter p9→u10 e preferências pausadas.")
    else:
        print("  1) Pausar u11 slot; revisar linha coletiva u8/formação.")
        print("  2) Ou abrir diagnóstico do incentivo ao drible lateral do p9 (trap +3 alto).")
    print("  Não rodar A/B de preferência. Não mexer em pass generator neste passo.")


def main() -> int:
    parser = argparse.ArgumentParser(description="P9 u11 short escape design dry-run")
    parser.add_argument(
        "roots",
        nargs="*",
        default=[DEFAULT_ROOT],
        help="Batch roots (default: /tmp/pv_debug/batch_runs)",
    )
    args = parser.parse_args()
    result = run_dryrun(args.roots)
    print_report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
