#!/usr/bin/env python3
"""Analyze P9U10MacroHalfSpaceSupport V5.1 parametric stage-lock sanity (A–M)."""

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
STRICT_GAP_M = 15.0
RELAXED_GAP_M = 17.0
HORIZONS = (1, 3, 5, 10)
LOOKBACKS = (15, 12, 10, 8, 5)

V51_PARAMS = {
    "min_ball_ref_cycles": 8,
    "reach_dist": 6.5,
    "body_pocket_target_dist": 17.0,
    "max_lead_dx_before_reach": 1.0,
    "max_lead_dx_after_reach": 2.0,
    "hold_min_cycles": 14,
    "max_hold_cycles": 24,
    "freeze_cycles": 15,
}

# Prior baselines for comparison
PRIOR = {
    "v5": {"macro_t10_pct": 39.5, "body_strict": 2, "body_relaxed": 2, "dist_avg": 22.1,
           "gen": 31, "safe": 12, "sel": 1, "backward_pct": 90.0, "triggers": 208,
           "ball_ref_age": 8.1, "reached": 66},
    "v4": {"macro_t10_pct": 44.0, "body_strict": 0, "dist_avg": 23.2,
           "gen": 6, "safe": 2, "sel": 0, "backward_pct": 100.0, "triggers": 200},
}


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


def body_pocket_strict(o: dict) -> bool:
    if o.get("body_pocket_good"):
        return True
    return (
        float(o.get("u10_dist_to_p9", 99)) <= STRICT_GAP_M
        and o.get("u10_forward_aligned") in ("forward", "aligned")
        and o.get("u10_lane") == "half_space"
        and float(o.get("u10_mark_dist", 99)) >= 3.0
    )


def body_pocket_relaxed(o: dict) -> bool:
    d = float(o.get("u10_dist_to_p9", 99))
    return (
        d >= 8.0
        and d <= RELAXED_GAP_M
        and o.get("u10_forward_aligned") in ("forward", "aligned")
        and o.get("u10_lane") == "half_space"
        and float(o.get("u10_mark_dist", 99)) >= 3.0
    )


def fwd_aligned_at(o: dict, gap: float) -> bool:
    return (
        float(o.get("u10_dist_to_p9", 99)) <= gap
        and o.get("u10_forward_aligned") in ("forward", "aligned")
    )


def dir_counter(rows: list[dict], flag: str) -> Counter:
    c: Counter = Counter()
    for o in rows:
        if not o.get(flag):
            continue
        c[o.get("pass_generated_direction", "unknown")] += 1
    return c


def summarize_followup(cycles: list[int], followups: dict[int, dict]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for h in HORIZONS:
        kept = lost = trap = stagnant = wing = 0
        half = center = final_third = inside30 = chute = 0
        n = 0
        for c in cycles:
            fu = followups.get(c, {}).get(h, {})
            if not fu:
                continue
            n += 1
            if fu.get("kept"):
                kept += 1
            if fu.get("lost"):
                lost += 1
            if fu.get("trap"):
                trap += 1
            if fu.get("stagnant"):
                stagnant += 1
            if fu.get("wing"):
                wing += 1
            lane = fu.get("lane", "")
            if lane == "half_space":
                half += 1
            elif lane == "center":
                center += 1
            if fu.get("final_third"):
                final_third += 1
            if fu.get("inside30"):
                inside30 += 1
            if fu.get("chute"):
                chute += 1
        out[h] = {
            "n": n,
            "kept": kept,
            "lost": lost,
            "trap": trap,
            "stagnant": stagnant,
            "wing": wing,
            "half_space": half,
            "center": center,
            "final_third": final_third,
            "inside30": inside30,
            "chute": chute,
        }
    return out


def analyze_root(root: str) -> dict[str, Any]:
    matches = sorted(p for p in glob.glob(os.path.join(root, "match_*")) if os.path.isdir(p))
    audits: list[dict] = []
    overlaps: list[dict] = []
    triggers_per_match: dict[str, int] = defaultdict(int)
    audit_body_strict = 0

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
            if r.get("body_pocket_good"):
                audit_body_strict += 1
        for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") != OVERLAP_TYPE:
                continue
            c = int(r["cycle"])
            for lb in LOOKBACKS:
                r[f"_t{lb}"] = r.get(f"macro_active_last_{lb}") or macro_lb(c, active, lb)
            overlaps.append(r)

    triggers = [a for a in audits if a.get("trigger_matched")]
    stages = Counter(a.get("stage", "") for a in triggers)
    switch_block = Counter(
        a.get("switch_block_reason", "") for a in triggers if a.get("p9_ref_switch_blocked")
    )
    ball_ref_ages = [int(a["ball_ref_age"]) for a in triggers if int(a.get("ball_ref_age", -1)) >= 0]

    macro_lb_agg = {lb: sum(1 for o in overlaps if o.get(f"_t{lb}")) for lb in LOOKBACKS}
    carrier_wo = sum(1 for o in overlaps if o.get("carrier_without_assignment_marker"))

    body_strict = sum(1 for o in overlaps if body_pocket_strict(o))
    body_relaxed = sum(1 for o in overlaps if body_pocket_relaxed(o))
    fwd15 = sum(1 for o in overlaps if fwd_aligned_at(o, STRICT_GAP_M))
    fwd17 = sum(1 for o in overlaps if fwd_aligned_at(o, RELAXED_GAP_M))

    carrier_dists = [
        float(o["u10_dist_to_p9"]) for o in overlaps if float(o.get("u10_dist_to_p9", -1)) >= 0
    ]
    lanes = Counter(o.get("u10_lane", "?") for o in overlaps)
    marks = [
        float(o["u10_mark_dist"]) for o in overlaps if float(o.get("u10_mark_dist", -1)) >= 0
    ]

    gen = [o for o in overlaps if o.get("pass_generated")]
    safe = [o for o in overlaps if o.get("pass_safe")]
    sel = [o for o in overlaps if o.get("pass_selected")]
    gen_dir = dir_counter(overlaps, "pass_generated")
    safe_dir = dir_counter(overlaps, "pass_safe")
    sel_dir = dir_counter(overlaps, "pass_selected")
    backward_ratio = gen_dir.get("backward", 0) / len(gen) if gen else 1.0

    # Follow-up cohorts
    followups_all: dict[int, dict] = {}
    match_indices: dict[str, Any] = {}
    for md in matches:
        match_indices[md] = build_match_index(root, md)
        for o in gen:
            c = int(o["cycle"])
            followups_all[c] = reconstruct_followup(match_indices[md], c)

    cohort_cycles: dict[str, list[int]] = {
        "body_strict": [int(o["cycle"]) for o in overlaps if body_pocket_strict(o)],
        "body_relaxed": [int(o["cycle"]) for o in overlaps if body_pocket_relaxed(o)],
        "macro_t10": [int(o["cycle"]) for o in overlaps if o.get("_t10")],
        "generated": [int(o["cycle"]) for o in gen],
        "safe": [int(o["cycle"]) for o in safe],
        "selected": [int(o["cycle"]) for o in sel],
    }
    cohort_fu = {k: summarize_followup(v, followups_all) for k, v in cohort_cycles.items()}

    return {
        "root": root,
        "n_matches": len(matches),
        "triggers": len(triggers),
        "triggers_per_match": dict(triggers_per_match),
        "early_ball_ref": sum(1 for a in triggers if a.get("stage") == "early_ball_ref"),
        "transition": sum(1 for a in triggers if a.get("stage") == "transition_to_p9_ref"),
        "p9_ref": sum(1 for a in triggers if a.get("stage") == "p9_ref_pocket"),
        "stages": dict(stages),
        "switch_block": dict(switch_block),
        "switch_allowed": sum(1 for a in triggers if a.get("p9_ref_switch_allowed")),
        "switch_blocked": sum(1 for a in triggers if a.get("p9_ref_switch_blocked")),
        "switched_after": sum(1 for a in triggers if a.get("switched_after_reach")),
        "switched_before": sum(1 for a in triggers if a.get("switched_before_reach")),
        "keep_ball_ref": sum(1 for a in triggers if a.get("p9_runs_away_keep_ball_ref")),
        "ball_ref_ages": ball_ref_ages,
        "reached": sum(1 for a in triggers if a.get("reached_slot")),
        "overlaps": len(overlaps),
        "macro_lb": macro_lb_agg,
        "carrier_wo": carrier_wo,
        "body_strict": body_strict,
        "body_relaxed": body_relaxed,
        "audit_body_strict": audit_body_strict,
        "fwd15": fwd15,
        "fwd17": fwd17,
        "carrier_dists": carrier_dists,
        "lanes": dict(lanes),
        "marks": marks,
        "gen": len(gen),
        "safe": len(safe),
        "sel": len(sel),
        "gen_dir": dict(gen_dir),
        "safe_dir": dict(safe_dir),
        "sel_dir": dict(sel_dir),
        "backward_ratio": backward_ratio,
        "cohort_fu": cohort_fu,
    }


def verdict(rep: dict[str, Any]) -> tuple[str, str, list[str]]:
    reasons: list[str] = []
    n = rep["overlaps"] or 1
    t10_pct = rep["macro_lb"].get(10, 0) / n
    br = rep["backward_ratio"]
    dist = statistics.mean(rep["carrier_dists"]) if rep["carrier_dists"] else 99.0

    pass_strict = rep["body_strict"] >= 10
    fwd_gen = rep["gen_dir"].get("forward", 0)
    fwd_safe = rep["safe_dir"].get("forward", 0)
    pass_relaxed = rep["body_relaxed"] >= 15 and (fwd_gen > 0 or fwd_safe > 0)

    if t10_pct >= 0.30 and (pass_strict or pass_relaxed) and dist < PRIOR["v5"]["dist_avg"] and br < 0.80:
        v = "PASS"
        next_step = "Abrir pass-generation diagnostic log-only ou A/B pequeno de movimento."
    elif 5 <= rep["body_strict"] <= 9 or rep["body_relaxed"] > PRIOR["v5"]["body_relaxed"] or fwd_gen > 0:
        v = "MARGINAL"
        next_step = "Decidir entre ajuste final pequeno ou pausar."
    else:
        v = "FAIL"
        next_step = "Pausar linha macro p9 wing e documentar limitação estrutural."

    if t10_pct < 0.30:
        reasons.append(f"macro T-10 {pct(rep['macro_lb'].get(10,0), n)} < 30%")
    if rep["body_strict"] <= 4:
        reasons.append(f"body_pocket strict={rep['body_strict']} <= 4")
    elif rep["body_strict"] < 10:
        reasons.append(f"body_pocket strict={rep['body_strict']} < 10")
    if dist > 20:
        reasons.append(f"u10 dist→p9 avg {dist:.1f}m > 20m")
    if br >= 0.85:
        reasons.append(f"backward ratio {br*100:.0f}% >= 85%")
    elif br >= 0.80:
        reasons.append(f"backward ratio {br*100:.0f}% >= 80%")
    if rep["gen"] < PRIOR["v5"]["gen"]:
        reasons.append(f"generated {rep['gen']} < V5 {PRIOR['v5']['gen']}")
    return v, next_step, reasons


def print_report(
    rep: dict[str, Any],
    prior_v5: str,
    prior_v4: str,
    prior_v3: str,
    prior_v2: str,
) -> None:
    n = rep["overlaps"]
    dist_avg = statistics.mean(rep["carrier_dists"]) if rep["carrier_dists"] else -1
    dist_med = statistics.median(rep["carrier_dists"]) if rep["carrier_dists"] else -1
    mark_avg = statistics.mean(rep["marks"]) if rep["marks"] else -1
    ages = rep["ball_ref_ages"]

    print("=== P9U10MacroHalfSpaceSupport V5.1 Stage-Lock Parametric Sanity ===\n")
    print("A. Build result")
    print(f"  build.log: {'present' if os.path.isfile(os.path.join(rep['root'], 'build.log')) else 'missing'}")
    print("\nB. Sanity folders")
    print(f"  root: {rep['root']}")
    print(f"  matches: {rep['n_matches']}")
    print("\nC. Runtime flag audit")
    print("  StageLock + TimingSync + LeadPocket + ReachStable + SmartShoot + GameAnalysisLog expected true")
    arm = os.path.join(rep["root"], "arm_meta.json")
    if os.path.isfile(arm):
        with open(arm, encoding="utf-8") as f:
            meta = json.load(f)
        print(f"  params_v51: {meta.get('params_v51', V51_PARAMS)}")
    print("\nD. Match validation")
    print(f"  valid matches: {rep['n_matches']}")
    print(f"  triggers per match: {rep['triggers_per_match']}")

    print("\nE. StageLock params (V5.1)")
    for k, v in V51_PARAMS.items():
        print(f"  {k}: {v}")

    print("\nF. Trigger/timing")
    print(f"  trigger_matched: {rep['triggers']}")
    print(f"  early_ball_ref: {rep['early_ball_ref']}")
    print(f"  transition_to_p9_ref: {rep['transition']}")
    print(f"  p9_ref_pocket: {rep['p9_ref']}")
    print(f"  stages: {rep['stages']}")
    for lb in LOOKBACKS:
        print(f"  macro T-{lb}: {rep['macro_lb'].get(lb,0)}/{n} ({pct(rep['macro_lb'].get(lb,0), n)})")
    print(f"  carrier_without_assignment: {rep['carrier_wo']}/{n}")

    print("\nG. StageLock behavior")
    print(f"  switch_allowed: {rep['switch_allowed']}")
    print(f"  switch_blocked: {rep['switch_blocked']}")
    print(f"  switch_block_reason: {rep['switch_block']}")
    if ages:
        print(f"  ball_ref_age avg/median: {statistics.mean(ages):.1f}/{statistics.median(ages):.1f}c")
    print(f"  switched_after_reach: {rep['switched_after']}")
    print(f"  switched_before_reach: {rep['switched_before']}")
    print(f"  p9_runs_away_keep_ball_ref: {rep['keep_ball_ref']}")

    print("\nH. Body pocket")
    print(f"  body_pocket_good strict (≤15m): {rep['body_strict']}/{n}")
    print(f"  body_pocket_good relaxed (≤17m): {rep['body_relaxed']}/{n}")
    print(f"  audit body_pocket_good events: {rep['audit_body_strict']}")
    print(f"  u10≤15m forward/aligned: {rep['fwd15']}/{n}")
    print(f"  u10≤17m forward/aligned: {rep['fwd17']}/{n}")
    if dist_avg >= 0:
        print(f"  u10 dist→p9 avg/median: {dist_avg:.1f}/{dist_med:.1f}m")
    print(f"  u10 lane at carrier: {rep['lanes']}")
    if mark_avg >= 0:
        print(f"  u10 mark_dist avg: {mark_avg:.1f}m")

    print("\nI. Chain observation")
    print(f"  p9→u10 generated/safe/selected: {rep['gen']}/{rep['safe']}/{rep['sel']}")
    print(f"  generated direction: {rep['gen_dir']}")
    print(f"  safe direction: {rep['safe_dir']}")
    print(f"  selected direction: {rep['sel_dir']}")
    print(f"  backward ratio: {rep['backward_ratio']*100:.1f}%")

    print("\nJ. Comparison vs V5 / V4")
    t10 = rep["macro_lb"].get(10, 0)
    print(f"  macro T-10: V5 39.5% → V5.1 {pct(t10, n)}")
    print(f"  body strict: V5 2 → V5.1 {rep['body_strict']}")
    print(f"  body relaxed: V5.1 {rep['body_relaxed']}")
    print(f"  dist→p9: V5 {PRIOR['v5']['dist_avg']}m → V5.1 {dist_avg:.1f}m")
    print(f"  gen/safe/sel: V5 {PRIOR['v5']['gen']}/{PRIOR['v5']['safe']}/{PRIOR['v5']['sel']} → V5.1 {rep['gen']}/{rep['safe']}/{rep['sel']}")
    print(f"  backward: V5 {PRIOR['v5']['backward_pct']}% → V5.1 {rep['backward_ratio']*100:.1f}%")
    print(f"  ball_ref_age: V5 {PRIOR['v5']['ball_ref_age']}c → V5.1 {statistics.mean(ages):.1f}c" if ages else "")
    print(f"  stages ball_ref: V5 173 → V5.1 {rep['early_ball_ref']}")

    print("\nK. Follow-up reconstructed")
    for cohort, fu in rep["cohort_fu"].items():
        if not any(fu[h]["n"] for h in HORIZONS):
            continue
        print(f"  cohort={cohort}:")
        for h in HORIZONS:
            s = fu[h]
            if s["n"] == 0:
                continue
            print(
                f"    +{h} n={s['n']} kept={s['kept']} lost={s['lost']} trap={s['trap']} "
                f"stagnant={s['stagnant']} wing={s['wing']} half={s['half_space']} center={s['center']} "
                f"final_third={s['final_third']} inside30={s['inside30']} chute={s['chute']}"
            )

    print("\nL. Side effects")
    print("  u10 stuck far / central hole / marked: inspect overlap lanes + mark_dist above")
    print(f"  carrier_without_assignment: {rep['carrier_wo']}/{n}")
    print(f"  p9_runs_away_keep_ball_ref: {rep['keep_ball_ref']}")

    v, next_step, reasons = verdict(rep)
    print(f"\nM. Criteria: {v}")
    for r in reasons:
        print(f"  - {r}")
    print("\nN. Próximo passo")
    print(f"  {next_step}")
    print(f"\nComparativos: V5={prior_v5} V4={prior_v4} V3={prior_v3} V2={prior_v2}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument(
        "--prior-v5",
        default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_stage_lock_sanity_20260630_232901",
    )
    ap.add_argument(
        "--prior-v4",
        default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_timing_sync_sanity_20260630_224007",
    )
    ap.add_argument(
        "--prior-v3",
        default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_lead_pocket_sanity_20260630_215228",
    )
    ap.add_argument(
        "--prior-v2",
        default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301",
    )
    args = ap.parse_args()
    rep = analyze_root(args.root)
    print_report(rep, args.prior_v5, args.prior_v4, args.prior_v3, args.prior_v2)


if __name__ == "__main__":
    main()
