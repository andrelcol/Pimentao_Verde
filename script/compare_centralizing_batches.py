#!/usr/bin/env python3
"""Compare baseline vs centralizing-dribble experiment batch archives."""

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
    decision_rows: List[Dict[str, Any]] = []
    centralizing: List[Dict[str, Any]] = []
    centralizing_chain: List[Dict[str, Any]] = []
    chain_candidates: List[Dict[str, Any]] = []

    for md in match_dirs:
        for path in glob.glob(os.path.join(md, "player_*_shoot.jsonl")):
            shoot_rows.extend(load_jsonl(path))
        for path in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for row in load_jsonl(path):
                if row.get("type") == "kick_decision":
                    decision_rows.append(row)
                elif row.get("type") == "centralizing_dribble":
                    centralizing.append(row)
                elif row.get("type") == "centralizing_chain_dribble":
                    centralizing_chain.append(row)
                elif row.get("type") == "centralizing_chain_dribble_candidate":
                    chain_candidates.append(row)

    summaries = dedupe_shoot_summaries(shoot_rows)
    kf = [
        e
        for e in summaries
        if e.get("kickable") and e.get("final_third")
    ]
    kf_dists = [e["self_dist_to_goal"] for e in kf if e.get("self_dist_to_goal") is not None]
    kf_abs_y = []
    for e in kf:
        _, y = pos_xy(e, "self_pos")
        if y is not None:
            kf_abs_y.append(abs(y))

    attackers = {9, 10, 11}
    att_dec = [e for e in decision_rows if e.get("unum") in attackers]
    att_lanes = Counter(e.get("self_lane") for e in att_dec)
    att_drib_dir = Counter(
        e.get("dribble_direction")
        for e in att_dec
        if e.get("selected_action") == "dribble"
    )
    att_actions = Counter(e.get("selected_action") for e in att_dec)
    off_drib = [
        e
        for e in att_dec
        if e.get("selected_action") == "dribble"
        and e.get("decision_path") == "basic_offensive_kick"
    ]
    off_drib_lanes = Counter(e.get("target_lane") for e in off_drib)

    return {
        "label": label,
        "root": root,
        "match_dirs": len(match_dirs),
        "kf_count": len(kf),
        "inside_30m": sum(1 for d in kf_dists if d < 30.0),
        "targets_25": sum(1 for e in kf if e.get("target_points_tested") == 25),
        "courses_pushed": sum(1 for e in kf if e.get("courses_pushed", 0) > 0),
        "do_shoot_success": sum(
            1 for r in shoot_rows if r.get("type") == "do_shoot_success"
        ),
        "kf_median_dist": statistics.median(kf_dists) if kf_dists else None,
        "kf_median_abs_y": statistics.median(kf_abs_y) if kf_abs_y else None,
        "kf_wing": sum(1 for e in kf if pos_xy(e, "self_pos")[1] and abs(pos_xy(e, "self_pos")[1] or 0) >= 20),
        "att_actions": dict(att_actions),
        "att_lanes": dict(att_lanes),
        "att_drib_dir": dict(att_drib_dir),
        "off_drib_lanes": dict(off_drib_lanes),
        "centralizing_applied": sum(
            1 for e in centralizing if e.get("centralizing_dribble_applied")
        ),
        "centralizing_events": len(centralizing),
        "centralizing_lane_shifts": Counter(
            (e.get("old_lane"), e.get("new_lane"))
            for e in centralizing
            if e.get("centralizing_dribble_applied")
        ),
        "centralizing_chain_applied": sum(
            1 for e in centralizing_chain if e.get("centralizing_chain_dribble_applied")
        ),
        "centralizing_chain_events": len(centralizing_chain),
        "centralizing_chain_lane_shifts": Counter(
            (e.get("old_lane"), e.get("new_lane"))
            for e in centralizing_chain
            if e.get("centralizing_chain_dribble_applied")
        ),
        "chain_dribble_target_lanes": Counter(
            e.get("target_lane")
            for e in decision_rows
            if e.get("selected_action") == "dribble"
            and e.get("decision_path") == "chain_action"
        ),
        "chain_candidate_total": len(chain_candidates),
        "chain_candidate_applied": sum(1 for e in chain_candidates if e.get("applied")),
        "chain_candidate_skip": Counter(
            e.get("skip_reason") or "applied" for e in chain_candidates if not e.get("applied")
        ),
        "chain_lane_shifts_applied": Counter(
            (e.get("old_lane"), e.get("new_lane"))
            for e in chain_candidates
            if e.get("applied")
        ),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("baseline")
    ap.add_argument("experiment")
    args = ap.parse_args()

    b = summarize("baseline (flag false)", args.baseline)
    e = summarize("experiment (flag true)", args.experiment)

    print("=== CENTRALIZING DRIBBLE A/B ===")
    for s in (b, e):
        print(f"\n--- {s['label']} ---")
        print(f"  archive: {s['root']}")
        print(f"  final_third_kickable: {s['kf_count']}")
        print(f"  inside_30m: {s['inside_30m']}")
        print(f"  kf median dist: {s['kf_median_dist']}")
        print(f"  kf median abs(y): {s['kf_median_abs_y']}")
        print(f"  kf wing (|y|>=20): {s['kf_wing']}")
        print(f"  targets_25: {s['targets_25']}")
        print(f"  courses_pushed>0: {s['courses_pushed']}")
        print(f"  do_shoot_success: {s['do_shoot_success']}")
        print(f"  attackers 9/10/11 actions: {s['att_actions']}")
        print(f"  attackers self_lane: {s['att_lanes']}")
        print(f"  attackers dribble_direction: {s['att_drib_dir']}")
        print(f"  fallback off dribble target_lane: {s['off_drib_lanes']}")
        print(f"  centralizing events/applied: {s['centralizing_events']}/{s['centralizing_applied']}")
        if s["centralizing_lane_shifts"]:
            print(f"  lane shifts: {dict(s['centralizing_lane_shifts'])}")
        print(
            f"  centralizing_chain events/applied: "
            f"{s['centralizing_chain_events']}/{s['centralizing_chain_applied']}"
        )
        if s["centralizing_chain_lane_shifts"]:
            print(f"  chain lane shifts: {dict(s['centralizing_chain_lane_shifts'])}")
        print(
            f"  chain candidates: {s['chain_candidate_total']} "
            f"applied={s['chain_candidate_applied']}"
        )
        if s["chain_candidate_skip"]:
            print(f"  chain candidate skip_reasons: {dict(s['chain_candidate_skip'])}")
        if s["chain_lane_shifts_applied"]:
            print(f"  chain applied lane shifts: {dict(s['chain_lane_shifts_applied'])}")
        print(f"  chain dribble target_lane: {dict(s['chain_dribble_target_lanes'])}")

    print("\n--- DELTA (experiment - baseline) ---")
    print(f"  kf_count: {e['kf_count'] - b['kf_count']:+d}")
    print(f"  inside_30m: {e['inside_30m'] - b['inside_30m']:+d}")
    if b["kf_median_dist"] and e["kf_median_dist"]:
        print(f"  median dist: {e['kf_median_dist'] - b['kf_median_dist']:+.2f}m")
    if b["kf_median_abs_y"] and e["kf_median_abs_y"]:
        print(f"  median abs(y): {e['kf_median_abs_y'] - b['kf_median_abs_y']:+.2f}m")


if __name__ == "__main__":
    main()
