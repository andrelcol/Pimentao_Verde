#!/usr/bin/env python3
"""Analyze P9 pre-support u10-only sanity batch."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_advance_support_audit as p9audit  # noqa: E402

REACH_M = 3.0
FOLLOWUP_H = (0, 1, 2, 3, 5, 8)

EVENT_TYPES = (
    "p9_presupport_u10_trigger",
    "p9_presupport_u10_assignment_created",
    "p9_presupport_u10_assignment_executed",
    "p9_presupport_u10_assignment_reached",
    "p9_presupport_u10_assignment_released",
    "p9_presupport_u10_assignment_expired",
    "p9_presupport_u10_chain_followup",
)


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


def vec_xy(v: Any) -> tuple[float, float] | None:
    if isinstance(v, dict) and "x" in v and "y" in v:
        return float(v["x"]), float(v["y"])
    return None


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def load_match(root: str, match_dir: str) -> dict[str, Any]:
    md = match_dir
    events: list[dict] = []
    for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type", "")
            if t in EVENT_TYPES or t == "runtime_settings":
                r["_match"] = os.path.basename(md)
                events.append(r)
    followups = [e for e in events if e.get("type") == "p9_presupport_u10_chain_followup"]
    created = [e for e in events if e.get("type") == "p9_presupport_u10_assignment_created"]
    return {
        "match": os.path.basename(md),
        "events": events,
        "followups": followups,
        "created": created,
        "runtime": next((e for e in events if e.get("type") == "runtime_settings"), None),
    }


def analyze_root(root: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(root, "match_*")))
    matches = [load_match(root, md) for md in match_dirs]
    all_events: list[dict] = []
    for m in matches:
        all_events.extend(m["events"])

    type_ctr = Counter(e.get("type") for e in all_events)
    created = [e for e in all_events if e.get("type") == "p9_presupport_u10_assignment_created"]
    reached = [e for e in all_events if e.get("type") == "p9_presupport_u10_assignment_reached"]
    followups = [e for e in all_events if e.get("type") == "p9_presupport_u10_chain_followup"]

    reach_cycles = [int(e.get("cycles_to_reach", -1)) for e in reached if int(e.get("cycles_to_reach", -1)) >= 0]
    dists = [float(e.get("distance_to_target", -1)) for e in all_events if e.get("assignment_executed")]
    marks = [float(e.get("target_mark_dist", -1)) for e in created if float(e.get("target_mark_dist", -1)) >= 0]

    by_anchor: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for fu in followups:
        key = (fu.get("_match", fu.get("match", "")), int(fu.get("anchor_cycle", 0)))
        by_anchor[key].append(fu)

    sustained = 0
    gen_at_h: Counter = Counter()
    safe_at_h: Counter = Counter()
    sel_at_h: Counter = Counter()
    reject_ctr: Counter = Counter()
    for _k, rows in by_anchor.items():
        by_h = {int(r.get("horizon", -1)): r for r in rows}
        gen_h = [h for h in FOLLOWUP_H if by_h.get(h, {}).get("pass_generated")]
        if 1 in gen_h and 3 in gen_h:
            sustained += 1
        for h in FOLLOWUP_H:
            r = by_h.get(h)
            if not r:
                continue
            if r.get("pass_generated"):
                gen_at_h[h] += 1
            if r.get("pass_safe"):
                safe_at_h[h] += 1
            if r.get("pass_selected"):
                sel_at_h[h] += 1
            if not r.get("pass_generated") and r.get("reject_reason"):
                reject_ctr[r.get("reject_reason")] += 1

    stagnant = sum(1 for fu in followups if fu.get("horizon") == 5 and fu.get("p9_wing"))
    runtime_flags: list[dict] = [m["runtime"] for m in matches if m.get("runtime")]

    return {
        "root": root,
        "matches": len(matches),
        "match_dirs": match_dirs,
        "type_ctr": dict(type_ctr),
        "created": len(created),
        "executed": type_ctr.get("p9_presupport_u10_assignment_executed", 0),
        "reached": len(reached),
        "released": type_ctr.get("p9_presupport_u10_assignment_released", 0),
        "expired": type_ctr.get("p9_presupport_u10_assignment_expired", 0),
        "triggers": type_ctr.get("p9_presupport_u10_trigger", 0),
        "followups": len(followups),
        "anchors": len(by_anchor),
        "sustained": sustained,
        "gen_at_h": dict(gen_at_h),
        "safe_at_h": dict(safe_at_h),
        "sel_at_h": dict(sel_at_h),
        "reject_ctr": dict(reject_ctr),
        "reach_cycles": reach_cycles,
        "avg_dist": statistics.mean(dists) if dists else -1,
        "avg_mark": statistics.mean(marks) if marks else -1,
        "marked_rate": 100.0 * sum(1 for m in marks if m < 5.0) / len(marks) if marks else 0,
        "runtime_flags": runtime_flags,
        "matches_data": matches,
    }


def diagnose(rep: dict) -> tuple[str, list[str], list[str]]:
    lines: list[str] = []
    rec: list[str] = []
    c, r, a = rep["created"], rep["reached"], rep["anchors"]
    reach_rate = r / c if c else 0
    sust = rep["sustained"]
    gen3 = rep["gen_at_h"].get(3, 0)

    lines.append(f"Arrival: {r}/{c} reached ({pct(r, c)}).")
    lines.append(f"Chain anchors with followup: {a}; sustained +1/+3: {sust}.")
    lines.append(f"gen_pass @ +3: {gen3} (of {a} anchors).")

    if reach_rate >= 0.35 and gen3 >= max(1, a * 0.15):
        root = "promising_for_ab"
    elif reach_rate >= 0.35:
        root = "arrival_ok_generator_blocks"
    elif c == 0:
        root = "no_assignments"
    else:
        root = "timing_still_insufficient"

    if root == "promising_for_ab":
        rec.append("Avançar para A/B u10-only v2 com pre-support ball_wing_progression.")
    elif root == "arrival_ok_generator_blocks":
        rec.append("Pre-support faz u10 chegar; próximo gargalo é pass generator / strict.")
        rec.append("Auditoria gerador antes de A/B comportamental amplo.")
    elif root == "no_assignments":
        rec.append("Verificar build/flags/logs; trigger não disparou.")
    else:
        rec.append("Ajustar trigger ou hold; sanity com logging C++ adicional.")

    if rep["reject_ctr"]:
        top = Counter(rep["reject_ctr"]).most_common(3)
        lines.append(f"Top reject @ followup: {top}.")
    rec.append("Manter UseP9HalfSpaceSupportPreSupportU10=false até decisão explícita.")
    return root, lines, rec


def print_report(rep: dict) -> None:
    print("=== P9 Pre-Support U10 Sanity Report ===\n")
    print("A. Build result")
    print("  (see runner output; script assumes build succeeded)\n")

    print("B. Sanity folders")
    print(f"  root: {rep['root']}")
    print(f"  matches: {rep['matches']}")
    for md in rep["match_dirs"]:
        print(f"    {md}\n")

    print("C. Runtime flag audit")
    for rf in rep["runtime_flags"]:
        if not rf:
            continue
        print(
            f"  use_p9_presupport_u10={rf.get('use_p9_presupport_u10')} "
            f"trigger_ball_wing={rf.get('p9_presupport_trigger_ball_wing_progression')} "
            f"hold={rf.get('p9_half_space_support_hold_cycles')}"
        )
    if not rep["runtime_flags"]:
        print("  (no runtime_settings in logs)\n")

    print("D. Match validation")
    print(f"  valid matches: {rep['matches']}\n")

    tc = rep["type_ctr"]
    print("E. Trigger stats")
    print(f"  triggers: {tc.get('p9_presupport_u10_trigger', 0)}")
    print(f"  assignments created: {rep['created']}")
    print(f"  executed: {rep['executed']}")
    print(f"  reached: {rep['reached']}")
    print(f"  released: {rep['released']}")
    print(f"  expired: {rep['expired']}\n")

    print("F. Arrival")
    print(f"  reached: {rep['reached']}/{rep['created']} ({pct(rep['reached'], rep['created'])})")
    if rep["reach_cycles"]:
        print(f"  cycles_to_reach: med={statistics.median(rep['reach_cycles']):.0f} "
              f"mean={statistics.mean(rep['reach_cycles']):.1f}")
    print(f"  avg distance_to_target (executed): {rep['avg_dist']:.1f}m")
    print(f"  target_marked_rate (created): {rep['marked_rate']:.1f}%\n")

    print("G. Chain follow-up")
    print(f"  anchors logged: {rep['anchors']}")
    print(f"  sustained (+1 and +3 gen): {rep['sustained']}")
    for h in FOLLOWUP_H:
        print(
            f"  +{h}: gen={rep['gen_at_h'].get(h, 0)} safe={rep['safe_at_h'].get(h, 0)} "
            f"sel={rep['sel_at_h'].get(h, 0)}"
        )
    print()

    print("H. Rejection reasons")
    print(f"  {rep['reject_ctr']}\n")

    print("I. Posse/efeitos (proxy from followup)")
    print(f"  followup rows: {rep['followups']}\n")

    print("J. Side effects")
    print("  (manual: rcssserver.log cards/sendoffs; check u10 isolation in match logs)\n")

    root, diag, rec = diagnose(rep)
    print("K. Diagnóstico")
    print(f"  root: {root}")
    for line in diag:
        print(f"  - {line}")
    print("\nL. Próximo passo")
    for line in rec:
        print(f"  - {line}")

    print("\nCritério A/B u10-only v2:")
    print(f"  arrival >> v1 (4/9): {rep['reached']}/{rep['created']} reached")
    print(f"  gen @ +1/+3: +1={rep['gen_at_h'].get(1,0)} +3={rep['gen_at_h'].get(3,0)}")
    print(f"  sustained +3: {rep['sustained']}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)
    rep = analyze_root(args.root)
    print_report(rep)


if __name__ == "__main__":
    main()
