#!/usr/bin/env python3
"""Summarize offensive kick decisions from player_XX_decision.jsonl logs."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple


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


def find_match_dirs(root: str) -> List[str]:
    if os.path.isdir(root) and glob.glob(os.path.join(root, "player_*_decision.jsonl")):
        return [root]
    dirs = sorted(
        d
        for d in glob.glob(os.path.join(root, "match_*"))
        if os.path.isdir(d) and glob.glob(os.path.join(d, "player_*_decision.jsonl"))
    )
    if dirs:
        return dirs
    return sorted(
        d
        for d in glob.glob("/tmp/pv_debug/match_*")
        if os.path.isdir(d) and glob.glob(os.path.join(d, "player_*_decision.jsonl"))
    )


def pos_xy(row: Dict[str, Any], key: str) -> Tuple[Optional[float], Optional[float]]:
    p = row.get(key)
    if isinstance(p, dict):
        return p.get("x"), p.get("y")
    return None, None


def stats(vals: List[float]) -> Dict[str, float]:
    if not vals:
        return {}
    return {
        "min": min(vals),
        "median": statistics.median(vals),
        "mean": statistics.mean(vals),
        "max": max(vals),
        "n": len(vals),
    }


def fmt_stats(s: Dict[str, float]) -> str:
    if not s:
        return "n=0"
    return (
        f"n={int(s['n'])} min={s['min']:.2f} med={s['median']:.2f} "
        f"avg={s['mean']:.2f} max={s['max']:.2f}"
    )


def load_decisions(match_dir: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for path in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        for row in load_jsonl(path):
            if row.get("type") == "kick_decision":
                row["_match_dir"] = match_dir
                events.append(row)
    return events


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "root",
        nargs="?",
        default="/tmp/pv_debug/batch_runs",
    )
    args = ap.parse_args()

    root = args.root
    if os.path.isdir(root):
        subs = sorted(
            [os.path.join(root, d) for d in os.listdir(root) if d.startswith("20")],
            reverse=True,
        )
        if subs and os.path.isdir(subs[0]):
            root = subs[0]

    match_dirs = find_match_dirs(root)
    if not match_dirs:
        raise SystemExit(f"no match dirs with decision logs under {root}")

    all_events: List[Dict[str, Any]] = []
    print(f"OFFENSIVE_DECISION_ANALYSIS matches={len(match_dirs)}")
    print("MATCH_FOLDERS:")
    for d in match_dirs:
        print(f"  {d}")
        all_events.extend(load_decisions(d))

    print(f"\ntotal kick_decisions: {len(all_events)}")

    by_player = Counter(e.get("unum") for e in all_events)
    print("\n=== OFFENSIVE ACTION DISTRIBUTION BY PLAYER ===")
    for u, c in sorted(by_player.items()):
        actions = Counter(
            e.get("selected_action") for e in all_events if e.get("unum") == u
        )
        print(f"  player {u}: total={c} actions={dict(actions)}")

    for unum in (9, 10, 11):
        rows = [e for e in all_events if e.get("unum") == unum]
        dists = [e["self_dist_to_goal"] for e in rows if e.get("self_dist_to_goal") is not None]
        abs_y = []
        for e in rows:
            _, y = pos_xy(e, "self_pos")
            if y is not None:
                abs_y.append(abs(y))
        lanes = Counter(e.get("self_lane") for e in rows)
        actions = Counter(e.get("selected_action") for e in rows)
        print(f"\n=== PLAYER {unum} ===")
        print(f"  decisions={len(rows)}")
        print(f"  self_lane: {dict(lanes)}")
        print(f"  actions: {dict(actions)}")
        print(f"  self_dist_to_goal: {fmt_stats(stats(dists))}")
        print(f"  self abs(y): {fmt_stats(stats(abs_y))}")
        opp_d = [e["nearest_opponent_dist"] for e in rows if e.get("nearest_opponent_dist", -1) >= 0]
        print(f"  nearest_opponent_dist when kickable: {fmt_stats(stats(opp_d))}")

    pass_rows = [e for e in all_events if e.get("selected_action") == "pass"]
    pass_lanes = Counter(e.get("receiver_lane") or e.get("target_lane") for e in pass_rows)
    print("\n=== PASS TARGETS BY LANE ===")
    for lane, c in pass_lanes.most_common():
        print(f"  {lane}: {c}")

    drib_rows = [
        e for e in all_events if e.get("selected_action") == "dribble"
    ]
    drib_lanes = Counter(e.get("target_lane") for e in drib_rows)
    drib_dir = Counter(e.get("dribble_direction") for e in drib_rows)
    print("\n=== DRIBBLE TARGETS BY LANE ===")
    for lane, c in drib_lanes.most_common():
        print(f"  target_lane {lane}: {c}")
    print("dribble_direction:")
    for d, c in drib_dir.most_common():
        print(f"  {d}: {c}")

    kf = [
        e
        for e in all_events
        if e.get("kickable") and e.get("final_third")
    ]
    print(f"\n=== FINAL-THIRD KICKABLE DECISIONS: {len(kf)} ===")
    kf_by_player_lane = Counter(
        (e.get("unum"), e.get("self_lane")) for e in kf
    )
    for (u, lane), c in kf_by_player_lane.most_common(20):
        print(f"  player {u} lane={lane}: {c}")

    wide_marked = []
    for e in all_events:
        lane = e.get("self_lane")
        if lane not in ("wing", "half_space"):
            continue
        opp = e.get("nearest_opponent_dist")
        if opp is None or opp < 0 or opp > 6.0:
            continue
        act = e.get("selected_action")
        drib_dir = e.get("dribble_direction")
        if act in ("pass", "dribble") and drib_dir == "toward_center":
            continue
        if act in ("pass",) and (e.get("receiver_lane") in ("center", "half_space")):
            continue
        wide_marked.append(e)

    wide_marked.sort(
        key=lambda e: (
            0 if e.get("self_lane") == "wing" else 1,
            -(e.get("nearest_opponent_dist") or 0),
        )
    )
    print("\n=== TOP 10 WIDE + MARKED (no central pass/dribble) ===")
    for e in wide_marked[:10]:
        sx, sy = pos_xy(e, "self_pos")
        print(
            f"  {os.path.basename(e['_match_dir'])} c={e.get('cycle')} u={e.get('unum')} "
            f"lane={e.get('self_lane')} act={e.get('selected_action')} "
            f"path={e.get('decision_path')} opp={e.get('nearest_opponent_dist'):.2f} "
            f"dist_goal={e.get('self_dist_to_goal'):.1f} "
            f"drib_dir={e.get('dribble_direction')} recv_lane={e.get('receiver_lane')} "
            f"self=({sx:.1f},{sy:.1f})"
        )


if __name__ == "__main__":
    main()
