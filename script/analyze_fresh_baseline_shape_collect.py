#!/usr/bin/env python3
"""Analyze fresh HELIOS baseline shape collection corpus."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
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

FALLBACK_AUDIT = "/tmp/pv_debug/offensive_formation_and_role_audit.txt"
TRIANGLE_BAND = (8.0, 14.0)
POS_GAP = 25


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
    gap: int = POS_GAP,
) -> dict[str, float] | None:
    if cycle in timeline:
        return timeline[cycle]
    if not timeline:
        return None
    nearest = min(timeline, key=lambda c: abs(c - cycle))
    if abs(nearest - cycle) > gap:
        return None
    return timeline[nearest]


def mate_dist_timeline(
    timelines: dict[int, dict[int, dict[str, float]]],
    u: int,
    v: int,
    cycle: int,
) -> float:
    a = player_pos_near(timelines.get(u, {}), cycle)
    b = player_pos_near(timelines.get(v, {}), cycle)
    if a and b:
        return math.hypot(a["x"] - b["x"], a["y"] - b["y"])
    return -1.0


def in_band(d: float, band: tuple[float, float]) -> bool:
    return band[0] <= d <= band[1]


def dist(a: dict[str, float], b: dict[str, float]) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


EXP_FLAGS = [
    "UseCenterInsideSelectionPreference",
    "UseP9HalfSpaceReceivePocket",
    "UseP9U10MacroHalfSpaceSupport",
    "UseAdvancedOffensiveSupport",
    "UseAdvancedOffensiveSupportV2",
    "UseAdvancedOffensiveSupportV22",
    "UseP9HalfSpaceSupport",
    "UseLineBreakPassPreference",
    "UseProgressivePassTierBonus",
]


def validate_match_extended(match_dir: str, min_lines: int = 50) -> dict[str, Any]:
    missing: list[str] = []
    line_counts: dict[str, int] = {}
    for u in ATTACK_UNUMS:
        path = os.path.join(match_dir, f"player_{u:02d}_decision.jsonl")
        n = 0
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                n = sum(1 for line in f if line.strip())
        line_counts[f"player_{u:02d}_decision"] = n
        if n < 1:
            missing.append(f"player_{u:02d}_decision.jsonl:empty")
        elif n < min_lines:
            missing.append(f"player_{u:02d}_decision.jsonl:lines<{min_lines}")
    for extra in ("progression_analysis.jsonl", "support_analysis.jsonl"):
        p = os.path.join(match_dir, extra)
        if not os.path.isfile(p):
            missing.append(f"{extra}:missing")
    return {"extended_missing": missing, "line_counts": line_counts}


def audit_runtime_flags(batch_root: str) -> dict[str, Any]:
    issues: list[str] = []
    smart = ga = center_inside = 0
    n = 0
    for md in discover_matches(batch_root):
        rt = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if not os.path.isfile(rt):
            continue
        with open(rt, encoding="utf-8") as f:
            data = json.load(f)
        n += 1
        chain = data.get("ChainAction") or {}
        ga_s = data.get("GameAnalysis") or {}
        om = data.get("OffensiveMove") or {}
        if chain.get("UseSmartShoot") is True:
            smart += 1
        if ga_s.get("EnableGameAnalysisLog") is True:
            ga += 1
        if chain.get("UseCenterInsideSelectionPreference") is True:
            center_inside += 1
            issues.append(f"{os.path.basename(md)}: UseCenterInsideSelectionPreference=true")
        for k in EXP_FLAGS:
            block = chain if k in chain else om
            if k in block and block[k] is True:
                issues.append(f"{os.path.basename(md)}: {k}=true")
    return {
        "runtime_matches_checked": n,
        "use_smart_shoot_true": smart,
        "enable_game_analysis_log_true": ga,
        "center_inside_true": center_inside,
        "issues": issues,
    }


def triangle_rate_at(
    timelines: dict[int, dict[int, dict[str, float]]],
    cycle: int,
    carrier: int,
) -> bool:
    cpos = player_pos_near(timelines.get(carrier, {}), cycle)
    if not cpos:
        return False
    u10 = player_pos_near(timelines.get(10, {}), cycle)
    p9 = player_pos_near(timelines.get(9, {}), cycle)
    if not u10 or not p9:
        return False
    if not in_band(dist(cpos, u10), TRIANGLE_BAND):
        return False
    if not in_band(dist(cpos, p9), TRIANGLE_BAND):
        return False
    return in_band(dist(u10, p9), TRIANGLE_BAND)


def compute_shape_metrics(batch_root: str) -> dict[str, Any]:
    possessions: list[Possession] = []
    match_dirs = discover_matches(batch_root)
    timeline_cache: dict[str, dict[int, dict[int, dict[str, float]]]] = {}
    for md in match_dirs:
        bundle = load_match_bundle(md)
        mk = os.path.basename(md)
        timeline_cache[mk] = {u: player_pos_timeline(bundle, u) for u in ATTACK_UNUMS}
        possessions.extend(build_possessions(bundle, batch_root))

    rs = route_stats(possessions)
    cc = rs.get("center_circulation", {})
    pw = rs.get("p9_wing_carrier", {})

    lane_counts = {u: Counter() for u in ATTACK_UNUMS}
    u10_p9: list[float] = []
    triangle_ok = triangle_n = 0
    p9_isolated = 0
    dist_le = Counter()
    wing_prog = 0
    no_receiver = 0

    bundle_cache: dict[str, dict] = {}
    for poss in possessions:
        md = next((m for m in match_dirs if os.path.basename(m) == poss.match_key), None)
        if not md:
            continue
        if poss.match_key not in bundle_cache:
            bundle_cache[poss.match_key] = load_match_bundle(md)
        bundle = bundle_cache[poss.match_key]
        timelines = timeline_cache[poss.match_key]

        snap = shape_snapshot(bundle, poss.start_cycle)
        for u in ATTACK_UNUMS:
            pos = player_pos_near(timelines.get(u, {}), poss.start_cycle)
            if pos:
                lane_counts[u][attack_lane(pos["y"])] += 1
        d = mate_dist_timeline(timelines, 10, 9, poss.start_cycle)
        if d >= 0:
            u10_p9.append(float(d))

        carrier = snap.get("carrier") or (poss.kicks[0].unum if poss.kicks else 0)
        if isinstance(carrier, int) and carrier in ATTACK_UNUMS:
            triangle_n += 1
            if triangle_rate_at(timelines, poss.start_cycle, carrier):
                triangle_ok += 1

        p9_pos = player_pos_near(timelines.get(9, {}), poss.start_cycle)
        p9_lane = attack_lane(p9_pos["y"]) if p9_pos else snap.get("u9_lane")
        if p9_lane == "wing" and d >= 0 and d > 18:
            p9_isolated += 1

        if poss.route_label == "p9_wing_carrier":
            wing_prog += 1
            chain_path = glob.glob(os.path.join(md, "player_*_decision.jsonl"))
            for cp in chain_path:
                for row in load_jsonl(cp):
                    if row.get("type") != "wing_support_pass_target_audit":
                        continue
                    if int(row.get("cycle", -1)) == poss.start_cycle:
                        if row.get("reject_reason") == "no_receiver_positioned":
                            no_receiver += 1

        ball = player_pos_near(
            timelines.get(poss.kicks[0].unum if poss.kicks else 9, {}),
            poss.start_cycle,
        )
        if ball:
            ball_dist = math.hypot(GOAL_X - ball["x"], ball["y"])
            for th in (45, 40, 35, 30):
                if ball_dist <= th:
                    dist_le[th] += 1

    n_poss = len(possessions) or 1
    return {
        "matches": len(match_dirs),
        "possessions": len(possessions),
        "triangle_rate": pct_f(triangle_ok, triangle_n),
        "triangle_samples": triangle_n,
        "u10_p9_avg": statistics.mean(u10_p9) if u10_p9 else None,
        "u10_p9_med": statistics.median(u10_p9) if u10_p9 else None,
        "p9_isolated_rate": pct_f(p9_isolated, n_poss),
        "lane_distribution": {u: dict(lane_counts[u]) for u in ATTACK_UNUMS},
        "center_circulation": cc,
        "p9_wing_carrier": pw,
        "wing_progression_events": wing_prog,
        "no_receiver_positioned": no_receiver,
        "funnel": {f"dist_le_{k}": pct_f(dist_le[k], n_poss) for k in (45, 40, 35, 30)},
        "final_third_pct": pct_f(sum(1 for p in possessions if p.final_third), n_poss),
    }


def compare_fallback(shape: dict[str, Any]) -> str:
    if not os.path.isfile(FALLBACK_AUDIT):
        return "fallback audit missing — cannot compare"
    notes: list[str] = []
    notes.append("Fallback (center_inside probe, 162 poss): dist≤30=0%, triangle=4%, u10→p9 med=13.1m")
    med = shape.get("u10_p9_med")
    tri = shape.get("triangle_rate", 0)
    d30 = (shape.get("funnel") or {}).get("dist_le_30", 0)
    if med is not None and med > 13:
        notes.append(f"Fresh baseline u10→p9 med={med:.1f}m — still above triangle band 8–14m")
    else:
        notes.append(f"Fresh baseline u10→p9 med={med} — closer to target band")
    if tri < 8:
        notes.append(f"triangle_rate={tri:.1f}% — bad shape persists (target >15% virtual)")
    else:
        notes.append(f"triangle_rate={tri:.1f}% — improved vs fallback")
    if d30 < 5:
        notes.append(f"dist≤30={d30:.1f}% — final approach entry still blocked")
    return " | ".join(notes)


def write_report(
    batch_root: str,
    build_log: str,
    disk_guard: dict[str, Any],
    flags: dict[str, Any],
    validation: dict[str, Any],
    shape: dict[str, Any],
    compare: str,
) -> str:
    lines: list[str] = []

    def w(s: str = "") -> None:
        lines.append(s)

    w("=" * 72)
    w("FreshBaselineShapeCollect Report")
    w("=" * 72)
    w()
    w("## A. Build result")
    w(f"  log: {build_log}")
    w(f"  exists: {os.path.isfile(build_log)}")
    if os.path.isfile(build_log):
        with open(build_log, encoding="utf-8", errors="replace") as f:
            tail = f.readlines()[-3:]
        w(f"  tail: {''.join(tail).strip()}")
    w()
    w("## B. Disk guard")
    w(f"  {json.dumps(disk_guard, indent=2)}")
    w()
    w("## C. Runtime flag audit")
    w(f"  matches_checked: {flags.get('runtime_matches_checked')}")
    w(f"  UseSmartShoot=true: {flags.get('use_smart_shoot_true')}/{flags.get('runtime_matches_checked')}")
    w(f"  EnableGameAnalysisLog=true: {flags.get('enable_game_analysis_log_true')}")
    w(f"  UseCenterInsideSelectionPreference=true: {flags.get('center_inside_true')}")
    if flags.get("issues"):
        w("  ISSUES:")
        for iss in flags["issues"][:20]:
            w(f"    - {iss}")
    else:
        w("  all experimental flags false OK")
    w()
    w("## D. Match validation")
    w(f"  valid: {validation.get('valid_matches')} invalid: {validation.get('invalid_matches')}")
    w(f"  possessions: {shape.get('possessions')}")
    w()
    w("## E. Shape baseline")
    w(f"  triangle_rate: {shape.get('triangle_rate')}% (n={shape.get('triangle_samples')})")
    w(f"  u10→p9 avg: {shape.get('u10_p9_avg')} med: {shape.get('u10_p9_med')}")
    w(f"  p9 isolated rate: {shape.get('p9_isolated_rate')}%")
    w(f"  no_receiver_positioned (wing audit rows): {shape.get('no_receiver_positioned')}")
    cc = shape.get("center_circulation") or {}
    w(f"  center_circulation: n={cc.get('n',0)} sterile={cc.get('sterile',0)}")
    pw = shape.get("p9_wing_carrier") or {}
    w(f"  p9_wing_carrier: n={pw.get('n',0)} sterile={pw.get('sterile',0)} trap={pw.get('trap',0)}")
    w(f"  wing_progression_events: {shape.get('wing_progression_events')}")
    w(f"  funnel: {shape.get('funnel')}")
    w(f"  final_third: {shape.get('final_third_pct')}%")
    w("  lane distribution:")
    for u, lanes in (shape.get("lane_distribution") or {}).items():
        w(f"    u{u}: {lanes}")
    w()
    w("## F. Comparison with OffensiveFormationAndRoleAudit")
    w(f"  {compare}")
    w()
    w("=" * 72)
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-root")
    ap.add_argument("--output", default="/tmp/pv_debug/fresh_baseline_shape_collect_report.txt")
    ap.add_argument("--validate-match", help="Extended validation for one match dir")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if args.validate_match:
        ext = validate_match_extended(args.validate_match)
        if ext["extended_missing"] and not args.quiet:
            print("extended issues:", ext["extended_missing"])
        return 1 if ext["extended_missing"] else 0

    if not args.batch_root:
        ap.error("--batch-root is required unless --validate-match is used")

    batch_root = os.path.abspath(args.batch_root)
    build_log = os.path.join(batch_root, "build.log")
    disk_guard: dict[str, Any] = {}
    dg_path = os.path.join(batch_root, "disk_guard.json")
    if os.path.isfile(dg_path):
        with open(dg_path, encoding="utf-8") as f:
            disk_guard = json.load(f)

    val_path = os.path.join(batch_root, "batch_validation_summary.json")
    validation: dict[str, Any] = {}
    if os.path.isfile(val_path):
        with open(val_path, encoding="utf-8") as f:
            validation = json.load(f)

    flags = audit_runtime_flags(batch_root)
    shape = compute_shape_metrics(batch_root)
    compare = compare_fallback(shape)
    report = write_report(batch_root, build_log, disk_guard, flags, validation, shape, compare)

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
