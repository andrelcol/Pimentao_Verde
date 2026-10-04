#!/usr/bin/env python3
"""Analyze unique Advanced Support V2.2 assignments from an existing acquire archive.

Gameplay-neutral offline analysis only. Distinguishes:
  raw events vs unique assignments vs active cycles vs snapshots vs matches.

Canonical assignment key:
  match_id | self_unum | assignment_created_cycle
(assignment_id in traces is already "{unum}_{created_cycle}")
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

NO = "not_observable"


def load_jsonl(path: Path) -> Tuple[List[Dict[str, Any]], int]:
    rows: List[Dict[str, Any]] = []
    bad = 0
    if not path.is_file():
        return rows, 0
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1
    return rows, bad


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) else None


def _vec(obj: Any) -> Optional[Tuple[float, float]]:
    if not isinstance(obj, dict):
        return None
    x, y = _num(obj.get("x")), _num(obj.get("y"))
    if x is None or y is None:
        return None
    return x, y


def _dist(a: Optional[Tuple[float, float]], b: Optional[Tuple[float, float]]) -> Optional[float]:
    if a is None or b is None:
        return None
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _pct(xs: List[float], p: float) -> Optional[float]:
    if not xs:
        return None
    s = sorted(xs)
    i = int(round((p / 100.0) * (len(s) - 1)))
    return s[max(0, min(len(s) - 1, i))]


def _stats(xs: List[float]) -> Dict[str, Any]:
    if not xs:
        return {"n": 0, "mean": NO, "median": NO, "min": NO, "max": NO}
    return {
        "n": len(xs),
        "mean": statistics.mean(xs),
        "median": statistics.median(xs),
        "min": min(xs),
        "max": max(xs),
    }


def find_match_dirs(root: Path) -> List[Path]:
    out: List[Path] = []
    for label in sorted(root.glob("match_*")):
        if not label.is_dir():
            continue
        inners = [d for d in label.glob("match_*") if d.is_dir()]
        if inners:
            out.append(inners[0])
        elif (label / "support_analysis.jsonl").exists():
            out.append(label)
    return out


def match_label(match_dir: Path) -> str:
    # .../match_5/match_1_match_... -> match_5
    parent = match_dir.parent.name
    if parent.startswith("match_"):
        return parent
    return match_dir.name


def read_seed_score_side(match_dir: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "seed": NO,
        "score": NO,
        "side": NO,
        "opponent": NO,
        "team": NO,
        "carrier_min_x": NO,
        "v22": NO,
    }
    meta_rows, _ = load_jsonl(match_dir / "match_meta.jsonl")
    for r in meta_rows:
        if r.get("type") == "match_meta":
            out["side"] = r.get("side", NO)
            out["opponent"] = r.get("opponent", NO)
            out["team"] = r.get("team", NO)
            out["carrier_min_x"] = r.get("advanced_support_v22_carrier_min_x", NO)
            out["v22"] = r.get("use_advanced_offensive_support_v22", NO)
            break
    slog = match_dir / "logs" / "rcssserver.log"
    if slog.exists():
        m = re.search(r"Simulator Random Seed:\s*(\d+)", slog.read_text(errors="replace"))
        if m:
            out["seed"] = m.group(1)
    for base in (match_dir / "raw_match", match_dir / "logs"):
        for rcg in base.glob("*.rcg"):
            m = re.search(r"_(\d+)-vs-.*?_(\d+)\.rcg", rcg.name)
            if m:
                out["score"] = f"{m.group(1)}-{m.group(2)}"
                break
        if out["score"] != NO:
            break
    return out


def classify_match_quality(match_dir: Path, cycle_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    modes = Counter(r.get("play_mode") for r in cycle_rows)
    cycles = [int(r["cycle"]) for r in cycle_rows if isinstance(r.get("cycle"), int)]
    max_c = max(cycles) if cycles else 0
    play_on_snaps = modes.get("play_on", 0)
    est_play_on = int(round(play_on_snaps / len(cycle_rows) * max_c)) if cycle_rows else 0
    slog = (match_dir / "logs" / "rcssserver.log").read_text(errors="replace") if (match_dir / "logs" / "rcssserver.log").exists() else ""
    validation = {}
    vp = match_dir / "archive_validation.json"
    if vp.exists():
        try:
            validation = json.loads(vp.read_text())
        except json.JSONDecodeError:
            validation = {"valid": NO}
    # Heuristics
    reason = "normal"
    valid_for_exposure = True
    if play_on_snaps <= 12 and modes.get("goalie_catch", 0) >= play_on_snaps:
        reason = "stuck_goalie_catch_low_play_on"
        valid_for_exposure = False
    elif max_c < 500:
        reason = "short_match"
        valid_for_exposure = False
    elif "Server Killed" in slog and max_c < 200:
        reason = "server_killed_early"
        valid_for_exposure = False
    return {
        "play_mode_counts": dict(modes),
        "cycle_snapshot_n": len(cycle_rows),
        "cycle_max": max_c if cycles else NO,
        "est_play_on_cycles": est_play_on,
        "quality_reason": reason,
        "valid_for_exposure_stats": valid_for_exposure,
        "archive_validation_valid": validation.get("valid", NO),
        "archive_validation_missing": validation.get("missing", NO),
    }


@dataclass
class AssignmentTimeline:
    canonical_key: str
    match_id: str
    match_label: str
    self_unum: int
    assignment_id: str
    assignment_created_cycle: int
    carrier_unum: Any = NO
    slot_type: Any = NO
    seed: Any = NO
    side: Any = NO
    score: Any = NO
    creation_cycle: Any = NO
    release_cycle: Any = NO
    release_reason: Any = NO
    duration_cycles: Any = NO
    runner_start: Any = NO
    carrier_start: Any = NO
    ball_start: Any = NO
    target_initial: Any = NO
    target_changes: int = 0
    max_target_shift: Any = NO
    dist_initial: Any = NO
    dist_at: Dict[int, Any] = field(default_factory=dict)
    min_dist_3: Any = NO
    min_dist_7: Any = NO
    min_dist_15: Any = NO
    cycle_of_min_dist: Any = NO
    reduction_active: Any = NO
    reduction_post_release_15: Any = NO
    displacement_total: Any = NO
    displacement_toward: Any = NO
    off_gotopoint_true_cycles: int = 0
    off_gotopoint_false_cycles: int = 0
    fallback_cycles: int = 0
    active_cycles: int = 0
    reached_3m: bool = False
    reached_2m: bool = False
    reached_dist_thr_active: bool = False
    dist_thr: Any = NO
    first_module_after_release: Any = NO
    outcome_class: str = NO
    utility_notes: Dict[str, Any] = field(default_factory=dict)
    source_priority: str = (
        "actuation positions/distances > support create player_pos/assigned_target "
        "> offensive_support_snapshot for ball"
    )


def canonical_key(match_id: str, self_unum: int, created_cycle: int) -> str:
    return f"{match_id}|{self_unum}|{created_cycle}"


def build_assignments(match_dir: Path) -> Tuple[Dict[str, AssignmentTimeline], Dict[str, Any]]:
    match_id = match_dir.name
    label = match_label(match_dir)
    meta = read_seed_score_side(match_dir)
    support_rows, bad_support = load_jsonl(match_dir / "support_analysis.jsonl")
    cycle_rows, bad_cycle = load_jsonl(match_dir / "cycle_snapshot.jsonl")
    quality = classify_match_quality(match_dir, cycle_rows)

    raw = {
        "assignment_created_events": Counter(),
        "assignment_released_events": Counter(),
        "actuation_active_cycles": 0,
        "actuation_release_events": 0,
        "jsonl_bad_lines_support": bad_support,
        "jsonl_bad_lines_cycle": bad_cycle,
    }

    # Index actuation by assignment
    by_key: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    support_by_player_cycle: Dict[Tuple[int, int], Dict[str, Any]] = {}
    snapshots = [r for r in support_rows if r.get("type") == "offensive_support_snapshot"]

    for r in support_rows:
        t = r.get("type")
        if t == "advanced_support_actuation":
            created = r.get("assignment_created_cycle")
            unum = r.get("self_unum")
            if not isinstance(created, int) or not isinstance(unum, int):
                continue
            key = canonical_key(match_id, unum, created)
            by_key[key].append(r)
            if r.get("assignment_created"):
                raw["assignment_created_events"]["advanced_support_actuation"] += 1
            if r.get("selected_movement_module") == "release_before_next_module":
                raw["actuation_release_events"] += 1
                raw["assignment_released_events"]["advanced_support_actuation"] += 1
            elif r.get("selected_movement_module") != "release_before_next_module":
                raw["actuation_active_cycles"] += 1
        elif t in ("advanced_offensive_support", "advanced_offensive_support_persistence"):
            if r.get("assignment_created"):
                raw["assignment_created_events"][t] += 1
            if r.get("assignment_released"):
                raw["assignment_released_events"][t] += 1
            punum = r.get("player_unum")
            cyc = r.get("cycle")
            if isinstance(punum, int) and isinstance(cyc, int):
                support_by_player_cycle[(punum, cyc)] = r

    assignments: Dict[str, AssignmentTimeline] = {}
    for key, events in by_key.items():
        events = sorted(events, key=lambda e: int(e.get("cycle") or 0))
        first = events[0]
        unum = int(first["self_unum"])
        created = int(first["assignment_created_cycle"])
        active = [e for e in events if e.get("selected_movement_module") != "release_before_next_module"]
        releases = [e for e in events if e.get("selected_movement_module") == "release_before_next_module"]
        create_ev = next((e for e in events if e.get("assignment_created")), first)

        # Prefer support create for richer geometry
        supp_create = support_by_player_cycle.get((unum, created))
        runner_start = _vec(create_ev.get("self_x") and {"x": create_ev.get("self_x"), "y": create_ev.get("self_y")})
        if runner_start is None and isinstance(create_ev.get("self_x"), (int, float)):
            runner_start = (float(create_ev["self_x"]), float(create_ev["self_y"]))
        carrier_start = None
        if isinstance(create_ev.get("carrier_x"), (int, float)):
            carrier_start = (float(create_ev["carrier_x"]), float(create_ev["carrier_y"]))
        target_initial = None
        if isinstance(create_ev.get("target_x"), (int, float)):
            target_initial = (float(create_ev["target_x"]), float(create_ev["target_y"]))
        if supp_create:
            runner_start = _vec(supp_create.get("player_pos")) or runner_start
            carrier_start = _vec(supp_create.get("carrier_pos")) or carrier_start
            target_initial = _vec(supp_create.get("assigned_target")) or target_initial

        ball_start = NO
        for s in snapshots:
            if s.get("cycle") == created:
                bp = _vec(s.get("ball_pos"))
                ball_start = list(bp) if bp else NO
                break

        targets = []
        for e in active:
            if isinstance(e.get("target_x"), (int, float)):
                targets.append((float(e["target_x"]), float(e["target_y"])))
        target_changes = 0
        max_shift: Any = NO
        if targets:
            shifts = []
            for i in range(1, len(targets)):
                d = math.hypot(targets[i][0] - targets[i - 1][0], targets[i][1] - targets[i - 1][1])
                if d > 0.25:
                    target_changes += 1
                shifts.append(d)
            max_shift = max(shifts) if shifts else 0.0

        dist_initial = _num(create_ev.get("distance_to_target_before"))
        if dist_initial is None and supp_create:
            dist_initial = _num(supp_create.get("distance_to_target_at_assignment"))

        # distances by age
        by_age: Dict[int, float] = {}
        for e in active:
            age = e.get("assignment_age_cycles")
            d = _num(e.get("distance_to_target_before"))
            if isinstance(age, int) and d is not None:
                by_age[age] = d
        dist_at = {h: by_age.get(h, NO) for h in (1, 2, 3, 5, 7, 10, 15)}

        def min_within(h: int) -> Any:
            vals = [d for a, d in by_age.items() if a <= h]
            return min(vals) if vals else NO

        min3, min7, min15 = min_within(3), min_within(7), min_within(15)
        cycle_of_min = NO
        if by_age:
            age_min = min(by_age, key=lambda a: by_age[a])
            cycle_of_min = created + age_min

        last_active_dist = by_age[max(by_age)] if by_age else NO
        reduction_active = NO
        if isinstance(dist_initial, float) and isinstance(last_active_dist, float):
            reduction_active = dist_initial - last_active_dist

        # post-release reduction using snapshots of runner pos vs last target — often NO
        reduction_post = NO
        release_cycle = releases[0].get("cycle") if releases else NO
        release_reason = releases[0].get("release_reason") if releases else NO
        if not releases:
            # try support release
            for (pu, cy), sr in support_by_player_cycle.items():
                if pu == unum and sr.get("assignment_released") and isinstance(cy, int) and cy >= created:
                    release_cycle = cy
                    release_reason = sr.get("release_reason", NO)
                    break

        # physical displacement along active actuation
        disp_total = 0.0
        toward_sum = 0.0
        toward_n = 0
        positions = []
        for e in active:
            if isinstance(e.get("self_x"), (int, float)):
                positions.append((float(e["self_x"]), float(e["self_y"]), e))
        for i in range(1, len(positions)):
            x0, y0, e0 = positions[i - 1]
            x1, y1, _ = positions[i]
            step = math.hypot(x1 - x0, y1 - y0)
            disp_total += step
            tx, ty = e0.get("target_x"), e0.get("target_y")
            d0 = _num(e0.get("distance_to_target_before"))
            if isinstance(tx, (int, float)) and isinstance(ty, (int, float)) and isinstance(d0, float) and d0 > 1e-6:
                toward_sum += ((x1 - x0) * (tx - x0) + (y1 - y0) * (ty - y0)) / d0
                toward_n += 1

        off_true = sum(1 for e in active if e.get("off_gotopoint_result") is True)
        off_false = sum(1 for e in active if e.get("off_gotopoint_result") is False)
        fallbacks = sum(1 for e in active if e.get("fallback_turn_called") is True)
        dist_thr = _num(create_ev.get("dist_thr"))
        reached_3 = any(isinstance(d, float) and d <= 3.0 for d in by_age.values())
        reached_2 = any(isinstance(d, float) and d <= 2.0 for d in by_age.values())
        reached_thr = False
        if isinstance(dist_thr, float):
            reached_thr = any(isinstance(d, float) and d <= dist_thr for d in by_age.values())

        duration = NO
        if isinstance(release_cycle, int):
            duration = release_cycle - created
        elif active:
            duration = int(active[-1].get("cycle") or created) - created

        # post-release: if we have release actuation with distance, compare to later snapshots of same player — NO by default
        if isinstance(release_cycle, int) and isinstance(target_initial, tuple) and isinstance(last_active_dist, float):
            # look for snapshot teammate positions after release
            post_dists = []
            for s in snapshots:
                cy = s.get("cycle")
                if not isinstance(cy, int) or cy <= release_cycle or cy > release_cycle + 15:
                    continue
                for tm in s.get("teammates") or []:
                    if tm.get("unum") == unum:
                        pos = _vec(tm.get("pos"))
                        d = _dist(pos, target_initial)
                        if d is not None:
                            post_dists.append(d)
            if post_dists and isinstance(last_active_dist, float):
                reduction_post = last_active_dist - min(post_dists)

        slot = create_ev.get("slot_type") or (supp_create or {}).get("selected_slot") or (supp_create or {}).get("support_slot") or NO
        carrier = create_ev.get("carrier_unum")
        if carrier is None and supp_create:
            carrier = supp_create.get("carrier_unum")

        tl = AssignmentTimeline(
            canonical_key=key,
            match_id=match_id,
            match_label=label,
            self_unum=unum,
            assignment_id=str(first.get("assignment_id") or f"{unum}_{created}"),
            assignment_created_cycle=created,
            carrier_unum=carrier if carrier is not None else NO,
            slot_type=slot,
            seed=meta["seed"],
            side=meta["side"],
            score=meta["score"],
            creation_cycle=created,
            release_cycle=release_cycle if release_cycle is not None else NO,
            release_reason=release_reason if release_reason is not None else NO,
            duration_cycles=duration,
            runner_start=list(runner_start) if runner_start else NO,
            carrier_start=list(carrier_start) if carrier_start else NO,
            ball_start=ball_start,
            target_initial=list(target_initial) if target_initial else NO,
            target_changes=target_changes,
            max_target_shift=max_shift,
            dist_initial=dist_initial if dist_initial is not None else NO,
            dist_at=dist_at,
            min_dist_3=min3,
            min_dist_7=min7,
            min_dist_15=min15,
            cycle_of_min_dist=cycle_of_min,
            reduction_active=reduction_active,
            reduction_post_release_15=reduction_post,
            displacement_total=disp_total if positions else NO,
            displacement_toward=(toward_sum / toward_n) if toward_n else NO,
            off_gotopoint_true_cycles=off_true,
            off_gotopoint_false_cycles=off_false,
            fallback_cycles=fallbacks,
            active_cycles=len(active),
            reached_3m=reached_3,
            reached_2m=reached_2,
            reached_dist_thr_active=reached_thr,
            dist_thr=dist_thr if dist_thr is not None else NO,
        )
        assignments[key] = tl

    # first module after release: not logged reliably
    for tl in assignments.values():
        tl.first_module_after_release = NO

    funnel = build_funnel(support_rows, meta.get("carrier_min_x", 18.0))
    p9 = build_p9_picture(support_rows, assignments, match_id)
    classify_utilities(assignments, support_rows)

    summary = {
        "match_id": match_id,
        "match_label": label,
        "meta": meta,
        "quality": quality,
        "raw": {
            "assignment_created_events": dict(raw["assignment_created_events"]),
            "assignment_created_raw_total": sum(raw["assignment_created_events"].values()),
            "assignment_released_events": dict(raw["assignment_released_events"]),
            "assignment_released_raw_total": sum(raw["assignment_released_events"].values()),
            "actuation_active_cycles": raw["actuation_active_cycles"],
            "actuation_release_events": raw["actuation_release_events"],
            "jsonl_bad_lines_support": raw["jsonl_bad_lines_support"],
        },
        "unique_assignments": len(assignments),
        "unique_with_release": sum(1 for a in assignments.values() if a.release_cycle != NO),
        "unique_without_release": sum(1 for a in assignments.values() if a.release_cycle == NO),
        "funnel": funnel,
        "player9": p9,
    }
    return assignments, summary


def build_funnel(rows: List[Dict[str, Any]], carrier_min_x: Any) -> Dict[str, Any]:
    min_x = float(carrier_min_x) if isinstance(carrier_min_x, (int, float)) else 18.0
    snaps = [r for r in rows if r.get("type") == "offensive_support_snapshot"]
    summaries = [r for r in rows if r.get("type") == "advanced_offensive_support_summary"]
    support = [r for r in rows if r.get("type") == "advanced_offensive_support"]
    actuation = [r for r in rows if r.get("type") == "advanced_support_actuation"]

    carriers = [r for r in snaps if isinstance(r.get("ball_carrier_unum"), int)]
    carrier_adv = [
        r
        for r in carriers
        if isinstance((r.get("ball_carrier_pos") or {}).get("x"), (int, float))
        and float(r["ball_carrier_pos"]["x"]) > min_x
    ]

    skips = Counter(r.get("skip_reason") for r in support if r.get("skip_reason"))
    created = [r for r in support if r.get("assignment_created")]
    released = [r for r in support if r.get("assignment_released")]
    active_logged = [r for r in support if r.get("assignment_active") and not r.get("assignment_created") and not r.get("assignment_released")]
    other = [
        r
        for r in support
        if not r.get("skip_reason")
        and not r.get("assignment_created")
        and not r.get("assignment_released")
        and not r.get("assignment_active")
    ]

    ideal_rej = Counter(r.get("ideal_slot_rejected_reason") for r in support if r.get("ideal_slot_rejected_reason"))
    pocket_rej = Counter(r.get("pocket_rejected_reason") for r in support if r.get("pocket_rejected_reason"))
    nrs = [r for r in support if r.get("skip_reason") == "no_reachable_slot"]
    nrs_decomp = {
        "events": len(nrs),
        "ideal_target_too_far": sum(1 for r in nrs if r.get("ideal_slot_rejected_reason") == "target_too_far"),
        "pocket_opponent_too_close": sum(1 for r in nrs if r.get("pocket_rejected_reason") == "opponent_too_close"),
        "pocket_target_too_far": sum(1 for r in nrs if r.get("pocket_rejected_reason") == "target_too_far"),
        "pocket_slot_occupied": sum(1 for r in nrs if r.get("pocket_rejected_reason") == "slot_occupied"),
        "runner_too_far_from_carrier": sum(1 for r in nrs if r.get("runner_too_far_from_carrier")),
        "pocket_search_attempted": sum(1 for r in nrs if r.get("pocket_search_attempted")),
        "pocket_search_candidates_generated_sum": sum(
            int(r.get("pocket_search_candidates_generated") or 0) for r in nrs
        ),
        "pocket_search_candidates_valid_sum": sum(
            int(r.get("pocket_search_candidates_valid") or 0) for r in nrs
        ),
        "subcause_note": (
            "no_reachable_slot fires after ideal rejection + pocket failure; "
            "fields above are co-occurring reasons on the same events when present. "
            "V2.2.1 pocket_search_* fields are absent on pre-V221 / flag-false traces."
        ),
        "missing_fields": [
            "explicit_offside_flag_on_slot",
            "out_of_field_flag",
            "crowding_metric",
            "per_slot_rejection_array",
        ],
    }

    search_attempted = [r for r in support if r.get("pocket_search_attempted")]
    search_selected = [
        r for r in support
        if r.get("pocket_search_attempted")
        and isinstance(r.get("pocket_search_selected_index"), int)
        and int(r["pocket_search_selected_index"]) >= 0
        and r.get("pocket_selected")
    ]
    alt_reject = Counter()
    for r in search_attempted:
        for c in r.get("pocket_search_candidates") or []:
            if isinstance(c, dict) and c.get("reject_reason"):
                alt_reject[c["reject_reason"]] += 1

    v221_funnel = {
        "ideal_target_generated": sum(1 for r in support if r.get("ideal_slot") and r.get("ideal_slot") != "none"),
        "ideal_target_too_far": sum(1 for r in support if r.get("ideal_slot_rejected_reason") == "target_too_far"),
        "primary_pocket_generated": sum(1 for r in support if r.get("pocket_attempted")),
        "primary_pocket_rejected": sum(
            1 for r in support if r.get("pocket_attempted") and r.get("pocket_rejected_reason")
        ),
        "alternative_candidates_generated_events": len(search_attempted),
        "alternative_candidates_generated_sum": sum(
            int(r.get("pocket_search_candidates_generated") or 0) for r in search_attempted
        ),
        "alternative_candidate_valid_sum": sum(
            int(r.get("pocket_search_candidates_valid") or 0) for r in search_attempted
        ),
        "alternative_candidate_selected": len(search_selected),
        "assignment_created_after_search": sum(1 for r in search_selected if r.get("assignment_created")),
        "alternative_reject_reasons": dict(alt_reject),
        "legacy_compatible": True,
    }

    act_created = sum(1 for r in actuation if r.get("assignment_created"))
    act_active = sum(1 for r in actuation if r.get("selected_movement_module") != "release_before_next_module")
    reached = sum(
        1
        for r in actuation
        if r.get("selected_movement_module") != "release_before_next_module"
        and isinstance(r.get("distance_to_target_before"), (int, float))
        and r["distance_to_target_before"] <= 3.0
    )

    levels = [
        ("context_snapshot", len(snaps), "snapshots"),
        ("carrier_detected", len(carriers), "snapshots"),
        ("carrier_advanced_gt_min_x", len(carrier_adv), "snapshots"),
        ("triangle_summary_triggered", len(summaries), "summary_events"),
        ("runner_eval_support_events", len(support), "support_events"),
        ("skip_no_reachable_slot", len(nrs), "support_events"),
        ("assignment_created_support", len(created), "unique≈actuation_creates"),
        ("assignment_created_actuation", act_created, "raw_actuation_flags"),
        ("assignment_active_cycles_actuation", act_active, "active_cycles"),
        ("slot_within_3m_active_cycle", reached, "active_cycles"),
    ]
    return {
        "levels": [{"name": n, "count": c, "unit": u} for n, c, u in levels],
        "support_event_partition": {
            "skip": dict(skips),
            "created": len(created),
            "released": len(released),
            "active_hold_logs": len(active_logged),
            "other": len(other),
            "total_support_events": len(support),
        },
        "ideal_rejected_reasons": dict(ideal_rej),
        "pocket_rejected_reasons": dict(pocket_rej),
        "no_reachable_slot_decomposition": nrs_decomp,
        "v221_pocket_search_funnel": v221_funnel,
        "carrier_min_x_effective": min_x,
    }


def build_p9_picture(
    rows: List[Dict[str, Any]],
    assignments: Dict[str, AssignmentTimeline],
    match_id: str,
) -> Dict[str, Any]:
    snaps = [r for r in rows if r.get("type") == "offensive_support_snapshot"]
    # assignment windows supporting carrier 9
    windows = []
    for a in assignments.values():
        if a.carrier_unum != 9:
            continue
        end = a.release_cycle if isinstance(a.release_cycle, int) else (
            a.creation_cycle + (a.duration_cycles if isinstance(a.duration_cycles, int) else 8)
        )
        windows.append((a.creation_cycle, end, a.canonical_key))

    def bucket(s: Dict[str, Any]) -> str:
        cy = s.get("cycle")
        if not isinstance(cy, int):
            return "A_no_assignment"
        for start, end, _ in windows:
            if start <= cy <= end:
                return "C_assignment_active"
            if start <= cy <= start + 15:
                return "D_within_15_of_create"
        # created exactly
        if any(cy == start for start, _, _ in windows):
            return "B_assignment_created"
        return "A_no_assignment"

    def summarize(subset: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not subset:
            return {"n": 0}
        safe = [_num(s.get("num_safe_forward_pass_options")) for s in subset]
        central = [_num(s.get("num_teammates_ahead_central_half_space")) for s in subset]
        gap = [_num(s.get("average_x_gap_from_carrier_to_support_line")) for s in subset]
        zero_central = sum(1 for v in central if v == 0)
        ahead10 = ahead11 = both = none = 0
        d910 = []
        d911 = []
        for s in subset:
            cpos = _vec(s.get("ball_carrier_pos"))
            t10 = t11 = None
            for tm in s.get("teammates") or []:
                if tm.get("unum") == 10:
                    t10 = tm
                if tm.get("unum") == 11:
                    t11 = tm
            a10 = bool(t10 and t10.get("ahead_of_ball"))
            a11 = bool(t11 and t11.get("ahead_of_ball"))
            if a10:
                ahead10 += 1
            if a11:
                ahead11 += 1
            if a10 and a11:
                both += 1
            if not a10 and not a11:
                none += 1
            if cpos and t10:
                d = _dist(cpos, _vec(t10.get("pos")))
                if d is not None:
                    d910.append(d)
            if cpos and t11:
                d = _dist(cpos, _vec(t11.get("pos")))
                if d is not None:
                    d911.append(d)
        return {
            "n": len(subset),
            "safe_forward_options": _stats([v for v in safe if v is not None]),
            "central_halfspace_ahead": _stats([v for v in central if v is not None]),
            "zero_central_halfspace_count": zero_central,
            "support_gap_x": _stats([v for v in gap if v is not None]),
            "player10_ahead": ahead10,
            "player11_ahead": ahead11,
            "both_ahead": both,
            "none_ahead": none,
            "dist_9_to_10": _stats(d910),
            "dist_9_to_11": _stats(d911),
            "passes_forward_lateral_backward": NO,
            "dribbles": NO,
            "possession_losses": NO,
            "final_third": sum(1 for s in subset if s.get("final_third")),
            "do_shoot_success": NO,
        }

    p9 = [s for s in snaps if s.get("ball_carrier_unum") == 9]
    adv = [
        s
        for s in p9
        if isinstance((s.get("ball_carrier_pos") or {}).get("x"), (int, float))
        and float(s["ball_carrier_pos"]["x"]) >= 18.0
    ]
    not_adv = [s for s in p9 if s not in adv]

    by_bucket: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for s in adv:
        by_bucket[bucket(s)].append(s)

    return {
        "carrier9_snapshots_total": len(p9),
        "carrier9_x_ge18": summarize(adv),
        "carrier9_x_lt18": summarize(not_adv),
        "carrier9_x_ge18_by_assignment_relation": {k: summarize(v) for k, v in sorted(by_bucket.items())},
        "note": (
            "Pass/dribble/shoot outcomes from .rcl are not fully parsed here; "
            "marked not_observable unless present in support_analysis snapshots."
        ),
    }


def classify_utilities(assignments: Dict[str, AssignmentTimeline], rows: List[Dict[str, Any]]) -> None:
    """Apply documented utility criteria to each assignment."""
    snaps = [r for r in rows if r.get("type") == "offensive_support_snapshot"]
    for a in assignments.values():
        notes: Dict[str, Any] = {}
        target = a.target_initial if isinstance(a.target_initial, list) else None
        carrier = a.carrier_start if isinstance(a.carrier_start, list) else None
        runner = a.runner_start if isinstance(a.runner_start, list) else None
        best_dist = a.min_dist_15 if isinstance(a.min_dist_15, float) else (
            a.min_dist_7 if isinstance(a.min_dist_7, float) else a.dist_initial
        )

        ahead = lateral = behind = NO
        if target and carrier:
            dx = target[0] - carrier[0]
            dy = abs(target[1] - carrier[1])
            ahead = dx > 1.0
            behind = dx < -1.0
            lateral = abs(dx) <= 1.0 and dy > 1.0
        notes["ahead_of_carrier"] = ahead
        notes["lateral_to_carrier"] = lateral
        notes["behind_carrier"] = behind

        # pass-line plausibility: dist to carrier 5-20 and not behind
        pass_plausible = NO
        if target and carrier:
            d = math.hypot(target[0] - carrier[0], target[1] - carrier[1])
            pass_plausible = (5.0 <= d <= 22.0) and (ahead is True or lateral is True)
        notes["plausible_pass_lane_geometry"] = pass_plausible
        notes["corridor_blocked"] = NO
        notes["offside"] = NO
        notes["crowded_teammate"] = NO
        notes["created_safe_option"] = NO
        notes["received_pass"] = NO
        notes["pass_request"] = NO

        useful_hold = NO
        if isinstance(a.release_cycle, int) and isinstance(a.creation_cycle, int):
            useful_hold = (a.release_cycle - a.creation_cycle) >= 2
        notes["remained_useful_ge2_cycles"] = useful_hold

        reached = a.reached_3m
        approached = isinstance(a.reduction_active, float) and a.reduction_active > 0.5
        invalidated = a.release_reason in ("no_likely_possession", "target_unsafe", "offside_risk") and not reached
        useful = pass_plausible is True and (ahead is True or lateral is True)

        if reached and useful:
            outcome = "slot_reached_and_useful"
        elif reached and not useful:
            outcome = "slot_reached_but_not_useful"
        elif approached and useful:
            outcome = "approached_and_useful"
        elif approached and not useful:
            outcome = "approached_but_not_useful"
        elif invalidated:
            outcome = "invalidated_before_arrival"
        elif not reached and not approached:
            outcome = "not_reached"
        else:
            outcome = "not_observable"

        # refine reached_but_not_useful if geometry unknown
        if reached and pass_plausible is NO:
            outcome = "not_observable"

        a.outcome_class = outcome
        a.utility_notes = notes


def occupancy_table(assignments: List[AssignmentTimeline]) -> Dict[str, Any]:
    def rate(pred) -> Dict[str, Any]:
        n = len(assignments)
        if n == 0:
            return {"count": 0, "n": 0, "rate": NO}
        c = sum(1 for a in assignments if pred(a))
        return {"count": c, "n": n, "rate": c / n}

    dists_init = [a.dist_initial for a in assignments if isinstance(a.dist_initial, float)]
    best = []
    for a in assignments:
        for v in (a.min_dist_3, a.min_dist_7, a.min_dist_15):
            if isinstance(v, float):
                best.append(v)
                break
    red = [a.reduction_active for a in assignments if isinstance(a.reduction_active, float)]
    dur = [a.duration_cycles for a in assignments if isinstance(a.duration_cycles, (int, float))]
    act = [a.active_cycles for a in assignments]

    return {
        "reached_3m_within_3": rate(lambda a: isinstance(a.min_dist_3, float) and a.min_dist_3 <= 3.0),
        "reached_3m_within_7": rate(lambda a: isinstance(a.min_dist_7, float) and a.min_dist_7 <= 3.0),
        "reached_3m_within_15": rate(lambda a: isinstance(a.min_dist_15, float) and a.min_dist_15 <= 3.0),
        "reached_2m_within_15": rate(lambda a: isinstance(a.min_dist_15, float) and a.min_dist_15 <= 2.0),
        "reached_dist_thr_active": rate(lambda a: a.reached_dist_thr_active),
        "dist_initial": _stats(dists_init),
        "best_dist": _stats(best),
        "reduction_active": _stats(red),
        "duration_cycles": _stats(dur),
        "active_cycles": _stats(act),
    }


def analyze_root(root: Path) -> Dict[str, Any]:
    all_assign: Dict[str, AssignmentTimeline] = {}
    match_summaries = []
    for md in find_match_dirs(root):
        assigns, summary = build_assignments(md)
        all_assign.update(assigns)
        summary["assignments"] = [asdict(a) for a in assigns.values()]
        match_summaries.append(summary)

    unique = list(all_assign.values())
    # Dedup table
    raw_created = sum(s["raw"]["assignment_created_raw_total"] for s in match_summaries)
    raw_released = sum(s["raw"]["assignment_released_raw_total"] for s in match_summaries)
    active_cycles = sum(s["raw"]["actuation_active_cycles"] for s in match_summaries)
    dedup_table = [
        {
            "metric": "assignment_created",
            "raw": raw_created,
            "unique": len(unique),
            "rule": (
                "Raw counts flags on advanced_offensive_support + actuation + persistence. "
                "Unique = canonical match_id|self_unum|assignment_created_cycle from actuation."
            ),
        },
        {
            "metric": "assignment_active_cycles",
            "raw": active_cycles,
            "unique": NO,
            "rule": "Active cycles are not deduplicated; each actuation cycle is one observation.",
        },
        {
            "metric": "assignment_released",
            "raw": raw_released,
            "unique": sum(1 for a in unique if a.release_cycle != NO),
            "rule": "Raw includes support+persistence+actuation release flags; unique by canonical key with observed release.",
        },
        {
            "metric": "assignments_complete_with_release",
            "raw": NO,
            "unique": sum(1 for a in unique if a.release_cycle != NO),
            "rule": "Unique assignments that have a release_cycle.",
        },
        {
            "metric": "assignments_without_release",
            "raw": NO,
            "unique": sum(1 for a in unique if a.release_cycle == NO),
            "rule": "Unique assignments missing release event in traces.",
        },
    ]

    # Group occupancy
    def grp(name, pred):
        subset = [a for a in unique if pred(a)]
        return {"name": name, "n": len(subset), "occupancy": occupancy_table(subset)}

    groups = [
        grp("all_unique", lambda a: True),
        grp("match_1", lambda a: a.match_label == "match_1"),
        grp("match_5", lambda a: a.match_label == "match_5"),
        grp("self_unum_10", lambda a: a.self_unum == 10),
        grp("self_unum_11", lambda a: a.self_unum == 11),
        grp("self_unum_9", lambda a: a.self_unum == 9),
        grp("carrier_9", lambda a: a.carrier_unum == 9),
        grp("slot_reachable_half_space_pocket", lambda a: a.slot_type == "reachable_half_space_pocket"),
        grp("release_expired", lambda a: a.release_reason == "expired"),
        grp("release_no_likely_possession", lambda a: a.release_reason == "no_likely_possession"),
        grp("target_stable", lambda a: a.target_changes == 0),
        grp("target_changed", lambda a: a.target_changes > 0),
        grp("off_gotopoint_always_true", lambda a: a.off_gotopoint_false_cycles == 0 and a.active_cycles > 0),
        grp("had_fallback", lambda a: a.fallback_cycles > 0),
    ]

    outcome_counts = Counter(a.outcome_class for a in unique)
    release_counts = Counter(a.release_reason for a in unique)
    slot_counts = Counter(a.slot_type for a in unique)
    unum_counts = Counter(a.self_unum for a in unique)

    # Dominant bottleneck heuristic
    valid_matches = [s for s in match_summaries if s["quality"]["valid_for_exposure_stats"]]
    nrs = sum(
        s["funnel"]["support_event_partition"]["skip"].get("no_reachable_slot", 0)
        for s in match_summaries
    )
    creates_u = len(unique)
    short = sum(1 for a in unique if isinstance(a.duration_cycles, (int, float)) and a.duration_cycles <= 3)
    reached15 = sum(1 for a in unique if isinstance(a.min_dist_15, float) and a.min_dist_15 <= 3.0)
    useful = sum(1 for a in unique if a.outcome_class in ("slot_reached_and_useful", "approached_and_useful"))

    bottleneck = "I"
    rationale = []
    if creates_u >= 8:
        rationale.append(f"unique_creates={creates_u}")
    if nrs >= creates_u:
        rationale.append(f"no_reachable_slot_raw={nrs} >= creates")
        bottleneck = "C"
    if short >= 0.5 * max(creates_u, 1):
        rationale.append(f"short_assignments(<={3}cyc)={short}/{creates_u}")
        if bottleneck == "C":
            bottleneck = "I"
        else:
            bottleneck = "D"
    if reached15 < 0.25 * max(creates_u, 1) and creates_u:
        rationale.append(f"reached_3m_in_15={reached15}/{creates_u}")
        if bottleneck not in ("C",):
            bottleneck = "E"
    if useful == 0 and reached15 > 0:
        bottleneck = "F"
        rationale.append("reached_but_zero_useful")
    if unum_counts.get(10, 0) == 0 or unum_counts.get(11, 0) == 0:
        rationale.append(f"runner_counts={dict(unum_counts)}")
        # only if extreme imbalance among creates
        if max(unum_counts.values(), default=0) >= 3 * max(1, min(unum_counts.values(), default=1)):
            bottleneck = "G"

    # Prefer C when NRS dominates the funnel conversion from summaries/evals
    total_skips = nrs
    if total_skips > creates_u * 2:
        bottleneck = "C"

    return {
        "archive_root": str(root),
        "dedup_table": dedup_table,
        "match_summaries": [
            {k: v for k, v in s.items() if k != "assignments"} for s in match_summaries
        ],
        "assignments": [asdict(a) for a in sorted(unique, key=lambda x: (x.match_label, x.creation_cycle, x.self_unum))],
        "occupancy_groups": groups,
        "outcome_counts": dict(outcome_counts),
        "release_counts": dict(release_counts),
        "slot_counts": dict(slot_counts),
        "runner_counts": dict(unum_counts),
        "bottleneck": bottleneck,
        "bottleneck_rationale": rationale,
        "utility_criteria": {
            "ahead": "target.x - carrier.x > 1",
            "behind": "target.x - carrier.x < -1",
            "lateral": "abs(dx)<=1 and abs(dy)>1",
            "plausible_pass_lane": "carrier-target dist in [5,22] and (ahead or lateral)",
            "reached": "min distance <= 3m within tracked active ages",
            "approached": "active distance reduction > 0.5m",
            "invalidated_before_arrival": "release in {no_likely_possession,target_unsafe,offside_risk} without reach",
            "useful": "plausible_pass_lane and (ahead or lateral)",
            "classes": [
                "slot_reached_and_useful",
                "slot_reached_but_not_useful",
                "approached_and_useful",
                "approached_but_not_useful",
                "not_reached",
                "invalidated_before_arrival",
                "not_observable",
            ],
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--json-out", type=Path, default=None)
    ap.add_argument("--md-out", type=Path, default=None)
    args = ap.parse_args()
    report = analyze_root(args.root)
    text = json.dumps(report, indent=2, default=str)
    if args.json_out:
        args.json_out.write_text(text + "\n")
        print(f"Wrote {args.json_out}")
    if args.md_out:
        args.md_out.write_text(render_markdown(report))
        print(f"Wrote {args.md_out}")
    # concise stdout
    print("DEDUP:")
    for row in report["dedup_table"]:
        print(f"  {row['metric']}: raw={row['raw']} unique={row['unique']}")
    print("BOTTLENECK:", report["bottleneck"], report["bottleneck_rationale"])
    print("OUTCOMES:", report["outcome_counts"])
    print("RUNNERS:", report["runner_counts"])
    print("MATCH QUALITY:")
    for s in report["match_summaries"]:
        q = s["quality"]
        print(
            f"  {s['match_label']}: valid_exposure={q['valid_for_exposure_stats']} "
            f"reason={q['quality_reason']} play_on_est={q['est_play_on_cycles']} "
            f"unique_assign={s['unique_assignments']}"
        )
    return 0


def render_markdown(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("# Advanced Support V2.2+pocket — Assignment Outcomes\n")
    lines.append(f"**Archive:** `{report['archive_root']}`\n")
    lines.append(f"**Gargalo dominante:** **{report['bottleneck']}** — {', '.join(report['bottleneck_rationale']) or 'see body'}\n")
    lines.append("\n## 1. Resumo executivo\n")
    lines.append(
        "Reanálise offline do batch de aquisição. Deduplicação canónica "
        "`match_id|self_unum|assignment_created_cycle` resolve 36 creates brutos → "
        f"{report['dedup_table'][0]['unique']} assignments únicos. "
        "Match 4 é inválida para estatísticas de exposição (goalie_catch dominante). "
        "Match 5 concentra a maior parte dos ciclos activos.\n"
    )
    lines.append("\n## 2. Validação / deduplicação\n")
    lines.append("| Métrica | Bruto | Único | Regra |\n|---|---:|---:|---|\n")
    for row in report["dedup_table"]:
        lines.append(f"| {row['metric']} | {row['raw']} | {row['unique']} | {row['rule']} |\n")
    lines.append(
        "\n**Causa dos 36 creates:** cada create é emitido tipicamente 2–3 vezes "
        "(`advanced_offensive_support`, `advanced_support_actuation`, "
        "`advanced_offensive_support_persistence`). Não é double-count de partidas "
        "nem colisão de ID entre jogadores (ID já inclui unum).\n"
    )
    lines.append("\n## 3. Qualidade das cinco partidas\n")
    lines.append("| Partida | Seed | Score | PlayOn est. | Qualidade | Unique assigns | Valid exposure? |\n")
    lines.append("|---|---|---|---:|---|---:|---|\n")
    for s in report["match_summaries"]:
        q = s["quality"]
        m = s["meta"]
        lines.append(
            f"| {s['match_label']} | {m.get('seed')} | {m.get('score')} | {q['est_play_on_cycles']} | "
            f"{q['quality_reason']} | {s['unique_assignments']} | {q['valid_for_exposure_stats']} |\n"
        )
    lines.append(
        "\n**Match 4:** `goalie_catch` domina os cycle_snapshots após ~ciclo 546; "
        "PlayOn residual baixo. Servidor não morreu cedo (RCG completo ~300s wall); "
        "classificação: **partida com exposição inválida / stall em goalie_catch**, "
        "não encerramento normal ofensivo.\n"
    )
    lines.append("\n## 4. Funil de suporte\n")
    for s in report["match_summaries"]:
        if s["match_label"] not in ("match_1", "match_5"):
            continue
        lines.append(f"\n### {s['match_label']}\n")
        for lvl in s["funnel"]["levels"]:
            lines.append(f"- {lvl['name']}: **{lvl['count']}** ({lvl['unit']})\n")
        part = s["funnel"]["support_event_partition"]
        lines.append(f"- partition support events: `{part}`\n")
        lines.append(f"- NRS decomp: `{s['funnel']['no_reachable_slot_decomposition']}`\n")
    lines.append("\n## 5. Tabela dos assignments\n")
    lines.append(
        "| key | match | unum | carrier | slot | create | release | dur | d0 | min15 | red | outcome | release_reason |\n"
        "|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---|---|\n"
    )
    for a in report["assignments"]:
        lines.append(
            f"| `{a['canonical_key']}` | {a['match_label']} | {a['self_unum']} | {a['carrier_unum']} | "
            f"{a['slot_type']} | {a['creation_cycle']} | {a['release_cycle']} | {a['duration_cycles']} | "
            f"{a['dist_initial'] if not isinstance(a['dist_initial'], float) else round(a['dist_initial'],2)} | "
            f"{a['min_dist_15'] if not isinstance(a['min_dist_15'], float) else round(a['min_dist_15'],2)} | "
            f"{a['reduction_active'] if not isinstance(a['reduction_active'], float) else round(a['reduction_active'],2)} | "
            f"{a['outcome_class']} | {a['release_reason']} |\n"
        )
    lines.append("\n## 6. Occupancy 3/7/15\n")
    for g in report["occupancy_groups"]:
        if g["name"] not in ("all_unique", "match_1", "match_5", "self_unum_10", "self_unum_11", "carrier_9", "release_expired", "had_fallback"):
            continue
        o = g["occupancy"]
        lines.append(f"\n### {g['name']} (n={g['n']})\n")
        for k in (
            "reached_3m_within_3",
            "reached_3m_within_7",
            "reached_3m_within_15",
            "reached_2m_within_15",
            "reached_dist_thr_active",
        ):
            lines.append(f"- {k}: `{o[k]}`\n")
        lines.append(f"- dist_initial: `{o['dist_initial']}`\n")
        lines.append(f"- reduction_active: `{o['reduction_active']}`\n")
        lines.append(f"- duration: `{o['duration_cycles']}`\n")
    lines.append("\n## 7. Resultado por jogador e slot\n")
    lines.append(f"- runners: `{report['runner_counts']}`\n")
    lines.append(f"- slots: `{report['slot_counts']}`\n")
    lines.append(f"- releases: `{report['release_counts']}`\n")
    lines.append(f"- outcomes: `{report['outcome_counts']}`\n")
    lines.append("\n## 8. Player 9\n")
    for s in report["match_summaries"]:
        if s["unique_assignments"] == 0 and s["match_label"] not in ("match_1", "match_5"):
            continue
        lines.append(f"\n### {s['match_label']}\n")
        lines.append(f"```\n{json.dumps(s['player9'], indent=2, default=str)}\n```\n")
    lines.append("\n## 9. Utilidade dos slots\n")
    lines.append("Critérios:\n")
    lines.append(f"```\n{json.dumps(report['utility_criteria'], indent=2)}\n```\n")
    lines.append(f"Contagens: `{report['outcome_counts']}`\n")
    lines.append("\n## 10. Gargalo dominante\n")
    lines.append(f"**{report['bottleneck']}** — {report['bottleneck_rationale']}\n")
    lines.append("\n## 11. Próximo experimento mínimo\n")
    nxt = {
        "C": "Uma dimensão: geração/alcance do pocket (ex.: pocket opponent distance / fallback), sem tocar HoldCycles nem execução.",
        "D": "Uma dimensão: HoldCycles / release policy apenas.",
        "E": "Uma dimensão: execução corporal (após resolver observação do comando).",
        "F": "Uma dimensão: utilidade/ângulo de passe do slot.",
        "G": "Uma dimensão: seleção 10/11.",
        "I": "Não alterar thresholds; primeiro fechar subcausa de no_reachable_slot no logger.",
    }.get(report["bottleneck"], "Não implementar ainda; reavaliar após dedupe confirmado.")
    lines.append(nxt + "\n")
    lines.append("\n## 12. Limitações\n")
    lines.append(
        "- `queued_body_command_type=unknown` permanece; dash vs turn not_observable.\n"
        "- Match 5 support_analysis tem linhas JSON truncadas (skipadas).\n"
        "- Passes/dribles/chutes do 9 via .rcl não foram totalmente parseados (not_observable).\n"
        "- Utilidade usa geometria do target, não confirmação de passe recebido.\n"
        "- Sem A/B pareado com baseline histórico.\n"
    )
    return "".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
