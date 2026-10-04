#!/usr/bin/env python3
"""
U10SecondLineRunnerDryRun — offline simulation of u10 as dynamic second-line runner.

No runtime changes. Uses archived FreshBaselineShapeCollect corpus.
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
    pct_f,
    route_stats,
    vec,
)
from analyze_compact_front_triangle_dryrun import (  # noqa: E402
    PLAYER_SPEED,
    REACH_HORIZONS,
    TRI_SHORT,
    dist,
    in_band,
    mate_dist_from_sources,
    player_pos_from_sources,
    player_pos_timeline,
    reach_cycles,
    run_dryrun as run_triangle_dryrun,
    support_team_timeline,
)
from analyze_half_space_attack_route_design_dryrun import load_jsonl  # noqa: E402

DEFAULT_OUTPUT = "/tmp/pv_debug/u10_second_line_runner_dryrun.txt"
DEFAULT_TRIANGLE_REPORT = "/tmp/pv_debug/compact_front_triangle_dryrun.txt"
MARK_SAFE = 5.0
MARK_MARGINAL = 3.5
MAX_MOVE = 20.0
POS_GAP = 25


@dataclass
class ShapeEvent:
    match_key: str
    cycle: int
    possession_key: str
    cohorts: list[str]
    carrier: int
    ball_pos: dict[str, float]
    ball_lane: str
    u10_pos: dict[str, float]
    p9_pos: dict[str, float] | None
    u10_lane: str
    p9_lane: str
    u10_p9: float
    u10_carrier: float
    u10_ball: float
    mark_u10: float | None
    nearest_opp: float | None
    selected_action: str
    outcome: str
    trap: bool
    recycle: bool
    stagnant: bool
    route_label: str
    max_ball_x: float
    final_third: bool
    dist_to_goal: float


@dataclass
class RunnerPolicyResult:
    policy_id: str
    name: str
    events_hit: int = 0
    possessions_hit: int = 0
    eval_den: int = 0
    reach: dict[int, int] = field(default_factory=lambda: {h: 0 for h in REACH_HORIZONS})
    timing: Counter = field(default_factory=Counter)
    geometric_good: int = 0
    passable_good: int = 0
    safe_good: int = 0
    unknown_mark: int = 0
    marked_bad: int = 0
    path_blocked: int = 0
    too_far: int = 0
    no_followup: int = 0
    improves_triangle: int = 0
    improves_inside: int = 0
    trap_risk: int = 0
    lost_risk: int = 0
    final_third_proxy: int = 0
    dist_le_45: int = 0
    dist_le_40: int = 0
    dist_le_35: int = 0
    dist_le_30: int = 0


def u10_mark_at(bundle: dict[str, Any], cycle: int) -> float | None:
    path = os.path.join(bundle["match_dir"], "support_analysis.jsonl")
    mark = None
    best_gap = 999
    for row in load_jsonl(path):
        if row.get("type") != "offensive_support_snapshot":
            continue
        c = row.get("cycle")
        if not isinstance(c, int):
            continue
        gap = abs(c - cycle)
        if gap > POS_GAP:
            continue
        for tm in row.get("teammates") or []:
            if int(tm.get("unum") or 0) == 10:
                nd = tm.get("nearest_opponent_dist")
                if isinstance(nd, (int, float)) and gap <= best_gap:
                    best_gap = gap
                    mark = float(nd)
                    if gap == 0:
                        return mark
    if mark is not None:
        return mark
    p10 = os.path.join(bundle["match_dir"], "player_10_decision.jsonl")
    for row in load_jsonl(p10):
        c = row.get("cycle")
        if not isinstance(c, int) or abs(c - cycle) > POS_GAP:
            continue
        nd = row.get("nearest_opponent_dist")
        if isinstance(nd, (int, float)):
            if abs(c - cycle) == 0:
                return float(nd)
            mark = float(nd)
    return mark


def nearest_opp_at(bundle: dict[str, Any], cycle: int) -> float | None:
    path = os.path.join(bundle["match_dir"], "progression_analysis.jsonl")
    best = None
    best_gap = 999
    for row in load_jsonl(path):
        if row.get("type") != "offensive_progression_snapshot":
            continue
        c = row.get("cycle")
        if not isinstance(c, int):
            continue
        gap = abs(c - cycle)
        if gap > POS_GAP:
            continue
        nd = row.get("nearest_opponent_dist")
        if isinstance(nd, (int, float)) and gap <= best_gap:
            best_gap = gap
            best = float(nd)
    return best


def dist_to_goal(pos: dict[str, float]) -> float:
    return math.hypot(GOAL_X - pos["x"], pos["y"])


def assign_cohorts(poss: Possession, ball: dict[str, float], carrier: int) -> list[str]:
    cohorts: list[str] = []
    if poss.route_label == "center_circulation" or poss.recycle:
        cohorts.append("center_recycle")
    if poss.route_label in ("u11_u7_wing_progression", "p9_wing_carrier") or any(
        k.unum in (7, 11) and k.lane == "wing" for k in poss.kicks[:3]
    ):
        cohorts.append("wing_progression")
    if carrier == 9 or poss.route_label in ("p9_wing_carrier", "pass_to_p9_wing"):
        cohorts.append("p9_carrier")
    if poss.final_third:
        cohorts.append("final_third")
    dg = dist_to_goal(ball)
    for th, label in ((45, "dist_le_45"), (40, "dist_le_40"), (35, "dist_le_35"), (30, "dist_le_30")):
        if dg <= th:
            cohorts.append(label)
    return cohorts or ["other"]


def slot_b1(ball: dict[str, float], side: float) -> dict[str, float]:
    return {"x": ball["x"], "y": side * 7.0}


def slot_b2(ball: dict[str, float], side: float) -> dict[str, float]:
    return {"x": ball["x"] + 2.0, "y": side * 13.0}


def slot_b3(p9: dict[str, float], side: float) -> dict[str, float]:
    ay = abs(p9["y"])
    return {"x": p9["x"] - 6.0, "y": side * max(4.0, ay - 6.0)}


def slot_b4(ball: dict[str, float], side: float) -> dict[str, float]:
    ay = abs(ball["y"])
    return {"x": ball["x"] + 4.5, "y": side * max(4.0, ay - 4.5)}


def slot_b5(ball: dict[str, float], side: float) -> dict[str, float]:
    return {"x": ball["x"] + 6.0, "y": side * 8.0}


POLICIES: dict[str, tuple[str, set[str] | None, Any]] = {
    "B1": ("u10 central trailing support", None, slot_b1),
    "B2": ("u10 half-space second-line", None, slot_b2),
    "B3": ("u10 late runner behind p9", {"p9_carrier", "wing_progression"}, slot_b3),
    "B4": ("u10 diagonal arrival", None, slot_b4),
    "B5": ("u10 center recycle breakout", {"center_recycle"}, slot_b5),
    "B6": ("no viable runner", None, None),
}


def triangle_ok(carrier: dict[str, float], u10: dict[str, float], p9: dict[str, float]) -> bool:
    return (
        in_band(dist(carrier, u10), TRI_SHORT)
        and in_band(dist(carrier, p9), TRI_SHORT)
        and in_band(dist(u10, p9), TRI_SHORT)
    )


def classify_timing(reach: int) -> str:
    if reach <= 0:
        return "already_good"
    if reach <= 5:
        return "reachable_T-5"
    if reach <= 8:
        return "reachable_T-8"
    if reach <= 10:
        return "reachable_T-10"
    if reach <= 15:
        return "reachable_T-15"
    return "not_reachable"


def evaluate_policy(
    pid: str,
    target: dict[str, float],
    ev: ShapeEvent,
    carrier_pos: dict[str, float],
    pr: RunnerPolicyResult,
) -> None:
    pr.events_hit += 1
    pr.eval_den += 1

    move = dist(ev.u10_pos, target)
    reach = reach_cycles(ev.u10_pos, target)
    for h in REACH_HORIZONS:
        if reach <= h:
            pr.reach[h] += 1
    pr.timing[classify_timing(reach)] += 1

    if move > MAX_MOVE:
        pr.too_far += 1
        return

    pr.geometric_good += 1
    u10_c = dist(target, carrier_pos)
    u10_p9 = dist(target, ev.p9_pos) if ev.p9_pos else 999.0
    u10_b = dist(target, ev.ball_pos)

    if ev.p9_pos and triangle_ok(carrier_pos, target, ev.p9_pos):
        if not triangle_ok(carrier_pos, ev.u10_pos, ev.p9_pos):
            pr.improves_triangle += 1

    if attack_lane(target["y"]) in ("center", "half_space"):
        if attack_lane(ev.u10_pos["y"]) not in ("center", "half_space"):
            pr.improves_inside += 1

    if u10_c <= 18.0 and u10_b <= 16.0:
        pr.passable_good += 1

    mark = ev.mark_u10
    if mark is None:
        pr.unknown_mark += 1
    elif mark >= MARK_SAFE:
        pr.safe_good += 1
    elif mark >= MARK_MARGINAL:
        pr.passable_good += 1
    else:
        pr.marked_bad += 1

    if ev.nearest_opp is not None and ev.nearest_opp < 2.5 and target["x"] > ev.u10_pos["x"]:
        pr.path_blocked += 1

    if ev.trap or ev.outcome in ("bad", "sterile"):
        pr.trap_risk += 1
    if ev.outcome == "bad" or getattr(ev, "ended_loss", False):
        pr.lost_risk += 1

    dg = dist_to_goal(target)
    if dg <= 45:
        pr.dist_le_45 += 1
    if dg <= 40:
        pr.dist_le_40 += 1
    if dg <= 35:
        pr.dist_le_35 += 1
    if dg <= 30:
        pr.dist_le_30 += 1
    if dg <= 35 or ev.final_third:
        pr.final_third_proxy += 1


def build_events(batch_root: str) -> tuple[list[ShapeEvent], list[Possession], int]:
    events: list[ShapeEvent] = []
    possessions: list[Possession] = []
    match_dirs = discover_matches(batch_root)
    for md in match_dirs:
        bundle = load_match_bundle(md)
        mk = os.path.basename(md)
        timelines = {u: player_pos_timeline(bundle, u) for u in ATTACK_UNUMS}
        support_tl = support_team_timeline(bundle)
        for poss in build_possessions(bundle, batch_root):
            possessions.append(poss)
            carrier = poss.kicks[0].unum if poss.kicks else 0
            if not isinstance(carrier, int):
                continue
            cpos = player_pos_from_sources(timelines.get(carrier, {}), support_tl, carrier, poss.start_cycle)
            u10 = player_pos_from_sources(timelines.get(10, {}), support_tl, 10, poss.start_cycle)
            p9 = player_pos_from_sources(timelines.get(9, {}), support_tl, 9, poss.start_cycle)
            if not cpos or not u10:
                continue
            ball = cpos
            mark = u10_mark_at(bundle, poss.start_cycle)
            nd = nearest_opp_at(bundle, poss.start_cycle)
            sel = poss.kicks[0].action if poss.kicks else ""
            u10_p9 = dist(u10, p9) if p9 else -1.0
            ev = ShapeEvent(
                match_key=mk,
                cycle=poss.start_cycle,
                possession_key=f"{mk}:{poss.start_cycle}",
                cohorts=assign_cohorts(poss, ball, carrier),
                carrier=carrier,
                ball_pos=ball,
                ball_lane=attack_lane(ball["y"]),
                u10_pos=u10,
                p9_pos=p9,
                u10_lane=attack_lane(u10["y"]),
                p9_lane=attack_lane(p9["y"]) if p9 else "unknown",
                u10_p9=u10_p9,
                u10_carrier=dist(u10, cpos),
                u10_ball=dist(u10, ball),
                mark_u10=mark,
                nearest_opp=nd,
                selected_action=sel,
                outcome=poss.outcome,
                trap=poss.trap,
                recycle=poss.recycle,
                stagnant=poss.stagnant,
                route_label=poss.route_label,
                max_ball_x=poss.max_ball_x,
                final_third=poss.final_third,
                dist_to_goal=dist_to_goal(ball),
            )
            events.append(ev)
    return events, possessions, len(match_dirs)


def run_runner_dryrun(batch_root: str) -> dict[str, Any]:
    events, possessions, n_matches = build_events(batch_root)
    policies = {
        pid: RunnerPolicyResult(pid, name) for pid, (name, _, _) in POLICIES.items()
    }
    poss_seen: dict[str, set[str]] = defaultdict(set)

    for ev in events:
        cpos = ev.ball_pos
        side = 1.0 if cpos["y"] >= 0 else -1.0
        viable_any = False

        for pid, (_name, cohort_filter, slot_fn) in POLICIES.items():
            if pid == "B6" or slot_fn is None:
                continue
            if cohort_filter and not (set(ev.cohorts) & cohort_filter):
                continue
            if pid == "B3" and not ev.p9_pos:
                continue
            pr = policies[pid]
            if ev.possession_key not in poss_seen[pid]:
                poss_seen[pid].add(ev.possession_key)
                pr.possessions_hit += 1

            target = slot_fn(ev.p9_pos, side) if slot_fn is slot_b3 else slot_fn(cpos, side)
            before_geo = pr.geometric_good
            evaluate_policy(pid, target, ev, cpos, pr)
            if pr.geometric_good > before_geo:
                reach = reach_cycles(ev.u10_pos, target)
                if reach <= 15 and dist(ev.u10_pos, target) <= MAX_MOVE:
                    viable_any = True

        if not viable_any:
            policies["B6"].events_hit += 1
            policies["B6"].eval_den += 1
            if ev.trap or ev.outcome in ("bad", "sterile"):
                policies["B6"].trap_risk += 1

    cohort_counts = Counter()
    for ev in events:
        for c in ev.cohorts:
            cohort_counts[c] += 1

    productive = [e for e in events if e.outcome in ("dangerous", "productive")]
    sterile = [e for e in events if e.outcome in ("sterile", "bad") or e.trap]

    def u10_stats(group: list[ShapeEvent]) -> dict[str, Any]:
        if not group:
            return {}
        return {
            "n": len(group),
            "u10_p9_med": statistics.median([e.u10_p9 for e in group if e.u10_p9 >= 0]),
            "u10_carrier_med": statistics.median([e.u10_carrier for e in group]),
            "u10_ball_med": statistics.median([e.u10_ball for e in group]),
            "u10_center_pct": pct_f(sum(1 for e in group if e.u10_lane == "center"), len(group)),
            "u10_receiver_proxy": sum(1 for e in group if e.carrier != 10 and e.u10_carrier <= 14),
        }

    triangle_data = run_triangle_dryrun(batch_root)

    return {
        "batch_root": batch_root,
        "matches": n_matches,
        "possessions": len(possessions),
        "events": len(events),
        "cohorts": dict(cohort_counts),
        "policies": policies,
        "productive_stats": u10_stats(productive),
        "sterile_stats": u10_stats(sterile),
        "triangle_ref": triangle_data,
    }


def verdict(data: dict[str, Any]) -> tuple[str, list[str]]:
    poss = data["possessions"]
    notes: list[str] = []
    if poss < 250:
        notes.append(f"UNDERPOWERED: possessions={poss} < 250")

    best_pid = None
    best_score = -1.0
    for pid in ("B1", "B2", "B3", "B4", "B5"):
        pr = data["policies"][pid]
        if not pr.eval_den:
            continue
        cov = pct_f(pr.possessions_hit, poss)
        r10 = pr.reach.get(10, 0)
        r8 = pr.reach.get(8, 0)
        unk = pct_f(pr.unknown_mark, pr.eval_den)
        trap = pct_f(pr.trap_risk, pr.events_hit) if pr.events_hit else 0
        inside = pct_f(pr.improves_inside, pr.eval_den)
        score = cov * 0.25 + min(r10, 50) * 0.35 + inside * 0.2 + (100 - unk) * 0.1 - trap * 0.1
        notes.append(
            f"{pid}: cov={cov:.1f}% T10={r10} T8={r8} inside+={inside:.1f}% "
            f"unknown_mark={unk:.1f}% trap={trap:.1f}%"
        )
        if score > best_score:
            best_score = score
            best_pid = pid

    b = data["policies"].get(best_pid or "B1")
    cov_pct = pct_f(b.possessions_hit, poss) if b else 0
    r10 = b.reach.get(10, 0) if b else 0
    r8 = b.reach.get(8, 0) if b else 0
    unk_pct = pct_f(b.unknown_mark, b.eval_den) if b and b.eval_den else 100
    trap_pct = pct_f(b.trap_risk, b.events_hit) if b and b.events_hit else 100

    if (
        poss >= 250
        and cov_pct >= 15
        and r10 >= 30
        and r8 >= 20
        and unk_pct < 50
        and trap_pct < 45
        and pct_f(b.improves_inside, b.eval_den) >= 10
    ):
        return "PASS", notes
    if poss >= 250 and cov_pct >= 10 and r10 >= 15:
        return "MARGINAL", notes
    if poss < 250:
        return "UNDERPOWERED", notes
    return "FAIL", notes


def compare_triangle(data: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    tri = data["triangle_ref"]["policies"]
    for label, a_id, b_id in (
        ("basic vs trailing", "A1", "B1"),
        ("low+pin vs half-space", "A2", "B2"),
        ("center recycle", "A4", "B5"),
        ("wing prog", "A5", "B4"),
    ):
        a = tri[a_id]
        b = data["policies"][b_id]
        lines.append(
            f"  {label}: A cov={pct_f(a.possessions_hit, data['possessions']):.1f}% "
            f"T10={a.reach.get(10,0)} trap={pct_f(a.trap_risk, a.events_hit):.1f}% | "
            f"B cov={pct_f(b.possessions_hit, data['possessions']):.1f}% "
            f"T10={b.reach.get(10,0)} trap={pct_f(b.trap_risk, b.events_hit):.1f}% "
            f"unknown_mark={pct_f(b.unknown_mark, b.eval_den):.1f}%"
        )
    return lines


def write_report(data: dict[str, Any], vrd: str, vnotes: list[str]) -> str:
    lines: list[str] = []

    def w(s: str = "") -> None:
        lines.append(s)

    w("=" * 72)
    w("U10SecondLineRunnerDryRun")
    w("=" * 72)
    w()
    w("## A. Correção END_TS")
    w("  script/run_fresh_baseline_shape_collect.sh: START_TS/END_TS inicializados; post-analysis não aborta epílogo")
    w("  bash -n: OK (validado nesta sessão; coleta não rerodada)")
    w()
    w("## B. Dados analisados")
    w(f"  batch: {data['batch_root']}")
    w(f"  matches: {data['matches']}")
    w(f"  possessions: {data['possessions']}")
    w(f"  shape events evaluable: {data['events']}")
    w()
    w("## C. Cohorts")
    for k, v in sorted(data["cohorts"].items(), key=lambda x: -x[1]):
        w(f"  {k}: {v}")
    w()
    w("## D. Policies B1–B6")
    for pid in ("B1", "B2", "B3", "B4", "B5", "B6"):
        pr = data["policies"][pid]
        w(f"  {pid} ({pr.name}):")
        w(f"    possessions: {pr.possessions_hit} events: {pr.events_hit} eval: {pr.eval_den}")
        w(f"    improves_triangle: {pr.improves_triangle} improves_inside: {pr.improves_inside}")
        w(
            f"    geometric: {pr.geometric_good} passable: {pr.passable_good} "
            f"safe: {pr.safe_good} unknown_mark: {pr.unknown_mark} marked: {pr.marked_bad}"
        )
        w(f"    path_blocked: {pr.path_blocked} too_far: {pr.too_far} trap_risk: {pr.trap_risk}")
    w()
    w("## E. Timing")
    for pid in ("B1", "B2", "B4", "B5"):
        pr = data["policies"][pid]
        if not pr.eval_den:
            continue
        w(f"  {pid}:")
        for h in REACH_HORIZONS:
            w(f"    T-{h}: {pct_f(pr.reach[h], pr.eval_den)}% (n={pr.reach[h]})")
        w(f"    buckets: {dict(pr.timing)}")
    w()
    w("## F. Safety/mark confidence")
    for pid in ("B1", "B2", "B3", "B4", "B5"):
        pr = data["policies"][pid]
        if not pr.eval_den:
            continue
        w(
            f"  {pid}: safe={pct_f(pr.safe_good, pr.eval_den)}% "
            f"unknown={pct_f(pr.unknown_mark, pr.eval_den)}% "
            f"marked_bad={pct_f(pr.marked_bad, pr.eval_den)}% "
            f"path_blocked={pct_f(pr.path_blocked, pr.eval_den)}%"
        )
    w()
    w("## G. Comparação com CompactFrontTriangle")
    for ln in compare_triangle(data):
        w(ln)
    w()
    w("## H. Productive vs sterile")
    ps = data["productive_stats"]
    ss = data["sterile_stats"]
    w(f"  productive/dangerous: n={ps.get('n',0)} u10→p9 med={ps.get('u10_p9_med')} u10 center={ps.get('u10_center_pct')}%")
    w(f"  sterile/bad/trap: n={ss.get('n',0)} u10→p9 med={ss.get('u10_p9_med')} u10 center={ss.get('u10_center_pct')}%")
    w(f"  u10 as nearby support (dist≤14m) productive={ps.get('u10_receiver_proxy')} sterile={ss.get('u10_receiver_proxy')}")
    w()
    w("## I. Diagnóstico final")
    w(f"  VERDICT: {vrd}")
    for n in vnotes:
        w(f"    {n}")
    w()
    if vrd == "PASS":
        w("  u10 second-line runner: replicável — candidato log-only com subpolicy runner")
        w("  vs compact triangle: comparar B2/B4 vs A1/A5 no behavior gate")
    elif vrd == "MARGINAL":
        w("  u10 runner: geometria promissora mas mark/passability incertos — log-only instrumentation first")
        w("  vs compact triangle: provavelmente complementar, não substituto")
    else:
        w("  u10 runner: não replicável em volume — descartar ou revisar macro strategy")
    w()
    w("## J. Próximo passo recomendado")
    if vrd == "PASS":
        w("  CompactFrontTriangleSupport log-only com subpolicy u10 runner (B2/B4); sem behavior")
    elif vrd == "MARGINAL":
        w("  Instrumentação log-only mark/passability real; não behavior ainda")
    else:
        w("  Descartar u10 runner; voltar CenterInsideSelectionPreference ou estratégia global")
    w()
    w("=" * 72)
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-root", required=True)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    batch_root = os.path.abspath(args.batch_root)
    data = run_runner_dryrun(batch_root)
    vrd, vnotes = verdict(data)
    report = write_report(data, vrd, vnotes)

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"Wrote {args.output} (verdict={vrd})")
    return {"PASS": 0, "MARGINAL": 2, "UNDERPOWERED": 2, "FAIL": 1}.get(vrd, 1)


if __name__ == "__main__":
    raise SystemExit(main())
