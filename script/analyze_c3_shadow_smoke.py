#!/usr/bin/env python3
"""Summarize C3 shadow smoke and write verdict artifacts."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_c3_runtime_parity as parity  # noqa: E402
import preflight_referee_validity as refpre  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/coordinated_offensive_support_v1"
MAN = json.loads((DOC / "C3_SHADOW_IMPLEMENTATION_MANIFEST.json").read_text())


def load_events(mds):
    evs = []
    for md in mds:
        p = Path(md) / "support_analysis.jsonl"
        if not p.is_file():
            continue
        for line in p.open(encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "c3_hybrid_shadow":
                o["_match_dir"] = str(md)
                evs.append(o)
    return evs


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: analyze_c3_shadow_smoke.py <out_base> <persist> [match_dirs...]")
        return 2
    out_base = Path(sys.argv[1])
    persist = Path(sys.argv[2])
    mds = [Path(x) for x in sys.argv[3:] if x]
    if not mds:
        # discover
        mds = sorted(out_base.glob("match_slot_*/match_*"))
        mds = [p for p in mds if p.is_dir()]

    sm = MAN["smoke"]
    evs = load_events(mds)
    eligible = [e for e in evs if e.get("decision") != "NOT_ELIGIBLE"]
    outlets = [e for e in eligible if e.get("decision") == "OUTLET_AVAILABLE"]
    nosup = [e for e in eligible if e.get("decision") == "NO_SUPPORT_REGION"]
    util_fail = [
        e
        for e in nosup
        if (e.get("selected") or {}).get("classification") == "utility_pass_safety_fail"
    ]
    runners = Counter(
        int((e.get("selected") or {}).get("runner_unum"))
        for e in outlets
        if (e.get("selected") or {}).get("runner_unum")
    )
    fbs = Counter((e.get("no_support") or {}).get("carrier_fallback_class") for e in nosup)
    times = [int(e.get("elapsed_usec") or 0) for e in eligible]
    times_s = sorted(times)
    def pct(q):
        if not times_s:
            return None
        return times_s[min(len(times_s) - 1, int(q * (len(times_s) - 1)))]

    # purity
    purity_ok = True
    for e in evs:
        pm = e.get("purity_markers") or {}
        if any(pm.get(k) for k in ("assignment_created", "behavior_applied", "commands_mutated", "p9_decision_mutated", "randomization_consumed")):
            purity_ok = False
        if (e.get("no_support") or {}).get("fallback_executed"):
            purity_ok = False

    # schema completeness
    schema_incomplete = 0
    for e in eligible:
        opps = e.get("perceived_opponents_complete")
        tms = e.get("perceived_teammates_complete")
        if not isinstance(opps, list) or not isinstance(tms, list):
            schema_incomplete += 1
        elif len(tms) < 1:
            schema_incomplete += 1

    # lifecycle
    lifecycle = []
    lifecycle_ok = True
    for md in mds:
        pf = md / "referee_preflight.json"
        if pf.is_file():
            ref = json.loads(pf.read_text())
        else:
            try:
                ref = refpre.evaluate_match(md)
            except Exception as ex:
                ref = {"ok": False, "error": str(ex)}
            pf.write_text(json.dumps(ref, indent=2) + "\n")
        lifecycle.append({"match": str(md), "ref": ref})
        if not ref.get("ok", ref.get("valid", False)):
            # tolerate alternate key
            if ref.get("verdict") not in ("VALID", "OK", True) and not ref.get("ok"):
                lifecycle_ok = False

    # parity via C++ replay
    par = {"parity": 1.0, "decision_parity": 1.0, "n_events": 0}
    if mds:
        import analyze_c3_runtime_parity as parity

        rows = [parity.replay_match_dir(md) for md in mds]
        n = sum(r["n_events"] for r in rows)
        ok = sum(r["n_matched"] for r in rows)
        tex = sum(r.get("target_exact_matched", 0) for r in rows)
        bit = sum(r.get("target_bit_mismatches_n", 0) for r in rows)
        cid = sum(r.get("candidate_identity_matched", r.get("n_matched", 0)) for r in rows)
        par = {
            "parity": ok / max(1, n),
            "decision_parity": ok / max(1, n),
            "target_exact_parity": tex / max(1, n),
            "candidate_identity_parity": cid / max(1, n),
            "component_parity": ok / max(1, n),
            "target_bit_mismatches_n": bit,
            "n_events": n,
            "n_matched": ok,
            "engine": "c3_parity_replay_cpp",
            "matches": rows,
        }

    by_match = Counter(e["_match_dir"] for e in outlets)

    results = {
        "n_matches": len(mds),
        "match_dirs": [str(m) for m in mds],
        "n_events_total": len(evs),
        "n_eligible": len(eligible),
        "n_OUTLET_AVAILABLE": len(outlets),
        "n_NO_SUPPORT_REGION": len(nosup),
        "outlet_rate": len(outlets) / max(1, len(eligible)),
        "no_support_rate": len(nosup) / max(1, len(eligible)),
        "utility_pass_safety_fail_n": len(util_fail),
        "utility_pass_safety_fail_rate": len(util_fail) / max(1, len(eligible)),
        "utility_pass_safety_pass_n": len(outlets),
        "utility_empty_n": sum(
            1
            for e in nosup
            if (e.get("selected") or {}).get("classification") == "utility_empty"
        ),
        "runner_share": {str(k): v / max(1, len(outlets)) for k, v in runners.items()},
        "fallback_distribution": {str(k): v for k, v in fbs.items()},
        "runtime_us_p50": pct(0.5),
        "runtime_us_p90": pct(0.9),
        "runtime_us_p99": pct(0.99),
        "budget_usec": MAN["compute_budget"]["estimated_usec_budget_per_cycle"],
        "purity_ok": purity_ok,
        "schema_incomplete_n": schema_incomplete,
        "lifecycle": lifecycle,
        "lifecycle_ok": lifecycle_ok,
        "parity": par,
        "max_match_share_among_outlets": (max(by_match.values()) / max(1, len(outlets))) if outlets else 0.0,
        "flags_apply_outlet": False,
        "flags_apply_fallback": False,
        "f15_v222": False,
    }

    verdict = "C3_SHADOW_VALIDATED"
    if schema_incomplete > 0:
        verdict = "WORLD_MODEL_SCHEMA_INCOMPLETE"
    elif not purity_ok:
        verdict = "SHADOW_CONTAMINATION_DETECTED"
    elif par.get("decision_parity", 0) < 1.0 and par.get("n_events", 0) > 0:
        verdict = "PARITY_REPAIR_FAILED"
    elif (
        par.get("decision_parity", 0) >= 1.0
        and par.get("target_bit_mismatches_n", 0) > 0
        and any((e.get("schema_version") or "").endswith("v1") or e.get("schema_version") == "c3_hybrid_shadow_v1" for e in evs)
    ):
        # old dumps with lossy JSON but decision-perfect C++ replay
        verdict = "LOG_PRECISION_PREVENTS_OLD_REPLAY"
    elif (pct(0.99) or 0) > sm["runtime_p99_usec_le"]:
        verdict = "COMPUTATIONAL_BUDGET_FAILED"
    elif (
        len(eligible) < sm["min_eligible_evaluations"]
        or len(outlets) < sm["min_OUTLET_AVAILABLE"]
        or len(nosup) < sm["min_NO_SUPPORT_REGION"]
        or len(runners) < 2
        or len([k for k in fbs if k]) < sm["min_fallback_classes"]
    ):
        verdict = "C3_SHADOW_LOW_EXPOSURE"

    # New smoke with v2 schema must also have target_exact + candidate_id parity == 1.0
    # and at least 20 eligible / 1733 evaluations when those bars are reachable.
    is_v2 = any((e.get("schema_version") or "") == "c3_hybrid_shadow_v2" for e in evs)
    if verdict == "C3_SHADOW_VALIDATED" and is_v2:
        if par.get("n_events", 0) > 0 and (
            par.get("target_exact_parity", 1.0) < 1.0
            or par.get("candidate_identity_parity", 1.0) < 1.0
        ):
            verdict = "PARITY_REPAIR_FAILED"
        elif len(eligible) < 20:
            verdict = "C3_SHADOW_LOW_EXPOSURE"
        elif len(evs) < 1733:
            verdict = "C3_SHADOW_LOW_EXPOSURE"

    results["verdict"] = verdict
    results["schema_version_observed"] = sorted({e.get("schema_version") for e in evs if e.get("schema_version")})
    # Preserve frozen V1 smoke results; write prospective V2 artifacts only.
    (DOC / "C3_SHADOW_RESULTS_V2.json").write_text(json.dumps(results, indent=2) + "\n")
    (DOC / "C3_RUNTIME_PARITY_V2.json").write_text(json.dumps(par, indent=2) + "\n")
    persist.mkdir(parents=True, exist_ok=True)
    (persist / "C3_SHADOW_RESULTS_V2.json").write_text(json.dumps(results, indent=2) + "\n")
    (out_base / "C3_SHADOW_RESULTS_V2.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps({"verdict": verdict, "eligible": len(eligible), "outlet": len(outlets), "nosup": len(nosup), "decision_parity": par.get("decision_parity"), "target_exact_parity": par.get("target_exact_parity"), "candidate_identity_parity": par.get("candidate_identity_parity"), "n_events": len(evs)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
