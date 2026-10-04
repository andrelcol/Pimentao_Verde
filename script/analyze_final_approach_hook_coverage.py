#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter, defaultdict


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


def collect_type(root: str, event_type: str) -> list[dict]:
    rows = []
    for f in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            if r.get("type") == event_type:
                rows.append(r)
    return rows


def bucket_module(path: str) -> str:
    p = (path or "").lower()
    if "doshoot" in p or "smart_shoot" in p or "open_goal" in p or "strict_check_shoot" in p:
        return "doShoot"
    if "chainaction" in p:
        return "ChainAction"
    if "basicoffensivekick" in p:
        return "BasicOffensiveKick"
    if "feint" in p:
        return "feint"
    if "pass" in p:
        return "pass"
    if "dribble" in p:
        return "dribble"
    if "hold" in p:
        return "hold"
    return "unknown"


def analyze_root(root: str):
    pre = collect_type(root, "final_approach_pre_hook_snapshot")
    hook = collect_type(root, "final_approach_cut_in_dribble")
    hook_keys = {(int(r.get("cycle", -1)), int(r.get("unum", -1))) for r in hook}

    def rank_path(path: str) -> int:
        p = (path or "").lower()
        if p in ("preprocess_entry", "role_dokick_entry", "unknown"):
            return 0
        return 1

    by_key = {}
    for r in pre:
        key = (int(r.get("cycle", -1)), int(r.get("unum", -1)))
        prev = by_key.get(key)
        if prev is None or rank_path(str(r.get("behavior_path", ""))) > rank_path(str(prev.get("behavior_path", ""))):
            by_key[key] = r

    uniq_pre = list(by_key.values())
    kickable_by_unum = Counter()
    p911_1735_by_lane = Counter()
    reached_hook = 0
    not_reached_module = Counter()
    top_candidates = []

    for r in uniq_pre:
        unum = int(r.get("unum", -1))
        kickable = bool(r.get("kickable", False))
        if kickable:
            kickable_by_unum[unum] += 1
        dist = float(r.get("self_dist_to_goal", 999.0) or 999.0)
        lane = str(r.get("lane", "unknown"))
        key = (int(r.get("cycle", -1)), unum)
        in_1735 = 17.0 < dist <= 35.0
        if unum in (9, 10, 11) and in_1735:
            p911_1735_by_lane[lane] += 1
        seen = key in hook_keys
        if seen:
            reached_hook += 1
        else:
            not_reached_module[bucket_module(str(r.get("behavior_path", "")))] += 1
            if unum == 9 and lane == "wing" and in_1735:
                top_candidates.append(r)

    top_candidates.sort(key=lambda r: (
        float(r.get("self_dist_to_goal", 999.0) or 999.0),
        -float(r.get("open_angle", 0.0) or 0.0),
    ))

    return {
        "root": root,
        "pre_rows": len(uniq_pre),
        "hook_rows": len(hook),
        "hook_seen_pairs": len(hook_keys),
        "kickable_by_unum": dict(kickable_by_unum),
        "p911_1735_by_lane": dict(p911_1735_by_lane),
        "reached_hook": reached_hook,
        "not_reached_hook": len(uniq_pre) - reached_hook,
        "not_reached_module": dict(not_reached_module),
        "top_not_hook_p9_wing_1735": top_candidates[:20],
    }


def print_report(rep: dict):
    print(f"\n## {rep['root']}")
    print(f"- pre_hook_snapshot rows: {rep['pre_rows']}")
    print(f"- cut_in_hook rows: {rep['hook_rows']} (pairs={rep['hook_seen_pairs']})")
    print(f"- reached_hook_by_pair: {rep['reached_hook']}")
    print(f"- not_reached_hook_by_pair: {rep['not_reached_hook']}")
    print(f"- kickable_by_unum: {rep['kickable_by_unum']}")
    print(f"- p9_10_11 in 17-35 by lane: {rep['p911_1735_by_lane']}")
    print(f"- not_reached behavior distribution: {rep['not_reached_module']}")
    print("- top20 p9 wing 17-35 not reaching hook:")
    for r in rep["top_not_hook_p9_wing_1735"]:
        print(
            f"  c{r.get('cycle')} u{r.get('unum')} d={float(r.get('self_dist_to_goal',999.0)):.2f} "
            f"lane={r.get('lane')} module={r.get('behavior_path')} "
            f"courses={r.get('courses_pushed')} smart={r.get('smart_shoot_valid')} open={r.get('open_angle')}"
        )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# FinalApproach Hook Coverage")
    print("## Batches analyzed")
    for label, root in args.batch:
        print(f"- {label}: {root}")

    for label, root in args.batch:
        rep = analyze_root(root)
        print(f"\n### {label}")
        print_report(rep)


if __name__ == "__main__":
    main()
