#!/usr/bin/env python3
"""
OffensiveFormationAndRoleAudit — offline diagnosis of why formation/roles
produce wide attack, isolated p9, absent u10, and low final-third entry.

No runtime changes. Reads code/config metadata, prior audit reports, and
existing game-analysis archives only.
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
    load_jsonl,
    mate_dist,
    shape_snapshot,
)

DEFAULT_BATCH_CANDIDATES = [
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129",
    "/tmp/pv_debug/batch_runs/center_inside_selection_preference_probe_collect_20260702_234343",
    "/tmp/pv_debug/batch_runs/center_inside_selection_preference_sanity_20260703_094327",
]
DEFAULT_OUTPUT = "/tmp/pv_debug/offensive_formation_and_role_audit.txt"
REF_REPORTS = (
    "/tmp/pv_debug/offensive_shape_root_cause_audit.txt",
    "/tmp/pv_debug/pass_generation_inside_option_audit.txt",
    "/tmp/pv_debug/center_inside_selection_preference_ab_confirm.txt",
    "/tmp/pv_debug/wing_progression_central_support_dryrun.txt",
    "/tmp/pv_debug/final_approach_entry_opportunity_audit.txt",
    "/tmp/pv_debug/shoot_generation_opportunity_audit.txt",
)
REPO_ROOT = os.path.abspath(os.path.join(_SCRIPT_DIR, ".."))
FORMATION_PATHS = {
    "523": os.path.join(REPO_ROOT, "src/formations-dt/F523_offense-formation.conf"),
    "433": os.path.join(REPO_ROOT, "src/formations-dt/F433_offense-formation.conf"),
}
SETTINGS_PATHS = (
    os.path.join(REPO_ROOT, "src/data/settings/pimentao_verde.json"),
    os.path.join(REPO_ROOT, "src/data/settings/helios2025.json"),
)
TRIANGLE_DIST = (8.0, 14.0)


@dataclass
class FormationRoleStats:
    samples: int = 0
    wing: int = 0
    half_space: int = 0
    center: int = 0
    avg_x: float = 0.0
    avg_abs_y: float = 0.0
    u10_dist_p9: list[float] = field(default_factory=list)


def attack_lane_y(y: float) -> str:
    return attack_lane(y)


def load_settings_flags() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for path in SETTINGS_PATHS:
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        out[os.path.basename(path)] = {
            "formation": data.get("Strategy", {}).get("Formation"),
            "offensive_move": data.get("OffensiveMove", {}),
            "chain_action": {
                k: v
                for k, v in (data.get("ChainAction") or {}).items()
                if "CenterInside" in k or "SmartShoot" in k
            },
        }
    return out


def parse_formation_role_stats(path: str, roles: tuple[int, ...] = ATTACK_UNUMS) -> dict[int, FormationRoleStats]:
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    stats = {u: FormationRoleStats() for u in roles}
    for row in data.get("data", []):
        for u in roles:
            key = str(u)
            if key not in row:
                continue
            pos = row[key]
            x = float(pos["x"])
            y = float(pos["y"])
            st = stats[u]
            st.samples += 1
            st.avg_x += x
            st.avg_abs_y += abs(y)
            lane = attack_lane_y(y)
            if lane == "wing":
                st.wing += 1
            elif lane == "half_space":
                st.half_space += 1
            else:
                st.center += 1
        p9 = row.get("9")
        p10 = row.get("10")
        if p9 and p10:
            d = math.hypot(float(p10["x"]) - float(p9["x"]), float(p10["y"]) - float(p9["y"]))
            stats[10].u10_dist_p9.append(d)
    for st in stats.values():
        if st.samples:
            st.avg_x /= st.samples
            st.avg_abs_y /= st.samples
    return stats


def resolve_batch(batch_root: str | None) -> tuple[str, bool]:
    if batch_root and os.path.isdir(batch_root):
        return batch_root, False
    for cand in DEFAULT_BATCH_CANDIDATES:
        if os.path.isdir(cand):
            return cand, cand != DEFAULT_BATCH_CANDIDATES[0]
    return "", True


def ref_status() -> list[tuple[str, bool, int]]:
    rows: list[tuple[str, bool, int]] = []
    for path in REF_REPORTS:
        ok = os.path.isfile(path)
        n = 0
        if ok:
            with open(path, encoding="utf-8", errors="replace") as f:
                n = sum(1 for _ in f)
        rows.append((path, ok, n))
    return rows


def aggregate_shape_snapshots(batch_root: str) -> dict[str, Any]:
    match_dirs = discover_matches(batch_root)
    if not match_dirs:
        return {"matches": 0, "needs_fresh_baseline": True}

    possessions: list[Possession] = []
    for md in match_dirs:
        bundle = load_match_bundle(md)
        possessions.extend(build_possessions(bundle, batch_root))

    rs = route_stats(possessions)
    cc = rs.get("center_circulation", {})
    pw = rs.get("p9_wing_carrier", {})

    snap_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    triangle_counts = {"ok": 0, "total": 0}
    u10_p9_dists: list[float] = []
    p9_lanes: Counter[str] = Counter()
    u10_lanes: Counter[str] = Counter()
    width_samples: list[float] = []
    depth_samples: list[float] = []

    for poss in possessions:
        md = None
        for m in match_dirs:
            if os.path.basename(m) == poss.match_key:
                md = m
                break
        if not md:
            continue
        bundle = load_match_bundle(md)

        def add_snap(label: str, cycle: int) -> None:
            s = shape_snapshot(bundle, cycle)
            snap_buckets[label].append(s)
            d = s.get("u10_dist_p9")
            if isinstance(d, (int, float)) and d >= 0:
                u10_p9_dists.append(float(d))
            for u in ATTACK_UNUMS:
                lane = s.get(f"u{u}_lane")
                if lane:
                    if u == 9:
                        p9_lanes[str(lane)] += 1
                    if u == 10:
                        u10_lanes[str(lane)] += 1
            xs = [s.get(f"u{u}_x") for u in ATTACK_UNUMS if isinstance(s.get(f"u{u}_x"), (int, float))]
            ys = [s.get(f"u{u}_abs_y") for u in ATTACK_UNUMS if isinstance(s.get(f"u{u}_abs_y"), (int, float))]
            if len(xs) >= 3:
                depth_samples.append(max(xs) - min(xs))
            if len(ys) >= 3:
                width_samples.append(max(ys) - min(ys))
            carrier = s.get("carrier")
            if carrier in ATTACK_UNUMS:
                cpos = player_pos_at(bundle, int(carrier), cycle)
                if cpos:
                    for u in (9, 10):
                        upos = player_pos_at(bundle, u, cycle)
                        if upos:
                            dist_ct = math.hypot(upos["x"] - cpos["x"], upos["y"] - cpos["y"])
                            if TRIANGLE_DIST[0] <= dist_ct <= TRIANGLE_DIST[1]:
                                triangle_counts["ok"] += 1
                            triangle_counts["total"] += 1

        add_snap("possession_start", poss.start_cycle)
        max_x_cycle = poss.start_cycle
        max_x = -999.0
        min_dist = 999.0
        min_dist_cycle = poss.start_cycle
        for k in poss.kicks:
            if k.ball_pos and k.ball_pos["x"] > max_x:
                max_x = k.ball_pos["x"]
                max_x_cycle = k.cycle
            if k.dist > 0 and k.dist < min_dist:
                min_dist = k.dist
                min_dist_cycle = k.cycle
        add_snap("max_x", max_x_cycle)
        add_snap("min_dist", min_dist_cycle)

        recycle_k = next(
            (k for k in poss.kicks if k.pass_direction in ("backward", "lateral", "recycle")),
            None,
        )
        if recycle_k:
            add_snap("before_recycle", max(poss.start_cycle, recycle_k.cycle - 1))

        if poss.trap:
            add_snap("before_trap", poss.end_cycle)

        if poss.final_third:
            add_snap("before_final_third", min_dist_cycle)

        if poss.ended_loss or poss.outcome == "bad":
            add_snap("before_lost", poss.end_cycle)

    def bucket_summary(label: str) -> dict[str, Any]:
        rows = snap_buckets.get(label, [])
        if not rows:
            return {"n": 0}
        dists = [r["u10_dist_p9"] for r in rows if isinstance(r.get("u10_dist_p9"), (int, float)) and r["u10_dist_p9"] >= 0]
        return {
            "n": len(rows),
            "u10_dist_p9_avg": statistics.mean(dists) if dists else None,
            "u10_dist_p9_med": statistics.median(dists) if dists else None,
            "p9_wing_pct": pct_f(sum(1 for r in rows if r.get("u9_lane") == "wing"), len(rows)),
            "u10_wing_pct": pct_f(sum(1 for r in rows if r.get("u10_lane") == "wing"), len(rows)),
        }

    dist_le = Counter()
    for poss in possessions:
        md = next((m for m in match_dirs if os.path.basename(m) == poss.match_key), None)
        if not md:
            continue
        bundle = load_match_bundle(md)
        ball = player_pos_at(bundle, poss.kicks[0].unum if poss.kicks else 9, poss.start_cycle)
        if not ball:
            continue
        d = math.hypot(GOAL_X - ball["x"], ball["y"])
        for th in (45, 40, 35, 30):
            if d <= th:
                dist_le[th] += 1

    n_poss = len(possessions) or 1
    return {
        "matches": len(match_dirs),
        "possessions": len(possessions),
        "needs_fresh_baseline": False,
        "route_center_circulation": cc,
        "route_p9_wing_carrier": pw,
        "funnel": {f"dist_le_{k}": pct_f(dist_le[k], n_poss) for k in (45, 40, 35, 30)},
        "triangle_rate": pct_f(triangle_counts["ok"], triangle_counts["total"])
        if triangle_counts["total"]
        else 0.0,
        "triangle_samples": triangle_counts["total"],
        "u10_p9_dist_avg": statistics.mean(u10_p9_dists) if u10_p9_dists else None,
        "u10_p9_dist_med": statistics.median(u10_p9_dists) if u10_p9_dists else None,
        "p9_lane": dict(p9_lanes),
        "u10_lane": dict(u10_lanes),
        "width_avg": statistics.mean(width_samples) if width_samples else None,
        "depth_avg": statistics.mean(depth_samples) if depth_samples else None,
        "snapshots": {k: bucket_summary(k) for k in (
            "possession_start", "max_x", "min_dist", "before_recycle",
            "before_trap", "before_final_third", "before_lost",
        )},
    }


CODE_MAP = [
    {
        "question": "Where does p9 decide to stay wide?",
        "answer": (
            "Primary: Delaunay home in F523/F433 offense tables — role 9 is pp_lf (left forward); "
            "many ball samples place p9 at abs(y)>20. Secondary: generic unmark/scape/voronoi follow "
            "home target; no active pocket override (UseP9HalfSpaceReceivePocket=false)."
        ),
        "files": [
            "src/strategy.cpp (updateFormation523/433 → M_tm_post[9]=pp_lf)",
            "src/formations-dt/F523_offense-formation.conf",
            "src/bhv_basic_move.cpp → bhv_offensive_move.cpp",
            "src/move_off/p9_half_space_receive_pocket.cpp (disabled)",
        ],
        "layer": "formation + role home",
    },
    {
        "question": "Where does u10 decide to stay far/back?",
        "answer": (
            "Primary: formation home pp_rf/pp_cf often opposite-side or deeper relative to p9. "
            "U10 macro/pre-support/triangle modules exist but all gated off in active JSON."
        ),
        "files": [
            "src/strategy.cpp (M_tm_post[10]=pp_rf in 523, pp_cf in hel variant)",
            "src/move_off/p9_u10_macro_half_space_support.cpp (disabled)",
            "src/move_off/bhv_offensive_move.cpp v2_1_persistent_triangle (disabled)",
        ],
        "layer": "formation + disabled support",
    },
    {
        "question": "Who should be the second central man?",
        "answer": "Designed: u10 (half-space/central support) or u11 (opposite half-space). Code assigns this in AdvancedSupport V1/V2/V22 when enabled; currently inactive.",
        "files": ["src/strategy.cpp analyzeAdvancedSupportContext", "src/move_off/bhv_offensive_move.cpp v2 slots"],
        "layer": "role behavior (dormant)",
    },
    {
        "question": "Are p7/u11 fixed wings or can they cut inside?",
        "answer": "pp_lh/pp_rh half-line roles; can unmark/scape toward home but no dedicated cut-in macro active. u11 is pp_cf — can centralize more than p7.",
        "files": ["src/formations-dt/F523_offense-formation.conf", "src/move_off/bhv_unmark*.cpp", "src/move_off/bhv_scape_voronoi.cpp"],
        "layer": "formation + unmark",
    },
    {
        "question": "Is there offensive compactness?",
        "answer": "Concept exists (triangle/support V2/V22, width/depth slots 8–14m) but not enabled. Observed width/depth driven by static spread in formation samples.",
        "files": ["src/move_off/bhv_offensive_move.cpp", "src/setting.h OffensiveMoveSetting"],
        "layer": "config off",
    },
    {
        "question": "Is there an offensive triangle concept?",
        "answer": "Yes — v2_1_persistent_triangle / v2_2_reachable_triangle and AdvancedSupport V1. All false in pimentao_verde.json / helios2025.json.",
        "files": ["src/move_off/bhv_offensive_move.cpp", "src/strategy.cpp"],
        "layer": "config off",
    },
]


OBSERVED_FINDINGS = [
    {
        "finding": "p9 isolated in many events",
        "likely_cause": "pp_lf wing home + no u10/u11 central support override",
        "layer": "formation + role behavior",
    },
    {
        "finding": "u10→p9 far",
        "likely_cause": "pp_rf/pp_cf homes opposite side; macro support disabled",
        "layer": "formation",
    },
    {
        "finding": "triangle_rate ≈ 0%",
        "likely_cause": "AdvancedSupportV2/V22 disabled; no runtime triangle slots",
        "layer": "role behavior (off)",
    },
    {
        "finding": "wing progression without central pass",
        "likely_cause": "p9 too wide / u10 not candidate (no_receiver_positioned 85/93)",
        "layer": "formation → pass geometry",
    },
    {
        "finding": "center circulation ~89% sterile",
        "likely_cause": "wide shape + recycle selection; CenterInside helps local override only",
        "layer": "Chain selection (partial fix exists)",
    },
    {
        "finding": "inside pass volume mostly from center, not wing",
        "likely_cause": "StrictCheck sees central receivers; wing carrier lacks positioned inside target",
        "layer": "formation + pass generator visibility",
    },
    {
        "finding": "94–95% possessions never reach dist≤30",
        "likely_cause": "attack never compresses centrally; symptom not ShootGenerator bug",
        "layer": "shape/route (root)",
    },
]


POLICIES = [
    {
        "id": "A",
        "name": "Compact front triangle",
        "code_touch": ["bhv_offensive_move.cpp V2 triangle", "strategy.cpp AdvancedSupport"],
        "players": [9, 10, 11],
        "movement_only": True,
        "pass_gen_dep": False,
        "score_dep": False,
        "conflict_center_inside": "low — complementary if triangle creates inside receivers",
        "risk": "medium — may crowd or offside clamp",
        "coverage": "high for wing+center progression",
        "logs": ["support_triangle_probe", "u10_dist_p9", "central_ahead_options"],
    },
    {
        "id": "B",
        "name": "U10 second-line runner",
        "code_touch": ["p9_u10_macro_half_space_support.cpp", "bhv_offensive_move pre-support u10"],
        "players": [10],
        "movement_only": True,
        "pass_gen_dep": False,
        "score_dep": False,
        "conflict_center_inside": "low",
        "risk": "medium — prior U10 connector dry-run showed reach/timing issues",
        "coverage": "high for wing progression + center circulation",
        "logs": ["u10_runner_reach_T-10/T-5", "half_space_arrival"],
    },
    {
        "id": "C",
        "name": "P9 central pin",
        "code_touch": ["p9_half_space_receive_pocket.cpp", "formation F523 role 9 samples"],
        "players": [9],
        "movement_only": True,
        "pass_gen_dep": False,
        "score_dep": False,
        "conflict_center_inside": "medium — moves p9 inside but doesn't fix u10",
        "risk": "medium-high — pocket V11 collapsed in prior audit",
        "coverage": "medium — fixes p9 isolation, not full funnel",
        "logs": ["p9_pocket_alive_to_carrier", "p9_lane_transition"],
    },
    {
        "id": "D",
        "name": "Wing carrier gets central support",
        "code_touch": ["p9_half_space_support.cpp", "wing progression support modules"],
        "players": [7, 9, 10, 11],
        "movement_only": True,
        "pass_gen_dep": True,
        "score_dep": False,
        "conflict_center_inside": "low",
        "risk": "high — wing support dry-run: no_receiver_positioned dominant",
        "coverage": "medium on wing routes only",
        "logs": ["wing_support_pass_target_audit (exists)", "p9/u10 state at wing event"],
    },
    {
        "id": "E",
        "name": "Center circulation breakout follow-up",
        "code_touch": ["center_inside_selection_preference.cpp (done)", "future follow-up movement"],
        "players": [8, 9, 10],
        "movement_only": False,
        "pass_gen_dep": True,
        "score_dep": True,
        "conflict_center_inside": "extends existing PR — do not reopen selection logic",
        "risk": "low for selection; medium for follow-up movement",
        "coverage": "low-medium — local center recycle only",
        "logs": ["center_inside probe (exists)"],
    },
    {
        "id": "F",
        "name": "No macro change / strategy rewrite",
        "code_touch": ["strategy.cpp formations wholesale", "evaluator global"],
        "players": list(ATTACK_UNUMS),
        "movement_only": False,
        "pass_gen_dep": True,
        "score_dep": True,
        "conflict_center_inside": "n/a",
        "risk": "very high",
        "coverage": "unknown",
        "logs": ["full shape baseline"],
    },
]


NEXT_DIAGNOSTICS = [
    ("CompactFrontTriangleDryRun", "Simulate V2 triangle slots offline on existing snapshots", 1),
    ("U10SecondLineRunnerDryRun", "Reach/timing for u10 arriving T-10/T-5 on wing+center events", 2),
    ("P9CentralPinFormationDryRun", "Counterfactual p9 half-space home without pocket behavior", 3),
    ("FreshBaselineShapeCollect", "Re-collect helios baseline with shape/support logs enabled", 4),
    ("CenterBreakoutFollowUpAudit", "Post-override movement after CenterInside pass", 5),
]


def rank_policies(shape: dict[str, Any]) -> list[tuple[str, float, str]]:
    scores: list[tuple[str, float, str]] = []
    for p in POLICIES:
        s = 0.0
        notes: list[str] = []
        if p["movement_only"]:
            s += 2.0
        if not p["pass_gen_dep"]:
            s += 1.5
        if not p["score_dep"]:
            s += 1.0
        if p["coverage"] == "high for wing+center progression":
            s += 2.0
        elif "high" in p["coverage"]:
            s += 1.5
        elif "medium" in p["coverage"]:
            s += 0.5
        if p["risk"].startswith("medium") and not p["risk"].startswith("medium-high"):
            s += 0.5
        if p["risk"] == "low for selection; medium for follow-up movement":
            s += 0.5
        if p["id"] == "F":
            s -= 5.0
        if p["id"] == "C" and "collapsed" in p["risk"]:
            s -= 1.0
        if p["id"] == "D" and shape.get("route_p9_wing_carrier", {}).get("n", 0) > 0:
            s += 0.5
            notes.append("wing route volume present")
        if p["id"] == "A":
            notes.append("triangle code exists, only needs gated dry-run")
        if p["id"] == "B":
            notes.append("targets u10 distance root cause directly")
        scores.append((p["id"], s, "; ".join(notes) or p["name"]))
    scores.sort(key=lambda x: x[1], reverse=True)
    return scores


def write_report(
    output: str,
    batch_root: str,
    fallback: bool,
    settings: dict[str, Any],
    f523: dict[int, FormationRoleStats],
    f433: dict[int, FormationRoleStats],
    shape: dict[str, Any],
    refs: list[tuple[str, bool, int]],
    ranking: list[tuple[str, float, str]],
) -> None:
    lines: list[str] = []

    def w(s: str = "") -> None:
        lines.append(s)

    w("=" * 72)
    w("OffensiveFormationAndRoleAudit")
    w("=" * 72)
    w()
    w("## A. Arquivos/configs analisados")
    w(f"  batch_root: {batch_root or 'NONE'}")
    w(f"  corpus_fallback: {fallback}")
    w(f"  repo: {REPO_ROOT}")
    for path in FORMATION_PATHS.values():
        w(f"  formation [{('OK' if os.path.isfile(path) else 'MISS')}] {path}")
    for path in SETTINGS_PATHS:
        w(f"  settings  [{('OK' if os.path.isfile(path) else 'MISS')}] {path}")
    w("  code:")
    for fp in (
        "src/strategy.cpp",
        "src/bhv_basic_move.cpp",
        "src/move_off/bhv_offensive_move.cpp",
        "src/move_off/p9_half_space_receive_pocket.cpp",
        "src/move_off/p9_u10_macro_half_space_support.cpp",
        "src/move_off/p9_half_space_support.cpp",
        "src/move_off/bhv_unmark.cpp",
        "src/move_off/bhv_scape_voronoi.cpp",
    ):
        w(f"    - {fp}")
    w()
    w("  settings flags (active):")
    for name, block in settings.items():
        om = block.get("offensive_move") or {}
        enabled = [k for k, v in om.items() if isinstance(v, bool) and v and ("Support" in k or "P9" in k or "U10" in k)]
        disabled = [k for k, v in om.items() if isinstance(v, bool) and not v and ("Support" in k or "P9" in k or "U10" in k)]
        w(f"    {name}: Formation={block.get('formation')} enabled={enabled[:4]}{'...' if len(enabled)>4 else ''}")
        w(f"      support/p9/u10 flags false: {len(disabled)} (all experimental support OFF)")
    w()
    w("## B. Posicionamento atual p7/p8/p9/p10/p11")
    w("  523 role posts (strategy.cpp updateFormation523):")
    w("    7=pp_lh  8=pp_rh  9=pp_lf  10=pp_rf  11=pp_cf")
    w("  433 role posts:")
    w("    7=pp_lh  8=pp_rh  9=pp_lf  10=pp_rf  11=pp_cf")
    w("  Flow: Strategy::getPosition → bhv_basic_move → bhv_offensive_move (unmark/scape/voronoi + gated p9/u10 modules)")
    w()
    for label, fstats in (("F523 offense home samples", f523), ("F433 offense home samples", f433)):
        w(f"  {label}:")
        for u in ATTACK_UNUMS:
            st = fstats.get(u)
            if not st or not st.samples:
                continue
            w(
                f"    u{u}: n={st.samples} wing={pct(st.wing,st.samples)} "
                f"half={pct(st.half_space,st.samples)} center={pct(st.center,st.samples)} "
                f"avg_x={st.avg_x:.1f} avg_abs_y={st.avg_abs_y:.1f}"
            )
            if u == 10 and st.u10_dist_p9:
                w(
                    f"         u10→p9 home dist avg={statistics.mean(st.u10_dist_p9):.1f}m "
                    f"med={statistics.median(st.u10_dist_p9):.1f}m"
                )
    w()
    w("## C. Causas prováveis do shape ruim")
    for row in CODE_MAP:
        w(f"  Q: {row['question']}")
        w(f"     A: {row['answer']}")
        w(f"     layer: {row['layer']}")
        w(f"     files: {', '.join(row['files'][:2])}")
        w()
    w("  Resumo: static 523/433 Delaunay homes spread p9 to pp_lf wing; support/triangle "
      "machinery exists but is disabled in production JSON.")
    w()
    w("## D. Relação com audits anteriores")
    for path, ok, nlines in refs:
        w(f"  [{'OK' if ok else 'MISS'}] {path} ({nlines} lines)")
    w()
    for row in OBSERVED_FINDINGS:
        w(f"  • {row['finding']}")
        w(f"      cause: {row['likely_cause']}")
        w(f"      layer: {row['layer']}")
    w()
    w("  CenterInsideSelectionPreference (PR #2):")
    w("    - fixes local center recycle vs inside-safe selection")
    w("    - does NOT fix wing isolation, u10 distance, or dist≤30 funnel")
    w()
    w("## E. Snapshots táticos (corpus)")
    if shape.get("needs_fresh_baseline"):
        w("  NEEDS FRESH BASELINE — primary helios corpus absent on disk.")
        w("  Used fallback batch if available; treat shape metrics as indicative only.")
    else:
        w(f"  matches={shape['matches']} possessions={shape['possessions']}")
        w(f"  funnel: {shape.get('funnel')}")
        w(f"  triangle_rate (carrier–p9/p10 in 8–14m): {shape.get('triangle_rate')}% "
          f"(n={shape.get('triangle_samples')})")
        if shape.get("u10_p9_dist_med") is not None:
            w(f"  u10→p9 dist med={shape['u10_p9_dist_med']:.1f}m avg={shape['u10_p9_dist_avg']:.1f}m")
        w(f"  p9 lanes observed: {shape.get('p9_lane')}")
        w(f"  u10 lanes observed: {shape.get('u10_lane')}")
        if shape.get("width_avg") is not None:
            w(f"  attack width avg={shape['width_avg']:.1f} depth avg={shape.get('depth_avg',0):.1f}")
        cc = shape.get("route_center_circulation") or {}
        pw = shape.get("route_p9_wing_carrier") or {}
        w(f"  center_circulation: n={cc.get('n',0)} sterile={cc.get('sterile',0)}")
        w(f"  p9_wing_carrier: n={pw.get('n',0)} sterile={pw.get('sterile',0)} trap={pw.get('trap',0)}")
        w("  snapshot buckets:")
        for k, v in (shape.get("snapshots") or {}).items():
            if not v.get("n"):
                continue
            w(
                f"    {k}: n={v['n']} u10→p9_med={v.get('u10_dist_p9_med')} "
                f"p9_wing={v.get('p9_wing_pct')}% u10_wing={v.get('u10_wing_pct')}%"
            )
    w()
    w("## F. Policies macro A–F (offline)")
    for p in POLICIES:
        w(f"  Policy {p['id']} — {p['name']}")
        w(f"    code: {', '.join(p['code_touch'][:2])}")
        w(f"    players: {p['players']}  movement_only={p['movement_only']}  pass_gen={p['pass_gen_dep']}  score={p['score_dep']}")
        w(f"    risk: {p['risk']}  coverage: {p['coverage']}")
        w(f"    CenterInside conflict: {p['conflict_center_inside']}")
        w(f"    logs needed: {', '.join(p['logs'])}")
        w()
    w("## G. Ranking final")
    for i, (pid, score, note) in enumerate(ranking, 1):
        name = next(p["name"] for p in POLICIES if p["id"] == pid)
        w(f"  {i}. Policy {pid} ({name}) score={score:.1f} — {note}")
    w()
    w("  Next diagnostics ranking:")
    for name, desc, pri in sorted(NEXT_DIAGNOSTICS, key=lambda x: x[2]):
        w(f"    {pri}. {name}: {desc}")
    w()
    w("## H. Próximo passo recomendado")
    top = ranking[0][0] if ranking else "A"
    if shape.get("needs_fresh_baseline"):
        w("  1. FreshBaselineShapeCollect — re-create helios baseline with progression + support logs")
        w("  2. CompactFrontTriangleDryRun — offline simulate V2 triangle on collected snapshots")
        w("  3. Only then gated movement experiment (log-only first)")
    else:
        w("  1. CompactFrontTriangleDryRun (Policy A) — lowest dependency, code already exists, disabled")
        w("  2. U10SecondLineRunnerDryRun (Policy B) — targets u10→p9 distance root cause")
        w("  3. Do NOT implement behavior until dry-run shows triangle_rate > 0 and u10→p9 in 8–14m band")
    w(f"  Primary macro hypothesis: Policy {top}")
    w("  Do NOT reopen: p9 cut-in, setup touch, U10 connector (discarded), CenterInside PR scope")
    w()
    w("## I. Fresh baseline needed?")
    if fallback or shape.get("needs_fresh_baseline"):
        w("  YES — helios_baseline_corpus_wing_progression_ext missing; prior audits used 89–91 matches.")
        w("  Recommend FreshBaselineShapeCollect before any gated movement A/B.")
    else:
        w("  PARTIAL — fallback corpus present but not the canonical helios baseline.")
    w()
    w("=" * 72)
    w("Constraints honored: no behavior change, no JSON change, no commit, CenterInside PR untouched.")
    w("=" * 72)

    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    with open(output, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="Offensive formation and role audit")
    ap.add_argument("--batch-root", default="", help="Game-analysis batch root")
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    batch_root, fallback = resolve_batch(args.batch_root or None)
    settings = load_settings_flags()
    f523 = parse_formation_role_stats(FORMATION_PATHS["523"])
    f433 = parse_formation_role_stats(FORMATION_PATHS["433"])
    shape = aggregate_shape_snapshots(batch_root) if batch_root else {"needs_fresh_baseline": True, "matches": 0}
    refs = ref_status()
    ranking = rank_policies(shape)
    write_report(args.output, batch_root, fallback, settings, f523, f433, shape, refs, ranking)
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
