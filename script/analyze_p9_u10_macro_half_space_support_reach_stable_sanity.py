#!/usr/bin/env python3
"""Analyze P9U10MacroHalfSpaceSupport reach-stable V2 sanity (sections A–M)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

AUDIT_TYPE = "p9_u10_macro_half_space_support_audit"
FOLLOWUP_TYPE = "p9_u10_macro_half_space_support_followup"
OVERLAP_TYPE = "p9_u10_macro_half_space_support_overlap"
HORIZONS = (1, 3, 5, 10)
GAP_M = 15.0
REACH_M = 3.0
V1_TRIGGERS = 27
V1_REACHED = 0
V1_GAP_RATE = 0.667
V1_SAFE_FWD = 0.704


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


def load_match(md: str) -> dict[str, Any]:
    events: list[dict] = []
    for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type", "")
            if t in (AUDIT_TYPE, FOLLOWUP_TYPE, OVERLAP_TYPE, "runtime_settings", "p9_wing_entry"):
                r["_match"] = os.path.basename(md)
                events.append(r)
    audits = dedupe_audits([e for e in events if e.get("type") == AUDIT_TYPE])
    active_cycles = {
        int(a["cycle"])
        for a in audits
        if a.get("trigger_matched") and a.get("cycle") is not None
    }
    overlaps = [e for e in events if e.get("type") == OVERLAP_TYPE]
    for o in overlaps:
        c = int(o.get("cycle", -1))
        o["_offline_t10"] = any(c - w <= 10 for w in active_cycles if w <= c)
        o["_offline_t8"] = any(c - w <= 8 for w in active_cycles if w <= c)
        o["_offline_t5"] = any(c - w <= 5 for w in active_cycles if w <= c)
    return {
        "match": os.path.basename(md),
        "dir": md,
        "runtime": next((e for e in events if e.get("type") == "runtime_settings"), None),
        "audits": audits,
        "followups": [e for e in events if e.get("type") == FOLLOWUP_TYPE],
        "overlaps": overlaps,
        "wing_entries": [e for e in events if e.get("type") == "p9_wing_entry"],
        "active_cycles": active_cycles,
    }


def dedupe_audits(audits: list[dict]) -> list[dict]:
    seen: set[tuple[str, int]] = set()
    out: list[dict] = []
    for a in audits:
        key = (a.get("_match", ""), int(a.get("cycle", -1)))
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    return out


def analyze_root(root: str) -> dict[str, Any]:
    matches = [load_match(md) for md in discover_matches(root)]
    all_audits: list[dict] = []
    all_followups: list[dict] = []
    all_overlaps: list[dict] = []
    for m in matches:
        all_audits.extend(m["audits"])
        all_followups.extend(m["followups"])
        all_overlaps.extend(m["overlaps"])

    all_audits = dedupe_audits(all_audits)
    triggers = [a for a in all_audits if a.get("trigger_matched")]
    applied = triggers  # audit logs omit apply; trigger_matched ≡ applied target set
    early = [a for a in all_audits if a.get("early_build_trigger")]
    skip_ctr = Counter(a.get("skip_reason", "") for a in all_audits if a.get("skip_reason"))

    triggers_by_match = Counter(a.get("_match", "") for a in triggers)
    early_by_match = Counter(a.get("_match", "") for a in early)

    ages = [int(a.get("assignment_age", 0)) for a in applied if int(a.get("assignment_age", 0)) >= 0]
    hold_active = sum(1 for a in applied if a.get("hold_active"))
    blocked_hold = sum(1 for a in applied if a.get("release_blocked_by_hold"))
    blocked_grace = sum(1 for a in applied if a.get("release_blocked_by_grace"))
    blocked_reducing = sum(1 for a in applied if a.get("release_blocked_by_reducing_distance"))
    frozen = sum(1 for a in applied if a.get("target_frozen"))
    target_moves = [
        float(a.get("target_move_dist", 0))
        for a in applied
        if float(a.get("target_move_dist", 0)) > 0.01
    ]

    released = [a for a in all_audits if a.get("released")]
    release_ctr = Counter(
        a.get("final_release_reason") or a.get("release_reason", "")
        for a in released
        if a.get("final_release_reason") or a.get("release_reason")
    )
    release_before_10 = sum(
        1 for a in released if int(a.get("assignment_age", 99)) < 10
    )
    release_after_10 = sum(
        1 for a in released if int(a.get("assignment_age", 0)) >= 10
    )
    emergency = sum(1 for a in released if a.get("emergency_release"))

    gap_vals = [
        float(a["u10_gap_to_slot"]) for a in triggers if float(a.get("u10_gap_to_slot", -1)) >= 0
    ]
    dist_p9_before = [
        float(a["u10_dist_to_p9_before"])
        for a in triggers
        if float(a.get("u10_dist_to_p9_before", -1)) >= 0
    ]
    dist_p9_after = [
        float(a["u10_dist_to_p9_after_target"])
        for a in triggers
        if float(a.get("u10_dist_to_p9_after_target", -1)) >= 0
    ]
    reach_est = [
        float(a["cycles_to_reach_est"])
        for a in triggers
        if float(a.get("cycles_to_reach_est", -1)) >= 0
    ]
    reached = sum(1 for a in triggers if a.get("reached_slot"))
    reached_le3 = sum(
        1 for a in triggers
        if float(a.get("u10_gap_to_slot", 99)) <= REACH_M
    )
    safe_fwd_n = sum(1 for a in triggers if a.get("safe_pass_p9_to_u10_proxy"))
    marks = [
        float(a["mark_dist_at_target"])
        for a in triggers
        if float(a.get("mark_dist_at_target", -1)) >= 0
    ]

    wing_events = [a for a in triggers if a.get("p9_wide") or a.get("p9_lane") == "wing"]
    wing_gap_le15 = sum(
        1
        for a in wing_events
        if 0 <= float(a.get("u10_dist_to_p9_after_target", a.get("u10_dist_to_p9_before", -1))) <= GAP_M
    )
    gap_le15_slot = sum(1 for a in triggers if 0 <= float(a.get("u10_gap_to_slot", -1)) <= GAP_M)

    overlaps = all_overlaps
    macro_near_wing_10 = sum(1 for o in overlaps if o.get("_offline_t10"))
    macro_near_wing_8 = sum(1 for o in overlaps if o.get("_offline_t8"))
    macro_near_wing_5 = sum(1 for o in overlaps if o.get("_offline_t5"))
    macro_near_pass_p9 = sum(1 for o in overlaps if o.get("macro_active_near_pass_to_p9"))
    overlap_dist_p9 = [
        float(o["u10_dist_to_p9"]) for o in overlaps if float(o.get("u10_dist_to_p9", -1)) >= 0
    ]
    overlap_gap = [
        float(o["u10_gap_to_slot"]) for o in overlaps if float(o.get("u10_gap_to_slot", -1)) >= 0
    ]
    overlap_u10_near = sum(
        1 for o in overlaps if 0 <= float(o.get("u10_dist_to_p9", 99)) <= GAP_M
    )
    p9_u10_gen = sum(1 for o in overlaps if o.get("pass_generated"))
    p9_u10_safe = sum(1 for o in overlaps if o.get("pass_safe"))
    p9_u10_sel = sum(1 for o in overlaps if o.get("pass_selected"))

    by_anchor: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for fu in all_followups:
        key = (fu.get("_match", ""), int(fu.get("anchor_cycle", 0)))
        by_anchor[key].append(fu)

    fu_metrics: dict[str, dict[int, int]] = {
        k: dict.fromkeys(HORIZONS, 0)
        for k in ("kept", "lost", "trap", "stagnant", "ball_wing", "ball_hs")
    }
    pass_gen: dict[int, int] = dict.fromkeys(HORIZONS, 0)
    pass_safe: dict[int, int] = dict.fromkeys(HORIZONS, 0)
    pass_sel: dict[int, int] = dict.fromkeys(HORIZONS, 0)
    final_third: dict[int, int] = dict.fromkeys(HORIZONS, 0)
    inside30: dict[int, int] = dict.fromkeys(HORIZONS, 0)
    for rows in by_anchor.values():
        by_h = {int(r.get("horizon", -1)): r for r in rows}
        for h in HORIZONS:
            r = by_h.get(h)
            if not r:
                continue
            for k in fu_metrics:
                if r.get(k) or (k == "ball_hs" and r.get("ball_half_space_center")):
                    fu_metrics[k][h] += 1
            if r.get("pass_generated"):
                pass_gen[h] += 1
            if r.get("pass_safe"):
                pass_safe[h] += 1
            if r.get("pass_selected"):
                pass_sel[h] += 1
            if r.get("final_third"):
                final_third[h] += 1
            if r.get("inside30"):
                inside30[h] += 1

    gap_rate = wing_gap_le15 / len(wing_events) if wing_events else 0.0
    safe_fwd_rate = safe_fwd_n / len(triggers) if triggers else 0.0

    return {
        "root": root,
        "matches": matches,
        "n_matches": len(matches),
        "all_audits": len(all_audits),
        "triggers": len(triggers),
        "applied": len(applied),
        "early": len(early),
        "skip_ctr": dict(skip_ctr),
        "triggers_by_match": dict(triggers_by_match),
        "early_by_match": dict(early_by_match),
        "ages": ages,
        "hold_active": hold_active,
        "blocked_hold": blocked_hold,
        "blocked_grace": blocked_grace,
        "blocked_reducing": blocked_reducing,
        "frozen": frozen,
        "target_moves": target_moves,
        "released": len(released),
        "release_ctr": dict(release_ctr),
        "release_before_10": release_before_10,
        "release_after_10": release_after_10,
        "emergency": emergency,
        "gap_vals_avg": statistics.mean(gap_vals) if gap_vals else -1,
        "dist_p9_before_avg": statistics.mean(dist_p9_before) if dist_p9_before else -1,
        "dist_p9_after_avg": statistics.mean(dist_p9_after) if dist_p9_after else -1,
        "reach_est_avg": statistics.mean(reach_est) if reach_est else -1,
        "reached": reached,
        "reached_le3": reached_le3,
        "gap_le15_slot": gap_le15_slot,
        "wing_events": len(wing_events),
        "wing_gap_le15": wing_gap_le15,
        "gap_rate": gap_rate,
        "safe_fwd_rate": safe_fwd_rate,
        "mark_avg": statistics.mean(marks) if marks else -1,
        "marked_rate": sum(1 for m in marks if m < 3.0) / len(marks) if marks else 0,
        "overlaps": len(overlaps),
        "macro_near_wing_10": macro_near_wing_10,
        "macro_near_wing_8": macro_near_wing_8,
        "macro_near_wing_5": macro_near_wing_5,
        "macro_near_pass_p9": macro_near_pass_p9,
        "overlap_dist_p9_avg": statistics.mean(overlap_dist_p9) if overlap_dist_p9 else -1,
        "overlap_gap_avg": statistics.mean(overlap_gap) if overlap_gap else -1,
        "overlap_u10_near": overlap_u10_near,
        "p9_u10_gen": p9_u10_gen,
        "p9_u10_safe": p9_u10_safe,
        "p9_u10_sel": p9_u10_sel,
        "anchors": len(by_anchor),
        "fu_metrics": fu_metrics,
        "pass_gen": pass_gen,
        "pass_safe": pass_safe,
        "pass_sel": pass_sel,
        "final_third": final_third,
        "inside30": inside30,
    }


def verdict(rep: dict) -> tuple[str, str, list[str]]:
    reasons: list[str] = []
    t = rep["triggers"]
    reached = rep["reached"]
    gap = rep["gap_rate"]
    safe = rep["safe_fwd_rate"]
    near10 = rep["macro_near_wing_10"]
    near8 = rep["macro_near_wing_8"]
    lost_trap = rep["fu_metrics"]["lost"][3] + rep["fu_metrics"]["trap"][3]

    if (
        t >= V1_TRIGGERS * 1.5
        and len(rep["triggers_by_match"]) >= 3
        and near8 > 0
        and reached > 0
        and gap >= 0.40
        and safe >= V1_SAFE_FWD * 0.85
    ):
        v = "PASS"
        next_step = "Abrir diagnóstico p9→u10 pass generation/score."
    elif (
        (reached > 0 or gap > V1_GAP_RATE * 0.9)
        and t > V1_TRIGGERS
        and near10 > 0
        and lost_trap <= 5
    ):
        v = "MARGINAL"
        next_step = "Ajustar overlap/trigger ou seguir para Chain audit se reach ok."
    else:
        v = "FAIL"
        if t <= V1_TRIGGERS:
            next_step = "Ajustar trigger build-up ou pausar linha."
        elif rep["release_before_10"] > rep["release_after_10"]:
            next_step = "Aumentar hold/hysteresis."
        else:
            next_step = "Pausar macro se side effects altos."

    if t <= V1_TRIGGERS:
        reasons.append(f"trigger_matched={t} não aumentou claramente vs V1 ({V1_TRIGGERS}).")
    if near8 == 0 and near10 == 0:
        reasons.append("macro active T-8/T-10 continua 0% (offline recomputation).")
    if reached == 0:
        reasons.append("reached_slot continua 0.")
    if gap < 0.40:
        reasons.append(f"gap≤15m={gap*100:.1f}% abaixo de 40%.")
    if rep["marked_rate"] > 0.35:
        reasons.append("u10 marcado no target acima do tolerável.")

    return v, next_step, reasons


def print_report(rep: dict, prior_v1: str, prior_audit: str, prior_dryrun: str) -> None:
    print("=== P9U10MacroHalfSpaceSupport Reach-Stable V2 Sanity ===\n")
    print("A. Build result")
    build_log = os.path.join(rep["root"], "build.log")
    print(f"  build.log: {'present OK' if os.path.isfile(build_log) else 'missing'}")
    print()
    print("B. Sanity folders")
    print(f"  root: {rep['root']}")
    print(f"  matches: {rep['n_matches']}")
    for m in rep["matches"]:
        print(
            f"    {m['match']}: audits={len(m['audits'])} "
            f"overlaps={len(m['overlaps'])} followups={len(m['followups'])}"
        )
    print()
    print("C. Runtime flag audit")
    for m in rep["matches"]:
        rt = m.get("runtime") or {}
        off = rt.get("OffensiveMove") or rt.get("offensive_move") or {}
        ga = rt.get("GameAnalysis") or rt.get("game_analysis") or {}
        print(
            f"  {m['match']}: macro={off.get('UseP9U10MacroHalfSpaceSupport')} "
            f"reach_stable={off.get('UseP9U10MacroHalfSpaceSupportReachStable')} "
            f"hold_min={off.get('P9U10MacroHalfSpaceHoldMinCycles')} "
            f"log={ga.get('EnableGameAnalysisLog')}"
        )
    print()
    print("D. Match validation")
    print(f"  valid matches: {rep['n_matches']}")
    print()
    print("E. Trigger")
    print(f"  trigger_matched: {rep['triggers']} (V1={V1_TRIGGERS})")
    print(f"  early_build_trigger: {rep['early']}")
    print(f"  applied cycles: {rep['applied']}")
    print(f"  skip reasons: {Counter(rep['skip_ctr']).most_common(10)}")
    print(f"  triggers by match: {rep['triggers_by_match']}")
    print(f"  early by match: {rep['early_by_match']}")
    print(f"  matches with triggers: {len(rep['triggers_by_match'])}")
    print()
    print("F. Hold/release")
    if rep["ages"]:
        print(
            f"  assignment_age avg/median: "
            f"{statistics.mean(rep['ages']):.1f} / {statistics.median(rep['ages']):.1f}"
        )
    print(f"  hold_active cycles: {rep['hold_active']}")
    print(f"  release_blocked_by_hold: {rep['blocked_hold']}")
    print(f"  release_blocked_by_grace: {rep['blocked_grace']}")
    print(f"  release_blocked_by_reducing_distance: {rep['blocked_reducing']}")
    print(f"  final_release_reason: {rep['release_ctr']}")
    print(f"  releases before/after 10 cycles: {rep['release_before_10']}/{rep['release_after_10']}")
    print(f"  emergency_release: {rep['emergency']}")
    print(f"  target_frozen cycles: {rep['frozen']}")
    if rep["target_moves"]:
        print(f"  target_move_dist avg: {statistics.mean(rep['target_moves']):.2f}m")
    print()
    print("G. Reach")
    print(f"  reached_slot: {rep['reached']} (V1={V1_REACHED})")
    print(f"  gap≤3m at trigger: {rep['reached_le3']}")
    print(f"  gap≤15m at slot: {rep['gap_le15_slot']}/{rep['triggers']} = {pct(rep['gap_le15_slot'], rep['triggers'])}")
    print(f"  u10 gap→slot avg: {rep['gap_vals_avg']:.1f}m" if rep["gap_vals_avg"] >= 0 else "  gap: n/a")
    print(f"  u10 dist→p9 before/after: {rep['dist_p9_before_avg']:.1f} / {rep['dist_p9_after_avg']:.1f}m")
    print(f"  cycles_to_reach_est avg: {rep['reach_est_avg']:.1f}")
    print(f"  gap≤15m p9 wing: {rep['wing_gap_le15']}/{rep['wing_events']} = {pct(rep['wing_gap_le15'], rep['wing_events'])}")
    print(f"  safe_fwd proxy: {rep['safe_fwd_rate']*100:.1f}% (V1={V1_SAFE_FWD*100:.1f}%)")
    print(f"  mark at target avg: {rep['mark_avg']:.1f}m" if rep["mark_avg"] >= 0 else "  mark: n/a")
    print()
    print("H. Overlap com p9 wing")
    print(f"  p9 wing carrier overlap events: {rep['overlaps']}")
    print(f"  macro active T-10/T-8/T-5 (offline from p10 audits): "
          f"{rep['macro_near_wing_10']}/{rep['macro_near_wing_8']}/{rep['macro_near_wing_5']}")
    if rep["overlaps"]:
        print(
            f"    rates: T-10={pct(rep['macro_near_wing_10'], rep['overlaps'])} "
            f"T-8={pct(rep['macro_near_wing_8'], rep['overlaps'])}"
        )
    print(f"  macro active near pass_to_p9 (5c): {rep['macro_near_pass_p9']}")
    if rep["overlap_dist_p9_avg"] >= 0:
        print(f"  u10 dist→p9 at p9 carrier avg: {rep['overlap_dist_p9_avg']:.1f}m")
    if rep["overlap_gap_avg"] >= 0:
        print(f"  u10 gap→slot at p9 carrier avg: {rep['overlap_gap_avg']:.1f}m")
    print(f"  u10 near p9 (≤15m) at carrier: {rep['overlap_u10_near']}/{rep['overlaps']}")
    print()
    print("I. Chain (observação)")
    print(f"  p9→u10 at overlap generated/safe/selected: {rep['p9_u10_gen']}/{rep['p9_u10_safe']}/{rep['p9_u10_sel']}")
    print(f"  followup pass gen: {sum(rep['pass_gen'].values())}")
    print()
    print("J. Follow-up (+1/+3/+5/+10)")
    for label, data in rep["fu_metrics"].items():
        print(f"  {label}: " + " ".join(f"+{h}={data[h]}" for h in HORIZONS))
    print(f"  final_third: " + " ".join(f"+{h}={rep['final_third'][h]}" for h in HORIZONS))
    print(f"  inside30: " + " ".join(f"+{h}={rep['inside30'][h]}" for h in HORIZONS))
    print(f"  pass_gen/safe/sel: {sum(rep['pass_gen'].values())}/"
          f"{sum(rep['pass_safe'].values())}/{sum(rep['pass_sel'].values())}")
    print()
    print("K. Side effects")
    print(f"  u10 marked at target (<3m): {rep['marked_rate']*100:.1f}%")
    print(f"  followup lost+3: {rep['fu_metrics']['lost'][3]} trap+3: {rep['fu_metrics']['trap'][3]}")
    print()
    v, next_step, reasons = verdict(rep)
    print(f"L. Critérios: {v}")
    if reasons:
        for r in reasons:
            print(f"  - {r}")
    print()
    print("M. Próximo passo")
    print(f"  {next_step}")
    print()
    print("Comparativos:")
    if prior_v1 and os.path.isdir(prior_v1):
        print(f"  V1 batch: {prior_v1}")
    if prior_audit and os.path.isfile(prior_audit):
        print(f"  reach audit: {prior_audit}")
    if prior_dryrun and os.path.isfile(prior_dryrun):
        print(f"  dryrun: {prior_dryrun}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--prior-v1", default="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_sanity_20260630_155036")
    ap.add_argument("--prior-reach-audit", default="/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt")
    ap.add_argument("--prior-dryrun", default="/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt")
    args = ap.parse_args()
    rep = analyze_root(args.root)
    print_report(rep, args.prior_v1, args.prior_reach_audit, args.prior_dryrun)


if __name__ == "__main__":
    main()
