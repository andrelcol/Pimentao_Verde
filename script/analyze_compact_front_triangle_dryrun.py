#!/usr/bin/env python3
"""
CompactFrontTriangleDryRun — offline simulation of carrier–u10–p9 triangle policies.

No runtime changes. Evaluates virtual triangle slots on archived shape corpus.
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
    player_pos_at,
    route_stats,
    vec,
)
from analyze_half_space_attack_route_design_dryrun import (  # noqa: E402
    load_jsonl,
    mate_dist,
    shape_snapshot,
)

DEFAULT_OUTPUT = "/tmp/pv_debug/compact_front_triangle_dryrun.txt"
PLAYER_SPEED = 2.7  # m/cycle proxy
REACH_HORIZONS = (15, 10, 8, 5)
TRI_SHORT = (8.0, 14.0)
TRI_LONG = (10.0, 18.0)
MARK_SAFE = 5.0
MARK_MARGINAL = 3.5


@dataclass
class VirtualTriangle:
    policy: str
    cycle: int
    carrier: int
    carrier_pos: dict[str, float]
    u10_target: dict[str, float]
    p9_target: dict[str, float]
    context: str = ""


@dataclass
class PolicyResult:
    policy_id: str
    name: str
    possessions_hit: int = 0
    events_hit: int = 0
    reach: dict[int, int] = field(default_factory=lambda: {h: 0 for h in REACH_HORIZONS})
    reach_den: int = 0
    safe: int = 0
    marginal: int = 0
    unsafe: int = 0
    passable: int = 0
    trap_risk: int = 0
    improves_triangle: int = 0
    improves_inside: int = 0


def dist(a: dict[str, float], b: dict[str, float]) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def player_pos_timeline(bundle: dict[str, Any], unum: int) -> dict[int, dict[str, float]]:
    timeline: dict[int, dict[str, float]] = {}
    path = os.path.join(bundle["match_dir"], f"player_{unum:02d}_decision.jsonl")
    for row in load_jsonl(path):
        c = row.get("cycle")
        pos = vec(row, "self_pos")
        if isinstance(c, int) and pos:
            timeline[int(c)] = pos
    return timeline


def player_pos_near(
    timeline: dict[int, dict[str, float]],
    cycle: int,
    *,
    gap: int = 25,
) -> dict[str, float] | None:
    if cycle in timeline:
        return timeline[cycle]
    if not timeline:
        return None
    nearest = min(timeline, key=lambda c: abs(c - cycle))
    if abs(nearest - cycle) > gap:
        return None
    return timeline[nearest]


def support_team_timeline(bundle: dict[str, Any]) -> dict[int, dict[int, dict[str, float]]]:
    timeline: dict[int, dict[int, dict[str, float]]] = {}
    path = os.path.join(bundle["match_dir"], "support_analysis.jsonl")
    for row in load_jsonl(path):
        if row.get("type") != "offensive_support_snapshot":
            continue
        c = row.get("cycle")
        if not isinstance(c, int):
            continue
        team: dict[int, dict[str, float]] = {}
        cpos = vec(row, "ball_carrier_pos")
        cu = row.get("ball_carrier_unum")
        if cpos and isinstance(cu, int):
            team[int(cu)] = cpos
        for tm in row.get("teammates") or []:
            u = tm.get("unum")
            p = tm.get("pos")
            if isinstance(u, int) and isinstance(p, dict) and "x" in p and "y" in p:
                team[int(u)] = {"x": float(p["x"]), "y": float(p["y"])}
        if team:
            timeline[int(c)] = team
    return timeline


def player_pos_from_sources(
    dec_tl: dict[int, dict[str, float]],
    sup_tl: dict[int, dict[int, dict[str, float]]],
    unum: int,
    cycle: int,
    *,
    gap: int = 25,
) -> dict[str, float] | None:
    pos = player_pos_near(dec_tl, cycle, gap=gap)
    if pos:
        return pos
    if cycle in sup_tl and unum in sup_tl[cycle]:
        return sup_tl[cycle][unum]
    if not sup_tl:
        return None
    nearest = min(sup_tl, key=lambda c: abs(c - cycle))
    if abs(nearest - cycle) <= gap and unum in sup_tl[nearest]:
        return sup_tl[nearest][unum]
    return None


def mate_dist_from_sources(
    timelines: dict[int, dict[int, dict[str, float]]],
    sup_tl: dict[int, dict[int, dict[str, float]]],
    u: int,
    v: int,
    cycle: int,
) -> float:
    a = player_pos_from_sources(timelines.get(u, {}), sup_tl, u, cycle)
    b = player_pos_from_sources(timelines.get(v, {}), sup_tl, v, cycle)
    if a and b:
        return dist(a, b)
    return -1.0


def nearest_opp_dist(bundle: dict[str, Any], point: dict[str, float], cycle: int) -> float:
    best = 999.0
    for row in load_jsonl(os.path.join(bundle["match_dir"], "progression_analysis.jsonl")):
        if row.get("type") != "offensive_progression_snapshot" or int(row.get("cycle", -1)) != cycle:
            continue
        nd = row.get("nearest_opponent_dist")
        if isinstance(nd, (int, float)):
            return float(nd)
    return best


def mark_dist_proxy(bundle: dict[str, Any], unum: int, cycle: int) -> float:
    pos = player_pos_at(bundle, unum, cycle)
    if not pos:
        return 999.0
    for path in glob.glob(os.path.join(bundle["match_dir"], "player_*_decision.jsonl")):
        for row in load_jsonl(path):
            if row.get("type") != "kick_decision" or int(row.get("cycle", -1)) != cycle:
                continue
            if int(row.get("receiver_unum") or 0) == unum:
                md = row.get("receiver_mark_dist") or row.get("receiver_nearest_opp_dist")
                if isinstance(md, (int, float)):
                    return float(md)
    return 999.0


def reach_cycles(from_pos: dict[str, float], to_pos: dict[str, float]) -> int:
    d = dist(from_pos, to_pos)
    return max(1, int(math.ceil(d / PLAYER_SPEED)))


def slot_a1(carrier: dict[str, float], side: float) -> tuple[dict[str, float], dict[str, float]]:
    u10 = {"x": carrier["x"] + 6.0, "y": side * 12.0}
    p9 = {"x": carrier["x"] + 12.0, "y": side * 6.0}
    return u10, p9


def slot_a2(carrier: dict[str, float], side: float) -> tuple[dict[str, float], dict[str, float]]:
    u10 = {"x": carrier["x"] + 2.0, "y": side * 8.0}
    p9 = {"x": carrier["x"] + 14.0, "y": side * 14.0}
    return u10, p9


def slot_a3(carrier: dict[str, float], side: float) -> tuple[dict[str, float], dict[str, float]]:
    p9 = {"x": carrier["x"] + 10.0, "y": side * 10.0}
    u10 = {"x": carrier["x"] - 4.0, "y": side * 6.0}
    return u10, p9


def in_band(d: float, band: tuple[float, float]) -> bool:
    return band[0] <= d <= band[1]


def evaluate_triangle(
    bundle: dict[str, Any],
    vt: VirtualTriangle,
    result: PolicyResult,
    poss: Possession,
    timelines: dict[int, dict[int, dict[str, float]]],
    support_tl: dict[int, dict[int, dict[str, float]]],
) -> None:
    result.events_hit += 1
    u10_pos = player_pos_from_sources(timelines.get(10, {}), support_tl, 10, vt.cycle)
    p9_pos = player_pos_from_sources(timelines.get(9, {}), support_tl, 9, vt.cycle)
    if not u10_pos or not p9_pos:
        return
    result.reach_den += 1

    for h in REACH_HORIZONS:
        if reach_cycles(u10_pos, vt.u10_target) <= h and reach_cycles(p9_pos, vt.p9_target) <= h:
            result.reach[h] += 1

    md10 = mark_dist_proxy(bundle, 10, vt.cycle)
    md9 = mark_dist_proxy(bundle, 9, vt.cycle)
    if md10 >= MARK_SAFE and md9 >= MARK_SAFE:
        result.safe += 1
        result.passable += 1
    elif md10 >= MARK_MARGINAL and md9 >= MARK_MARGINAL:
        result.marginal += 1
        result.passable += 1
    else:
        result.unsafe += 1

    if poss.trap or poss.outcome in ("bad", "sterile"):
        result.trap_risk += 1

    cur_u10_p9 = dist(u10_pos, p9_pos)
    new_u10_p9 = dist(vt.u10_target, vt.p9_target)
    if in_band(new_u10_p9, TRI_SHORT) and not in_band(cur_u10_p9, TRI_SHORT):
        result.improves_triangle += 1
    if attack_lane(vt.p9_target["y"]) in ("center", "half_space"):
        result.improves_inside += 1


def baseline_shape(batch_root: str) -> dict[str, Any]:
    possessions: list[Possession] = []
    u10_p9: list[float] = []
    tri_ok = tri_n = 0
    for md in discover_matches(batch_root):
        bundle = load_match_bundle(md)
        timelines = {u: player_pos_timeline(bundle, u) for u in ATTACK_UNUMS}
        support_tl = support_team_timeline(bundle)
        for poss in build_possessions(bundle, batch_root):
            possessions.append(poss)
            d = mate_dist_from_sources(timelines, support_tl, 10, 9, poss.start_cycle)
            if d >= 0:
                u10_p9.append(d)
            snap = shape_snapshot(bundle, poss.start_cycle)
            carrier = snap.get("carrier") or (poss.kicks[0].unum if poss.kicks else 0)
            if isinstance(carrier, int):
                tri_n += 1
                cpos = player_pos_from_sources(timelines.get(carrier, {}), support_tl, carrier, poss.start_cycle)
                u10 = player_pos_from_sources(timelines.get(10, {}), support_tl, 10, poss.start_cycle)
                p9 = player_pos_from_sources(timelines.get(9, {}), support_tl, 9, poss.start_cycle)
                if cpos and u10 and p9:
                    ok = all(
                        in_band(dist(cpos, p), TRI_SHORT) for p in (u10, p9)
                    ) and in_band(dist(u10, p9), TRI_SHORT)
                    if ok:
                        tri_ok += 1
    rs = route_stats(possessions)
    return {
        "possessions": len(possessions),
        "triangle_rate": pct_f(tri_ok, tri_n),
        "u10_p9_med": statistics.median(u10_p9) if u10_p9 else None,
        "center_circulation_sterile": (rs.get("center_circulation") or {}).get("sterile", 0),
        "center_circulation_n": (rs.get("center_circulation") or {}).get("n", 0),
    }


def run_dryrun(batch_root: str) -> dict[str, Any]:
    policies = {
        "A1": PolicyResult("A1", "triangle basico"),
        "A2": PolicyResult("A2", "u10 low + p9 half-space pin"),
        "A3": PolicyResult("A3", "p9 central pin + u10 second-line"),
        "A4": PolicyResult("A4", "center circulation triangle"),
        "A5": PolicyResult("A5", "wing progression triangle"),
    }
    possessions: list[Possession] = []
    match_dirs = discover_matches(batch_root)
    bundle_cache: dict[str, dict] = {}
    timeline_cache: dict[str, dict[int, dict[int, dict[str, float]]]] = {}
    support_cache: dict[str, dict[int, dict[int, dict[str, float]]]] = {}
    poss_seen: dict[str, set[str]] = defaultdict(set)

    for md in match_dirs:
        bundle = load_match_bundle(md)
        mk = os.path.basename(md)
        bundle_cache[mk] = bundle
        timeline_cache[mk] = {
            u: player_pos_timeline(bundle, u) for u in ATTACK_UNUMS
        }
        support_cache[mk] = support_team_timeline(bundle)
        for poss in build_possessions(bundle, batch_root):
            possessions.append(poss)
            bundle = bundle_cache[poss.match_key]
            timelines = timeline_cache[poss.match_key]
            support_tl = support_cache[poss.match_key]
            snap = shape_snapshot(bundle, poss.start_cycle)
            carrier_unum = snap.get("carrier") or (poss.kicks[0].unum if poss.kicks else 0)
            if not isinstance(carrier_unum, int) or carrier_unum not in ATTACK_UNUMS:
                continue
            cpos = player_pos_from_sources(
                timelines.get(carrier_unum, {}), support_tl, carrier_unum, poss.start_cycle
            )
            if not cpos:
                continue
            side = 1.0 if cpos["y"] >= 0 else -1.0

            contexts: list[tuple[str, str, tuple]] = [
                ("A1", "all", slot_a1),
                ("A2", "all", slot_a2),
                ("A3", "all", slot_a3),
            ]
            if poss.route_label == "center_circulation" or poss.recycle:
                contexts.append(("A4", "center_recycle", slot_a1))
            if poss.route_label == "p9_wing_carrier" or any(
                k.lane == "wing" and k.unum in (7, 11) for k in poss.kicks
            ):
                contexts.append(("A5", "wing_progression", slot_a2))

            for pid, ctx, slot_fn in contexts:
                pr = policies[pid]
                if poss.match_key not in poss_seen[pid]:
                    poss_seen[pid].add(poss.match_key)
                    pr.possessions_hit += 1
                u10_t, p9_t = slot_fn(cpos, side)
                vt = VirtualTriangle(
                    policy=pid,
                    cycle=poss.start_cycle,
                    carrier=carrier_unum,
                    carrier_pos=cpos,
                    u10_target=u10_t,
                    p9_target=p9_t,
                    context=ctx,
                )
                evaluate_triangle(bundle, vt, pr, poss, timelines, support_tl)

    baseline = baseline_shape(batch_root)
    return {"baseline": baseline, "policies": policies, "total_possessions": len(possessions)}


def verdict(data: dict[str, Any]) -> tuple[str, list[str]]:
    base = data["baseline"]
    poss = base["possessions"]
    notes: list[str] = []
    if poss < 250:
        notes.append(f"UNDERPOWERED: possessions={poss} < 250")

    best = None
    best_score = -1.0
    for pid, pr in data["policies"].items():
        if pr.reach_den == 0:
            continue
        useful = pct_f(pr.improves_triangle, pr.reach_den)
        reach10 = pct_f(pr.reach.get(10, 0), pr.reach_den)
        safe = pct_f(pr.passable, pr.reach_den)
        score = useful * 0.4 + reach10 * 0.35 + safe * 0.25
        if score > best_score:
            best_score = score
            best = pid
        notes.append(
            f"{pid}: useful_triangle={useful:.1f}% reach_T10={reach10:.1f}% passable={safe:.1f}%"
        )

    a1 = data["policies"]["A1"]
    total_poss = data["total_possessions"] or 1
    geo_pct = pct_f(a1.reach_den, total_poss)
    useful_poss_pct = pct_f(a1.improves_triangle, total_poss)
    reach10_n = a1.reach.get(10, 0)
    reach8_n = a1.reach.get(8, 0)
    passable_pct = pct_f(a1.passable, a1.reach_den) if a1.reach_den else 0
    notes.append(
        f"coverage_geometry={geo_pct:.1f}% useful_vs_baseline={useful_poss_pct:.1f}% "
        f"reach_T10_n={reach10_n} reach_T8_n={reach8_n}"
    )

    if (
        poss >= 250
        and geo_pct >= 15
        and reach10_n >= 30
        and passable_pct >= 50
        and useful_poss_pct >= 5
    ):
        return "PASS", notes
    if poss >= 250 and (geo_pct >= 10 or useful_poss_pct >= 3) and reach10_n >= 15:
        return "MARGINAL", notes
    if poss < 250:
        return "UNDERPOWERED", notes
    return "FAIL", notes


def write_report(batch_root: str, data: dict[str, Any], vrd: str, vnotes: list[str]) -> str:
    lines: list[str] = []

    def w(s: str = "") -> None:
        lines.append(s)

    w("=" * 72)
    w("CompactFrontTriangleDryRun")
    w("=" * 72)
    w()
    w("## A. Dados analisados")
    w(f"  batch: {batch_root}")
    w(f"  possessions: {data['total_possessions']}")
    w()
    base = data["baseline"]
    w("## B. Baseline shape")
    w(f"  triangle_rate: {base.get('triangle_rate')}%")
    w(f"  u10→p9 med: {base.get('u10_p9_med')}")
    w(f"  center_circulation sterile: {base.get('center_circulation_sterile')}/{base.get('center_circulation_n')}")
    w()
    w("## C. Policy A1–A5 coverage")
    for pid in ("A1", "A2", "A3", "A4", "A5"):
        pr = data["policies"][pid]
        w(f"  {pid} ({pr.name}):")
        w(f"    possessions: {pr.possessions_hit} events: {pr.events_hit}")
        w(f"    improves_triangle: {pr.improves_triangle}/{pr.reach_den}")
        w(f"    improves_inside: {pr.improves_inside}")
    w()
    w("## D. Reach/timing")
    for pid in ("A1", "A2", "A3", "A4", "A5"):
        pr = data["policies"][pid]
        if not pr.reach_den:
            continue
        w(f"  {pid}:")
        for h in REACH_HORIZONS:
            w(f"    T-{h}: {pct_f(pr.reach[h], pr.reach_den)}%")
    w()
    w("## E. Safety/passability")
    for pid in ("A1", "A2", "A3", "A4", "A5"):
        pr = data["policies"][pid]
        if not pr.reach_den:
            continue
        w(
            f"  {pid}: safe={pct_f(pr.safe, pr.reach_den)}% "
            f"marginal={pct_f(pr.marginal, pr.reach_den)}% "
            f"unsafe={pct_f(pr.unsafe, pr.reach_den)}%"
        )
    w()
    w("## F. Dangerous/productive vs sterile")
    w("  Virtual triangle evaluated on possession-start geometry; trap_risk counts sterile/bad/trap contexts.")
    for pid in ("A1", "A4", "A5"):
        pr = data["policies"][pid]
        w(f"  {pid} trap_risk contexts: {pr.trap_risk}/{pr.events_hit}")
    w()
    w("## G. Riscos")
    w("  - Offside clamp may block p9 high pin slots")
    w("  - Opponent mark may invalidate virtual inside pass")
    w("  - Reach proxy uses straight-line speed, not role collision")
    w("  - Does not modify pass generator — passability is proxy only")
    w()
    w("## H. Diagnóstico final")
    w(f"  VERDICT: {vrd}")
    for n in vnotes:
        w(f"    {n}")
    w()
    if vrd == "PASS":
        w("  compact triangle replicável: YES (movement-only plausible first)")
        w("  eixo recomendado: u10 central support + p9 half-space pin (A1/A2)")
        w("  pass generator: not required initially")
    elif vrd == "MARGINAL":
        w("  compact triangle: MARGINAL — try U10SecondLineRunnerDryRun before movement")
    else:
        w("  compact triangle: NOT YET REPLICABLE at scale — collect more corpus or revise macro strategy")
    w()
    w("## I. Próximo passo recomendado")
    if vrd == "PASS":
        w("  Propor log-only CompactFrontTriangleSupport com gates estritos (V2 triangle slots)")
    elif vrd == "MARGINAL":
        w("  U10SecondLineRunnerDryRun + FreshBaseline extension")
    else:
        w("  FreshBaselineShapeCollect extension OR revise formation static homes")
    w()
    w("=" * 72)
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-root", required=True)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    batch_root = os.path.abspath(args.batch_root)
    data = run_dryrun(batch_root)
    vrd, vnotes = verdict(data)
    report = write_report(batch_root, data, vrd, vnotes)

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"Wrote {args.output} (verdict={vrd})")
    return {"PASS": 0, "MARGINAL": 2, "UNDERPOWERED": 2, "FAIL": 1}.get(vrd, 1)


if __name__ == "__main__":
    raise SystemExit(main())
