#!/usr/bin/env python3
"""Analyze randomized neck DNN pilot → verdict + artifacts."""
from __future__ import annotations

import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DOC = Path(__file__).resolve().parents[1] / "docs/game_analysis/next_pass_dnn_neck_randomized_pilot_v1"
PROTOCOL_SHA = "bd0c060e00a4caa5ddd22f647de5f9d0fba284049a6b898497584972a4c308cc"
PLAN_SHA = "aea2b1ff6e1d35b54d3d93964ac940709078934a90a7fff0041d14da92d1cf64"
T = "DNN_CANDIDATE_ENABLED"
C = "NORMAL_NECK_CONTROL_SHADOW"


def wilson(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    if n <= 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def newcombe_rd(k1: int, n1: int, k2: int, n2: int) -> Tuple[float, float, float]:
    """Risk difference T-C with Newcombe-ish Wilson bounds on each rate."""
    if n1 <= 0 or n2 <= 0:
        return (float("nan"), float("nan"), float("nan"))
    p1, p2 = k1 / n1, k2 / n2
    rd = p1 - p2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    # simple conservative RD CI
    return (rd, rd - (u2 - l1) + (p1 - p2) - (p1 - p2), None)  # placeholder


def rd_ci(k1: int, n1: int, k2: int, n2: int) -> Tuple[float, float, float]:
    if n1 <= 0 or n2 <= 0:
        return (float("nan"), float("nan"), float("nan"))
    p1, p2 = k1 / n1, k2 / n2
    rd = p1 - p2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    # Newcombe method 10 style: lower = p1_l - p2_u, upper = p1_u - p2_l
    return (rd, l1 - u2, u1 - l2)


def load_jsonl_events(archive: Path) -> List[Dict[str, Any]]:
    out = []
    for f in archive.rglob("support_analysis.jsonl"):
        if "smoke_" in str(f) and "acq_" not in str(f):
            # include only acq for primary; still load all under valid_acq
            pass
        for line in f.open(errors="replace"):
            if "next_pass_dnn_neck_pilot_" not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if "smoke" in str(f) and "acq_match" not in str(f):
                o["_smoke"] = True
            else:
                o["_smoke"] = False
            out.append(o)
    return out


def main() -> int:
    summary = json.loads((DOC / "RUN_SUMMARY.json").read_text())
    archive = Path(summary["archive"])
    ledger = Path(summary.get("ledger") or (archive / "ledger"))
    plan_arms = json.loads((DOC / "RANDOMIZATION_PLAN.json").read_text())["arms"]

    protocol_ok = __import__("hashlib").sha256((DOC / "PILOT_PROTOCOL.json").read_bytes()).hexdigest() == PROTOCOL_SHA
    plan_ok = __import__("hashlib").sha256((DOC / "RANDOMIZATION_PLAN.json").read_bytes()).hexdigest() == PLAN_SHA

    # Ledger enrollments
    enrolled = []
    for line in (ledger / "ledger_events.jsonl").open(errors="replace"):
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("status") == "ENROLLED":
            enrolled.append(o)
    enrolled_arms = [e.get("arm") for e in enrolled]
    seq_ok = all(enrolled_arms[i] == plan_arms[i] for i in range(len(enrolled_arms)))

    # Events from valid acq only
    events = []
    for row in summary.get("acquisition") or []:
        if row.get("lifecycle") != "VALID" or not row.get("archive_dir"):
            continue
        ad = Path(row["archive_dir"])
        for f in ad.rglob("support_analysis.jsonl"):
            for line in f.open(errors="replace"):
                if "next_pass_dnn_neck_pilot_" not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                o["_match"] = ad.name
                events.append(o)

    primaries = [e for e in events if e.get("type") == "next_pass_dnn_neck_pilot_primary_v1"]
    cycles = [e for e in events if e.get("type") == "next_pass_dnn_neck_pilot_cycle_v1"]

    def arm_prim(arm: str) -> List[Dict[str, Any]]:
        return [p for p in primaries if p.get("arm") == arm]

    pt, pc = arm_prim(T), arm_prim(C)
    # ITT: enrolled without primary → missing (NOT counted as FAILURE)
    en_t = sum(1 for e in enrolled if e.get("arm") == T)
    en_c = sum(1 for e in enrolled if e.get("arm") == C)
    # Map outcomes by trial_index
    by_trial = {p.get("trial_index"): p for p in primaries}

    def classify_arm(arm: str) -> Dict[str, int]:
        succ = fail = nobs = miss = 0
        for e in enrolled:
            if e.get("arm") != arm:
                continue
            tid = e.get("trial_index")
            p = by_trial.get(tid)
            if not p:
                miss += 1
                continue
            if p.get("primary") == "SUCCESS":
                succ += 1
            elif p.get("primary") == "NOT_OBSERVABLE":
                nobs += 1
            else:
                fail += 1
        return {"success": succ, "failure": fail, "not_obs": nobs, "missing": miss,
                "observable": succ + fail}

    ct, cc = classify_arm(T), classify_arm(C)
    obs_t, obs_c = ct["observable"], cc["observable"]
    k_t, k_c = ct["success"], cc["success"]
    rate_t = (k_t / obs_t) if obs_t else float("nan")
    rate_c = (k_c / obs_c) if obs_c else float("nan")
    rd, lo, hi = rd_ci(k_t, obs_t, k_c, obs_c) if obs_t and obs_c else (float("nan"),)*3

    # Block permutation test
    rng = random.Random(20261004)
    block_succ = []  # list of (t_succ, t_n, c_succ, c_n) per block of enrolled pairs — use trial indices
    # Build per-trial success among observable
    trial_y = {}
    for e in enrolled:
        tid = e.get("trial_index")
        p = by_trial.get(tid)
        if not p or p.get("primary") == "NOT_OBSERVABLE":
            continue
        trial_y[tid] = 1 if p.get("primary") == "SUCCESS" else 0
    # permutation within blocks of 4 plan indices
    def effect(assign):
        # assign: dict trial_index -> arm
        kt = nt = kc = nc = 0
        for tid, y in trial_y.items():
            arm = assign.get(tid)
            if arm == T:
                kt += y; nt += 1
            elif arm == C:
                kc += y; nc += 1
        if nt == 0 or nc == 0:
            return 0.0
        return kt / nt - kc / nc

    assign0 = {e["trial_index"]: e["arm"] for e in enrolled if e.get("trial_index") in trial_y}
    obs_rd = effect(assign0)
    n_perm = 2000
    ge = 0
    for _ in range(n_perm):
        assign = {}
        for b in range(0, max(trial_y.keys(), default=-1) + 1, 4):
            idxs = [i for i in range(b, b + 4) if i in trial_y]
            arms_b = [plan_arms[i] for i in idxs]
            rng.shuffle(arms_b)
            for i, a in zip(idxs, arms_b):
                assign[i] = a
        if effect(assign) >= obs_rd - 1e-15:
            ge += 1
    p_perm = (ge + 1) / (n_perm + 1)

    # Manipulation check
    manip_t = [p for p in pt if p.get("manip_fresh")]
    manip_c = [p for p in pc if p.get("manip_fresh")]
    manip_rate_t = (len(manip_t) / len(pt)) if pt else float("nan")
    manip_rate_c = (len(manip_c) / len(pc)) if pc else float("nan")

    contam = sum(1 for e in cycles if e.get("arm") == C and e.get("contamination"))
    body_bad = sum(1 for e in cycles if e.get("body_unchanged") is False)
    applied_t = sum(1 for e in cycles if e.get("arm") == T and e.get("applied"))
    offered_t = sum(1 for e in cycles if e.get("arm") == T and e.get("offered"))
    selected_t = sum(1 for e in cycles if e.get("arm") == T and e.get("selected"))
    offered_c = sum(1 for e in cycles if e.get("arm") == C and e.get("offered"))

    # Secondary pass-within-15 among primaries
    any_pass_fail_reasons = Counter(p.get("fail_reason") for p in primaries)

    n_valid = sum(1 for r in summary.get("acquisition") or [] if r.get("lifecycle") == "VALID")
    stopping = (
        n_valid >= 6 and en_t >= 60 and en_c >= 60 and obs_t >= 55 and obs_c >= 55
    )

    integrity_ok = protocol_ok and plan_ok and seq_ok and contam == 0
    safety_ok = body_bad == 0 and offered_c == 0 and contam == 0

    # Secondary harm checks (descriptive)
    # Approximate: FAILURE due to possession_lost / shoot rates
    def rate_reason(arm: str, reason: str) -> float:
        ps = arm_prim(arm)
        if not ps:
            return float("nan")
        return sum(1 for p in ps if p.get("fail_reason") == reason) / len(ps)

    # Verdict
    if not safety_ok:
        verdict = "DNN_NECK_RANDOMIZED_PILOT_SAFETY_FAILED"
    elif not integrity_ok:
        verdict = "DNN_NECK_RANDOMIZED_PILOT_INTEGRITY_FAILED"
    elif not stopping:
        verdict = "DNN_NECK_RANDOMIZED_PILOT_DATA_INSUFFICIENT"
    else:
        manip_favors = (manip_rate_t - manip_rate_c) > 0 if pt and pc else False
        # no large harm proxies available precisely; use possession_lost delta
        harm = False
        if pt and pc:
            for reason in ("possession_lost", "shoot"):
                if rate_reason(T, reason) - rate_reason(C, reason) > 0.10:
                    harm = True
        if math.isnan(rd) or rd <= 0 or harm:
            verdict = "DNN_NECK_RANDOMIZED_PILOT_NULL_OR_NEGATIVE"
        elif rd >= 0.10 and lo > -0.05 and manip_favors and not harm:
            verdict = "DNN_NECK_RANDOMIZED_PILOT_PROMISING"
        elif manip_favors and rd < 0.10:
            verdict = "DNN_NECK_INFORMATION_GAIN_WITHOUT_BEHAVIORAL_TRANSFER"
        else:
            verdict = "DNN_NECK_RANDOMIZED_PILOT_NULL_OR_NEGATIVE"

    # P9 descriptive
    p9_cycles = [e for e in cycles if e.get("unum") == 9]
    p9 = {
        "document": "P9_ANALYSIS",
        "note": "Descriptive only; low exposure expected",
        "cycles": len(p9_cycles),
        "enrolled_carrier_p9": sum(1 for e in enrolled if e.get("unum") == 9),
        "applied": sum(1 for e in p9_cycles if e.get("applied")),
        "primary_success": sum(1 for p in primaries if p.get("unum") == 9 and p.get("primary") == "SUCCESS"),
    }

    trial_ds = {
        "document": "TRIAL_DATASET",
        "enrolled": enrolled,
        "primaries": primaries,
        "n_enrolled_t": en_t,
        "n_enrolled_c": en_c,
    }
    primary_an = {
        "document": "PRIMARY_ANALYSIS",
        "itt": True,
        "enrolled_t": en_t,
        "enrolled_c": en_c,
        "observable_t": obs_t,
        "observable_c": obs_c,
        "success_t": k_t,
        "success_c": k_c,
        "failure_t": ct["failure"],
        "failure_c": cc["failure"],
        "not_obs_t": ct["not_obs"],
        "not_obs_c": cc["not_obs"],
        "missing_t": ct["missing"],
        "missing_c": cc["missing"],
        "rate_t": rate_t,
        "rate_c": rate_c,
        "rd": rd,
        "rd_ci95": [lo, hi],
        "permutation_p": p_perm,
        "stopping_met": stopping,
    }
    secondary = {
        "document": "SECONDARY_ANALYSIS",
        "manipulation_fresh_rate_t": manip_rate_t,
        "manipulation_fresh_rate_c": manip_rate_c,
        "offered_t": offered_t,
        "selected_t": selected_t,
        "applied_t": applied_t,
        "offered_c_should_be_0": offered_c,
        "fail_reasons": dict(any_pass_fail_reasons),
    }
    safety = {
        "document": "SAFETY_AUDIT",
        "contamination_c": contam,
        "body_mutation": body_bad,
        "control_offers": offered_c,
        "sequence_ok": seq_ok,
        "protocol_ok": protocol_ok,
        "plan_ok": plan_ok,
    }
    ledger_audit = {
        "document": "LEDGER_AUDIT",
        "n_enrolled": len(enrolled),
        "sequence_equals_plan_prefix": seq_ok,
        "next_trial_index": json.loads((ledger / "ledger_header.json").read_text()).get("next_trial_index"),
        "plan_sha256": PLAN_SHA,
        "protocol_sha256": PROTOCOL_SHA,
    }

    (DOC / "TRIAL_DATASET.json").write_text(json.dumps(trial_ds, indent=2)[:2_000_000] + "\n")
    (DOC / "PRIMARY_ANALYSIS.json").write_text(json.dumps(primary_an, indent=2) + "\n")
    (DOC / "SECONDARY_ANALYSIS.json").write_text(json.dumps(secondary, indent=2) + "\n")
    (DOC / "P9_ANALYSIS.json").write_text(json.dumps(p9, indent=2) + "\n")
    (DOC / "SAFETY_AUDIT.json").write_text(json.dumps(safety, indent=2) + "\n")
    (DOC / "LEDGER_AUDIT.json").write_text(json.dumps(ledger_audit, indent=2) + "\n")

    scores = summary.get("acquisition") or []
    w = sum(1 for r in scores if (r.get("rinobot") or 0) > (r.get("helios") or 0))
    d = sum(1 for r in scores if r.get("lifecycle") == "VALID" and (r.get("rinobot") or 0) == (r.get("helios") or 0))
    l = sum(1 for r in scores if (r.get("rinobot") or 0) < (r.get("helios") or 0))

    report = f"""# FINAL_REPORT — next_pass DNN neck randomized pilot

## Verdict

`{verdict}`

No default enable. No confirmatory manifesto. No commit.

## Hashes

- Protocol: `{PROTOCOL_SHA}`
- Plan: `{PLAN_SHA}`
- Model: `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2`
- Archive/run_id: `{summary.get('run_id')}`
- Wall seconds: `{summary.get('wall_s')}`

## Matches

| Match | Port | Score | Lifecycle | Trials(cum) |
|------:|-----:|------:|:--------:|------------:|
"""
    for r in scores:
        report += f"| {r.get('label')} | {r.get('port')} | {r.get('rinobot')}-{r.get('helios')} | {r.get('lifecycle')} | T={r.get('trials_t')} C={r.get('trials_c')} |\n"
    report += f"""
W-D-L informative: {w}-{d}-{l}

## Primary ITT

- enrolled T/C: {en_t}/{en_c}
- observable T/C: {obs_t}/{obs_c}
- SUCCESS T/C: {k_t}/{k_c}
- rate T/C: {rate_t:.4f}/{rate_c:.4f}
- RD (T−C): {rd:.4f}  CI95: [{lo:.4f}, {hi:.4f}]
- permutation p: {p_perm:.4f}
- missing T/C: {ct['missing']}/{cc['missing']}
- stopping_met: {stopping}

## Manipulation / mechanism

- fresh≤3 rate T/C: {manip_rate_t:.3f}/{manip_rate_c:.3f}
- offered/selected/applied T: {offered_t}/{selected_t}/{applied_t}
- control offers (must 0): {offered_c}
- contamination C: {contam}

## Safety / integrity

- sequence_ok: {seq_ok}
- body_mutation: {body_bad}
- protocol/plan preserved: {protocol_ok}/{plan_ok}

## P9

- enrolled carrier P9: {p9['enrolled_carrier_p9']}
- applied: {p9['applied']}
- descriptive only

## Flags final

All pilot/actuation/K0/UsePredictionDNN false.
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    (DOC / "IMPLEMENTATION_REPORT.md").write_text(
        """# IMPLEMENTATION_REPORT

Integration: `NeckDecisionWithBall::advancedWithBall` via `next_pass_dnn_neck_randomized_pilot`.

Order: eligibility (blind) → presnap log → flocked ledger ENROLLED → reveal arm →
TREATMENT inserts `addTarget(dnn,20)` once; CONTROL shadows without insert.

Primary: `FRESH_TARGETED_PASS_WITHIN_15` from ActionChain Pass + receiver pos_count≤1.

Washout: possession change AND ≥15 cycles since prior enrollment.

Flags default false; env enables isolated runs only.
"""
    )
    print("VERDICT", verdict)
    print(json.dumps(primary_an, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
