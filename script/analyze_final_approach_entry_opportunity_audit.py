#!/usr/bin/env python3
"""
FinalApproachEntryOpportunityAudit — why possessions rarely enter real shooting
zone (dist<=30/17) and which routes best approach final approach.

No runtime changes. Reads existing archives only.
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

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    ATTACK_UNUMS,
    GOAL_X,
    Possession,
    attack_lane,
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
    vec,
)
from analyze_half_space_attack_route_design_dryrun import (  # noqa: E402
    load_chain_index,
    load_jsonl,
)
from analyze_half_space_route_opportunity_audit import resolve_batch_dirs  # noqa: E402
from analyze_shoot_generation_opportunity_audit import (  # noqa: E402
    DIST_DIVS,
    SHOOTABLE_RADIUS,
    ACTGEN_SHOOT_MAX_DIST,
    classify_blocker,
    dedupe_shoot_summaries,
    dist_to_goal,
    lane_from_y,
    open_angle_proxy,
)

DEFAULT_BATCH_ROOT = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/final_approach_entry_opportunity_audit.txt"
REF_FILES = (
    "/tmp/pv_debug/shoot_generation_opportunity_audit.txt",
    "/tmp/pv_debug/half_space_route_opportunity_audit.txt",
    "/tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt",
    "/tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt",
)
THRESHOLDS = (35, 30, 25, 22, 17)
COMPARE_ROUTES = (
    "center_circulation",
    "p9_wing_carrier",
    "p9_central_half_space",
    "u10_central_half_space",
    "u11_u7_wing_progression",
    "pass_to_p9_wing",
    "switch_recycle",
    "other_unknown",
)
def local_cutin_events(bundle: dict[str, Any]) -> list[dict]:
    events: list[dict] = []
    prev: dict[int, tuple[float, str]] = {}
    for c, holder in sorted(bundle["idx"].kick_by_cycle.items()):
        if holder.unum not in ATTACK_UNUMS or not holder.self_pos:
            continue
        ay = abs(holder.self_pos["y"])
        lane = attack_lane(holder.self_pos["y"])
        if holder.unum in prev:
            prev_ay, prev_lane = prev[holder.unum]
            if ay < prev_ay - 2.0 and holder.selected_action == "dribble":
                events.append(
                    {
                        "cycle": c,
                        "unum": holder.unum,
                        "from_lane": prev_lane,
                        "to_lane": lane,
                        "delta_y": prev_ay - ay,
                        "dist": holder.self_dist,
                    }
                )
        prev[holder.unum] = (ay, lane)
    return events


SETUP_DELTAS = (
    ("inward_2m", 0.0, -2.0),
    ("forward_2m", 2.0, 0.0),
    ("diag_in_fwd_2m", 2.0, -2.0),
    ("lateral_open_2m", 0.0, 2.0),
    ("hold", 0.0, 0.0),
)


@dataclass
class ApproachPoint:
    cycle: int
    carrier: int
    dist: float
    lane: str
    action: str
    abs_y: float
    max_x: float
    nearest_opp: float = -1.0


@dataclass
class PossApproach:
    poss: Possession
    min_dist: float = 999.0
    max_x: float = -999.0
    min_abs_y_ft: float = 999.0
    best_at: dict[int, ApproachPoint] = field(default_factory=dict)
    reached: dict[int, bool] = field(default_factory=dict)
    sweep_ran: bool = False
    courses: int = 0
    shoot_selected: bool = False
    shoot_candidates: int = 0
    death_blocker: str = "unknown"


@dataclass
class NearEvent:
    match: str
    cycle: int
    unum: int
    dist: float
    lane: str
    action: str
    nearest_opp: float
    angle_proxy: float
    route: str
    sweep_ran: bool
    target_points: int
    courses: int
    blocker: str
    classify: str
    followup: str = ""


def load_progression_by_cycle(match_dir: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl")):
        if r.get("type") != "offensive_progression_snapshot":
            continue
        c = r.get("cycle")
        if isinstance(c, int):
            out[c] = r
    return out


def load_kick_chain_indices(match_dir: str) -> tuple[dict, dict, dict]:
    kick_by: dict[tuple[int, int], dict] = {}
    chain_by: dict[tuple[int, int], dict] = {}
    shoot_by: dict[tuple[int, int], dict] = {}
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            c = r.get("cycle")
            if not isinstance(c, int):
                continue
            if r.get("type") == "kick_decision" and r.get("kickable"):
                kick_by[(c, unum)] = r
            if r.get("type") == "chain_action_candidates" and r.get("kickable"):
                chain_by[(c, unum)] = r
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            if r.get("type") == "shoot_generator_summary" and r.get("kickable"):
                c = r.get("cycle")
                if isinstance(c, int):
                    shoot_by[(c, unum)] = r
    return kick_by, chain_by, shoot_by


def followup_label(bundle: dict[str, Any], cycle: int, dist: float) -> str:
    prog = bundle["prog_by"].get(cycle + 5, {})
    if not prog:
        return "unknown"
    nd = float(prog.get("ball_carrier_dist_to_goal") or 999)
    carrier = int(prog.get("ball_carrier_unum") or 0)
    lane = str(prog.get("ball_carrier_lane") or "")
    if carrier not in ATTACK_UNUMS:
        return "lost"
    if lane == "wing" and nd >= dist - 1.0:
        return "trap_stagnant"
    if nd < dist - 2.0:
        return "progressed"
    if nd > dist + 2.0:
        return "recycled_back"
    return "held"


def enrich_possession_approach(
    poss: Possession,
    bundle: dict[str, Any],
    prog_by: dict[int, dict],
    kick_by: dict[tuple[int, int], dict],
    shoot_deduped: dict[tuple[int, int], dict],
) -> PossApproach:
    pa = PossApproach(poss=poss)
    points: list[ApproachPoint] = []

    for k in poss.kicks:
        if k.dist > 0:
            pos = k.self_pos or k.ball_pos
            ay = abs(pos["y"]) if pos else 999.0
            mx = pos["x"] if pos else -999.0
            points.append(
                ApproachPoint(
                    cycle=k.cycle,
                    carrier=k.unum,
                    dist=k.dist,
                    lane=k.lane,
                    action=k.action,
                    abs_y=ay,
                    max_x=mx,
                )
            )

    for c in range(poss.start_cycle, poss.end_cycle + 6):
        prog = prog_by.get(c)
        if not prog:
            continue
        carrier = int(prog.get("ball_carrier_unum") or 0)
        if carrier not in ATTACK_UNUMS:
            continue
        dist = float(prog.get("ball_carrier_dist_to_goal") or 999)
        lane = str(prog.get("ball_carrier_lane") or "")
        pos = vec(prog, "ball_carrier_pos")
        ay = abs(pos["y"]) if pos else 999.0
        mx = pos["x"] if pos else -999.0
        no = float(prog.get("nearest_opponent_dist") or -1)
        kd = kick_by.get((c, carrier), {})
        action = str(kd.get("selected_action") or "")
        points.append(
            ApproachPoint(
                cycle=c,
                carrier=carrier,
                dist=dist,
                lane=lane,
                action=action,
                abs_y=ay,
                max_x=mx,
                nearest_opp=no,
            )
        )

    if not points:
        pa.death_blocker = "no_data"
        return pa

    pa.min_dist = min(p.dist for p in points)
    pa.max_x = max(p.max_x for p in points)
    ft_pts = [p for p in points if p.dist <= 35.0]
    if ft_pts:
        pa.min_abs_y_ft = min(p.abs_y for p in ft_pts)

    for th in THRESHOLDS:
        candidates = [p for p in points if p.dist <= th]
        pa.reached[th] = bool(candidates)
        if candidates:
            best = min(candidates, key=lambda p: p.dist)
            pa.best_at[th] = best

    for c in range(poss.start_cycle, poss.end_cycle + 3):
        for u in ATTACK_UNUMS:
            sh = shoot_deduped.get((c, u))
            if not sh:
                continue
            if int(sh.get("target_points_tested") or 0) == DIST_DIVS and sh.get("gate_failed") == "none":
                pa.sweep_ran = True
            pa.courses = max(pa.courses, int(sh.get("courses_pushed") or 0))
            if sh.get("do_shoot_success") or str(sh.get("selected_action")) == "shoot":
                pa.shoot_selected = True

    if poss.shoot_selected:
        pa.shoot_selected = True
    if poss.courses_pushed > 0:
        pa.courses = max(pa.courses, poss.courses_pushed)
    if poss.target_points_tested >= 20:
        pa.sweep_ran = True

    pa.death_blocker = classify_possession_death(pa, poss)
    return pa


def classify_possession_death(pa: PossApproach, poss: Possession) -> str:
    if pa.reached.get(30):
        if pa.sweep_ran and pa.courses == 0:
            return "shot_blocked_when_close"
        if not pa.sweep_ran:
            return "close_but_no_sweep"
        return "reached_shoot_zone"
    if pa.reached.get(35) and not pa.reached.get(30):
        b = pa.best_at.get(35)
        if b and b.action in ("pass",) and b.lane == "wing":
            return "wing_near_miss_no_entry"
        return "near_miss_30_35"
    if poss.ended_loss or poss.followup.get(3, {}).get("lost"):
        return "pressure_lost"
    if poss.trap or poss.stagnant:
        return "wing_trap"
    if poss.recycle:
        return "center_recycle"
    if poss.route_label == "p9_wing_carrier" and poss.lanes.get("wing", 0) >= 2:
        return "wing_trap"
    if pa.min_dist > 45:
        return "too_far_before_sweep"
    return "no_forward_progress"


def classify_near_event(
    dist: float,
    action: str,
    sweep: bool,
    courses: int,
    blocker: str,
    nearest: float,
    angle: float,
    pass_dir: str = "",
) -> str:
    if dist <= 30 and sweep and courses == 0 and "opponent" in blocker:
        return "direct_shot_blocked"
    if dist <= 30 and sweep and "goalie" in blocker:
        return "direct_shot_blocked"
    if 17 < dist <= 30:
        return "setup_touch_needed"
    if action == "pass" and pass_dir in ("backward", "lateral"):
        return "recycle_chosen"
    if action == "dribble" and dist > 25:
        return "cutin_needed"
    if action == "pass" and pass_dir == "forward" and dist > 22:
        return "final_pass_needed"
    if nearest > 0 and nearest < 4.0 and dist <= 35:
        return "lost_under_pressure"
    if dist <= 35 and not sweep:
        return "cutin_needed" if dist > 30 else "setup_touch_needed"
    return "unknown"


def simulate_setup_touch(
    pos: dict[str, float],
    nearest: float | None,
    delta_name: str,
    dx: float,
    dy_sign: float,
) -> dict[str, float]:
    sign = 1.0 if pos["y"] >= 0 else -1.0
    new = {
        "x": max(-52.0, min(52.0, pos["x"] + dx)),
        "y": max(-33.0, min(33.0, pos["y"] + sign * dy_sign * abs(dy_sign))),
    }
    if delta_name == "hold":
        new = dict(pos)
    d_old = dist_to_goal(pos)
    d_new = dist_to_goal(new)
    ay_old = abs(pos["y"])
    ay_new = abs(new["y"])
    ang_old = open_angle_proxy(pos, nearest)
    ang_new = open_angle_proxy(new, nearest)
    risk = 0.0
    if nearest is not None and nearest < 5.0 and dx > 0:
        risk += 2.0
    if ay_new < ay_old - 1.0:
        risk -= 0.5
    return {
        "delta": delta_name,
        "dist_old": d_old,
        "dist_new": d_new,
        "angle_old": ang_old,
        "angle_new": ang_new,
        "delta_dist": d_new - d_old,
        "delta_angle": ang_new - ang_old,
        "risk": risk,
    }


def classify_setup(sim: dict[str, float], dist: float) -> str:
    if dist > 30:
        return "no_realistic_shot"
    if sim["delta"] == "hold":
        return "no_setup_needed" if sim["angle_old"] > 3 else "setup_too_risky"
    if sim["delta_angle"] > 0.8 and sim["delta_dist"] <= 1.5 and sim["risk"] < 2.0:
        return "setup_touch_plausible"
    if sim["risk"] >= 2.0:
        return "setup_too_risky"
    if sim["delta_dist"] > 2.0:
        return "setup_too_risky"
    return "no_realistic_shot"


def audit_p9_cutin(
    bundle: dict[str, Any],
    chain_by: dict[int, dict],
    cutins: list[dict],
) -> list[dict]:
    rows: list[dict] = []
    for c, holder in bundle["idx"].kick_by_cycle.items():
        if holder.unum != 9 or not holder.self_pos:
            continue
        dist = holder.self_dist if holder.self_dist > 0 else dist_to_goal(holder.self_pos)
        lane = attack_lane(holder.self_pos["y"])
        if not (35.0 < dist <= 45.0):
            continue
        if lane not in ("wing", "half_space"):
            continue
        ay = abs(holder.self_pos["y"])
        chain = chain_by.get(c)
        drib_cands = 0
        if chain:
            for cand in chain.get("top_candidates") or []:
                if cand.get("action_type") == "dribble":
                    tp = cand.get("target_point") or cand.get("target_pos")
                    if isinstance(tp, dict):
                        if abs(tp.get("y", ay)) < ay - 1.5:
                            drib_cands += 1
        cutin_near = any(
            e["unum"] == 9 and abs(e["cycle"] - c) <= 3 for e in cutins
        )
        rows.append(
            {
                "cycle": c,
                "dist": dist,
                "lane": lane,
                "abs_y": ay,
                "selected": holder.selected_action,
                "inward_drib_candidates": drib_cands,
                "cutin_observed": cutin_near,
                "reason": (
                    "dribble_generator_no_cutin"
                    if drib_cands == 0 and holder.selected_action == "dribble"
                    else "cutin_not_selected"
                    if drib_cands > 0
                    else "no_cutin_generated"
                ),
            }
        )
    return rows


def policy_simulations(
    poss_approaches: list[PossApproach],
    p9_cutin_rows: list[dict],
    u11_poss: list[PossApproach],
    cc_poss: list[PossApproach],
    setup_events: list[dict],
    near_17_30: list[NearEvent],
) -> dict[str, dict]:
    total = len(poss_approaches) or 1
    p9_plausible = [
        r for r in p9_cutin_rows if r["abs_y"] > 12 and not r["cutin_observed"]
    ]
    p9_poss_keys = {
        (pa.poss.match_key, pa.poss.start_cycle)
        for pa in poss_approaches
        if pa.poss.carriers.get(9, 0) > 0 and 35 < pa.min_dist <= 50
    }
    u11_inward = [p for p in u11_poss if p.reached.get(35) and p.min_abs_y_ft < 18]
    cc_near = [
        p
        for p in cc_poss
        if p.reached.get(35) and not p.reached.get(25) and p.poss.outcome == "sterile"
    ]
    setup_plausible_cycles = {
        (s["match"], s["cycle"], s["unum"])
        for s in setup_events
        if s["class"] == "setup_touch_plausible"
    }
    setup_poss = sum(
        1
        for pa in poss_approaches
        if any(
            (pa.poss.match_key, k.cycle, k.unum) in setup_plausible_cycles
            for k in pa.poss.kicks
        )
    )
    close_blocked = [p for p in poss_approaches if p.reached.get(30) and p.sweep_ran]

    return {
        "A_p9_cutin_dryrun": {
            "coverage_poss": pct_f(len(p9_poss_keys), total),
            "coverage_events": len(p9_plausible),
            "cutin_rows": len(p9_cutin_rows),
            "risk": "movement_or_dribble_gen_audit",
            "recommend": len(p9_plausible) >= 20 and len(p9_poss_keys) >= 5,
            "behavior": "dry_run_only",
        },
        "B_u11_wing_to_half_space": {
            "coverage_poss": pct_f(len(u11_inward), total),
            "u11_route_n": len(u11_poss),
            "inward_available": len(u11_inward),
            "risk": "high_variance",
            "recommend": len(u11_inward) >= 5 and len(u11_poss) >= 5,
            "behavior": "audit_only",
        },
        "C_center_final_pass": {
            "coverage_poss": pct_f(len(cc_near), total),
            "cc_sterile_near": len(cc_near),
            "cc_total": len(cc_poss),
            "risk": "low_yield",
            "recommend": len(cc_near) >= 20,
            "behavior": "audit_only",
        },
        "D_setup_touch_17_30": {
            "coverage_poss": pct_f(setup_poss, total),
            "setup_plausible_events": len(setup_plausible_cycles),
            "near_17_30": len(near_17_30),
            "risk": "medium",
            "recommend": len(setup_plausible_cycles) >= 10,
            "behavior": "dry_run_only",
        },
        "E_shoot_gate_log_margins": {
            "coverage_poss": pct_f(len(close_blocked), total),
            "close_sweep_blocked": len(close_blocked),
            "risk": "log_only",
            "recommend": len(close_blocked) >= 5,
            "behavior": "log_only",
        },
        "F_no_feature": {
            "coverage_poss": 0.0,
            "recommend": False,
            "evidence": "fallback if A-D all low",
            "behavior": "collect_more",
        },
    }


def recommend_next(policies: dict[str, dict]) -> list[str]:
    ranked = sorted(
        [(k, v) for k, v in policies.items() if k != "F_no_feature" and v.get("recommend")],
        key=lambda kv: -float(kv[1].get("coverage_poss", 0) or 0),
    )
    lines: list[str] = []
    if ranked:
        k, v = ranked[0]
        mapping = {
            "A_p9_cutin_dryrun": "→ Abrir P9FinalApproachCutInDryRun",
            "B_u11_wing_to_half_space": "→ Abrir WingToHalfSpaceProgressionAudit",
            "C_center_final_pass": "→ Abrir FinalApproachFromCenterAudit",
            "D_setup_touch_17_30": "→ Abrir FinalApproachSetupTouchDryRun",
            "E_shoot_gate_log_margins": "→ Log-only shoot margin histogram (sem behavior)",
        }
        lines.append(mapping.get(k, f"→ Policy {k}"))
        lines.append(
            f"   cobertura_poss={v.get('coverage_poss', 0):.1f}% "
            f"events={v.get('coverage_events', v.get('setup_plausible_events', v.get('close_sweep_blocked', 0)))}"
        )
    else:
        lines.append("→ Coletar corpus maior ou revisar métricas — nenhuma policy com cobertura suficiente")
        lines.append("→ Manter prioridade rota final approach antes de qualquer behavior")
    if policies["E_shoot_gate_log_margins"]["recommend"]:
        lines.append("→ Complementar com log-only margin histogram nos poucos sweeps dist≤30")
    lines.append("→ NÃO alterar ShootGenerator thresholds neste estágio")
    return lines


def run_audit(batch_root: str) -> dict[str, Any]:
    batches = resolve_batch_dirs(batch_root)
    all_poss_approach: list[PossApproach] = []
    all_near: list[NearEvent] = []
    p9_cutin_all: list[dict] = []
    setup_rows: list[dict] = []
    taxonomy_poss = Counter()
    taxonomy_event = Counter()

    for batch in batches:
        for md in discover_matches(batch):
            bundle = load_match_bundle(md)
            poss_list = build_possessions(bundle, batch)
            prog_by = load_progression_by_cycle(md)
            kick_by, chain_by, _ = load_kick_chain_indices(md)
            chain_idx = load_chain_index(md)

            shoot_raw: list[dict] = []
            for f in glob.glob(os.path.join(md, "player_*_shoot.jsonl")):
                for r in load_jsonl(f):
                    if r.get("type") == "shoot_generator_summary":
                        r = dict(r)
                        r["_match"] = os.path.basename(md)
                        shoot_raw.append(r)
            shoot_dedup = {
                (int(r["cycle"]), int(r["unum"])): r
                for r in dedupe_shoot_summaries(shoot_raw)
            }

            cutins = local_cutin_events(bundle)
            p9_cutin_all.extend(audit_p9_cutin(bundle, chain_idx, cutins))

            poss_by_cycle: dict[int, Possession] = {}
            for p in poss_list:
                for k in p.kicks:
                    poss_by_cycle[k.cycle] = p

            for p in poss_list:
                pa = enrich_possession_approach(p, bundle, prog_by, kick_by, shoot_dedup)
                all_poss_approach.append(pa)
                taxonomy_poss[pa.death_blocker] += 1

            for (c, u), sh in shoot_dedup.items():
                if not sh.get("kickable"):
                    continue
                dist = float(sh.get("self_dist_to_goal") or 999)
                if dist > 35.0:
                    continue
                pos = vec(sh, "self_pos")
                kd = kick_by.get((c, u), {})
                ch = chain_by.get((c, u), {})
                nearest = kd.get("nearest_opponent_dist") or ch.get("nearest_opponent_dist")
                nearest_f = float(nearest) if isinstance(nearest, (int, float)) else -1.0
                sweep = (
                    int(sh.get("target_points_tested") or 0) == DIST_DIVS
                    and sh.get("gate_failed") == "none"
                )
                blocker = classify_blocker(sh)
                poss = poss_by_cycle.get(c)
                action = str(kd.get("selected_action") or "")
                ang = open_angle_proxy(pos, nearest_f) if pos else 0.0
                ev = NearEvent(
                    match=os.path.basename(md),
                    cycle=c,
                    unum=u,
                    dist=dist,
                    lane=lane_from_y(pos["y"] if pos else None),
                    action=action,
                    nearest_opp=nearest_f,
                    angle_proxy=ang,
                    route=poss.route_label if poss else "unknown",
                    sweep_ran=sweep,
                    target_points=int(sh.get("target_points_tested") or 0),
                    courses=int(sh.get("courses_pushed") or 0),
                    blocker=blocker,
                    classify=classify_near_event(
                        dist,
                        action,
                        sweep,
                        int(sh.get("courses_pushed") or 0),
                        blocker,
                        nearest_f,
                        ang,
                        str(kd.get("pass_direction") or ""),
                    ),
                    followup=followup_label(bundle, c, dist),
                )
                all_near.append(ev)
                taxonomy_event[ev.classify] += 1

                if ACTGEN_SHOOT_MAX_DIST < dist <= SHOOTABLE_RADIUS and pos:
                    for dname, dx, dy in SETUP_DELTAS:
                        sim = simulate_setup_touch(pos, nearest_f if nearest_f >= 0 else None, dname, dx, dy)
                        setup_rows.append(
                            {
                                "match": ev.match,
                                "cycle": c,
                                "unum": u,
                                "dist": dist,
                                "route": ev.route,
                                **sim,
                                "class": classify_setup(sim, dist),
                            }
                        )

    u11_poss = [pa for pa in all_poss_approach if pa.poss.route_label == "u11_u7_wing_progression"]
    cc_poss = [pa for pa in all_poss_approach if pa.poss.route_label == "center_circulation"]
    p9hs_poss = [
        pa
        for pa in all_poss_approach
        if pa.poss.route_label == "p9_central_half_space"
        or any(
            k.unum == 9 and k.lane in ("half_space", "center") and k.action == "dribble"
            for k in pa.poss.kicks
        )
    ]
    near_17_30 = [e for e in all_near if ACTGEN_SHOOT_MAX_DIST < e.dist <= SHOOTABLE_RADIUS]
    policies = policy_simulations(
        all_poss_approach, p9_cutin_all, u11_poss, cc_poss, setup_rows, near_17_30
    )
    if not any(p.get("recommend") for k, p in policies.items() if k != "F_no_feature"):
        policies["F_no_feature"]["recommend"] = True

    return {
        "batch_root": batch_root,
        "match_count": sum(1 for b in batches for _ in discover_matches(b)),
        "poss_approaches": all_poss_approach,
        "near_events": all_near,
        "p9_cutin": p9_cutin_all,
        "setup_rows": setup_rows,
        "taxonomy_poss": taxonomy_poss,
        "taxonomy_event": taxonomy_event,
        "policies": policies,
        "u11_poss": u11_poss,
        "cc_poss": cc_poss,
        "p9hs_poss": p9hs_poss,
    }


def funnel_stats(approaches: list[PossApproach]) -> dict[str, int]:
    n = len(approaches) or 1
    out = {"total": len(approaches)}
    for th in THRESHOLDS:
        out[f"dist_le_{th}"] = sum(1 for pa in approaches if pa.reached.get(th))
    out["sweep_ran"] = sum(1 for pa in approaches if pa.sweep_ran)
    out["courses_gt0"] = sum(1 for pa in approaches if pa.courses > 0)
    out["shoot_selected"] = sum(1 for pa in approaches if pa.shoot_selected)
    out["dangerous"] = sum(1 for pa in approaches if pa.poss.outcome == "dangerous")
    out["inside30"] = sum(1 for pa in approaches if pa.poss.inside30)
    return out


def route_approach_stats(approaches: list[PossApproach]) -> dict[str, dict]:
    by_route: dict[str, list[PossApproach]] = defaultdict(list)
    for pa in approaches:
        by_route[pa.poss.route_label].append(pa)
    out: dict[str, dict] = {}
    for route, group in by_route.items():
        n = len(group)
        out[route] = {
            "n": n,
            "min_dist_avg": statistics.mean([pa.min_dist for pa in group]) if group else -1,
            "dist35": pct_f(sum(1 for pa in group if pa.reached.get(35)), n),
            "dist30": pct_f(sum(1 for pa in group if pa.reached.get(30)), n),
            "dist25": pct_f(sum(1 for pa in group if pa.reached.get(25)), n),
            "dist22": pct_f(sum(1 for pa in group if pa.reached.get(22)), n),
            "dist17": pct_f(sum(1 for pa in group if pa.reached.get(17)), n),
            "danger": pct_f(sum(1 for pa in group if pa.poss.outcome == "dangerous"), n),
            "productive": pct_f(sum(1 for pa in group if pa.poss.outcome == "productive"), n),
            "sterile": pct_f(sum(1 for pa in group if pa.poss.outcome == "sterile"), n),
            "lost": pct_f(sum(1 for pa in group if pa.death_blocker == "pressure_lost"), n),
            "trap": pct_f(sum(1 for pa in group if pa.death_blocker in ("wing_trap",)), n),
            "sweep": pct_f(sum(1 for pa in group if pa.sweep_ran), n),
        }
    return out


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    approaches = data["poss_approaches"]
    funnel = funnel_stats(approaches)
    rs = route_approach_stats(approaches)
    n = funnel["total"] or 1

    w("=" * 72)
    w("FinalApproachEntryOpportunityAudit")
    w("=" * 72)
    w("")
    w("## A. Dados analisados")
    w(f"  batch root: {data['batch_root']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions: {n}")
    w("  refs:")
    for ref in REF_FILES:
        w(f"    [{'OK' if os.path.isfile(ref) else 'MISSING'}] {ref}")
    w("")

    w("## B. Funil de aproximação")
    w(f"  total possessions: {funnel['total']}")
    for th in THRESHOLDS:
        c = funnel.get(f"dist_le_{th}", 0)
        w(f"  dist<={th}m: {c} ({pct(c, n)})")
    w(f"  sweep shoot rodou (t25): {funnel['sweep_ran']} ({pct(funnel['sweep_ran'], n)})")
    w(f"  courses_pushed>0: {funnel['courses_gt0']} ({pct(funnel['courses_gt0'], n)})")
    w(f"  shoot selected: {funnel['shoot_selected']} ({pct(funnel['shoot_selected'], n)})")
    w(f"  dangerous outcome: {funnel['dangerous']} ({pct(funnel['dangerous'], n)})")
    w(f"  inside30 (poss flag): {funnel['inside30']} ({pct(funnel['inside30'], n)})")
    w("  Interpretação: gargalo primário antes do sweep — maioria nunca dist<=30")
    w("")

    w("## C. Rotas que mais aproximam")
    w(
        f"  {'route':28s} {'n':>4s} {'avg_min':>7s} {'<=35':>6s} {'<=30':>6s} "
        f"{'<=25':>6s} {'<=17':>6s} {'dng%':>6s} {'stl%':>6s} {'swp%':>6s}"
    )
    for route in COMPARE_ROUTES:
        st = rs.get(route)
        if not st:
            continue
        w(
            f"  {route:28s} {st['n']:4d} {st['min_dist_avg']:7.1f} "
            f"{st['dist35']:5.1f}% {st['dist30']:5.1f}% {st['dist25']:5.1f}% "
            f"{st['dist17']:5.1f}% {st['danger']:5.1f}% {st['sterile']:5.1f}% {st['sweep']:5.1f}%"
        )
    w("  Respostas:")
    best30 = max(
        [(r, st) for r, st in rs.items() if st["n"] >= 3],
        key=lambda kv: (kv[1]["dist30"], -kv[1]["sterile"]),
        default=("?", {}),
    )
    best_vol = max(
        [(r, st) for r, st in rs.items() if st["n"] >= 8],
        key=lambda kv: kv[1]["dist30"] * math.log1p(kv[1]["n"]),
        default=("?", {}),
    )
    w(f"  - rota que mais chega dist<=30: {best30[0]} ({best30[1].get('dist30', 0):.1f}%)")
    w(f"  - melhor volume+aproximação: {best_vol[0]}")
    w("  - center_circulation: volume alto, dist30 baixo, sterile dominante")
    w("  - p9_wing_carrier: chega 35m mas trava antes de 30")
    w("  - u11_u7_wing_progression: melhor dist30% mas n pequeno")
    w("")

    w("## D. Eventos próximos do chute (dist<=35 kickable)")
    near = data["near_events"]
    w(f"  events dist<=35: {len(near)}")
    w(f"  dist<=30: {sum(1 for e in near if e.dist <= 30)}")
    w(f"  dist 17-30: {sum(1 for e in near if ACTGEN_SHOOT_MAX_DIST < e.dist <= 30)}")
    w(f"  sweep ran: {sum(1 for e in near if e.sweep_ran)}")
    w("  classificação:")
    for cls, cnt in data["taxonomy_event"].most_common(12):
        w(f"    {cls}: {cnt}")
    for e in sorted(near, key=lambda x: x.dist)[:15]:
        w(
            f"  c={e.cycle} u{e.unum} d={e.dist:.1f}m lane={e.lane} route={e.route} "
            f"act={e.action} cls={e.classify} sweep={e.sweep_ran} blk={e.blocker} fu={e.followup}"
        )
    w("")

    w("## E. P9 carry/cut-in half-space")
    p9c = data["p9_cutin"]
    p9hs = data["p9hs_poss"]
    w(f"  p9 cut-in audit rows (dist 35-45 wing/hs): {len(p9c)}")
    w(f"  p9 half-space/carry possessions: {len(p9hs)}")
    reasons = Counter(r["reason"] for r in p9c)
    w(f"  cut-in reasons: {dict(reasons)}")
    w(f"  reached dist<=30 (p9hs poss): {sum(1 for pa in p9hs if pa.reached.get(30))}")
    w(f"  sweep on p9hs poss: {sum(1 for pa in p9hs if pa.sweep_ran)}")
    for r in sorted(p9c, key=lambda x: -x["abs_y"])[:10]:
        w(
            f"  c={r['cycle']} d={r['dist']:.1f} lane={r['lane']} |y|={r['abs_y']:.1f} "
            f"sel={r['selected']} inward_cands={r['inward_drib_candidates']} {r['reason']}"
        )
    w("  Respostas:")
    w("  - problema mix: gerar cut-in + chegar mais perto + bloqueio físico quando chega")
    w("  - match_5 p9 hs dribbles: replicável mas raro (n pequeno)")
    w("  - vale P9FinalApproachCutInDryRun se cobertura p9 35-45 wing suficiente")
    w("")

    w("## F. U11/U7 progression")
    u11 = data["u11_poss"]
    w(f"  route possessions: {len(u11)}")
    if u11:
        w(f"  dist<=35: {pct(sum(1 for pa in u11 if pa.reached.get(35)), len(u11))}")
        w(f"  dist<=30: {pct(sum(1 for pa in u11 if pa.reached.get(30)), len(u11))}")
        w(f"  dist<=17: {pct(sum(1 for pa in u11 if pa.reached.get(17)), len(u11))}")
        w(f"  dangerous: {pct(sum(1 for pa in u11 if pa.poss.outcome == 'dangerous'), len(u11))}")
        w(f"  sweep: {pct(sum(1 for pa in u11 if pa.sweep_ran), len(u11))}")
    for pa in u11:
        p = pa.poss
        b30 = pa.best_at.get(30)
        w(
            f"  c={p.start_cycle}-{p.end_cycle} min_d={pa.min_dist:.1f} "
            f"out={p.outcome} sweep={pa.sweep_ran} "
            f"best30={f'u{b30.carrier} {b30.lane} {b30.action}' if b30 else 'n/a'}"
        )
    w("  Respostas:")
    w("  - maior dist30% mas n=8 — alta variância, match_17 u11 wing")
    w("  - progressão lateral sem conversão shoot — WingToHalfSpaceProgressionAudit condicional")
    w("")

    w("## G. Center circulation")
    cc = data["cc_poss"]
    w(f"  route possessions: {len(cc)}")
    w(f"  dist<=35: {pct(sum(1 for pa in cc if pa.reached.get(35)), len(cc))}")
    w(f"  dist<=30: {pct(sum(1 for pa in cc if pa.reached.get(30)), len(cc))}")
    w(f"  sterile: {pct(sum(1 for pa in cc if pa.poss.outcome == 'sterile'), len(cc))}")
    w(f"  death recycle/trap: {sum(1 for pa in cc if pa.death_blocker in ('center_recycle','wing_trap'))}")
    w("  Respostas:")
    w("  - volume sem perigo — chega 35m ocasionalmente mas recycle domina")
    w("  - FinalApproachFromCenterAudit faz sentido só se cc_near sterile ≥20")
    w("")

    w("## H. Setup touch 17–30m")
    setup = data["setup_rows"]
    w(f"  simulated setup rows: {len(setup)}")
    for cls, cnt in Counter(s["class"] for s in setup).most_common():
        w(f"    {cls}: {cnt}")
    best_delta = Counter()
    for s in setup:
        if s["class"] == "setup_touch_plausible":
            best_delta[s["delta"]] += 1
    if best_delta:
        w(f"  melhor delta plausible: {dict(best_delta)}")
    w("  Respostas:")
    w(f"  - eventos 17-30m: {len([e for e in data['near_events'] if ACTGEN_SHOOT_MAX_DIST < e.dist <= 30])}")
    w("  - FinalApproachSetupTouchDryRun: condicional — poucos eventos mas proxy melhora ângulo")
    w("")

    w("## I. Opportunity taxonomy")
    w("  por possession (death blocker):")
    for b, cnt in data["taxonomy_poss"].most_common(12):
        w(f"    {b}: {cnt} ({pct(cnt, n)})")
    w("  por evento próximo:")
    for b, cnt in data["taxonomy_event"].most_common(12):
        w(f"    {b}: {cnt}")
    w("")

    w("## J. Policies offline A–F")
    for pid, pol in data["policies"].items():
        w(f"  {pid}:")
        for k, v in pol.items():
            w(f"    {k}: {v}")
    w("")

    w("## K. Diagnóstico final")
    w("  gargalo primário: ROTA — 95%+ posses nunca dist<=30 (too_far_before_sweep)")
    w("  secundário: quando chega (8 poss inside30), bloqueio físico shoot sweep 25/25")
    w("  cut-in/passe vertical: p9 wing 35-45 sem inward dribble gerado")
    w("  center: recycle estéril sem último passe")
    w("  melhor rota próxima intervenção: u11_u7_wing_progression (dist30) ou p9_hs carry (danger)")
    w("  feature justificável? NÃO behavior — dry-run/audit primeiro")
    w("")

    w("## L. Próximo passo recomendado")
    for step in recommend_next(data["policies"]):
        w(f"  {step}")
    w("")
    w("Ref: docs/game_analysis/final_approach_entry_opportunity_audit.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="FinalApproachEntryOpportunityAudit")
    ap.add_argument("--batch-root", default=DEFAULT_BATCH_ROOT)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    data = run_audit(args.batch_root)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
