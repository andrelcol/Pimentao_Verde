#!/usr/bin/env python3
"""Pure C3 hybrid shadow evaluator (reference / offline parity).

Mirrors runtime evaluateC3HybridDecision. No agent mutation.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple

Vec = Tuple[float, float]

V_RUN = 7.0
HORIZON_S = 1.5
R_MAX = 8.5
THETA_MAX = 75.0
OFFSIDE_M = 1.0
LANE_CLR = 2.0
RACE_M = 0.20
PASS_MIN, PASS_MAX = 3.0, 28.0
SEP_MIN = 2.5
OUTLET_GAIN_MIN = -4.0
HOME_DISP_MAX = 10.0
RECOVERY_ETA_MAX = 2.5
PLAYERS_AHEAD_MAX = 2
BUDGET_USEC = 1200
MAX_RAW = 48
RADIALS = [2.0, 3.5, 5.0, 6.5, 8.0]
ANGLES = [-60, -30, -15, 0, 15, 30, 60]
PITCH_HALF_L = 52.5
PITCH_HALF_W = 34.0


def vdist(a: Vec, b: Vec) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def ang_diff_deg(a: float, b: float) -> float:
    d = (a - b + 180.0) % 360.0 - 180.0
    return abs(d)


def in_field(p: Vec) -> bool:
    return abs(p[0]) <= PITCH_HALF_L and abs(p[1]) <= PITCH_HALF_W


def segment_clearance(a: Vec, b: Vec, opponents: List[dict]) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    best = 1e9
    for o in opponents:
        if o.get("ghost") and not o.get("valid", True):
            continue
        if int(o.get("age_cycles") or 0) > 12:
            continue  # stale observation: still counted but with caution below
        ox, oy = o["pos"]
        if L2 < 1e-9:
            d = vdist(a, (ox, oy))
        else:
            t = max(0.0, min(1.0, ((ox - ax) * dx + (oy - ay) * dy) / L2))
            px, py = ax + t * dx, ay + t * dy
            d = math.hypot(ox - px, oy - py)
        # stale/ghost penalty: treat closer (reduce clearance)
        if o.get("ghost") or int(o.get("age_cycles") or 0) > 8:
            d *= 0.85
        best = min(best, d)
    return best if best < 1e8 else 1e9


def body_dir_deg(runner: Vec, carrier: Vec, runner_vel: Optional[Vec] = None) -> float:
    if runner_vel and math.hypot(runner_vel[0], runner_vel[1]) >= 0.3:
        return math.degrees(math.atan2(runner_vel[1], runner_vel[0]))
    dx = (carrier[0] - runner[0]) * 0.35 + 1.0
    dy = (carrier[1] - runner[1]) * 0.35
    return math.degrees(math.atan2(dy, dx))


def reachable(p: Vec, runner: Vec, carrier: Vec, runner_vel: Optional[Vec] = None) -> Tuple[bool, float, float]:
    dist = vdist(runner, p)
    if dist > R_MAX:
        return False, dist, 1e9
    bdir = body_dir_deg(runner, carrier, runner_vel)
    adir = math.degrees(math.atan2(p[1] - runner[1], p[0] - runner[0]))
    turn = ang_diff_deg(bdir, adir)
    if turn > THETA_MAX:
        return False, dist, 1e9
    eta = dist / V_RUN + (turn / 180.0) * 0.25
    return eta <= HORIZON_S, dist, eta


def evaluate_outlet_point(
    p: Vec,
    *,
    carrier: Vec,
    runner: Vec,
    runner_unum: int,
    teammates: Dict[int, Vec],
    opponents: List[dict],
    offside_x: float,
    runner_vel: Optional[Vec] = None,
) -> Dict[str, Any]:
    if not in_field(p):
        return {"full_utility": False, "stage": "in_field"}
    onside_margin = offside_x - p[0]
    if onside_margin < OFFSIDE_M:
        return {"full_utility": False, "stage": "onside", "onside_margin": onside_margin}
    pdist = vdist(carrier, p)
    if not (PASS_MIN <= pdist <= PASS_MAX):
        return {"full_utility": False, "stage": "pass_distance", "pass_dist": pdist}
    sep = min((vdist(p, q) for u, q in teammates.items() if u not in (9, runner_unum)), default=1e9)
    if sep < SEP_MIN:
        return {"full_utility": False, "stage": "team_separation", "team_sep": sep}
    ok_r, rdist, reta = reachable(p, runner, carrier, runner_vel)
    if not ok_r:
        return {"full_utility": False, "stage": "reachable", "runner_eta": reta}
    clearance = segment_clearance(carrier, p, opponents)
    if clearance < LANE_CLR:
        return {"full_utility": False, "stage": "pass_lane", "clearance": clearance, "runner_eta": reta}
    nearest = min((vdist(p, tuple(o["pos"])) for o in opponents if o.get("valid", True)), default=1e9)
    race_margin = nearest / V_RUN - reta
    if race_margin < RACE_M:
        return {
            "full_utility": False,
            "stage": "defender_race",
            "race_margin": race_margin,
            "clearance": clearance,
            "runner_eta": reta,
        }
    gain_x = p[0] - carrier[0]
    dy = abs(p[1] - carrier[1])
    if not (gain_x >= OUTLET_GAIN_MIN or dy >= 1.0):
        return {"full_utility": False, "stage": "outlet_exit", "gain_x": gain_x}
    return {
        "full_utility": True,
        "stage": "utility_pass",
        "onside_margin": onside_margin,
        "pass_dist": pdist,
        "team_sep": sep,
        "runner_eta": reta,
        "runner_dist": rdist,
        "clearance": clearance,
        "race_margin": race_margin,
        "gain_x": gain_x,
    }


def defensive_safety(
    *,
    ball: Vec,
    carrier: Vec,
    target: Vec,
    runner_unum: int,
    teammates: Dict[int, Vec],
    home: Dict[int, Vec],
    offside_x: float,
) -> Dict[str, Any]:
    moved = dict(teammates)
    moved[runner_unum] = target
    ahead = sum(1 for u, p in moved.items() if u != 9 and p[0] > ball[0] + 1.0)
    cover = [
        p
        for u, p in moved.items()
        if u != 9 and abs(p[1]) <= 8.0 and (ball[0] - 15.0) <= p[0] <= (ball[0] + 5.0)
    ]
    open_corridor = len(cover) < 2
    home_disp = vdist(target, home[runner_unum]) if runner_unum in home else 0.0
    recovery = max(0.0, (target[0] - ball[0]) / V_RUN) if target[0] > ball[0] else 0.0
    offside_n = 1 if (offside_x - target[0]) < OFFSIDE_M else 0
    fails = []
    if offside_n > 0:
        fails.append("offside")
    if open_corridor:
        fails.append("open_central_corridor")
    if home_disp > HOME_DISP_MAX:
        fails.append("home_displacement")
    if recovery > RECOVERY_ETA_MAX:
        fails.append("recovery_eta")
    if ahead > PLAYERS_AHEAD_MAX:
        fails.append("players_ahead")
    return {
        "pass": len(fails) == 0,
        "failed_gates": fails,
        "players_ahead_of_ball": ahead,
        "open_central_corridor": open_corridor,
        "home_displacement_m": home_disp,
        "recovery_eta_s": recovery,
        "offside_n": offside_n,
        "central_cover_n": len(cover),
    }


def outlet_score(ev: dict, runner_unum: int, gen_index: int) -> tuple:
    return (
        -float(ev.get("race_margin") or 0.0),
        -float(ev.get("clearance") or 0.0),
        float(ev.get("runner_eta") or 99.0),
        abs(float(ev.get("gain_x") or 0.0)),
        -float(ev.get("team_sep") or 0.0),
        int(runner_unum),
        int(gen_index),
    )


def generate_lattice(runner: Vec, carrier: Vec, runner_vel: Optional[Vec] = None) -> List[Vec]:
    bdir = body_dir_deg(runner, carrier, runner_vel)
    out = []
    for r in RADIALS:
        for a in ANGLES:
            if len(out) >= MAX_RAW:
                return out
            ang = math.radians(bdir + a)
            p = (runner[0] + r * math.cos(ang), runner[1] + r * math.sin(ang))
            ok, _, _ = reachable(p, runner, carrier, runner_vel)
            if ok and in_field(p):
                out.append(p)
    return out


def evaluate_runner(
    runner_unum: int,
    wm: dict,
) -> Dict[str, Any]:
    carrier = tuple(wm["p9"]["pos"])
    runners = wm.get("runners") or {}
    rinfo = runners.get(str(runner_unum)) or runners.get(runner_unum)
    if not rinfo or not rinfo.get("present"):
        return {
            "n_raw": 0,
            "n_after_reach": 0,
            "n_after_lane": 0,
            "n_after_race": 0,
            "n_after_onside": 0,
            "n_after_utility": 0,
            "n_after_defensive_safety": 0,
            "empty_reason": "runner_absent",
            "best_utility": None,
            "best_full": None,
        }
    runner = tuple(rinfo["pos"])
    teammates = {int(t["unum"]): tuple(t["pos"]) for t in wm.get("teammates") or []}
    home = {
        int(t["unum"]): tuple(t.get("home_pos") or t["pos"]) for t in wm.get("teammates") or []
    }
    opponents = wm.get("opponents") or []
    offside_x = float(wm["offside_line_x"])
    ball = tuple(wm["ball"]["pos"])
    runner_vel = tuple(rinfo["vel"]) if rinfo.get("vel") else None

    raw = generate_lattice(runner, carrier, runner_vel)
    funnel = {
        "n_raw": len(raw),
        "n_after_reach": 0,
        "n_after_lane": 0,
        "n_after_race": 0,
        "n_after_onside": 0,
        "n_after_utility": 0,
        "n_after_defensive_safety": 0,
    }
    stage_counts: Dict[str, int] = {}
    best_util = None
    best_full = None
    for i, p in enumerate(raw):
        ev = evaluate_outlet_point(
            p,
            carrier=carrier,
            runner=runner,
            runner_unum=runner_unum,
            teammates=teammates,
            opponents=opponents,
            offside_x=offside_x,
            runner_vel=runner_vel,
        )
        stage = ev["stage"]
        stage_counts[stage] = stage_counts.get(stage, 0) + 1
        # funnel approximations by stage order
        if stage != "reachable" and stage != "in_field":
            funnel["n_after_reach"] += 1
        if stage not in ("reachable", "in_field", "onside", "pass_distance", "team_separation", "pass_lane"):
            if stage != "pass_lane":
                funnel["n_after_lane"] += 1
        if stage in ("utility_pass", "defender_race", "outlet_exit"):
            if stage != "defender_race":
                funnel["n_after_race"] += 1
        if stage not in ("onside",) and stage != "in_field":
            if onside_ok := (offside_x - p[0]) >= OFFSIDE_M:
                funnel["n_after_onside"] += 1
        if ev.get("full_utility"):
            funnel["n_after_utility"] += 1
            cand = {"pos": p, "eval": ev, "gen_index": i, "runner_unum": runner_unum}
            sc = outlet_score(ev, runner_unum, i)
            if best_util is None or sc < best_util[0]:
                best_util = (sc, cand)
            safety = defensive_safety(
                ball=ball,
                carrier=carrier,
                target=p,
                runner_unum=runner_unum,
                teammates=teammates,
                home=home,
                offside_x=offside_x,
            )
            cand["defensive_safety"] = safety
            if safety["pass"]:
                funnel["n_after_defensive_safety"] += 1
                if best_full is None or sc < best_full[0]:
                    best_full = (sc, cand)

    empty = None
    if best_full is None:
        if best_util is None:
            empty = max(stage_counts, key=stage_counts.get) if stage_counts else "no_raw"
        else:
            empty = "utility_pass_safety_fail"
    return {
        **funnel,
        "empty_reason": empty,
        "best_utility": best_util[1] if best_util else None,
        "best_full": best_full[1] if best_full else None,
        "stage_counts": stage_counts,
    }


def classify_carrier_fallback(wm: dict) -> Dict[str, Any]:
    carrier = tuple(wm["p9"]["pos"])
    opponents = [o for o in (wm.get("opponents") or []) if o.get("valid", True)]
    teammates = {int(t["unum"]): tuple(t["pos"]) for t in wm.get("teammates") or []}
    press = min((vdist(carrier, tuple(o["pos"])) for o in opponents), default=99.0)
    free_dirs = []
    for a in range(0, 360, 45):
        ang = math.radians(a)
        clear = True
        for d in (2.0, 4.0, 6.0):
            p = (carrier[0] + d * math.cos(ang), carrier[1] + d * math.sin(ang))
            if any(vdist(p, tuple(o["pos"])) < 2.0 for o in opponents):
                clear = False
                break
        end = (carrier[0] + 6 * math.cos(ang), carrier[1] + 6 * math.sin(ang))
        if clear and in_field(end):
            free_dirs.append(a)
    sideline = min(PITCH_HALF_W - abs(carrier[1]), PITCH_HALF_L - abs(carrier[0]))
    frontal = sum(
        1
        for o in opponents
        if o["pos"][0] >= carrier[0]
        and abs(o["pos"][1] - carrier[1]) <= 4.0
        and vdist(carrier, tuple(o["pos"])) <= 10.0
    )
    safe_back = False
    for u, p in teammates.items():
        if u == 9:
            continue
        if p[0] < carrier[0] - 2.0 and vdist(carrier, p) <= 18.0:
            if segment_clearance(carrier, p, opponents) >= LANE_CLR:
                safe_back = True
                break
    if safe_back and press < 4.0:
        cls = "SAFE_BACK_PASS"
    elif press >= 4.5 and free_dirs:
        lat = [a for a in free_dirs if 45 <= (a % 180) <= 135]
        if lat and sideline >= 3.0:
            cls = "LATERAL_ESCAPE"
        elif any(a <= 30 or a >= 330 for a in free_dirs) and frontal == 0:
            cls = "CONTROLLED_DRIBBLE"
        else:
            cls = "SHIELD_AND_WAIT"
    elif safe_back:
        cls = "SAFE_BACK_PASS"
    elif not free_dirs and press >= 3.0:
        # Immediate progression blocked; hold/shield geometrically plausible.
        cls = "SHIELD_AND_WAIT"
    elif free_dirs and frontal <= 1:
        cls = "CONTROLLED_DRIBBLE"
    elif free_dirs:
        cls = "LATERAL_ESCAPE"
    else:
        cls = "NO_SAFE_ACTION"
    return {
        "class": cls,
        "pressure_m": press,
        "n_free_dirs": len(free_dirs),
        "free_dirs_deg": free_dirs,
        "sideline_dist_m": sideline,
        "frontal_opponents": frontal,
        "safe_back_pass_available": safe_back,
        "fallback_executed": False,
    }


def check_eligibility(wm: dict) -> Tuple[bool, Optional[str]]:
    pm = str(wm.get("playmode") or "")
    if pm != "play_on":
        return False, f"playmode:{pm}"
    if not wm.get("our_ball", True):
        return False, "not_our_ball"
    p9 = wm.get("p9") or {}
    if not (p9.get("is_carrier") or p9.get("kickable")):
        return False, "p9_not_carrier"
    if int(wm.get("self_unum") or 0) != 9:
        return False, "evaluator_not_p9"
    if int(wm.get("evaluation_index_in_possession") or 0) != 0:
        return False, "not_first_eval_in_possession"
    return True, None


def evaluate_c3_hybrid_decision(wm: dict) -> Dict[str, Any]:
    """Pure function. Returns C3Decision dict. Never mutates wm."""
    ok, reason = check_eligibility(wm)
    base = {
        "type": "c3_hybrid_shadow",
        "schema_version": "c3_hybrid_shadow_v1",
        "decision": None,
        "purity_markers": {
            "assignment_created": False,
            "behavior_applied": False,
            "commands_mutated": False,
            "p9_decision_mutated": False,
            "randomization_consumed": False,
        },
        "budget_usec": BUDGET_USEC,
        "budget_exhausted": False,
        "elapsed_usec": 0,
    }
    if not ok:
        return {
            **base,
            "decision": "NOT_ELIGIBLE",
            "not_eligible_reason": reason,
            "selected": None,
            "no_support": None,
            "per_runner_funnel": {},
        }

    funnels = {}
    best_full = None
    best_util_only = None
    for u in (10, 11):
        fr = evaluate_runner(u, wm)
        funnels[str(u)] = fr
        if fr.get("best_full"):
            sc = outlet_score(fr["best_full"]["eval"], u, fr["best_full"]["gen_index"])
            if best_full is None or sc < best_full[0]:
                best_full = (sc, fr["best_full"])
        if fr.get("best_utility"):
            sc = outlet_score(fr["best_utility"]["eval"], u, fr["best_utility"]["gen_index"])
            if best_util_only is None or sc < best_util_only[0]:
                best_util_only = (sc, fr["best_utility"])

    if best_full is not None:
        cand = best_full[1]
        return {
            **base,
            "decision": "OUTLET_AVAILABLE",
            "not_eligible_reason": None,
            "selected": {
                "runner_unum": cand["runner_unum"],
                "target": list(cand["pos"]),
                "utility": cand["eval"],
                "defensive_safety": cand["defensive_safety"],
                "selection_reason": "best_utility_and_safety_among_10_11",
                "classification": "utility_pass_safety_pass",
            },
            "no_support": None,
            "per_runner_funnel": funnels,
        }

    # NO_SUPPORT_REGION
    reject = {str(u): funnels[str(u)].get("empty_reason") for u in (10, 11)}
    classification = "utility_empty"
    if best_util_only is not None:
        classification = "utility_pass_safety_fail"
    fb = classify_carrier_fallback(wm)
    return {
        **base,
        "decision": "NO_SUPPORT_REGION",
        "not_eligible_reason": None,
        "selected": {
            "runner_unum": (best_util_only[1]["runner_unum"] if best_util_only else None),
            "target": (list(best_util_only[1]["pos"]) if best_util_only else None),
            "utility": (best_util_only[1]["eval"] if best_util_only else None),
            "defensive_safety": (best_util_only[1].get("defensive_safety") if best_util_only else None),
            "selection_reason": None,
            "classification": classification,
        },
        "no_support": {
            "outlet_rejection_reasons": reject,
            "carrier_fallback_class": fb["class"],
            "carrier_fallback_features": fb,
            "fallback_executed": False,
        },
        "per_runner_funnel": funnels,
    }


def decision_parity_key(d: dict) -> tuple:
    sel = d.get("selected") or {}
    ns = d.get("no_support") or {}
    tgt = sel.get("target")
    tgt_r = None
    if tgt is not None:
        tgt_r = (round(float(tgt[0]), 4), round(float(tgt[1]), 4))
    return (
        d.get("decision"),
        sel.get("runner_unum"),
        tgt_r,
        sel.get("classification"),
        ns.get("carrier_fallback_class"),
        d.get("not_eligible_reason"),
    )
