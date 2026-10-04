#!/usr/bin/env python3
"""Shared metrics helpers for CenterInsideSelectionPreference sanity analysis."""

from __future__ import annotations

import glob
import os
import statistics
from collections import Counter, defaultdict
from typing import Any

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    ATTACK_UNUMS,
    HORIZONS,
    Possession,
    attack_lane,
    build_possessions,
    discover_matches,
    dist_to_goal,
    followup_at,
    lane_stats,
    load_match_bundle,
    pct_f,
    route_stats,
    vec,
)
from analyze_half_space_attack_route_design_dryrun import load_jsonl  # noqa: E402

GOAL_X = 52.5
INSIDE_LANES = frozenset({"center", "half_space"})
REAL_INSIDE_DIRECTIONS = frozenset({"forward", "inside", "forward_inside"})
RECYCLE_DIRECTIONS = frozenset({"backward", "lateral", "recycle"})


def load_cycle_snapshots(match_dir: str) -> dict[int, dict[str, Any]]:
    path = os.path.join(match_dir, "cycle_snapshot.jsonl")
    out: dict[int, dict[str, Any]] = {}
    for row in load_jsonl(path):
        if row.get("type") != "cycle_snapshot":
            continue
        c = row.get("cycle")
        if isinstance(c, int):
            out[c] = row
    return out


def build_ball_timeline(match_dir: str) -> dict[int, dict[str, float]]:
    """Merge ball positions from kick_decision, progression snapshots, cycle snapshots."""
    timeline: dict[int, dict[str, float]] = {}

    for row in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl")):
        if row.get("type") == "offensive_progression_snapshot":
            c = row.get("cycle")
            pos = vec(row, "ball_carrier_pos")
            if isinstance(c, int) and pos:
                timeline[c] = pos
        elif row.get("type") == "possession_sequence_summary":
            continue

    for snap in load_cycle_snapshots(match_dir).values():
        c = snap.get("cycle")
        pos = vec(snap, "ball_pos")
        if isinstance(c, int) and pos:
            timeline[c] = pos

    for path in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
        for row in load_jsonl(path):
            if row.get("type") != "kick_decision":
                continue
            c = row.get("cycle")
            pos = vec(row, "ball_pos")
            if isinstance(c, int) and pos:
                timeline[c] = pos

    return timeline


def ball_at(
    timeline: dict[int, dict[str, float]],
    cycle: int,
    *,
    max_gap: int = 15,
) -> dict[str, float] | None:
    if cycle in timeline:
        return timeline[cycle]
    if not timeline:
        return None
    nearest = min(timeline, key=lambda c: abs(c - cycle))
    if abs(nearest - cycle) > max_gap:
        return None
    return timeline[nearest]


def vec_from_probe(row: dict[str, Any], key: str) -> dict[str, float] | None:
    v = row.get(key)
    if isinstance(v, dict) and isinstance(v.get("x"), (int, float)):
        return {"x": float(v["x"]), "y": float(v["y"])}
    return None


def run_batch_route_audit(batch_root: str) -> dict[str, Any]:
    """Route/lane audit using discover_matches(batch_root) directly."""
    all_poss: list[Possession] = []
    match_count = 0
    for md in discover_matches(batch_root):
        bundle = load_match_bundle(md)
        if not bundle["kicks"]:
            continue
        all_poss.extend(build_possessions(bundle, batch_root))
        match_count += 1
    rs = route_stats(all_poss)
    ls = lane_stats(all_poss)
    return {
        "match_count": match_count,
        "possessions": all_poss,
        "route_stats": rs,
        "lane_stats": ls,
    }


def route_compare_from_audit(audit: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rs = audit.get("route_stats", {})
    keys = (
        "center_circulation",
        "p9_wing_carrier",
        "p9_central_half_space",
        "u10_central_half_space",
    )
    out: dict[str, dict[str, Any]] = {}
    for key in keys:
        st = rs.get(key, {})
        n = int(st.get("n", 0) or 0)
        out[key] = {
            "n": n,
            "sterile_pct": pct_f(int(st.get("sterile", 0) or 0), n),
            "dangerous_pct": pct_f(int(st.get("dangerous", 0) or 0), n),
            "trap_pct": pct_f(int(st.get("trap", 0) or 0), n),
            "lost_pct": pct_f(int(st.get("lost3", 0) or 0), n),
        }
    lane = audit.get("lane_stats", {}).get("half_space", {})
    ln = int(lane.get("n", 0) or 0)
    out["half_space_lane"] = {
        "n": ln,
        "dangerous_pct": pct_f(int(lane.get("dangerous", 0) or 0), ln),
    }
    return out


def inside_pass_counts(batch_root: str) -> dict[str, int]:
    inside = real_inside = center_recycle = 0
    lane_counts: Counter[str] = Counter()
    for md in discover_matches(batch_root):
        for path in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for row in load_jsonl(path):
                if row.get("type") != "kick_decision" or row.get("selected_action") != "pass":
                    continue
                if not row.get("kickable", True):
                    continue
                lane = str(
                    row.get("target_lane")
                    or row.get("receiver_lane")
                    or row.get("pass_lane")
                    or row.get("selected_lane")
                    or ""
                )
                direction = str(row.get("pass_direction") or row.get("selected_pass_direction") or "")
                if lane:
                    lane_counts[lane] += 1
                if lane in INSIDE_LANES:
                    inside += 1
                    if direction in REAL_INSIDE_DIRECTIONS:
                        real_inside += 1
                if lane == "center" and direction in RECYCLE_DIRECTIONS:
                    center_recycle += 1
    return {
        "inside_selected": inside,
        "real_inside_selected": real_inside,
        "center_recycle_count": center_recycle,
        "target_lane": dict(lane_counts),
    }


def progression_dist_counts(batch_root: str) -> dict[str, int]:
    ft = d35 = d30 = 0
    for md in discover_matches(batch_root):
        bundle = load_match_bundle(md)
        for poss in build_possessions(bundle, batch_root):
            if poss.final_third:
                ft += 1
            min_dist = 999.0
            for kick in poss.kicks:
                if kick.dist > 0:
                    min_dist = min(min_dist, kick.dist)
            if min_dist <= 35.0:
                d35 += 1
            if min_dist <= 30.0:
                d30 += 1
    return {"final_third": ft, "dist_le_35": d35, "dist_le_30": d30}


def _possession_for_cycle(
    possessions: list[Possession],
    match_key: str,
    cycle: int,
) -> Possession | None:
    for poss in possessions:
        if poss.match_key != match_key:
            continue
        if poss.start_cycle <= cycle <= poss.end_cycle:
            return poss
    return None


def post_override_outcomes(
    batch_root: str,
    probes: list[dict],
    *,
    horizons: tuple[int, ...] = (3, 5, 10),
) -> dict[str, Any]:
    applied = [p for p in probes if p.get("override_applied")]
    match_dirs = {os.path.basename(md): md for md in discover_matches(batch_root)}
    bundle_cache: dict[str, dict[str, Any]] = {}
    timeline_cache: dict[str, dict[int, dict[str, float]]] = {}
    poss_cache: dict[str, list[Possession]] = {}

    kept = {h: 0 for h in horizons}
    lost = {h: 0 for h in horizons}
    trap_stag = {h: 0 for h in horizons}
    recycle = {h: 0 for h in horizons}
    forward = {h: 0 for h in horizons}
    half_space = {h: 0 for h in horizons}
    final_third = {h: 0 for h in horizons}
    d35 = {h: 0 for h in horizons}
    d30 = {h: 0 for h in horizons}
    measured = {h: 0 for h in horizons}
    n = len(applied)

    for row in applied:
        mk = row["_match"]
        md = match_dirs.get(mk)
        if not md:
            continue
        if mk not in bundle_cache:
            bundle_cache[mk] = load_match_bundle(md)
            timeline_cache[mk] = build_ball_timeline(md)
            poss_cache[mk] = build_possessions(bundle_cache[mk], batch_root)
        bundle = bundle_cache[mk]
        timeline = timeline_cache[mk]
        possessions = poss_cache[mk]
        start_c = int(row.get("cycle") or 0)
        start_ball = vec_from_probe(row, "ball_pos") or ball_at(timeline, start_c, max_gap=0)
        if not start_ball:
            start_ball = ball_at(timeline, start_c, max_gap=5)
        if not start_ball:
            continue
        start_x = start_ball["x"]
        start_dist = dist_to_goal(start_ball)
        poss = _possession_for_cycle(possessions, mk, start_c)
        followup = followup_at(bundle, start_c)

        for h in horizons:
            cy = start_c + h
            ball = ball_at(timeline, cy, max_gap=12)
            fu = followup.get(h) or {}
            if not ball and not fu:
                continue
            measured[h] += 1

            if fu.get("kept"):
                kept[h] += 1
            elif fu.get("lost"):
                lost[h] += 1
            elif poss:
                if poss.ended_loss and poss.end_cycle <= cy:
                    lost[h] += 1
                elif poss.outcome in ("trap", "sterile") and poss.end_cycle <= cy:
                    trap_stag[h] += 1
                elif cy <= poss.end_cycle:
                    kept[h] += 1

            if fu.get("trap") or fu.get("stagnant"):
                trap_stag[h] += 1

            if ball:
                if ball["x"] <= start_x + 0.5:
                    recycle[h] += 1
                if ball["x"] > start_x + 1.0:
                    forward[h] += 1
                if abs(ball["y"]) < 20.0:
                    half_space[h] += 1
                if ball["x"] >= 36.0:
                    final_third[h] += 1
                bdist = dist_to_goal(ball)
                if bdist <= 35.0:
                    d35[h] += 1
                if bdist <= 30.0:
                    d30[h] += 1
            elif fu:
                if fu.get("half_space") or fu.get("center"):
                    half_space[h] += 1
                if fu.get("final_third"):
                    final_third[h] += 1
                if fu.get("inside30"):
                    d30[h] += 1
                nd = float(fu.get("ball_carrier_dist_to_goal") or 999)
                if nd <= 35.0:
                    d35[h] += 1

    def rate(counter: dict[int, int], denom: dict[int, int] | None = None) -> dict[str, float]:
        d = denom or {h: n for h in horizons}
        return {f"+{h}": pct_f(counter[h], d[h]) for h in horizons}

    return {
        "n": n,
        "measured": rate(measured),
        "kept": rate(kept, measured),
        "lost": rate(lost, measured),
        "trap_stagnant": rate(trap_stag, measured),
        "recycle_after_override": rate(recycle, measured),
        "forward_progress_after_override": rate(forward, measured),
        "half_space_entry": rate(half_space, measured),
        "final_third": rate(final_third, measured),
        "dist_le_35": rate(d35, measured),
        "dist_le_30": rate(d30, measured),
    }


def regression_fixture_rows(batch_root: str) -> list[dict[str, Any]]:
    """Load first few override_applied probe rows for regression tests."""
    rows: list[dict[str, Any]] = []
    for md in sorted(discover_matches(batch_root)):
        mk = os.path.basename(md)
        for path in sorted(glob.glob(os.path.join(md, "player_*_decision.jsonl"))):
            for row in load_jsonl(path):
                if row.get("type") != "center_inside_selection_preference_probe":
                    continue
                if not row.get("override_applied"):
                    continue
                row = dict(row)
                row["_match"] = mk
                rows.append(row)
                if len(rows) >= 5:
                    return rows
    return rows
