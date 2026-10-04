#!/usr/bin/env python3
"""Offline counterfactual simulator for ChainAction candidate reward variants."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


INVALID_SCORE = -1.0e8
LANE_ORDER = {"wing": 0, "half_space": 1, "center": 2, "none": 3, "unknown": 4}
APPROACH_X = 20.0
RECEIVER_SAFE_THRESHOLD = 5.0
WORSE_OPP_DELTA = 1.0
HIGH_DANGER_THRESHOLD = -2.0
WORSE_DANGER_DELTA = 1.0
LOW_PROGRESS_DELTA = 3.0
TARGET_PLAYERS = (9, 10, 11)

VARIANT_BONUSES = {
    "A": (2.0, 4.0, 6.0, 8.0),
    "B": (2.0, 4.0, 6.0, 8.0),
    "C": (2.0, 4.0, 6.0),
    "D": (2.0, 4.0, 6.0),
    "E": (2.0, 4.0, 6.0),
}

VARIANT_LABELS = {
    "A": "half-space pass only",
    "B": "half-space pass/dribble",
    "C": "reduce abs(y)",
    "D": "approach/final-third central",
    "E": "pass-only central access",
}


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
    if os.path.isdir(root) and glob.glob(os.path.join(root, "player_*_decision.jsonl")):
        return [root]
    return sorted(
        d
        for d in glob.glob(os.path.join(root, "match_*"))
        if os.path.isdir(d)
    )


def score_or_none(row: Dict[str, Any], key: str) -> Optional[float]:
    value = row.get(key)
    if isinstance(value, (int, float)) and value > INVALID_SCORE:
        return float(value)
    return None


def vec_xy(row: Dict[str, Any], key: str) -> Tuple[Optional[float], Optional[float]]:
    value = row.get(key)
    if isinstance(value, dict):
        x = value.get("x")
        y = value.get("y")
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            return float(x), float(y)
    return None, None


def candidate_key(row: Dict[str, Any]) -> Tuple[str, Optional[float], Optional[float]]:
    x, y = vec_xy(row, "target_point")
    if x is not None:
        x = round(x, 4)
    if y is not None:
        y = round(y, 4)
    return (row.get("action_type", "unknown"), x, y)


def event_key(match_dir: str, row: Dict[str, Any]) -> Tuple[str, Any, Any]:
    return (match_dir, row.get("cycle"), row.get("unum"))


def base_score(cand: Dict[str, Any]) -> Optional[float]:
    return score_or_none(cand, "score_before_centrality") or score_or_none(cand, "evaluation")


def bool_field(row: Dict[str, Any], key: str) -> bool:
    return bool(row.get(key))


def candidate_lane(cand: Dict[str, Any]) -> str:
    lane = cand.get("target_lane")
    return lane if isinstance(lane, str) else "unknown"


def candidate_action(cand: Dict[str, Any]) -> str:
    value = cand.get("action_type")
    return value if isinstance(value, str) else "unknown"


def candidate_target_x(cand: Dict[str, Any]) -> Optional[float]:
    return score_or_none(cand, "candidate_x") or vec_xy(cand, "target_point")[0]


def self_x(event: Dict[str, Any]) -> Optional[float]:
    return vec_xy(event, "self_pos")[0]


def self_abs_y(event: Dict[str, Any]) -> Optional[float]:
    _, y = vec_xy(event, "self_pos")
    return abs(y) if y is not None else None


def target_abs_y(cand: Dict[str, Any]) -> Optional[float]:
    return score_or_none(cand, "candidate_abs_y") or score_or_none(cand, "target_abs_y")


def reduces_abs_y(event: Dict[str, Any], cand: Dict[str, Any]) -> bool:
    if "reduces_abs_y" in cand:
        return bool(cand.get("reduces_abs_y"))
    sa = self_abs_y(event)
    ta = target_abs_y(cand)
    return sa is not None and ta is not None and ta + 1.0e-6 < sa


def approaches_30m_gate(cand: Dict[str, Any]) -> bool:
    return bool(cand.get("approaches_30m_gate"))


def in_approach_zone(event: Dict[str, Any], cand: Dict[str, Any]) -> bool:
    tx = candidate_target_x(cand)
    sx = self_x(event)
    return (tx is not None and tx > APPROACH_X) or (sx is not None and sx > APPROACH_X)


def is_receiver_safe(cand: Dict[str, Any], threshold: float) -> bool:
    value = score_or_none(cand, "receiver_nearest_opp_dist")
    if value is None:
        return True
    return value >= threshold


def is_shoot_outlier(cand: Dict[str, Any]) -> bool:
    shoot_bonus = score_or_none(cand, "base_shoot_bonus") or 0.0
    self_bonus = score_or_none(cand, "base_self_shoot_bonus") or 0.0
    return shoot_bonus >= 1.0e6 or self_bonus >= 5.0e5


def variant_matches(variant: str, event: Dict[str, Any], cand: Dict[str, Any]) -> bool:
    action = candidate_action(cand)
    lane = candidate_lane(cand)
    if variant == "A":
        return action == "pass" and lane == "half_space"
    if variant == "B":
        return action in ("pass", "dribble") and lane == "half_space"
    if variant == "C":
        return reduces_abs_y(event, cand)
    if variant == "D":
        return in_approach_zone(event, cand) and lane in ("half_space", "center")
    if variant == "E":
        return (
            action == "pass"
            and lane in ("half_space", "center")
            and is_receiver_safe(cand, RECEIVER_SAFE_THRESHOLD)
        )
    raise ValueError(f"unknown variant {variant}")


def choose_best(
    event: Dict[str, Any],
    candidates: Sequence[Dict[str, Any]],
    variant: Optional[str],
    bonus: float,
) -> Tuple[Optional[Dict[str, Any]], Dict[Tuple[str, Optional[float], Optional[float]], float]]:
    adjusted: Dict[Tuple[str, Optional[float], Optional[float]], float] = {}
    scored: List[Tuple[float, int, Dict[str, Any]]] = []
    for idx, cand in enumerate(candidates):
        score = base_score(cand)
        if score is None:
            continue
        extra = 0.0
        if variant and variant_matches(variant, event, cand):
            extra = bonus
        adjusted[candidate_key(cand)] = score + extra
        scored.append((score + extra, -idx, cand))
    if not scored:
        return None, adjusted
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return scored[0][2], adjusted


def lane_change(src_lane: str, dst_lane: str) -> str:
    return f"{src_lane}->{dst_lane}"


def risk_flags(incumbent: Dict[str, Any], winner: Dict[str, Any]) -> Dict[str, bool]:
    inc_opp = score_or_none(incumbent, "nearest_opp_to_target")
    win_opp = score_or_none(winner, "nearest_opp_to_target")
    inc_danger = score_or_none(incumbent, "danger_eval_penalty") or 0.0
    win_danger = score_or_none(winner, "danger_eval_penalty") or 0.0
    inc_progress = score_or_none(incumbent, "progress_x")
    win_progress = score_or_none(winner, "progress_x")

    return {
        "worse_opp_distance": (
            inc_opp is not None
            and win_opp is not None
            and win_opp + WORSE_OPP_DELTA < inc_opp
        ),
        "high_danger_eval": (
            win_danger <= HIGH_DANGER_THRESHOLD
            or win_danger < inc_danger - WORSE_DANGER_DELTA
        ),
        "low_x_progress": (
            inc_progress is not None
            and win_progress is not None
            and win_progress + LOW_PROGRESS_DELTA < inc_progress
        ),
        "center_shoot_outlier": (
            candidate_lane(winner) == "center"
            and is_shoot_outlier(winner)
        ),
    }


def useful_flip(event: Dict[str, Any], incumbent: Dict[str, Any], winner: Dict[str, Any], risky: bool) -> bool:
    if risky:
        return False
    win_lane = candidate_lane(winner)
    inc_lane = candidate_lane(incumbent)
    if inc_lane == "wing" and win_lane in ("half_space", "center"):
        return True
    if reduces_abs_y(event, winner) and not reduces_abs_y(event, incumbent):
        return True
    if approaches_30m_gate(winner) and not approaches_30m_gate(incumbent):
        return True
    return False


def tactical_effect(summary: Dict[str, Any]) -> str:
    wing_to_hs = summary["wing_to_half_space"]
    wing_to_center = summary["wing_to_center"]
    reduce_y = summary["reduces_abs_y_flips"]
    if wing_to_hs + wing_to_center == 0 and reduce_y == 0:
        return "mostly no-op"
    if wing_to_hs >= wing_to_center * 2 and wing_to_hs >= 3:
        return "adds half-space access"
    if wing_to_center >= 3:
        return "forces more central access"
    if reduce_y >= 3:
        return "nudges inward choices"
    return "mixed central bias"


def risk_label(summary: Dict[str, Any]) -> str:
    flips = max(1, summary["raw_best_flips"])
    ratio = summary["risky_flips"] / flips
    if summary["shoot_outlier_flips"] > 0:
        return "high (shoot outliers)"
    if ratio >= 0.5:
        return "high"
    if ratio >= 0.25:
        return "medium"
    return "low"


def margin_needed(incumbent: Dict[str, Any], winner: Dict[str, Any]) -> Optional[float]:
    inc = base_score(incumbent)
    win = base_score(winner)
    if inc is None or win is None:
        return None
    return inc - win


def format_counter(counter: Counter) -> str:
    ordered = sorted(counter.items(), key=lambda item: (-item[1], LANE_ORDER.get(str(item[0]), 99), str(item[0])))
    return ", ".join(f"{k}:{v}" for k, v in ordered) if ordered else "-"


def summarize_variant(
    events: Sequence[Dict[str, Any]],
    final_choice_index: Dict[Tuple[str, Any, Any], Dict[str, Any]],
    variant: str,
    bonus: float,
) -> Dict[str, Any]:
    decisions_with_bonus = 0
    raw_best_flips = 0
    final_selected_flips = 0
    wing_to_half_space = 0
    wing_to_center = 0
    useful_flips = 0
    risky_flips = 0
    reduces_abs_y_flips = 0
    approaches_30m_flips = 0
    approach_zone_flips = 0
    margins: List[float] = []
    player_flip_counter: Counter[int] = Counter()
    after_action_dist: Counter[str] = Counter()
    after_lane_dist: Counter[str] = Counter()
    risk_reason_counts: Counter[str] = Counter()
    roots_counter: Counter[str] = Counter()

    for event in events:
        candidates = event.get("top_candidates") or []
        if len(candidates) < 2:
            continue

        original_best, _ = choose_best(event, candidates, None, 0.0)
        simulated_best, _ = choose_best(event, candidates, variant, bonus)
        if original_best is None or simulated_best is None:
            continue

        qualifying = [cand for cand in candidates if variant_matches(variant, event, cand)]
        if qualifying:
            decisions_with_bonus += 1

        after_action_dist[candidate_action(simulated_best)] += 1
        after_lane_dist[candidate_lane(simulated_best)] += 1

        if candidate_key(original_best) == candidate_key(simulated_best):
            continue

        raw_best_flips += 1
        player_flip_counter[event.get("unum")] += 1
        roots_counter[event.get("_root_name", "unknown")] += 1

        from_lane = candidate_lane(original_best)
        to_lane = candidate_lane(simulated_best)
        if from_lane == "wing" and to_lane == "half_space":
            wing_to_half_space += 1
        if from_lane == "wing" and to_lane == "center":
            wing_to_center += 1
        if reduces_abs_y(event, simulated_best):
            reduces_abs_y_flips += 1
        if approaches_30m_gate(simulated_best):
            approaches_30m_flips += 1
        if in_approach_zone(event, simulated_best):
            approach_zone_flips += 1

        needed = margin_needed(original_best, simulated_best)
        if needed is not None:
            margins.append(needed)

        flags = risk_flags(original_best, simulated_best)
        risky = any(flags.values())
        if risky:
            risky_flips += 1
            for name, enabled in flags.items():
                if enabled:
                    risk_reason_counts[name] += 1
        if useful_flip(event, original_best, simulated_best, risky):
            useful_flips += 1

        final_row = final_choice_index.get(event["_event_key"])
        if final_row:
            final_key = (
                final_row.get("final_selected_action_type", "unknown"),
                round((vec_xy(final_row, "final_selected_target")[0] or 0.0), 4),
                round((vec_xy(final_row, "final_selected_target")[1] or 0.0), 4),
            )
            if candidate_key(simulated_best) != final_key:
                final_selected_flips += 1

    summary = {
        "variant": variant,
        "label": VARIANT_LABELS[variant],
        "bonus": bonus,
        "decisions_with_bonus": decisions_with_bonus,
        "raw_best_flips": raw_best_flips,
        "final_selected_flips": final_selected_flips,
        "wing_to_half_space": wing_to_half_space,
        "wing_to_center": wing_to_center,
        "after_action_dist": dict(after_action_dist),
        "after_lane_dist": dict(after_lane_dist),
        "avg_margin_needed": statistics.mean(margins) if margins else None,
        "player_flips": {str(unum): player_flip_counter.get(unum, 0) for unum in TARGET_PLAYERS},
        "reduces_abs_y_flips": reduces_abs_y_flips,
        "approaches_30m_flips": approaches_30m_flips,
        "approach_zone_flips": approach_zone_flips,
        "useful_flips": useful_flips,
        "risky_flips": risky_flips,
        "risk_reason_counts": dict(risk_reason_counts),
        "worse_opp_flips": risk_reason_counts.get("worse_opp_distance", 0),
        "high_danger_flips": risk_reason_counts.get("high_danger_eval", 0),
        "low_progress_flips": risk_reason_counts.get("low_x_progress", 0),
        "shoot_outlier_flips": risk_reason_counts.get("center_shoot_outlier", 0),
        "source_roots": dict(roots_counter),
    }
    summary["expected_tactical_effect"] = tactical_effect(summary)
    summary["risk"] = risk_label(summary)
    return summary


def load_events(roots: Sequence[str]) -> Tuple[List[Dict[str, Any]], Dict[Tuple[str, Any, Any], Dict[str, Any]]]:
    candidate_events: List[Dict[str, Any]] = []
    final_choice_index: Dict[Tuple[str, Any, Any], Dict[str, Any]] = {}

    for root in roots:
        root_name = os.path.basename(root.rstrip("/")) or root
        for match_dir in load_match_dirs(root):
            decision_paths = sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")))
            for path in decision_paths:
                for row in load_jsonl(path):
                    key = event_key(match_dir, row)
                    if row.get("type") == "chain_action_candidates":
                        row = dict(row)
                        row["_match_dir"] = match_dir
                        row["_root"] = root
                        row["_root_name"] = root_name
                        row["_event_key"] = key
                        candidate_events.append(row)
                    elif row.get("type") == "chain_action_final_choice":
                        row = dict(row)
                        row["_match_dir"] = match_dir
                        row["_root"] = root
                        row["_root_name"] = root_name
                        final_choice_index[key] = row

    return candidate_events, final_choice_index


def rank_results(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(
        results,
        key=lambda row: (
            row["useful_flips"] - row["risky_flips"],
            row["useful_flips"],
            -row["risky_flips"],
            row["raw_best_flips"],
            -(
                row["avg_margin_needed"]
                if isinstance(row["avg_margin_needed"], (int, float))
                else 1.0e9
            ),
        ),
        reverse=True,
    )


def best_result_by_variant(results: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in results:
        grouped[row["variant"]].append(row)
    return [rank_results(rows)[0] for _, rows in sorted(grouped.items())]


def fmt_num(value: Optional[float]) -> str:
    if value is None:
        return "nan"
    return f"{value:.2f}"


def print_input_summary(events: Sequence[Dict[str, Any]], final_choice_index: Dict[Tuple[str, Any, Any], Dict[str, Any]]) -> None:
    print("=== SIMULATION INPUT ===")
    print(f"candidate events: {len(events)}")
    print(f"final-choice events: {len(final_choice_index)}")
    print("roots:")
    for root_name, count in Counter(event.get("_root_name", "unknown") for event in events).most_common():
        print(f"  {root_name}: {count}")


def print_ranked_table(rows: Sequence[Dict[str, Any]]) -> None:
    print("\n=== RANKED DIAGNOSTIC TABLE ===")
    header = (
        "rank | variant | bonus | flips | useful | risky | p9/p10/p11 | "
        "effect | risk"
    )
    print(header)
    print("-" * len(header))
    for idx, row in enumerate(rows, start=1):
        players = row["player_flips"]
        print(
            f"{idx:>4} | {row['variant']} {row['label']:<24} | {row['bonus']:>4.0f} | "
            f"{row['raw_best_flips']:>5} | {row['useful_flips']:>6} | {row['risky_flips']:>5} | "
            f"{players['9']}/{players['10']}/{players['11']:<8} | "
            f"{row['expected_tactical_effect']:<23} | {row['risk']}"
        )


def print_detailed_rows(rows: Sequence[Dict[str, Any]]) -> None:
    print("\n=== VARIANT DETAILS ===")
    for row in rows:
        print(f"\n--- {row['variant']} bonus={row['bonus']:.0f} ({row['label']}) ---")
        print(f"  decisions with eligible candidate: {row['decisions_with_bonus']}")
        print(f"  raw-best flips: {row['raw_best_flips']}")
        print(f"  final selected flips: {row['final_selected_flips']}")
        print(f"  wing -> half_space flips: {row['wing_to_half_space']}")
        print(f"  wing -> center flips: {row['wing_to_center']}")
        print(f"  after action dist: {format_counter(Counter(row['after_action_dist']))}")
        print(f"  after lane dist: {format_counter(Counter(row['after_lane_dist']))}")
        print(f"  avg score margin needed: {fmt_num(row['avg_margin_needed'])}")
        print(
            "  player 9/10/11 flips: "
            f"{row['player_flips']['9']}/{row['player_flips']['10']}/{row['player_flips']['11']}"
        )
        print(f"  flips that reduce abs(y): {row['reduces_abs_y_flips']}")
        print(f"  flips that approach 30m gate: {row['approaches_30m_flips']}")
        print(f"  flips in approach/final-third zone: {row['approach_zone_flips']}")
        print(f"  risky flips: {row['risky_flips']}")
        print(
            "  risk reasons: "
            f"{format_counter(Counter(row['risk_reason_counts']))}"
        )
        print(
            "  risk breakdown: "
            f"worse_opp={row['worse_opp_flips']} "
            f"high_danger={row['high_danger_flips']} "
            f"low_progress={row['low_progress_flips']} "
            f"shoot_outlier={row['shoot_outlier_flips']}"
        )
        print(f"  useful flips: {row['useful_flips']}")
        print(f"  expected tactical effect: {row['expected_tactical_effect']}")
        print(f"  risk: {row['risk']}")
        print(f"  source roots with flips: {format_counter(Counter(row['source_roots']))}")


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "roots",
        nargs="+",
        help="Batch archive roots or individual match dirs with decision logs",
    )
    ap.add_argument(
        "--json-out",
        help="Optional path to write structured JSON results",
    )
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    events, final_choice_index = load_events(args.roots)
    if not events:
        raise SystemExit("no chain_action_candidates events found")

    print_input_summary(events, final_choice_index)

    results: List[Dict[str, Any]] = []
    for variant, bonuses in VARIANT_BONUSES.items():
        for bonus in bonuses:
            results.append(summarize_variant(events, final_choice_index, variant, bonus))

    ranked = rank_results(results)
    top_per_variant = rank_results(best_result_by_variant(results))

    print_ranked_table(ranked)
    print("\n=== BEST BONUS PER VARIANT ===")
    print_ranked_table(top_per_variant)
    print_detailed_rows(top_per_variant)

    if args.json_out:
        payload = {
            "roots": list(args.roots),
            "candidate_event_count": len(events),
            "final_choice_event_count": len(final_choice_index),
            "results": results,
            "ranked_results": ranked,
            "best_per_variant": top_per_variant,
        }
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
