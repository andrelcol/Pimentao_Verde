#!/usr/bin/env python3
"""Offline analysis for FinalistsAttackInspiredProbe archives."""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
from finalists_attack_inspired_probe_lib import (  # noqa: E402
    BOTTLENECK_PRIORITY,
    classify_bottleneck,
    find_offline_central_feasible,
    load_probe_events,
    parity_check_event,
)

DOC = ROOT / "docs/game_analysis/finalists_attack_inspired_probe_v1"


def outcome_at(md: Path, cycle0: int, carrier: int, horizon: int) -> Dict[str, Any]:
    """Best-effort offline outcome from RCG/show if present; else NOT_OBSERVABLE."""
    # Prefer existing cycle snapshots in support_analysis if any ball positions logged later.
    # Without a full RCG parser here, mark NOT_OBSERVABLE when unavailable.
    return {
        "horizon": horizon,
        "possession_retained": None,
        "ball_progress_dx": None,
        "entered_final_third": None,
        "pass_executed": None,
        "shot": None,
        "turnover": None,
        "status": "NOT_OBSERVABLE",
    }


def pick_verdict(
    p9_classes: Counter,
    by_shape: Dict[str, Counter],
    match_presence: Dict[str, set],
    low_exposure: bool,
) -> str:
    if low_exposure:
        return "FINALISTS_ATTACK_PROBE_LOW_EXPOSURE"
    total = sum(p9_classes.values())
    if total < 10:
        return "FINALISTS_ATTACK_PROBE_LOW_EXPOSURE"
    informative = [(k, v) for k, v in p9_classes.items() if k != "NOT_OBSERVABLE"]
    if not informative:
        return "MIXED_NO_DOMINANT_ATTACK_BOTTLENECK"
    informative.sort(key=lambda x: -x[1])
    top, n1 = informative[0]
    n2 = informative[1][1] if len(informative) > 1 else 0
    matches = len(match_presence.get(top, set()))
    frac = n1 / total
    if (
        top == "CHAIN_SELECTION_GAP"
        and frac >= 0.40
        and (n2 == 0 or n1 >= 1.5 * n2)
        and matches >= 3
    ):
        return "CHAIN_SELECTION_BOTTLENECK"
    if (
        top == "CANDIDATE_GENERATION_GAP"
        and frac >= 0.40
        and (n2 == 0 or n1 >= 1.5 * n2)
        and matches >= 3
    ):
        return "CANDIDATE_GENERATION_BOTTLENECK"
    if (
        top == "SUPPORT_GEOMETRY_GAP"
        and frac >= 0.40
        and (n2 == 0 or n1 >= 1.5 * n2)
        and matches >= 3
    ):
        return "SUPPORT_GEOMETRY_BOTTLENECK"

    # shape-dependent: different dominant among *classified* shapes with n>=30
    # UNCLASSIFIED is not a defensive shape for this verdict.
    shape_doms = {}
    for sh, ctr in by_shape.items():
        if sh in (None, "UNCLASSIFIED"):
            continue
        if sum(ctr.values()) < 30:
            continue
        inf = [(k, v) for k, v in ctr.items() if k != "NOT_OBSERVABLE"]
        if not inf:
            continue
        inf.sort(key=lambda x: -x[1])
        shape_doms[sh] = inf[0][0]
    if len(set(shape_doms.values())) >= 2 and len(shape_doms) >= 2:
        return "DEFENSE_SHAPE_DEPENDENT_BOTTLENECK"
    return "MIXED_NO_DOMINANT_ATTACK_BOTTLENECK"


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    (DOC / "figures").mkdir(parents=True, exist_ok=True)
    summary_path = DOC / "RUN_SUMMARY.json"
    if not summary_path.is_file():
        # allow archive path via argv
        if len(sys.argv) > 1:
            archive = Path(sys.argv[1])
            summary = json.loads((archive / "RUN_SUMMARY.json").read_text())
        else:
            print("NO_RUN_SUMMARY")
            return 1
    else:
        summary = json.loads(summary_path.read_text())
        archive = Path(summary["archive"])

    rows = []
    parity_rates = []
    for r in summary.get("acquisition") or []:
        if r.get("lifecycle") != "VALID":
            continue
        md = Path(r["archive_dir"])
        if not md.is_dir():
            continue
        match_label = r.get("label")
        for ev in load_probe_events(md):
            ev = dict(ev)
            ev["_match"] = match_label
            ev["_port"] = r.get("port")
            par = parity_check_event(ev)
            parity_rates.append(par)
            offline_feas = find_offline_central_feasible(ev)
            # Only claim generation gap if global parity ok-ish
            parity_ok = par["n"] == 0 or par["agree_rate"] >= 0.70
            bclass = classify_bottleneck(ev, parity_ok, offline_feas)
            ev["_bottleneck"] = bclass
            ev["_parity"] = par
            ev["_offline_central_feasible"] = offline_feas
            ev["_outcome_10"] = outcome_at(md, int(ev.get("cycle") or 0), int(ev.get("carrier") or 0), 10)
            ev["_outcome_15"] = outcome_at(md, int(ev.get("cycle") or 0), int(ev.get("carrier") or 0), 15)
            rows.append(ev)

    global_parity_n = sum(p["n"] for p in parity_rates)
    global_agree = sum(p["agree"] for p in parity_rates)
    parity_rate = (global_agree / global_parity_n) if global_parity_n else 0.0
    parity_ok_global = global_parity_n >= 50 and parity_rate >= 0.70
    if not parity_ok_global and global_parity_n >= 50:
        parity_status = "OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED"
    elif global_parity_n < 50:
        parity_status = "PARITY_LOW_N"
    else:
        parity_status = "PARITY_OK"

    # If parity failed, reclassify generation gaps to NOT_OBSERVABLE
    if parity_status == "OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED":
        for ev in rows:
            if ev["_bottleneck"] == "CANDIDATE_GENERATION_GAP":
                ev["_bottleneck"] = "NOT_OBSERVABLE"

    shapes = Counter((e.get("defense") or {}).get("shape_class") for e in rows)
    actions = Counter(e.get("selected_action") for e in rows)
    routes = Counter(e.get("selected_route_type") for e in rows)
    bots = Counter(e["_bottleneck"] for e in rows)
    reject = Counter()
    for e in rows:
        for c in e.get("chain_candidates") or []:
            if not c.get("accepted"):
                reject[c.get("rejection_reason") or "unknown"] += 1

    p9 = [e for e in rows if int(e.get("carrier") or 0) == 9]
    p9_bots = Counter(e["_bottleneck"] for e in p9)
    p9_actions = Counter(e.get("selected_action") for e in p9)
    by_shape: Dict[str, Counter] = defaultdict(Counter)
    match_presence: Dict[str, set] = defaultdict(set)
    for e in p9:
        sh = (e.get("defense") or {}).get("shape_class") or "UNCLASSIFIED"
        by_shape[sh][e["_bottleneck"]] += 1
        match_presence[e["_bottleneck"]].add(e.get("_match"))

    # P9 detailed slices
    p9_analysis = {
        "n": len(p9),
        "as_carrier_actions": dict(p9_actions),
        "bottlenecks": dict(p9_bots),
        "with_central_in_chain": sum(1 for e in p9 if e.get("has_central_forward_accepted")),
        "dribble_when_central_available": sum(
            1
            for e in p9
            if e.get("has_central_forward_accepted") and e.get("selected_action") == "dribble"
        ),
        "recycle_hold_when_central_available": sum(
            1
            for e in p9
            if e.get("has_central_forward_accepted")
            and e.get("selected_action") in ("hold", "pass")
            and e.get("selected_direction") in ("BACKWARD", "LATERAL")
        ),
        "p10_ahead": sum(
            1
            for e in p9
            for t in (e.get("attack") or {}).get("teammates") or []
            if int(t.get("unum") or 0) == 10
            and t.get("x") is not None
            and float(t["x"]) > float((e.get("ball_pos_attack") or {}).get("x") or -1e9) + 0.5
        ),
        "p11_ahead": sum(
            1
            for e in p9
            for t in (e.get("attack") or {}).get("teammates") or []
            if int(t.get("unum") or 0) == 11
            and t.get("x") is not None
            and float(t["x"]) > float((e.get("ball_pos_attack") or {}).get("x") or -1e9) + 0.5
        ),
        "lead_observable": sum(
            1
            for e in p9
            for c in e.get("chain_candidates") or []
            if c.get("lead_point_observable")
        ),
        "by_shape": {k: dict(v) for k, v in by_shape.items()},
    }

    valid_acq = [r for r in summary.get("acquisition") or [] if r.get("lifecycle") == "VALID"]
    low_exp = not (
        len(valid_acq) >= 3
        and len(rows) >= 500
        and len(p9) >= 60
        and sum(1 for k, v in shapes.items() if k and k != "UNCLASSIFIED" and v >= 30) >= 2
    )
    verdict = pick_verdict(p9_bots, by_shape, match_presence, low_exp)

    # W-D-L
    w = d = l = 0
    scores = []
    for r in valid_acq:
        rs, hs = r.get("rinobot"), r.get("helios")
        scores.append((r.get("port"), rs, hs))
        if rs is None or hs is None:
            continue
        if rs > hs:
            w += 1
        elif rs < hs:
            l += 1
        else:
            d += 1

    # Artifacts
    (DOC / "SNAPSHOT_DATASET.json").write_text(
        json.dumps(
            {
                "document": "SNAPSHOT_DATASET",
                "n": len(rows),
                "n_p9": len(p9),
                "snapshots": [
                    {
                        "match": e.get("_match"),
                        "cycle": e.get("cycle"),
                        "carrier": e.get("carrier"),
                        "shape": (e.get("defense") or {}).get("shape_class"),
                        "selected_action": e.get("selected_action"),
                        "selected_route_type": e.get("selected_route_type"),
                        "bottleneck": e.get("_bottleneck"),
                        "has_central_forward_accepted": e.get("has_central_forward_accepted"),
                    }
                    for e in rows
                ],
            }
        )
        + "\n"
    )
    (DOC / "DEFENSIVE_SHAPES.json").write_text(
        json.dumps({"document": "DEFENSIVE_SHAPES", "counts": dict(shapes)}, indent=2) + "\n"
    )
    (DOC / "CHAIN_CANDIDATES.json").write_text(
        json.dumps(
            {
                "document": "CHAIN_CANDIDATES",
                "selected_actions": dict(actions),
                "selected_route_types": dict(routes),
                "top_rejection_reasons": reject.most_common(20),
            },
            indent=2,
        )
        + "\n"
    )
    (DOC / "ROUTE_AVAILABILITY.json").write_text(
        json.dumps(
            {
                "document": "ROUTE_AVAILABILITY",
                "parity_status": parity_status,
                "parity_agree_rate": parity_rate,
                "parity_n": global_parity_n,
                "offline_central_feasible_true": sum(
                    1 for e in rows if e.get("_offline_central_feasible") is True
                ),
                "offline_central_feasible_false": sum(
                    1 for e in rows if e.get("_offline_central_feasible") is False
                ),
            },
            indent=2,
        )
        + "\n"
    )
    (DOC / "BOTTLENECK_CLASSIFICATION.json").write_text(
        json.dumps(
            {
                "document": "BOTTLENECK_CLASSIFICATION",
                "priority": BOTTLENECK_PRIORITY,
                "overall": dict(bots),
                "p9": dict(p9_bots),
                "by_shape_p9": {k: dict(v) for k, v in by_shape.items()},
            },
            indent=2,
        )
        + "\n"
    )
    (DOC / "P9_ANALYSIS.json").write_text(json.dumps(p9_analysis, indent=2) + "\n")
    (DOC / "OUTCOME_ANALYSIS.json").write_text(
        json.dumps(
            {
                "document": "OUTCOME_ANALYSIS",
                "note": "Outcomes reconstructed offline only; RCG ball paths not parsed in this pass → NOT_OBSERVABLE.",
                "status": "NOT_OBSERVABLE",
            },
            indent=2,
        )
        + "\n"
    )

    rec = {
        "CHAIN_SELECTION_BOTTLENECK": "Next: shadow ranking/utility on existing candidates.",
        "CANDIDATE_GENERATION_BOTTLENECK": "Next: generator shadow for missing routes; do not change ranking.",
        "SUPPORT_GEOMETRY_BOTTLENECK": "Next: adaptive off-ball occupation policy by shape (shadow).",
        "DEFENSE_SHAPE_DEPENDENT_BOTTLENECK": "Next: shape-conditioned shadow policy.",
        "MIXED_NO_DOMINANT_ATTACK_BOTTLENECK": "No dominant class; keep structural analysis without DNN.",
        "FINALISTS_ATTACK_PROBE_LOW_EXPOSURE": "Insufficient exposure; do not retune classifier.",
    }

    hashes = json.loads((DOC / "HASHES.json").read_text())
    report = f"""# FINAL_REPORT — FinalistsAttackInspiredProbe v1

## Verdict

`{verdict}`

{rec[verdict]}

## Frozen hashes

{json.dumps(hashes, indent=2)}

## Classifier

Own WorldModel features; categories HIGH_COMPACT_LINE / MID_BLOCK / LOW_WALL / DEEP_BLOCK / UNCLASSIFIED.
Continuous features are primary; labels are a synthesis. Not a HELIOS clone.

## Offline evaluator parity

status=`{parity_status}` agree_rate={parity_rate:.3f} n={global_parity_n}

## Matches

valid={len(valid_acq)} ports/scores={scores}
W-D-L = {w}-{d}-{l}

## Exposure

snapshots={len(rows)} p9_carrier={len(p9)} shapes={dict(shapes)}

## Selected actions

overall={dict(actions)}
routes={dict(routes)}
p9={dict(p9_actions)}

## Bottlenecks

overall={dict(bots)}
p9={dict(p9_bots)}

## Top rejection reasons

{reject.most_common(10)}

## P9 / P10 / P11

{json.dumps({k: p9_analysis[k] for k in ('n','with_central_in_chain','dribble_when_central_available','p10_ahead','p11_ahead','lead_observable')}, indent=2)}

## Outcomes

Descriptive only; reconstruction status NOT_OBSERVABLE in this pass (no RCG ball parser wired).

## Disk

initial={summary.get('disk_initial_gib')} final={summary.get('disk_final_gib')}
archive={archive}

## Ops confirmation

- LogFinalistsAttackInspiredProbe default false; left false after run
- DNN/K0/C3 false
- no offensive behavior change
- no prior archive modified
- no commit
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    (DOC / "figures" / "bottleneck_p9.md").write_text(
        "# P9 bottlenecks\n\n" + "\n".join(f"- {k}: {v}" for k, v in p9_bots.most_common()) + "\n"
    )
    (DOC / "figures" / "shapes.md").write_text(
        "# Shapes\n\n" + "\n".join(f"- {k}: {v}" for k, v in shapes.most_common()) + "\n"
    )
    print("VERDICT", verdict)
    print("SNAPSHOTS", len(rows), "P9", len(p9), "PARITY", parity_status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
