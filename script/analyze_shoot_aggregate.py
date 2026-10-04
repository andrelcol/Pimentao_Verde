#!/usr/bin/env python3
"""Aggregate shoot diagnostics across multiple preserved match folders."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

PITCH_HALF_WIDTH = 34.0  # default; ok for lane buckets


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
    if os.path.isdir(root) and glob.glob(os.path.join(root, "player_*_shoot.jsonl")):
        return [root]
    dirs = sorted(
        d
        for d in glob.glob(os.path.join(root, "match_*"))
        if os.path.isdir(d) and glob.glob(os.path.join(d, "player_*_shoot.jsonl"))
    )
    if dirs:
        return dirs
    return sorted(
        d
        for d in glob.glob("/tmp/pv_debug/match_*")
        if os.path.isdir(d) and glob.glob(os.path.join(d, "player_*_shoot.jsonl"))
    )


def load_events(match_dir: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for path in sorted(glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl"))):
        for row in load_jsonl(path):
            row["_match_dir"] = match_dir
            row["_log_file"] = os.path.basename(path)
            events.append(row)
    return events


def dedupe_summaries(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for r in rows:
        if r.get("type") != "shoot_generator_summary":
            continue
        key = (
            r.get("_match_dir"),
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


def pos_xy(row: Dict[str, Any], key: str) -> Tuple[Optional[float], Optional[float]]:
    p = row.get(key)
    if isinstance(p, dict):
        return p.get("x"), p.get("y")
    return None, None


def attack_lane(y: Optional[float]) -> str:
    if y is None:
        return "unknown"
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def dist_bucket(d: Optional[float]) -> str:
    if d is None:
        return "unknown"
    if d < 30.0:
        return "<30m"
    if d < 35.0:
        return "30-35m"
    if d < 40.0:
        return "35-40m"
    if d < 45.0:
        return "40-45m"
    return ">=45m"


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


def analyze_match(match_dir: str) -> Dict[str, Any]:
    meta = load_jsonl(os.path.join(match_dir, "match_meta.jsonl"))
    events = load_events(match_dir)
    summaries_all = [e for e in events if e.get("type") == "shoot_generator_summary"]
    summaries = dedupe_summaries(events)
    kf = [
        e
        for e in summaries
        if e.get("kickable") and e.get("final_third")
    ]

    dists = [e["self_dist_to_goal"] for e in kf if e.get("self_dist_to_goal") is not None]
    abs_y = []
    for e in kf:
        _, y = pos_xy(e, "self_pos")
        if y is not None:
            abs_y.append(abs(y))

    by_type = Counter(e.get("type") for e in events)

    return {
        "dir": match_dir,
        "meta": meta[0] if meta else {},
        "summaries_deduped": len(summaries),
        "kf_deduped": len(kf),
        "dist_stats": stats(dists),
        "abs_y_stats": stats(abs_y),
        "inside_30m": sum(1 for d in dists if d < 30.0),
        "bucket_30_35": sum(1 for d in dists if 30.0 <= d < 35.0),
        "bucket_35_40": sum(1 for d in dists if 35.0 <= d < 40.0),
        "bucket_40_45": sum(1 for d in dists if 40.0 <= d < 45.0),
        "targets_25": sum(1 for e in kf if e.get("target_points_tested") == 25),
        "pushed_gt0": sum(1 for e in kf if e.get("courses_pushed", 0) > 0),
        "gate_none": sum(1 for e in kf if e.get("gate_failed") == "none"),
        "do_shoot_success": by_type.get("do_shoot_success", 0),
        "kf_rows": kf,
        "events": events,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "root",
        nargs="?",
        default="/tmp/pv_debug/batch_runs",
        help="Archive dir with match_* subdirs or single match dir",
    )
    args = ap.parse_args()

    # If root is batch_runs parent, pick latest timestamp subdir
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
        raise SystemExit(f"no match dirs under {root}")

    print(f"AGGREGATE_ANALYSIS matches={len(match_dirs)}")
    print("MATCH_FOLDERS:")
    for d in match_dirs:
        print(f"  {d}")

    per_match = [analyze_match(d) for d in match_dirs]

    print("\n=== PER MATCH ===")
    for m in per_match:
        name = os.path.basename(m["dir"])
        side = m["meta"].get("side", "?")
        print(f"\n{name} side={side}")
        print(f"  deduped_summaries={m['summaries_deduped']} kf_kickable_final_third={m['kf_deduped']}")
        print(f"  self_dist_to_goal: {fmt_stats(m['dist_stats'])}")
        print(f"  abs(y) self: {fmt_stats(m['abs_y_stats'])}")
        print(
            f"  inside_30m={m['inside_30m']} 30-35m={m['bucket_30_35']} "
            f"35-40m={m['bucket_35_40']} 40-45m={m['bucket_40_45']}"
        )
        print(
            f"  gate_none={m['gate_none']} targets_25={m['targets_25']} "
            f"pushed>0={m['pushed_gt0']} do_shoot_success={m['do_shoot_success']}"
        )

    # Aggregate kf rows
    all_kf: List[Dict[str, Any]] = []
    for m in per_match:
        all_kf.extend(m["kf_rows"])

    all_dists = [e["self_dist_to_goal"] for e in all_kf if e.get("self_dist_to_goal") is not None]
    all_abs_y = []
    for e in all_kf:
        _, y = pos_xy(e, "self_pos")
        if y is not None:
            all_abs_y.append(abs(y))

    print("\n=== AGGREGATE (deduped per match, combined) ===")
    print(f"final_third_kickable_situations: {len(all_kf)}")
    print(f"self_dist_to_goal: {fmt_stats(stats(all_dists))}")
    print(f"abs(y) self: {fmt_stats(stats(all_abs_y))}")
    print(
        f"inside_30m: {sum(1 for d in all_dists if d < 30.0)} / {len(all_dists)} "
        f"({100*sum(1 for d in all_dists if d < 30.0)/max(1,len(all_dists)):.1f}%)"
    )
    print(f"30-35m: {sum(1 for d in all_dists if 30 <= d < 35)}")
    print(f"35-40m: {sum(1 for d in all_dists if 35 <= d < 40)}")
    print(f"40-45m: {sum(1 for d in all_dists if 40 <= d < 45)}")
    print(f">=45m: {sum(1 for d in all_dists if d >= 45)}")
    print(f"target_points_tested=25: {sum(1 for e in all_kf if e.get('target_points_tested')==25)}")
    print(f"courses_pushed>0: {sum(1 for e in all_kf if e.get('courses_pushed',0)>0)}")
    print(f"do_shoot_success total: {sum(m['do_shoot_success'] for m in per_match)}")

    lane_counts = Counter(attack_lane(pos_xy(e, "self_pos")[1]) for e in all_kf)
    print("\nattack_lane (self, final-third kickable):")
    for lane, c in lane_counts.most_common():
        print(f"  {lane}: {c}")

    dist_bucket_counts = Counter(dist_bucket(e.get("self_dist_to_goal")) for e in all_kf)
    print("\ndistance buckets:")
    for b in ["<30m", "30-35m", "35-40m", "40-45m", ">=45m", "unknown"]:
        if b in dist_bucket_counts:
            print(f"  {b}: {dist_bucket_counts[b]}")

    # Players in kf situations
    player_kf = Counter(e.get("unum") for e in all_kf)
    print("\nplayers in final-third kickable (deduped rows):")
    for u, c in player_kf.most_common():
        print(f"  player {u}: {c}")

    # Attackers 9, 10, 11
    print("\n=== ATTACKERS 9 / 10 / 11 ===")
    for unum in (9, 10, 11):
        rows = [e for e in all_kf if e.get("unum") == unum]
        dlist = [e["self_dist_to_goal"] for e in rows if e.get("self_dist_to_goal") is not None]
        ylist = []
        xlist = []
        ball_y = []
        for e in rows:
            x, y = pos_xy(e, "self_pos")
            bx, by = pos_xy(e, "ball_pos")
            if y is not None:
                ylist.append(abs(y))
            if x is not None:
                xlist.append(x)
            if by is not None:
                ball_y.append(abs(by))
        print(f"\nPlayer {unum}: situations={len(rows)}")
        print(f"  self_dist_to_goal: {fmt_stats(stats(dlist))}")
        print(f"  self abs(y): {fmt_stats(stats(ylist))}")
        print(f"  self x: {fmt_stats(stats(xlist))}")
        print(f"  ball abs(y): {fmt_stats(stats(ball_y))}")
        lanes = Counter(attack_lane(pos_xy(e, "self_pos")[1]) for e in rows)
        print(f"  lanes: {dict(lanes)}")
        if ylist:
            wing_pct = 100 * sum(1 for y in ylist if y >= 20) / len(ylist)
            print(f"  wing (|y|>=20) rate: {wing_pct:.1f}%")

    # Top 10 opportunities (closest to goal)
    ranked = sorted(all_kf, key=lambda e: e.get("self_dist_to_goal") or 999)
    print("\n=== TOP 10 ATTACKING OPPORTUNITIES (closest self_dist_to_goal) ===")
    for e in ranked[:10]:
        sx, sy = pos_xy(e, "self_pos")
        bx, by = pos_xy(e, "ball_pos")
        print(
            f"  {os.path.basename(e['_match_dir'])} c={e.get('cycle')} u={e.get('unum')} "
            f"self=({sx:.1f},{sy:.1f}) ball=({bx:.1f},{by:.1f}) "
            f"dist={e.get('self_dist_to_goal'):.2f} lane={attack_lane(sy)} "
            f"ft={e.get('final_third')} gate={e.get('gate_failed')} "
            f"targets={e.get('target_points_tested')} pushed={e.get('courses_pushed')}"
        )

    # Opponent reach diagnostics (gate open: targets tested, no courses)
    opp_rows = [
        e
        for e in all_kf
        if e.get("opponent_reach_diag_valid")
        or e.get("opponent_reach_block_count", 0) > 0
    ]
    blocking_unums = Counter()
    for e in opp_rows:
        u = e.get("most_frequent_blocking_opponent_unum")
        if u:
            blocking_unums[u] += e.get("opponent_reach_block_count", 1)
        u2 = e.get("first_blocking_opponent_unum")
        if u2 and not u:
            blocking_unums[u2] += 1

    cycle_diff_mins = [
        e["opponent_reach_cycle_diff_min"]
        for e in opp_rows
        if e.get("opponent_reach_cycle_diff_min") is not None
    ]
    cycle_diff_avgs = [
        e["opponent_reach_cycle_diff_avg"]
        for e in opp_rows
        if e.get("opponent_reach_cycle_diff_avg") is not None
    ]
    nearest_dists = [
        e["nearest_blocking_opponent_dist_min"]
        for e in opp_rows
        if e.get("nearest_blocking_opponent_dist_min") is not None
    ]

    print("\n=== OPPONENT REACH BLOCKERS ===")
    print(f"summaries with opponent_reach_diag: {len(opp_rows)}")
    print(f"nearest_blocking_opponent_dist_min: {fmt_stats(stats(nearest_dists))}")
    print(f"opponent_reach_cycle_diff_min: {fmt_stats(stats([float(x) for x in cycle_diff_mins]))}")
    print(f"opponent_reach_cycle_diff_avg: {fmt_stats(stats([float(x) for x in cycle_diff_avgs]))}")
    print("top blocking opponents (by aggregated block_count in summaries):")
    for u, c in blocking_unums.most_common(15):
        print(f"  opponent {u}: {c}")

    def target_y_zone(ymin: float, ymax: float) -> str:
        ay_min = abs(ymin)
        ay_max = abs(ymax)
        ay = max(ay_min, ay_max)
        if ay < 2.0:
            return "central"
        if ay < 5.0:
            return "mid"
        return "corner/wide"

    y_zone_counts = Counter()
    for e in opp_rows:
        ymin = e.get("blocked_target_y_min")
        ymax = e.get("blocked_target_y_max")
        if ymin is not None and ymax is not None:
            y_zone_counts[target_y_zone(ymin, ymax)] += 1
    print("blocked target Y zones (from min/max per summary):")
    for z, c in y_zone_counts.most_common():
        print(f"  {z}: {c}")

    gate_open_zero = [
        e
        for e in all_kf
        if e.get("target_points_tested") == 25 and e.get("courses_pushed", 0) == 0
    ]
    print(
        f"\nfinal_third kickable with targets=25 & courses_pushed=0: {len(gate_open_zero)}"
    )
    print("=== TOP 10 CYCLES: gate open (25 targets) but courses_pushed=0 ===")
    ranked_zero = sorted(
        gate_open_zero,
        key=lambda e: (
            -(e.get("opponent_reach_block_count") or 0),
            e.get("self_dist_to_goal") or 999,
        ),
    )
    for e in ranked_zero[:10]:
        sx, sy = pos_xy(e, "self_pos")
        print(
            f"  {os.path.basename(e['_match_dir'])} c={e.get('cycle')} u={e.get('unum')} "
            f"dist={e.get('self_dist_to_goal'):.2f} "
            f"fail_opp={e.get('targets_first_fail_opponent_reach')} "
            f"fail_gk={e.get('targets_first_fail_goalie_precheck')} "
            f"blocks={e.get('opponent_reach_block_count')} "
            f"top_opp={e.get('most_frequent_blocking_opponent_unum')} "
            f"cyc_diff_min={e.get('opponent_reach_cycle_diff_min')} "
            f"cyc_diff_avg={e.get('opponent_reach_cycle_diff_avg')} "
            f"dist_min={e.get('nearest_blocking_opponent_dist_min')} "
            f"y=[{e.get('blocked_target_y_min')},{e.get('blocked_target_y_max')}] "
            f"self=({sx:.1f},{sy:.1f})"
        )

    # Conservative vs valid heuristic
    print("\n=== OPPONENT REACH ASSESSMENT ===")
    if cycle_diff_mins:
        tight = sum(1 for d in cycle_diff_mins if d <= 0)
        marginal = sum(1 for d in cycle_diff_mins if 1 <= d <= 2)
        loose = sum(1 for d in cycle_diff_mins if d >= 3)
        print(
            f"cycle_diff_min: tight(<=0)={tight} marginal(1-2)={marginal} loose(>=3)={loose} "
            f"(positive => opponent reaches same step or earlier)"
        )
    if nearest_dists:
        close = sum(1 for d in nearest_dists if d < 1.0)
        mid = sum(1 for d in nearest_dists if 1.0 <= d < 2.5)
        far = sum(1 for d in nearest_dists if d >= 2.5)
        print(
            f"nearest opp dist: very_close(<1m)={close} mid(1-2.5m)={mid} far(>=2.5m)={far}"
        )
    wide_blocks = y_zone_counts.get("corner/wide", 0)
    central_blocks = y_zone_counts.get("central", 0) + y_zone_counts.get("mid", 0)
    if y_zone_counts:
        print(
            f"blocks span all target heights: central/mid={central_blocks} "
            f"corner/wide={wide_blocks}"
        )

    # Pattern consistency
    print("\n=== PATTERN CONSISTENCY ===")
    mins = [m["dist_stats"].get("min") for m in per_match if m["dist_stats"]]
    never_30 = all((m["inside_30m"] or 0) == 0 for m in per_match)
    all_self_dist = all(
        (m["gate_none"] or 0) == 0 and (m["targets_25"] or 0) == 0 for m in per_match
    )
    print(f"  every match min_dist: {[round(x,1) for x in mins]}")
    print(f"  zero inside_30m all matches: {never_30}")
    print(f"  zero gate_none/targets_25 all matches: {all_self_dist}")


if __name__ == "__main__":
    main()
