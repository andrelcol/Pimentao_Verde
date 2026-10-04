#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter


def load_jsonl(path: str):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def collect(root: str, event_type: str) -> list[dict]:
    out = []
    for f in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            if r.get("type") == event_type:
                out.append(r)
    return out


def summarize(root: str) -> dict:
    rows = collect(root, "final_approach_cut_in_dribble")
    gates = [
        "gate_unum9", "gate_kickable", "gate_play_on", "gate_final_third",
        "gate_dist_min", "gate_dist_max", "gate_lane_wing", "gate_abs_y_min",
        "gate_abs_y_max", "gate_no_courses", "gate_selected_not_shoot",
        "gate_nearest_opp_ok", "gate_target_improves_dist", "gate_target_improves_abs_y",
    ]
    gate_pass = {g: 0 for g in gates}
    gate_fail = {g: 0 for g in gates}
    overlap = Counter()
    skip = Counter()
    applied = sum(1 for r in rows if r.get("applied"))
    would = {k: sum(1 for r in rows if r.get(k)) for k in ["would_apply_A", "would_apply_B", "would_apply_C", "would_apply_D"]}

    for r in rows:
        failed = r.get("all_failed_gates") or []
        if isinstance(failed, list):
            for g in failed:
                overlap[g] += 1
        if r.get("skip_reason"):
            skip[r["skip_reason"]] += 1
        for g in gates:
            if bool(r.get(g, False)):
                gate_pass[g] += 1
            else:
                gate_fail[g] += 1

    blocked_b_or_d = [
        r for r in rows
        if not r.get("would_apply_A", False) and (r.get("would_apply_B", False) or r.get("would_apply_D", False))
    ]
    blocked_b_or_d.sort(key=lambda r: (r.get("self_dist_to_goal", 999.0), -(r.get("expected_dist_improvement", 0.0) or 0.0)))

    def count_where(pred):
        return sum(1 for r in rows if pred(r))

    return {
        "rows": len(rows),
        "applied": applied,
        "skip_reasons": dict(skip),
        "gate_pass": gate_pass,
        "gate_fail": gate_fail,
        "gate_overlap": dict(overlap),
        "would": would,
        "would_player9": {k: count_where(lambda r, kk=k: r.get(kk) and r.get("unum") == 9) for k in would},
        "would_1730": {k: count_where(lambda r, kk=k: r.get(kk) and 17.0 < float(r.get("self_dist_to_goal", 999.0)) <= 30.0) for k in would},
        "would_3035": {k: count_where(lambda r, kk=k: r.get(kk) and 30.0 < float(r.get("self_dist_to_goal", 999.0)) <= 35.0) for k in would},
        "would_improve_both": {k: count_where(lambda r, kk=k: r.get(kk) and float(r.get("expected_dist_improvement", 0.0)) > 0 and float(r.get("expected_abs_y_improvement", 0.0)) > 0) for k in would},
        "top_blocked_b_or_d": blocked_b_or_d[:20],
    }


def print_summary(name: str, s: dict):
    print(f"\n## {name}")
    print(f"- rows: {s['rows']}")
    print(f"- applied: {s['applied']}")
    print(f"- skip_reasons: {s['skip_reasons']}")
    print(f"- gate_fail: {s['gate_fail']}")
    print(f"- gate_overlap: {s['gate_overlap']}")
    print(f"- would_apply: {s['would']}")
    print(f"- would_apply player9: {s['would_player9']}")
    print(f"- would_apply 17-30: {s['would_1730']}")
    print(f"- would_apply 30-35: {s['would_3035']}")
    print(f"- would_apply improves dist+abs_y: {s['would_improve_both']}")
    print("- top blocked by A but pass B/D:")
    for r in s["top_blocked_b_or_d"]:
        dist = float(r.get("self_dist_to_goal", 999.0) or 999.0)
        print(
            f"  c{r.get('cycle')} u{r.get('unum')} d={dist:.2f} "
            f"lane={r.get('lane')} act={r.get('selected_action_original')} "
            f"skip={r.get('skip_reason')} failed={r.get('all_failed_gates')}"
        )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=False)
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"))
    args = ap.parse_args()

    jobs = []
    if args.batch:
        jobs.extend(args.batch)
    elif args.root:
        jobs.append(("baseline", os.path.join(args.root, "baseline")))
        jobs.append(("experiment", os.path.join(args.root, "experiment")))
    else:
        raise SystemExit("Provide --root or --batch LABEL ROOT")

    print("# FinalApproachCutIn Gate Analysis")
    print("## Batches")
    for label, root in jobs:
        print(f"- {label}: {root}")
    for label, root in jobs:
        print_summary(label, summarize(root))


if __name__ == "__main__":
    main()
