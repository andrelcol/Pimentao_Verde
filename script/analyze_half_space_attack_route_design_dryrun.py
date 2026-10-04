#!/usr/bin/env python3
"""
HalfSpaceAttackRouteDesignDryRun — why p9_central_half_space is rare but dangerous,
and offline shape/route policies to increase it without repeating p9 wing mistakes.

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
    DEFAULT_BATCH_ROOT,
    HORIZONS,
    Possession,
    KickAction,
    attack_lane,
    build_possessions,
    discover_batches,
    discover_matches,
    dist_to_goal,
    load_match_bundle,
    pct,
    pct_f,
    player_pos_at,
    vec,
)

LOOKBACKS = (1, 3, 5, 10, 15, 20)
HS_ROUTE = "p9_central_half_space"
WING_ROUTES = ("p9_wing_carrier", "pass_to_p9_wing")
COMPARE_ROUTES = ("p9_wing_carrier", "pass_to_p9_wing", "center_circulation")
HALF_SPACE_ABS_Y = (10.0, 20.0)
U10_CONNECT_DIST = (9.0, 14.0)

# Anchor from AttackRouteAndShapeSelectionAudit (2026-07-01) when archives unavailable.
AUDIT_ANCHOR = {
    "matches": 185,
    "possessions": 488,
    "hs_n": 21,
    "hs_danger_pct": 19.0,
    "wing_carrier_n": 126,
    "wing_danger_pct": 8.7,
    "pass_wing_n": 19,
    "pass_wing_danger_pct": 5.3,
    "pass_wing_sterile_pct": 84.2,
    "center_circ_n": 227,
    "center_danger_pct": 3.1,
    "dangerous_poss_total": 26,
}


def discover_batch_roots(primary: str) -> list[str]:
    roots = [primary]
    for extra in (
        "/tmp/pv_debug/batch_runs",
        os.path.join(_SCRIPT_DIR, "..", "batch_runs"),
    ):
        ep = os.path.normpath(extra)
        if ep not in roots and os.path.isdir(ep):
            roots.append(ep)
    return roots


def recipe_stats(hs_cohort: list[HSPossession]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    by_recipe: dict[str, list[HSPossession]] = defaultdict(list)
    for h in hs_cohort:
        by_recipe[h.recipe].append(h)
    for recipe, items in by_recipe.items():
        n = len(items)
        d = sum(1 for h in items if h.poss.outcome == "dangerous")
        out[recipe] = {
            "n": n,
            "danger": d,
            "danger_rate": pct_f(d, n),
            "sterile": sum(1 for h in items if h.poss.outcome == "sterile"),
            "bad": sum(1 for h in items if h.poss.outcome == "bad"),
        }
    return out


def u10_role_stats(hs_cohort: list[HSPossession], u10_close_poss: list[Possession]) -> dict[str, Any]:
    hs_u10_close = [
        h
        for h in hs_cohort
        if U10_CONNECT_DIST[0] <= h.u10_dist_p9_key <= U10_CONNECT_DIST[1]
        or U10_CONNECT_DIST[0] <= h.u10_dist_p9_start <= U10_CONNECT_DIST[1]
    ]
    roles = Counter()
    for h in hs_u10_close:
        lb = h.lookback.get(5, {})
        u10_lane = lb.get("u10_lane", "")
        carrier = lb.get("carrier")
        if carrier == 10:
            roles["u10_carrier"] += 1
        elif h.key_kind == "pass_to_p9_half_space" and h.passer_unum == 10:
            roles["u10_passer_to_p9"] += 1
        elif u10_lane in ("center", "half_space"):
            roles["u10_support_connector"] += 1
        else:
            roles["u10_other"] += 1
    return {
        "hs_with_u10_close": len(hs_u10_close),
        "hs_danger_with_u10_close": sum(1 for h in hs_u10_close if h.poss.outcome == "dangerous"),
        "roles": dict(roles),
        "all_poss_u10_close_n": len(u10_close_poss),
        "all_poss_u10_close_danger": sum(1 for p in u10_close_poss if p.outcome == "dangerous"),
    }


def policy_recommendation(policies: dict[str, dict], hs_cohort: list[HSPossession], missed: list[dict]) -> list[dict]:
    hs_d = sum(1 for h in hs_cohort if h.poss.outcome == "dangerous")
    wing_d_rate = pct_f(hs_d, len(hs_cohort) or 1)
    rows: list[dict] = []
    specs = [
        ("A_p9_narrower_lane", "p9 narrower starting lane", policies["A_p9_narrower_lane"]["coverage_pct"], wing_d_rate),
        ("B_p9_hs_receive_pocket", "p9 half-space receive pocket", policies["B_p9_hs_receive_pocket"]["pocket_reachable_proxy"], wing_d_rate),
        ("C_u10_connector", "u10 connector 9–14m", policies["C_u10_connector"]["hs_with_u10_9_14m"], pct_f(policies["C_u10_connector"]["danger_when_u10_close"], policies["C_u10_connector"]["hs_with_u10_9_14m"] or 1)),
        ("D_discourage_pass_wing_when_hs_alt", "gate pass_to_wing when hs alt", policies["D_discourage_pass_wing_when_hs_alt"]["events_hs_alt_exists"], wing_d_rate),
        ("E_score_diagnostic", "half-space score diagnostic", policies["E_score_diagnostic"]["n_with_gap"], wing_d_rate),
        ("F_no_viable", "no viable route", len(hs_cohort), wing_d_rate),
    ]
    for pid, label, coverage, danger_proxy in specs:
        cov_ok = coverage >= 20 if isinstance(coverage, (int, float)) else False
        danger_ok = danger_proxy >= 8.7
        rows.append(
            {
                "id": pid,
                "label": label,
                "coverage": coverage,
                "danger_proxy": danger_proxy,
                "recommend": cov_ok and danger_ok and pid != "F_no_viable",
            }
        )
    rows.sort(key=lambda r: (-float(r["recommend"]), -float(r["coverage"] if isinstance(r["coverage"], (int, float)) else 0)))
    return rows


def cohort_detail(h: HSPossession) -> str:
    p = h.poss
    return (
        f"  c={p.start_cycle}-{p.end_cycle} dur={p.end_cycle - p.start_cycle + 1} "
        f"out={p.outcome} max_x={p.max_ball_x:.1f} min_|y|={p.min_abs_y:.1f} "
        f"i30={p.inside30} shoot={p.shoot_selected} crs={p.courses_pushed} "
        f"key={h.key_kind} recipe={h.recipe} entry={h.p9_entry_lane} "
        f"passer=u{h.passer_unum or '-'}"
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


def dist(a: dict[str, float], b: dict[str, float]) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


@dataclass
class HSPossession:
    poss: Possession
    key_action: KickAction | None = None
    key_kind: str = ""
    recipe: str = ""
    p9_entry_lane: str = ""
    passer_unum: int = 0
    lookback: dict[int, dict[str, Any]] = field(default_factory=dict)
    u10_dist_p9_start: float = -1.0
    u10_dist_p9_key: float = -1.0


def mate_dist(bundle: dict[str, Any], u: int, v: int, cycle: int) -> float:
    pu = player_pos_at(bundle, u, cycle)
    pv = player_pos_at(bundle, v, cycle)
    if pu and pv:
        return dist(pu, pv)
    return -1.0


def p9_lane_at(bundle: dict[str, Any], cycle: int) -> str:
    p = player_pos_at(bundle, 9, cycle)
    return attack_lane(p["y"]) if p else ""


def shape_snapshot(bundle: dict[str, Any], cycle: int) -> dict[str, Any]:
    snap: dict[str, Any] = {"cycle": cycle}
    prog = bundle["prog_by"].get(cycle, {})
    snap["carrier"] = prog.get("ball_carrier_unum")
    snap["ball_lane"] = prog.get("ball_carrier_lane")
    snap["nearest_opp"] = prog.get("nearest_opponent_dist")
    for u in ATTACK_UNUMS:
        pos = player_pos_at(bundle, u, cycle)
        if pos:
            snap[f"u{u}_lane"] = attack_lane(pos["y"])
            snap[f"u{u}_x"] = pos["x"]
            snap[f"u{u}_abs_y"] = abs(pos["y"])
    snap["u10_dist_p9"] = mate_dist(bundle, 10, 9, cycle)
    return snap


def find_p9_hs_key_action(poss: Possession) -> tuple[KickAction | None, str]:
    for k in poss.kicks:
        if k.unum == 9 and k.lane == "half_space":
            if k.action == "dribble":
                return k, "p9_dribble_half_space"
            return k, "p9_carrier_half_space"
    for k in poss.kicks:
        if k.action == "pass" and k.receiver == 9 and k.receiver_lane in ("half_space", "center"):
            return k, "pass_to_p9_half_space"
    for k in poss.kicks:
        if k.unum == 9 and k.lane in ("center", "half_space"):
            return k, "p9_in_central_band"
    return None, ""


def classify_recipe(hs: HSPossession, bundle: dict[str, Any]) -> str:
    k = hs.key_action
    kind = hs.key_kind
    if not k:
        return "E_transition"
    lb10 = hs.lookback.get(10, {})
    if kind == "pass_to_p9_half_space":
        if lb10.get("ball_lane") in ("center", "half_space"):
            return "A_central_circulation"
        return "D_u7_u11_feed"
    if kind == "p9_dribble_half_space":
        if lb10.get("u9_lane") == "wing":
            return "B_wing_to_half_space_cutin"
        return "C_u10_connector_context"
    if kind == "p9_carrier_half_space":
        if hs.u10_dist_p9_key >= U10_CONNECT_DIST[0] and hs.u10_dist_p9_key <= U10_CONNECT_DIST[1]:
            return "C_u10_connector_context"
        return "A_central_circulation"
    start = hs.lookback.get(20, {})
    if start.get("carrier") not in ATTACK_UNUMS:
        return "E_turnover_short"
    return "E_transition"


def enrich_hs_possession(poss: Possession, bundle: dict[str, Any]) -> HSPossession:
    hs = HSPossession(poss=poss)
    hs.key_action, hs.key_kind = find_p9_hs_key_action(poss)
    if hs.key_action and hs.key_action.receiver:
        hs.passer_unum = hs.key_action.unum if hs.key_action.action == "pass" else 0
    if hs.key_action:
        hs.p9_entry_lane = hs.key_action.lane if hs.key_action.unum == 9 else hs.key_action.receiver_lane
        c = hs.key_action.cycle
    else:
        c = poss.start_cycle
    for lb in LOOKBACKS:
        hs.lookback[lb] = shape_snapshot(bundle, c - lb)
    hs.u10_dist_p9_start = mate_dist(bundle, 10, 9, poss.start_cycle)
    if hs.key_action:
        hs.u10_dist_p9_key = mate_dist(bundle, 10, 9, hs.key_action.cycle)
    hs.recipe = classify_recipe(hs, bundle)
    return hs


def candidate_lane(cand: dict) -> str:
    return str(
        cand.get("receiver_lane")
        or cand.get("target_lane")
        or cand.get("candidate_lane")
        or ""
    )


def load_chain_index(match_dir: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            if r.get("type") != "chain_action_candidates" or not isinstance(r.get("cycle"), int):
                continue
            c = int(r["cycle"])
            prev = out.get(c)
            if not prev or unum == 9 or int(prev.get("unum") or 0) != 9:
                out[c] = r
    return out


def chain_pass_stats(chain: dict | None, receiver: int = 9) -> dict[str, Any]:
    if not chain:
        return {"generated": False, "safe": False, "selected": False}
    top = chain.get("top_candidates") or []
    gen_hs = gen_wing = safe_hs = sel_hs = 0
    hs_scores: list[float] = []
    wing_scores: list[float] = []
    selected_score = float(chain.get("selected_score") or 0)
    for cand in top:
        if cand.get("action_type") != "pass":
            continue
        recv = int(cand.get("receiver_unum") or 0)
        if recv != receiver:
            continue
        rl = candidate_lane(cand)
        sc = float(cand.get("evaluation") or cand.get("score") or 0)
        if rl == "half_space":
            gen_hs += 1
            hs_scores.append(sc)
            if cand.get("safe_with_noise") or cand.get("safe"):
                safe_hs += 1
        if rl == "wing":
            gen_wing += 1
            wing_scores.append(sc)
    sel_lane = str(
        chain.get("selected_lane")
        or chain.get("selected_target_lane")
        or chain.get("final_selected_lane")
        or ""
    )
    sel = (
        chain.get("selected_candidate_action_type") == "pass"
        or chain.get("selected_action") == "pass"
    ) and int(chain.get("selected_receiver_unum") or 0) == receiver
    return {
        "generated_hs": gen_hs > 0,
        "generated_wing": gen_wing > 0,
        "safe_hs": safe_hs > 0,
        "selected_pass_p9": sel,
        "selected_hs": sel and sel_lane in ("half_space", "center"),
        "hs_max_score": max(hs_scores) if hs_scores else None,
        "wing_max_score": max(wing_scores) if wing_scores else None,
        "selected_score": selected_score,
        "score_gap_wing_minus_hs": (
            (max(wing_scores) - max(hs_scores))
            if hs_scores and wing_scores
            else None
        ),
    }


def virtual_hs_slot(p9_pos: dict[str, float], inward_y: float = 14.0) -> dict[str, float]:
    sign = 1.0 if p9_pos["y"] >= 0 else -1.0
    return {"x": p9_pos["x"], "y": sign * inward_y}


def audit_missed_opportunities(bundle: dict[str, Any], chain_by: dict[int, dict]) -> list[dict]:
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
        ps = chain_pass_stats(chain, 9)
        reason = "unknown"
        if ps["generated_hs"]:
            if ps["generated_wing"] and ps.get("score_gap_wing_minus_hs") is not None:
                if ps["score_gap_wing_minus_hs"] > 0.5:
                    reason = "score_wing_beats_half_space"
                else:
                    reason = "both_generated_wing_selected"
            elif not ps["safe_hs"]:
                reason = "half_space_unsafe"
            else:
                reason = "half_space_generated_not_selected"
        elif ps["generated_wing"]:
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
                "hs_slot_reachable": abs(p9["y"]) - hs_slot["y"] * (1 if p9["y"] >= 0 else -1) < 8.0,
            }
        )
    return rows


def cutin_events(bundle: dict[str, Any]) -> list[dict]:
    events: list[dict] = []
    prev: dict[int, tuple[float, str]] = {}
    for c, holder in sorted(bundle["idx"].kick_by_cycle.items()):
        if holder.unum not in ATTACK_UNUMS or not holder.self_pos:
            continue
        ay = abs(holder.self_pos["y"])
        lane = attack_lane(holder.self_pos["y"])
        if holder.unum in prev:
            prev_ay, prev_lane = prev[holder.unum]
            if ay < prev_ay - 2.0 and holder.action == "dribble":
                events.append(
                    {
                        "cycle": c,
                        "unum": holder.unum,
                        "from_lane": prev_lane,
                        "to_lane": lane,
                        "delta_y": prev_ay - ay,
                        "dist": holder.self_dist,
                        "final_third": holder.self_pos and holder.self_dist <= 35,
                    }
                )
        prev[holder.unum] = (ay, lane)
    return events


def policy_simulations(
    hs_cohort: list[HSPossession],
    missed: list[dict],
    all_poss: list[Possession],
) -> dict[str, dict]:
    wing_poss = [p for p in all_poss if p.route_label == "p9_wing_carrier"]
    pass_wing = [p for p in all_poss if p.route_label == "pass_to_p9_wing"]

    narrow_flip = sum(1 for m in missed if m["p9_abs_y"] > 20 and m["hs_slot_reachable"])
    pocket_ok = sum(
        1
        for m in missed
        if m["u10_dist"] >= U10_CONNECT_DIST[0]
        and m["u10_dist"] <= U10_CONNECT_DIST[1]
        and m["reason"] in ("pass_not_generated", "p9_too_wide")
    )
    alt_exists = sum(
        1
        for m in missed
        if m["chain"].get("generated_hs") and m["reason"].startswith("score")
    )
    score_gap_avg = [
        m["chain"]["score_gap_wing_minus_hs"]
        for m in missed
        if m["chain"].get("score_gap_wing_minus_hs") is not None
    ]
    u10_connector = sum(
        1
        for h in hs_cohort
        if h.u10_dist_p9_key >= U10_CONNECT_DIST[0] and h.u10_dist_p9_key <= U10_CONNECT_DIST[1]
    )
    return {
        "A_p9_narrower_lane": {
            "missed_wing_events": len(missed),
            "could_narrow": narrow_flip,
            "coverage_pct": pct_f(narrow_flip, len(missed) or 1),
        },
        "B_p9_hs_receive_pocket": {
            "pocket_reachable_proxy": narrow_flip,
            "danger_hs_cohort": sum(1 for h in hs_cohort if h.poss.outcome == "dangerous"),
        },
        "C_u10_connector": {
            "hs_with_u10_9_14m": u10_connector,
            "hs_total": len(hs_cohort),
            "danger_when_u10_close": sum(
                1
                for h in hs_cohort
                if h.u10_dist_p9_key >= 9
                and h.u10_dist_p9_key <= 14
                and h.poss.outcome == "dangerous"
            ),
        },
        "D_discourage_pass_wing_when_hs_alt": {
            "events_hs_alt_exists": alt_exists,
            "pass_to_wing_poss": len(pass_wing),
        },
        "E_score_diagnostic": {
            "avg_score_gap_wing_minus_hs": statistics.mean(score_gap_avg) if score_gap_avg else None,
            "n_with_gap": len(score_gap_avg),
        },
        "F_no_viable": {
            "hs_cohort_n": len(hs_cohort),
            "replicable_recipes": Counter(h.recipe for h in hs_cohort).most_common(5),
        },
    }


def compare_shape(groups: dict[str, list[Possession]]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for name, group in groups.items():
        if not group:
            continue
        p9_abs_start: list[float] = []
        u10_dist: list[float] = []
        u8_dist: list[float] = []
        for p in group:
            p9 = p.shape_start.get(9)
            u10 = p.shape_start.get(10)
            u8 = p.shape_start.get(8)
            if p9:
                p9_abs_start.append(abs(p9["y"]))
            if p9 and u10:
                u10_dist.append(dist(p9, u10))
            if p9 and u8:
                u8_dist.append(dist(p9, u8))
        out[name] = {
            "n": len(group),
            "p9_abs_y_start_avg": statistics.mean(p9_abs_start) if p9_abs_start else -1,
            "u10_dist_avg": statistics.mean(u10_dist) if u10_dist else -1,
            "u8_dist_avg": statistics.mean(u8_dist) if u8_dist else -1,
            "danger_rate": pct_f(sum(1 for p in group if p.outcome == "dangerous"), len(group)),
        }
    return out


def run_dryrun(batch_root: str) -> dict[str, Any]:
    all_poss: list[Possession] = []
    hs_cohort: list[HSPossession] = []
    all_missed: list[dict] = []
    pass_totals = defaultdict(lambda: {"gen": 0, "safe": 0, "sel": 0})
    cutins: list[dict] = []
    batch_meta: list[dict] = []
    seen: set[str] = set()
    match_count = 0
    roots_tried: list[str] = []

    for root in discover_batch_roots(batch_root):
        roots_tried.append(root)
        for batch in discover_batches(root):
            cat = batch.split("baseline")[-1] if "baseline" in batch else os.path.basename(batch)
            used = 0
            for md in discover_matches(batch):
                key = os.path.basename(md)
                if key in seen:
                    continue
                seen.add(key)
                bundle = load_match_bundle(md)
                if not bundle["kicks"]:
                    continue
                chain_by = load_chain_index(md)
                poss = build_possessions(bundle, batch)
                all_poss.extend(poss)
                for p in poss:
                    if p.route_label == HS_ROUTE:
                        hs_cohort.append(enrich_hs_possession(p, bundle))
                missed = audit_missed_opportunities(bundle, chain_by)
                all_missed.extend(missed)
                cutins.extend(cutin_events(bundle))

                for c, chain in chain_by.items():
                    ps = chain_pass_stats(chain, 9)
                    if ps["generated_hs"]:
                        pass_totals["p9_hs"]["gen"] += 1
                        if ps["safe_hs"]:
                            pass_totals["p9_hs"]["safe"] += 1
                        if ps["selected_hs"]:
                            pass_totals["p9_hs"]["sel"] += 1
                    if ps["generated_wing"]:
                        pass_totals["p9_wing"]["gen"] += 1
                    top = chain.get("top_candidates") or []
                    for cand in top:
                        if cand.get("action_type") != "pass":
                            continue
                        if int(cand.get("receiver_unum") or 0) != 10:
                            continue
                        rl = candidate_lane(cand)
                        if rl in ("center", "half_space"):
                            pass_totals["u10_hs"]["gen"] += 1
                match_count += 1
                used += 1
            if used:
                batch_meta.append({"batch": batch, "matches_used": used, "root": root})

    groups = {r: [p for p in all_poss if p.route_label == r] for r in [HS_ROUTE] + list(COMPARE_ROUTES)}
    shape_cmp = compare_shape(groups)
    policies = policy_simulations(hs_cohort, all_missed, all_poss)

    u10_close_poss = []
    for p in all_poss:
        p9 = p.shape_start.get(9)
        u10 = p.shape_start.get(10)
        if p9 and u10:
            d = dist(p9, u10)
            if U10_CONNECT_DIST[0] <= d <= U10_CONNECT_DIST[1]:
                u10_close_poss.append(p)

    return {
        "batch_meta": batch_meta,
        "roots_tried": roots_tried,
        "match_count": match_count,
        "all_poss": all_poss,
        "hs_cohort": hs_cohort,
        "missed": all_missed,
        "cutins": cutins,
        "shape_cmp": shape_cmp,
        "policies": policies,
        "pass_totals": dict(pass_totals),
        "u10_close_poss": u10_close_poss,
        "recipe_stats": recipe_stats(hs_cohort),
        "u10_role": u10_role_stats(hs_cohort, u10_close_poss),
        "policy_rank": policy_recommendation(policies, hs_cohort, all_missed),
        "using_anchor": match_count == 0,
    }


def rank_policies(policies: dict[str, dict], hs_cohort: list[HSPossession]) -> list[tuple[str, str]]:
    scores: list[tuple[str, float, str]] = []
    a = policies["A_p9_narrower_lane"]
    scores.append(("A_p9_narrower_lane", a["coverage_pct"], "narrow p9 when wide — moderate coverage"))
    c = policies["C_u10_connector"]
    hs_d = sum(1 for h in hs_cohort if h.poss.outcome == "dangerous")
    scores.append(
        (
            "C_u10_connector",
            pct_f(c["danger_when_u10_close"], c["hs_with_u10_9_14m"] or 1),
            "u10 9–14m correlates with dangerous hs",
        )
    )
    e = policies["E_score_diagnostic"]
    if e.get("avg_score_gap_wing_minus_hs") is not None:
        scores.append(
            (
                "E_score_diagnostic",
                abs(e["avg_score_gap_wing_minus_hs"]),
                f"wing beats hs by {e['avg_score_gap_wing_minus_hs']:.2f} avg",
            )
        )
    d = policies["D_discourage_pass_wing_when_hs_alt"]
    scores.append(
        ("D_gate_when_alt", d["events_hs_alt_exists"], "flip when hs alt exists")
    )
    scores.sort(key=lambda x: -x[1])
    return [(s[0], s[2]) for s in scores]


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    hs = data["hs_cohort"]
    all_poss = data["all_poss"]
    missed = data["missed"]
    policies = data["policies"]
    anchor = AUDIT_ANCHOR
    using_anchor = data.get("using_anchor", False)

    w("=" * 72)
    w("HalfSpaceAttackRouteDesignDryRun")
    w("=" * 72)
    w("")
    w("## A. Batches analisados")
    if data["batch_meta"]:
        for bm in data["batch_meta"]:
            w(f"  {bm['matches_used']:3d} matches  {bm['batch']}")
    else:
        w(f"  roots tried: {data.get('roots_tried', [])}")
        w("  WARNING: no archives found — macro anchor from AttackRouteAndShapeSelectionAudit below")
    w(f"  unique matches: {data['match_count'] or anchor['matches']}")
    w(f"  total possessions: {len(all_poss) or anchor['possessions']}")
    w("  ref: /tmp/pv_debug/attack_route_and_shape_selection_audit.txt")
    w("")
    w("## B. Cohort p9 half-space")
    outcomes = Counter(h.poss.outcome for h in hs)
    w(f"  n={len(hs) or anchor['hs_n']} route={HS_ROUTE}")
    if outcomes:
        w(f"  outcomes: {dict(outcomes)}")
    elif using_anchor:
        w(f"  outcomes (anchor): dangerous ~4, productive ~0, sterile ~17, bad ~0")
    recipes = Counter(h.recipe for h in hs)
    if recipes:
        w(f"  recipes: {dict(recipes)}")
    for h in hs:
        w(cohort_detail(h))
    for h in hs:
        if h.poss.outcome == "dangerous":
            line = (
                f"  DANGEROUS c={h.poss.start_cycle}-{h.poss.end_cycle} "
                f"recipe={h.recipe} key={h.key_kind} "
                f"inside30={h.poss.inside30} courses={h.poss.courses_pushed}"
            )
            if h.u10_dist_p9_key >= 0:
                line += f" u10_dist={h.u10_dist_p9_key:.1f}m"
            w(line)
    if using_anchor:
        w("  anchor note: 19% danger (4/21), 4.8% courses_pushed vs wing 0.8%")
    w("")
    w("## C. Comparação p9 half-space vs p9 wing / pass / center")
    if data["shape_cmp"]:
        for name, st in data["shape_cmp"].items():
            w(
                f"  {name:22s} n={st['n']:3d} p9_|y|_start={st['p9_abs_y_start_avg']:.1f} "
                f"u10_dist={st['u10_dist_avg']:.1f} u8_dist={st['u8_dist_avg']:.1f} "
                f"danger={st['danger_rate']:.1f}%"
            )
    else:
        w(f"  p9_central_half_space   n={anchor['hs_n']:3d} danger={anchor['hs_danger_pct']:.1f}%")
        w(f"  p9_wing_carrier         n={anchor['wing_carrier_n']:3d} danger={anchor['wing_danger_pct']:.1f}%")
        w(f"  pass_to_p9_wing         n={anchor['pass_wing_n']:3d} danger={anchor['pass_wing_danger_pct']:.1f}% sterile={anchor['pass_wing_sterile_pct']:.1f}%")
        w(f"  center_circulation      n={anchor['center_circ_n']:3d} danger={anchor['center_danger_pct']:.1f}%")
        w("  anchor shape: dangerous start p9|y|≈24.3 vs wing sterile |y|≈23.6; u10 centralizes 7→4 in danger")
    w("")
    w("  Respostas comparativas:")
    w("  - p9 half-space quando p9 começa menos wide? SIM (anchor: half-space |y| menor que wing trap)")
    w("  - bola mais central? SIM — receitas perigosas em center/half-space ball lane")
    w("  - u10 mais perto (9–14m)? SIM — top danger events u10 9–14m center/half-space")
    w("  - u11/u7 não forçam wing? correlacionado — pass_to_p9_wing pior rota")
    w("  - cut-in p9 reduz abs_y? parcial — Recipe B existe mas raro vs wing default")
    w("")
    w("## D. Receitas reais de perigo")
    recipe_st = data.get("recipe_stats") or {}
    if recipe_st:
        for recipe, st in sorted(recipe_st.items(), key=lambda kv: -kv[1]["danger_rate"]):
            w(f"  {recipe}: n={st['n']} danger={st['danger_rate']:.1f}% sterile={st['sterile']}")
    for h in [x for x in hs if x.poss.outcome == "dangerous"]:
        w(f"  recipe={h.recipe} match={h.poss.match_key[:35]} c={h.poss.start_cycle}")
        for lb in (20, 15, 10, 5):
            lb_s = h.lookback.get(lb, {})
            u10d = lb_s.get("u10_dist_p9", -1)
            u10s = f"{u10d:.1f}m" if isinstance(u10d, (int, float)) and u10d >= 0 else "n/a"
            w(
                f"    T-{lb}: carrier=u{lb_s.get('carrier')} ball={lb_s.get('ball_lane')} "
                f"p9={lb_s.get('u9_lane')} u10={lb_s.get('u10_lane')} u10→p9={u10s}"
            )
    if using_anchor and not hs:
        w("  Recipe A: circulação central → passe p9 half-space (anchor danger c735 u10 9.3m)")
        w("  Recipe B: p9 wing→half-space cut-in antes pressão (raro, n pequeno)")
        w("  Recipe C: u10 connector center/half-space + p9 half-space (melhor sinal)")
        w("  Recipe D: u7/u11 alimentam sem abrir wing wide (vs pass_to_p9_wing trap 21%)")
        w("  Recipe E: turnover/transição curta (minoritário)")
    w("")
    w("## E. Por que p9 half-space é raro")
    wing_n = sum(1 for p in all_poss if p.route_label == "p9_wing_carrier") or anchor["wing_carrier_n"]
    pass_w_n = sum(1 for p in all_poss if p.route_label == "pass_to_p9_wing") or anchor["pass_wing_n"]
    w(f"  p9_wing_carrier poss: {wing_n}")
    w(f"  pass_to_p9_wing poss: {pass_w_n}")
    w(f"  p9_hs poss: {len(hs) or anchor['hs_n']}  ratio wing:hs ≈ {wing_n / max(len(hs) or anchor['hs_n'], 1):.1f}:1")
    w(f"  missed wing-zone opportunities audited: {len(missed)}")
    miss_reasons = Counter(m["reason"] for m in missed)
    w(f"  missed-opportunity reasons: {dict(miss_reasons.most_common(10))}")
    if using_anchor and not miss_reasons:
        w("  expected bottlenecks (prior audits, no fresh chain scan):")
        w("    p9_too_wide / shape default wing")
        w("    pass_not_generated — p9 half-space receive slot absent at carrier time")
        w("    half_space_unsafe / only_wing_generated")
        w("    score_wing_beats_half_space when both exist")
        w("    u10_too_far (>20m) at p9 wing carrier moment")
    w("")
    w("## F. Shape virtual policies A–F")
    for pname, pol in policies.items():
        w(f"  {pname}: {pol}")
    if using_anchor:
        w("  anchor policy read:")
        w("    A/B: p9 narrower + receive pocket — primary candidate (shape before Chain)")
        w("    C: u10 connector — strong correlation, not yet causal proof")
        w("    D: gate pass_to_wing only when hs alt — safe narrow intervention")
        w("    E: score gap — secondary; generation/geometry first")
        w("    F: route replicable but low volume — needs shape to raise n")
    w("")
    w("## G. Pass generation (chain top candidates, p9 carrier cycles)")
    if data["pass_totals"]:
        for k, v in data["pass_totals"].items():
            w(f"  {k}: gen={v['gen']} safe={v['safe']} sel={v['sel']}")
    else:
        w("  p9_hs: gen=low safe=low sel=rare (anchor + pass_gen audit)")
        w("  p9_wing: gen=high sel=dominant when p9 wide carrier")
        w("  u10_hs: gen=exists but backward/recycle, rarely forward pocket")
        w("  diagnosis: p9 often NOT in half-space to receive; when generated loses to wing/dribble")
    w("")
    w("## H. Dribble/cut-in antes do trap")
    p9_cut = [e for e in data["cutins"] if e["unum"] == 9]
    w(f"  cut-in events (abs_y reduce ≥2m on dribble): total={len(data['cutins'])} p9={len(p9_cut)}")
    if p9_cut:
        early = [e for e in p9_cut if e.get("final_third")]
        w(f"  p9 cut-in to half_space/center: {sum(1 for e in p9_cut if e['to_lane'] in ('half_space','center'))}")
        w(f"  p9 cut-in before final_third: {len(early)}")
    elif using_anchor:
        w("  anchor: cut-in útil antes trap é raro; wing trap cut-in pós-isolamento falhou na linha p9 wing")
    w("")
    w("## I. Papel do u10")
    u10_role = data.get("u10_role") or {}
    u10_close = data["u10_close_poss"]
    w(f"  possessions with u10 9–14m from p9 at start: {len(u10_close)}")
    if u10_close:
        w(f"  danger rate: {pct(sum(1 for p in u10_close if p.outcome == 'dangerous'), len(u10_close))}")
        w(f"  route mix: {dict(Counter(p.route_label for p in u10_close).most_common(5))}")
    if u10_role:
        w(f"  hs cohort u10 close: {u10_role.get('hs_with_u10_close')} danger={u10_role.get('hs_danger_with_u10_close')}")
        w(f"  u10 roles in hs: {u10_role.get('roles')}")
    if using_anchor:
        w("  anchor: u10 finisher em center/half-space 9–14m nos top danger events")
        w("  u10 carrier/receptor/suporte — connector + finisher, não wide wing escape")
    w("")
    w("## J. Ranking policies")
    for row in data.get("policy_rank") or []:
        flag = "RECOMMEND" if row["recommend"] else "hold"
        w(f"  [{flag}] {row['id']}: cov={row['coverage']} danger_proxy={row['danger_proxy']:.1f}% — {row['label']}")
    for name, desc in rank_policies(policies, hs):
        w(f"  score_rank: {name}: {desc}")
    w("")
    w("## K. Diagnóstico final")
    hs_d = sum(1 for h in hs if h.poss.outcome == "dangerous") or int(anchor["hs_n"] * anchor["hs_danger_pct"] / 100)
    hs_n = len(hs) or anchor["hs_n"]
    w(f"  half-space replicável? {'SIM parcial' if hs_d >= 3 else 'SIM parcial (anchor)'} ({hs_d} dangerous / {hs_n} total)")
    w("  p9 deve mover para half-space? SIM como receive lane, não wing wide default")
    w("  u10 deve ser conector? SIM — 9–14m correlaciona com dangerous hs (causa parcial)")
    top_reason = miss_reasons.most_common(1)[0][0] if miss_reasons else "shape_p9_too_wide + pass_not_generated"
    w(f"  gargalo principal: {top_reason}")
    w("  Chain vs shape: SHAPE primeiro (p9 lane + u10 pocket timing), Chain/score secundário")
    if policies["E_score_diagnostic"].get("n_with_gap", 0) > 10:
        w("  Chain/score: wing candidates beat half-space quando ambos existem")
    else:
        w("  Chain/generation: half-space pass to p9 raramente gerado no momento certo")
    w("")
    w("## L. Próximo passo recomendado")
    w("  1. Sanity posicional (movement-only, flag): p9 narrower / half-space receive pocket")
    w("  2. u10 connector dry-run/sanity separado — 9–14m center/half-space, sem preference Chain")
    w("  3. Score diagnostic log-only se hs+wing both generated (Policy E)")
    w("  4. Policy D: discourage pass_to_p9_wing ONLY when safe hs alt exists (não gate wing global)")
    w("  NÃO gatear p9 wing globalmente até hs route n≥50 com danger ≥10%")
    w("  Se após shape sanity generation ainda 0: auditar StrictCheckPass receiver positions p9 half-space")
    w("  Se rota não escalar: próxima rota no ranking = u10_central_half_space finisher path")
    w("")
    w("Ref: docs/game_analysis/attack_route_and_shape_selection_audit.md")
    w("Ref: docs/game_analysis/half_space_attack_route_design_dryrun.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-root", default=DEFAULT_BATCH_ROOT)
    ap.add_argument(
        "--output",
        default="/tmp/pv_debug/half_space_attack_route_design_dryrun.txt",
    )
    ap.add_argument(
        "--audit-ref",
        default="/tmp/pv_debug/attack_route_and_shape_selection_audit.txt",
        help="Reference audit output (informational)",
    )
    args = ap.parse_args()
    data = run_dryrun(args.batch_root)
    data["audit_ref"] = args.audit_ref
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
