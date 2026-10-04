#!/usr/bin/env python3
"""Analyze P9U10MacroHalfSpaceSupport V5 stage-lock sanity (sections A–N)."""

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
LOOKBACKS = (15, 12, 10, 8, 5, 3)

V4_MACRO_T10 = 22
V4_OVERLAPS = 50
V4_BODY = 0
V4_REACHED = 73
V4_GEN, V4_SAFE, V4_SEL = 6, 2, 0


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


def macro_lb(cycle: int, active: set[int], lb: int) -> bool:
    return any(cycle - lb <= w <= cycle for w in active)


def analyze_root(root: str) -> dict[str, Any]:
    matches = sorted(p for p in glob.glob(os.path.join(root, "match_*")) if os.path.isdir(p))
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
                r[f"_t{lb}"] = r.get(f"macro_active_last_{lb}") or macro_lb(c, active, lb)
            overlaps.append(r)

    triggers = [a for a in audits if a.get("trigger_matched")]
    stages = Counter(a.get("stage", "") for a in triggers)
    switch_block = Counter(a.get("switch_block_reason", "") for a in triggers if a.get("p9_ref_switch_blocked"))
    switch_allowed = sum(1 for a in triggers if a.get("p9_ref_switch_allowed"))
    switch_blocked = sum(1 for a in triggers if a.get("p9_ref_switch_blocked"))
    switched_after = sum(1 for a in triggers if a.get("switched_after_reach"))
    switched_before = sum(1 for a in triggers if a.get("switched_before_reach"))
    keep_ball_ref = sum(1 for a in triggers if a.get("p9_runs_away_keep_ball_ref"))
    ball_ref_ages = [int(a["ball_ref_age"]) for a in triggers if int(a.get("ball_ref_age", -1)) >= 0]
    jump_dists = [float(a["target_jump_dist"]) for a in triggers if float(a.get("target_jump_dist", -1)) >= 0]

    macro_lb_agg = {lb: sum(1 for o in overlaps if o.get(f"_t{lb}")) for lb in LOOKBACKS}
    carrier_wo = sum(1 for o in overlaps if not o.get("_t10"))

    body_pocket_overlap = sum(
        1
        for o in overlaps
        if o.get("body_pocket_good")
        or (
            float(o.get("u10_dist_to_p9", 99)) <= GAP_M
            and o.get("u10_forward_aligned") in ("forward", "aligned")
            and o.get("u10_lane") == "half_space"
        )
    )
    overlap_fwd_close = sum(
        1
        for o in overlaps
        if float(o.get("u10_dist_to_p9", 99)) <= GAP_M
        and o.get("u10_forward_aligned") in ("forward", "aligned")
    )
    tg_bg = sum(1 for o in overlaps if o.get("target_good") and o.get("body_good"))
    tg_bbad = sum(1 for o in overlaps if o.get("target_good") and not o.get("body_good"))

    reached_before = 0
    for md in matches:
        ab = {
            int(r["cycle"]): r
            for r in load_jsonl(os.path.join(md, "player_10_decision.jsonl"))
            if r.get("type") == AUDIT_TYPE
        }
        for o in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if o.get("type") != OVERLAP_TYPE:
                continue
            c = int(o["cycle"])
            if any(ab.get(c - d, {}).get("reached_slot") for d in range(1, 20)):
                reached_before += 1

    durations: list[int] = []
    by_id: dict[int, list[int]] = defaultdict(list)
    for a in triggers:
        by_id[int(a.get("assignment_id", 0))].append(int(a["cycle"]))
    for cs in by_id.values():
        if cs:
            durations.append(max(cs) - min(cs) + 1)

    gen = [o for o in overlaps if o.get("pass_generated")]
    safe = [o for o in overlaps if o.get("pass_safe")]
    sel = [o for o in overlaps if o.get("pass_selected")]
    gen_dir = Counter(o.get("pass_generated_direction", "none") for o in gen)

    carrier_dists = [
        float(o["u10_dist_to_p9"]) for o in overlaps if float(o.get("u10_dist_to_p9", -1)) >= 0
    ]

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
        "early_ball_ref": sum(1 for a in triggers if a.get("stage") == "early_ball_ref"),
        "stages": dict(stages),
        "switch_block": dict(switch_block),
        "switch_allowed": switch_allowed,
        "switch_blocked": switch_blocked,
        "switched_after": switched_after,
        "switched_before": switched_before,
        "keep_ball_ref": keep_ball_ref,
        "ball_ref_age_avg": statistics.mean(ball_ref_ages) if ball_ref_ages else -1,
        "jump_dist_avg": statistics.mean(jump_dists) if jump_dists else -1,
        "reached": sum(1 for a in triggers if a.get("reached_slot")),
        "reached_before": reached_before,
        "overlaps": len(overlaps),
        "macro_lb": macro_lb_agg,
        "carrier_wo": carrier_wo,
        "body_pocket_overlap": body_pocket_overlap,
        "overlap_fwd_close": overlap_fwd_close,
        "tg_bg": tg_bg,
        "tg_bbad": tg_bbad,
        "carrier_dist_avg": statistics.mean(carrier_dists) if carrier_dists else -1,
        "durations": durations,
        "gen": len(gen),
        "safe": len(safe),
        "sel": len(sel),
        "gen_dir": dict(gen_dir),
        "followups": followups,
    }


def verdict(rep: dict[str, Any]) -> tuple[str, str, list[str]]:
    reasons: list[str] = []
    n = rep["overlaps"] or 1
    t10 = rep["macro_lb"].get(10, 0)
    backward = rep["gen_dir"].get("backward", 0) / rep["gen"] if rep["gen"] else 1.0

    if t10 / n >= 0.30 and rep["body_pocket_overlap"] >= 10 and rep["overlap_fwd_close"] >= 10:
        v = "PASS"
        next_step = "Body pocket real — pass-generation diagnostic log-only se Chain não usa."
    elif rep["body_pocket_overlap"] >= 3 or rep["overlap_fwd_close"] >= 3 or t10 >= V4_MACRO_T10:
        v = "MARGINAL"
        next_step = "Ajustar StageLock min_ball_ref ou reach_dist."
    else:
        v = "FAIL"
        next_step = "Pausar macro p9 wing; documentar limite estrutural."

    if rep["body_pocket_overlap"] < 10:
        reasons.append(f"body_pocket_good={rep['body_pocket_overlap']} < 10")
    if t10 / n < 0.30:
        reasons.append(f"macro T-10 {t10}/{n} ({pct(t10, n)})")
    if rep["carrier_dist_avg"] > 18:
        reasons.append(f"u10 dist→p9 avg {rep['carrier_dist_avg']:.1f}m")
    if rep["gen"] and backward >= 0.8:
        reasons.append(f"generated {backward*100:.0f}% backward")
    return v, next_step, reasons


def print_report(rep: dict[str, Any], prior_v4: str, prior_v3: str) -> None:
    n = rep["overlaps"]
    print("=== P9U10MacroHalfSpaceSupport V5 Stage-Lock Sanity ===\n")
    print("A. Build result")
    print(f"  build.log: {'present' if os.path.isfile(os.path.join(rep['root'], 'build.log')) else 'missing'}")
    print("\nB. Sanity folders")
    print(f"  root: {rep['root']}")
    print(f"  matches: {rep['n_matches']}")
    print("\nC. Runtime flag audit")
    print("  StageLock + TimingSync + LeadPocket + ReachStable expected true")
    print("\nD. Match validation")
    print(f"  valid matches: {rep['n_matches']}")
    print(f"  triggers per match: {rep['triggers_per_match']}")
    print("\nE. Trigger/timing")
    print(f"  trigger_matched: {rep['triggers']}")
    print(f"  early_ball_ref: {rep['early_ball_ref']}")
    print(f"  stages: {rep['stages']}")
    for lb in LOOKBACKS:
        print(f"  macro T-{lb}: {rep['macro_lb'].get(lb,0)}/{n} ({pct(rep['macro_lb'].get(lb,0), n)})")
    print(f"  carrier_without_assignment (offline): {rep['carrier_wo']}/{n}")
    print("\nF. StageLock")
    print(f"  switch_allowed: {rep['switch_allowed']}")
    print(f"  switch_blocked: {rep['switch_blocked']}")
    print(f"  switch_block_reason: {rep['switch_block']}")
    print(f"  switched_after_reach: {rep['switched_after']}")
    print(f"  switched_before_reach: {rep['switched_before']}")
    print(f"  p9_runs_away_keep_ball_ref: {rep['keep_ball_ref']}")
    if rep["ball_ref_age_avg"] >= 0:
        print(f"  ball_ref_age avg: {rep['ball_ref_age_avg']:.1f}c")
    if rep["jump_dist_avg"] >= 0:
        print(f"  target_jump_dist avg: {rep['jump_dist_avg']:.1f}m")
    print("\nG. Assignment/reach")
    if rep["durations"]:
        print(f"  duration avg/med: {statistics.mean(rep['durations']):.1f}/{statistics.median(rep['durations']):.1f}c")
    print(f"  reached_slot: {rep['reached']}")
    print(f"  reached before carrier: {rep['reached_before']}/{n}")
    print("\nH. Body pocket")
    print(f"  body_pocket_good (overlap): {rep['body_pocket_overlap']}/{n}")
    print(f"  u10≤15m fwd/aligned: {rep['overlap_fwd_close']}/{n}")
    print(f"  target good + body good: {rep['tg_bg']}")
    print(f"  target good + body bad: {rep['tg_bbad']}")
    if rep["carrier_dist_avg"] >= 0:
        print(f"  u10 dist→p9 avg: {rep['carrier_dist_avg']:.1f}m")
    print("\nI. Chain observation")
    print(f"  gen/safe/sel: {rep['gen']}/{rep['safe']}/{rep['sel']}")
    print(f"  generated direction: {rep['gen_dir']}")
    print("\nJ. Comparison vs V4")
    print(f"  macro T-10: V4 {V4_MACRO_T10}/{V4_OVERLAPS} → V5 {rep['macro_lb'].get(10,0)}/{n}")
    print(f"  reached_slot: V4 {V4_REACHED} → V5 {rep['reached']}")
    print(f"  body pocket: V4 {V4_BODY} → V5 {rep['body_pocket_overlap']}")
    print(f"  gen/safe/sel: V4 {V4_GEN}/{V4_SAFE}/{V4_SEL} → V5 {rep['gen']}/{rep['safe']}/{rep['sel']}")
    print("\nK. Follow-up")
    if rep["followups"]:
        for c, fu in rep["followups"].items():
            print(f"  cycle {c}: " + ", ".join(f"+{h} kept={fu.get(h,{}).get('kept')}" for h in HORIZONS))
    else:
        print("  (none)")
    print("\nL. Side effects")
    print("  (see keep_ball_ref, emergency_release in audits)")
    v, next_step, reasons = verdict(rep)
    print(f"\nM. Criteria: {v}")
    for r in reasons:
        print(f"  - {r}")
    print("\nN. Próximo passo")
    print(f"  {next_step}")
    print(f"\nComparativos: V4={prior_v4} V3={prior_v3}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument(
        "--prior-v4",
        default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_timing_sync_sanity_20260630_224007",
    )
    ap.add_argument(
        "--prior-v3",
        default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_lead_pocket_sanity_20260630_215228",
    )
    ap.add_argument("--prior-timing", default="/tmp/pv_debug/p9_u10_lead_pocket_timing_sync_audit.txt")
    args = ap.parse_args()
    rep = analyze_root(args.root)
    print_report(rep, args.prior_v4, args.prior_v3)


if __name__ == "__main__":
    main()
