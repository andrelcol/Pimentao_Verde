#!/usr/bin/env python3
"""
Behavioral sanity analysis for CenterInsideSelectionPreference.

Compares gated override batch against log-only probe baseline.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
)
from analyze_center_inside_selection_preference_probe import (  # noqa: E402
    load_probes,
    poss_key,
    run_summary as probe_summary,
)
from analyze_half_space_attack_route_design_dryrun import load_jsonl  # noqa: E402
from center_inside_selection_preference_metrics import (  # noqa: E402
    inside_pass_counts,
    post_override_outcomes,
    progression_dist_counts,
    route_compare_from_audit,
    run_batch_route_audit,
)

PROBE_TYPE = "center_inside_selection_preference_probe"
BASELINE_DEFAULT = (
    "/tmp/pv_debug/batch_runs/center_inside_selection_preference_probe_collect_20260702_234343"
)
OUTPUT_DEFAULT = "/tmp/pv_debug/center_inside_selection_preference_sanity.txt"

EXP_FLAGS_FALSE = [
    "UseP9HalfSpaceReceivePocket",
    "UseP9WingTrapDribblePenalty",
    "UseP9ExplicitWingCutInDribbleCandidates",
    "UseP9U10MacroHalfSpaceSupport",
    "UseP9U10MacroHalfSpaceSupportReachStable",
    "UseP9U10MacroHalfSpaceSupportLeadPocket",
    "UseP9U10MacroHalfSpaceSupportTimingSync",
    "UseP9U10MacroHalfSpaceSupportStageLock",
    "UseP9U10WingEscapePreference",
    "UseP9U11ShortEscapeSupport",
    "UseP9U11ShortEscapeUnmarkAssist",
    "UseP9U11ShortEscapeSlotGeometryV1",
    "UseP9U11ShortEscapeSlotGeometryV2",
    "UseP9U11ShortEscapeSlotGeometryV3",
    "UseP9HalfSpaceSupportPreSupportU10",
    "UseP9HalfSpaceSupport",
    "UsePassTo9TrapRiskPenalty",
    "UseAdvancedOffensiveSupport",
    "UseAdvancedOffensiveSupportV2",
    "UseAdvancedOffensiveSupportV22",
    "UseBlockedWingInsideDribblePreference",
    "UseGoalTerminalRescore",
    "UseChainPlannedSecondStepShoot",
    "UseProgressivePassTierBonus",
    "UseLineBreakPassPreference",
    "UseCentralizingChainDribble",
    "UseCentralityRewardEvaluator",
    "UseApproachCentralLaneReward",
    "UseCentralLaneRawBestTieBreak",
    "UseSideAwareShootGoal",
]


def load_validation(batch_root: str) -> list[dict]:
    path = os.path.join(batch_root, "batch_validation_summary.json")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("matches", data if isinstance(data, list) else [])


def load_runtime_flags(batch_root: str) -> list[dict]:
    rows: list[dict] = []
    for md in discover_matches(batch_root):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if not os.path.isfile(rs):
            continue
        with open(rs, encoding="utf-8") as f:
            data = json.load(f)
        rows.append(
            {
                "match": os.path.basename(md),
                "ChainAction": data.get("ChainAction", {}),
                "GameAnalysis": data.get("GameAnalysis", {}),
            }
        )
    return rows


def audit_runtime_flags(runtimes: list[dict]) -> tuple[bool, list[str]]:
    issues: list[str] = []
    if not runtimes:
        issues.append("no runtime_settings found")
        return False, issues
    for row in runtimes:
        ca = row.get("ChainAction", {})
        ga = row.get("GameAnalysis", {})
        if not ca.get("UseCenterInsideSelectionPreference"):
            issues.append(f"{row['match']}: UseCenterInsideSelectionPreference not true")
        if not ga.get("EnableGameAnalysisLog"):
            issues.append(f"{row['match']}: EnableGameAnalysisLog not true")
        for flag in EXP_FLAGS_FALSE:
            if ca.get(flag) or ga.get(flag):
                issues.append(f"{row['match']}: {flag} should be false")
    return len(issues) == 0, issues


def build_poss_map(batch_root: str) -> dict[str, str]:
    pmap: dict[str, str] = {}
    for md in discover_matches(batch_root):
        mk = os.path.basename(md)
        bundle = load_match_bundle(md)
        for p in build_possessions(bundle, batch_root):
            pk = f"{mk}:{p.start_cycle}"
            for c in range(p.start_cycle, p.end_cycle + 1):
                pmap[f"{mk}:{c}"] = pk
    return pmap


def outcome_totals(batch_root: str) -> dict[str, float]:
    lost = trap = sterile = bad = dangerous = productive = n = 0
    for md in discover_matches(batch_root):
        bundle = load_match_bundle(md)
        if not bundle.get("kicks"):
            continue
        for p in build_possessions(bundle, batch_root):
            n += 1
            if p.outcome == "lost":
                lost += 1
            elif p.outcome == "trap":
                trap += 1
            elif p.outcome == "sterile":
                sterile += 1
            elif p.outcome == "bad":
                bad += 1
            elif p.outcome == "dangerous":
                dangerous += 1
            elif p.outcome == "productive":
                productive += 1
    return {
        "n": n,
        "lost_pct": pct_f(lost, n),
        "trap_pct": pct_f(trap, n),
        "stagnant_pct": pct_f(sterile, n),
        "dangerous_pct": pct_f(dangerous, n),
        "productive_pct": pct_f(productive, n),
        "sterile_pct": pct_f(sterile, n),
        "bad_pct": pct_f(bad, n),
    }


def side_effects(probes: list[dict], applied: list[dict]) -> dict[str, Any]:
    recv_applied = Counter(int(p.get("override_candidate_receiver") or 0) for p in applied)
    marked = sum(
        1
        for p in applied
        if float(p.get("receiver_mark_dist") or 99) >= 0
        and float(p.get("receiver_mark_dist") or 99) < 5.0
    )
    reject = Counter(str(p.get("reject_reason") or "unknown") for p in probes if not p.get("override_applied"))
    return {
        "receiver_concentration": dict(recv_applied.most_common(5)),
        "marked_receiver_overrides": marked,
        "reject_when_not_applied": dict(reject.most_common(8)),
    }


def verdict(
    applied_n: int,
    applied_poss: int,
    cur: dict[str, Any],
    base: dict[str, Any],
    post: dict[str, Any],
    side: dict[str, Any],
) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if applied_n < 12 or applied_poss < 10:
        reasons.append(f"override volume low (applied={applied_n}, poss={applied_poss})")
        return "FAIL", reasons

    inside_delta = cur["inside"]["inside_selected"] - base["inside"]["inside_selected"]
    recycle_delta = cur["inside"]["center_recycle_count"] - base["inside"]["center_recycle_count"]
    cc_sterile_delta = (
        cur["routes"]["center_circulation"]["sterile_pct"]
        - base["routes"]["center_circulation"]["sterile_pct"]
    )
    lost_delta = cur["outcomes"]["lost_pct"] - base["outcomes"]["lost_pct"]
    trap_delta = cur["outcomes"]["trap_pct"] + cur["outcomes"]["stagnant_pct"]
    trap_delta -= base["outcomes"]["trap_pct"] + base["outcomes"]["stagnant_pct"]
    ft_delta = cur["progress"]["final_third"] - base["progress"]["final_third"]
    d35_delta = cur["progress"]["dist_le_35"] - base["progress"]["dist_le_35"]

    if lost_delta > 5.0 or trap_delta > 8.0:
        reasons.append(f"lost/trap worsened (lost Δ{lost_delta:+.1f}pp trap+sterile Δ{trap_delta:+.1f}pp)")
        return "FAIL", reasons

    if side.get("marked_receiver_overrides", 0) > 0:
        reasons.append("marked receiver overrides detected")
        return "FAIL", reasons

    progress_ok = inside_delta > 0 or recycle_delta < 0 or cc_sterile_delta < -3.0
    danger_ok = ft_delta > 0 or d35_delta > 0 or post["forward_progress_after_override"].get("+5", 0) > 35.0

    if progress_ok and danger_ok and lost_delta <= 3.0 and trap_delta <= 5.0:
        reasons.append("inside/recycle improved with acceptable risk")
        return "PASS", reasons

    if applied_n >= 12:
        reasons.append("override active but offensive progress small or neutral risk")
        return "MARGINAL", reasons

    return "FAIL", reasons


def next_step(v: str) -> str:
    if v == "PASS":
        return "Rodar A/B maior ou sanity 60/120s com mesmos gates."
    if v == "MARGINAL":
        return "Ajustar gates (score_margin / max_rank); não ampliar comportamento."
    return "Desligar feature; manter apenas probe/log."


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    w("=" * 72)
    w("CenterInsideSelectionPreference — behavioral gated sanity")
    w("=" * 72)
    w("")
    w("A. Build result")
    w(f"  batch: {data['batch_root']}")
    w(f"  build_log: {data.get('build_log', 'n/a')}")
    w(f"  status: {'OK' if data.get('build_ok') else 'check build.log'}")
    w("")
    w("B. Runtime flag audit")
    w(f"  flags_ok: {data['flags_ok']}")
    for issue in data.get("flag_issues", [])[:12]:
        w(f"    - {issue}")
    w("")
    w("C. Match validation")
    w(f"  valid: {data['valid_matches']}/{data['match_dirs']}")
    w("")
    ps = data["probe"]
    w("D. Override volume")
    w(f"  probe_events: {ps['probe_count']}")
    w(f"  would_override: {ps['override_count']}")
    w(f"  override_applied: {data['applied_count']}")
    w(f"  unique possessions w/ override: {data['applied_poss']}")
    w(f"  reject reasons (not applied): {dict(ps.get('reject', {}))}")
    w(f"  receivers (would_override): {dict(ps.get('recv', {}))}")
    if ps.get("ov_gaps"):
        w(f"  gap median (would_override): {statistics.median(ps['ov_gaps']):.2f}")
    if ps.get("ov_ranks"):
        w(f"  rank median (would_override): {statistics.median(ps['ov_ranks']):.1f}")
    w("")
    w("E. Immediate outcome pós-override")
    po = data["post_override"]
    w(f"  n={po['n']} measured={po.get('measured', {})}")
    for label, key in [
        ("kept", "kept"),
        ("lost", "lost"),
        ("trap/stagnant", "trap_stagnant"),
        ("recycle_after_override", "recycle_after_override"),
        ("forward_progress_after_override", "forward_progress_after_override"),
        ("half_space_entry", "half_space_entry"),
        ("final_third", "final_third"),
        ("dist<=35", "dist_le_35"),
        ("dist<=30", "dist_le_30"),
    ]:
        w(f"  {label}: {po[key]}")
    w("")
    w("F. Comparação vs baseline log-only")
    w(f"  baseline: {data['baseline']}")
    for key in [
        "center_circulation_sterile",
        "center_recycle",
        "inside_selected",
        "real_inside",
        "p9_wing_carrier",
        "p9_central_half_space",
        "u10_central_half_space",
        "half_space_lane",
        "final_third",
        "dist_le_35",
        "dist_le_30",
        "lost",
        "trap_stagnant",
        "dangerous",
        "productive",
        "sterile",
        "bad",
    ]:
        cur = data["compare"].get(key, {})
        w(f"  {key}: cur={cur.get('cur')} base={cur.get('base')} Δ={cur.get('delta')}")
    w("")
    w("G. Side effects")
    se = data["side_effects"]
    w(f"  receiver concentration (applied): {se.get('receiver_concentration')}")
    w(f"  marked receiver overrides: {se.get('marked_receiver_overrides')}")
    w(f"  reject when not applied: {se.get('reject_when_not_applied')}")
    w("")
    w("H. Critérios")
    w(f"  VERDICT: {data['verdict']}")
    for r in data.get("verdict_reasons", []):
        w(f"    - {r}")
    w("")
    w("I. Próximo passo")
    w(f"  {data['next_step']}")
    if data.get("early_stop"):
        w(f"  early_stop: {data['early_stop']}")
    return "\n".join(lines) + "\n"


def run_analysis(
    batch_root: str,
    baseline: str,
    verdict_override: str | None = None,
    early_stop: str | None = None,
) -> dict[str, Any]:
    build_log = os.path.join(batch_root, "build.log")
    build_ok = os.path.isfile(build_log)
    if build_ok:
        tail = open(build_log, encoding="utf-8", errors="replace").read()[-4000:].lower()
        build_ok = "error:" not in tail and "failed" not in tail[-500:]

    validations = load_validation(batch_root)
    valid_matches = sum(1 for v in validations if v.get("valid"))
    runtimes = load_runtime_flags(batch_root)
    flags_ok, flag_issues = audit_runtime_flags(runtimes)

    probes = load_probes(batch_root)
    pmap = build_poss_map(batch_root)
    applied = [p for p in probes if p.get("override_applied")]
    applied_poss = len({poss_key(p, pmap) for p in applied})
    ps = probe_summary(batch_root)

    post = post_override_outcomes(batch_root, probes)
    side = side_effects(probes, applied)

    cur_audit = run_batch_route_audit(batch_root)
    base_audit = run_batch_route_audit(baseline) if os.path.isdir(baseline) else {}
    cur_routes = route_compare_from_audit(cur_audit)
    base_routes = route_compare_from_audit(base_audit) if base_audit else {}
    cur_inside = inside_pass_counts(batch_root)
    base_inside = inside_pass_counts(baseline) if os.path.isdir(baseline) else {}
    cur_out = outcome_totals(batch_root)
    base_out = outcome_totals(baseline) if os.path.isdir(baseline) else {}
    cur_prog = progression_dist_counts(batch_root)
    base_prog = progression_dist_counts(baseline) if os.path.isdir(baseline) else {}

    compare: dict[str, dict[str, Any]] = {}
    compare["center_circulation_sterile"] = {
        "cur": cur_routes.get("center_circulation", {}).get("sterile_pct"),
        "base": base_routes.get("center_circulation", {}).get("sterile_pct"),
    }
    compare["center_recycle"] = {
        "cur": cur_inside.get("center_recycle_count"),
        "base": base_inside.get("center_recycle_count"),
    }
    compare["inside_selected"] = {
        "cur": cur_inside.get("inside_selected"),
        "base": base_inside.get("inside_selected"),
    }
    compare["real_inside"] = {
        "cur": cur_inside.get("real_inside_selected"),
        "base": base_inside.get("real_inside_selected"),
    }
    for rk in ("p9_wing_carrier", "p9_central_half_space", "u10_central_half_space", "half_space_lane"):
        compare[rk] = {
            "cur": cur_routes.get(rk, {}),
            "base": base_routes.get(rk, {}),
        }
    for pk in ("final_third", "dist_le_35", "dist_le_30"):
        compare[pk] = {"cur": cur_prog.get(pk), "base": base_prog.get(pk)}
    for ok in ("lost", "trap_stagnant", "dangerous", "productive", "sterile", "bad"):
        if ok == "trap_stagnant":
            cur_v = cur_out["trap_pct"] + cur_out["stagnant_pct"]
            base_v = base_out.get("trap_pct", 0) + base_out.get("stagnant_pct", 0)
        else:
            cur_v = cur_out.get(f"{ok}_pct", cur_out.get(ok))
            base_v = base_out.get(f"{ok}_pct", base_out.get(ok))
        compare[ok] = {"cur": cur_v, "base": base_v}
    for k, v in compare.items():
        if isinstance(v.get("cur"), (int, float)) and isinstance(v.get("base"), (int, float)):
            v["delta"] = round(float(v["cur"]) - float(v["base"]), 2)

    v, reasons = verdict(len(applied), applied_poss, {"inside": cur_inside, "routes": cur_routes, "outcomes": cur_out, "progress": cur_prog}, {"inside": base_inside, "routes": base_routes, "outcomes": base_out, "progress": base_prog}, post, side)
    if verdict_override:
        v = verdict_override
    if early_stop and v != "FAIL":
        v = "FAIL"
        reasons.append(early_stop)

    return {
        "batch_root": batch_root,
        "baseline": baseline,
        "build_log": build_log,
        "build_ok": build_ok,
        "flags_ok": flags_ok,
        "flag_issues": flag_issues,
        "valid_matches": valid_matches,
        "match_dirs": len(discover_matches(batch_root)),
        "probe": ps,
        "applied_count": len(applied),
        "applied_poss": applied_poss,
        "post_override": post,
        "side_effects": side,
        "compare": compare,
        "verdict": v,
        "verdict_reasons": reasons,
        "next_step": next_step(v),
        "early_stop": early_stop,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-root", required=True)
    parser.add_argument("--baseline", default=BASELINE_DEFAULT)
    parser.add_argument("--output", default=OUTPUT_DEFAULT)
    parser.add_argument("--verdict", default=None)
    parser.add_argument("--early-stop", default=None)
    args = parser.parse_args()

    data = run_analysis(args.batch_root, args.baseline, args.verdict, args.early_stop)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    summary_path = os.path.join(args.batch_root, "sanity_analysis_summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in data.items() if k != "probe"}, f, indent=2)
    return 0 if data["verdict"] == "PASS" else (1 if data["verdict"] == "FAIL" else 2)


if __name__ == "__main__":
    raise SystemExit(main())
