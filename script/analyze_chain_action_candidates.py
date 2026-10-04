#!/usr/bin/env python3
"""Summarize ChainAction candidate score-breakdown and final-choice diagnostics."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple


INVALID_SCORE = -1.0e8
LANE_ORDER = {"wing": 0, "half_space": 1, "center": 2, "none": 3, "unknown": 4}
COMPONENT_KEYS = [
    "base_field_score",
    "progress_x",
    "goal_distance_delta",
    "centerline_distance",
    "nearest_opp_to_target",
    "receiver_nearest_opp_dist",
    "teammate_min_dif_cycle",
    "opponent_min_dif_cycle",
    "danger_eval_penalty",
    "spend_penalty",
    "intercept_scale",
    "resulting_shoot_potential",
    "base_goal_distance_bonus",
    "base_out_channel_bonus",
    "base_goal_line_bonus",
    "special_lane_bonus",
    "close_opp_multi_kick_penalty",
]
DISPLAY_COMPONENTS = [
    "base_field_score",
    "progress_x",
    "goal_distance_delta",
    "centerline_distance",
    "nearest_opp_to_target",
    "receiver_nearest_opp_dist",
    "danger_eval_penalty",
    "intercept_scale",
    "resulting_shoot_potential",
    "base_goal_distance_bonus",
    "base_out_channel_bonus",
    "base_goal_line_bonus",
]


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


def latest_batch_root(root: str) -> str:
    if not os.path.isdir(root):
        return root
    subs = sorted(
        [os.path.join(root, d) for d in os.listdir(root) if d.startswith("20")],
        reverse=True,
    )
    if subs and os.path.isdir(subs[0]):
        return subs[0]
    return root


def pos_xy(row: Dict[str, Any], key: str) -> Tuple[Optional[float], Optional[float]]:
    p = row.get(key)
    if isinstance(p, dict):
        return p.get("x"), p.get("y")
    return None, None


def fmt_stats(values: Iterable[float]) -> str:
    vals = list(values)
    if not vals:
        return "n=0"
    return (
        f"n={len(vals)} min={min(vals):.2f} med={statistics.median(vals):.2f} "
        f"avg={statistics.mean(vals):.2f} max={max(vals):.2f}"
    )


def fmt_num(value: Optional[float]) -> str:
    if value is None:
        return "nan"
    return f"{value:.2f}"


def fmt_coord(value: Optional[float]) -> str:
    if value is None:
        return "nan"
    return f"{value:.1f}"


def score_or_none(row: Dict[str, Any], key: str) -> Optional[float]:
    value = row.get(key)
    if isinstance(value, (int, float)) and value > INVALID_SCORE:
        return float(value)
    return None


def load_typed_events(match_dir: str, event_type: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for path in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        for row in load_jsonl(path):
            if row.get("type") == event_type:
                row["_match_dir"] = match_dir
                events.append(row)
    return events


def event_key(row: Dict[str, Any]) -> Tuple[str, Any, Any]:
    return (row.get("_match_dir", ""), row.get("cycle"), row.get("unum"))


def best_available_lane(row: Dict[str, Any]) -> str:
    lane_scores = {
        "wing": score_or_none(row, "best_wing_score"),
        "half_space": score_or_none(row, "best_half_space_score"),
        "center": score_or_none(row, "best_center_score"),
    }
    valid = [(lane, score) for lane, score in lane_scores.items() if score is not None]
    if not valid:
        return "none"
    valid.sort(key=lambda item: item[1], reverse=True)
    return valid[0][0]


def top_candidates_brief(row: Optional[Dict[str, Any]]) -> str:
    if not row:
        return ""
    candidates = row.get("top_candidates") or []
    parts: List[str] = []
    for cand in candidates:
        lane = cand.get("target_lane", "?")
        action = cand.get("action_type", "?")
        score = cand.get("evaluation")
        recv = cand.get("receiver_lane")
        recv_part = f"/recv={recv}" if recv else ""
        if isinstance(score, (int, float)):
            parts.append(f"#{cand.get('rank')}:{action}/{lane}/{score:.1f}{recv_part}")
        else:
            parts.append(f"#{cand.get('rank')}:{action}/{lane}{recv_part}")
    return " ".join(parts)


def flatten_top_candidates(candidate_events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for event in candidate_events:
        for cand in event.get("top_candidates") or []:
            row = dict(cand)
            row["_match_dir"] = event.get("_match_dir")
            row["_cycle"] = event.get("cycle")
            row["_unum"] = event.get("unum")
            row["_selected_lane"] = event.get("selected_lane")
            row["_selected_action"] = event.get("selected_action")
            rows.append(row)
    return rows


def average(values: Iterable[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return statistics.mean(vals)


def row_sort_key(row: Dict[str, Any]) -> Tuple[int, str]:
    lane = row.get("target_lane", "unknown")
    return (LANE_ORDER.get(lane, 99), row.get("action_type", "unknown"))


def print_candidate_availability(candidate_events: List[Dict[str, Any]]) -> None:
    print(f"\ntotal chain_action_candidates events: {len(candidate_events)}")
    if not candidate_events:
        return

    best_lane_vs_selected = Counter(
        (row.get("selected_lane", "unknown"), best_available_lane(row))
        for row in candidate_events
    )
    print("\n=== CANDIDATE: SELECTED LANE VS BEST AVAILABLE LANE ===")
    for (selected_lane, best_lane), count in best_lane_vs_selected.most_common():
        print(f"  selected={selected_lane} best={best_lane}: {count}")

    central_exists = [row for row in candidate_events if row.get("central_candidate_existed")]
    selected_wing = [row for row in candidate_events if row.get("selected_lane") == "wing"]
    selected_wing_with_central = [
        row for row in selected_wing if row.get("central_candidate_existed")
    ]
    selected_wing_over_better_central = [
        row for row in selected_wing if row.get("selected_wing_over_better_central")
    ]

    print("\n=== CANDIDATE AVAILABILITY SUMMARY ===")
    print(f"  central/half-space candidate existed: {len(central_exists)}/{len(candidate_events)}")
    print(
        f"  center candidate existed: "
        f"{sum(1 for row in candidate_events if row.get('has_center_candidate'))}/{len(candidate_events)}"
    )
    print(
        f"  half-space candidate existed: "
        f"{sum(1 for row in candidate_events if row.get('has_half_space_candidate'))}/{len(candidate_events)}"
    )
    print(
        f"  selected wing with central available: {len(selected_wing_with_central)}"
    )
    print(
        f"  selected wing even though better central existed: {len(selected_wing_over_better_central)}"
    )


def print_score_by_lane_action(top_rows: List[Dict[str, Any]]) -> None:
    print("\n=== TOP-N SCORE BY LANE/ACTION ===")
    grouped: Dict[Tuple[str, str], List[float]] = defaultdict(list)
    for row in top_rows:
        score = score_or_none(row, "evaluation")
        if score is None:
            continue
        grouped[(row.get("target_lane", "unknown"), row.get("action_type", "unknown"))].append(score)

    ordered = sorted(grouped.items(), key=lambda item: (LANE_ORDER.get(item[0][0], 99), item[0][1]))
    for (lane, action), scores in ordered:
        print(
            f"  {action}/{lane}: "
            f"n={len(scores)} avg={statistics.mean(scores):.2f} med={statistics.median(scores):.2f}"
        )


def print_component_averages_by_lane(top_rows: List[Dict[str, Any]]) -> None:
    print("\n=== COMPONENT AVERAGES BY LANE (TOP-N ROWS) ===")
    by_lane: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in top_rows:
        by_lane[row.get("target_lane", "unknown")].append(row)

    for lane in ("wing", "half_space", "center"):
        rows = by_lane.get(lane, [])
        if not rows:
            continue
        parts = [f"{lane}: n={len(rows)}"]
        for key in DISPLAY_COMPONENTS:
            parts.append(f"{key}={fmt_num(average(score_or_none(row, key) for row in rows))}")
        print("  " + " ".join(parts))


def print_field_mode_summary(top_rows: List[Dict[str, Any]]) -> None:
    print("\n=== FIELD EVALUATOR MODES (TOP-N ROWS) ===")
    for mode, count in Counter(row.get("field_eval_mode") for row in top_rows).most_common():
        print(f"  {mode}: {count}")


def best_logged_candidate(event: Dict[str, Any], allowed_lanes: Tuple[str, ...]) -> Optional[Dict[str, Any]]:
    candidates = [
        cand for cand in (event.get("top_candidates") or [])
        if cand.get("target_lane") in allowed_lanes and score_or_none(cand, "evaluation") is not None
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda cand: score_or_none(cand, "evaluation") or -1.0e9)


def component_delta(lhs: Dict[str, Any], rhs: Dict[str, Any], key: str) -> float:
    left = score_or_none(lhs, key)
    right = score_or_none(rhs, key)
    if left is None or right is None:
        return 0.0
    return left - right


def classify_win_reason(wing: Dict[str, Any], central: Dict[str, Any]) -> str:
    progress_adv = component_delta(wing, central, "progress_x") + component_delta(
        wing, central, "goal_distance_delta"
    )
    safety_adv = (
        component_delta(wing, central, "danger_eval_penalty")
        + 10.0 * component_delta(wing, central, "intercept_scale")
        + max(0.0, component_delta(wing, central, "nearest_opp_to_target"))
    )
    receiver_adv = (
        max(0.0, component_delta(wing, central, "receiver_nearest_opp_dist"))
        + max(0.0, component_delta(wing, central, "teammate_min_dif_cycle"))
        + max(0.0, component_delta(wing, central, "opponent_min_dif_cycle"))
    )
    if progress_adv > safety_adv + 1.0 and progress_adv > receiver_adv + 1.0 and progress_adv > 1.0:
        return "progress_x"
    if safety_adv > receiver_adv + 1.0 and safety_adv > 1.0:
        return "safety"
    if receiver_adv > 1.0:
        return "receiver_availability"
    if not wing.get("has_explicit_centrality_reward", False):
        return "lack_of_centrality_reward"
    return "mixed"


def wing_vs_central_cases(candidate_events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    cases: List[Dict[str, Any]] = []
    for event in candidate_events:
        wing = best_logged_candidate(event, ("wing",))
        central = best_logged_candidate(event, ("half_space", "center"))
        if not wing or not central:
            continue
        wing_score = score_or_none(wing, "evaluation")
        central_score = score_or_none(central, "evaluation")
        if wing_score is None or central_score is None or wing_score <= central_score + 1.0e-6:
            continue
        cases.append(
            {
                "_match_dir": event.get("_match_dir"),
                "cycle": event.get("cycle"),
                "unum": event.get("unum"),
                "wing": wing,
                "central": central,
                "score_gap": wing_score - central_score,
                "reason": classify_win_reason(wing, central),
            }
        )
    cases.sort(key=lambda row: row["score_gap"], reverse=True)
    return cases


def print_wing_vs_central_summary(cases: List[Dict[str, Any]]) -> None:
    print("\n=== WING BEATS CENTRAL/HALF-SPACE (AMONG LOGGED TOP-N) ===")
    print(f"  cases: {len(cases)}")
    for reason, count in Counter(row["reason"] for row in cases).most_common():
        print(f"  by_reason {reason}: {count}")
    if not cases:
        return
    print("  average component deltas (wing - central):")
    for key in DISPLAY_COMPONENTS:
        avg_delta = average(
            component_delta(row["wing"], row["central"], key)
            for row in cases
        )
        print(f"    {key}: {fmt_num(avg_delta)}")


def print_wing_vs_central_cases(title: str, rows: List[Dict[str, Any]], limit: int = 10) -> None:
    print(f"\n=== {title} ===")
    if not rows:
        print("  none")
        return
    for row in rows[:limit]:
        wing = row["wing"]
        central = row["central"]
        print(
            f"  {os.path.basename(row['_match_dir'])} c={row['cycle']} u={row['unum']} "
            f"wing={wing.get('action_type')}/{wing.get('target_lane')}/{fmt_num(score_or_none(wing, 'evaluation'))} "
            f"central={central.get('action_type')}/{central.get('target_lane')}/{fmt_num(score_or_none(central, 'evaluation'))} "
            f"gap={row['score_gap']:.2f} reason={row['reason']} "
            f"dx={fmt_num(component_delta(wing, central, 'progress_x'))} "
            f"dgoal={fmt_num(component_delta(wing, central, 'goal_distance_delta'))} "
            f"dopp={fmt_num(component_delta(wing, central, 'nearest_opp_to_target'))} "
            f"ddanger={fmt_num(component_delta(wing, central, 'danger_eval_penalty'))} "
            f"dscale={fmt_num(component_delta(wing, central, 'intercept_scale'))} "
            f"drecv={fmt_num(component_delta(wing, central, 'receiver_nearest_opp_dist'))}"
        )


def suspicious_sort_key(row: Dict[str, Any]) -> Tuple[float, float, int]:
    best_gap = -(score_or_none(row, "score_gap_final_minus_best_central") or 0.0)
    raw_gap = -(score_or_none(row, "score_gap_final_minus_raw_best") or 0.0)
    lane_penalty = 1 if row.get("lane_changed") in ("center_to_wing", "half_space_to_wing") else 0
    return (lane_penalty, best_gap, raw_gap)


def print_final_choice_cases(
    title: str,
    rows: List[Dict[str, Any]],
    candidate_index: Dict[Tuple[str, Any, Any], Dict[str, Any]],
    limit: int = 10,
) -> None:
    print(f"\n=== {title} ===")
    if not rows:
        print("  none")
        return
    for row in rows[:limit]:
        sx, sy = pos_xy(row, "self_pos")
        rtx, rty = pos_xy(row, "raw_best_target")
        ftx, fty = pos_xy(row, "final_selected_target")
        cand_row = candidate_index.get(event_key(row))
        print(
            f"  {os.path.basename(row['_match_dir'])} "
            f"c={row.get('cycle')} u={row.get('unum')} "
            f"raw={row.get('raw_best_action_type')}/{row.get('raw_best_lane')} "
            f"final={row.get('final_selected_action_type')}/{row.get('final_selected_lane')} "
            f"exec={row.get('executed_action')} "
            f"reason={row.get('reason')} lane_change={row.get('lane_changed')} "
            f"action_change={row.get('action_changed')} "
            f"raw_score={fmt_num(score_or_none(row, 'raw_best_score'))} "
            f"final_score={fmt_num(score_or_none(row, 'final_selected_score'))} "
            f"best_central={fmt_num(score_or_none(row, 'best_central_or_half_score'))} "
            f"final-raw={fmt_num(score_or_none(row, 'score_gap_final_minus_raw_best'))} "
            f"final-central={fmt_num(score_or_none(row, 'score_gap_final_minus_best_central'))} "
            f"self=({fmt_coord(sx)},{fmt_coord(sy)}) "
            f"raw_t=({fmt_coord(rtx)},{fmt_coord(rty)}) "
            f"final_t=({fmt_coord(ftx)},{fmt_coord(fty)}) "
            f"top={top_candidates_brief(cand_row)}"
        )


def print_final_choice_section(
    final_choice_events: List[Dict[str, Any]],
    candidate_index: Dict[Tuple[str, Any, Any], Dict[str, Any]],
) -> None:
    print(f"\ntotal chain_action_final_choice events: {len(final_choice_events)}")
    if not final_choice_events:
        return

    differs = [row for row in final_choice_events if row.get("final_choice_differs_from_raw")]
    changed_to_wing = [
        row
        for row in final_choice_events
        if row.get("lane_changed") in ("center_to_wing", "half_space_to_wing")
    ]
    wing_below_central = [
        row
        for row in final_choice_events
        if row.get("final_selected_lane") == "wing"
        and (score_or_none(row, "score_gap_final_minus_best_central") or 0.0) < -1.0e-6
    ]

    print("\n=== FINAL CHOICE SUMMARY ===")
    print(f"  final differs from raw best: {len(differs)}/{len(final_choice_events)}")
    print(f"  final changes central/half-space to wing: {len(changed_to_wing)}")
    print(
        f"  final wing lower than best central/half-space: {len(wing_below_central)}/{len(final_choice_events)}"
    )
    print("  reasons:")
    for reason, count in Counter(row.get("reason") for row in final_choice_events).most_common():
        print(f"    {reason}: {count}")
    print("  players with changed final choice:")
    for unum, count in Counter(row.get("unum") for row in differs).most_common():
        print(f"    player {unum}: {count}")

    print("\n=== SCORE GAPS FOR FINAL CHOICE ===")
    print(
        f"  final - raw best: "
        f"{fmt_stats(score_or_none(row, 'score_gap_final_minus_raw_best') for row in final_choice_events if score_or_none(row, 'score_gap_final_minus_raw_best') is not None)}"
    )
    print(
        f"  final - best central/half: "
        f"{fmt_stats(score_or_none(row, 'score_gap_final_minus_best_central') for row in final_choice_events if score_or_none(row, 'score_gap_final_minus_best_central') is not None)}"
    )

    suspicious = [
        row
        for row in final_choice_events
        if row.get("final_choice_differs_from_raw")
        and (
            row.get("lane_changed") in ("center_to_wing", "half_space_to_wing")
            or (score_or_none(row, "score_gap_final_minus_best_central") or 0.0) < -1.0e-6
            or (score_or_none(row, "score_gap_final_minus_raw_best") or 0.0) < -1.0e-6
        )
    ]
    suspicious.sort(key=suspicious_sort_key, reverse=True)
    print_final_choice_cases(
        "TOP 10 SUSPICIOUS FINAL-CHOICE CASES",
        suspicious,
        candidate_index,
    )


def print_explicit_centrality_summary(top_rows: List[Dict[str, Any]]) -> None:
    has_centrality = any(row.get("has_explicit_centrality_reward") for row in top_rows)
    has_abs_y_penalty = any(row.get("has_explicit_abs_y_penalty") for row in top_rows)
    print("\n=== EXPLICIT CENTRALITY TERMS ===")
    print(f"  explicit centrality reward seen in logs: {has_centrality}")
    print(f"  explicit abs(y) penalty seen in logs: {has_abs_y_penalty}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default="/tmp/pv_debug/batch_runs")
    args = ap.parse_args()

    root = latest_batch_root(args.root)
    match_dirs = find_match_dirs(root)
    if not match_dirs:
        raise SystemExit(f"no match dirs with decision logs under {root}")

    candidate_events: List[Dict[str, Any]] = []
    final_choice_events: List[Dict[str, Any]] = []
    print(f"CHAIN_ACTION_CANDIDATE_ANALYSIS matches={len(match_dirs)}")
    print("MATCH_FOLDERS:")
    for match_dir in match_dirs:
        print(f"  {match_dir}")
        candidate_events.extend(load_typed_events(match_dir, "chain_action_candidates"))
        final_choice_events.extend(load_typed_events(match_dir, "chain_action_final_choice"))

    candidate_index = {event_key(row): row for row in candidate_events}
    top_rows = flatten_top_candidates(candidate_events)
    wing_cases = wing_vs_central_cases(candidate_events)

    print_candidate_availability(candidate_events)
    print(f"\ntotal logged top-N candidate rows: {len(top_rows)}")
    print_field_mode_summary(top_rows)
    print_score_by_lane_action(top_rows)
    print_component_averages_by_lane(top_rows)
    print_explicit_centrality_summary(top_rows)
    print_wing_vs_central_summary(wing_cases)
    print_wing_vs_central_cases("TOP 10 WING > CENTRAL/HALF CASES", wing_cases)
    print_wing_vs_central_cases(
        "TOP 10 CENTRAL LOSSES BY CLASSIFIED COMPONENT",
        sorted(wing_cases, key=lambda row: (row["reason"], -row["score_gap"])),
    )
    print_final_choice_section(final_choice_events, candidate_index)


if __name__ == "__main__":
    main()
