#!/usr/bin/env python3
"""Compare baseline vs central-lane raw-best tiebreak batch archives."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter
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


def load_match_dirs(root: str) -> List[str]:
    return sorted(
        d
        for d in glob.glob(os.path.join(root, "match_*"))
        if os.path.isdir(d)
    )


def pos_xy(row: Dict[str, Any], key: str) -> Tuple[Optional[float], Optional[float]]:
    p = row.get(key)
    if isinstance(p, dict):
        return p.get("x"), p.get("y")
    return None, None


def dedupe_shoot_summaries(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for r in rows:
        if r.get("type") != "shoot_generator_summary":
            continue
        key = (
            r.get("cycle"),
            r.get("unum"),
            r.get("gate_failed"),
            round(r.get("self_dist_to_goal") or 0, 3),
            r.get("target_points_tested"),
            r.get("courses_pushed"),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def summarize(label: str, root: str) -> Dict[str, Any]:
    match_dirs = load_match_dirs(root)
    shoot_rows: List[Dict[str, Any]] = []
    kick_rows: List[Dict[str, Any]] = []
    final_choice_rows: List[Dict[str, Any]] = []

    for md in match_dirs:
        for path in glob.glob(os.path.join(md, "player_*_shoot.jsonl")):
            shoot_rows.extend(load_jsonl(path))
        for path in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for row in load_jsonl(path):
                if row.get("type") == "kick_decision":
                    kick_rows.append(row)
                elif row.get("type") == "chain_action_final_choice":
                    final_choice_rows.append(row)

    summaries = dedupe_shoot_summaries(shoot_rows)
    kf = [e for e in summaries if e.get("kickable") and e.get("final_third")]
    kf_dists = [e["self_dist_to_goal"] for e in kf if e.get("self_dist_to_goal") is not None]
    kf_abs_y = []
    for e in kf:
        _, y = pos_xy(e, "self_pos")
        if y is not None:
            kf_abs_y.append(abs(y))

    chain_kicks = [r for r in kick_rows if r.get("decision_path") == "chain_action"]
    attackers = {9, 10, 11}
    player_lane_dist = {
        unum: Counter(
            r.get("self_lane")
            for r in chain_kicks
            if r.get("unum") == unum
        )
        for unum in attackers
    }

    tiebreak_applied = [r for r in final_choice_rows if r.get("central_raw_tiebreak_applied")]
    choose_better_changed = [r for r in tiebreak_applied if r.get("choose_better_changed_tiebreak")]
    choose_better_undid_to_wing = [
        r
        for r in tiebreak_applied
        if r.get("choose_better_changed_tiebreak")
        and r.get("replacement_lane") in ("center", "half_space")
        and r.get("final_selected_lane") == "wing"
    ]

    return {
        "label": label,
        "root": root,
        "match_dirs": len(match_dirs),
        "tiebreak_applied": len(tiebreak_applied),
        "choose_better_changed_tiebreak": len(choose_better_changed),
        "choose_better_undid_to_wing": len(choose_better_undid_to_wing),
        "final_selected_lanes": Counter(r.get("final_selected_lane") for r in final_choice_rows),
        "final_selected_actions": Counter(r.get("executed_action") for r in final_choice_rows),
        "final_action_types": Counter(r.get("final_selected_action_type") for r in final_choice_rows),
        "player_lane_dist": player_lane_dist,
        "chain_action_count": len(final_choice_rows),
        "hold_count": sum(1 for r in final_choice_rows if r.get("executed_action") == "hold"),
        "kf_count": len(kf),
        "inside_30m": sum(1 for d in kf_dists if d < 30.0),
        "targets_25": sum(1 for e in kf if e.get("target_points_tested") == 25),
        "courses_pushed": sum(1 for e in kf if e.get("courses_pushed", 0) > 0),
        "do_shoot_success": sum(1 for r in shoot_rows if r.get("type") == "do_shoot_success"),
        "kf_median_dist": statistics.median(kf_dists) if kf_dists else None,
        "kf_median_abs_y": statistics.median(kf_abs_y) if kf_abs_y else None,
    }


def fmt_counter(counter: Counter) -> str:
    return str(dict(counter))


def print_summary(summary: Dict[str, Any]) -> None:
    print(f"\n--- {summary['label']} ---")
    print(f"  archive: {summary['root']}")
    print(f"  matches: {summary['match_dirs']}")
    print(f"  tiebreak applied: {summary['tiebreak_applied']}")
    print(
        f"  choose_better changed tiebreak: "
        f"{summary['choose_better_changed_tiebreak']}"
    )
    print(
        f"  choose_better undid central->wing: "
        f"{summary['choose_better_undid_to_wing']}"
    )
    print(f"  final selected lanes: {fmt_counter(summary['final_selected_lanes'])}")
    print(f"  final selected actions: {fmt_counter(summary['final_selected_actions'])}")
    for unum in (9, 10, 11):
        print(
            f"  player {unum} self_lane: "
            f"{fmt_counter(summary['player_lane_dist'][unum])}"
        )
    print(f"  final_third_kickable: {summary['kf_count']}")
    print(f"  inside_30m: {summary['inside_30m']}")
    print(f"  kf median dist: {summary['kf_median_dist']}")
    print(f"  kf median abs(y): {summary['kf_median_abs_y']}")
    print(f"  target_points_tested=25: {summary['targets_25']}")
    print(f"  courses_pushed>0: {summary['courses_pushed']}")
    print(f"  do_shoot_success: {summary['do_shoot_success']}")
    print(f"  chain_action decisions: {summary['chain_action_count']}")
    print(f"  hold count: {summary['hold_count']}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("baseline")
    ap.add_argument("experiment")
    args = ap.parse_args()

    baseline = summarize("baseline (flag false)", args.baseline)
    experiment = summarize("experiment (flag true)", args.experiment)

    print("=== CENTRAL-LANE RAW BEST TIEBREAK A/B ===")
    print_summary(baseline)
    print_summary(experiment)

    print("\n--- DELTA (experiment - baseline) ---")
    print(f"  tiebreak applied: {experiment['tiebreak_applied'] - baseline['tiebreak_applied']:+d}")
    print(
        f"  choose_better changed tiebreak: "
        f"{experiment['choose_better_changed_tiebreak'] - baseline['choose_better_changed_tiebreak']:+d}"
    )
    print(
        f"  choose_better undid central->wing: "
        f"{experiment['choose_better_undid_to_wing'] - baseline['choose_better_undid_to_wing']:+d}"
    )
    print(f"  chain_action decisions: {experiment['chain_action_count'] - baseline['chain_action_count']:+d}")
    print(f"  hold count: {experiment['hold_count'] - baseline['hold_count']:+d}")
    print(f"  final_third_kickable: {experiment['kf_count'] - baseline['kf_count']:+d}")
    print(f"  inside_30m: {experiment['inside_30m'] - baseline['inside_30m']:+d}")
    print(f"  target_points_tested=25: {experiment['targets_25'] - baseline['targets_25']:+d}")
    print(f"  courses_pushed>0: {experiment['courses_pushed'] - baseline['courses_pushed']:+d}")
    print(f"  do_shoot_success: {experiment['do_shoot_success'] - baseline['do_shoot_success']:+d}")
    if baseline["kf_median_dist"] is not None and experiment["kf_median_dist"] is not None:
        print(
            f"  median self_dist_to_goal: "
            f"{experiment['kf_median_dist'] - baseline['kf_median_dist']:+.2f}m"
        )
    if baseline["kf_median_abs_y"] is not None and experiment["kf_median_abs_y"] is not None:
        print(
            f"  median abs(y): "
            f"{experiment['kf_median_abs_y'] - baseline['kf_median_abs_y']:+.2f}m"
        )


if __name__ == "__main__":
    main()
