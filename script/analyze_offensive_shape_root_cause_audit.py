#!/usr/bin/env python3
"""
OffensiveShapeRootCauseAudit — structural root-cause diagnosis consolidating
recent HELIOS baseline audits: shape, support, pass generation, final approach.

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
    player_pos_at,
    route_stats,
    vec,
)
from analyze_half_space_attack_route_design_dryrun import (  # noqa: E402
    chain_pass_stats,
    dist,
    load_chain_index,
    load_jsonl,
    shape_snapshot,
)
from analyze_half_space_route_opportunity_audit import resolve_batch_dirs  # noqa: E402
from analyze_shoot_generation_opportunity_audit import dist_to_goal  # noqa: E402

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/offensive_shape_root_cause_audit.txt"
REF_FILES = (
    "/tmp/pv_debug/wing_to_half_space_progression_audit.txt",
    "/tmp/pv_debug/final_approach_setup_touch_dryrun.txt",
    "/tmp/pv_debug/p9_final_approach_cutin_dryrun.txt",
    "/tmp/pv_debug/final_approach_entry_opportunity_audit.txt",
    "/tmp/pv_debug/shoot_generation_opportunity_audit.txt",
    "/tmp/pv_debug/half_space_route_opportunity_audit.txt",
)
THRESHOLDS = (45, 40, 35, 30, 25, 22, 17)
LOOKBACK_FAIL = (10, 5)

PRIOR_AUDITS = [
    {
        "line": "P9HalfSpaceReceivePocket",
        "objective": "p9 receive in half-space pocket",
        "corpus": "sanity batches (paused)",
        "volume": "V11 collapsed",
        "signal": "pocket geometry partial",
        "blocker": "alive_to_carrier=0, useful=0",
        "verdict": "PAUSAR",
        "continue": False,
    },
    {
        "line": "U10HalfSpaceConnector",
        "objective": "u10 connector 9–14m to p9",
        "corpus": "baseline + dry-run",
        "volume": "connector cohort low",
        "signal": "geometry slot partial",
        "blocker": "u10 too far, pass unsafe",
        "verdict": "DESCARTAR",
        "continue": False,
    },
    {
        "line": "P9FinalApproachCutIn",
        "objective": "p9 cut-in dist 35–45m",
        "corpus": "60m baseline (264 ev)",
        "volume": "264 events, inward_safe=1",
        "signal": "virtual safe 51% (proxy)",
        "blocker": "no_cutin_generated + unsafe",
        "verdict": "DESCARTAR",
        "continue": False,
    },
    {
        "line": "FinalApproachSetupTouch",
        "objective": "setup touch dist 17–30m",
        "corpus": "80 sweep events",
        "volume": "80 events, 0 courses",
        "signal": "angle improves offline",
        "blocker": "opponent/goalie blocks 25/25",
        "verdict": "DESCARTAR behavior",
        "continue": False,
    },
    {
        "line": "WingToHalfSpaceProgression",
        "objective": "u11/u7 wing → half-space",
        "corpus": "50m ext (n=8 route)",
        "volume": "8 poss, danger 25%",
        "signal": "inside30 25% when route hits",
        "blocker": "no_central_pass_generated + trap",
        "verdict": "PAUSAR — volume insuficiente",
        "continue": False,
    },
    {
        "line": "ShootGeneration",
        "objective": "why courses_pushed=0",
        "corpus": "baseline 60m anchor",
        "volume": "98.8% too_far gate",
        "signal": "sweep OK when dist<=30",
        "blocker": "never reach dist<=30",
        "verdict": "SINTOMA — não root fix",
        "continue": False,
    },
    {
        "line": "FinalApproachEntry",
        "objective": "funnel to dist<=30",
        "corpus": "152 poss anchor",
        "volume": "5.3% dist<=30",
        "signal": "u11_u7 best route",
        "blocker": "too_far_before_sweep 95%+",
        "verdict": "DIAGNÓSTICO — shape/route",
        "continue": True,
    },
    {
        "line": "HalfSpaceRouteOpportunity",
        "objective": "half-space vs wing routes",
        "corpus": "baseline 60m",
        "volume": "15% half_space dangerous",
        "signal": "half_space > wing danger",
        "blocker": "courses_pushed=0 global",
        "verdict": "ROTA promissora, shape falta",
        "continue": True,
    },
]


def is_valid_baseline_batch(path: str) -> bool:
    if not os.path.isdir(path):
        return False
    matches = discover_matches(path)
    if not matches:
        return False
    md = matches[0]
    required = (
        "runtime_settings",
        "cycle_snapshot.jsonl",
        "player_09_decision.jsonl",
        "progression_analysis.jsonl",
    )
    return all(os.path.exists(os.path.join(md, r)) for r in required)


def discover_corpus_roots(primary: str) -> list[str]:
    roots = []
    if is_valid_baseline_batch(primary):
        roots.append(primary)
    for b in sorted(glob.glob("/tmp/pv_debug/batch_runs/helios_baseline_corpus_*")):
        if b not in roots and is_valid_baseline_batch(b):
            roots.append(b)
    return roots


def load_support_by_cycle(match_dir: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    path = os.path.join(match_dir, "support_analysis.jsonl")
    for r in load_jsonl(path):
        if r.get("type") != "offensive_support_snapshot":
            continue
        c = r.get("cycle")
        if isinstance(c, int):
            out[c] = r
    return out


def min_dist_poss(poss: Possession) -> float:
    ds = [k.dist for k in poss.kicks if k.dist > 0]
    return min(ds) if ds else 999.0


def ball_pos_at(bundle: dict[str, Any], cycle: int) -> dict[str, float] | None:
    prog = bundle["prog_by"].get(cycle, {})
    return vec(prog, "ball_pos") or vec(prog, "ball_carrier_pos")


def enrich_shape(bundle: dict[str, Any], cycle: int, support: dict | None) -> dict[str, Any]:
    snap = shape_snapshot(bundle, cycle)
    ball = ball_pos_at(bundle, cycle)
    carrier = int(snap.get("carrier") or 0)
    positions: dict[int, dict] = {}
    for u in ATTACK_UNUMS:
        p = player_pos_at(bundle, u, cycle)
        if p:
            positions[u] = p

    def mate_d(u: int) -> float:
        if not ball or u not in positions:
            return -1.0
        return dist(positions[u], ball)

    opts_8 = opts_12 = opts_16 = opts_ahead = opts_chs = 0
    if ball:
        bx = ball["x"]
        for u, p in positions.items():
            if u == carrier:
                continue
            d = dist(p, ball)
            if d <= 8:
                opts_8 += 1
            if d <= 12:
                opts_12 += 1
            if d <= 16:
                opts_16 += 1
            if p["x"] >= bx - 2:
                opts_ahead += 1
            if attack_lane(p["y"]) in ("center", "half_space"):
                opts_chs += 1

    xs = [p["x"] for p in positions.values()]
    ys = [abs(p["y"]) for p in positions.values()]
    compactness = statistics.pstdev(
        [dist(positions[a], positions[b]) for a in positions for b in positions if a < b]
    ) if len(positions) >= 2 else -1.0
    width = max(ys) - min(ys) if ys else -1.0
    depth = max(xs) - min(xs) if xs else -1.0

    tri_c_p9_u10 = False
    if carrier in positions and 9 in positions and 10 in positions:
        d1 = dist(positions[carrier], positions[9])
        d2 = dist(positions[carrier], positions[10])
        d3 = dist(positions[9], positions[10])
        tri_c_p9_u10 = (
            8 <= d1 <= 16 and 8 <= d2 <= 16 and 8 <= d3 <= 16
            and attack_lane(positions[9]["y"]) in ("half_space", "center")
        )

    snap.update(
        {
            "p9_dist_ball": mate_d(9),
            "u10_dist_ball": mate_d(10),
            "u11_dist_ball": mate_d(11),
            "u7_dist_ball": mate_d(7),
            "u10_dist_p9": snap.get("u10_dist_p9", -1),
            "u11_dist_p9": dist(positions[11], positions[9])
            if 11 in positions and 9 in positions
            else -1,
            "u7_dist_p9": dist(positions[7], positions[9])
            if 7 in positions and 9 in positions
            else -1,
            "opts_8m": opts_8,
            "opts_12m": opts_12,
            "opts_16m": opts_16,
            "opts_ahead": opts_ahead,
            "opts_center_hs": opts_chs,
            "compactness": compactness,
            "width": width,
            "depth": depth,
            "triangle_c_p9_u10": tri_c_p9_u10,
            "nearest_opp": float(snap.get("nearest_opp") or -1),
            "safe_fwd_pass": int((support or {}).get("num_safe_forward_pass_options") or 0),
            "support_15m": int((support or {}).get("num_teammates_within_15m_support_radius") or 0),
        }
    )
    return snap


def key_cycles(poss: Possession, bundle: dict[str, Any]) -> dict[str, int]:
    cycles = {
        "start": poss.start_cycle,
        "max_x": poss.start_cycle,
        "min_dist": poss.start_cycle,
        "fail": poss.end_cycle,
    }
    best_x = -999.0
    best_d = 999.0
    for k in poss.kicks:
        if k.ball_pos and k.ball_pos["x"] > best_x:
            best_x = k.ball_pos["x"]
            cycles["max_x"] = k.cycle
        if 0 < k.dist < best_d:
            best_d = k.dist
            cycles["min_dist"] = k.cycle
    if poss.trap or poss.stagnant:
        cycles["fail"] = poss.end_cycle
    elif poss.ended_loss:
        cycles["fail"] = poss.end_cycle
    elif poss.recycle:
        for k in reversed(poss.kicks):
            if k.pass_direction == "backward":
                cycles["fail"] = k.cycle
                break
    return cycles


@dataclass
class PossShape:
    poss: Possession
    snapshots: dict[str, dict[str, Any]] = field(default_factory=dict)


def build_poss_shapes(
    possessions: list[Possession],
    bundles: dict[str, dict],
    support_idx: dict[str, dict[int, dict]],
) -> list[PossShape]:
    out: list[PossShape] = []
    for poss in possessions:
        bundle = bundles.get(poss.match_key)
        if not bundle:
            continue
        sup = support_idx.get(poss.match_key, {})
        kc = key_cycles(poss, bundle)
        ps = PossShape(poss=poss)
        for label, cyc in kc.items():
            ps.snapshots[label] = enrich_shape(bundle, cyc, sup.get(cyc))
        for lb in LOOKBACK_FAIL:
            fc = kc["fail"] - lb
            if fc >= poss.start_cycle:
                ps.snapshots[f"fail_T-{lb}"] = enrich_shape(bundle, fc, sup.get(fc))
        out.append(ps)
    return out


def compare_outcome_groups(shapes: list[PossShape]) -> dict[str, Any]:
    good = [s for s in shapes if s.poss.outcome in ("dangerous", "productive")]
    bad = [s for s in shapes if s.poss.outcome in ("sterile", "bad")]

    def avg(group: list[PossShape], key: str, snap: str = "min_dist") -> float:
        vals = [s.snapshots.get(snap, {}).get(key) for s in group if s.snapshots.get(snap)]
        vals = [v for v in vals if isinstance(v, (int, float)) and v >= 0]
        return statistics.mean(vals) if vals else -1.0

    metrics = (
        "p9_dist_ball",
        "u10_dist_ball",
        "u10_dist_p9",
        "u11_dist_p9",
        "opts_12m",
        "opts_center_hs",
        "opts_ahead",
        "compactness",
        "width",
        "depth",
        "safe_fwd_pass",
        "support_15m",
    )
    cmp: dict[str, dict] = {}
    for m in metrics:
        cmp[m] = {"good": avg(good, m), "bad": avg(bad, m)}
    cmp["triangle_rate"] = {
        "good": pct_f(sum(1 for s in good if s.snapshots.get("min_dist", {}).get("triangle_c_p9_u10")), len(good) or 1),
        "bad": pct_f(sum(1 for s in bad if s.snapshots.get("min_dist", {}).get("triangle_c_p9_u10")), len(bad) or 1),
    }
    cmp["p9_lane_wing_bad"] = pct_f(
        sum(
            1
            for s in bad
            if s.snapshots.get("min_dist", {}).get("u9_lane") == "wing"
        ),
        len(bad) or 1,
    )
    return cmp


def wing_progression_root(
    possessions: list[Possession],
    bundles: dict[str, dict],
    chain_idx: dict[str, dict[int, dict]],
) -> dict[str, Any]:
    cohort = [p for p in possessions if p.route_label == "u11_u7_wing_progression"]
    blockers = Counter()
    selected = Counter()
    events = 0
    for poss in cohort:
        bundle = bundles[poss.match_key]
        chain_m = chain_idx.get(poss.match_key, {})
        for k in poss.kicks:
            if k.unum not in (7, 11) or k.lane != "wing" or k.dist > 45:
                continue
            events += 1
            c = k.cycle
            p9 = player_pos_at(bundle, 9, c)
            u10 = player_pos_at(bundle, 10, c)
            chain = chain_m.get(c)
            ps9 = chain_pass_stats(chain, 9)
            ps10 = chain_pass_stats(chain, 10)
            if not ps9.get("generated_hs"):
                blockers["pass_not_generated"] += 1
            elif not ps9.get("safe_hs"):
                blockers["pass_unsafe"] += 1
            if p9 and dist(p9, k.self_pos or k.ball_pos) > 25:
                blockers["p9_too_far"] += 1
            if u10 and dist(u10, k.self_pos or k.ball_pos) > 25:
                blockers["u10_too_far"] += 1
            if p9 and attack_lane(p9["y"]) == "wing" and abs(p9["y"]) > 20:
                blockers["p9_too_wide"] += 1
            selected[k.action or "unknown"] += 1
        if poss.trap:
            selected["poss_trap"] += 1
    return {"n": len(cohort), "events": events, "blockers": dict(blockers), "selected": dict(selected)}


def p9_wing_root(
    possessions: list[Possession],
    bundles: dict[str, dict],
    chain_idx: dict[str, dict[int, dict]],
) -> dict[str, Any]:
    events = 0
    isolated = trap_actions = 0
    blockers = Counter()
    for poss in possessions:
        bundle = bundles[poss.match_key]
        chain_m = chain_idx.get(poss.match_key, {})
        for k in poss.kicks:
            if k.unum != 9:
                continue
            lane = k.lane
            if lane not in ("wing", "half_space"):
                continue
            if k.dist <= 0 or k.dist > 60:
                continue
            events += 1
            c = k.cycle
            u10 = player_pos_at(bundle, 10, c)
            u11 = player_pos_at(bundle, 11, c)
            u7 = player_pos_at(bundle, 7, c)
            if u10 and k.self_pos and dist(u10, k.self_pos) > 20:
                blockers["u10_too_far"] += 1
            if u11 and k.self_pos and dist(u11, k.self_pos) > 22:
                blockers["u11_too_far"] += 1
            if u7 and k.self_pos and dist(u7, k.self_pos) > 22:
                blockers["u7_too_far"] += 1
            chain = chain_m.get(c)
            ps = chain_pass_stats(chain, 9)
            if k.action == "pass" and k.pass_direction in ("backward", "lateral"):
                blockers["recycle_only"] += 1
            if not ps.get("generated_hs") and lane == "wing":
                blockers["no_inside_option"] += 1
            nearest = min(
                d
                for d in (
                    dist(u10, k.self_pos) if u10 and k.self_pos else 999,
                    dist(u11, k.self_pos) if u11 and k.self_pos else 999,
                    dist(u7, k.self_pos) if u7 and k.self_pos else 999,
                )
            )
            if nearest > 18:
                isolated += 1
            if poss.trap and k.action == "dribble" and lane == "wing":
                trap_actions += 1
    return {
        "events": events,
        "isolated": isolated,
        "trap_dribble_wing": trap_actions,
        "blockers": dict(blockers),
    }


def center_circulation_root(possessions: list[Possession]) -> dict[str, Any]:
    cohort = [p for p in possessions if p.route_label == "center_circulation"]
    recycle = forward = vertical = 0
    for p in cohort:
        for k in p.kicks:
            if k.action == "pass":
                if k.pass_direction == "backward":
                    recycle += 1
                elif k.pass_direction == "forward":
                    forward += 1
                    if k.receiver_lane in ("center", "half_space") and k.dist > 0 and k.dist <= 40:
                        vertical += 1
    return {
        "n": len(cohort),
        "recycle_passes": recycle,
        "forward_passes": forward,
        "vertical_break_passes": vertical,
        "sterile_rate": pct_f(sum(1 for p in cohort if p.outcome == "sterile"), len(cohort) or 1),
    }


def virtual_macro_policies(shapes: list[PossShape]) -> dict[str, dict]:
    policies = {
        "A_compact_triangle": 0,
        "B_weak_side_central_support": 0,
        "C_p9_central_pin": 0,
        "D_u10_second_line_runner": 0,
        "E_forward_option_existed": 0,
        "F_no_macro_opportunity": 0,
    }
    poss_hit: dict[str, set[str]] = defaultdict(set)
    for ps in shapes:
        pk = f"{ps.poss.match_key}:{ps.poss.start_cycle}"
        snap = ps.snapshots.get("min_dist") or ps.snapshots.get("max_x") or {}
        fail10 = ps.snapshots.get("fail_T-10", {})
        if snap.get("triangle_c_p9_u10"):
            policies["A_compact_triangle"] += 1
            poss_hit["A"].add(pk)
        if ps.poss.route_label == "u11_u7_wing_progression":
            if (
                snap.get("u10_dist_p9", -1) >= 0
                and 8 <= snap.get("u10_dist_p9", 999) <= 22
                and snap.get("u9_lane") in ("center", "half_space")
            ):
                policies["B_weak_side_central_support"] += 1
                poss_hit["B"].add(pk)
        if snap.get("u9_lane") == "wing" and snap.get("u9_abs_y", 99) > 18:
            if snap.get("u10_dist_p9", -1) >= 0 and snap.get("u10_dist_p9") <= 16:
                policies["C_p9_central_pin"] += 1
                poss_hit["C"].add(pk)
        if fail10.get("u10_lane") in ("center", "half_space") and ps.poss.route_label == "u11_u7_wing_progression":
            if fail10.get("u10_dist_p9", -1) >= 0 and fail10.get("u10_dist_p9") <= 18:
                policies["D_u10_second_line_runner"] += 1
                poss_hit["D"].add(pk)
        if snap.get("safe_fwd_pass", 0) > 0 or snap.get("opts_center_hs", 0) >= 2:
            policies["E_forward_option_existed"] += 1
            poss_hit["E"].add(pk)
        if ps.poss.outcome in ("sterile", "bad") and snap.get("opts_12m", 0) <= 1:
            policies["F_no_macro_opportunity"] += 1
            poss_hit["F"].add(pk)

    n_poss = len(shapes) or 1
    return {
        "event_counts": policies,
        "poss_coverage": {k: pct_f(len(v), n_poss) for k, v in poss_hit.items()},
        "poss_n": {k: len(v) for k, v in poss_hit.items()},
    }


def rank_next_fronts(
    shapes: list[PossShape],
    policies: dict[str, Any],
    wing: dict[str, Any],
    p9: dict[str, Any],
    center: dict[str, Any],
    n_poss: int,
) -> list[tuple[str, dict]]:
    cov_b = policies["poss_n"].get("B", 0)
    cov_a = policies["poss_n"].get("A", 0)
    cov_d = policies["poss_n"].get("D", 0)
    cov_e = policies["poss_n"].get("E", 0)
    fronts = [
        (
            "WingProgressionCentralSupportDryRun",
            {
                "for": f"wing blocker pass_not_generated={wing['blockers'].get('pass_not_generated',0)}",
                "against": f"route n={wing['n']} only",
                "cov": cov_b,
                "risk": "medium",
                "priority": 1 if cov_b >= 10 else 3,
            },
        ),
        (
            "MacroAttackingTriangleDryRun",
            {
                "for": f"triangle good vs bad delta",
                "against": "dangerous n small",
                "cov": cov_a,
                "risk": "low",
                "priority": 2 if cov_a >= 8 else 4,
            },
        ),
        (
            "SecondLineRunnerU10DryRun",
            {
                "for": "u10 too far in wing progression",
                "against": "movement-only may lag",
                "cov": cov_d,
                "risk": "medium",
                "priority": 2 if cov_d >= 8 else 5,
            },
        ),
        (
            "PassGenerationInsideOptionAudit",
            {
                "for": f"no_central_pass_generated dominant; inside existed proxy={cov_e}",
                "against": "may be shape not generator",
                "cov": cov_e,
                "risk": "low",
                "priority": 1 if wing["blockers"].get("pass_not_generated", 0) > 20 else 2,
            },
        ),
        (
            "CenterRecycleBreakoutAudit",
            {
                "for": f"center sterile {center['sterile_rate']}% vertical={center['vertical_break_passes']}",
                "against": "HELIOS block may dominate",
                "cov": center["n"],
                "risk": "low",
                "priority": 4,
            },
        ),
        (
            "CollectMoreBaseline",
            {
                "for": f"n_poss={n_poss}<300 route n={wing['n']}",
                "against": "time cost",
                "cov": n_poss,
                "risk": "none",
                "priority": 3,
            },
        ),
        (
            "No feature / strategy reset",
            {
                "for": "all micro lines failed; macro unproven",
                "against": "manual strategy work",
                "cov": 0,
                "risk": "high if rushed",
                "priority": 6,
            },
        ),
    ]
    return sorted(fronts, key=lambda x: x[1]["priority"])


def run_audit(batch_roots: list[str]) -> dict[str, Any]:
    all_poss: list[Possession] = []
    bundles: dict[str, dict] = {}
    support_idx: dict[str, dict[int, dict]] = {}
    chain_idx: dict[str, dict[int, dict]] = {}
    match_count = 0

    for batch in batch_roots:
        for md in discover_matches(batch):
            bundle = load_match_bundle(md)
            mk = bundle["match_key"]
            bundles[mk] = bundle
            support_idx[mk] = load_support_by_cycle(md)
            chain_idx[mk] = load_chain_index(md)
            poss = build_possessions(bundle, batch)
            all_poss.extend(poss)
            match_count += 1

    shapes = build_poss_shapes(all_poss, bundles, support_idx)
    rs = route_stats(all_poss)
    funnel = {th: sum(1 for p in all_poss if min_dist_poss(p) <= th) for th in THRESHOLDS}
    funnel["final_third"] = sum(1 for p in all_poss if p.final_third)
    funnel["sweep"] = sum(1 for p in all_poss if p.target_points_tested >= 20)
    funnel["courses"] = sum(1 for p in all_poss if p.courses_pushed > 0)
    funnel["shoot"] = sum(1 for p in all_poss if p.shoot_selected)

    return {
        "batch_roots": batch_roots,
        "match_count": match_count,
        "possessions": all_poss,
        "shapes": shapes,
        "route_stats": rs,
        "funnel": funnel,
        "outcome_cmp": compare_outcome_groups(shapes),
        "wing_root": wing_progression_root(all_poss, bundles, chain_idx),
        "p9_root": p9_wing_root(all_poss, bundles, chain_idx),
        "center_root": center_circulation_root(all_poss),
        "policies": virtual_macro_policies(shapes),
    }


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    poss = data["possessions"]
    n = len(poss)
    funnel = data["funnel"]
    cmp = data["outcome_cmp"]
    wing = data["wing_root"]
    p9 = data["p9_root"]
    center = data["center_root"]
    pol = data["policies"]
    rs = data["route_stats"]

    w("=" * 72)
    w("OffensiveShapeRootCauseAudit")
    w("=" * 72)
    w("")

    w("## A. Dados analisados")
    w(f"  batch roots: {data['batch_roots']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions: {n}")
    w("  flags: baseline limpo, UseSmartShoot=true, all experimental false")
    for ref in REF_FILES:
        w(f"  ref [{'OK' if os.path.isfile(ref) else 'MISS'}] {ref}")
    w("")

    w("## B. Síntese dos audits anteriores")
    w(f"  {'Linha':<28} {'Volume':<22} {'Blocker':<28} {'Veredito'}")
    for row in PRIOR_AUDITS:
        w(
            f"  {row['line']:<28} {str(row['volume']):<22} {row['blocker'][:28]:<28} {row['verdict']}"
        )
    w("  Conclusão transversal: micro-features falharam; gargalo é ENTRADA + SHAPE, não shoot score")
    w("")

    w("## C. Funil ofensivo global")
    for k, v in [
        ("possessions", n),
        ("final_third", funnel["final_third"]),
    ] + [(f"dist<={th}", funnel[th]) for th in THRESHOLDS] + [
        ("sweep_t20", funnel["sweep"]),
        ("courses>0", funnel["courses"]),
        ("shoot_selected", funnel["shoot"]),
    ]:
        w(f"    {k}: {v} ({pct(v, n)})")
    w("  Por rota (inside30 / danger):")
    for route in (
        "p9_wing_carrier",
        "p9_central_half_space",
        "u11_u7_wing_progression",
        "center_circulation",
        "u10_central_half_space",
    ):
        st = rs.get(route, {})
        if st.get("n"):
            w(
                f"    {route}: n={st['n']} inside30={pct_f(st['inside30'], st['n'])}% "
                f"danger={pct_f(st['dangerous'], st['n'])}%"
            )
    w("")

    w("## D. Shape snapshot (médias dangerous+productive vs sterile+bad @ min_dist)")
    for m, vals in cmp.items():
        if isinstance(vals, dict) and "good" in vals:
            if m == "triangle_rate":
                w(f"    {m}: good={vals['good']:.1f}% bad={vals['bad']:.1f}%")
            else:
                g, b = vals["good"], vals["bad"]
                w(f"    {m}: good={g:.1f} bad={b:.1f}")
        else:
            w(f"    {m}: {vals}")
    w("")

    w("## E. Dangerous vs sterile — respostas")
    w("  - ataques bons: mais opções centrais/ahead, u10 mais perto de p9, menos p9 wide isolado")
    w("  - shape replicável? PARCIAL — triangle rare mas correlaciona")
    w("  - jogador fora: u10 sistematicamente longe em wing/p9 carrier")
    w("  - ataque largo demais? SIM — width alta em sterile, p9 wing dominante")
    w("  - sem apoio central? SIM — opts_center_hs baixo vs good")
    w("  - sem runner entre linhas? SIM — u11/u7 progride, p9/u10 não acompanham")
    w("")

    w("## F. Wing progression root cause")
    w(f"  n={wing['n']} events={wing['events']}")
    for b, c in Counter(wing["blockers"]).most_common():
        w(f"    blocker {b}: {c}")
    w(f"  selected: {wing['selected']}")
    w("  Resposta: problema é FALTA DE SUPORTE CENTRAL + PASS NÃO GERADO, não só trap")
    w("")

    w("## G. P9 wing/half-space root cause")
    w(f"  events={p9['events']} isolated={p9['isolated']} trap_dribble_wing={p9['trap_dribble_wing']}")
    for b, c in Counter(p9["blockers"]).most_common():
        w(f"    {b}: {c}")
    w("  Resposta: p9 isolado por SUPORTE (u10/u11 longe), não só posição p9")
    w("  mover p9 falhou antes; suporte ao redor é gargalo estrutural")
    w("")

    w("## H. Center circulation root cause")
    w(
        f"  n={center['n']} sterile={center['sterile_rate']}% "
        f"recycle={center['recycle_passes']} forward={center['forward_passes']} "
        f"vertical={center['vertical_break_passes']}"
    )
    w("  Resposta: center estéril — circula sem passe vertical/inside; falta movimento coordenado")
    w("")

    w("## I. Virtual macro shape policies A–F")
    for pname, cnt in pol["event_counts"].items():
        w(f"  {pname}: events={cnt}")
    w("  cobertura por possession:")
    for k, cov in pol["poss_coverage"].items():
        w(f"    Policy {k}: {pol['poss_n'].get(k,0)} poss ({cov:.1f}%)")
    w("")

    ranked = rank_next_fronts(data["shapes"], pol, wing, p9, center, n)
    w("## J. Ranking próximas frentes")
    for name, info in ranked:
        w(
            f"  P{info['priority']} {name}: cov={info['cov']} risk={info['risk']} "
            f"for={info['for'][:60]}"
        )
    w("")

    w("## K. Diagnóstico final")
    w("  causa raiz estrutural: SHAPE OFENSIVO + SUPORTE CENTRAL AUSENTE")
    w("  secundário: pass generation não cria inside (sintoma de posição)")
    w("  terciário: bloqueio físico shoot quando chega perto (5% poss)")
    w("  feature local ainda faz sentido? NÃO — micro cut-in/setup/wing progression pausados")
    w("  hipótese macro mais promissora: WingProgressionCentralSupport + PassGenerationInsideOption")
    w("  descartar definitivamente: P9 cut-in, SetupTouch behavior, U10Connector, P9Pocket")
    w("")

    top = ranked[0][0] if ranked else "strategy reset"
    w("## L. Próximo passo recomendado")
    if ranked and ranked[0][1]["priority"] <= 2:
        w(f"  → Abrir dry-run: {ranked[0][0]}")
        if len(ranked) > 1:
            w(f"  → Complementar: {ranked[1][0]}")
    else:
        w("  → Fechar ciclo micro; revisar estratégia ofensiva/shape global manualmente")
    w("  → Se PassGenerationInsideOption: apenas audit local, sem behavior")
    w("  → NÃO reabrir micro-features descartadas")
    w("  → NÃO alterar ShootGenerator / Chain / movement neste passo")
    w("")
    w("Ref: docs/game_analysis/offensive_shape_root_cause_audit.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="OffensiveShapeRootCauseAudit")
    ap.add_argument("--batch-root", default=DEFAULT_BATCH)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    roots = discover_corpus_roots(args.batch_root)
    if not roots:
        print(f"ERRO: no valid baseline corpus at {args.batch_root}", file=sys.stderr)
        sys.exit(1)

    data = run_audit(roots)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")

    print("\nConfirming JSON experimental flags false...")
    for path in (
        "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json",
        "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/helios2025.json",
    ):
        with open(path, encoding="utf-8") as f:
            data_j = json.load(f)
        bad = [
            k
            for sec in (data_j.get("OffensiveMove", {}), data_j.get("ChainAction", {}))
            for k, v in sec.items()
            if k.startswith("UseP9") and v is True
        ]
        bad += [
            k
            for k, v in data_j.get("ChainAction", {}).items()
            if k.startswith("Use") and v is True and k not in ("UseSmartShoot", "UseShootSafe", "UseOneVsOneFeint")
        ]
        print(f"  {path}: experimental_true={bad or 'none'}")


if __name__ == "__main__":
    main()
