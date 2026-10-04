#!/usr/bin/env python3
"""
Confirmatory A/B analysis: CenterInsideSelectionPreference.

Arm A = log-only (UseCenterInsideSelectionPreference=false)
Arm B = behavior (true at runtime only)
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections import Counter
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct_f,
)
from analyze_center_inside_selection_preference_probe import (  # noqa: E402
    load_probes,
    poss_key,
    run_summary as probe_summary,
)
from center_inside_selection_preference_metrics import (  # noqa: E402
    inside_pass_counts,
    post_override_outcomes,
    progression_dist_counts,
    route_compare_from_audit,
    run_batch_route_audit,
)

EXP_FLAGS_FALSE = [
    "UseP9HalfSpaceReceivePocket",
    "UseP9WingTrapDribblePenalty",
    "UseLineBreakPassPreference",
    "UseProgressivePassTierBonus",
    "UseGoalTerminalRescore",
    "UseChainPlannedSecondStepShoot",
    "UseBlockedWingInsideDribblePreference",
    "UseCentralLaneRawBestTieBreak",
    "UseCentralityRewardEvaluator",
]


def load_json(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_validation(arm_dir: str) -> dict[str, Any]:
    return load_json(os.path.join(arm_dir, "batch_validation_summary.json"))


def audit_arm_flags(arm_dir: str, expect_pref: bool) -> tuple[bool, list[str]]:
    issues: list[str] = []
    for md in discover_matches(arm_dir):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if not os.path.isfile(rs):
            issues.append(f"{os.path.basename(md)}: missing runtime_settings")
            continue
        with open(rs, encoding="utf-8") as f:
            data = json.load(f)
        ca = data.get("ChainAction", {})
        got = bool(ca.get("UseCenterInsideSelectionPreference"))
        if got != expect_pref:
            issues.append(
                f"{os.path.basename(md)}: UseCenterInsideSelectionPreference={got} expected={expect_pref}"
            )
        ga = data.get("GameAnalysis", {})
        if not ga.get("EnableGameAnalysisLog"):
            issues.append(f"{os.path.basename(md)}: EnableGameAnalysisLog not true")
        for flag in EXP_FLAGS_FALSE:
            if ca.get(flag) or ga.get(flag):
                issues.append(f"{os.path.basename(md)}: {flag} should be false")
    return len(issues) == 0, issues


def outcome_totals(batch_root: str) -> dict[str, float]:
    lost = trap = sterile = bad = dangerous = productive = n = 0
    for md in discover_matches(batch_root):
        bundle = load_match_bundle(md)
        if not bundle.get("kicks"):
            continue
        for p in build_possessions(bundle, batch_root):
            n += 1
            if p.ended_loss:
                lost += 1
            if p.trap:
                trap += 1
            if p.outcome == "sterile":
                sterile += 1
            elif p.outcome == "bad":
                bad += 1
            elif p.outcome == "dangerous":
                dangerous += 1
            elif p.outcome == "productive":
                productive += 1
    trap_stag = trap + sterile
    return {
        "n": n,
        "lost_pct": pct_f(lost, n),
        "trap_pct": pct_f(trap, n),
        "stagnant_pct": pct_f(sterile, n),
        "trap_stagnant_pct": pct_f(trap_stag, n),
        "dangerous_pct": pct_f(dangerous, n),
        "productive_pct": pct_f(productive, n),
        "sterile_pct": pct_f(sterile, n),
        "bad_pct": pct_f(bad, n),
    }


def arm_metrics(arm_dir: str) -> dict[str, Any]:
    probes = load_probes(arm_dir)
    applied = [p for p in probes if p.get("override_applied")]
    pmap = {}
    for md in discover_matches(arm_dir):
        mk = os.path.basename(md)
        bundle = load_match_bundle(md)
        for p in build_possessions(bundle, arm_dir):
            pk = f"{mk}:{p.start_cycle}"
            for c in range(p.start_cycle, p.end_cycle + 1):
                pmap[f"{mk}:{c}"] = pk
    audit = run_batch_route_audit(arm_dir)
    routes = route_compare_from_audit(audit)
    inside = inside_pass_counts(arm_dir)
    prog = progression_dist_counts(arm_dir)
    outcomes = outcome_totals(arm_dir)
    ps = probe_summary(arm_dir)
    post = post_override_outcomes(arm_dir, probes)
    marked = sum(
        1
        for p in applied
        if float(p.get("receiver_mark_dist") or 99) >= 0
        and float(p.get("receiver_mark_dist") or 99) < 5.0
    )
    recv_applied = Counter(int(p.get("override_candidate_receiver") or 0) for p in applied)
    return {
        "probe": ps,
        "applied_count": len(applied),
        "applied_poss": len({poss_key(p, pmap) for p in applied}),
        "post_override": post,
        "routes": routes,
        "inside": inside,
        "progress": prog,
        "outcomes": outcomes,
        "marked_receiver_overrides": marked,
        "receiver_applied": dict(recv_applied),
        "validation": load_validation(arm_dir),
    }


def delta(a: float | int | None, b: float | int | None) -> float | None:
    if a is None or b is None:
        return None
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return None
    return round(float(b) - float(a), 2)


def ab_verdict(
    a: dict[str, Any],
    b: dict[str, Any],
    *,
    flags_a_ok: bool,
    flags_b_ok: bool,
    valid_a: int,
    valid_b: int,
    flag_issues_a: list[str],
    flag_issues_b: list[str],
    low_sample: bool,
    target_per_arm: int,
) -> tuple[str, list[str]]:
    reasons: list[str] = []

    if valid_a < 1 or valid_b < 1:
        reasons.append(f"insufficient valid matches (A={valid_a} B={valid_b})")
        return "FAIL_INFRA", reasons
    if not flags_a_ok or not flags_b_ok:
        if not flags_a_ok:
            reasons.append(f"arm A flag audit failed ({len(flag_issues_a)} issues)")
        if not flags_b_ok:
            reasons.append(f"arm B flag audit failed ({len(flag_issues_b)} issues)")
        return "FAIL_INFRA", reasons
    if a["applied_count"] > 0:
        reasons.append(f"A unexpected overrides ({a['applied_count']})")
        return "FAIL_INFRA", reasons

    applied = b["applied_count"]
    applied_poss = b["applied_poss"]
    marked = b["marked_receiver_overrides"]

    cc_a = a["routes"].get("center_circulation", {})
    cc_b = b["routes"].get("center_circulation", {})
    sterile_d = delta(cc_a.get("sterile_pct"), cc_b.get("sterile_pct"))
    recycle_d = delta(a["inside"].get("center_recycle_count"), b["inside"].get("center_recycle_count"))
    lost_d = delta(a["outcomes"].get("lost_pct"), b["outcomes"].get("lost_pct"))
    trap_d = delta(a["outcomes"].get("trap_stagnant_pct"), b["outcomes"].get("trap_stagnant_pct"))
    ft_d = delta(a["progress"].get("final_third"), b["progress"].get("final_third"))
    d35_d = delta(a["progress"].get("dist_le_35"), b["progress"].get("dist_le_35"))
    d30_d = delta(a["progress"].get("dist_le_30"), b["progress"].get("dist_le_30"))
    inside_d = delta(a["inside"].get("inside_selected"), b["inside"].get("inside_selected"))
    fwd5 = b["post_override"].get("forward_progress_after_override", {}).get("+5", 0)

    def metric_hints() -> None:
        hints: list[str] = []
        if sterile_d is not None:
            hints.append(f"center_sterile Δ{sterile_d:+.2f}pp")
        if recycle_d is not None:
            hints.append(f"center_recycle Δ{recycle_d:+.0f}")
        if inside_d is not None:
            hints.append(f"inside_selected Δ{inside_d:+.0f}")
        if ft_d is not None:
            hints.append(f"final_third Δ{ft_d:+.0f}")
        if d35_d is not None:
            hints.append(f"dist≤35 Δ{d35_d:+.0f}")
        if lost_d is not None:
            hints.append(f"lost Δ{lost_d:+.2f}pp")
        if trap_d is not None:
            hints.append(f"trap/stagnant Δ{trap_d:+.2f}pp")
        if hints:
            reasons.append("indicative metrics (not conclusive at this volume): " + "; ".join(hints))

    if applied < 10 or applied_poss < 8:
        reasons.insert(
            0,
            f"B override volume insufficient for behavioral conclusion "
            f"(applied={applied}, unique_poss={applied_poss}; need applied≥10 and poss≥8)",
        )
        metric_hints()
        return "UNDERPOWERED", reasons

    grave_side_effect = (
        (lost_d is not None and lost_d > 5.0)
        or (trap_d is not None and trap_d > 8.0)
        or marked > max(2, applied // 4)
    )

    behavior_fail = (
        (lost_d is not None and lost_d > 5.0)
        or (trap_d is not None and trap_d > 8.0)
        or (sterile_d is not None and sterile_d > 3.0)
        or (recycle_d is not None and recycle_d > 80)
        or marked > max(2, applied // 3)
    )

    if applied >= 20 and behavior_fail:
        if lost_d is not None and lost_d > 5.0:
            reasons.append(f"lost worsened Δ{lost_d:+.1f}pp")
        if trap_d is not None and trap_d > 8.0:
            reasons.append(f"trap/stagnant worsened Δ{trap_d:+.1f}pp")
        if sterile_d is not None and sterile_d > 3.0:
            reasons.append(f"center sterile worsened Δ{sterile_d:+.1f}pp")
        if recycle_d is not None and recycle_d > 80:
            reasons.append(f"center_recycle worsened Δ{recycle_d:+.0f}")
        if marked > max(2, applied // 3):
            reasons.append(f"marked receiver overrides dominate ({marked}/{applied})")
        return "FAIL_BEHAVIOR", reasons

    progress_ok = (
        (sterile_d is not None and sterile_d < -2.0)
        or (recycle_d is not None and recycle_d < -50)
        or (ft_d is not None and ft_d > 0)
        or (d35_d is not None and d35_d > 0)
        or (d30_d is not None and d30_d > 0)
        or (isinstance(fwd5, (int, float)) and fwd5 >= 40.0)
    )
    risk_ok = (lost_d is None or lost_d <= 3.0) and (trap_d is None or trap_d <= 5.0)

    if applied >= 20 and progress_ok and risk_ok:
        reasons.append("B improves center/progression vs A with acceptable risk at sufficient volume")
        return "PASS", reasons

    if 10 <= applied < 20:
        if grave_side_effect:
            reasons.append("low volume but grave side effects detected")
            return "FAIL_BEHAVIOR", reasons
        reasons.append(
            f"override volume partial (applied={applied}, poss={applied_poss}); "
            "mixed/neutral metrics — extend before behavioral conclusion"
        )
        metric_hints()
        return "MARGINAL_LOW_VOLUME", reasons

    if applied >= 20 and risk_ok:
        reasons.append("sufficient override volume but offensive gain vs A is small/neutral")
        metric_hints()
        return "MARGINAL_LOW_VOLUME", reasons

    if applied >= 20:
        reasons.append("sufficient volume with elevated risk or insufficient progress")
        metric_hints()
        return "FAIL_BEHAVIOR", reasons

    reasons.append("insufficient volume for behavioral classification")
    metric_hints()
    return "UNDERPOWERED", reasons


def verdict_exit_code(verdict: str) -> int:
    if verdict == "PASS":
        return 0
    if verdict in ("UNDERPOWERED", "MARGINAL_LOW_VOLUME"):
        return 2
    return 1


def next_step(verdict: str) -> str:
    if verdict == "PASS":
        return (
            "Preparar commit da feature flagada + analyzer + testes (JSON default false); "
            "depois evaluator maior quando houver espaço."
        )
    if verdict == "MARGINAL_LOW_VOLUME":
        return (
            "Estender A/B até override_applied≥20 ou agregar extensão; "
            "não promover behavior sem volume suficiente."
        )
    if verdict == "UNDERPOWERED":
        return (
            "Estender batch (run_center_inside_selection_preference_ab_extend_until_volume.sh) "
            "até override_applied≥20; métricas atuais são indicativas apenas."
        )
    if verdict == "FAIL_INFRA":
        return "Corrigir infra (archives, flags, JSON) antes de nova coleta."
    if verdict == "FAIL_BEHAVIOR":
        return "Manter apenas probe/log; não promover behavior."
    return "Revisar batch e analyzer."


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    w("=" * 72)
    w("CenterInsideSelectionPreference — confirmatory A/B")
    w("=" * 72)
    dg = data.get("disk_guard", {})
    w("")
    w("A. Build result")
    w(f"  ab_root: {data['ab_root']}")
    w(f"  build_log: {data.get('build_log')}")
    w(f"  status: {'OK' if data.get('build_ok') else 'check build.log'}")
    w("")
    w("B. Disk guard")
    w(f"  before: {dg.get('before', 'n/a')}")
    w(f"  after_cleanup: {dg.get('after_cleanup', 'n/a')}")
    w(f"  after_run: {dg.get('after_run', 'n/a')}")
    w(f"  removed: {dg.get('removed', '')}")
    w(f"  parallel_jobs: {dg.get('parallel_jobs')} nproc={dg.get('nproc')}")
    w(f"  elapsed_s: {dg.get('elapsed_s', 'n/a')}")
    w(f"  low_sample: {data.get('low_sample')}")
    w("")
    w("C. Runtime flag audit")
    w(f"  arm_a flags_ok: {data['flags_a_ok']}")
    w(f"  arm_b flags_ok: {data['flags_b_ok']}")
    for issue in (data.get("flag_issues_a") or [])[:5]:
        w(f"    A: {issue}")
    for issue in (data.get("flag_issues_b") or [])[:5]:
        w(f"    B: {issue}")
    w("")
    w("D. Match validation")
    w(f"  A: {data['valid_a']}/{data['target_per_arm']} valid")
    w(f"  B: {data['valid_b']}/{data['target_per_arm']} valid")
    w("")
    ba, bb = data["arm_a"], data["arm_b"]
    w("E. Override/probe volume (B)")
    ps = bb["probe"]
    w(f"  probe_events: {ps['probe_count']}")
    w(f"  would_override: {ps['override_count']}")
    w(f"  override_applied: {bb['applied_count']} (A={ba['applied_count']})")
    w(f"  unique possessions w/ override: {bb['applied_poss']}")
    w(f"  marked receivers: {bb['marked_receiver_overrides']}")
    w(f"  receivers applied: {bb['receiver_applied']}")
    if ps.get("ov_gaps"):
        w(f"  gap median: {statistics.median(ps['ov_gaps']):.2f}")
    if ps.get("ov_ranks"):
        w(f"  rank median: {statistics.median(ps['ov_ranks']):.1f}")
    w(f"  reject (B probes): {dict(ps.get('reject', {}))}")
    w("")
    w("F. Pós-override (B)")
    po = bb["post_override"]
    w(f"  n={po['n']} measured={po.get('measured', {})}")
    for label, key in [
        ("kept", "kept"),
        ("lost", "lost"),
        ("forward", "forward_progress_after_override"),
        ("recycle", "recycle_after_override"),
        ("trap/stagnant", "trap_stagnant"),
        ("half_space", "half_space_entry"),
        ("final_third", "final_third"),
        ("dist<=35", "dist_le_35"),
        ("dist<=30", "dist_le_30"),
    ]:
        w(f"  {label}: {po.get(key, {})}")
    w("")
    w("G. A/B route comparison (B vs A, Δ=B-A)")
    for key in [
        "center_circulation_sterile",
        "center_recycle",
        "inside_selected",
        "real_inside",
        "target_lane_center",
        "target_lane_half_space",
        "target_lane_wing",
        "final_third",
        "dist_le_35",
        "dist_le_30",
        "dangerous",
        "productive",
        "sterile",
        "bad",
        "lost",
        "trap_stagnant",
    ]:
        row = data["compare"].get(key, {})
        w(f"  {key}: A={row.get('a')} B={row.get('b')} Δ={row.get('delta')}")
    w("")
    w("H. Side effects")
    w(f"  B receiver applied: {bb['receiver_applied']}")
    w(f"  B marked overrides: {bb['marked_receiver_overrides']}")
    w(f"  A override_applied: {ba['applied_count']} (expect 0)")
    w("")
    w("I. Verdict")
    w(f"  {data['verdict']}")
    w(f"  behavioral_conclusion: {data.get('behavioral_conclusion', 'n/a')}")
    for r in data.get("verdict_reasons", []):
        w(f"    - {r}")
    w("")
    w("J. Próximo passo")
    w(f"  {data['next_step']}")
    return "\n".join(lines) + "\n"


def run_analysis(ab_root: str) -> dict[str, Any]:
    arm_a = os.path.join(ab_root, "arm_a")
    arm_b = os.path.join(ab_root, "arm_b")
    meta = load_json(os.path.join(ab_root, "ab_meta.json"))
    disk_guard = load_json(os.path.join(ab_root, "disk_guard.json"))
    low_sample = bool(meta.get("low_sample") or disk_guard.get("low_sample"))
    target = int(meta.get("target_per_arm") or disk_guard.get("target_per_arm") or 60)

    build_log = os.path.join(ab_root, "build.log")
    build_ok = os.path.isfile(build_log)
    if build_ok:
        tail = open(build_log, encoding="utf-8", errors="replace").read()[-4000:].lower()
        build_ok = "error:" not in tail and "failed" not in tail[-500:]

    ma = arm_metrics(arm_a)
    mb = arm_metrics(arm_b)
    ma["_arm_dir"] = arm_a
    mb["_arm_dir"] = arm_b

    flags_a_ok, issues_a = audit_arm_flags(arm_a, False)
    flags_b_ok, issues_b = audit_arm_flags(arm_b, True)

    valid_a = int((ma.get("validation") or {}).get("valid_matches") or 0)
    valid_b = int((mb.get("validation") or {}).get("valid_matches") or 0)

    compare: dict[str, dict[str, Any]] = {}
    cc_a = ma["routes"].get("center_circulation", {})
    cc_b = mb["routes"].get("center_circulation", {})
    compare["center_circulation_sterile"] = {
        "a": cc_a.get("sterile_pct"),
        "b": cc_b.get("sterile_pct"),
        "delta": delta(cc_a.get("sterile_pct"), cc_b.get("sterile_pct")),
    }
    compare["center_recycle"] = {
        "a": ma["inside"].get("center_recycle_count"),
        "b": mb["inside"].get("center_recycle_count"),
        "delta": delta(ma["inside"].get("center_recycle_count"), mb["inside"].get("center_recycle_count")),
    }
    compare["inside_selected"] = {
        "a": ma["inside"].get("inside_selected"),
        "b": mb["inside"].get("inside_selected"),
        "delta": delta(ma["inside"].get("inside_selected"), mb["inside"].get("inside_selected")),
    }
    compare["real_inside"] = {
        "a": ma["inside"].get("real_inside_selected"),
        "b": mb["inside"].get("real_inside_selected"),
        "delta": delta(ma["inside"].get("real_inside_selected"), mb["inside"].get("real_inside_selected")),
    }
    tl_a = ma["inside"].get("target_lane") or {}
    tl_b = mb["inside"].get("target_lane") or {}
    for lane in ("center", "half_space", "wing"):
        compare[f"target_lane_{lane}"] = {
            "a": tl_a.get(lane, 0),
            "b": tl_b.get(lane, 0),
            "delta": delta(tl_a.get(lane, 0), tl_b.get(lane, 0)),
        }
    for pk in ("final_third", "dist_le_35", "dist_le_30"):
        compare[pk] = {
            "a": ma["progress"].get(pk),
            "b": mb["progress"].get(pk),
            "delta": delta(ma["progress"].get(pk), mb["progress"].get(pk)),
        }
    for ok in ("lost", "trap_stagnant", "dangerous", "productive", "sterile", "bad"):
        key = "trap_stagnant_pct" if ok == "trap_stagnant" else f"{ok}_pct"
        compare[ok] = {
            "a": ma["outcomes"].get(key),
            "b": mb["outcomes"].get(key),
            "delta": delta(ma["outcomes"].get(key), mb["outcomes"].get(key)),
        }

    verdict, reasons = ab_verdict(
        ma,
        mb,
        flags_a_ok=flags_a_ok,
        flags_b_ok=flags_b_ok,
        valid_a=valid_a,
        valid_b=valid_b,
        flag_issues_a=issues_a,
        flag_issues_b=issues_b,
        low_sample=low_sample,
        target_per_arm=target,
    )
    behavioral_conclusion = verdict not in ("FAIL_INFRA", "UNDERPOWERED")

    return {
        "ab_root": ab_root,
        "build_log": build_log,
        "build_ok": build_ok,
        "disk_guard": disk_guard,
        "low_sample": low_sample,
        "target_per_arm": target,
        "valid_a": valid_a,
        "valid_b": valid_b,
        "flags_a_ok": flags_a_ok,
        "flags_b_ok": flags_b_ok,
        "flag_issues_a": issues_a,
        "flag_issues_b": issues_b,
        "arm_a": ma,
        "arm_b": mb,
        "compare": compare,
        "verdict": verdict,
        "verdict_reasons": reasons,
        "behavioral_conclusion": behavioral_conclusion,
        "next_step": next_step(verdict),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ab-root", "--batch-root", dest="ab_root", required=True)
    parser.add_argument("--output", default="/tmp/pv_debug/center_inside_selection_preference_ab_confirm.txt")
    args = parser.parse_args()

    data = run_analysis(args.ab_root)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
    print(report)

    summary_path = os.path.join(args.ab_root, "ab_confirm_analysis_summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        slim = {k: v for k, v in data.items() if k not in ("arm_a", "arm_b")}
        slim["arm_a_summary"] = {
            "applied": data["arm_a"]["applied_count"],
            "applied_poss": data["arm_a"]["applied_poss"],
            "valid": data["valid_a"],
        }
        slim["arm_b_summary"] = {
            "applied": data["arm_b"]["applied_count"],
            "applied_poss": data["arm_b"]["applied_poss"],
            "valid": data["valid_b"],
        }
        json.dump(slim, f, indent=2)

    return verdict_exit_code(data["verdict"])


if __name__ == "__main__":
    raise SystemExit(main())
