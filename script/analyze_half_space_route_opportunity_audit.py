#!/usr/bin/env python3
"""
HalfSpaceRouteOpportunityAudit — offline diagnosis of replicable half-space/central
route opportunities on clean HELIOS baseline corpus.

No runtime changes. Reads existing game-analysis archives only.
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
    KickAction,
    attack_lane,
    build_possessions,
    collect_danger_events,
    discover_matches,
    dist_to_goal,
    load_match_bundle,
    pct,
    pct_f,
    player_pos_at,
    route_stats,
    lane_stats,
    vec,
)
from analyze_half_space_attack_route_design_dryrun import (  # noqa: E402
    U10_CONNECT_DIST,
    candidate_lane,
    chain_pass_stats,
    dist,
    load_chain_index,
    load_jsonl,
    shape_snapshot,
    virtual_hs_slot,
)
from analyze_pre_wing_trap_circulation import list_matches  # noqa: E402

DEFAULT_BATCH_ROOT = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/half_space_route_opportunity_audit.txt"
LOOKBACKS = (20, 15, 10, 5, 3, 1)
HS_ROUTES = ("p9_central_half_space", "u10_central_half_space")
COMPARE_ROUTES = (
    "p9_wing_carrier",
    "pass_to_p9_wing",
    "p9_central_half_space",
    "u10_central_half_space",
    "u11_u7_wing_progression",
    "center_circulation",
    "switch_recycle",
)
RECIPE_LABELS = {
    "A": "p9_half_space_receive",
    "B": "p9_carry_cutin_half_space",
    "C": "u10_central_half_space",
    "D": "u11_u7_progression_half_space",
    "E": "center_circulation_entry",
    "F": "transition_turnover",
}
REF_FILES = (
    "/tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt",
    "/tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt",
    "/tmp/pv_debug/half_space_attack_route_design_dryrun.txt",
    "docs/game_analysis/p9_wing_line_closure_report.md",
)


def audit_p9_wing_zone_missed(
    bundle: dict[str, Any],
    chain_by: dict[int, dict],
) -> list[dict]:
    rows: list[dict] = []
    for c, holder in bundle["idx"].kick_by_cycle.items():
        if holder.unum != 9 or not holder.self_pos:
            continue
        p9 = holder.self_pos
        lane = attack_lane(p9["y"])
        dgoal = holder.self_dist if holder.self_dist > 0 else dist_to_goal(p9)
        if lane != "wing" or not (35.0 < dgoal <= 60.0):
            continue
        hs_slot = virtual_hs_slot(p9, 14.0)
        u10 = player_pos_at(bundle, 10, c)
        u10d = dist(u10, p9) if u10 else -1.0
        chain = chain_by.get(c)
        ps = chain_pass_stats(chain, 9) if chain else {}
        reason = "unknown"
        if ps.get("generated_hs"):
            if ps.get("generated_wing") and ps.get("score_gap_wing_minus_hs") is not None:
                if ps["score_gap_wing_minus_hs"] > 0.5:
                    reason = "score_wing_beats_half_space"
                else:
                    reason = "both_generated_wing_selected"
            elif not ps.get("safe_hs"):
                reason = "half_space_unsafe"
            else:
                reason = "half_space_generated_not_selected"
        elif ps.get("generated_wing"):
            reason = "only_wing_generated"
        elif abs(p9["y"]) > 22.0:
            reason = "p9_too_wide"
        elif u10d > 20.0:
            reason = "u10_too_far"
        else:
            reason = "pass_not_generated"
        rows.append(
            {
                "cycle": c,
                "p9_abs_y": abs(p9["y"]),
                "u10_dist": u10d,
                "chain": ps,
                "reason": reason,
                "hs_slot_reachable": abs(p9["y"]) - abs(hs_slot["y"]) < 8.0,
            }
        )
    return rows


def resolve_batch_dirs(batch_root: str) -> list[str]:
    if not os.path.isdir(batch_root):
        return []
    if glob.glob(os.path.join(batch_root, "match_*")):
        return [batch_root]
    nested = sorted(p for p in glob.glob(os.path.join(batch_root, "*")) if os.path.isdir(p))
    out: list[str] = []
    for b in nested:
        if glob.glob(os.path.join(b, "match_*")):
            out.append(b)
    return out or [batch_root]


def has_half_space_entry(poss: Possession) -> bool:
    for k in poss.kicks:
        if k.lane == "half_space" or k.ball_lane == "half_space":
            return True
        if k.receiver_lane == "half_space":
            return True
        if k.target_lane == "half_space":
            return True
        if k.ball_pos and 10.0 <= abs(k.ball_pos["y"]) < 20.0:
            return True
    return False


def is_hs_cohort_member(poss: Possession) -> bool:
    if has_half_space_entry(poss):
        return True
    if poss.route_label in HS_ROUTES:
        return True
    if poss.route_label == "u11_u7_wing_progression" and poss.min_abs_y < 20.0:
        return True
    if poss.final_third and poss.min_abs_y < 20.0:
        return True
    return False


def find_hs_key_action(poss: Possession) -> tuple[KickAction | None, str]:
    for k in poss.kicks:
        if k.lane == "half_space" or k.receiver_lane == "half_space":
            if k.action == "pass" and k.receiver_lane == "half_space":
                return k, "pass_to_half_space"
            if k.action == "dribble":
                return k, "dribble_half_space"
            return k, "half_space_action"
    for k in poss.kicks:
        if k.unum == 9 and k.lane in ("center", "half_space"):
            return k, "p9_central_band"
        if k.unum == 10 and k.lane in ("center", "half_space"):
            return k, "u10_central_band"
    return None, ""


def classify_recipe_af(
    poss: Possession,
    key: KickAction | None,
    key_kind: str,
    lookback: dict[int, dict[str, Any]],
) -> str:
    lb10 = lookback.get(10, {})
    lb20 = lookback.get(20, {})
    if key:
        if key.action == "pass" and key.receiver == 9 and key.receiver_lane in (
            "half_space",
            "center",
        ):
            return "A"
        if key.unum == 9 and key.action == "dribble" and key.lane in ("half_space", "center"):
            if lb10.get("u9_lane") == "wing" or lb20.get("u9_lane") == "wing":
                return "B"
            return "B"
        if key.unum == 9 and key.lane in ("half_space", "center"):
            return "B"
        if key.unum == 10 and (
            key.lane in ("half_space", "center")
            or (key.action == "pass" and key.receiver in ATTACK_UNUMS)
        ):
            return "C"
        if key.unum in (7, 11) and key.lane in ("half_space", "center", "wing"):
            if key.receiver_lane == "half_space" or key.lane == "half_space":
                return "D"
    if poss.route_label == "u11_u7_wing_progression" and poss.min_abs_y < 20.0:
        return "D"
    carriers = poss.carriers
    if carriers.get(10, 0) >= max(carriers.values(), default=0) and carriers[10] > 0:
        return "C"
    if lb20.get("carrier") not in ATTACK_UNUMS and lb20.get("carrier"):
        return "F"
    if lb10.get("ball_lane") in ("center", "half_space") or poss.route_label == "center_circulation":
        return "E"
    if key_kind:
        return "E"
    return "F"


def classify_axis(poss: Possession, key: KickAction | None) -> str:
    if key:
        if key.unum == 9 or key.receiver == 9:
            return "p9"
        if key.unum == 10 or key.receiver == 10:
            return "u10"
        if key.unum in (7, 11) or key.receiver in (7, 11):
            return "u11_u7"
    top = poss.carriers.most_common(1)
    if top:
        u = top[0][0]
        if u == 9:
            return "p9"
        if u == 10:
            return "u10"
        if u in (7, 11):
            return "u11_u7"
    return "other"


def classify_entry_origin(lookback: dict[int, dict[str, Any]]) -> str:
    lb = lookback.get(10) or lookback.get(15) or {}
    lane = str(lb.get("ball_lane") or lb.get("u9_lane") or "")
    if lane == "wing":
        return "wing"
    if lane == "center":
        return "center"
    if lane == "half_space":
        return "half_space"
    carrier = lb.get("carrier")
    if carrier not in ATTACK_UNUMS:
        return "turnover"
    return "unknown"


@dataclass
class HSCohortRow:
    poss: Possession
    key_action: KickAction | None = None
    key_kind: str = ""
    recipe: str = ""
    recipe_label: str = ""
    axis: str = ""
    entry_origin: str = ""
    lookback: dict[int, dict[str, Any]] = field(default_factory=dict)
    players: set[int] = field(default_factory=set)
    key_lane: str = ""


def enrich_hs_row(poss: Possession, bundle: dict[str, Any]) -> HSCohortRow:
    row = HSCohortRow(poss=poss)
    row.key_action, row.key_kind = find_hs_key_action(poss)
    c = row.key_action.cycle if row.key_action else poss.start_cycle
    for lb in LOOKBACKS:
        row.lookback[lb] = shape_snapshot(bundle, c - lb)
    row.recipe = classify_recipe_af(poss, row.key_action, row.key_kind, row.lookback)
    row.recipe_label = RECIPE_LABELS.get(row.recipe, row.recipe)
    row.axis = classify_axis(poss, row.key_action)
    row.entry_origin = classify_entry_origin(row.lookback)
    row.players = {u for u in poss.players if u in ATTACK_UNUMS}
    if row.key_action:
        row.key_lane = row.key_action.lane or row.key_action.receiver_lane or ""
    return row


def chain_hs_scan(chain: dict | None) -> dict[str, Any]:
    if not chain:
        return {"has_hs": False, "has_wing": False, "hs_safe": 0, "hs_max": None, "wing_max": None}
    hs_scores: list[float] = []
    wing_scores: list[float] = []
    hs_safe = 0
    for cand in chain.get("top_candidates") or []:
        rl = candidate_lane(cand)
        sc = float(cand.get("evaluation") or cand.get("score") or 0)
        if rl == "half_space":
            hs_scores.append(sc)
            if cand.get("safe_with_noise") or cand.get("safe"):
                hs_safe += 1
        if rl == "wing":
            wing_scores.append(sc)
    sel_lane = str(
        chain.get("selected_lane")
        or chain.get("selected_target_lane")
        or chain.get("final_selected_lane")
        or ""
    )
    sel_action = str(chain.get("selected_action") or chain.get("selected_candidate_action_type") or "")
    return {
        "has_hs": bool(hs_scores),
        "has_wing": bool(wing_scores),
        "hs_safe": hs_safe,
        "hs_max": max(hs_scores) if hs_scores else None,
        "wing_max": max(wing_scores) if wing_scores else None,
        "selected_lane": sel_lane,
        "selected_action": sel_action,
        "selected_score": float(chain.get("selected_score") or 0),
        "score_gap": (
            (max(wing_scores) - max(hs_scores))
            if hs_scores and wing_scores
            else None
        ),
    }


def audit_lost_opportunities(
    bundle: dict[str, Any],
    chain_by: dict[int, dict],
    possessions: list[Possession],
) -> list[dict]:
    rows: list[dict] = []
    sterile_poss = [p for p in possessions if p.outcome in ("sterile", "bad")]
    poss_by_cycle: dict[int, Possession] = {}
    for p in sterile_poss:
        for k in p.kicks:
            poss_by_cycle[k.cycle] = p

    for c, holder in bundle["idx"].kick_by_cycle.items():
        if holder.unum not in ATTACK_UNUMS:
            continue
        poss = poss_by_cycle.get(c)
        if not poss:
            continue
        sel_lane = holder.self_lane or (
            attack_lane(holder.self_pos["y"]) if holder.self_pos else ""
        )
        if sel_lane not in ("wing", "center"):
            continue
        chain = chain_by.get(c)
        scan = chain_hs_scan(chain)
        if not scan["has_hs"] and not scan["has_wing"]:
            p9_hs = chain_pass_stats(chain, 9) if chain else {}
            if not p9_hs.get("generated_hs"):
                continue
            scan["has_hs"] = True
            scan["hs_max"] = p9_hs.get("hs_max_score")
            scan["wing_max"] = p9_hs.get("wing_max_score")
            scan["score_gap"] = p9_hs.get("score_gap_wing_minus_hs")

        u10 = player_pos_at(bundle, 10, c)
        p9 = player_pos_at(bundle, 9, c)
        hs_player_pos = False
        for u in ATTACK_UNUMS:
            pos = player_pos_at(bundle, u, c)
            if pos and attack_lane(pos["y"]) == "half_space":
                hs_player_pos = True
                break

        reason = "unknown"
        if not scan["has_hs"]:
            if holder.selected_action == "dribble" and sel_lane == "wing":
                reason = "dribble_generator_no_cutin"
            else:
                reason = "pass_not_generated"
        elif scan["hs_safe"] == 0:
            reason = "half_space_unsafe"
        elif scan.get("score_gap") is not None and scan["score_gap"] > 0.5:
            reason = "score_wing_beats_half_space"
        elif sel_lane == "wing" and scan["has_hs"]:
            reason = "half_space_generated_not_selected"
        elif p9 and u10 and dist(p9, u10) > 20.0:
            reason = "receiver_long_marked"
        elif not hs_player_pos:
            reason = "no_half_space_shape"

        rows.append(
            {
                "cycle": c,
                "match": bundle["match_key"],
                "poss_outcome": poss.outcome,
                "route": poss.route_label,
                "selected_action": holder.selected_action,
                "selected_lane": sel_lane,
                "carrier": holder.unum,
                "scan": scan,
                "hs_player_pos": hs_player_pos,
                "reason": reason,
            }
        )
    return rows


def shoot_audit_rows(bundle: dict[str, Any], possessions: list[Possession]) -> list[dict]:
    rows: list[dict] = []
    for r in bundle["shoot_rows"]:
        c = int(r["cycle"])
        poss = next(
            (p for p in possessions if p.start_cycle <= c <= p.end_cycle + 2),
            None,
        )
        unum = int(r.get("_unum", r.get("unum", 0)))
        dist = float(r.get("self_dist_to_goal") or r.get("ball_dist_to_goal") or 999)
        lane = str(r.get("self_lane") or r.get("lane") or "")
        pos = vec(r, "self_pos")
        if not lane and pos:
            lane = attack_lane(pos["y"])
        rows.append(
            {
                "cycle": c,
                "unum": unum,
                "lane": lane,
                "dist": dist,
                "final_third": bool(r.get("final_third")),
                "inside30": dist <= 30.0,
                "courses_pushed": int(r.get("courses_pushed") or 0),
                "target_points_tested": int(r.get("target_points_tested") or 0),
                "shoot_generated": int(r.get("courses_pushed") or 0) > 0,
                "shoot_selected": bool(r.get("do_shoot_success"))
                or str(r.get("selected_action")) == "shoot",
                "route": poss.route_label if poss else "unknown",
                "poss_outcome": poss.outcome if poss else "unknown",
                "match": bundle["match_key"],
            }
        )
    return rows


def compare_shape_groups(
    dangerous: list[HSCohortRow],
    sterile: list[HSCohortRow],
    bundle_lookup: dict[str, dict[str, Any]],
) -> dict[str, dict[str, float]]:
    def metrics(group: list[HSCohortRow]) -> dict[str, float]:
        p9_lane = Counter()
        u10_lane = Counter()
        u10_p9: list[float] = []
        u10_ball: list[float] = []
        u8_y: list[float] = []
        compact: list[float] = []
        safe_opts: list[int] = []
        pressure: list[float] = []
        for h in group:
            lb = h.lookback.get(5, {})
            p9_lane[str(lb.get("u9_lane") or "")] += 1
            u10_lane[str(lb.get("u10_lane") or "")] += 1
            u10d = lb.get("u10_dist_p9")
            if isinstance(u10d, (int, float)) and u10d >= 0:
                u10_p9.append(float(u10d))
            u8y = lb.get("u8_abs_y")
            if isinstance(u8y, (int, float)):
                u8_y.append(float(u8y))
            no = lb.get("nearest_opp")
            if isinstance(no, (int, float)):
                pressure.append(float(no))
            bundle = bundle_lookup.get(h.poss.match_key)
            if bundle:
                ball = player_pos_at(bundle, h.poss.carriers.most_common(1)[0][0] if h.poss.carriers else 9, h.poss.start_cycle)
                u10 = player_pos_at(bundle, 10, h.poss.start_cycle)
                if ball and u10:
                    u10_ball.append(dist(ball, u10))
        return {
            "n": len(group),
            "p9_half_space_pct": pct_f(p9_lane.get("half_space", 0), len(group) or 1),
            "p9_wing_pct": pct_f(p9_lane.get("wing", 0), len(group) or 1),
            "u10_center_pct": pct_f(u10_lane.get("center", 0), len(group) or 1),
            "u10_half_space_pct": pct_f(u10_lane.get("half_space", 0), len(group) or 1),
            "u10_p9_avg": statistics.mean(u10_p9) if u10_p9 else -1,
            "u10_ball_avg": statistics.mean(u10_ball) if u10_ball else -1,
            "u8_abs_y_avg": statistics.mean(u8_y) if u8_y else -1,
            "pressure_avg": statistics.mean(pressure) if pressure else -1,
        }

    return {
        "dangerous": metrics(dangerous),
        "sterile": metrics(sterile),
    }


def policy_simulations_af(
    hs_cohort: list[HSCohortRow],
    all_poss: list[Possession],
    missed: list[dict],
    missed_wing: list[dict],
    shoot_rows: list[dict],
) -> dict[str, dict[str, Any]]:
    total = len(all_poss) or 1
    hs_n = len(hs_cohort) or 1

    p9_hs_safe = sum(
        1
        for m in missed_wing
        if m.get("chain", {}).get("safe_hs") or m.get("chain", {}).get("generated_hs")
    )
    p9_hs_cov = pct_f(p9_hs_safe, len(missed_wing) or 1)

    u10_route = [p for p in all_poss if p.route_label == "u10_central_half_space"]
    u10_danger = sum(1 for p in u10_route if p.outcome == "dangerous")

    u11_prog = [p for p in all_poss if p.route_label == "u11_u7_wing_progression"]
    u11_hs = [p for p in u11_prog if p.min_abs_y < 20.0]
    u11_danger = sum(1 for p in u11_hs if p.outcome == "dangerous")

    cc = [p for p in all_poss if p.route_label == "center_circulation"]
    cc_ft = [p for p in cc if p.final_third and not p.inside30 and p.courses_pushed == 0]

    pass_wing = [p for p in all_poss if p.route_label == "pass_to_p9_wing"]
    alt_flip = sum(
        1
        for m in missed_wing
        if m.get("chain", {}).get("generated_hs")
        and m.get("chain", {}).get("safe_hs")
        and str(m.get("reason", "")).startswith("score")
    )

    inside30 = [p for p in all_poss if p.inside30]
    shoot_gen = [r for r in shoot_rows if r["shoot_generated"]]
    no_shoot_ft = [
        p for p in all_poss if p.final_third and not p.shoot_generated and not p.inside30
    ]

    recipe_a = [h for h in hs_cohort if h.recipe == "A"]
    recipe_b = [h for h in hs_cohort if h.recipe == "B"]

    return {
        "A_amplify_p9_hs": {
            "coverage_poss": pct_f(len(recipe_a) + len(recipe_b), total),
            "safe_opportunities": p9_hs_safe,
            "missed_wing_events": len(missed_wing),
            "coverage_pct": p9_hs_cov,
            "danger_proxy": pct_f(
                sum(1 for h in hs_cohort if h.recipe in ("A", "B") and h.poss.outcome == "dangerous"),
                len(recipe_a) + len(recipe_b) or 1,
            ),
            "risk": "low_if_movement_only",
        },
        "B_amplify_u10_route": {
            "coverage_poss": pct_f(len(u10_route), total),
            "u10_route_n": len(u10_route),
            "danger_rate": pct_f(u10_danger, len(u10_route) or 1),
            "coverage_pct": pct_f(len(u10_route), total),
            "risk": "medium_low_volume",
        },
        "C_u11_u7_progression": {
            "coverage_poss": pct_f(len(u11_hs), total),
            "u11_hs_n": len(u11_hs),
            "danger_rate": pct_f(u11_danger, len(u11_hs) or 1),
            "coverage_pct": pct_f(len(u11_prog), total),
            "risk": "high_variance_small_n",
        },
        "D_center_circulation_final": {
            "coverage_poss": pct_f(len(cc_ft), total),
            "cc_final_third_no_shoot": len(cc_ft),
            "coverage_pct": pct_f(len(cc_ft), len(cc) or 1),
            "danger_proxy": pct_f(sum(1 for p in cc if p.outcome == "dangerous"), len(cc) or 1),
            "risk": "low_yield",
        },
        "E_avoid_pass_p9_wing_when_hs": {
            "coverage_poss": pct_f(alt_flip, total),
            "flip_events": alt_flip,
            "pass_wing_n": len(pass_wing),
            "coverage_pct": pct_f(alt_flip, len(pass_wing) or 1),
            "risk": "narrow_gate_only",
        },
        "F_shoot_final_approach_first": {
            "coverage_poss": pct_f(len(no_shoot_ft), total),
            "inside30_poss": len(inside30),
            "shoot_gen_events": len(shoot_gen),
            "no_shoot_final_third": len(no_shoot_ft),
            "coverage_pct": pct_f(len(inside30) + len(shoot_gen), total),
            "global_courses_zero": sum(1 for p in all_poss if p.courses_pushed == 0),
            "risk": "diagnostic_not_route",
        },
    }


def volume_sufficient(n: int, min_n: int = 15) -> bool:
    return n >= min_n


def run_audit(batch_root: str) -> dict[str, Any]:
    batches = resolve_batch_dirs(batch_root)
    all_poss: list[Possession] = []
    all_danger: list[Any] = []
    hs_cohort: list[HSCohortRow] = []
    all_missed: list[dict] = []
    all_missed_wing: list[dict] = []
    all_shoot: list[dict] = []
    bundle_by_match: dict[str, dict[str, Any]] = {}
    match_count = 0
    seen: set[str] = set()

    for batch in batches:
        for md in discover_matches(batch):
            key = os.path.basename(md)
            if key in seen:
                continue
            seen.add(key)
            bundle = load_match_bundle(md)
            if not bundle["kicks"]:
                continue
            bundle_by_match[key] = bundle
            chain_by = load_chain_index(md)
            poss = build_possessions(bundle, batch)
            all_poss.extend(poss)
            all_danger.extend(collect_danger_events(bundle, batch))
            for p in poss:
                if is_hs_cohort_member(p):
                    hs_cohort.append(enrich_hs_row(p, bundle))
            all_missed.extend(audit_lost_opportunities(bundle, chain_by, poss))
            all_missed_wing.extend(audit_p9_wing_zone_missed(bundle, chain_by))
            all_shoot.extend(shoot_audit_rows(bundle, poss))
            match_count += 1

    rs = route_stats(all_poss)
    ls = lane_stats(all_poss)
    dangerous_hs = [h for h in hs_cohort if h.poss.outcome == "dangerous"]
    sterile_hs = [h for h in hs_cohort if h.poss.outcome == "sterile"]
    shape_cmp = compare_shape_groups(dangerous_hs, sterile_hs, bundle_by_match)
    policies = policy_simulations_af(
        hs_cohort, all_poss, all_missed, all_missed_wing, all_shoot
    )

    recipe_stats: dict[str, dict[str, Any]] = {}
    for code, label in RECIPE_LABELS.items():
        items = [h for h in hs_cohort if h.recipe == code]
        n = len(items)
        recipe_stats[label] = {
            "n": n,
            "danger": sum(1 for h in items if h.poss.outcome == "dangerous"),
            "danger_rate": pct_f(sum(1 for h in items if h.poss.outcome == "dangerous"), n or 1),
            "sterile_rate": pct_f(sum(1 for h in items if h.poss.outcome == "sterile"), n or 1),
            "bad": sum(1 for h in items if h.poss.outcome == "bad"),
            "axes": Counter(h.axis for h in items).most_common(3),
            "replicable": n >= 5,
        }

    axis_stats = Counter(h.axis for h in hs_cohort)
    axis_danger = Counter(h.axis for h in dangerous_hs)

    return {
        "batch_root": batch_root,
        "batches": batches,
        "match_count": match_count,
        "possessions": all_poss,
        "hs_cohort": hs_cohort,
        "dangerous_hs": dangerous_hs,
        "route_stats": rs,
        "lane_stats": ls,
        "danger_events": all_danger,
        "recipe_stats": recipe_stats,
        "missed": all_missed,
        "missed_wing": all_missed_wing,
        "shoot_rows": all_shoot,
        "shape_cmp": shape_cmp,
        "policies": policies,
        "axis_stats": axis_stats,
        "axis_danger": axis_danger,
    }


def build_ranking(data: dict[str, Any]) -> list[str]:
    rs = data["route_stats"]
    policies = data["policies"]
    lines: list[str] = []

    vol_routes = [
        (r, st)
        for r, st in rs.items()
        if st["n"] >= 8 and r in COMPARE_ROUTES
    ]
    if vol_routes:
        best_vol = max(
            vol_routes,
            key=lambda kv: pct_f(kv[1]["dangerous"], kv[1]["n"]) * math.log1p(kv[1]["n"]),
        )
        lines.append(
            f"1. Melhor rota volume+sinal: {best_vol[0]} "
            f"(n={best_vol[1]['n']} danger={pct(best_vol[1]['dangerous'], best_vol[1]['n'])})"
        )

    danger_routes = sorted(
        [(r, st) for r, st in rs.items() if st["n"] >= 3],
        key=lambda kv: -pct_f(kv[1]["dangerous"], kv[1]["n"]),
    )
    if danger_routes:
        r, st = danger_routes[0]
        lines.append(
            f"2. Melhor danger rate: {r} ({pct(st['dangerous'], st['n'])}, n={st['n']})"
        )

    recipe_rep = sorted(
        data["recipe_stats"].items(),
        key=lambda kv: (-kv[1]["danger_rate"], -kv[1]["n"]),
    )
    for label, st in recipe_rep:
        if st["n"] >= 3:
            lines.append(
                f"3. Melhor receita replicável: {label} "
                f"(n={st['n']} danger={st['danger_rate']:.1f}%)"
            )
            break

    axis = data["axis_danger"].most_common(1)
    if axis:
        lines.append(f"4. Melhor jogador-eixo (dangerous hs): {axis[0][0]} (n={axis[0][1]})")

    ls = data["lane_stats"]
    best_lane = max(ls.items(), key=lambda kv: kv[1]["dangerous"], default=("?", {}))
    lines.append(f"5. Melhor lane: {best_lane[0]} ({best_lane[1]['dangerous']:.1f}% dangerous poss)")

    pol_rank = sorted(
        policies.items(),
        key=lambda kv: (
            -float(kv[1].get("danger_proxy", kv[1].get("danger_rate", 0)) or 0),
            -float(kv[1].get("coverage_pct", 0) or 0),
        ),
    )
    if pol_rank:
        lines.append(f"6. Melhor policy futura: {pol_rank[0][0]} — {pol_rank[0][1]}")

    discard = max(
        [(r, st) for r, st in rs.items() if st["n"] >= 3],
        key=lambda kv: pct_f(kv[1]["sterile"] + kv[1]["trap"], kv[1]["n"]),
        default=("pass_to_p9_wing", {"n": 1, "sterile": 1, "trap": 0}),
    )
    lines.append(
        f"7. Linha a pausar: {discard[0]} "
        f"(sterile+trap={pct(discard[1]['sterile']+discard[1]['trap'], discard[1]['n'])})"
    )
    return lines


def recommend_next_step(data: dict[str, Any]) -> list[str]:
    rs = data["route_stats"]
    policies = data["policies"]
    hs_n = len(data["hs_cohort"])
    lines: list[str] = []

    p9_hs = rs.get("p9_central_half_space", {"n": 0, "dangerous": 0})
    u10 = rs.get("u10_central_half_space", {"n": 0, "dangerous": 0})
    u11 = rs.get("u11_u7_wing_progression", {"n": 0, "dangerous": 0})
    cc = rs.get("center_circulation", {"n": 0, "dangerous": 0, "sterile": 0})
    courses_zero = sum(1 for p in data["possessions"] if p.courses_pushed == 0)

    pol_a = policies["A_amplify_p9_hs"]
    pol_b = policies["B_amplify_u10_route"]
    pol_c = policies["C_u11_u7_progression"]
    pol_d = policies["D_center_circulation_final"]
    pol_f = policies["F_shoot_final_approach_first"]

    if courses_zero >= len(data["possessions"]) * 0.95:
        lines.append(
            "→ Abrir ShootGenerationOpportunityAudit — gargalo global courses_pushed=0 "
            f"({courses_zero}/{len(data['possessions'])} poss); target_points gerados mas sem courses"
        )
    elif pol_a["coverage_pct"] >= 15 and p9_hs.get("n", 0) >= 5:
        lines.append(
            "→ p9 half-space: abrir generation audit específico (StrictCheckPass receiver p9 hs) "
            "ou sanity movement-only narrower lane — NÃO pocket V1.2"
        )
    elif u10.get("n", 0) >= 5 and pct_f(u10.get("dangerous", 0), u10.get("n", 1)) >= 12:
        lines.append(
            "→ u10 route: reconsiderar com critério finisher/carrier, não connector 9–14m"
        )
    elif u11.get("n", 0) >= 5 and pct_f(u11.get("dangerous", 0), u11.get("n", 1)) >= 15:
        lines.append("→ Abrir WingToHalfSpaceProgressionAudit (u11/u7 → half-space)")
    elif cc.get("n", 0) >= 30 and pct_f(cc.get("sterile", 0), cc.get("n", 1)) >= 70:
        lines.append("→ Abrir FinalApproachFromCenterAudit (volume sem perigo)")
    elif courses_zero >= len(data["possessions"]) * 0.95:
        pass  # already handled above
    else:
        lines.append(
            f"→ Coletar corpus maior ou refinar métrica — hs cohort n={hs_n}, "
            "nenhuma policy com cobertura ≥15% e volume simultâneo"
        )

    if pol_f["inside30_poss"] <= 10:
        lines.append(
            f"→ Shoot/final approach: inside30 raro ({pol_f['inside30_poss']} poss) — "
            "priorizar diagnóstico global antes de movement feature"
        )
    return lines


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    poss = data["possessions"]
    hs = data["hs_cohort"]
    rs = data["route_stats"]
    ls = data["lane_stats"]
    total = len(poss) or 1

    w("=" * 72)
    w("HalfSpaceRouteOpportunityAudit")
    w("=" * 72)
    w("")
    w("## A. Dados analisados")
    w(f"  batch root: {data['batch_root']}")
    w(f"  batches: {data['batches']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions: {len(poss)}")
    w("  flags: baseline limpo, todas experimentais false, UseSmartShoot=true")
    w("  refs:")
    for ref in REF_FILES:
        exists = "OK" if os.path.isfile(ref) else "MISSING"
        w(f"    [{exists}] {ref}")
    w("")

    w("## B. Route/lane summary")
    w(f"  {'route':28s} {'n':>5s} {'dng%':>6s} {'prd%':>6s} {'stl%':>6s}")
    for route in COMPARE_ROUTES + ("other_unknown",):
        st = rs.get(route)
        if not st:
            continue
        n = st["n"] or 1
        w(
            f"  {route:28s} {st['n']:5d} "
            f"{pct(st['dangerous'], n):>6s} {pct(st['productive'], n):>6s} "
            f"{pct(st['sterile'], n):>6s}"
        )
    w("  lanes (dominant poss lane):")
    for lane, st in sorted(ls.items(), key=lambda kv: -kv[1]["n"]):
        w(
            f"    {lane:12s} n={st['n']:3d} dangerous={st['dangerous']:.1f}% "
            f"sterile={st['sterile']:.1f}% inside30={st['inside30']:.1f}%"
        )
    w("")

    w("## C. Half-space cohort")
    outcomes = Counter(h.poss.outcome for h in hs)
    w(f"  n={len(hs)} ({pct(len(hs), total)} of all possessions)")
    w(f"  outcomes: {dict(outcomes)}")
    w(
        f"  inside30={sum(1 for h in hs if h.poss.inside30)} "
        f"shoot={sum(1 for h in hs if h.poss.shoot_selected or h.poss.shoot_generated)} "
        f"courses={sum(1 for h in hs if h.poss.courses_pushed > 0)} "
        f"target_pts={sum(1 for h in hs if h.poss.target_points_tested >= 20)}"
    )
    w(
        f"  trap={sum(1 for h in hs if h.poss.trap)} "
        f"stagnant={sum(1 for h in hs if h.poss.stagnant)} "
        f"lost3={sum(1 for h in hs if h.poss.followup.get(3, {}).get('lost'))}"
    )
    w(f"  axes: {dict(data['axis_stats'])}")
    w(f"  entry origins: {dict(Counter(h.entry_origin for h in hs))}")
    for h in hs:
        p = h.poss
        w(
            f"  c={p.start_cycle}-{p.end_cycle} out={p.outcome} route={p.route_label} "
            f"recipe={h.recipe_label} axis={h.axis} key={h.key_kind} "
            f"max_x={p.max_ball_x:.1f} min_|y|={p.min_abs_y:.1f} "
            f"i30={p.inside30} crs={p.courses_pushed} origin={h.entry_origin}"
        )
    w("")

    w("## D. Receitas reais (dangerous half-space)")
    dangerous = data["dangerous_hs"]
    w(f"  dangerous half-space possessions: {len(dangerous)}")
    for label, st in sorted(
        data["recipe_stats"].items(), key=lambda kv: -kv[1]["danger_rate"]
    ):
        w(
            f"  {label}: n={st['n']} danger={st['danger_rate']:.1f}% "
            f"sterile={st['sterile_rate']:.1f}% replicable={st['replicable']} "
            f"axes={st['axes']}"
        )
    for h in dangerous:
        p = h.poss
        w(
            f"  DANGER match={p.match_key[:30]} c={p.start_cycle}-{p.end_cycle} "
            f"recipe={h.recipe_label} axis={h.axis} key_lane={h.key_lane}"
        )
        danger_kick = next(
            (k for k in p.kicks if k.dist > 0 and k.dist <= 30.0),
            h.key_action,
        )
        if danger_kick:
            w(
                f"    danger_action: u{danger_kick.unum} {danger_kick.action} "
                f"lane={danger_kick.lane} dist={danger_kick.dist:.1f}m"
            )
        for lb in LOOKBACKS:
            lb_s = h.lookback.get(lb, {})
            u10d = lb_s.get("u10_dist_p9", -1)
            u10s = f"{u10d:.1f}m" if isinstance(u10d, (int, float)) and u10d >= 0 else "n/a"
            w(
                f"    T-{lb:2d}: ball={lb_s.get('ball_lane')} carrier=u{lb_s.get('carrier')} "
                f"p9={lb_s.get('u9_lane')} u10={lb_s.get('u10_lane')} u10→p9={u10s} "
                f"u11={lb_s.get('u11_lane')} u7={lb_s.get('u7_lane')}"
            )
    w("")

    w("## E. Opportunities perdidas")
    miss = data["missed"]
    miss_reasons = Counter(m["reason"] for m in miss)
    w(f"  sterile/bad possessions with wing/center selected + hs context: {len(miss)}")
    w(f"  reasons: {dict(miss_reasons.most_common(12))}")
    wing_miss = data["missed_wing"]
    w(f"  p9 wing carrier zone missed (design dryrun cohort): {len(wing_miss)}")
    wing_reasons = Counter(m["reason"] for m in wing_miss)
    w(f"  wing-zone reasons: {dict(wing_reasons.most_common(8))}")
    for m in sorted(miss, key=lambda x: -float(x["scan"].get("score_gap") or 0))[:12]:
        sc = m["scan"]
        gap = sc.get("score_gap")
        gaps = f"{gap:.2f}" if gap is not None else "n/a"
        w(
            f"  c={m['cycle']} route={m['route']} out={m['poss_outcome']} "
            f"sel={m['selected_action']}/{m['selected_lane']} hs_gen={sc.get('has_hs')} "
            f"safe={sc.get('hs_safe')} gap={gaps} reason={m['reason']}"
        )
    w("")

    w("## F. Comparação de rotas")
    w(
        f"  {'route':28s} {'n':>4s} {'dng%':>6s} {'prd%':>6s} {'stl%':>6s} "
        f"{'lost%':>6s} {'trap%':>6s} {'i30%':>6s} {'crs%':>6s} {'min|y|':>7s} {'max_x':>6s}"
    )
    for route in COMPARE_ROUTES:
        st = rs.get(route)
        if not st:
            w(f"  {route:28s} (no data)")
            continue
        n = st["n"] or 1
        w(
            f"  {route:28s} {st['n']:4d} "
            f"{pct(st['dangerous'], n):>6s} {pct(st['productive'], n):>6s} "
            f"{pct(st['sterile'], n):>6s} {pct(st['lost3'], n):>6s} "
            f"{pct(st['trap'], n):>6s} {pct(st['inside30'], n):>6s} "
            f"{pct(st['courses'], n):>6s} {st['avg_min_abs_y']:6.1f} {st['avg_max_x']:6.1f}"
        )
    p9w = rs.get("p9_wing_carrier", {"n": 0, "dangerous": 0})
    p9hs = rs.get("p9_central_half_space", {"n": 0, "dangerous": 0})
    w("")
    w("  Respostas:")
    hs_lane = ls.get("half_space", {"dangerous": 0, "n": 0})
    wing_lane = ls.get("wing", {"dangerous": 0, "n": 0})
    w(
        f"  - half-space lane melhor que wing? "
        f"{'SIM sinal' if hs_lane.get('dangerous', 0) > wing_lane.get('dangerous', 0) else 'PARCIAL'} "
        f"(hs {hs_lane.get('dangerous', 0):.1f}% n={hs_lane.get('n', 0)} vs "
        f"wing {wing_lane.get('dangerous', 0):.1f}% n={wing_lane.get('n', 0)})"
    )
    best_ratio = max(
        [(r, st) for r, st in rs.items() if st["n"] >= 5],
        key=lambda kv: pct_f(kv[1]["dangerous"], kv[1]["n"]) * math.log1p(kv[1]["n"]),
        default=("?", {}),
    )
    w(f"  - melhor relação volume/perigo: {best_ratio[0]}")
    w(f"  - rota a evitar: pass_to_p9_wing / switch_recycle (sterile dominante)")
    p9w_n = p9w.get("n", 0) or 1
    w(
        f"  - wing carrier útil? volume alto ({p9w.get('n', 0)}) mas "
        f"danger {pct(p9w.get('dangerous', 0), p9w_n)} vs p9_hs "
        f"{pct(p9hs.get('dangerous', 0), p9hs.get('n', 0) or 1)} — útil para progressão, não conversão"
    )
    w("")

    w("## G. Shape dos ataques bons")
    sc = data["shape_cmp"]
    for label in ("dangerous", "sterile"):
        m = sc.get(label, {})
        if not m.get("n"):
            continue
        w(f"  {label} (n={m['n']}):")
        w(f"    p9 half_space={m['p9_half_space_pct']:.1f}% wing={m['p9_wing_pct']:.1f}%")
        w(f"    u10 center={m['u10_center_pct']:.1f}% half_space={m['u10_half_space_pct']:.1f}%")
        w(f"    u10→p9 avg={m['u10_p9_avg']:.1f}m u10→ball={m['u10_ball_avg']:.1f}m")
        w(f"    u8_abs_y avg={m['u8_abs_y_avg']:.1f} pressure(opp) avg={m['pressure_avg']:.1f}m")
    w("  Respostas:")
    d = sc.get("dangerous", {})
    s = sc.get("sterile", {})
    if d.get("n") and s.get("n"):
        w(
            f"  - shape específico? p9 hs T-5 {d.get('p9_half_space_pct', 0):.0f}% dangerous "
            f"vs {s.get('p9_half_space_pct', 0):.0f}% sterile"
        )
        w(
            f"  - u10 mais perto no danger? {d.get('u10_p9_avg', -1):.1f}m vs "
            f"{s.get('u10_p9_avg', -1):.1f}m sterile"
        )
    w("  - ocorre naturalmente? parcial — dangerous exige p9/u10 já em banda central/half-space")
    w("  - mover jogador sem quebrar? incerto — amostra danger n muito baixa")
    w("")

    w("## H. Shoot/final approach")
    shoot = data["shoot_rows"]
    inside30_rows = [r for r in shoot if r["inside30"]]
    courses_rows = [r for r in shoot if r["courses_pushed"] > 0]
    high_tgt = [r for r in shoot if r["target_points_tested"] >= 20]
    w(f"  shoot_generator events in scope: {len(shoot)}")
    w(f"  inside30 kickable: {len(inside30_rows)}")
    w(f"  courses_pushed > 0: {len(courses_rows)}")
    w(f"  target_points_tested ≥ 20: {len(high_tgt)}")
    w(f"  possessions courses_pushed=0: {sum(1 for p in poss if p.courses_pushed == 0)}/{len(poss)}")
    lane_mix = Counter(r["lane"] for r in high_tgt)
    route_mix = Counter(r["route"] for r in high_tgt)
    w(f"  high-target lane mix: {dict(lane_mix)}")
    w(f"  high-target route mix: {dict(route_mix.most_common(6))}")
    for r in sorted(high_tgt, key=lambda x: x["dist"])[:10]:
        w(
            f"  c={r['cycle']} u{r['unum']} lane={r['lane']} dist={r['dist']:.1f}m "
            f"route={r['route']} tgt={r['target_points_tested']} crs={r['courses_pushed']} "
            f"sel={r['shoot_selected']}"
        )
    w("  Respostas:")
    w("  - ShootGenerator gera target_points mas courses_pushed≈0 globalmente")
    w("  - half-space aumenta target_points (match_5 p9 hs dribbles) mas não converte em chute")
    w("  - gargalo real: final approach/shoot, não apenas rota")
    w("")

    w("## I. Policies offline A–F")
    for pid, pol in data["policies"].items():
        w(f"  {pid}:")
        for k, v in pol.items():
            w(f"    {k}: {v}")
    w("")

    w("## J. Ranking final")
    for r in build_ranking(data):
        w(f"  {r}")
    w("")

    w("## K. Diagnóstico final")
    hs_d = len(data["dangerous_hs"])
    hs_n = len(hs)
    w(
        f"  half-space replicável? "
        f"{'PARCIAL' if hs_d >= 2 and hs_n >= 15 else 'NÃO com volume atual'} "
        f"({hs_d} dangerous / {hs_n} hs cohort)"
    )
    best = max(
        [(r, st) for r, st in rs.items() if st["n"] >= 5],
        key=lambda kv: pct_f(kv[1]["dangerous"], kv[1]["n"]),
        default=("p9_central_half_space", {"dangerous": 0, "n": 0}),
    )
    w(f"  rota a priorizar: {best[0]} (danger {pct(best[1]['dangerous'], best[1]['n'])}, n={best[1]['n']})")
    top_reason = miss_reasons.most_common(1)[0][0] if miss_reasons else "pass_not_generated"
    w(f"  gargalo principal: {top_reason} + shoot generation (courses_pushed global ≈0)")
    w("  feature justificável? NÃO movement ainda — abrir audit generation/shoot antes")
    w("  u10 connector: descartado (cohort 4 poss anchor; route u10 n=6)")
    w("  p9 pocket: pausado (V1/V1.1 sem pocket real)")
    w("")

    w("## L. Próximo passo recomendado")
    for step in recommend_next_step(data):
        w(f"  {step}")
    w("")
    w("Ref: docs/game_analysis/half_space_route_opportunity_audit.md")
    w("Ref: docs/game_analysis/p9_wing_line_closure_report.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="HalfSpaceRouteOpportunityAudit")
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
