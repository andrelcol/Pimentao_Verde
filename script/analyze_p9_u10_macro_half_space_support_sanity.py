#!/usr/bin/env python3
"""Analyze P9U10MacroHalfSpaceSupport sanity batch (sections A–L)."""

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
HORIZONS = (1, 3, 5, 10)
GAP_M = 15.0
BASELINE_GAP = 0.26
TARGET_GAP = 0.40
BASELINE_SAFE_FWD = 0.06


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
            if t in (AUDIT_TYPE, FOLLOWUP_TYPE, "runtime_settings", "p9_wing_entry"):
                r["_match"] = os.path.basename(md)
                events.append(r)
    return {
        "match": os.path.basename(md),
        "dir": md,
        "runtime": next((e for e in events if e.get("type") == "runtime_settings"), None),
        "audits": [e for e in events if e.get("type") == AUDIT_TYPE],
        "followups": [e for e in events if e.get("type") == FOLLOWUP_TYPE],
        "wing_entries": [e for e in events if e.get("type") == "p9_wing_entry"],
    }


def analyze_root(root: str) -> dict[str, Any]:
    matches = [load_match(md) for md in discover_matches(root)]
    all_audits: list[dict] = []
    all_followups: list[dict] = []
    all_wing: list[dict] = []
    for m in matches:
        all_audits.extend(m["audits"])
        all_followups.extend(m["followups"])
        all_wing.extend(m["wing_entries"])

    triggers = [a for a in all_audits if a.get("trigger_matched")]
    skip_ctr = Counter(a.get("skip_reason", "") for a in all_audits if a.get("skip_reason"))
    src_ctr = Counter(a.get("target_source", "") for a in triggers)
    lane_ctr = Counter(a.get("target_lane", "") for a in triggers)

    gap_before = [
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
    move_home = [
        float(a["target_move_dist_from_home"])
        for a in triggers
        if float(a.get("target_move_dist_from_home", -1)) >= 0
    ]
    reach_est = [
        float(a["cycles_to_reach_est"])
        for a in triggers
        if float(a.get("cycles_to_reach_est", -1)) >= 0
    ]
    reached = sum(1 for a in triggers if a.get("reached_slot"))
    released = [a for a in all_audits if a.get("released")]
    release_ctr = Counter(a.get("release_reason", "") for a in released if a.get("release_reason"))
    safe_fwd_n = sum(1 for a in triggers if a.get("safe_pass_p9_to_u10_proxy"))
    move_risk = sum(1 for a in triggers if a.get("move_dist_risk"))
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

    by_anchor: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for fu in all_followups:
        key = (fu.get("_match", ""), int(fu.get("anchor_cycle", 0)))
        by_anchor[key].append(fu)

    fu_metrics: dict[str, dict[int, int]] = {
        k: dict.fromkeys(HORIZONS, 0) for k in ("kept", "lost", "trap", "stagnant", "ball_wing", "ball_hs")
    }
    pass_gen: dict[int, int] = dict.fromkeys(HORIZONS, 0)
    pass_safe: dict[int, int] = dict.fromkeys(HORIZONS, 0)
    pass_sel: dict[int, int] = dict.fromkeys(HORIZONS, 0)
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

    gap_rate = wing_gap_le15 / len(wing_events) if wing_events else 0.0
    safe_fwd_rate = safe_fwd_n / len(triggers) if triggers else 0.0

    return {
        "root": root,
        "matches": matches,
        "n_matches": len(matches),
        "all_audits": len(all_audits),
        "triggers": len(triggers),
        "wing_events": len(wing_events),
        "wing_gap_le15": wing_gap_le15,
        "gap_rate": gap_rate,
        "safe_fwd_rate": safe_fwd_rate,
        "skip_ctr": dict(skip_ctr),
        "src_ctr": dict(src_ctr),
        "lane_ctr": dict(lane_ctr),
        "gap_before_avg": statistics.mean(gap_before) if gap_before else -1,
        "dist_p9_before_avg": statistics.mean(dist_p9_before) if dist_p9_before else -1,
        "dist_p9_after_avg": statistics.mean(dist_p9_after) if dist_p9_after else -1,
        "move_home_avg": statistics.mean(move_home) if move_home else -1,
        "reach_est_avg": statistics.mean(reach_est) if reach_est else -1,
        "reached": reached,
        "released": len(released),
        "release_ctr": dict(release_ctr),
        "move_risk": move_risk,
        "mark_avg": statistics.mean(marks) if marks else -1,
        "marked_rate": sum(1 for m in marks if m < 3.0) / len(marks) if marks else 0,
        "wing_entries": len(all_wing),
        "anchors": len(by_anchor),
        "fu_metrics": fu_metrics,
        "pass_gen": pass_gen,
        "pass_safe": pass_safe,
        "pass_sel": pass_sel,
    }


def verdict(rep: dict) -> tuple[str, str, list[str]]:
    gap = rep["gap_rate"]
    safe = rep["safe_fwd_rate"]
    gen = sum(rep["pass_gen"].values())
    reasons: list[str] = []

    if gap >= TARGET_GAP and safe > BASELINE_SAFE_FWD * 1.5 and gen >= 5:
        v = "PASS"
        next_step = "Rodar A/B pequeno ou combinar com pass-to-p9 audit."
    elif gap >= 0.32 or (gap >= 0.28 and safe > BASELINE_SAFE_FWD):
        v = "MARGINAL"
        next_step = "Ajustar slot u10 ou testar conservative formation shift."
    else:
        v = "FAIL"
        next_step = "Pausar linha p9 wing macro; documentar limitação estrutural."

    if gap < BASELINE_GAP + 0.05:
        reasons.append("gap≤15m não subiu vs baseline offline (~26%).")
    if gen == 0:
        reasons.append("p9→u10 pass generated continua 0.")
    if rep["reached"] == 0 and rep["triggers"] > 20:
        reasons.append("u10 reach ruim (reached_slot=0).")

    return v, next_step, reasons


def print_report(rep: dict, prior: str) -> None:
    print("=== P9U10MacroHalfSpaceSupport Sanity Report ===\n")
    print("A. Build result")
    build_log = os.path.join(rep["root"], "build.log")
    print(f"  build.log: {'present' if os.path.isfile(build_log) else 'missing'}")
    print()
    print("B. Sanity folders")
    print(f"  root: {rep['root']}")
    print(f"  matches: {rep['n_matches']}")
    for m in rep["matches"]:
        print(f"    {m['match']}: audits={len(m['audits'])} followups={len(m['followups'])}")
    print()
    print("C. Runtime flag audit")
    for m in rep["matches"]:
        rt = m.get("runtime") or {}
        off = rt.get("OffensiveMove") or rt.get("offensive_move") or {}
        ga = rt.get("GameAnalysis") or rt.get("game_analysis") or {}
        print(
            f"  {m['match']}: macro={off.get('UseP9U10MacroHalfSpaceSupport')} "
            f"smart_shoot={rt.get('UseSmartShoot')} log={ga.get('EnableGameAnalysisLog')}"
        )
    print()
    print("E. Trigger/positioning")
    print(f"  trigger_matched: {rep['triggers']}")
    print(f"  skip reasons: {Counter(rep['skip_ctr']).most_common(8)}")
    print(f"  target_source: {rep['src_ctr']}")
    print(f"  target_lane: {rep['lane_ctr']}")
    print(f"  avg move from home: {rep['move_home_avg']:.1f}m" if rep["move_home_avg"] >= 0 else "  avg move: n/a")
    print(f"  move_dist_risk cycles: {rep['move_risk']}")
    print()
    print("F. Reach/shape")
    print(f"  u10 gap→slot avg: {rep['gap_before_avg']:.1f}m" if rep["gap_before_avg"] >= 0 else "  gap: n/a")
    print(f"  u10 dist→p9 before/after: {rep['dist_p9_before_avg']:.1f} / {rep['dist_p9_after_avg']:.1f}m")
    print(f"  cycles_to_reach_est avg: {rep['reach_est_avg']:.1f}")
    print(f"  reached_slot: {rep['reached']}")
    print(f"  released: {rep['released']} {rep['release_ctr']}")
    print()
    print("G. Critério principal")
    print(f"  gap≤15m (p9 wing triggers): {rep['wing_gap_le15']}/{rep['wing_events']} = {pct(rep['wing_gap_le15'], rep['wing_events'])}")
    print(f"    baseline offline: {BASELINE_GAP*100:.0f}%  target: {TARGET_GAP*100:.0f}%")
    print(f"  safe_fwd proxy: {rep['safe_fwd_rate']*100:.1f}% (baseline ~{BASELINE_SAFE_FWD*100:.0f}%)")
    print(f"  p9→u10 pass generated/safe/selected: {sum(rep['pass_gen'].values())}/"
          f"{sum(rep['pass_safe'].values())}/{sum(rep['pass_sel'].values())}")
    print()
    print("H. P9 wing entry")
    print(f"  p9_wing_entry count: {rep['wing_entries']}")
    print()
    print("I. Follow-up (+1/+3/+5/+10)")
    for label, data in rep["fu_metrics"].items():
        print(f"  {label}: " + " ".join(f"+{h}={data[h]}" for h in HORIZONS))
    print(f"  pass_gen: " + " ".join(f"+{h}={rep['pass_gen'][h]}" for h in HORIZONS))
    print(f"  pass_safe: " + " ".join(f"+{h}={rep['pass_safe'][h]}" for h in HORIZONS))
    print(f"  pass_sel: " + " ".join(f"+{h}={rep['pass_sel'][h]}" for h in HORIZONS))
    print()
    print("J. Side effects")
    print(f"  u10 marked at target (<3m): {rep['marked_rate']*100:.1f}%")
    print(f"  avg mark at target: {rep['mark_avg']:.1f}m" if rep["mark_avg"] >= 0 else "  mark: n/a")
    print()
    v, next_step, reasons = verdict(rep)
    print(f"K. Critérios: {v}")
    if reasons:
        for r in reasons:
            print(f"  - {r}")
    print()
    print("L. Próximo passo")
    print(f"  {next_step}")
    if prior and os.path.isfile(prior):
        print(f"\n  prior dryrun: {prior}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--prior-dryrun", default="/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt")
    args = ap.parse_args()
    rep = analyze_root(args.root)
    print_report(rep, args.prior_dryrun)


if __name__ == "__main__":
    main()
