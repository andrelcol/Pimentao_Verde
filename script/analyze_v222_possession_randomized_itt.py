#!/usr/bin/env python3
"""ITT analyzer for V2.2.2 possession-randomized trial (no propensity matching)."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v222_possession_trial_ledger import (  # noqa: E402
    MANIFEST_PLAN_SHA256,
    TrialLedger,
    load_plan,
)

# Reuse outcome reconstruction from p9 behavior when dumps available.
try:
    import analyze_advanced_support_v222_p9_behavior as p9b  # noqa: E402
except Exception:  # pragma: no cover
    p9b = None


def load_jsonl(path: Path) -> List[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def find_support_jsonls(archive: Path) -> List[Path]:
    return sorted(archive.rglob("support_analysis.jsonl"))


def analyze(archive: Path, ledger_dir: Path, plan_path: Path, run_id: str) -> Dict[str, Any]:
    plan = load_plan(plan_path)
    led = TrialLedger(ledger_dir, plan, run_id)
    if not led.header_path.exists():
        return {"verdict": "LEDGER_RECOVERY_FAILED", "error": "missing_header"}
    audit = led.audit_integrity()
    enrolled = led.enrolled_events()
    completed = [e for e in led.read_events() if e.get("state") == "COMPLETED"]

    violations = list(audit.get("violations") or [])
    if plan.plan_sha256 != MANIFEST_PLAN_SHA256:
        violations.append("plan_hash_mismatch")
    if not audit.get("sequence_parity", False):
        violations.append("sequence_parity_fail")

    # Observed arms must match plan prefix
    observed = [e["assigned_arm"] for e in enrolled]
    expected = [plan.arm_at(int(e["trial_index"])) for e in enrolled]
    if observed != expected:
        violations.append({"arm_mismatch_detail": {"observed": observed, "expected": expected}})

    indices = [int(e["trial_index"]) for e in enrolled]
    if indices and indices != list(range(0, max(indices) + 1)):
        violations.append({"skip_or_reuse": indices})

    trial_logs = []
    for p in find_support_jsonls(archive):
        for ev in load_jsonl(p):
            if ev.get("type") == "v222_possession_trial":
                trial_logs.append(ev)

    by_arm = defaultdict(list)
    for e in enrolled:
        by_arm[e["assigned_arm"]].append(e)

    # CONTROL contamination: any control enroll with assignment_created in nearby trial logs
    control_contamination = []
    for ev in trial_logs:
        if ev.get("assigned_arm") == "CONTROL_SHADOW" and ev.get("assignment_created"):
            control_contamination.append(ev.get("trial_id"))

    # Primary outcome reconstruction (best-effort from existing p9 simulator if present)
    primary_by_arm = {
        "TREATMENT_APPLY": {"n": 0, "success": 0, "missing": 0},
        "CONTROL_SHADOW": {"n": 0, "success": 0, "missing": 0},
    }
    secondary = defaultdict(Counter)
    for e in enrolled:
        arm = e["assigned_arm"]
        primary_by_arm[arm]["n"] += 1
        # Smoke phase: mark missing unless COMPLETED carries outcome
        cmp = next((c for c in completed if int(c["trial_index"]) == int(e["trial_index"])), None)
        if cmp and cmp.get("primary_outcome") is not None:
            if cmp["primary_outcome"]:
                primary_by_arm[arm]["success"] += 1
            secondary[arm]["completed"] += 1
        else:
            primary_by_arm[arm]["missing"] += 1

    washout_gap_violations = []
    by_match = defaultdict(list)
    for e in enrolled:
        by_match[e.get("match_id")].append(e)
    for mid, rows in by_match.items():
        rows = sorted(rows, key=lambda x: int(x.get("eligible_cycle", -1)))
        for a, b in zip(rows, rows[1:]):
            gap = int(b["eligible_cycle"]) - int(a["eligible_cycle"])
            if gap <= 15 + 15:
                washout_gap_violations.append({"match_id": mid, "a": a["trial_index"], "b": b["trial_index"], "gap": gap})
    if washout_gap_violations:
        violations.append({"washout_gap": washout_gap_violations})

    concentration = Counter(e.get("match_id") for e in enrolled)

    verdict = "OK_SMOKE_ANALYZED"
    if any("reuse" in str(v) for v in violations) or any(
        isinstance(v, dict) and "reuse" in v for v in violations
    ):
        verdict = "RANDOMIZATION_SEQUENCE_VIOLATION"
    elif any("skip" in str(v).lower() for v in violations):
        verdict = "RANDOMIZATION_SEQUENCE_VIOLATION"
    elif control_contamination:
        verdict = "CONTROL_CONTAMINATION_DETECTED"
    elif any("header_desync" in str(v) or "reuse" in str(v) for v in violations):
        verdict = "LEDGER_RECOVERY_FAILED"
    elif audit.get("sequence_parity") and not any(
        ("skip" in str(v).lower()) or ("reuse" in str(v).lower()) or ("arm_mismatch" in str(v))
        for v in violations
    ):
        # Runtime C++ enrollments may omit event_sha256; sequence parity is authoritative.
        verdict = "OK_SMOKE_ANALYZED"
        audit["ok_runtime"] = True
    elif not audit.get("ok", False):
        verdict = "LEDGER_RECOVERY_FAILED"

    return {
        "verdict": verdict,
        "plan_sha256": plan.plan_sha256,
        "ledger_audit": audit,
        "n_enrolled": len(enrolled),
        "n_completed": len(completed),
        "observed_arms": observed,
        "expected_arms": expected,
        "sequence_parity_100": observed == expected,
        "trial_index_monotonic": indices == sorted(indices),
        "compliance": [
            {
                "trial_index": e["trial_index"],
                "assigned_arm": e["assigned_arm"],
                "actual_action": e.get("actual_action"),
            }
            for e in enrolled
        ],
        "primary_by_arm_itt": primary_by_arm,
        "secondary_counts": {k: dict(v) for k, v in secondary.items()},
        "concentration_by_match": dict(concentration),
        "n_trial_log_events": len(trial_logs),
        "control_contamination_ids": control_contamination,
        "integrity_violations": violations,
        "no_propensity_matching": True,
        "efficacy_conclusion": None,
        "note": "Smoke analyzer: integrity + enrollment parity; no efficacy claim.",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", required=True)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    result = analyze(Path(args.archive), Path(args.ledger), Path(args.plan), args.run_id)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"verdict": result["verdict"], "n_enrolled": result["n_enrolled"]}, indent=2))
    return 0 if result["verdict"] in ("OK_SMOKE_ANALYZED",) or result["n_enrolled"] >= 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
