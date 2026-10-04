#!/usr/bin/env python3
"""Offline offensive progression / line-break analysis (expanded scope)."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, DefaultDict, Dict, Iterable, List, Optional, Set, Tuple

DEFAULT_ROOTS = [
    "/tmp/pv_debug/batch_runs/offensive_progression_diag_20260527",
    "/tmp/pv_debug/batch_runs/advanced_support_v22p_baseline_20260527",
    "/tmp/pv_debug/batch_runs/advanced_support_v22p_experiment_20260527",
    "/tmp/pv_debug/batch_runs/advanced_support_v22_baseline_20260527",
    "/tmp/pv_debug/batch_runs/advanced_support_v22_experiment_20260527",
]

CENTRAL_LANES = {"center", "half_space"}
FUTURE_RUN_UNUMS = {7, 8, 10, 11}
FORWARD_UNUMS = {9, 10, 11}
EXTREME_MARKED_DIST = 2.5
MARKED_DIST = 4.0
UNMARKED_DIST = 5.0


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def find_match_dirs(root: str) -> List[str]:
    if not os.path.isdir(root):
        return []
    if os.path.isfile(os.path.join(root, "progression_analysis.jsonl")) or glob.glob(
        os.path.join(root, "player_*_decision.jsonl")
    ):
        return [root]
    return sorted(
        d
        for d in glob.glob(os.path.join(root, "match_*"))
        if os.path.isdir(d) and not d.endswith(".runner.log")
    )


def pos_xy(row: Dict[str, Any], key: str) -> Tuple[Optional[float], Optional[float]]:
    pos = row.get(key)
    if isinstance(pos, dict):
        x = pos.get("x")
        y = pos.get("y")
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            return float(x), float(y)
    return None, None


def pos_x(row: Dict[str, Any], key: str) -> Optional[float]:
    x, _ = pos_xy(row, key)
    return x


def in_expanded_scope(
    carrier_unum: Optional[int],
    carrier_x: Optional[float],
    ball_x: Optional[float],
    zone: Optional[str],
) -> bool:
    if carrier_unum in FORWARD_UNUMS:
        return True
    if carrier_x is not None and carrier_x > 15.0:
        return True
    if ball_x is not None and ball_x > 15.0:
        return True
    if zone == "attacking_third":
        return True
    if zone == "middle_third" and carrier_x is not None and carrier_x > 0.0:
        return True
    return False


def bucket_tags(carrier_x: Optional[float], dist_goal: Optional[float]) -> Set[str]:
    tags: Set[str] = set()
    if carrier_x is None:
        return tags
    if carrier_x <= 0.0:
        tags.add("build_up")
    if 0.0 < carrier_x <= 15.0:
        tags.add("approach")
    if 15.0 < carrier_x <= 25.0:
        tags.add("advanced_approach")
    if carrier_x > 17.5:
        tags.add("final_third")
    if dist_goal is not None and dist_goal < 35.0:
        tags.add("near_box")
    if dist_goal is not None and dist_goal < 30.0:
        tags.add("shoot_range")
    return tags


def is_central_lane(lane: Optional[str]) -> bool:
    return bool(lane and lane in CENTRAL_LANES)


def classify_pass_direction(dx: float) -> str:
    if dx > 1.0:
        return "forward"
    if dx < -1.0:
        return "backward"
    return "lateral"


@dataclass
class BucketStats:
    snapshots: int = 0
    kicks: int = 0
    sequences: int = 0
    carrier_9_10_11: int = 0
    pass_forward: int = 0
    pass_lateral: int = 0
    pass_backward: int = 0
    dribble_forward: int = 0
    dribble_center: int = 0
    dribble_sideline: int = 0
    line_break_options: int = 0
    line_break_not_selected: int = 0
    between_lines_unmarked: int = 0
    future_run_total: int = 0
    future_run_useful: int = 0
    under_pressure: int = 0
    feint_considered: int = 0
    feint_executed: int = 0
    possession_losses: int = 0
    stagnant_sequences: int = 0


def new_bucket_stats() -> DefaultDict[str, BucketStats]:
    return defaultdict(BucketStats)


@dataclass
class AnalysisStore:
    roots: List[str] = field(default_factory=list)
    match_dirs: List[str] = field(default_factory=list)
    snapshots: List[Dict[str, Any]] = field(default_factory=list)
    expanded_snapshots: List[Dict[str, Any]] = field(default_factory=list)
    line_break_events: List[Dict[str, Any]] = field(default_factory=list)
    pressure: List[Dict[str, Any]] = field(default_factory=list)
    sequences: List[Dict[str, Any]] = field(default_factory=list)
    feints: List[Dict[str, Any]] = field(default_factory=list)
    kicks: List[Dict[str, Any]] = field(default_factory=list)
    expanded_kicks: List[Dict[str, Any]] = field(default_factory=list)
    chain_candidates: List[Dict[str, Any]] = field(default_factory=list)
    snapshots_by_key: Dict[Tuple[str, int], Dict[str, Any]] = field(default_factory=dict)
    kicks_by_key: Dict[Tuple[str, int, int], Dict[str, Any]] = field(default_factory=dict)
    chain_by_key: Dict[Tuple[str, int, int], Dict[str, Any]] = field(default_factory=dict)
    bucket_stats: DefaultDict[str, BucketStats] = field(default_factory=new_bucket_stats)

    line_break_missed: List[Dict[str, Any]] = field(default_factory=list)
    future_run_good: List[Dict[str, Any]] = field(default_factory=list)
    backward_under_pressure: List[Dict[str, Any]] = field(default_factory=list)
    stagnant_ranked: List[Dict[str, Any]] = field(default_factory=list)
    no_between_lines: List[Dict[str, Any]] = field(default_factory=list)


def line_break_option_from_pass(
    opt: Dict[str, Any],
    carrier_x: float,
    def_line_x: float,
) -> bool:
    lane = opt.get("receiver_lane")
    if not is_central_lane(lane):
        return False
    rx, _ = pos_xy(opt, "receiver_pos")
    if rx is None or rx <= carrier_x + 1.0:
        return False
    opp_dist = opt.get("nearest_opponent_dist")
    if isinstance(opp_dist, (int, float)) and float(opp_dist) < EXTREME_MARKED_DIST:
        return False
    beyond_line = def_line_x > -500.0 and rx > def_line_x + 0.5
    between_lines = bool(opt.get("receiver_between_lines"))
    if def_line_x > -500.0 and carrier_x + 1.5 < rx < def_line_x - 0.5:
        between_lines = True
    if opt.get("pass_breaks_line"):
        beyond_line = True
    return beyond_line or (between_lines and (not isinstance(opp_dist, (int, float)) or float(opp_dist) >= MARKED_DIST))


def between_lines_unmarked_option(opt: Dict[str, Any], def_line_x: float, carrier_x: float) -> bool:
    if not opt.get("receiver_between_lines"):
        rx, _ = pos_xy(opt, "receiver_pos")
        if rx is None or def_line_x <= -500.0:
            return False
        if not (carrier_x + 1.5 < rx < def_line_x - 0.5):
            return False
    opp_dist = opt.get("nearest_opponent_dist")
    if isinstance(opp_dist, (int, float)) and float(opp_dist) < UNMARKED_DIST:
        return False
    return bool(opt.get("receiver_unmarked")) or (
        isinstance(opp_dist, (int, float)) and float(opp_dist) >= UNMARKED_DIST
    )


def enhanced_future_run(
    fr: Dict[str, Any],
    carrier_x: float,
    def_line_x: float,
) -> bool:
    unum = fr.get("unum")
    if unum not in FUTURE_RUN_UNUMS:
        return False
    px, py = pos_xy(fr, "pos")
    if px is None:
        return False
    vel = fr.get("vel") if isinstance(fr.get("vel"), dict) else {}
    vx = float(vel.get("x", 0.0) or 0.0)
    vy = float(vel.get("y", 0.0) or 0.0)
    marked = bool(fr.get("marked"))
    if isinstance(fr.get("nearest_opponent_dist"), (int, float)):
        marked = float(fr["nearest_opponent_dist"]) < MARKED_DIST
    moving_forward = bool(fr.get("moving_ahead_of_carrier")) or vx > 0.12 or px > carrier_x + 0.4
    toward_center = bool(fr.get("moving_toward_center_or_half_space"))
    if py is not None and abs(py) > 2.0:
        toward_center = toward_center or (py > 0 and vy < -0.05) or (py < 0 and vy > 0.05)
    behind_def = bool(fr.get("moving_behind_defenders")) or (
        def_line_x > -500.0 and px > def_line_x + 0.5
    )
    central_lane = fr.get("lane") in CENTRAL_LANES
    reducing_to_space = def_line_x > -500.0 and px < def_line_x and moving_forward
    return (not marked) and central_lane and (moving_forward or toward_center or behind_def or reducing_to_space)


def is_stagnant_sequence(row: Dict[str, Any]) -> bool:
    if row.get("ended_with_loss"):
        return True
    if row.get("backward_or_lateral_dominant"):
        return True
    net = row.get("net_x_progress")
    passes = row.get("pass_count") or 0
    dur = row.get("duration_cycles") or 0
    if isinstance(net, (int, float)) and abs(float(net)) < 2.0 and dur >= 3:
        return True
    if row.get("no_net_progress") and passes >= 1:
        return True
    if row.get("had_line_break_option") and not row.get("line_break_chosen"):
        return True
    if row.get("midfield_presser_recovery"):
        return True
    return False


def add_to_buckets(
    stats: DefaultDict[str, BucketStats],
    tags: Set[str],
    updater,
) -> None:
    if not tags:
        tags = {"all"}
    for tag in tags:
        updater(stats[tag])
    updater(stats["all"])


def load_roots(roots: Iterable[str]) -> AnalysisStore:
    store = AnalysisStore(roots=list(roots))
    for root in roots:
        if not os.path.isdir(root):
            continue
        store.roots.append(root)
        for match_dir in find_match_dirs(root):
            store.match_dirs.append(match_dir)
            match_key = match_dir

            for row in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl")):
                row["_match_dir"] = match_key
                row["_batch_root"] = root
                t = row.get("type")
                if t == "offensive_progression_snapshot":
                    store.snapshots.append(row)
                    cyc = row.get("cycle")
                    if isinstance(cyc, int):
                        store.snapshots_by_key[(match_key, cyc)] = row
                    cx = pos_x(row, "ball_carrier_pos")
                    bx = pos_x(row, "ball_pos")
                    zone = row.get("internal_field_zone")
                    unum = row.get("ball_carrier_unum")
                    dist_goal = row.get("ball_carrier_dist_to_goal")
                    if isinstance(dist_goal, (int, float)):
                        dist_goal = float(dist_goal)
                    else:
                        dist_goal = None
                    if in_expanded_scope(unum, cx, bx, zone):
                        store.expanded_snapshots.append(row)
                elif t == "line_break_pass_option":
                    store.line_break_events.append(row)
                elif t == "carrier_under_pressure_decision":
                    store.pressure.append(row)
                elif t == "possession_sequence_summary":
                    store.sequences.append(row)
                elif t == "one_vs_one_feint_event":
                    store.feints.append(row)

            for path in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
                for row in load_jsonl(path):
                    row["_match_dir"] = match_key
                    row["_batch_root"] = root
                    t = row.get("type")
                    if t == "kick_decision":
                        store.kicks.append(row)
                        cyc = row.get("cycle")
                        unum = row.get("unum")
                        if isinstance(cyc, int) and isinstance(unum, int):
                            store.kicks_by_key[(match_key, cyc, unum)] = row
                        cx = pos_x(row, "self_pos")
                        bx = pos_x(row, "ball_pos")
                        zone = row.get("internal_field_zone")
                        if in_expanded_scope(unum, cx, bx, zone):
                            store.expanded_kicks.append(row)
                    elif t == "chain_action_candidates":
                        cyc = row.get("cycle")
                        unum = row.get("unum")
                        if isinstance(cyc, int) and isinstance(unum, int):
                            store.chain_by_key[(match_key, cyc, unum)] = row
                        store.chain_candidates.append(row)

    return store


def analyze_snapshot(store: AnalysisStore, snap: Dict[str, Any]) -> None:
    cx = pos_x(snap, "ball_carrier_pos")
    bx = pos_x(snap, "ball_pos")
    zone = snap.get("internal_field_zone")
    unum = snap.get("ball_carrier_unum")
    dist_goal = snap.get("ball_carrier_dist_to_goal")
    if isinstance(dist_goal, (int, float)):
        dist_goal = float(dist_goal)
    else:
        dist_goal = None
    tags = bucket_tags(cx, dist_goal)
    def_line_x = snap.get("opponent_defensive_line_x")
    if not isinstance(def_line_x, (int, float)):
        def_line_x = -1000.0
    else:
        def_line_x = float(def_line_x)

    lb_opts: List[Dict[str, Any]] = []
    btwn_unmarked = 0
    for opt in snap.get("pass_options") or []:
        if cx is None:
            continue
        if line_break_option_from_pass(opt, float(cx), def_line_x):
            lb_opts.append(opt)
        if between_lines_unmarked_option(opt, def_line_x, float(cx)):
            btwn_unmarked += 1

    future_total = 0
    future_useful = 0
    for fr in snap.get("future_runners") or []:
        if fr.get("unum") not in FUTURE_RUN_UNUMS:
            continue
        future_total += 1
        if cx is not None and enhanced_future_run(fr, float(cx), def_line_x):
            future_useful += 1
            store.future_run_good.append(
                {
                    "cycle": snap.get("cycle"),
                    "_match_dir": snap.get("_match_dir"),
                    "unum": fr.get("unum"),
                    "carrier_unum": unum,
                    "carrier_x": cx,
                    "score": 1.0,
                    **fr,
                }
            )

    snap["_lb_opts"] = lb_opts
    snap["_btwn_unmarked"] = btwn_unmarked

    def bump(bs: BucketStats) -> None:
        bs.snapshots += 1
        if unum in FORWARD_UNUMS:
            bs.carrier_9_10_11 += 1
        bs.line_break_options += len(lb_opts)
        bs.between_lines_unmarked += btwn_unmarked
        bs.future_run_total += future_total
        bs.future_run_useful += future_useful

    add_to_buckets(store.bucket_stats, tags, bump)

    if len(lb_opts) == 0 and cx is not None and cx > 0:
        store.no_between_lines.append(
            {
                "cycle": snap.get("cycle"),
                "_match_dir": snap.get("_match_dir"),
                "carrier_unum": unum,
                "carrier_x": cx,
                "def_line_x": def_line_x,
                "opponents_between": snap.get("opponents_between_ball_and_goal"),
                "score": float(snap.get("nearest_opponent_dist") or 0),
            }
        )


def analyze_kick(store: AnalysisStore, kick: Dict[str, Any]) -> None:
    cx = pos_x(kick, "self_pos")
    bx = pos_x(kick, "ball_pos")
    zone = kick.get("internal_field_zone")
    unum = kick.get("unum")
    dist_goal = kick.get("self_dist_to_goal")
    if isinstance(dist_goal, (int, float)):
        dist_goal = float(dist_goal)
    else:
        dist_goal = None
    tags = bucket_tags(cx, dist_goal)
    match_key = str(kick.get("_match_dir"))
    cyc = kick.get("cycle")
    snap = store.snapshots_by_key.get((match_key, cyc)) if isinstance(cyc, int) else None

    def bump(bs: BucketStats) -> None:
        bs.kicks += 1
        if unum in FORWARD_UNUMS:
            bs.carrier_9_10_11 += 1

    add_to_buckets(store.bucket_stats, tags, bump)

    action = kick.get("selected_action")
    if action == "pass":
        direction = kick.get("pass_direction")
        if direction == "forward":
            for t in tags:
                store.bucket_stats[t].pass_forward += 1
            store.bucket_stats["all"].pass_forward += 1
        elif direction == "backward":
            for t in tags:
                store.bucket_stats[t].pass_backward += 1
            store.bucket_stats["all"].pass_backward += 1
        else:
            for t in tags:
                store.bucket_stats[t].pass_lateral += 1
            store.bucket_stats["all"].pass_lateral += 1
    elif action == "dribble":
        if kick.get("dribble_moves_forward"):
            for t in tags:
                store.bucket_stats[t].dribble_forward += 1
            store.bucket_stats["all"].dribble_forward += 1
        if kick.get("dribble_moves_toward_center"):
            for t in tags:
                store.bucket_stats[t].dribble_center += 1
            store.bucket_stats["all"].dribble_center += 1
        direction = kick.get("dribble_direction")
        if direction and "side" in str(direction):
            for t in tags:
                store.bucket_stats[t].dribble_sideline += 1
            store.bucket_stats["all"].dribble_sideline += 1

    lb_opts: List[Dict[str, Any]] = []
    def_line_x = -1000.0
    if snap:
        def_line_x = float(snap.get("opponent_defensive_line_x") or -1000.0)
        lb_opts = list(snap.get("_lb_opts") or [])
    elif cx is not None:
        tx, _ = pos_xy(kick, "target_point")
        lane = kick.get("target_lane") or kick.get("receiver_lane")
        if tx is not None and is_central_lane(lane) and tx > float(cx) + 1.0:
            opp = kick.get("receiver_nearest_opp_dist")
            if not isinstance(opp, (int, float)) or float(opp) >= EXTREME_MARKED_DIST:
                lb_opts = [{"synthetic": True}]

    selected_breaks = False
    if action == "pass" and cx is not None:
        tx, _ = pos_xy(kick, "target_point")
        lane = kick.get("target_lane") or kick.get("receiver_lane")
        if tx is not None and is_central_lane(lane) and tx > float(cx) + 1.0:
            if def_line_x > -500.0 and tx > def_line_x + 0.5:
                selected_breaks = True

    missed = len(lb_opts) > 0 and not selected_breaks and action == "pass"
    if missed:
        for t in tags:
            store.bucket_stats[t].line_break_not_selected += 1
        store.bucket_stats["all"].line_break_not_selected += 1
        score = len(lb_opts) * 10.0
        if kick.get("forward_central_option_existed_but_not_selected"):
            score += 5.0
        if kick.get("pass_direction") == "backward":
            score += 8.0
        store.line_break_missed.append(
            {
                "cycle": cyc,
                "_match_dir": match_key,
                "carrier_unum": unum,
                "carrier_x": cx,
                "line_break_options": len(lb_opts),
                "selected_action": action,
                "pass_direction": kick.get("pass_direction"),
                "forward_central_missed": kick.get("forward_central_option_existed_but_not_selected"),
                "chain_score": kick.get("chain_score"),
                "score": score,
            }
        )

    nearest_opp = kick.get("nearest_opponent_dist")
    if isinstance(nearest_opp, (int, float)) and float(nearest_opp) <= 6.0:
        for t in tags:
            store.bucket_stats[t].under_pressure += 1
        store.bucket_stats["all"].under_pressure += 1
        if action == "pass" and kick.get("pass_direction") == "backward":
            store.backward_under_pressure.append(
                {
                    "cycle": cyc,
                    "_match_dir": match_key,
                    "carrier_unum": unum,
                    "nearest_opp": nearest_opp,
                    "target_x": pos_x(kick, "target_point"),
                    "receiver_unum": kick.get("receiver_unum"),
                    "line_break_options": len(lb_opts),
                    "dribble_available": kick.get("dribble_moves_forward"),
                    "score": float(nearest_opp) + (10.0 if lb_opts else 0.0),
                }
            )


def analyze_sequences(store: AnalysisStore) -> None:
    for row in store.sequences:
        start = row.get("start_cycle")
        match_key = str(row.get("_match_dir"))
        snap = None
        if isinstance(start, int):
            snap = store.snapshots_by_key.get((match_key, start))
        cx = None
        dist_goal = None
        if snap:
            cx = pos_x(snap, "ball_carrier_pos")
            dist_goal = snap.get("ball_carrier_dist_to_goal")
        tags = bucket_tags(cx, float(dist_goal) if isinstance(dist_goal, (int, float)) else None)

        stagnant = is_stagnant_sequence(row)

        def bump(bs: BucketStats) -> None:
            bs.sequences += 1
            if row.get("ended_with_loss"):
                bs.possession_losses += 1
            if stagnant:
                bs.stagnant_sequences += 1

        add_to_buckets(store.bucket_stats, tags, bump)
        if stagnant:
            score = float(row.get("pass_count") or 0)
            if row.get("backward_or_lateral_dominant"):
                score += 5.0
            if row.get("ended_with_loss"):
                score += 4.0
            store.stagnant_ranked.append({**row, "score": score})


def analyze_feints(store: AnalysisStore) -> None:
    for row in store.feints:
        match_key = str(row.get("_match_dir"))
        cyc = row.get("cycle")
        snap = store.snapshots_by_key.get((match_key, cyc)) if isinstance(cyc, int) else None
        cx = pos_x(snap, "ball_carrier_pos") if snap else pos_x(row, "pos")
        dist_goal = snap.get("ball_carrier_dist_to_goal") if snap else None
        tags = bucket_tags(cx, float(dist_goal) if isinstance(dist_goal, (int, float)) else None)

        def bump(bs: BucketStats) -> None:
            if row.get("considered"):
                bs.feint_considered += 1
            if row.get("executed"):
                bs.feint_executed += 1

        add_to_buckets(store.bucket_stats, tags, bump)


def run_analysis(roots: Iterable[str]) -> AnalysisStore:
    store = load_roots(roots)
    for snap in store.expanded_snapshots:
        analyze_snapshot(store, snap)
    for kick in store.expanded_kicks:
        analyze_kick(store, kick)
    analyze_sequences(store)
    analyze_feints(store)
    return store


def top_n(rows: List[Dict[str, Any]], n: int = 10) -> List[Dict[str, Any]]:
    return sorted(rows, key=lambda r: float(r.get("score") or 0), reverse=True)[:n]


def explain_cycle_247(store: AnalysisStore) -> str:
    match_suffix = "match_1_match_20260527_013045"
    kick = None
    chain = None
    snap = None
    pressure = None
    for k in store.kicks:
        if k.get("cycle") == 247 and k.get("unum") == 11 and match_suffix in str(k.get("_match_dir")):
            kick = k
    for c in store.chain_candidates:
        if c.get("cycle") == 247 and c.get("unum") == 11 and match_suffix in str(c.get("_match_dir")):
            chain = c
    for s in store.snapshots:
        if s.get("cycle") == 247 and match_suffix in str(s.get("_match_dir")):
            snap = s
    for p in store.pressure:
        if p.get("cycle") == 247 and match_suffix in str(p.get("_match_dir")):
            pressure = p

    lines = ["\n=== H. CYCLE 247 (match 1) ==="]
    if not kick:
        lines.append("  kick_decision not found")
        return "\n".join(lines)

    lines.append(f"  carrier 11 @ ({pos_x(kick, 'self_pos'):.2f},) pressure opp={kick.get('nearest_opponent_dist'):.2f}m")
    lines.append(f"  selected: {kick.get('selected_action')} -> receiver {kick.get('receiver_unum')} ({kick.get('pass_direction')})")
    lines.append(f"  target ({pos_x(kick, 'target_point')},) lane={kick.get('target_lane')}")
    lines.append(f"  forward_central_option_existed_but_not_selected={kick.get('forward_central_option_existed_but_not_selected')}")
    lines.append(f"  chain_score={kick.get('chain_score')} first_action={kick.get('chain_first_action_type')}")

    if snap:
        opts = snap.get("_lb_opts") or []
        lines.append(f"  snapshot line_break_options={len(opts)} between_lines_unmarked={snap.get('_btwn_unmarked')}")
        for opt in opts[:3]:
            rx, ry = pos_xy(opt, "receiver_pos")
            lines.append(
                f"    -> tm{opt.get('receiver_unum')} ({rx:.1f},{ry:.1f}) lane={opt.get('receiver_lane')} "
                f"opp={opt.get('nearest_opponent_dist')} breaks={opt.get('pass_breaks_line')}"
            )
        for opt in snap.get("pass_options") or []:
            if opt.get("receiver_unum") == 9:
                rx, ry = pos_xy(opt, "receiver_pos")
                lines.append(
                    f"    tm9 option: ({rx:.1f},{ry:.1f}) lane={opt.get('receiver_lane')} "
                    f"unmarked={opt.get('receiver_unmarked')} breaks_line={opt.get('pass_breaks_line')}"
                )

    if chain:
        lines.append(
            f"  chain: best_central_or_half={chain.get('best_central_or_half_score')} "
            f"selected_score={chain.get('selected_score')} wing_over_central={chain.get('selected_wing_over_better_central')}"
        )
        lines.append(
            f"  top1={chain.get('top_candidates', [{}])[0].get('action_type')} "
            f"eval={chain.get('top_candidates', [{}])[0].get('evaluation')} "
            f"lane={chain.get('top_candidates', [{}])[0].get('target_lane')}"
        )
        best_pass_to_9 = None
        for cand in chain.get("top_candidates") or []:
            if cand.get("receiver_unum") == 9:
                best_pass_to_9 = cand
        if best_pass_to_9:
            lines.append(f"  pass-to-9 in top_candidates: eval={best_pass_to_9.get('evaluation')}")
        else:
            lines.append("  pass-to-9 NOT in logged top-5 candidates (may exist deeper in tree)")

    lines.append("  interpretation:")
    lines.append("  - tm9 was ahead with pass_breaks_line in snapshot; opp~5.2m (not wide open, not extreme mark)")
    lines.append("  - Chain ranked wing/backward pass -7.18 above half-space dribble -3.63 (safe dribble flagged unsafe)")
    lines.append("  - forward_central_option_existed_but_not_selected=true; choose_better preferred safe wing pass")
    lines.append("  - Dribble was plausible in score but danger_eval marked dribble candidates unsafe")
    return "\n".join(lines)


def print_report(store: AnalysisStore) -> None:
    print("OFFENSIVE_PROGRESSION_ANALYSIS (expanded scope)")
    print("\n=== A. BATCHES / MATCHES ===")
    for root in dict.fromkeys(store.roots):
        n = sum(1 for m in store.match_dirs if str(m).startswith(root))
        print(f"  {root}  matches={n}")
    print(f"  total match dirs: {len(store.match_dirs)}")
    print(f"  progression snapshots total: {len(store.snapshots)}")
    print(f"  expanded-scope snapshots: {len(store.expanded_snapshots)}")
    print(f"  expanded-scope kick decisions: {len(store.expanded_kicks)}")

    print("\n=== B. SAMPLE BY BUCKET ===")
    order = [
        "all",
        "build_up",
        "approach",
        "advanced_approach",
        "final_third",
        "near_box",
        "shoot_range",
    ]
    for name in order:
        if name not in store.bucket_stats:
            continue
        b = store.bucket_stats[name]
        print(
            f"  [{name}] snaps={b.snapshots} kicks={b.kicks} seq={b.sequences} "
            f"fwd9-11={b.carrier_9_10_11} lb_opts={b.line_break_options} "
            f"lb_missed={b.line_break_not_selected} btwn_free={b.between_lines_unmarked} "
            f"future={b.future_run_useful}/{b.future_run_total} stagnant={b.stagnant_sequences}"
        )
        if b.kicks:
            print(
                f"         passes F/L/B={b.pass_forward}/{b.pass_lateral}/{b.pass_backward} "
                f"drib F/C/S={b.dribble_forward}/{b.dribble_center}/{b.dribble_sideline} "
                f"pressure={b.under_pressure} feint={b.feint_executed}/{b.feint_considered}"
            )

    all_b = store.bucket_stats["all"]
    print("\n=== C. LINE-BREAK: AVAILABLE VS CHOSEN (expanded) ===")
    print(f"  line-break options (snapshot recompute): {all_b.line_break_options}")
    print(f"  kicks with line-break available but not selected: {all_b.line_break_not_selected}")
    print(f"  between-lines + unmarked options (sum): {all_b.between_lines_unmarked}")

    print("\n=== D. BETWEEN-LINES RECEIVERS ===")
    print(f"  snapshots with zero line-break/between option: {len(store.no_between_lines)} (expanded)")

    print("\n=== E. FUTURE RUNS 7/8/10/11 ===")
    print(f"  useful future-run flags: {all_b.future_run_useful}/{all_b.future_run_total}")

    print("\n=== F. 1v1 / PRESSURE ===")
    print(f"  kick decisions under pressure (<=6m): {all_b.under_pressure}")
    print(f"  backward pass under pressure events: {len(store.backward_under_pressure)}")
    print(f"  feint considered/executed: {all_b.feint_considered}/{all_b.feint_executed}")

    print("\n=== G. STAGNATION / LOSS ===")
    print(f"  possession sequences: {all_b.sequences}")
    print(f"  stagnant sequences (relaxed): {all_b.stagnant_sequences}")
    print(f"  possession losses: {all_b.possession_losses}")

    print(explain_cycle_247(store))

    print("\n=== I. TOP 10 LINE-BREAK AVAILABLE, NOT CHOSEN ===")
    for row in top_n(store.line_break_missed):
        print(
            f"  cycle={row.get('cycle')} {os.path.basename(str(row.get('_match_dir')))} "
            f"tm{row.get('carrier_unum')} lb={row.get('line_break_options')} "
            f"pass={row.get('pass_direction')} fwd_central_missed={row.get('forward_central_missed')}"
        )

    print("\n=== J. TOP 10 USEFUL FUTURE RUNS ===")
    for row in top_n(store.future_run_good):
        print(
            f"  cycle={row.get('cycle')} {os.path.basename(str(row.get('_match_dir')))} "
            f"tm{row.get('unum')} carrier={row.get('carrier_unum')}"
        )

    print("\n=== K. TOP 10 BACKWARD PASS UNDER PRESSURE ===")
    for row in top_n(store.backward_under_pressure):
        print(
            f"  cycle={row.get('cycle')} {os.path.basename(str(row.get('_match_dir')))} "
            f"tm{row.get('carrier_unum')} opp={row.get('nearest_opp'):.2f} "
            f"lb_opts={row.get('line_break_options')}"
        )

    print("\n=== L. TOP 10 STAGNANT SEQUENCES ===")
    for row in top_n(store.stagnant_ranked):
        print(
            f"  start={row.get('start_cycle')} {os.path.basename(str(row.get('_match_dir')))} "
            f"passes={row.get('pass_count')} net_x={row.get('net_x_progress')} "
            f"loss={row.get('ended_with_loss')} reason={row.get('end_reason')}"
        )

    print("\n=== M. TOP 10 NO LINE-BREAK OPTION (expanded snapshots) ===")
    for row in top_n(store.no_between_lines):
        print(
            f"  cycle={row.get('cycle')} {os.path.basename(str(row.get('_match_dir')))} "
            f"tm{row.get('carrier_unum')} x={row.get('carrier_x'):.1f} "
            f"def_line={row.get('def_line_x'):.1f} opps_ahead={row.get('opponents_between')}"
        )

    print("\n=== N. DIAGNOSIS (expanded aggregate) ===")
    diagnose(all_b, len(store.expanded_snapshots), len(store.expanded_kicks))


def diagnose(b: BucketStats, n_snaps: int, n_kicks: int) -> None:
    if n_snaps < 30 and n_kicks < 100:
        print("  NOTE: still modest sample — progression logs only in offensive_progression_diag batch;")
        print("        kick/chain data augmented from v22 HELIOS batches.")
    if b.line_break_options > 0 and b.line_break_not_selected > b.line_break_options * 0.3:
        print("  (1) Line-break often EXISTS but is NOT chosen — strong evidence for choice/scoring bias.")
    elif b.line_break_options == 0:
        print("  (1) Line-break options rare in expanded sample — generation/geometry problem.")
    else:
        print("  (1) Mixed: some line-break options, not dominant pattern.")

    if b.between_lines_unmarked < max(5, b.snapshots * 0.05):
        print("  (2) Free receivers BETWEEN lines are rare — positioning/mark-blocking issue.")
    else:
        print("  (2) Some between-lines unmarked targets exist — not purely absent.")

    if b.future_run_total > 0 and b.future_run_useful / max(1, b.future_run_total) < 0.15:
        print("  (3) 10/11/7/8 rarely make useful future runs — off-ball movement gap.")
    else:
        print("  (3) Future runs occasionally useful — secondary factor.")

    if b.under_pressure > 0 and b.pass_backward > b.pass_forward:
        print("  (4) Under pressure, backward passes dominate — 1v1/dribble not taken often.")
    if b.feint_executed < b.feint_considered * 0.5:
        print("     Feint considered but seldom executed when chain prefers pass.")

    if b.stagnant_sequences > max(3, b.sequences * 0.2):
        print("  (5) Circulation without progress is common — sequences stall or recycle.")
    print("\n  Recommended next experiment (do not implement yet):")
    print("  - Log-only: widen progression capture to every cycle with ball.x>0 in HELIOS batch; OR")
    print("  - Behavior trial: pass filter preferring line_break / central over wing safety when tm9/10 free.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Expanded offensive progression analysis")
    ap.add_argument(
        "roots",
        nargs="*",
        default=DEFAULT_ROOTS,
        help="batch root dirs (default: known HELIOS archives)",
    )
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]
    if not roots:
        raise SystemExit("no valid batch roots")
    store = run_analysis(roots)
    print_report(store)


if __name__ == "__main__":
    main()
