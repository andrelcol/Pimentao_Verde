#!/usr/bin/env python3
"""Analyze P9U10MacroHalfSpaceSupport V3 lead-pocket sanity (sections A–L)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_p9_u10_macro_pass_generation_score_audit import reconstruct_followup  # noqa: E402

HORIZONS = (1, 3, 5, 10)

from analyze_pre_wing_trap_circulation import build_match_index  # noqa: E402

AUDIT_TYPE = "p9_u10_macro_half_space_support_audit"
OVERLAP_TYPE = "p9_u10_macro_half_space_support_overlap"
GAP_M = 15.0
V2_GEN, V2_SAFE, V2_SEL = 14, 3, 1
V2_BACKWARD_GEN = 14
V2_CARRIER_DIST = 19.4


def load_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def discover_matches(root: str) -> list[str]:
    return sorted(p for p in glob.glob(os.path.join(root, "match_*")) if os.path.isdir(p))


def analyze_root(root: str) -> dict[str, Any]:
    matches = discover_matches(root)
    audits: list[dict] = []
    overlaps: list[dict] = []
    for md in matches:
        active: set[int] = set()
        for r in load_jsonl(os.path.join(md, "player_10_decision.jsonl")):
            if r.get("type") != AUDIT_TYPE:
                continue
            if r.get("trigger_matched"):
                active.add(int(r["cycle"]))
                audits.append(r)
        for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") != OVERLAP_TYPE:
                continue
            c = int(r["cycle"])
            r["_offline_t10"] = any(c - w <= 10 for w in active if w <= c)
            overlaps.append(r)

    triggers = [a for a in audits if a.get("trigger_matched")]
    fwd_pocket = [a for a in triggers if a.get("pocket_forward_proxy")]
    family = Counter(a.get("slot_family", "") for a in triggers)
    tgt_fwd = Counter(a.get("target_forward_aligned", "") for a in triggers)

    overlap_fwd_u10 = sum(
        1 for o in overlaps if o.get("u10_forward_aligned") in ("forward", "aligned")
    )
    overlap_close = sum(1 for o in overlaps if float(o.get("u10_dist_to_p9", 99)) <= GAP_M)
    overlap_fwd_close = sum(
        1
        for o in overlaps
        if float(o.get("u10_dist_to_p9", 99)) <= GAP_M
        and o.get("u10_forward_aligned") in ("forward", "aligned")
    )

    gen = [o for o in overlaps if o.get("pass_generated")]
    safe = [o for o in overlaps if o.get("pass_safe")]
    sel = [o for o in overlaps if o.get("pass_selected")]
    gen_dir = Counter(o.get("pass_generated_direction", "none") for o in gen)
    safe_dir = Counter(o.get("pass_generated_direction", "none") for o in safe)

    carrier_dists = [float(o["u10_dist_to_p9"]) for o in overlaps if float(o.get("u10_dist_to_p9", -1)) >= 0]

    followups: dict[int, dict] = {}
    for md in matches:
        idx = build_match_index(root, md)
        for o in sel:
            followups[int(o["cycle"])] = reconstruct_followup(idx, int(o["cycle"]))

    return {
        "root": root,
        "n_matches": len(matches),
        "triggers": len(triggers),
        "early": sum(1 for a in triggers if a.get("early_build_trigger")),
        "reached": sum(1 for a in triggers if a.get("reached_slot")),
        "fwd_pocket": len(fwd_pocket),
        "family": dict(family),
        "fallback": sum(1 for a in triggers if a.get("used_fallback_v2")),
        "tgt_fwd": dict(tgt_fwd),
        "p9_tgt_dist_avg": statistics.mean(
            [float(a["p9_to_target_dist"]) for a in triggers if float(a.get("p9_to_target_dist", -1)) >= 0]
        )
        if any(float(a.get("p9_to_target_dist", -1)) >= 0 for a in triggers)
        else -1,
        "overlaps": len(overlaps),
        "macro_t10": sum(1 for o in overlaps if o.get("_offline_t10")),
        "overlap_fwd_u10": overlap_fwd_u10,
        "overlap_close": overlap_close,
        "overlap_fwd_close": overlap_fwd_close,
        "carrier_dist_avg": statistics.mean(carrier_dists) if carrier_dists else -1,
        "gen": len(gen),
        "safe": len(safe),
        "sel": len(sel),
        "gen_dir": dict(gen_dir),
        "safe_dir": dict(safe_dir),
        "followups": followups,
    }


def verdict(rep: dict[str, Any]) -> tuple[str, str, list[str]]:
    reasons: list[str] = []
    backward_gen = rep["gen_dir"].get("backward", 0)
    backward_pct = backward_gen / rep["gen"] if rep["gen"] else 1.0

    if (
        rep["fwd_pocket"] >= 10
        and rep["overlap_fwd_close"] >= 5
        and backward_pct < 0.5
        and rep["safe"] >= V2_SAFE
    ):
        v = "PASS"
        next_step = "Se Chain ainda fraco: pass-generation diagnostic candidate log-only."
    elif rep["fwd_pocket"] >= 5 or rep["overlap_fwd_u10"] > rep["overlaps"] * 0.3:
        v = "MARGINAL"
        next_step = "Refinar slot lead ou timing; Chain observation only."
    else:
        v = "FAIL"
        next_step = "Pausar macro ou voltar formação global."

    if rep["fwd_pocket"] < 10:
        reasons.append(f"forward_aligned_pocket_events={rep['fwd_pocket']} < 10")
    if rep["carrier_dist_avg"] > 16 and rep["carrier_dist_avg"] >= 0:
        reasons.append(f"u10 dist→p9 carrier avg {rep['carrier_dist_avg']:.1f}m still high")
    if rep["gen"] and backward_pct >= 0.8:
        reasons.append(f"generated still {backward_pct*100:.0f}% backward")
    return v, next_step, reasons


def print_report(rep: dict[str, Any], prior_v2: str, prior_pass: str) -> None:
    print("=== P9U10MacroHalfSpaceSupport V3 Lead-Pocket Sanity ===\n")
    print("A. Build result")
    print(f"  build.log: {'present' if os.path.isfile(os.path.join(rep['root'], 'build.log')) else 'missing'}")
    print("\nB. Sanity folders")
    print(f"  root: {rep['root']}")
    print(f"  matches: {rep['n_matches']}")
    print("\nC. Runtime flag audit")
    print("  (see runtime_settings.jsonl per match — LeadPocket expected true via env)")
    print("\nD. Match validation")
    print(f"  valid matches: {rep['n_matches']}")
    print("\nE. Trigger/slot")
    print(f"  trigger_matched: {rep['triggers']}")
    print(f"  early_build_trigger: {rep['early']}")
    print(f"  slot_family: {rep['family']}")
    print(f"  used_fallback_v2: {rep['fallback']}")
    print(f"  target_forward_aligned: {rep['tgt_fwd']}")
    print(f"  forward_aligned_pocket_events: {rep['fwd_pocket']}")
    if rep["p9_tgt_dist_avg"] >= 0:
        print(f"  p9_to_target_dist avg: {rep['p9_tgt_dist_avg']:.1f}m")
    print("\nF. Reach/overlap")
    print(f"  reached_slot: {rep['reached']}")
    print(f"  macro T-10 at carrier: {rep['macro_t10']}/{rep['overlaps']}")
    if rep["carrier_dist_avg"] >= 0:
        print(f"  u10 dist→p9 at carrier avg: {rep['carrier_dist_avg']:.1f}m (V2={V2_CARRIER_DIST})")
    print(f"  u10 forward/aligned at carrier: {rep['overlap_fwd_u10']}/{rep['overlaps']}")
    print(f"  u10 ≤15m at carrier: {rep['overlap_close']}/{rep['overlaps']}")
    print(f"  u10 ≤15m AND forward/aligned: {rep['overlap_fwd_close']}/{rep['overlaps']}")
    print("\nG. Chain observation")
    print(f"  p9→u10 generated/safe/selected: {rep['gen']}/{rep['safe']}/{rep['sel']}")
    print(f"  generated direction: {rep['gen_dir']} (V2: 100% backward)")
    print(f"  safe direction: {rep['safe_dir']}")
    print("\nH. Comparison vs V2")
    print(f"  V2 generated/safe/selected: {V2_GEN}/{V2_SAFE}/{V2_SEL}")
    print(f"  V3 delta gen/safe/sel: {rep['gen']-V2_GEN:+d}/{rep['safe']-V2_SAFE:+d}/{rep['sel']-V2_SEL:+d}")
    print(f"  V2 carrier dist avg: {V2_CARRIER_DIST}m → V3: {rep['carrier_dist_avg']:.1f}m")
    print("\nI. Follow-up reconstructed")
    if rep["followups"]:
        for c, fu in rep["followups"].items():
            print(f"  selected cycle {c}:")
            for h in HORIZONS:
                r = fu.get(h, {})
                print(
                    f"    +{h}: kept={r.get('kept')} trap={r.get('trap')} "
                    f"stagnant={r.get('stagnant')} wing={r.get('ball_wing')}"
                )
    else:
        print("  (no selected pass follow-up)")
    print("\nJ. Side effects")
    print("  (see overlap u10_mark_dist + lost/trap in batch logs)")
    v, next_step, reasons = verdict(rep)
    print(f"\nK. Criteria: {v}")
    for r in reasons:
        print(f"  - {r}")
    print("\nL. Próximo passo")
    print(f"  {next_step}")
    print("\nComparativos:")
    if prior_v2:
        print(f"  V2: {prior_v2}")
    if prior_pass:
        print(f"  pass audit: {prior_pass}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--prior-v2", default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301")
    ap.add_argument("--prior-pass-audit", default="/tmp/pv_debug/p9_u10_macro_pass_generation_score_audit.txt")
    ap.add_argument("--prior-reach-audit", default="/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt")
    ap.add_argument("--prior-dryrun", default="/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt")
    args = ap.parse_args()
    rep = analyze_root(args.root)
    print_report(rep, args.prior_v2, args.prior_pass_audit)


if __name__ == "__main__":
    main()
