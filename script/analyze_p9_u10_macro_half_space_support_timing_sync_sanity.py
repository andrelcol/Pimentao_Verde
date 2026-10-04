#!/usr/bin/env python3
"""Analyze P9U10MacroHalfSpaceSupport V4 timing-sync sanity (sections A–N)."""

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

from analyze_p9_u10_macro_pass_generation_score_audit import reconstruct_followup  # noqa: E402
from analyze_pre_wing_trap_circulation import build_match_index  # noqa: E402

AUDIT_TYPE = "p9_u10_macro_half_space_support_audit"
OVERLAP_TYPE = "p9_u10_macro_half_space_support_overlap"
GAP_M = 15.0
HORIZONS = (1, 3, 5, 10)
LOOKBACKS = (15, 12, 10, 8, 5, 3, 1)

V3_MACRO_T10 = 12
V3_OVERLAPS = 116
V3_BODY_FWD_CLOSE = 4
V3_CARRIER_WO = 99
V3_GEN, V3_SAFE, V3_SEL = 31, 15, 2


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


def macro_lb(cycle: int, active: set[int], lb: int) -> bool:
    return any(cycle - lb <= w <= cycle for w in active)


def analyze_root(root: str) -> dict[str, Any]:
    matches = discover_matches(root)
    audits: list[dict] = []
    overlaps: list[dict] = []
    triggers_per_match: dict[str, int] = defaultdict(int)

    for md in matches:
        match = os.path.basename(md)
        active: set[int] = set()
        for r in load_jsonl(os.path.join(md, "player_10_decision.jsonl")):
            if r.get("type") != AUDIT_TYPE:
                continue
            if r.get("trigger_matched"):
                active.add(int(r["cycle"]))
                audits.append(r)
                triggers_per_match[match] += 1
        for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") != OVERLAP_TYPE:
                continue
            c = int(r["cycle"])
            for lb in LOOKBACKS:
                key = f"macro_t{lb}"
                r[f"_{key}"] = r.get(f"macro_active_last_{lb}") or macro_lb(c, active, lb)
            overlaps.append(r)

    triggers = [a for a in audits if a.get("trigger_matched")]
    stages = Counter(a.get("stage", "") for a in triggers)
    early_ball = sum(1 for a in triggers if a.get("stage") == "early_ball_ref")
    p9_ref = sum(1 for a in triggers if a.get("stage") == "p9_ref_pocket")
    transition = sum(1 for a in triggers if a.get("stage") == "transition_to_p9_ref")

    macro_lb_agg = {
        lb: sum(1 for o in overlaps if o.get(f"_macro_t{lb}")) for lb in LOOKBACKS
    }
    carrier_wo = sum(1 for o in overlaps if o.get("carrier_without_assignment_marker"))
    tg_bg = sum(1 for o in overlaps if o.get("target_good") and o.get("body_good"))
    tg_bbad = sum(1 for o in overlaps if o.get("target_good") and not o.get("body_good"))

    overlap_fwd_close = sum(
        1
        for o in overlaps
        if float(o.get("u10_dist_to_p9", 99)) <= GAP_M
        and o.get("u10_forward_aligned") in ("forward", "aligned")
    )
    reached_before = 0
    for md in matches:
        audits_by = {
            int(r["cycle"]): r
            for r in load_jsonl(os.path.join(md, "player_10_decision.jsonl"))
            if r.get("type") == AUDIT_TYPE
        }
        for o in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if o.get("type") != OVERLAP_TYPE:
                continue
            c = int(o["cycle"])
            if any(audits_by.get(c - d, {}).get("reached_slot") for d in range(1, 20)):
                reached_before += 1

    assignments: dict[int, list[dict]] = defaultdict(list)
    for a in triggers:
        assignments[int(a.get("assignment_id", 0))].append(a)

    durations = []
    for rows in assignments.values():
        if not rows:
            continue
        cs = [int(r["cycle"]) for r in rows]
        durations.append(max(cs) - min(cs) + 1)

    gen = [o for o in overlaps if o.get("pass_generated")]
    safe = [o for o in overlaps if o.get("pass_safe")]
    sel = [o for o in overlaps if o.get("pass_selected")]
    gen_dir = Counter(o.get("pass_generated_direction", "none") for o in gen)
    safe_dir = Counter(o.get("pass_generated_direction", "none") for o in safe)

    carrier_dists = [
        float(o["u10_dist_to_p9"]) for o in overlaps if float(o.get("u10_dist_to_p9", -1)) >= 0
    ]

    release_blocked = Counter()
    for a in triggers:
        if a.get("release_blocked_by_hold"):
            release_blocked["hold"] += 1
        if a.get("release_blocked_by_grace"):
            release_blocked["possession_grace"] += 1
        if a.get("release_blocked_by_ball_side_grace"):
            release_blocked["ball_side_grace"] += 1
        if a.get("release_blocked_by_reducing_distance"):
            release_blocked["reducing_distance"] += 1
    emergency = sum(1 for a in audits if a.get("emergency_release"))

    followups: dict[int, dict] = {}
    for md in matches:
        idx = build_match_index(root, md)
        for o in sel:
            followups[int(o["cycle"])] = reconstruct_followup(idx, int(o["cycle"]))

    return {
        "root": root,
        "n_matches": len(matches),
        "triggers": len(triggers),
        "triggers_per_match": dict(triggers_per_match),
        "early_ball_ref": early_ball,
        "p9_ref_stage": p9_ref,
        "transition_stage": transition,
        "stages": dict(stages),
        "reached": sum(1 for a in triggers if a.get("reached_slot")),
        "reached_before": reached_before,
        "overlaps": len(overlaps),
        "macro_lb": macro_lb_agg,
        "carrier_wo": carrier_wo,
        "tg_bg": tg_bg,
        "tg_bbad": tg_bbad,
        "overlap_fwd_close": overlap_fwd_close,
        "carrier_dist_avg": statistics.mean(carrier_dists) if carrier_dists else -1,
        "assignment_durations": durations,
        "release_blocked": dict(release_blocked),
        "emergency": emergency,
        "target_clamped": sum(1 for a in triggers if a.get("target_move_clamped")),
        "switched_p9": sum(1 for a in triggers if a.get("switched_to_p9_ref")),
        "gen": len(gen),
        "safe": len(safe),
        "sel": len(sel),
        "gen_dir": dict(gen_dir),
        "safe_dir": dict(safe_dir),
        "followups": followups,
    }


def verdict(rep: dict[str, Any]) -> tuple[str, str, list[str]]:
    reasons: list[str] = []
    n = rep["overlaps"] or 1
    t10_pct = rep["macro_lb"].get(10, 0) / n
    backward_gen = rep["gen_dir"].get("backward", 0)
    backward_pct = backward_gen / rep["gen"] if rep["gen"] else 1.0

    if t10_pct >= 0.30 and rep["overlap_fwd_close"] >= 10 and rep["reached_before"] > 0:
        v = "PASS"
        next_step = (
            "Body pocket real — se Chain não usa: pass-generation diagnostic log-only."
        )
    elif t10_pct >= 0.20 or rep["overlap_fwd_close"] >= 5 or rep["macro_lb"].get(10, 0) > V3_MACRO_T10:
        v = "MARGINAL"
        next_step = "Ajustar early trigger/hold ou stage transition."
    else:
        v = "FAIL"
        next_step = "Pausar macro p9 wing; documentar limite estrutural."

    if t10_pct < 0.30:
        reasons.append(f"macro T-10 {rep['macro_lb'].get(10,0)}/{n} ({pct(rep['macro_lb'].get(10,0), n)}) < 30%")
    if rep["overlap_fwd_close"] < 10:
        reasons.append(f"body ≤15m fwd/aligned={rep['overlap_fwd_close']} < 10")
    if rep["carrier_wo"] > n * 0.5:
        reasons.append(f"carrier_without_assignment={rep['carrier_wo']}/{n}")
    if rep["carrier_dist_avg"] > 17:
        reasons.append(f"u10 dist→p9 avg {rep['carrier_dist_avg']:.1f}m")
    return v, next_step, reasons


def print_report(
    rep: dict[str, Any],
    prior_v3: str,
    prior_v2: str,
    prior_timing: str,
) -> None:
    n = rep["overlaps"]
    print("=== P9U10MacroHalfSpaceSupport V4 Timing-Sync Sanity ===\n")
    print("A. Build result")
    print(f"  build.log: {'present' if os.path.isfile(os.path.join(rep['root'], 'build.log')) else 'missing'}")
    print("\nB. Sanity folders")
    print(f"  root: {rep['root']}")
    print(f"  matches: {rep['n_matches']}")
    print("\nC. Runtime flag audit")
    print("  TimingSync + ReachStable + LeadPocket expected true via env")
    print("\nD. Match validation")
    print(f"  valid matches: {rep['n_matches']}")
    print(f"  triggers per match: {rep['triggers_per_match']}")
    print("\nE. Trigger/timing")
    print(f"  trigger_matched: {rep['triggers']}")
    print(f"  early_ball_ref triggers: {rep['early_ball_ref']}")
    print(f"  p9_ref_pocket stage: {rep['p9_ref_stage']}")
    print(f"  transition_to_p9_ref: {rep['transition_stage']}")
    print(f"  stages: {rep['stages']}")
    for lb in LOOKBACKS:
        print(f"  macro T-{lb} at carrier: {rep['macro_lb'].get(lb,0)}/{n} ({pct(rep['macro_lb'].get(lb,0), n)})")
    print(f"  carrier_without_assignment: {rep['carrier_wo']}/{n}")
    print("\nF. Assignment lifecycle")
    if rep["assignment_durations"]:
        print(
            f"  duration avg/med: {statistics.mean(rep['assignment_durations']):.1f}/"
            f"{statistics.median(rep['assignment_durations']):.1f}c"
        )
    print(f"  release blocked: {rep['release_blocked']}")
    print(f"  emergency releases: {rep['emergency']}")
    print(f"  switched_to_p9_ref events: {rep['switched_p9']}")
    print("\nG. Target vs body")
    print(f"  target good + body good: {rep['tg_bg']}")
    print(f"  target good + body bad: {rep['tg_bbad']}")
    print(f"  u10≤15m fwd/aligned at carrier: {rep['overlap_fwd_close']}/{n}")
    if rep["carrier_dist_avg"] >= 0:
        print(f"  u10 dist→p9 avg: {rep['carrier_dist_avg']:.1f}m")
    print("\nH. Reach")
    print(f"  reached_slot: {rep['reached']}")
    print(f"  reached before carrier: {rep['reached_before']}/{n}")
    print(f"  target_move_clamped: {rep['target_clamped']}")
    print("\nI. Chain observation")
    print(f"  p9→u10 gen/safe/sel: {rep['gen']}/{rep['safe']}/{rep['sel']}")
    print(f"  generated direction: {rep['gen_dir']}")
    print(f"  safe direction: {rep['safe_dir']}")
    print("\nJ. Comparison vs V3")
    print(f"  macro T-10: V3 {V3_MACRO_T10}/{V3_OVERLAPS} → V4 {rep['macro_lb'].get(10,0)}/{n}")
    print(f"  carrier_wo: V3 ~{V3_CARRIER_WO} → V4 {rep['carrier_wo']}")
    print(f"  body fwd close: V3 {V3_BODY_FWD_CLOSE} → V4 {rep['overlap_fwd_close']}")
    print(f"  gen/safe/sel: V3 {V3_GEN}/{V3_SAFE}/{V3_SEL} → V4 {rep['gen']}/{rep['safe']}/{rep['sel']}")
    print("\nK. Follow-up reconstructed")
    if rep["followups"]:
        for c, fu in rep["followups"].items():
            print(f"  selected cycle {c}:")
            for h in HORIZONS:
                r = fu.get(h, {})
                print(
                    f"    +{h}: kept={r.get('kept')} trap={r.get('trap')} "
                    f"stagnant={r.get('stagnant')} inside30={r.get('inside30')}"
                )
    else:
        print("  (no selected pass follow-up)")
    print("\nL. Side effects")
    print("  (see emergency_release, u10_mark_dist in overlap logs)")
    v, next_step, reasons = verdict(rep)
    print(f"\nM. Criteria: {v}")
    for r in reasons:
        print(f"  - {r}")
    print("\nN. Próximo passo")
    print(f"  {next_step}")
    print("\nComparativos:")
    print(f"  V3 batch: {prior_v3}")
    print(f"  V2 batch: {prior_v2}")
    print(f"  timing audit: {prior_timing}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument(
        "--prior-v3",
        default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_lead_pocket_sanity_20260630_215228",
    )
    ap.add_argument(
        "--prior-v2",
        default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301",
    )
    ap.add_argument(
        "--prior-timing-audit",
        default="/tmp/pv_debug/p9_u10_lead_pocket_timing_sync_audit.txt",
    )
    ap.add_argument(
        "--prior-pass-audit",
        default="/tmp/pv_debug/p9_u10_macro_pass_generation_score_audit.txt",
    )
    args = ap.parse_args()
    rep = analyze_root(args.root)
    print_report(rep, args.prior_v3, args.prior_v2, args.prior_timing_audit)


if __name__ == "__main__":
    main()
