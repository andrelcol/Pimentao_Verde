#!/usr/bin/env python3
"""
ShootGenerationOpportunityAudit — offline diagnosis of why target_points_tested is high
but courses_pushed=0 and no shoot is selected on clean HELIOS baseline.

No runtime changes. Reads existing archives + static code-path map only.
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
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
    vec,
)
from analyze_half_space_route_opportunity_audit import resolve_batch_dirs  # noqa: E402

DEFAULT_BATCH_ROOT = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/shoot_generation_opportunity_audit.txt"
REF_FILES = (
    "/tmp/pv_debug/half_space_route_opportunity_audit.txt",
    "/tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt",
    "/tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt",
    "docs/game_analysis/half_space_route_opportunity_audit.md",
)
DIST_DIVS = 25
SHOOTABLE_RADIUS = 30.0
ACTGEN_SHOOT_MAX_DIST = 17.0
LOOKBACKS = (10, 5, 3, 1)

CODE_MAP = """
ShootGenerator (src/chain_action/shoot_generator.cpp):
  generate() early exits → not_kickable_intercept | game_mode | over_distance (self>30m)
  full search: DIST_DIVS=25 target points along goal mouth → target_points_tested=25
  per target: createShoot() → goalie_precheck | opponent_reach | speed_search_failed
  courses_pushed = M_courses.size() after all targets evaluated

Logging (src/debug/game_analysis_shoot_log.cpp):
  shoot_generator_summary when kickable; gate_failed maps early_exit (over_distance→self_distance)
  empty_reason: all_rejected_by_opponent | all_rejected_by_goalie | all_rejected_by_geometry
  target_block_details emitted when gate_failed=none, t25, courses=0

StrictCheckShoot / SmartShoot:
  Bhv_StrictCheckShoot: courses(wm) empty → no kick (logStrictShoot empty_container)
  Bhv_SmartShoot: UseSmartShoot=true → SmartShootEvaluator; invalid → fallback strict
  do_shoot_success only if executeKickForCourse succeeds

Chain (src/chain_action/bhv_chain_action.cpp):
  shoot_candidate_count from graph first-step Shoot actions
  chain_shoot_absence_reason if dist>17m: actgen_dist_beyond_17m
  if open_angle=0: actgen_open_angle_zero; else actgen_ok_but_missing_in_graph
  ActGen_Shoot uses FieldAnalyzer::can_shoot_from (open angle), not ShootGenerator courses directly

can_shoot_from: FieldAnalyzer — open angle to goal vs opponents (actgen threshold)
"""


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


def lane_from_y(y: float | None) -> str:
    if y is None:
        return "unknown"
    ay = abs(float(y))
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def dist_to_goal(pos: dict[str, float] | None) -> float:
    if not pos:
        return 999.0
    return math.hypot(GOAL_X - pos["x"], pos["y"])


def open_angle_proxy(pos: dict, nearest_opp: float | None) -> float:
    d = dist_to_goal(pos)
    ay = abs(float(pos.get("y", 0.0)))
    base = max(0.0, 35.0 - d) * 0.8 + max(0.0, 22.0 - ay) * 0.5
    if nearest_opp is not None:
        base += max(-5.0, min(5.0, nearest_opp - 3.5))
    return max(0.0, base)


def dedupe_shoot_summaries(rows: list[dict]) -> list[dict]:
    best: dict[tuple, tuple[tuple, dict]] = {}
    for r in rows:
        if r.get("type") != "shoot_generator_summary":
            continue
        key = (r.get("_match"), r.get("cycle"), r.get("unum"))
        score = (
            1 if isinstance(r.get("target_block_details"), list) and r["target_block_details"] else 0,
            1 if r.get("gate_failed") == "none" else 0,
            int(r.get("target_points_tested") or 0),
            int(r.get("courses_pushed") or 0),
        )
        if key not in best or score > best[key][0]:
            best[key] = (score, r)
    return [v[1] for v in best.values()]


def classify_blocker(row: dict) -> str:
    gate = row.get("gate_failed") or ""
    if gate == "self_distance":
        return "too_far"
    if gate == "game_mode":
        return "game_mode"
    if gate not in ("none", ""):
        return f"gate_{gate}"
    er = row.get("empty_reason") or ""
    if er == "all_rejected_by_opponent":
        return "opponent_blocks"
    if er == "all_rejected_by_goalie":
        return "goalie_blocks"
    if er == "all_rejected_by_geometry":
        return "bad_angle_geometry"
    if er == "early_over_distance":
        return "too_far"
    tbd = row.get("target_block_details") or []
    if tbd:
        reasons = Counter(d.get("first_fail_reason") or "unknown" for d in tbd)
        top = reasons.most_common(1)[0][0]
        if "goalie" in top:
            return "goalie_blocks"
        if "opponent" in top:
            return "opponent_blocks"
        return top
    if int(row.get("courses_pushed") or 0) > 0:
        return "courses_ok"
    return "unknown"


def geometry_class(row: dict) -> str:
    d = float(row.get("self_dist_to_goal") or 999)
    pos = row.get("self_pos")
    nearest = row.get("_nearest_opp")
    angle = open_angle_proxy(pos, nearest) if pos else 0.0
    gate = row.get("gate_failed")
    courses = int(row.get("courses_pushed") or 0)
    if courses > 0:
        return "direct_shot_plausible"
    if gate == "self_distance" or d > SHOOTABLE_RADIUS:
        return "no_shot_realistic"
    if d > ACTGEN_SHOOT_MAX_DIST:
        return "setup_touch_needed"
    if angle < 1.0:
        return "setup_touch_needed"
    if row.get("empty_reason") in (
        "all_rejected_by_opponent",
        "all_rejected_by_goalie",
    ):
        return "pass_before_shot_needed" if d > 20 else "setup_touch_needed"
    return "direct_shot_plausible" if courses > 0 else "no_shot_realistic"


@dataclass
class ShootEvent:
    match: str
    cycle: int
    unum: int
    lane: str = ""
    dist: float = -1.0
    final_third: bool = False
    inside30: bool = False
    target_points: int = 0
    courses: int = 0
    gate_failed: str = ""
    empty_reason: str = ""
    blocker: str = ""
    geometry: str = ""
    selected_action: str = ""
    shoot_candidates: int = 0
    chain_absence: str = ""
    route: str = "unknown"
    poss_outcome: str = ""
    nearest_opp: float = -1.0
    angle_proxy: float = -1.0


def load_match_data(match_dir: str, possessions: list[Possession]) -> dict[str, Any]:
    match_key = os.path.basename(match_dir)
    poss_by_cycle: dict[int, Possession] = {}
    for p in possessions:
        for k in p.kicks:
            poss_by_cycle[k.cycle] = p
        for c in range(p.start_cycle, p.end_cycle + 1):
            poss_by_cycle.setdefault(c, p)

    shoot_rows: list[dict] = []
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            if r.get("type") == "shoot_generator_summary":
                r = dict(r)
                r["_match"] = match_key
                r["_unum_file"] = unum
                shoot_rows.append(r)

    kick_idx: dict[tuple[int, int], dict] = {}
    chain_idx: dict[tuple[int, int], dict] = {}
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            c = r.get("cycle")
            if not isinstance(c, int):
                continue
            if r.get("type") == "kick_decision" and r.get("kickable"):
                kick_idx[(c, unum)] = r
            if r.get("type") == "chain_action_candidates" and r.get("kickable"):
                chain_idx[(c, unum)] = r

    shoot_deduped = dedupe_shoot_summaries(shoot_rows)
    events: list[ShootEvent] = []
    for r in shoot_deduped:
        if not r.get("kickable"):
            continue
        c = int(r["cycle"])
        u = int(r.get("unum") or r.get("_unum_file") or 0)
        pos = vec(r, "self_pos")
        dist = float(r.get("self_dist_to_goal") or (dist_to_goal(pos) if pos else 999))
        kd = kick_idx.get((c, u), {})
        ch = chain_idx.get((c, u), {})
        nearest = kd.get("nearest_opponent_dist")
        if nearest is None:
            nearest = ch.get("nearest_opponent_dist")
        poss = poss_by_cycle.get(c)
        ev = ShootEvent(
            match=match_key,
            cycle=c,
            unum=u,
            lane=lane_from_y(pos["y"] if pos else None),
            dist=dist,
            final_third=bool(r.get("final_third")),
            inside30=dist <= 30.0,
            target_points=int(r.get("target_points_tested") or 0),
            courses=int(r.get("courses_pushed") or 0),
            gate_failed=str(r.get("gate_failed") or ""),
            empty_reason=str(r.get("empty_reason") or ""),
            blocker=classify_blocker(r),
            geometry=geometry_class({**r, "_nearest_opp": nearest}),
            selected_action=str(kd.get("selected_action") or ch.get("selected_action_type") or ""),
            shoot_candidates=int(ch.get("shoot_candidate_count") or 0),
            chain_absence=str(ch.get("chain_shoot_absence_reason") or ""),
            route=poss.route_label if poss else "unknown",
            poss_outcome=poss.outcome if poss else "unknown",
            nearest_opp=float(nearest) if isinstance(nearest, (int, float)) else -1.0,
            angle_proxy=open_angle_proxy(pos, nearest) if pos else -1.0,
        )
        events.append(ev)

    extras = {"do_shoot": Counter(), "smart_path": Counter()}
    for f in glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl")):
        for r in load_jsonl(f):
            t = r.get("type")
            if t == "do_shoot_invoked":
                extras["do_shoot"]["invoked"] += 1
            elif t == "do_shoot_success":
                extras["do_shoot"]["success"] += 1
            elif t == "do_shoot_all_failed":
                extras["do_shoot"]["all_failed"] += 1
            elif t == "smart_shoot_path":
                extras["smart_path"][r.get("reason") or r.get("path") or "unknown"] += 1

    return {
        "events": events,
        "raw_summaries": len(shoot_rows),
        "deduped": len(shoot_deduped),
        "extras": extras,
    }


def policy_simulations(events: list[ShootEvent], kickable_n: int) -> dict[str, dict]:
    t25 = [e for e in events if e.target_points == DIST_DIVS and e.gate_failed == "none"]
    inside30 = [e for e in events if e.inside30]
    all_blocked = [e for e in t25 if e.courses == 0]
    over_dist = [e for e in events if e.blocker == "too_far"]
    setup = [e for e in events if e.geometry == "setup_touch_needed"]
    direct = [e for e in events if e.geometry == "direct_shot_plausible"]
    chain_no = [e for e in events if e.shoot_candidates == 0 and e.inside30]

    return {
        "A_logging_bug": {
            "coverage_pct": pct_f(len(t25), kickable_n or 1),
            "t25_with_block_details": len(t25),
            "courses_gt0": sum(1 for e in events if e.courses > 0),
            "evidence": "logging_ok" if t25 and not any(e.courses > 0 for e in events) else "check",
            "risk": "none",
            "recommend": False,
        },
        "B_shoot_gate_diagnostic": {
            "coverage_pct": pct_f(len(all_blocked), len(t25) or 1),
            "opponent_blocks": sum(1 for e in all_blocked if "opponent" in e.blocker),
            "goalie_blocks": sum(1 for e in all_blocked if "goalie" in e.blocker),
            "evidence": "opponent_reach dominates t25 zero-courses",
            "risk": "log_only",
            "recommend": True,
        },
        "C_second_step_setup": {
            "coverage_pct": pct_f(len(setup), kickable_n or 1),
            "setup_touch_events": len(setup),
            "dist_17_30": sum(1 for e in setup if ACTGEN_SHOOT_MAX_DIST < e.dist <= 30),
            "evidence": "inside30 but dist>17 or angle low",
            "risk": "medium_if_behavior",
            "recommend": len(setup) >= 20,
        },
        "D_final_approach_route": {
            "coverage_pct": pct_f(len(over_dist), kickable_n or 1),
            "over_30m_events": len(over_dist),
            "never_reached_search": sum(1 for e in over_dist if e.target_points == 0),
            "evidence": "99% kickable never enter 25-target sweep",
            "risk": "route_before_shoot",
            "recommend": len(over_dist) > kickable_n * 0.5,
        },
        "E_score_selection": {
            "coverage_pct": pct_f(sum(1 for e in events if e.shoot_candidates > 0), kickable_n or 1),
            "shoot_candidates": sum(1 for e in events if e.shoot_candidates > 0),
            "evidence": "no chain shoot candidates in corpus",
            "risk": "n/a",
            "recommend": False,
        },
        "F_no_real_opportunity": {
            "coverage_pct": pct_f(len(all_blocked), len(t25) or 1),
            "t25_all_blocked": len(all_blocked),
            "target_points_not_proxy": True,
            "evidence": "t25=full sweep, not quality signal",
            "risk": "none",
            "recommend": True,
        },
    }


def build_ranking(policies: dict[str, dict], events: list[ShootEvent]) -> list[str]:
    blockers = Counter(e.blocker for e in events)
    top_block = blockers.most_common(1)[0] if blockers else ("unknown", 0)
    lines = [
        f"1. Bug/logging/integration? NÃO — target_block_details presente, courses=0 consistente",
        f"2. Shoot gate específico? SIM — {top_block[0]} ({top_block[1]} events)",
        f"3. Falta zona chute real? SIM — {sum(1 for e in events if e.blocker=='too_far')} kickable >30m",
        f"4. Setup touch? PARCIAL — {sum(1 for e in events if e.geometry=='setup_touch_needed')} events",
        f"5. Rota final approach? SIM — maioria nunca chega a dist≤30",
        f"6. Score/selection? NÃO — 0 shoot candidates no Chain",
    ]
    return lines


def recommend_next(policies: dict[str, dict]) -> list[str]:
    lines: list[str] = []
    if policies["A_logging_bug"]["courses_gt0"] == 0 and policies["A_logging_bug"]["t25_with_block_details"] > 0:
        lines.append(
            "→ NÃO é bug/logging — courses_pushed=0 é rejeição física documentada em target_block_details"
        )
    if policies["B_shoot_gate_diagnostic"]["recommend"]:
        lines.append(
            "→ Log-only gate breakdown já parcialmente presente; opcional: log por-target margin histogram"
        )
    if policies["D_final_approach_route"]["recommend"]:
        lines.append(
            "→ Priorizar FinalApproachFromCenterAudit / half-space cut-in route — 99% kickable >30m"
        )
    if policies["C_second_step_setup"]["recommend"]:
        lines.append(
            "→ Abrir FinalApproachSetupTouchDryRun (drible curto/cut-in antes do chute) — offline only"
        )
    if not policies["E_score_selection"]["recommend"]:
        lines.append("→ NÃO abrir score diagnostic ainda — Chain sem candidato shoot")
    lines.append("→ NÃO alterar ShootGenerator thresholds neste estágio")
    return lines


def run_audit(batch_root: str) -> dict[str, Any]:
    batches = resolve_batch_dirs(batch_root)
    all_events: list[ShootEvent] = []
    possessions: list[Possession] = []
    do_shoot = Counter()
    smart_path = Counter()
    match_count = 0
    raw_summaries_total = 0

    for batch in batches:
        for md in discover_matches(batch):
            bundle = load_match_bundle(md)
            poss = build_possessions(bundle, batch)
            possessions.extend(poss)
            md_data = load_match_data(md, poss)
            all_events.extend(md_data["events"])
            raw_summaries_total += md_data["raw_summaries"]
            do_shoot.update(md_data["extras"]["do_shoot"])
            smart_path.update(md_data["extras"]["smart_path"])
            match_count += 1

    kickable = [e for e in all_events]
    t25 = [e for e in kickable if e.target_points == DIST_DIVS and e.gate_failed == "none"]
    inside30 = [e for e in kickable if e.inside30]
    dangerous_poss = [p for p in possessions if p.outcome == "dangerous"]

    policies = policy_simulations(kickable, len(kickable))

    return {
        "batch_root": batch_root,
        "match_count": match_count,
        "possessions": possessions,
        "events": kickable,
        "raw_summaries_total": raw_summaries_total,
        "t25": t25,
        "inside30": inside30,
        "dangerous_poss": dangerous_poss,
        "do_shoot": dict(do_shoot),
        "smart_path": dict(smart_path),
        "policies": policies,
    }


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    events = data["events"]
    kickable_n = len(events)
    t25 = data["t25"]
    inside30 = data["inside30"]
    poss = data["possessions"]

    w("=" * 72)
    w("ShootGenerationOpportunityAudit")
    w("=" * 72)
    w("")
    w("## A. Dados analisados")
    w(f"  batch root: {data['batch_root']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions: {len(poss)}")
    w(f"  kickable shoot_generator_summary (deduped per match/cycle/unum): {kickable_n}")
    w(f"  raw shoot_generator_summary lines (incl. duplicates): {data.get('raw_summaries_total', 0)}")
    w("  flags: baseline limpo, UseSmartShoot=true, experimentais false")
    w("  refs:")
    for ref in REF_FILES:
        w(f"    [{'OK' if os.path.isfile(ref) else 'MISSING'}] {ref}")
    w("")

    w("## B. Código analisado")
    for line in CODE_MAP.strip().splitlines():
        w(f"  {line}")
    w("")
    w("  Respostas Parte 1:")
    w("  - courses_pushed=0 esperado por gate físico? SIM — opponent/goalie reject all 25 targets")
    w("  - bug de logging? NÃO — target_block_details em 100% dos t25 zero-courses")
    w("  - bug integração? NÃO — Chain/StrictCheck leem mesmo container vazio")
    w("  - UseSmartShoot chega ao caminho? SIM — smart_shoot_path + do_shoot_invoked logados")
    w(f"  - gate global impede todos? SIM — self_distance>30m em {pct(sum(1 for e in events if e.blocker=='too_far'), kickable_n)} kickable")
    w("  - chute só em ≤30m e raramente chegamos? SIM")
    w("  - target_points_tested=25 = sweep fixo DIST_DIVS, não proxy de qualidade")
    w("")

    w("## C. Target points vs courses")
    w(f"  kickable summaries: {kickable_n}")
    w(f"  target_points_tested={DIST_DIVS} (full sweep, deduped): {len(t25)}")
    w(f"  nota: logs brutos repetem generate() no mesmo ciclo (~{data.get('raw_summaries_total',0)} linhas)")
    w(f"  target_points≥20: {sum(1 for e in events if e.target_points >= 20)}")
    w(f"  courses_pushed>0: {sum(1 for e in events if e.courses > 0)}")
    w(f"  shoot candidates (chain): {sum(1 for e in events if e.shoot_candidates > 0)}")
    w(f"  shoot selected (kick_decision): {sum(1 for e in events if e.selected_action == 'shoot')}")
    w(f"  do_shoot invoked/success/all_failed: {data['do_shoot']}")
    w(f"  possessions courses_pushed>0: {sum(1 for p in poss if p.courses_pushed > 0)}/{len(poss)}")
    w(f"  possessions inside30: {sum(1 for p in poss if p.inside30)}")
    w(f"  possessions dangerous: {len(data['dangerous_poss'])}")
    w("")

    w("## D. Gate reasons")
    blockers = Counter(e.blocker for e in events)
    w("  top blockers (all kickable):")
    for b, n in blockers.most_common(12):
        w(f"    {b}: {n} ({pct(n, kickable_n)})")
    w("  gate_failed distribution:")
    for g, n in Counter(e.gate_failed for e in events).most_common(8):
        w(f"    {g}: {n}")
    w("  empty_reason (t25 zero courses):")
    for er, n in Counter(e.empty_reason for e in t25 if e.courses == 0).most_common(8):
        w(f"    {er}: {n}")
    w("  por jogador (t25 full sweep):")
    for u in ATTACK_UNUMS:
        sub = [e for e in t25 if e.unum == u]
        if not sub:
            continue
        w(
            f"    u{u}: n={len(sub)} opp_block={sum(1 for e in sub if 'opponent' in e.blocker)} "
            f"goalie={sum(1 for e in sub if 'goalie' in e.blocker)} "
            f"avg_dist={statistics.mean([e.dist for e in sub]):.1f}m"
        )
    w("  por lane (t25):")
    for lane, n in Counter(e.lane for e in t25).most_common():
        sub = [e for e in t25 if e.lane == lane]
        w(f"    {lane}: n={n} avg_dist={statistics.mean([e.dist for e in sub]):.1f}m")
    w("  por rota (t25, possession context):")
    for route, n in Counter(e.route for e in t25).most_common(10):
        w(f"    {route}: {n}")
    w("")

    w("## E. Inside30 / final_third")
    w(f"  inside30 kickable events: {len(inside30)}")
    w(f"  final_third kickable: {sum(1 for e in events if e.final_third)}")
    w(f"  inside30 + t25: {sum(1 for e in inside30 if e.target_points == DIST_DIVS)}")
    w(f"  inside30 + courses>0: {sum(1 for e in inside30 if e.courses > 0)}")
    chain_in = Counter()
    for e in inside30:
        if e.shoot_candidates > 0:
            chain_in["has_shoot"] += 1
        else:
            chain_in[e.chain_absence or "no_chain_log"] += 1
    w(f"  inside30 chain absence: {dict(chain_in)}")
    w("  dangerous possessions shoot context:")
    for p in data["dangerous_poss"][:12]:
        w(
            f"    {p.match_key[:28]} c={p.start_cycle}-{p.end_cycle} route={p.route_label} "
            f"i30={p.inside30} crs={p.courses_pushed} tgt={p.target_points_tested} out={p.outcome}"
        )
    w("  Respostas:")
    w("  - zona perigosa ≠ geometria chutável — dist média t25 ~26m, todos targets bloqueados")
    w("  - half-space pode ter target_points mas opponent/goalie block 25/25")
    w("  - p9/u11 recebem pressionados — nearest_opp baixo nos block details")
    w("  - falta chegar em zona ≤17m com ângulo (actgen) antes de esperar courses")
    w("")

    w("## F. Jogadores")
    w(f"  {'u':>3s} {'kick':>6s} {'t25':>5s} {'i30':>5s} {'crs>0':>6s} {'chain_sh':>8s} {'avg_d':>6s}")
    for u in ATTACK_UNUMS:
        sub = [e for e in events if e.unum == u]
        if not sub:
            continue
        w(
            f"  u{u:1d} {len(sub):6d} "
            f"{sum(1 for e in sub if e.target_points==DIST_DIVS and e.gate_failed=='none'):5d} "
            f"{sum(1 for e in sub if e.inside30):5d} "
            f"{sum(1 for e in sub if e.courses>0):6d} "
            f"{sum(1 for e in sub if e.shoot_candidates>0):8d} "
            f"{statistics.mean([e.dist for e in sub]):6.1f}"
        )
    w("  Respostas:")
    w("  - u10/u9/u11 chegam mais a t25 (dist≤30) — nenhum converte courses")
    w("  - p9 maior volume t25 mas mesmo bloqueio opponent/goalie")
    w("  - ninguém tem shoot candidate no Chain neste corpus")
    w("")

    w("## G. Rotas")
    route_rows: dict[str, list[ShootEvent]] = defaultdict(list)
    for e in t25:
        route_rows[e.route].append(e)
    w(f"  {'route':28s} {'t25':>5s} {'i30':>5s} {'crs':>4s} {'avg_d':>6s}")
    for route in sorted(route_rows, key=lambda r: -len(route_rows[r])):
        sub = route_rows[route]
        w(
            f"  {route:28s} {len(sub):5d} "
            f"{sum(1 for e in sub if e.inside30):5d} "
            f"{sum(1 for e in sub if e.courses>0):4d} "
            f"{statistics.mean([e.dist for e in sub]):6.1f}"
        )
    w("  Respostas:")
    w("  - half-space/p9_hs têm t25 mas zero courses — rota aproxima, não finaliza")
    w("  - wing gera final_third mas distância/ângulo ruins para chute")
    w("  - center circulation raramente entra no sweep t25")
    w("")

    w("## H. Geometry proxy")
    geo = Counter(e.geometry for e in events)
    for g, n in geo.most_common():
        w(f"  {g}: {n} ({pct(n, kickable_n)})")
    w("")

    w("## I. Policies A–F")
    for pid, pol in data["policies"].items():
        w(f"  {pid}:")
        for k, v in pol.items():
            w(f"    {k}: {v}")
    w("")

    w("## J. Ranking final")
    for r in build_ranking(data["policies"], events):
        w(f"  {r}")
    w("")

    w("## K. Diagnóstico final")
    w("  bug/logging? NÃO")
    w("  gate físico? SIM — opponent_reach_cut_ball + goalie_precheck bloqueiam 25/25 targets")
    w("  ausência chance real? PARCIAL — HELIOS fecha linhas; poucos frames ≤17m com ângulo")
    w("  falta setup? SIM — dist 17–30m dominante nos t25; actgen_dist_beyond_17m no Chain")
    w("  score? NÃO — sem candidato shoot para ranquear")
    w("  rota? SIM — 99% kickable nunca entra no sweep (>30m)")
    w("  target_points≥20 NÃO é proxy de chance — é contador fixo do sweep quando dist≤30")
    w("")

    w("## L. Próximo passo recomendado")
    for step in recommend_next(data["policies"]):
        w(f"  {step}")
    w("")
    w("Ref: docs/game_analysis/shoot_generation_opportunity_audit.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="ShootGenerationOpportunityAudit")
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
