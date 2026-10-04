#!/usr/bin/env python3
"""Compare baseline vs centrality-reward evaluator batch archives."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Tuple


INVALID_SCORE = -1.0e8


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
    pos = row.get(key)
    if isinstance(pos, dict):
        return pos.get("x"), pos.get("y")
    return None, None


def score_or_none(row: Dict[str, Any], key: str) -> Optional[float]:
    value = row.get(key)
    if isinstance(value, (int, float)) and value > INVALID_SCORE:
        return float(value)
    return None


def dedupe_shoot_summaries(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for row in rows:
        if row.get("type") != "shoot_generator_summary":
            continue
        key = (
            row.get("cycle"),
            row.get("unum"),
            row.get("gate_failed"),
            round(row.get("self_dist_to_goal") or 0.0, 3),
            row.get("target_points_tested"),
            row.get("courses_pushed"),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def event_key(row: Dict[str, Any]) -> Tuple[str, Any, Any]:
    return (row.get("_match_dir", ""), row.get("cycle"), row.get("unum"))


def best_candidate_by_score(
    candidates: List[Dict[str, Any]],
    lanes: Tuple[str, ...],
    key: str,
) -> Optional[Dict[str, Any]]:
    filtered = [
        cand
        for cand in candidates
        if cand.get("target_lane") in lanes and score_or_none(cand, key) is not None
    ]
    if not filtered:
        return None
    return max(filtered, key=lambda cand: score_or_none(cand, key) or -1.0e9)


def fmt_counter(counter: Counter) -> str:
    return str(dict(counter))


def fmt_num(value: Optional[float]) -> str:
    if value is None:
        return "nan"
    return f"{value:.2f}"


def median_or_none(values: Iterable[float]) -> Optional[float]:
    vals = list(values)
    if not vals:
        return None
    return statistics.median(vals)


def summarize(label: str, root: str) -> Dict[str, Any]:
    match_dirs = load_match_dirs(root)
    shoot_rows: List[Dict[str, Any]] = []
    kick_rows: List[Dict[str, Any]] = []
    candidate_events: List[Dict[str, Any]] = []
    final_choice_rows: List[Dict[str, Any]] = []

    for match_dir in match_dirs:
        for path in glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl")):
            shoot_rows.extend(load_jsonl(path))
        for path in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
            for row in load_jsonl(path):
                row["_match_dir"] = match_dir
                if row.get("type") == "kick_decision":
                    kick_rows.append(row)
                elif row.get("type") == "chain_action_candidates":
                    candidate_events.append(row)
                elif row.get("type") == "chain_action_final_choice":
                    final_choice_rows.append(row)

    shoot_summaries = dedupe_shoot_summaries(shoot_rows)
    final_third_kickable = [
        row for row in shoot_summaries
        if row.get("kickable") and row.get("final_third")
    ]
    kf_dists = [
        row["self_dist_to_goal"]
        for row in final_third_kickable
        if row.get("self_dist_to_goal") is not None
    ]
    kf_abs_y = []
    for row in final_third_kickable:
        _, y = pos_xy(row, "self_pos")
        if y is not None:
            kf_abs_y.append(abs(y))

    chain_kicks = [row for row in kick_rows if row.get("decision_path") == "chain_action"]
    attackers = {9, 10, 11}
    player_lane_dist = {
        unum: Counter(
            row.get("self_lane")
            for row in chain_kicks
            if row.get("unum") == unum
        )
        for unum in attackers
    }

    reward_applied_rows = 0
    reward_enabled_rows = 0
    reward_values: List[float] = []
    decisions_with_any_reward = 0
    near_tie_flips = 0
    selected_wing_over_better_central = 0
    selected_wing_with_central = 0
    wing_best_over_central_after = 0
    top_candidates_total = 0

    for event in candidate_events:
        candidates = event.get("top_candidates") or []
        top_candidates_total += len(candidates)
        any_reward = False
        for cand in candidates:
            if cand.get("centrality_reward_enabled"):
                reward_enabled_rows += 1
            if cand.get("centrality_reward_applied"):
                reward_applied_rows += 1
                any_reward = True
                value = score_or_none(cand, "centrality_reward_value")
                if value is not None:
                    reward_values.append(value)
        if any_reward:
            decisions_with_any_reward += 1
        if event.get("selected_wing_over_better_central"):
            selected_wing_over_better_central += 1
        if event.get("selected_lane") == "wing" and event.get("central_candidate_existed"):
            selected_wing_with_central += 1

        best_pre_wing = best_candidate_by_score(candidates, ("wing",), "score_before_centrality")
        best_pre_central = best_candidate_by_score(
            candidates, ("half_space", "center"), "score_before_centrality"
        )
        best_post_wing = best_candidate_by_score(candidates, ("wing",), "score_after_centrality")
        best_post_central = best_candidate_by_score(
            candidates, ("half_space", "center"), "score_after_centrality"
        )

        pre_wing_score = score_or_none(best_pre_wing or {}, "score_before_centrality")
        pre_central_score = score_or_none(best_pre_central or {}, "score_before_centrality")
        post_wing_score = score_or_none(best_post_wing or {}, "score_after_centrality")
        post_central_score = score_or_none(best_post_central or {}, "score_after_centrality")

        if post_wing_score is not None and post_central_score is not None and post_central_score > post_wing_score + 1.0e-6:
            wing_best_over_central_after += 1

        if (
            pre_wing_score is not None
            and pre_central_score is not None
            and post_wing_score is not None
            and post_central_score is not None
        ):
            pre_gap = pre_wing_score - pre_central_score
            if pre_gap > 0.0 and pre_gap <= 4.0 and post_central_score >= post_wing_score - 1.0e-6:
                near_tie_flips += 1

    return {
        "label": label,
        "root": root,
        "match_count": len(match_dirs),
        "top_candidates_total": top_candidates_total,
        "reward_enabled_rows": reward_enabled_rows,
        "reward_applied_rows": reward_applied_rows,
        "reward_applied_decisions": decisions_with_any_reward,
        "reward_value_median": median_or_none(reward_values),
        "reward_value_avg": statistics.mean(reward_values) if reward_values else None,
        "selected_lane_dist": Counter(
            row.get("final_selected_lane") for row in final_choice_rows
        ),
        "executed_action_dist": Counter(
            row.get("executed_action") for row in final_choice_rows
        ),
        "player_lane_dist": player_lane_dist,
        "final_third_kickable": len(final_third_kickable),
        "inside_30m": sum(1 for d in kf_dists if d < 30.0),
        "median_abs_y": median_or_none(kf_abs_y),
        "median_self_dist_to_goal": median_or_none(kf_dists),
        "targets_25": sum(
            1 for row in final_third_kickable if row.get("target_points_tested") == 25
        ),
        "courses_pushed": sum(
            1 for row in final_third_kickable if row.get("courses_pushed", 0) > 0
        ),
        "do_shoot_success": sum(
            1 for row in shoot_rows if row.get("type") == "do_shoot_success"
        ),
        "chain_action_count": len(final_choice_rows),
        "hold_count": sum(
            1 for row in final_choice_rows if row.get("executed_action") == "hold"
        ),
        "selected_wing_with_central": selected_wing_with_central,
        "selected_wing_over_better_central": selected_wing_over_better_central,
        "near_tie_flips": near_tie_flips,
        "wing_best_over_central_after": wing_best_over_central_after,
    }


def print_summary(summary: Dict[str, Any]) -> None:
    print(f"\n--- {summary['label']} ---")
    print(f"  archive: {summary['root']}")
    print(f"  matches: {summary['match_count']}")
    print(
        f"  centrality reward rows enabled/applied: "
        f"{summary['reward_enabled_rows']}/{summary['reward_applied_rows']}"
    )
    print(f"  decisions with any reward-applied candidate: {summary['reward_applied_decisions']}")
    print(f"  reward median/avg: {fmt_num(summary['reward_value_median'])}/{fmt_num(summary['reward_value_avg'])}")
    print(f"  selected lanes: {fmt_counter(summary['selected_lane_dist'])}")
    print(f"  pass/dribble/hold distribution: {fmt_counter(summary['executed_action_dist'])}")
    for unum in (9, 10, 11):
        print(f"  player {unum} self_lane: {fmt_counter(summary['player_lane_dist'][unum])}")
    print(f"  final_third_kickable: {summary['final_third_kickable']}")
    print(f"  inside_30m: {summary['inside_30m']}")
    print(f"  median abs(y): {fmt_num(summary['median_abs_y'])}")
    print(f"  median self_dist_to_goal: {fmt_num(summary['median_self_dist_to_goal'])}")
    print(f"  target_points_tested=25: {summary['targets_25']}")
    print(f"  courses_pushed>0: {summary['courses_pushed']}")
    print(f"  do_shoot_success: {summary['do_shoot_success']}")
    print(f"  chain_action decisions: {summary['chain_action_count']}")
    print(f"  hold count: {summary['hold_count']}")
    print(f"  selected wing with central available: {summary['selected_wing_with_central']}")
    print(
        f"  selected wing over better central: {summary['selected_wing_over_better_central']}"
    )
    print(f"  near-tie flips to central: {summary['near_tie_flips']}")
    print(f"  best-central beats best-wing after scoring: {summary['wing_best_over_central_after']}")


def print_delta(baseline: Dict[str, Any], experiment: Dict[str, Any]) -> None:
    print("\n--- DELTA (experiment - baseline) ---")
    scalar_keys = [
        "reward_applied_rows",
        "reward_applied_decisions",
        "final_third_kickable",
        "inside_30m",
        "targets_25",
        "courses_pushed",
        "do_shoot_success",
        "chain_action_count",
        "hold_count",
        "selected_wing_with_central",
        "selected_wing_over_better_central",
        "near_tie_flips",
        "wing_best_over_central_after",
    ]
    for key in scalar_keys:
        print(f"  {key}: {experiment[key] - baseline[key]:+d}")
    if (
        baseline["median_abs_y"] is not None
        and experiment["median_abs_y"] is not None
    ):
        print(
            f"  median abs(y): "
            f"{experiment['median_abs_y'] - baseline['median_abs_y']:+.2f}"
        )
    if (
        baseline["median_self_dist_to_goal"] is not None
        and experiment["median_self_dist_to_goal"] is not None
    ):
        print(
            f"  median self_dist_to_goal: "
            f"{experiment['median_self_dist_to_goal'] - baseline['median_self_dist_to_goal']:+.2f}"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("baseline")
    ap.add_argument("experiment")
    args = ap.parse_args()

    baseline = summarize("baseline (reward off)", args.baseline)
    experiment = summarize("experiment (reward on)", args.experiment)

    print("=== CENTRALITY REWARD EVALUATOR A/B ===")
    print_summary(baseline)
    print_summary(experiment)
    print_delta(baseline, experiment)


if __name__ == "__main__":
    main()
