#!/usr/bin/env python3
"""Summarize game-analysis shoot JSONL logs for the latest match under /tmp/pv_debug."""

from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional


def latest_match_dir() -> str:
    matches = sorted(glob.glob("/tmp/pv_debug/match_*"), reverse=True)
    if not matches:
        raise SystemExit("no match dirs under /tmp/pv_debug")
    return matches[0]


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_all_shoot_logs(match_dir: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for path in sorted(glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl"))):
        for row in load_jsonl(path):
            row["_log_file"] = os.path.basename(path)
            events.append(row)
    return events


def goal_l_x(row: Dict[str, Any]) -> Optional[float]:
    if row.get("goal_l_x") is not None:
        return row.get("goal_l_x")
    goal_l = row.get("goal_l")
    if isinstance(goal_l, dict):
        return goal_l.get("x")
    return None


def main() -> None:
    match_dir = latest_match_dir()
    meta_rows = load_jsonl(os.path.join(match_dir, "match_meta.jsonl"))
    events = load_all_shoot_logs(match_dir)

    print(f"MATCH_DIR={match_dir}")
    for m in meta_rows:
        print("META:", json.dumps(m, ensure_ascii=False))

    by_type = Counter(e.get("type") for e in events)
    print("\nEVENT_TOTALS")
    for t in sorted(by_type):
        print(f"  {t}: {by_type[t]}")

    summaries = [e for e in events if e.get("type") == "shoot_generator_summary"]
    kickable_final = [
        e
        for e in summaries
        if e.get("kickable") and e.get("final_third")
    ]

    print("\nFINAL_THIRD_SHOOT_DIAG (kickable + final_third summaries)")
    print(f"  kickable_final_third_summaries: {len(kickable_final)}")
    print(f"  gate_failed=none: {sum(1 for e in kickable_final if e.get('gate_failed') == 'none')}")
    print(
        f"  target_points_tested=25: "
        f"{sum(1 for e in kickable_final if e.get('target_points_tested') == 25)}"
    )
    print(
        f"  courses_pushed>0: "
        f"{sum(1 for e in kickable_final if e.get('courses_pushed', 0) > 0)}"
    )

    smart_valid = [
        e
        for e in events
        if e.get("type") == "smart_shoot_eval" and e.get("valid")
    ]
    print(f"  smart_shoot_eval valid: {len(smart_valid)}")

    print(f"  do_shoot_success: {by_type.get('do_shoot_success', 0)}")
    print(f"  smart_shoot_path kick_success=true: "
          f"{sum(1 for e in events if e.get('type')=='smart_shoot_path' and e.get('kick_success'))}")

    gate_counts = Counter(e.get("gate_failed") for e in summaries)
    print("\nALL shoot_generator_summary gate_failed:")
    for g, c in gate_counts.most_common():
        print(f"  {g}: {c}")

    early = Counter(
        e.get("empty_reason") or e.get("early_exit")
        for e in summaries
        if e.get("courses_pushed", 0) == 0
    )
    print("\nEmpty / early reasons (courses_pushed=0):")
    for r, c in early.most_common(15):
        if r:
            print(f"  {r}: {c}")

    fail_first = Counter()
    for e in summaries:
        if e.get("target_points_tested", 0) == 25 and e.get("courses_pushed", 0) == 0:
            if e.get("targets_first_fail_opponent_reach", 0) > 0:
                fail_first["opponent_reach"] += 1
            elif e.get("targets_first_fail_goalie_precheck", 0) > 0:
                fail_first["goalie_precheck"] += 1
            elif e.get("targets_first_fail_speed_search_failed", 0) > 0:
                fail_first["speed_search"] += 1
            elif e.get("targets_first_fail_unknown", 0) > 0:
                fail_first["unknown"] += 1
            else:
                fail_first["other"] += 1
    if fail_first:
        print("\nFirst-fail (25 targets, 0 pushed):")
        for k, c in fail_first.most_common():
            print(f"  {k}: {c}")

    # Top cycles to inspect: prefer kickable final third with interesting failures
    def score(row: Dict[str, Any]) -> tuple:
        return (
            1 if row.get("final_third") else 0,
            1 if row.get("kickable") else 0,
            row.get("courses_pushed", 0),
            -(row.get("self_dist_to_goal") or 999),
        )

    candidates = [e for e in events if e.get("type") == "shoot_generator_summary"]
    candidates.sort(key=score, reverse=True)

    print("\nTOP_CYCLES (shoot_generator_summary)")
    shown = 0
    for e in candidates[:10]:
        shown += 1
        reason = e.get("empty_reason") or e.get("gate_failed") or "ok"
        print(
            f"  cycle={e.get('cycle')} unum={e.get('unum')} mode={e.get('play_mode')} "
            f"self={e.get('self_pos')} ball={e.get('ball_pos')} "
            f"dist={e.get('self_dist_to_goal'):.1f} final_third={e.get('final_third')} "
            f"gate={e.get('gate_failed')} targets={e.get('target_points_tested')} "
            f"pushed={e.get('courses_pushed')} goal_l_x={goal_l_x(e)} reason={reason}"
        )
    if shown == 0:
        print("  (no shoot_generator_summary events)")


if __name__ == "__main__":
    main()
