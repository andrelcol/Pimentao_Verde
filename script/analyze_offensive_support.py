#!/usr/bin/env python3
"""Analyze offensive support logs for one batch or compare two batches."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any, DefaultDict, Dict, Iterable, List, Optional, Tuple

from analyze_match_events import analyze_root as analyze_match_event_root

REACHED_TARGET_DIST = 3.0
SUPPORTED_SUPPORT_VERSIONS = {
    "v2_triangle",
    "v2_1_persistent_triangle",
    "v2_2_reachable_triangle",
}
SLOT_TYPES = [
    "same_side_half_space",
    "central_support",
    "opposite_half_space_support",
    "same_side_half_space_ahead",
    "central_ahead",
    "opposite_half_space_ahead",
    "reachable_half_space_pocket",
]


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return rows


def find_match_dirs(root: str) -> List[str]:
    if os.path.isdir(root) and (
        os.path.isfile(os.path.join(root, "support_analysis.jsonl"))
        or glob.glob(os.path.join(root, "player_*_decision.jsonl"))
    ):
        return [root]
    return sorted(d for d in glob.glob(os.path.join(root, "match_*")) if os.path.isdir(d))


def mean_or_none(values: Iterable[float]) -> Optional[float]:
    vals = list(values)
    if not vals:
        return None
    return statistics.mean(vals)


def fmt_num(value: Optional[float]) -> str:
    if value is None:
        return "nan"
    return f"{value:.2f}"


def fmt_counter(counter: Dict[str, int]) -> str:
    if not counter:
        return "{}"
    items = ", ".join(f"{key}={counter[key]}" for key in sorted(counter))
    return "{" + items + "}"


def ratio(numer: int, denom: int) -> str:
    if denom <= 0:
        return f"{numer}/0"
    return f"{numer}/{denom} ({100.0 * numer / denom:.1f}%)"


def pos_x(row: Dict[str, Any], key: str) -> Optional[float]:
    pos = row.get(key)
    if isinstance(pos, dict):
        x = pos.get("x")
        if isinstance(x, (int, float)):
            return float(x)
    return None


def is_advanced_carrier_9(snapshot: Dict[str, Any]) -> bool:
    return snapshot.get("ball_carrier_unum") == 9 and (pos_x(snapshot, "ball_carrier_pos") or -999.0) > 0.0


def teammate_map(snapshot: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    result: Dict[int, Dict[str, Any]] = {}
    for row in snapshot.get("teammates") or []:
        unum = row.get("unum")
        if isinstance(unum, int):
            result[unum] = row
    return result


def assignment_key(row: Dict[str, Any]) -> Optional[Tuple[str, int, int]]:
    match_dir = row.get("_match_dir")
    player_unum = row.get("player_unum")
    assignment_cycle = row.get("assignment_cycle")
    if not (
        isinstance(match_dir, str)
        and isinstance(player_unum, int)
        and isinstance(assignment_cycle, int)
    ):
        return None
    return (match_dir, player_unum, assignment_cycle)


def reached_target(row: Dict[str, Any]) -> bool:
    dist = row.get("distance_to_assigned_target")
    return isinstance(dist, (int, float)) and float(dist) <= REACHED_TARGET_DIST


def has_window_hit(rows: List[Dict[str, Any]], lo: int, hi: int) -> bool:
    for row in rows:
        lead = row.get("lead_cycles")
        if isinstance(lead, int) and lo <= lead <= hi and reached_target(row):
            return True
    return False


def held_cycle_bucket(active_rows: List[Dict[str, Any]]) -> str:
    count = len(active_rows)
    if count <= 1:
        return "held_1"
    if count == 2:
        return "held_2"
    if count == 3:
        return "held_3"
    return "held_4_plus"


def compute_persistence_metrics(persistence_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    grouped: DefaultDict[Tuple[str, int, int], List[Dict[str, Any]]] = defaultdict(list)
    for row in persistence_rows:
        key = assignment_key(row)
        if key is not None:
            grouped[key].append(row)

    first_override_modules: Counter[str] = Counter()
    first_override_reasons: Counter[str] = Counter()
    release_reasons: Counter[str] = Counter()
    slot_totals: Counter[str] = Counter()
    slot_hits_1_3: Counter[str] = Counter()
    slot_hits_4_7: Counter[str] = Counter()
    slot_hits_8_15: Counter[str] = Counter()
    slot_assignment_dist: DefaultDict[str, List[float]] = defaultdict(list)
    slot_min_dist: DefaultDict[str, List[float]] = defaultdict(list)
    slot_unsafe_any: Counter[str] = Counter()
    slot_override_any: Counter[str] = Counter()

    assignment_distances: List[float] = []
    min_distances: List[float] = []
    active_distance_reductions: List[float] = []
    traced_assignments = 0
    persisted_at_least_1 = 0
    overridden_immediately = 0
    distance_decreased = 0
    abandoned_before_reaching = 0
    hits_1_3 = 0
    hits_4_7 = 0
    hits_8_15 = 0
    held_bins: Counter[str] = Counter()
    bypass_unmark_events = 0
    bypass_scape_events = 0

    for rows in grouped.values():
        rows.sort(key=lambda row: int(row.get("lead_cycles", 9999)))
        traced_assignments += 1
        slot = rows[0].get("support_slot") if isinstance(rows[0].get("support_slot"), str) else "unknown"
        slot_totals[slot] += 1

        assignment_dist = rows[0].get("initial_distance_to_target")
        if isinstance(assignment_dist, (int, float)):
            assignment_distances.append(float(assignment_dist))
            slot_assignment_dist[slot].append(float(assignment_dist))

        dists = [
            float(row.get("distance_to_assigned_target"))
            for row in rows
            if isinstance(row.get("distance_to_assigned_target"), (int, float))
        ]
        if dists:
            min_dist = min(dists)
            min_distances.append(min_dist)
            slot_min_dist[slot].append(min_dist)

        future_rows = [row for row in rows if isinstance(row.get("lead_cycles"), int) and row["lead_cycles"] >= 1]
        if future_rows:
            persisted_at_least_1 += 1
            if future_rows[0].get("another_behavior_overrode_it"):
                overridden_immediately += 1
            first_override = next((row for row in future_rows if row.get("another_behavior_overrode_it")), None)
            if first_override:
                module = str(first_override.get("behavior_module") or "unknown")
                reason = str(first_override.get("override_reason") or first_override.get("module_reason") or module)
                first_override_modules[module] += 1
                first_override_reasons[f"{module}:{reason}"] += 1
                slot_override_any[slot] += 1

        if any(bool(row.get("distance_decreased_since_assignment")) for row in rows):
            distance_decreased += 1
        if any(bool(row.get("target_abandoned_before_reaching")) for row in rows):
            abandoned_before_reaching += 1
        if any(row.get("target_still_safe") is False for row in rows):
            slot_unsafe_any[slot] += 1
        if has_window_hit(rows, 1, 3):
            hits_1_3 += 1
            slot_hits_1_3[slot] += 1
        if has_window_hit(rows, 4, 7):
            hits_4_7 += 1
            slot_hits_4_7[slot] += 1
        if has_window_hit(rows, 8, 15):
            hits_8_15 += 1
            slot_hits_8_15[slot] += 1

        active_rows = [row for row in rows if row.get("assignment_active")]
        held_bins[held_cycle_bucket(active_rows)] += 1
        active_dists = [
            float(row.get("distance_to_assigned_target"))
            for row in active_rows
            if isinstance(row.get("distance_to_assigned_target"), (int, float))
        ]
        if isinstance(assignment_dist, (int, float)) and active_dists:
            active_distance_reductions.append(float(assignment_dist) - min(active_dists))

        bypass_unmark_events += sum(1 for row in rows if row.get("overrode_unmark"))
        bypass_scape_events += sum(1 for row in rows if row.get("overrode_scape"))

        released = next((row for row in rows if row.get("assignment_released")), None)
        if released and released.get("release_reason"):
            release_reasons[str(released["release_reason"])] += 1

    slot_summary: Dict[str, Dict[str, Any]] = {}
    for slot in SLOT_TYPES:
        slot_summary[slot] = {
            "total": int(slot_totals.get(slot, 0)),
            "hits_1_3": int(slot_hits_1_3.get(slot, 0)),
            "hits_4_7": int(slot_hits_4_7.get(slot, 0)),
            "hits_8_15": int(slot_hits_8_15.get(slot, 0)),
            "unsafe_any": int(slot_unsafe_any.get(slot, 0)),
            "override_any": int(slot_override_any.get(slot, 0)),
            "avg_assignment_distance": mean_or_none(slot_assignment_dist.get(slot, [])),
            "avg_min_distance": mean_or_none(slot_min_dist.get(slot, [])),
        }

    return {
        "rows": len(persistence_rows),
        "traced_assignments": traced_assignments,
        "persisted_at_least_1": persisted_at_least_1,
        "overridden_immediately": overridden_immediately,
        "avg_assignment_distance": mean_or_none(assignment_distances),
        "avg_min_distance_15": mean_or_none(min_distances),
        "distance_decreased": distance_decreased,
        "abandoned_before_reaching": abandoned_before_reaching,
        "hits_1_3": hits_1_3,
        "hits_4_7": hits_4_7,
        "hits_8_15": hits_8_15,
        "held_bins": dict(held_bins),
        "avg_distance_reduction_active": mean_or_none(active_distance_reductions),
        "bypass_unmark_events": bypass_unmark_events,
        "bypass_scape_events": bypass_scape_events,
        "release_reasons": dict(release_reasons),
        "first_override_modules": dict(first_override_modules),
        "first_override_reasons": dict(first_override_reasons),
        "slot_summary": slot_summary,
    }


def aggregate_archive_audit(root: str) -> Dict[str, Any]:
    audit = analyze_match_event_root(root)
    final_scores: List[str] = []
    conceded_kinds: Counter[str] = Counter()
    goals_conceded = 0
    explicit_card_lines = 0
    sendoffs_us = 0
    sendoffs_them = 0
    foul_modes = 0
    flags_problem = 0
    expected_experiment_flags = {
        "use_advanced_offensive_support=true",
        "use_advanced_offensive_support_v2=true",
        "use_advanced_offensive_support_v22=true",
    }
    for match in audit["matches"]:
        final_scores.append(
            f"{os.path.basename(str(match['match_dir']))}:{match['final_score_us']}-{match['final_score_them']}"
        )
        our_side = str(match["our_side"])
        them_side = "r" if our_side == "left" else "l"
        for goal in match["goals"]:
            if goal.scoring_side == them_side:
                goals_conceded += 1
                conceded_kinds[goal.classified_as] += 1
        explicit_card_lines += len(match["explicit_card_lines"])
        sendoffs_us += len(match["sendoffs_us"])
        sendoffs_them += len(match["sendoffs_them"])
        foul_modes += len(match["foul_events"])
        filtered_problems = [
            problem
            for problem in match["flags"]["problems"]
            if problem not in expected_experiment_flags
        ]
        if filtered_problems:
            flags_problem += 1
    return {
        "match_count": len(audit["matches"]),
        "final_scores": final_scores,
        "goals_conceded": goals_conceded,
        "goals_conceded_by_kind": dict(conceded_kinds),
        "explicit_card_lines": explicit_card_lines,
        "sendoffs_us": sendoffs_us,
        "sendoffs_them": sendoffs_them,
        "foul_modes": foul_modes,
        "flag_audit_problems": flags_problem,
    }


def load_batch(root: str) -> Dict[str, Any]:
    match_dirs = find_match_dirs(root)
    if not match_dirs:
        raise SystemExit(f"no match dirs under {root}")

    snapshots: List[Dict[str, Any]] = []
    support_events: List[Dict[str, Any]] = []
    support_summary_events: List[Dict[str, Any]] = []
    support_persistence: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    shoots: List[Dict[str, Any]] = []

    for match_dir in match_dirs:
        support_path = os.path.join(match_dir, "support_analysis.jsonl")
        for row in load_jsonl(support_path):
            row["_match_dir"] = match_dir
            row_type = row.get("type")
            version = row.get("support_version")
            if row_type == "offensive_support_snapshot":
                snapshots.append(row)
            elif row_type == "advanced_offensive_support" and version in SUPPORTED_SUPPORT_VERSIONS:
                support_events.append(row)
            elif row_type == "advanced_offensive_support_summary" and version in SUPPORTED_SUPPORT_VERSIONS:
                support_summary_events.append(row)
            elif row_type == "advanced_offensive_support_persistence" and version in SUPPORTED_SUPPORT_VERSIONS:
                support_persistence.append(row)

        for path in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
            for row in load_jsonl(path):
                if row.get("type") == "kick_decision":
                    row["_match_dir"] = match_dir
                    decisions.append(row)

        for path in sorted(glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl"))):
            for row in load_jsonl(path):
                row["_match_dir"] = match_dir
                shoots.append(row)

    carrier9 = [row for row in snapshots if is_advanced_carrier_9(row)]
    pass_rows = [
        row
        for row in decisions
        if row.get("unum") == 9
        and row.get("selected_action") == "pass"
        and (pos_x(row, "self_pos") or -999.0) > 0.0
    ]
    dribble_rows = [
        row
        for row in decisions
        if row.get("unum") == 9
        and row.get("selected_action") == "dribble"
        and (pos_x(row, "self_pos") or -999.0) > 0.0
    ]

    tm10_ahead = 0
    tm11_ahead = 0
    for row in carrier9:
        tms = teammate_map(row)
        if tms.get(10, {}).get("ahead_of_ball"):
            tm10_ahead += 1
        if tms.get(11, {}).get("ahead_of_ball"):
            tm11_ahead += 1

    applied_rows = [row for row in support_events if row.get("applied")]
    created_rows = [row for row in support_events if row.get("assignment_created")]
    released_rows = [row for row in support_events if row.get("assignment_released")]
    target_too_far_rows = [row for row in support_events if row.get("target_too_far")]
    ideal_rejected_rows = [
        row
        for row in support_events
        if isinstance(row.get("ideal_slot_rejected_reason"), str)
        and row.get("ideal_slot_rejected_reason")
    ]
    pocket_fallback_rows = [
        row
        for row in applied_rows
        if row.get("selected_slot") == "reachable_half_space_pocket"
        or row.get("support_slot") == "reachable_half_space_pocket"
    ]
    ideal_rejected_pocket_rows = [
        row
        for row in pocket_fallback_rows
        if row.get("ideal_slot_rejected_reason") == "target_too_far"
    ]
    support_versions = Counter(
        str(row.get("support_version"))
        for row in support_events
        if isinstance(row.get("support_version"), str)
    )
    applied_by_player = Counter(
        str(row.get("player_unum"))
        for row in applied_rows
        if isinstance(row.get("player_unum"), int)
    )
    def slot_name(row: Dict[str, Any]) -> Optional[str]:
        selected = row.get("selected_slot")
        if isinstance(selected, str) and selected:
            return selected
        support = row.get("support_slot")
        if isinstance(support, str) and support:
            return support
        return None

    slots = Counter(slot_name(row) for row in applied_rows if slot_name(row))
    runner_too_far_rows = [
        row
        for row in support_events
        if row.get("skip_reason") == "runner_too_far_from_carrier"
        or row.get("runner_too_far_from_carrier")
    ]
    pocket_attempted_rows = [row for row in support_events if row.get("pocket_attempted")]
    pocket_selected_rows = [row for row in support_events if row.get("pocket_selected")]
    pocket_rejected_reasons = Counter(
        str(row.get("pocket_rejected_reason"))
        for row in support_events
        if isinstance(row.get("pocket_rejected_reason"), str) and row.get("pocket_rejected_reason")
    )
    skip_reasons = Counter(
        str(row.get("skip_reason"))
        for row in support_events
        if isinstance(row.get("skip_reason"), str) and row.get("skip_reason")
    )
    release_reasons = Counter(
        str(row.get("release_reason"))
        for row in released_rows
        if isinstance(row.get("release_reason"), str) and row.get("release_reason")
    )
    persistence = compute_persistence_metrics(support_persistence)
    shoot_generator_rows = [row for row in shoots if row.get("type") == "shoot_generator_summary"]
    archive_audit = aggregate_archive_audit(root)

    return {
        "root": root,
        "match_dirs": match_dirs,
        "support_versions": dict(support_versions),
        "support_snapshots": len(snapshots),
        "carrier9_advanced": len(carrier9),
        "fewer_than_2_forward": sum(
            1 for row in carrier9 if (row.get("num_safe_forward_pass_options") or 0) < 2
        ),
        "zero_central_ahead": sum(
            1 for row in carrier9 if (row.get("num_teammates_ahead_central_half_space") or 0) == 0
        ),
        "avg_safe_forward_options": mean_or_none(
            (row.get("num_safe_forward_pass_options") or 0) for row in carrier9
        ),
        "avg_central_ahead": mean_or_none(
            (row.get("num_teammates_ahead_central_half_space") or 0) for row in carrier9
        ),
        "avg_backward_options": mean_or_none(
            (row.get("num_backward_pass_options") or 0) for row in carrier9
        ),
        "avg_support_gap_x": mean_or_none(
            row.get("average_x_gap_from_carrier_to_support_line")
            for row in carrier9
            if isinstance(row.get("average_x_gap_from_carrier_to_support_line"), (int, float))
        ),
        "player10_ahead": tm10_ahead,
        "player11_ahead": tm11_ahead,
        "pass_forward": sum(1 for row in pass_rows if row.get("pass_direction") == "forward"),
        "pass_lateral": sum(1 for row in pass_rows if row.get("pass_direction") == "lateral"),
        "pass_backward": sum(1 for row in pass_rows if row.get("pass_direction") == "backward"),
        "pass_total": len(pass_rows),
        "dribble_total": len(dribble_rows),
        "final_third_kickable": sum(
            1 for row in decisions if row.get("kickable") and row.get("final_third")
        ),
        "inside_30m": sum(
            1
            for row in decisions
            if isinstance(row.get("self_dist_to_goal"), (int, float))
            and float(row.get("self_dist_to_goal")) <= 30.0
        ),
        "kick_decisions": len(decisions),
        "shoot_target_points_25": sum(
            1 for row in shoot_generator_rows if row.get("target_points_tested") == 25
        ),
        "do_shoot_success": sum(1 for row in shoots if row.get("type") == "do_shoot_success"),
        "support_events": len(support_events),
        "support_summary_events": len(support_summary_events),
        "assignments_created": len(created_rows),
        "assignments_applied": len(applied_rows),
        "assignments_released": len(released_rows),
        "target_too_far_skips": len(target_too_far_rows),
        "ideal_slot_rejected": len(ideal_rejected_rows),
        "pocket_fallback_applied": len(pocket_fallback_rows),
        "ideal_rejected_pocket_used": len(ideal_rejected_pocket_rows),
        "runner_too_far_from_carrier": len(runner_too_far_rows),
        "pocket_attempted": len(pocket_attempted_rows),
        "pocket_selected": len(pocket_selected_rows),
        "pocket_rejected_reasons": dict(pocket_rejected_reasons),
        "occupancy_note": (
            "hits_X_Y = unique assignments reaching target within window; "
            "same assignment may count in multiple windows"
        ),
        "applied_by_player": dict(applied_by_player),
        "slots": dict(slots),
        "skip_reasons": dict(skip_reasons),
        "release_reasons_events": dict(release_reasons),
        "persistence_rows": persistence["rows"],
        "traced_assignments": persistence["traced_assignments"],
        "persisted_at_least_1": persistence["persisted_at_least_1"],
        "overridden_immediately": persistence["overridden_immediately"],
        "avg_assignment_distance": persistence["avg_assignment_distance"],
        "avg_min_distance_15": persistence["avg_min_distance_15"],
        "avg_distance_reduction_active": persistence["avg_distance_reduction_active"],
        "distance_decreased": persistence["distance_decreased"],
        "abandoned_before_reaching": persistence["abandoned_before_reaching"],
        "hits_1_3": persistence["hits_1_3"],
        "hits_4_7": persistence["hits_4_7"],
        "hits_8_15": persistence["hits_8_15"],
        "held_bins": persistence["held_bins"],
        "bypass_unmark_events": persistence["bypass_unmark_events"],
        "bypass_scape_events": persistence["bypass_scape_events"],
        "release_reasons": persistence["release_reasons"],
        "first_override_modules": persistence["first_override_modules"],
        "first_override_reasons": persistence["first_override_reasons"],
        "slot_summary": persistence["slot_summary"],
        "archive_audit": archive_audit,
    }


def print_compare(name: str, baseline: Dict[str, Any], experiment: Dict[str, Any], key: str) -> None:
    base_value = baseline.get(key)
    exp_value = experiment.get(key)
    if isinstance(base_value, (int, float)) and isinstance(exp_value, (int, float)):
        delta = exp_value - base_value
        if isinstance(base_value, int) and isinstance(exp_value, int):
            print(f"  {name}: baseline={base_value} experiment={exp_value} delta={delta:+d}")
        else:
            print(f"  {name}: baseline={fmt_num(base_value)} experiment={fmt_num(exp_value)} delta={delta:+.2f}")
    else:
        print(f"  {name}: baseline={base_value} experiment={exp_value}")


def print_slot_summary(slot_summary: Dict[str, Dict[str, Any]]) -> None:
    print("  slot summaries:")
    for slot in SLOT_TYPES:
        slot_row = slot_summary.get(slot, {})
        print(
            f"    {slot}: total={slot_row.get('total', 0)} "
            f"hits_1_3={slot_row.get('hits_1_3', 0)} "
            f"hits_4_7={slot_row.get('hits_4_7', 0)} "
            f"hits_8_15={slot_row.get('hits_8_15', 0)} "
            f"unsafe_any={slot_row.get('unsafe_any', 0)} "
            f"override_any={slot_row.get('override_any', 0)} "
            f"avg_assign_dist={fmt_num(slot_row.get('avg_assignment_distance'))} "
            f"avg_min_dist={fmt_num(slot_row.get('avg_min_distance'))}"
        )


def print_archive_audit(audit: Dict[str, Any]) -> None:
    print(f"  final scores: {audit['final_scores']}")
    print(f"  goals conceded: {audit['goals_conceded']}")
    print(f"  goals conceded by kind: {fmt_counter(audit['goals_conceded_by_kind'])}")
    print(f"  explicit card traces: {audit['explicit_card_lines']}")
    print(f"  sendoffs us/them: {audit['sendoffs_us']}/{audit['sendoffs_them']}")
    print(f"  foul/penalty/set-play traces: {audit['foul_modes']}")
    print(f"  flag audit problems: {audit['flag_audit_problems']}")


def print_single(metrics: Dict[str, Any]) -> None:
    print(f"OFFENSIVE_SUPPORT_ANALYSIS matches={len(metrics['match_dirs'])}")
    print("MATCH_FOLDERS:")
    for d in metrics["match_dirs"]:
        print(f"  {d}")

    print("\n=== ASSIGNMENT / HOLD / RELEASE ===")
    print(f"  support versions: {fmt_counter(metrics['support_versions'])}")
    print(f"  assignments created: {metrics['assignments_created']}")
    print(f"  assignments applied: {metrics['assignments_applied']}")
    print(f"  assignments released: {metrics['assignments_released']}")
    print(f"  target_too_far skips: {metrics['target_too_far_skips']}")
    print(f"  ideal slot rejected: {metrics['ideal_slot_rejected']}")
    print(f"  pocket fallback applied: {metrics['pocket_fallback_applied']}")
    print(f"  ideal rejected but pocket used: {metrics['ideal_rejected_pocket_used']}")
    print(f"  runner_too_far_from_carrier: {metrics['runner_too_far_from_carrier']}")
    print(f"  pocket attempted: {metrics['pocket_attempted']}")
    print(f"  pocket selected: {metrics['pocket_selected']}")
    print(f"  pocket rejected reasons: {fmt_counter(metrics['pocket_rejected_reasons'])}")
    print(f"  occupancy note: {metrics['occupancy_note']}")
    print(f"  held bins: {fmt_counter(metrics['held_bins'])}")
    print(f"  applied by player: {fmt_counter(metrics['applied_by_player'])}")
    print(f"  slots: {fmt_counter(metrics['slots'])}")
    print(f"  skip reasons: {fmt_counter(metrics['skip_reasons'])}")
    print(f"  release reasons: {fmt_counter(metrics['release_reasons'])}")

    print("\n=== REALIZED OCCUPANCY ===")
    print(f"  avg assignment distance: {fmt_num(metrics['avg_assignment_distance'])}")
    print(f"  avg min distance within 15 cycles: {fmt_num(metrics['avg_min_distance_15'])}")
    print(f"  avg distance reduction while active: {fmt_num(metrics['avg_distance_reduction_active'])}")
    print(f"  within 1-3 cycles: {ratio(metrics['hits_1_3'], metrics['assignments_created'])}")
    print(f"  within 4-7 cycles: {ratio(metrics['hits_4_7'], metrics['assignments_created'])}")
    print(f"  within 8-15 cycles: {ratio(metrics['hits_8_15'], metrics['assignments_created'])}")
    print_slot_summary(metrics["slot_summary"])

    print("\n=== OVERRIDE PREVENTION ===")
    print(f"  bypass unmark events: {metrics['bypass_unmark_events']}")
    print(f"  bypass scape events: {metrics['bypass_scape_events']}")
    print(f"  overridden immediately: {ratio(metrics['overridden_immediately'], metrics['assignments_created'])}")
    print(f"  first override modules: {fmt_counter(metrics['first_override_modules'])}")
    print(f"  first override reasons: {fmt_counter(metrics['first_override_reasons'])}")

    denom = metrics["carrier9_advanced"]
    print("\n=== PLAYER 9 SUPPORT PICTURE ===")
    print(f"  fewer than 2 safe forward options: {ratio(metrics['fewer_than_2_forward'], denom)}")
    print(f"  zero central/half-space support ahead: {ratio(metrics['zero_central_ahead'], denom)}")
    print(f"  average safe forward options: {fmt_num(metrics['avg_safe_forward_options'])}")
    print(f"  average central/half-space support ahead: {fmt_num(metrics['avg_central_ahead'])}")
    print(f"  average backward options: {fmt_num(metrics['avg_backward_options'])}")
    print(f"  average support gap x: {fmt_num(metrics['avg_support_gap_x'])}")
    print(f"  player10 ahead of 9: {ratio(metrics['player10_ahead'], denom)}")
    print(f"  player11 ahead of 9: {ratio(metrics['player11_ahead'], denom)}")

    print("\n=== PASS / SHOOT PIPELINE ===")
    print(f"  pass directions from 9: forward={metrics['pass_forward']} lateral={metrics['pass_lateral']} backward={metrics['pass_backward']} total={metrics['pass_total']}")
    print(f"  final-third kickable: {metrics['final_third_kickable']}")
    print(f"  inside 30m decisions: {metrics['inside_30m']}")
    print(f"  target_points_tested=25: {metrics['shoot_target_points_25']}")
    print(f"  do_shoot_success: {metrics['do_shoot_success']}")

    print("\n=== ARCHIVE AUDIT ===")
    print_archive_audit(metrics["archive_audit"])


def print_comparison(baseline: Dict[str, Any], experiment: Dict[str, Any]) -> None:
    print("OFFENSIVE_SUPPORT_AB")
    print("BASELINE_MATCH_FOLDERS:")
    for d in baseline["match_dirs"]:
        print(f"  {d}")
    print("EXPERIMENT_MATCH_FOLDERS:")
    for d in experiment["match_dirs"]:
        print(f"  {d}")

    print("\n=== ASSIGNMENT / HOLD / RELEASE ===")
    print_compare("assignments created", baseline, experiment, "assignments_created")
    print_compare("assignments applied", baseline, experiment, "assignments_applied")
    print_compare("assignments released", baseline, experiment, "assignments_released")
    print_compare("target_too_far skips", baseline, experiment, "target_too_far_skips")
    print_compare("ideal slot rejected", baseline, experiment, "ideal_slot_rejected")
    print_compare("pocket fallback applied", baseline, experiment, "pocket_fallback_applied")
    print_compare("ideal rejected but pocket used", baseline, experiment, "ideal_rejected_pocket_used")
    print_compare("runner_too_far_from_carrier", baseline, experiment, "runner_too_far_from_carrier")
    print_compare("pocket attempted", baseline, experiment, "pocket_attempted")
    print_compare("pocket selected", baseline, experiment, "pocket_selected")
    print(f"  pocket rejected reasons: baseline={fmt_counter(baseline['pocket_rejected_reasons'])} experiment={fmt_counter(experiment['pocket_rejected_reasons'])}")
    print(f"  held bins: baseline={fmt_counter(baseline['held_bins'])} experiment={fmt_counter(experiment['held_bins'])}")
    print(f"  applied by player: baseline={fmt_counter(baseline['applied_by_player'])} experiment={fmt_counter(experiment['applied_by_player'])}")
    print(f"  slots: baseline={fmt_counter(baseline['slots'])} experiment={fmt_counter(experiment['slots'])}")
    print(f"  release reasons: baseline={fmt_counter(baseline['release_reasons'])} experiment={fmt_counter(experiment['release_reasons'])}")

    print("\n=== REALIZED OCCUPANCY ===")
    print_compare("avg assignment distance", baseline, experiment, "avg_assignment_distance")
    print_compare("avg min distance within 15 cycles", baseline, experiment, "avg_min_distance_15")
    print_compare("avg distance reduction while active", baseline, experiment, "avg_distance_reduction_active")
    print_compare("hits within 1-3 cycles", baseline, experiment, "hits_1_3")
    print_compare("hits within 4-7 cycles", baseline, experiment, "hits_4_7")
    print_compare("hits within 8-15 cycles", baseline, experiment, "hits_8_15")

    print("\n=== UNMARK / SCAPE OVERRIDE PREVENTION ===")
    print_compare("bypass unmark events", baseline, experiment, "bypass_unmark_events")
    print_compare("bypass scape events", baseline, experiment, "bypass_scape_events")
    print_compare("overridden immediately", baseline, experiment, "overridden_immediately")
    print(f"  first override modules: baseline={fmt_counter(baseline['first_override_modules'])} experiment={fmt_counter(experiment['first_override_modules'])}")
    print(f"  first override reasons: baseline={fmt_counter(baseline['first_override_reasons'])} experiment={fmt_counter(experiment['first_override_reasons'])}")

    print("\n=== PLAYER 9 ISOLATION ===")
    print_compare("carrier9 advanced snapshots", baseline, experiment, "carrier9_advanced")
    print_compare("fewer than 2 safe forward options", baseline, experiment, "fewer_than_2_forward")
    print_compare("zero central/half-space support ahead", baseline, experiment, "zero_central_ahead")
    print_compare("average safe forward options", baseline, experiment, "avg_safe_forward_options")
    print_compare("average central/half-space support ahead", baseline, experiment, "avg_central_ahead")
    print_compare("average backward options", baseline, experiment, "avg_backward_options")
    print_compare("average support gap x", baseline, experiment, "avg_support_gap_x")

    print("\n=== PLAYER 10 / 11 AHEAD OF 9 ===")
    print_compare("player10 ahead of 9", baseline, experiment, "player10_ahead")
    print_compare("player11 ahead of 9", baseline, experiment, "player11_ahead")

    print("\n=== PASS DIRECTION FROM 9 ===")
    print(f"  baseline: forward={baseline['pass_forward']} lateral={baseline['pass_lateral']} backward={baseline['pass_backward']} total={baseline['pass_total']}")
    print(f"  experiment: forward={experiment['pass_forward']} lateral={experiment['pass_lateral']} backward={experiment['pass_backward']} total={experiment['pass_total']}")

    print("\n=== FINAL-THIRD / SHOOTING PIPELINE ===")
    print_compare("final-third kickable", baseline, experiment, "final_third_kickable")
    print_compare("inside 30m decisions", baseline, experiment, "inside_30m")
    print_compare("target_points_tested=25", baseline, experiment, "shoot_target_points_25")
    print_compare("do_shoot_success", baseline, experiment, "do_shoot_success")

    print("\n=== ARCHIVE AUDIT ===")
    print(f"  baseline final scores: {baseline['archive_audit']['final_scores']}")
    print(f"  experiment final scores: {experiment['archive_audit']['final_scores']}")
    print_compare("goals conceded", baseline["archive_audit"], experiment["archive_audit"], "goals_conceded")
    print_compare("explicit card traces", baseline["archive_audit"], experiment["archive_audit"], "explicit_card_lines")
    print_compare("sendoffs us", baseline["archive_audit"], experiment["archive_audit"], "sendoffs_us")
    print_compare("sendoffs them", baseline["archive_audit"], experiment["archive_audit"], "sendoffs_them")
    print_compare("foul/penalty/set-play traces", baseline["archive_audit"], experiment["archive_audit"], "foul_modes")
    print_compare("flag audit problems", baseline["archive_audit"], experiment["archive_audit"], "flag_audit_problems")


def _num(row: Dict[str, Any], key: str) -> Optional[float]:
    v = row.get(key)
    if isinstance(v, (int, float)):
        return float(v)
    return None


def load_actuation_rows(root: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for match_dir in find_match_dirs(root):
        path = os.path.join(match_dir, "support_analysis.jsonl")
        for row in load_jsonl(path):
            if row.get("type") != "advanced_support_actuation":
                continue
            row = dict(row)
            row["_match_dir"] = match_dir
            row["match_id"] = os.path.basename(match_dir)
            rows.append(row)
    rows.sort(
        key=lambda r: (
            str(r.get("match_id")),
            int(r.get("self_unum") or 0),
            int(r.get("assignment_created_cycle") or -1),
            int(r.get("cycle") or 0),
        )
    )
    return rows


def enrich_actuation_deltas(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Correlate consecutive cycles of the same assignment for physical deltas."""
    by_key: DefaultDict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        aid = row.get("assignment_id")
        mid = row.get("match_id")
        if isinstance(aid, str) and isinstance(mid, str):
            by_key[(mid, aid)].append(row)

    for group in by_key.values():
        group.sort(key=lambda r: int(r.get("cycle") or 0))
        for i, row in enumerate(group):
            if i + 1 >= len(group):
                row["distance_to_target_after"] = "not_observable"
                row["distance_delta"] = "not_observable"
                row["displacement"] = "not_observable"
                row["displacement_toward_target"] = "not_observable"
                row["body_angle_delta"] = "not_observable"
                row["speed_delta"] = "not_observable"
                continue
            nxt = group[i + 1]
            # Only correlate if next cycle is contiguous or short gap.
            c0 = int(row.get("cycle") or -1)
            c1 = int(nxt.get("cycle") or -1)
            if c1 < 0 or c0 < 0 or c1 - c0 > 3:
                row["distance_to_target_after"] = "not_observable"
                row["distance_delta"] = "not_observable"
                row["displacement"] = "not_observable"
                row["displacement_toward_target"] = "not_observable"
                row["body_angle_delta"] = "not_observable"
                row["speed_delta"] = "not_observable"
                continue
            d0 = _num(row, "distance_to_target_before")
            d1 = _num(nxt, "distance_to_target_before")
            x0, y0 = _num(row, "self_x"), _num(row, "self_y")
            x1, y1 = _num(nxt, "self_x"), _num(nxt, "self_y")
            tx, ty = _num(row, "target_x"), _num(row, "target_y")
            b0 = _num(row, "self_body_angle")
            b1 = _num(nxt, "self_body_angle")
            s0 = _num(row, "self_speed")
            s1 = _num(nxt, "self_speed")
            if d0 is not None and d1 is not None:
                row["distance_to_target_after"] = d1
                row["distance_delta"] = d0 - d1
            else:
                row["distance_to_target_after"] = "not_observable"
                row["distance_delta"] = "not_observable"
            if None not in (x0, y0, x1, y1):
                disp = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
                row["displacement"] = disp
                if None not in (tx, ty) and d0 is not None and d0 > 1.0e-6:
                    # Projection of displacement onto vector toward target.
                    vx, vy = tx - x0, ty - y0
                    dx, dy = x1 - x0, y1 - y0
                    row["displacement_toward_target"] = (dx * vx + dy * vy) / d0
                else:
                    row["displacement_toward_target"] = "not_observable"
            else:
                row["displacement"] = "not_observable"
                row["displacement_toward_target"] = "not_observable"
            if b0 is not None and b1 is not None:
                row["body_angle_delta"] = b1 - b0
            else:
                row["body_angle_delta"] = "not_observable"
            if s0 is not None and s1 is not None:
                row["speed_delta"] = s1 - s0
            else:
                row["speed_delta"] = "not_observable"
    return rows


def compute_actuation_report(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    rows = enrich_actuation_deltas(list(rows))
    active = [
        r
        for r in rows
        if r.get("selected_movement_module") != "release_before_next_module"
    ]
    outcomes: Counter[str] = Counter()
    for r in active:
        outcomes[str(r.get("actuation_outcome") or "unknown")] += 1

    by_assignment: DefaultDict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        aid = r.get("assignment_id")
        mid = r.get("match_id")
        if isinstance(aid, str) and isinstance(mid, str):
            by_assignment[(mid, aid)].append(r)

    assignment_summaries: List[Dict[str, Any]] = []
    for (mid, aid), group in sorted(by_assignment.items()):
        group.sort(key=lambda r: int(r.get("cycle") or 0))
        active_g = [
            r
            for r in group
            if r.get("selected_movement_module") != "release_before_next_module"
        ]
        dists = [
            _num(r, "distance_to_target_before")
            for r in active_g
            if _num(r, "distance_to_target_before") is not None
        ]
        deltas = [
            float(r["distance_delta"])
            for r in active_g
            if isinstance(r.get("distance_delta"), (int, float))
        ]
        toward = [
            float(r["displacement_toward_target"])
            for r in active_g
            if isinstance(r.get("displacement_toward_target"), (int, float))
        ]
        disps = [
            float(r["displacement"])
            for r in active_g
            if isinstance(r.get("displacement"), (int, float))
        ]
        first = active_g[0] if active_g else group[0]
        release_rows = [
            r for r in group if r.get("selected_movement_module") == "release_before_next_module"
        ]
        # cycles turning before first dash
        turns_before_dash = 0
        saw_dash = False
        for r in active_g:
            outcome = r.get("actuation_outcome")
            if outcome == "dash":
                saw_dash = True
                break
            if outcome == "turn":
                turns_before_dash += 1
            else:
                break
        if not saw_dash:
            turns_before_dash = -1  # never dashed while active

        min3 = min7 = min15 = None
        if dists:
            # approximate by assignment_age
            for horizon, bucket in ((3, "min3"), (7, "min7"), (15, "min15")):
                window = [
                    _num(r, "distance_to_target_before")
                    for r in active_g
                    if isinstance(r.get("assignment_age_cycles"), int)
                    and r["assignment_age_cycles"] <= horizon
                    and _num(r, "distance_to_target_before") is not None
                ]
                val = min(window) if window else None
                if horizon == 3:
                    min3 = val
                elif horizon == 7:
                    min7 = val
                else:
                    min15 = val

        assignment_summaries.append(
            {
                "match_id": mid,
                "assignment_id": aid,
                "self_unum": first.get("self_unum"),
                "carrier_unum": first.get("carrier_unum"),
                "slot_type": first.get("slot_type"),
                "created_cycle": first.get("assignment_created_cycle"),
                "active_cycles": len(active_g),
                "initial_distance": dists[0] if dists else "not_observable",
                "min_distance_3": min3 if min3 is not None else "not_observable",
                "min_distance_7": min7 if min7 is not None else "not_observable",
                "min_distance_15": min15 if min15 is not None else "not_observable",
                "final_distance": dists[-1] if dists else "not_observable",
                "total_reduction": (dists[0] - dists[-1]) if len(dists) >= 2 else "not_observable",
                "active_reduction_sum": sum(deltas) if deltas else "not_observable",
                "avg_reduction_per_active_cycle": mean_or_none(deltas)
                if deltas
                else "not_observable",
                "avg_displacement": mean_or_none(disps) if disps else "not_observable",
                "avg_displacement_toward_target": mean_or_none(toward)
                if toward
                else "not_observable",
                "body_angle_error_initial": first.get("body_angle_error", "not_observable"),
                "cycles_turning_before_first_dash": turns_before_dash
                if turns_before_dash >= 0
                else "not_observable",
                "avg_dash_power": mean_or_none(
                    [
                        float(r["queued_dash_power"])
                        for r in active_g
                        if isinstance(r.get("queued_dash_power"), (int, float))
                        and float(r["queued_dash_power"]) >= 0
                    ]
                ),
                "release_reason": release_rows[0].get("release_reason")
                if release_rows
                else "not_observable",
                "likely_possession_failure_reason": release_rows[0].get(
                    "likely_possession_failure_reason", "not_observable"
                )
                if release_rows
                else "not_observable",
                "outcome_counts": dict(
                    Counter(str(r.get("actuation_outcome") or "unknown") for r in active_g)
                ),
            }
        )

    by_player: DefaultDict[int, int] = defaultdict(int)
    for r in active:
        u = r.get("self_unum")
        if isinstance(u, int):
            by_player[u] += 1

    return {
        "total_actuation_events": len(rows),
        "total_active_cycles": len(active),
        "outcome_counts": dict(outcomes),
        "active_cycles_by_player": dict(by_player),
        "assignments": assignment_summaries,
        "rows": rows,
    }


def print_actuation_report(report: Dict[str, Any]) -> None:
    print("\n=== ADVANCED SUPPORT ACTUATION ===")
    print(f"  total actuation events: {report['total_actuation_events']}")
    print(f"  total active cycles: {report['total_active_cycles']}")
    print(f"  outcomes: {fmt_counter(Counter(report['outcome_counts']))}")
    print(f"  active cycles by player: {report['active_cycles_by_player']}")
    print(f"  assignments traced: {len(report['assignments'])}")
    for a in report["assignments"]:
        print(
            f"  - {a['match_id']} {a['assignment_id']} unum={a['self_unum']} "
            f"slot={a['slot_type']} active={a['active_cycles']} "
            f"init={a['initial_distance']} min15={a['min_distance_15']} "
            f"red_sum={a['active_reduction_sum']} "
            f"turn_before_dash={a['cycles_turning_before_first_dash']} "
            f"release={a['release_reason']} outcomes={a['outcome_counts']}"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="single batch root, or baseline root if compare mode")
    ap.add_argument("experiment_root", nargs="?", help="optional experiment batch root")
    ap.add_argument(
        "--actuation",
        action="store_true",
        help="print advanced_support_actuation analysis (also implied when events exist)",
    )
    args = ap.parse_args()

    baseline = load_batch(args.root)
    if not args.experiment_root:
        print_single(baseline)
        actuation_rows = load_actuation_rows(args.root)
        if args.actuation or actuation_rows:
            print_actuation_report(compute_actuation_report(actuation_rows))
        return

    experiment = load_batch(args.experiment_root)
    print_comparison(baseline, experiment)
    exp_act = load_actuation_rows(args.experiment_root)
    if args.actuation or exp_act:
        print_actuation_report(compute_actuation_report(exp_act))


if __name__ == "__main__":
    main()
