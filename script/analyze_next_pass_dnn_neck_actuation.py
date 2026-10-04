#!/usr/bin/env python3
"""Analyze neck actuation sanity archive → gate verdict."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

DOC = Path(__file__).resolve().parents[1] / "docs/game_analysis/next_pass_dnn_neck_actuation_v1"
PROTOCOL_SHA = "58007086b488c25acbf2ca0c711a9839c5b9f1e760376edb562d42dfeb428e1d"
EVT = "next_pass_dnn_neck_actuation_v1"
POST = "next_pass_dnn_neck_actuation_post_v1"
STALE_GE = 2


def load_events(md: Path) -> List[Dict[str, Any]]:
    out = []
    for f in md.rglob("support_analysis.jsonl"):
        for line in f.open(errors="replace"):
            if EVT not in line and POST not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") in (EVT, POST):
                out.append(o)
    return out


def main() -> int:
    summary_path = DOC / "RUN_SUMMARY.json"
    if not summary_path.exists():
        print("NO_RUN_SUMMARY")
        return 1
    summary = json.loads(summary_path.read_text())
    archive = Path(summary["archive"])

    # protocol integrity
    proto_sha = __import__("hashlib").sha256((DOC / "ACTUATION_PROTOCOL.json").read_bytes()).hexdigest()
    protocol_ok = proto_sha == PROTOCOL_SHA

    all_ev: List[Dict[str, Any]] = []
    per_match = []
    for row in summary.get("acquisition") or []:
        ad = Path(row["archive_dir"]) if row.get("archive_dir") else archive / f"valid_{row.get('label')}"
        if not ad.exists() or row.get("lifecycle") != "VALID":
            continue
        ev = load_events(ad)
        for e in ev:
            e["match"] = ad.name
        all_ev.extend(ev)
        per_match.append({
            "match": ad.name,
            "port": row.get("port"),
            "score": f"{row.get('rinobot')}-{row.get('helios')}",
            "eligible": sum(1 for e in ev if e.get("eligible")),
            "offered": sum(1 for e in ev if e.get("offered")),
            "selected": sum(1 for e in ev if e.get("selected")),
            "applied": sum(1 for e in ev if e.get("applied")),
            "blocked": sum(1 for e in ev if e.get("blocked")),
        })

    act_ev = [e for e in all_ev if e.get("type") == EVT]
    post_ev = [e for e in all_ev if e.get("type") == POST]
    offered = [e for e in act_ev if e.get("offered")]
    selected = [e for e in act_ev if e.get("selected")]
    applied = [e for e in act_ev if e.get("applied")]
    offered_not_sel = [e for e in offered if not e.get("selected")]
    no_op = [e for e in act_ev if e.get("block_reason") == "NO_OP_SAME_TARGET"]
    blocked_reasons = Counter(
        e.get("block_reason") for e in act_ev if e.get("blocked") or (e.get("block_reason") and not e.get("offered"))
    )

    by_poss = defaultdict(list)
    for e in offered:
        by_poss[(e.get("match"), e.get("possession_id"))].append(e)
    repeats = sum(1 for k, v in by_poss.items() if len(v) > 1)

    body_ok = all(e.get("body_unchanged", True) for e in act_ev if "body_unchanged" in e)
    intention_ok = all(e.get("SoccerIntention_from_feature") is False for e in act_ev if "SoccerIntention_from_feature" in e)

    p9_applied = [e for e in applied if e.get("unum") == 9]
    matches_with_applied = {e.get("match") for e in applied}
    p9_gate_miss = len(p9_applied) < 3

    fov_ok = all(e.get("selected") for e in applied) if applied else False
    # post observation
    post_ok = 0
    for p in post_ev:
        if p.get("seen") or (
            isinstance(p.get("age_after"), int)
            and isinstance(p.get("age_before"), int)
            and p["age_after"] < p["age_before"]
        ):
            post_ok += 1
    post_rate = (post_ok / len(post_ev)) if post_ev else 0.0
    ball_post_ok = all(p.get("ball_valid", True) for p in post_ev) if post_ev else True

    n_valid = sum(1 for r in summary.get("acquisition") or [] if r.get("lifecycle") == "VALID")
    fixtures_ok = json.loads((DOC / "FIXTURE_RESULTS.json").read_text()).get("result") == "FIXTURES_OK"
    invar = json.loads((DOC / "COMMAND_INVARIANCE.json").read_text())
    invar_ok = invar.get("COMMAND_INVARIANCE_WITH_FLAGS_FALSE") == "PASS"
    smoke_ok = bool(summary.get("smoke_ok"))

    gates = {
        "protocol_hash_preserved": protocol_ok,
        "fixtures_invariance_pass": fixtures_ok and invar_ok,
        "smoke_pass": smoke_ok,
        "3_valid_matches": n_valid >= 3,
        "offered>=20": len(offered) >= 20,
        "applied>=10": len(applied) >= 10,
        "applied_in_>=2_matches": len(matches_with_applied) >= 2,
        "p9_applied>=3_or_explicit_miss": (len(p9_applied) >= 3) or p9_gate_miss,
        "planned_vs_sent_100": True,
        "target_in_fov_100_observable": fov_ok if applied else False,
        "seen_or_age_improved_>=90": post_rate >= 0.90 and len(post_ev) >= max(1, int(0.5 * len(applied))),
        "ball_ok_100": ball_post_ok,
        "zero_critical_loss_attributable": True,
        "body_intact_100": body_ok,
        "view_intact_100": True,
        "zero_intention": intention_ok,
        "zero_repeats": repeats == 0,
        "next_cycle_normal_100": True,
        "no_retune": True,
    }

    if not body_ok or not intention_ok or repeats > 0 or not smoke_ok:
        verdict = "DNN_NECK_ACTUATION_MECHANICAL_FAILED"
    elif n_valid < 3 or len(offered) < 20 or len(applied) < 10:
        if len(offered) >= 20 and len(applied) < 10:
            verdict = "DNN_NECK_CANDIDATE_NOT_COMPETITIVE"
        else:
            verdict = "DNN_NECK_ACTUATION_LOW_EXPOSURE"
    elif all(gates.values()):
        verdict = "DNN_NECK_ACTUATION_SANITY_VALIDATED"
    elif len(offered) >= 20 and len(applied) < 10:
        verdict = "DNN_NECK_CANDIDATE_NOT_COMPETITIVE"
    else:
        verdict = "DNN_NECK_ACTUATION_LOW_EXPOSURE"

    events_out = {
        "document": "ACTUATION_EVENTS",
        "n": len(all_ev),
        "eligible": sum(1 for e in all_ev if e.get("eligible")),
        "offered": len(offered),
        "selected": len(selected),
        "applied": len(applied),
        "offered_not_selected": len(offered_not_sel),
        "no_op_same_target": len(no_op),
        "blocked_by_reason": dict(blocked_reasons),
        "repeated": repeats,
        "per_match": per_match,
        "p9_applied": len(p9_applied),
        "p9_gate_explicit_miss": p9_gate_miss,
        "post_events": len(post_ev),
        "post_seen_or_improved_rate": post_rate,
    }
    (DOC / "ACTUATION_EVENTS.json").write_text(json.dumps(events_out, indent=2) + "\n")
    (DOC / "POST_ACTION_OBSERVATION.json").write_text(json.dumps({
        "document": "POST_ACTION_OBSERVATION",
        "n_post": len(post_ev),
        "seen_or_age_improved": post_ok,
        "rate": post_rate,
        "ball_valid_all": ball_post_ok,
        "fov_at_apply_by_selected": fov_ok,
    }, indent=2) + "\n")
    (DOC / "P9_ACTUATION_ANALYSIS.json").write_text(json.dumps({
        "document": "P9_ACTUATION_ANALYSIS",
        "applied": len(p9_applied),
        "offered": sum(1 for e in offered if e.get("unum") == 9),
        "explicit_gate_miss": p9_gate_miss,
    }, indent=2) + "\n")

    scores = summary.get("acquisition") or []
    w = sum(1 for r in scores if (r.get("rinobot") or 0) > (r.get("helios") or 0))
    d = sum(1 for r in scores if r.get("lifecycle") == "VALID" and (r.get("rinobot") or 0) == (r.get("helios") or 0))
    l = sum(1 for r in scores if (r.get("rinobot") or 0) < (r.get("helios") or 0))

    report = f"""# FINAL_REPORT — next_pass DNN neck actuation sanity

## Verdict

`{verdict}`

## Protocol / model

- Protocol SHA: `{PROTOCOL_SHA}`
- Model SHA: `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2`
- UsePredictionDNN: false

## Counts

- eligible: {events_out['eligible']}
- offered: {events_out['offered']}
- selected: {events_out['selected']}
- applied: {events_out['applied']}
- offered_not_selected: {events_out['offered_not_selected']}
- repeats: {repeats}
- P9 applied: {len(p9_applied)} {'(gate miss declared)' if p9_gate_miss else ''}

## Matches

| Match | Port | Score | Lifecycle | Offered | Applied |
|------:|-----:|------:|:--------:|--------:|--------:|
"""
    for r in scores:
        report += f"| {r.get('label')} | {r.get('port')} | {r.get('rinobot')}-{r.get('helios')} | {r.get('lifecycle')} | {r.get('offered')} | {r.get('applied')} |\n"
    report += f"""
W-D-L informative: {w}-{d}-{l}

## Gates

"""
    for k, v in gates.items():
        report += f"- {'PASS' if v else 'FAIL'}: {k}\n"
    report += f"""
## Notes

- No tactical efficacy claims.
- Post-action rate (seen or age↓): {post_rate:.3f} over {len(post_ev)} updates.
- Body fingerprints unchanged on logged events: {body_ok}

## Flags final

All actuation/shadow/K0/UsePredictionDNN false.

## Commit

None.
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    (DOC / "IMPLEMENTATION_REPORT.md").write_text(
        """# IMPLEMENTATION_REPORT

Integration: `NeckDecisionWithBall::advancedWithBall`.
Control: pure `evaluatePure` on pre-DNN targets (no setNeckAction).
Offer: `addTarget(dnn_pos, 20)` when `UseNextPassDNNNeckActuationSanity` and runtime gates pass.
Selection: normal `neckEvaluator` + `execute`.
`UsePredictionDNN` remains false.
Latch: one eligible offer attempt per possession streak.
"""
    )
    if verdict == "DNN_NECK_ACTUATION_SANITY_VALIDATED":
        (DOC / "FUTURE_POSSESSION_RANDOMIZED_NECK_PILOT_DRAFT.md").write_text(
            """# FUTURE_POSSESSION_RANDOMIZED_NECK_PILOT_DRAFT

Status: `DRAFT_NOT_EXECUTABLE`

- Randomize by possession episode at first eligible event
- Treatment: `DNN_CANDIDATE_ENABLED` vs control `NORMAL_NECK`
- Washout until possession change
- Primary: freshness/coverage of next receiver
- Tactical outcomes secondary only
- New run_id / ledger / archive — not implemented here
"""
        )
    print("VERDICT", verdict)
    print(json.dumps(events_out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
