#!/usr/bin/env python3
"""Finalize V2.2.2 possession-randomized acquisition: ITT analysis + artifacts."""
from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v222_possession_trial_ledger import TrialLedger, load_plan  # noqa: E402
from checkpoint_v222_possession_randomized import (  # noqa: E402
    build_episode_from_enroll,
    find_rcg,
    newcombe_rd_ci,
    permutation_p,
    washout_gaps,
    audit_control_contamination,
    resolve_match_dir,
)
import analyze_advanced_support_v222_p9_behavior as p9b  # noqa: E402


def loadj(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def map_verdict(
    *,
    hard_fail: str,
    n_t_obs: int,
    n_c_obs: int,
    missingness: float,
    matches_both: int,
    rd: Optional[float],
    ci_lo: Optional[float],
    ci_hi: Optional[float],
    perm_p: Optional[float],
    mde: float,
    manifest: dict,
) -> str:
    if hard_fail == "REFEREE_VALIDITY_FAILED":
        return "REFEREE_VALIDITY_FAILED"
    if hard_fail == "CONTROL_CONTAMINATION_DETECTED":
        return "CONTROL_CONTAMINATION_DETECTED"
    if hard_fail == "RANDOMIZATION_INTEGRITY_FAILED":
        return "RANDOMIZATION_INTEGRITY_FAILED"
    di = manifest["analysis"]["data_insufficient_if"]
    # Observable primaries <20 per arm OR <8 matches with both OR missingness >30%
    if n_t_obs < 20 or n_c_obs < 20 or matches_both < 8 or missingness > 0.30:
        return "RANDOMIZED_BEHAVIORAL_DATA_INSUFFICIENT"
    if rd is None or ci_lo is None or ci_hi is None:
        return "RANDOMIZED_BEHAVIORAL_DATA_INSUFFICIENT"
    # positive_effect_if: ITT RD >= +0.15 and permutation two-sided p<=0.05 and CI excludes 0
    if rd >= mde and perm_p is not None and perm_p <= 0.05 and ci_lo > 0:
        return "BEHAVIORAL_EFFECT_CONFIRMED"
    # null_effect_if: RD within [-0.05,+0.05] with CI entirely inside [-0.10,+0.10]
    if abs(rd) <= 0.05 and ci_lo >= -0.10 and ci_hi <= 0.10:
        return "NO_EVIDENCE_OF_BEHAVIORAL_EFFECT"
    # practically relevant not confirmed: point estimate < MDE or CI includes values below MDE interest
    if rd < mde or ci_hi < mde:
        return "PRACTICALLY_RELEVANT_EFFECT_NOT_CONFIRMED"
    return "PRACTICALLY_RELEVANT_EFFECT_NOT_CONFIRMED"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--acquire-root", type=Path, required=True)
    ap.add_argument("--ledger", type=Path, required=True)
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--persist", type=Path, required=True)
    ap.add_argument("--checkpoints", type=Path, required=True)
    ap.add_argument("--final-reason", default="")
    ap.add_argument("--hard-fail", default="")
    ap.add_argument("--matches-run", type=int, default=0)
    ap.add_argument("--doc-dir", type=Path, required=True)
    args = ap.parse_args()

    manifest = loadj(args.manifest)
    analysis_m = loadj(Path("docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json"))
    plan = load_plan(args.plan)
    led = TrialLedger(args.ledger, plan, args.run_id)
    enrolled = led.enrolled_events()
    audit = led.audit_integrity()

    # Reconstruct all outcomes
    outcomes = []
    episodes = []
    for e in enrolled:
        md = resolve_match_dir(args.acquire_root, e)
        mid = e.get("match_id", "")
        if not md:
            outcomes.append(
                {
                    "trial_index": e["trial_index"],
                    "assigned_arm": e["assigned_arm"],
                    "primary_observable": False,
                    "REAL_OPTION_PERSISTED_GE_2": None,
                    "class": "H_NOT_OBSERVABLE",
                    "missing": True,
                    "missing_reason": "match_dir_not_resolved",
                }
            )
            continue
        ep = build_episode_from_enroll(e, md, analysis_m)
        episodes.append(ep)
        if not ep or ep.get("build_error"):
            outcomes.append(
                {
                    "trial_index": e["trial_index"],
                    "assigned_arm": e["assigned_arm"],
                    "match_id": mid,
                    "primary_observable": False,
                    "REAL_OPTION_PERSISTED_GE_2": None,
                    "class": "H_NOT_OBSERVABLE",
                    "missing": True,
                }
            )
            continue
        sim = p9b.simulate_episode(ep, analysis_m, is_shadow=(e["assigned_arm"] == "CONTROL_SHADOW"))
        observable = bool(ep.get("post15_ok")) and sim.get("class") != "H_NOT_OBSERVABLE"
        min_d = sim.get("min_runner_target_dist")
        approached = isinstance(min_d, (int, float)) and min_d <= 5.0
        outcomes.append(
            {
                "trial_index": e["trial_index"],
                "assigned_arm": e["assigned_arm"],
                "match_id": mid,
                "possession_id": e.get("possession_id"),
                "runner_unum": e.get("runner_unum"),
                "eligible_cycle": e.get("eligible_cycle"),
                "primary_observable": observable,
                "REAL_OPTION_PERSISTED_GE_2": bool(sim.get("ANY_REAL_PASS_OPTION_CREATED")) if observable else None,
                "class": sim.get("class"),
                "approached": approached,
                "RUNNER_REACHED_USEFUL_REGION": sim.get("RUNNER_REACHED_USEFUL_REGION"),
                "ANY_REAL_PASS_OPTION_CREATED": sim.get("ANY_REAL_PASS_OPTION_CREATED"),
                "OPTION_LIFETIME": sim.get("OPTION_LIFETIME"),
                "passed_to_runner": sim.get("passed_to_runner"),
                "POSSESSION_PROGRESSION": sim.get("POSSESSION_PROGRESSION"),
                "F_OPTION_USED_AND_PROGRESSED": sim.get("class") == "F_OPTION_USED_AND_PROGRESSED",
                "min_runner_target_dist": min_d,
                "first_option_cycle_offset": sim.get("first_option_cycle_offset"),
                "missing": not observable,
                "censor_reason": sim.get("censor_reason"),
            }
        )

    observed_arms = [e["assigned_arm"] for e in enrolled]
    expected_arms = [plan.arm_at(int(e["trial_index"])) for e in enrolled]
    seq_ok = observed_arms == expected_arms

    # Contamination across all matches
    contam = []
    for p in args.acquire_root.rglob("match_*"):
        if p.is_dir() and find_rcg(p):
            contam.extend(audit_control_contamination(p))

    wash = washout_gaps(enrolled)

    hard_fail = args.hard_fail.strip()
    if contam and not hard_fail:
        hard_fail = "CONTROL_CONTAMINATION_DETECTED"
    if (not seq_ok or wash) and not hard_fail:
        hard_fail = "RANDOMIZATION_INTEGRITY_FAILED"

    yt = [bool(o["REAL_OPTION_PERSISTED_GE_2"]) for o in outcomes if o.get("primary_observable") and o["assigned_arm"] == "TREATMENT_APPLY"]
    yc = [bool(o["REAL_OPTION_PERSISTED_GE_2"]) for o in outcomes if o.get("primary_observable") and o["assigned_arm"] == "CONTROL_SHADOW"]
    n_t_obs, n_c_obs = len(yt), len(yc)
    s_t, s_c = sum(yt), sum(yc)
    rate_t = s_t / n_t_obs if n_t_obs else None
    rate_c = s_c / n_c_obs if n_c_obs else None
    rd, ci_lo, ci_hi = (None, None, None)
    if n_t_obs and n_c_obs:
        rd, ci_lo, ci_hi = newcombe_rd_ci(s_t, n_t_obs, s_c, n_c_obs)
    perm_p = permutation_p(yt, yc, observed_arms) if yt and yc else None

    missing_n = sum(1 for o in outcomes if o.get("missing"))
    missingness = (missing_n / len(outcomes)) if outcomes else 1.0

    arms_by_match: Dict[str, set] = defaultdict(set)
    for e in enrolled:
        arms_by_match[str(e.get("match_id"))].add(e["assigned_arm"])
    matches_both = sum(1 for a in arms_by_match.values() if "TREATMENT_APPLY" in a and "CONTROL_SHADOW" in a)
    dry = args.matches_run - len(arms_by_match)

    class_counts = Counter(o.get("class") for o in outcomes)
    secondary = {
        "approached": Counter(),
        "reached": Counter(),
        "real_option": Counter(),
        "persisted_ge2": Counter(),
        "pass_to_runner": Counter(),
        "used_and_progressed": Counter(),
    }
    for o in outcomes:
        arm = o["assigned_arm"]
        if o.get("approached"):
            secondary["approached"][arm] += 1
        if o.get("RUNNER_REACHED_USEFUL_REGION"):
            secondary["reached"][arm] += 1
        if o.get("ANY_REAL_PASS_OPTION_CREATED"):
            secondary["real_option"][arm] += 1
        if o.get("REAL_OPTION_PERSISTED_GE_2"):
            secondary["persisted_ge2"][arm] += 1
        if o.get("passed_to_runner"):
            secondary["pass_to_runner"][arm] += 1
        if o.get("F_OPTION_USED_AND_PROGRESSED"):
            secondary["used_and_progressed"][arm] += 1

    mde = float(manifest["hypothesis"]["practical_mde_absolute"])
    verdict = map_verdict(
        hard_fail=hard_fail,
        n_t_obs=n_t_obs,
        n_c_obs=n_c_obs,
        missingness=missingness,
        matches_both=matches_both,
        rd=rd,
        ci_lo=ci_lo,
        ci_hi=ci_hi,
        perm_p=perm_p,
        mde=mde,
        manifest=manifest,
    )

    out = args.persist / "acquire"
    out.mkdir(parents=True, exist_ok=True)

    enrollment_dataset = enrolled
    (out / "enrollment_dataset.json").write_text(json.dumps(enrollment_dataset, indent=2) + "\n")
    (out / "itt_episode_dataset.json").write_text(json.dumps({"episodes": episodes, "outcomes": outcomes}, indent=2, default=str) + "\n")
    (out / "randomization_audit.json").write_text(
        json.dumps(
            {
                "sequence_parity_100": seq_ok,
                "observed_arms": observed_arms,
                "expected_arms": expected_arms,
                "ledger_audit": audit,
                "washout_violations": wash,
                "plan_sha256": plan.plan_sha256,
            },
            indent=2,
            default=str,
        )
        + "\n"
    )
    (out / "compliance_report.json").write_text(
        json.dumps(
            {
                "note": "actual_action often PENDING in ENROLLED rows; trial logs are authoritative for apply vs shadow",
                "control_contamination": contam,
                "n_enrolled": len(enrolled),
            },
            indent=2,
        )
        + "\n"
    )
    primary = {
        "name": "REAL_OPTION_PERSISTED_GE_2",
        "itt": True,
        "n_treatment_observable": n_t_obs,
        "n_control_observable": n_c_obs,
        "success_treatment": s_t,
        "success_control": s_c,
        "rate_treatment": rate_t,
        "rate_control": rate_c,
        "rd_absolute": rd,
        "rd_ci95_wald": [ci_lo, ci_hi],
        "permutation_p_two_sided": perm_p,
        "mde_absolute": mde,
        "rd_minus_mde": (rd - mde) if rd is not None else None,
    }
    (out / "primary_outcome.json").write_text(json.dumps(primary, indent=2) + "\n")
    (out / "secondary_outcomes.json").write_text(
        json.dumps({k: dict(v) for k, v in secondary.items()}, indent=2) + "\n"
    )
    (out / "sensitivity_analysis.json").write_text(
        json.dumps(
            {
                "missingness": missingness,
                "missing_n": missing_n,
                "complete_case_primary": primary,
                "missing_as_failure": {
                    "note": "Treat non-observable as primary failure",
                    "rate_t": (s_t / max(1, sum(1 for o in outcomes if o["assigned_arm"] == "TREATMENT_APPLY"))),
                    "rate_c": (s_c / max(1, sum(1 for o in outcomes if o["assigned_arm"] == "CONTROL_SHADOW"))),
                },
            },
            indent=2,
        )
        + "\n"
    )

    summary = {
        "run_id": args.run_id,
        "verdict": verdict,
        "final_reason": args.final_reason,
        "hard_fail": hard_fail or None,
        "matches_run": args.matches_run,
        "dry_matches_approx": max(0, dry),
        "trials_treatment": sum(1 for e in enrolled if e["assigned_arm"] == "TREATMENT_APPLY"),
        "trials_control": sum(1 for e in enrolled if e["assigned_arm"] == "CONTROL_SHADOW"),
        "observable_primaries_T": n_t_obs,
        "observable_primaries_C": n_c_obs,
        "matches_with_both_arms": matches_both,
        "sequence_parity_100": seq_ok,
        "control_contamination_n": len(contam),
        "washout_violations_n": len(wash),
        "primary": primary,
        "class_counts": dict(class_counts),
        "concentration_by_match": dict(Counter(e.get("match_id") for e in enrolled)),
        "stopping_rule": manifest["analysis"]["stopping_rule"],
        "archive": str(args.persist),
    }
    (out / "final_summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")

    # FINAL_REPORT.md
    report = args.doc_dir / "FINAL_REPORT.md"
    lines = [
        "# V2.2.2 possession-randomized trial — FINAL REPORT",
        "",
        f"**Verdict:** `{verdict}`",
        "",
        f"- run_id: `{args.run_id}`",
        f"- archive: `{args.persist}`",
        f"- matches_run: {args.matches_run}",
        f"- dry_matches_approx: {max(0, dry)}",
        f"- trials T/C enrolled: {summary['trials_treatment']}/{summary['trials_control']}",
        f"- observable primaries T/C: {n_t_obs}/{n_c_obs}",
        f"- matches with both arms: {matches_both}",
        f"- stopping: {args.final_reason}",
        f"- hard_fail: {hard_fail or 'none'}",
        f"- sequence parity: {seq_ok}",
        f"- control contamination events: {len(contam)}",
        f"- washout violations: {len(wash)}",
        "",
        "## Primary outcome (ITT, complete-case)",
        "",
        f"- name: `REAL_OPTION_PERSISTED_GE_2`",
        f"- rate_T: {rate_t}",
        f"- rate_C: {rate_c}",
        f"- RD (T−C): {rd}",
        f"- Wald 95% CI: [{ci_lo}, {ci_hi}]",
        f"- permutation p (two-sided): {perm_p}",
        f"- MDE: +{mde} absolute",
        f"- RD − MDE: {(rd - mde) if rd is not None else None}",
        "",
        "## Classes",
        "",
        "```",
        json.dumps(dict(class_counts), indent=2),
        "```",
        "",
        "## Recommendation",
        "",
    ]
    if verdict == "BEHAVIORAL_EFFECT_CONFIRMED":
        lines.append("Effect meets pre-registered positive criteria including MDE; consider enabling path under separate rollout gate.")
    elif verdict == "NO_EVIDENCE_OF_BEHAVIORAL_EFFECT":
        lines.append("Point estimate and CI consistent with near-null; do not enable V222 by default on this evidence.")
    elif verdict == "PRACTICALLY_RELEVANT_EFFECT_NOT_CONFIRMED":
        lines.append("Signal may exist but does not clear the +15pp practical MDE bar; keep V222 default-off.")
    elif verdict == "RANDOMIZED_BEHAVIORAL_DATA_INSUFFICIENT":
        lines.append("Insufficient observable ITT sample under pre-registered minima; do not claim effect.")
    else:
        lines.append("Integrity/lifecycle failure; do not interpret as behavioral evidence.")
    lines.append("")
    report.write_text("\n".join(lines))
    shutil.copy2(report, out / "FINAL_REPORT.md")

    print(json.dumps({"verdict": verdict, "primary": primary, "summary": summary}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
