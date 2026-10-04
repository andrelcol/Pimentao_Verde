#!/usr/bin/env python3
"""
P9U11SlotGeometryV1ReachStabilityAudit — offline diagnosis of pocket failure.

Reads logged u11 short escape events only. No runtime changes.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

DEFAULT_V1 = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613"
)
DEFAULT_PRIOR = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210"
)

SLOT_GROUPS = ("dx=4/in=10", "dx=4/in=8", "dx=3/in=10", "dx=3/in=8", "other")
CHURN_DIST_M = 2.0
REACH_GATE_STRICT = 4.0
REACH_GATE_RELAX = 5.0
MARK_OK = 5.0
HEAVY_MARK = 3.0


def load_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def vec_xy(v: Any) -> tuple[float, float] | None:
    if isinstance(v, dict) and "x" in v and "y" in v:
        return (float(v["x"]), float(v["y"]))
    return None


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def slot_key(dx: float | None, inward: float | None) -> str:
    if dx is None or inward is None:
        return "other"
    k = f"dx={dx:.0f}/in={inward:.0f}"
    return k if k in SLOT_GROUPS[:-1] else "other"


def load_batch(root: str) -> tuple[list[dict], str]:
    rows: list[dict] = []
    label = os.path.basename(root.rstrip("/"))
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                t = r.get("type", "")
                if not t.startswith("p9_u11_short_escape"):
                    continue
                r = dict(r)
                r["_match"] = match
                r["_batch"] = label
                rows.append(r)
    return rows, label


@dataclass
class TargetMove:
    cycle: int
    dist_m: float
    before_reach: bool
    during_handoff: bool
    heavily_marked: bool
    u11_dist_decreasing: bool
    reach_est: float | None
    dx: float | None
    inward: float | None


@dataclass
class AssignmentRecord:
    match: str
    assignment_id: int
    batch: str
    created_cycle: int = -1
    end_cycle: int = -1
    end_reason: str = ""
    slot: str = "other"
    create_dx: float | None = None
    create_inward: float | None = None
    create_reach_est: float | None = None
    create_shift: float | None = None
    reached: bool = False
    cycles_to_reach: int = -1
    retarget_count: int = 0
    target_changes: int = 0
    moves: list[TargetMove] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    followups: list[dict] = field(default_factory=list)
    alive_cycles: int = 0
    p9_carrier_cycle: int = -1
    handoff_extended: bool = False
    release_before_p9_p3: bool = False
    high_churn: bool = False

    def dist_at_horizon(self, h: int) -> list[float]:
        out = []
        for fu in self.followups:
            if int(fu.get("horizon", -1)) == h:
                d = fu.get("u11_distance_to_target")
                if d is not None and d >= 0:
                    out.append(float(d))
        return out

    def pocket_at(self, h: int) -> bool:
        return any(
            fu.get("u11_in_pocket")
            for fu in self.followups
            if int(fu.get("horizon", -1)) == h
        )


def build_assignments(rows: list[dict]) -> dict[tuple[str, int], AssignmentRecord]:
    by_key: dict[tuple[str, int], AssignmentRecord] = {}
    followups: list[dict] = []

    for r in rows:
        t = r.get("type", "")
        if t == "p9_u11_short_escape_chain_followup":
            followups.append(r)
            continue
        aid = int(r.get("assignment_id", -1))
        if aid < 0:
            continue
        key = (r["_match"], aid)
        if key not in by_key:
            by_key[key] = AssignmentRecord(
                match=r["_match"], assignment_id=aid, batch=r["_batch"]
            )
        rec = by_key[key]
        rec.events.append(r)

    for rec in by_key.values():
        rec.events.sort(key=lambda e: int(e.get("cycle", 0)))
        for e in rec.events:
            t = e.get("type", "")
            c = int(e.get("cycle", 0))
            if t == "p9_u11_short_escape_assignment_created" and rec.created_cycle < 0:
                rec.created_cycle = c
                rec.create_dx = e.get("chosen_candidate_dx")
                rec.create_inward = e.get("chosen_candidate_inward")
                rec.create_reach_est = e.get("chosen_candidate_reach_cycle_estimate")
                rec.create_shift = e.get("shift_required")
                rec.slot = slot_key(rec.create_dx, rec.create_inward)
            if t == "p9_u11_short_escape_assignment_reached":
                rec.reached = True
                rec.cycles_to_reach = int(e.get("cycles_to_reach", -1))
            if t in (
                "p9_u11_short_escape_assignment_released",
                "p9_u11_short_escape_assignment_expired",
            ):
                rec.end_cycle = c
                rec.end_reason = e.get("release_reason") or t.split("_")[-1]

        if rec.created_cycle < 0 and rec.events:
            rec.created_cycle = int(rec.events[0].get("cycle", 0))
        if rec.end_cycle < 0 and rec.events:
            rec.end_cycle = int(rec.events[-1].get("cycle", 0))
        rec.alive_cycles = max(0, rec.end_cycle - rec.created_cycle)

        prev_target: tuple[float, float] | None = None
        prev_u11_dist = None
        for e in rec.events:
            if not e.get("mark_escape_retargeted"):
                tp = vec_xy(e.get("target_pos") or e.get("target_final"))
                if tp and prev_target is None:
                    prev_target = tp
                continue
            rec.retarget_count += 1
            tp = vec_xy(e.get("target_pos") or e.get("target_final"))
            u11 = vec_xy(e.get("u11_pos"))
            u11_dist = None
            if u11 and tp:
                u11_dist = dist(u11, tp)
            move_dist = dist(prev_target, tp) if prev_target and tp else 0.0
            if move_dist > 0.3:
                rec.target_changes += 1
            decreasing = (
                u11_dist is not None
                and prev_u11_dist is not None
                and u11_dist < prev_u11_dist - 0.2
            )
            rec.moves.append(
                TargetMove(
                    cycle=int(e.get("cycle", 0)),
                    dist_m=move_dist,
                    before_reach=not rec.reached,
                    during_handoff=bool(e.get("handoff_window_active")),
                    heavily_marked=bool(e.get("target_heavily_marked")),
                    u11_dist_decreasing=decreasing,
                    reach_est=_f(e.get("chosen_candidate_reach_cycle_estimate")),
                    dx=_f(e.get("chosen_candidate_dx")),
                    inward=_f(e.get("chosen_candidate_inward")),
                )
            )
            prev_target = tp
            prev_u11_dist = u11_dist

        rec.high_churn = rec.retarget_count >= 3 or rec.target_changes >= 2

    # Link followups by anchor_cycle / assignment window
    for fu in followups:
        match = fu["_match"]
        anchor = int(fu.get("anchor_cycle", fu.get("followup_base_cycle", -1)))
        best: AssignmentRecord | None = None
        best_gap = 999999
        for key, rec in by_key.items():
            if key[0] != match:
                continue
            if rec.created_cycle <= anchor <= rec.end_cycle + 15:
                gap = anchor - rec.created_cycle
                if gap >= 0 and gap < best_gap:
                    best_gap = gap
                    best = rec
        if best:
            best.followups.append(fu)
            if int(fu.get("p9_carrier_cycle", -1)) >= 0:
                best.p9_carrier_cycle = int(fu["p9_carrier_cycle"])
            if fu.get("handoff_extended"):
                best.handoff_extended = True

    for rec in by_key.values():
        if rec.p9_carrier_cycle >= 0:
            p9_p3 = rec.p9_carrier_cycle + 3
            if rec.end_cycle >= 0 and rec.end_cycle < p9_p3:
                rec.release_before_p9_p3 = True

    return by_key


def _f(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def churn_stats(assignments: dict[tuple[str, int], AssignmentRecord]) -> dict[str, Any]:
    recs = [r for r in assignments.values() if r.created_cycle >= 0]
    if not recs:
        return {}
    retargets = [r.retarget_count for r in recs]
    changes = [r.target_changes for r in recs]
    move_dists = [m.dist_m for r in recs for m in r.moves if m.dist_m > 0.3]
    before_reach_moves = sum(1 for r in recs for m in r.moves if m.before_reach)
    handoff_moves = sum(1 for r in recs for m in r.moves if m.during_handoff)
    non_heavy_moves = sum(
        1 for r in recs for m in r.moves if not m.heavily_marked
    )
    decreasing_at_retarget = sum(
        1 for r in recs for m in r.moves if m.u11_dist_decreasing
    )
    high_churn = sum(1 for r in recs if r.high_churn)
    churn_no_reach = sum(1 for r in recs if r.high_churn and not r.reached)
    return {
        "n": len(recs),
        "retarget_mean": statistics.mean(retargets),
        "retarget_med": statistics.median(retargets),
        "target_changes_mean": statistics.mean(changes),
        "move_dist_med": statistics.median(move_dists) if move_dists else 0.0,
        "before_reach_moves": before_reach_moves,
        "handoff_moves": handoff_moves,
        "non_heavy_moves": non_heavy_moves,
        "decreasing_at_retarget": decreasing_at_retarget,
        "high_churn": high_churn,
        "high_churn_no_reach": churn_no_reach,
        "high_churn_no_reach_rate": high_churn and churn_no_reach / max(high_churn, 1),
    }


def reach_stats(assignments: dict[tuple[str, int], AssignmentRecord]) -> dict[str, Any]:
    est: list[float] = []
    real: list[float] = []
    errs: list[float] = []
    for r in assignments.values():
        if r.create_reach_est is not None:
            est.append(r.create_reach_est)
        if r.reached and r.cycles_to_reach >= 0:
            real.append(float(r.cycles_to_reach))
            if r.create_reach_est is not None:
                errs.append(r.create_reach_est - r.cycles_to_reach)
    by_slot_reached: Counter = Counter()
    by_slot_created: Counter = Counter()
    by_slot_p3: Counter = Counter()
    for r in assignments.values():
        by_slot_created[r.slot] += 1
        if r.reached:
            by_slot_reached[r.slot] += 1
        if r.pocket_at(3):
            by_slot_p3[r.slot] += 1
    return {
        "est_med": statistics.median(est) if est else None,
        "real_med": statistics.median(real) if real else None,
        "err_med": statistics.median(errs) if errs else None,
        "err_mean": statistics.mean(errs) if errs else None,
        "optimistic_rate": sum(1 for e in errs if e < -1) / len(errs) if errs else 0,
        "by_slot_created": dict(by_slot_created),
        "by_slot_reached": dict(by_slot_reached),
        "by_slot_p3": dict(by_slot_p3),
    }


def slot_metrics(assignments: dict[tuple[str, int], AssignmentRecord]) -> dict[str, dict]:
    out: dict[str, dict] = {g: defaultdict(int) for g in SLOT_GROUPS}
    for r in assignments.values():
        g = r.slot
        if g not in out:
            g = "other"
        s = out[g]
        s["created"] += 1
        s["executed"] += sum(
            1
            for e in r.events
            if e.get("type") == "p9_u11_short_escape_assignment_executed"
        )
        if r.reached:
            s["reached"] += 1
        for h in (0, 1, 3):
            if r.pocket_at(h):
                s[f"pocket_p{h}"] += 1
        if r.release_before_p9_p3:
            s["release_before_p9_p3"] += 1
        s["retarget_sum"] += r.retarget_count
        if r.high_churn:
            s["high_churn"] += 1

    for fu in [
        fu
        for r in assignments.values()
        for fu in r.followups
    ]:
        # attribute followup to assignment slot via parent - scan assignments
        pass

    # followups via assignment link
    for r in assignments.values():
        g = r.slot if r.slot in out else "other"
        s = out[g]
        for fu in r.followups:
            if fu.get("pass_generated"):
                s["gen"] += 1
            if fu.get("pass_safe"):
                s["safe"] += 1
            if fu.get("pass_selected"):
                s["selected"] += 1
            if fu.get("reject_reason") == "receiver_marked":
                s["receiver_marked"] += 1
            if fu.get("pass_direction_class") == "backward":
                s["backward"] += 1
            if fu.get("physical_gate_passed"):
                s["physical_gate"] += 1
            if int(fu.get("horizon", -1)) == 3 and fu.get("trap_proxy"):
                s["trap_p3"] += 1
            if int(fu.get("horizon", -1)) == 3 and fu.get("ball_wing"):
                s["wing_p3"] += 1
        s["followups"] += len(r.followups)

    return {k: dict(v) for k, v in out.items()}


def body_vs_target(assignments: dict[tuple[str, int], AssignmentRecord]) -> dict[str, Any]:
    target_marks: list[float] = []
    body_marks: list[float] = []
    gaps: list[float] = []
    marked_far = marked_near = 0
    target_free_body_marked = 0
    by_slot_marked: Counter = Counter()

    for r in assignments.values():
        for fu in r.followups:
            tm = fu.get("target_mark_dist")
            um = fu.get("u11_mark_dist")
            if tm is None or um is None or tm < 0 or um < 0:
                continue
            target_marks.append(float(tm))
            body_marks.append(float(um))
            gaps.append(float(tm) - float(um))
            if fu.get("reject_reason") == "receiver_marked":
                by_slot_marked[r.slot] += 1
                ud = float(fu.get("u11_distance_to_target") or -1)
                if ud < 0 or ud > 4.0:
                    marked_far += 1
                else:
                    marked_near += 1
            if float(tm) >= MARK_OK and float(um) < MARK_OK:
                target_free_body_marked += 1

    return {
        "target_mark_med": statistics.median(target_marks) if target_marks else None,
        "body_mark_med": statistics.median(body_marks) if body_marks else None,
        "gap_med": statistics.median(gaps) if gaps else None,
        "target_free_body_marked": target_free_body_marked,
        "receiver_marked_far": marked_far,
        "receiver_marked_near": marked_near,
        "by_slot_marked": dict(by_slot_marked),
    }


def handoff_stats(assignments: dict[tuple[str, int], AssignmentRecord]) -> dict[str, Any]:
    alive_to_carrier: list[int] = []
    alive_to_p3: list[int] = []
    retarget_in_handoff = 0
    for r in assignments.values():
        if r.p9_carrier_cycle >= 0 and r.created_cycle >= 0:
            alive_to_carrier.append(r.p9_carrier_cycle - r.created_cycle)
            alive_to_p3.append(r.p9_carrier_cycle + 3 - r.created_cycle)
        retarget_in_handoff += sum(1 for m in r.moves if m.during_handoff)
    return {
        "alive_to_carrier_med": statistics.median(alive_to_carrier) if alive_to_carrier else None,
        "alive_to_p3_med": statistics.median(alive_to_p3) if alive_to_p3 else None,
        "release_before_p9_p3": sum(1 for r in assignments.values() if r.release_before_p9_p3),
        "retarget_in_handoff": retarget_in_handoff,
        "handoff_extended": sum(1 for r in assignments.values() if r.handoff_extended),
    }


def generated_regression(
    v1_assignments: dict[tuple[str, int], AssignmentRecord],
    prior_assignments: dict[tuple[str, int], AssignmentRecord],
) -> dict[str, Any]:
    def agg(assignments: dict) -> dict[str, Any]:
        dist_p9: list[float] = []
        reject: Counter = Counter()
        gen = safe = n_fu = 0
        by_slot_gen: Counter = Counter()
        for r in assignments.values():
            for fu in r.followups:
                n_fu += 1
                if fu.get("pass_generated"):
                    gen += 1
                    by_slot_gen[r.slot] += 1
                if fu.get("pass_safe"):
                    safe += 1
                rej = fu.get("reject_reason") or ""
                if rej:
                    reject[rej] += 1
                d = fu.get("u11_distance_to_target")
                if d is not None and d >= 0:
                    dist_p9.append(float(d))
            if r.create_shift is not None:
                dist_p9.append(float(r.create_shift))
        return {
            "gen_pct": 100.0 * gen / n_fu if n_fu else 0,
            "safe_pct": 100.0 * safe / n_fu if n_fu else 0,
            "n_fu": n_fu,
            "reject": dict(reject),
            "u11_dist_med": statistics.median(dist_p9) if dist_p9 else None,
            "by_slot_gen": dict(by_slot_gen),
        }

    v1 = agg(v1_assignments)
    prior = agg(prior_assignments)
    return {"v1": v1, "prior": prior}


def simulate_policies(assignments: dict[tuple[str, int], AssignmentRecord]) -> dict[str, dict]:
    """Offline counterfactual on logged V1 timelines."""

    def baseline_metrics() -> dict[str, float]:
        n = len(assignments)
        reached = sum(1 for r in assignments.values() if r.reached)
        p3 = sum(1 for r in assignments.values() if r.pocket_at(3))
        rm = sum(
            1
            for r in assignments.values()
            for fu in r.followups
            if fu.get("reject_reason") == "receiver_marked"
        )
        gen = sum(
            1
            for r in assignments.values()
            for fu in r.followups
            if fu.get("pass_generated")
        )
        safe = sum(
            1
            for r in assignments.values()
            for fu in r.followups
            if fu.get("pass_safe")
        )
        n_fu = sum(len(r.followups) for r in assignments.values())
        slot_ctr = Counter(r.slot for r in assignments.values())
        return {
            "reached": reached,
            "reached_rate": reached / n if n else 0,
            "pocket_p3": p3,
            "receiver_marked": rm,
            "gen_pct": 100.0 * gen / n_fu if n_fu else 0,
            "safe_pct": 100.0 * safe / n_fu if n_fu else 0,
            "backward_pct": 0,
            "trap_help": 0,
            "top_slot": slot_ctr.most_common(1)[0][0] if slot_ctr else "",
        }

    base = baseline_metrics()

    # Policy 1: block retarget with reach_est > 4 (prefer keep target)
    p1_blocked = sum(
        1
        for r in assignments.values()
        for m in r.moves
        if m.reach_est is not None and m.reach_est > REACH_GATE_STRICT
    )
    p1_save_reach = sum(
        1
        for r in assignments.values()
        if r.retarget_count > 0 and not r.reached and r.create_reach_est is not None
        and r.create_reach_est <= REACH_GATE_STRICT
    )

    # Policy 2: block retarget if move > 2m
    p2_blocked = sum(
        1 for r in assignments.values() for m in r.moves if m.dist_m > CHURN_DIST_M
    )
    p2_churn_no_reach = sum(
        1
        for r in assignments.values()
        if not r.reached
        and any(m.dist_m > CHURN_DIST_M for m in r.moves)
    )

    # Policy 3: freeze handoff retargets
    p3_blocked = sum(
        1 for r in assignments.values() for m in r.moves if m.during_handoff
    )

    # Policy 4: cap dx=4/in=10 -> prefer in=8 slot group stats
    slot_stats = slot_metrics(assignments)
    in8 = slot_stats.get("dx=4/in=8", {})
    in10 = slot_stats.get("dx=4/in=10", {})
    p4_swaps = in10.get("created", 0)

    # Policy 5: body-aware - retarget when body marked but target not improving gap
    p5_bad = sum(
        1
        for r in assignments.values()
        for fu in r.followups
        if fu.get("reject_reason") == "receiver_marked"
        and (fu.get("target_mark_dist") or 0) >= MARK_OK
    )

    def est_from(base_m: dict, blocked: int, save: int, p3_gain: float = 0.15) -> dict:
        n = len(assignments)
        return {
            "reached_est": base_m["reached"] + min(save, blocked // 2),
            "reached_rate_est": (base_m["reached"] + min(save, blocked // 2)) / max(n, 1),
            "pocket_p3_est": base_m["pocket_p3"] + int(save * p3_gain),
            "receiver_marked_est": max(0, base_m["receiver_marked"] - blocked // 4),
            "gen_pct_est": base_m["gen_pct"],
            "safe_pct_est": base_m["safe_pct"],
            "retargets_blocked": blocked,
        }

    return {
        "baseline": base,
        "policy1_reach_first": est_from(base, p1_blocked, p1_save_reach, 0.12),
        "policy2_stability": est_from(base, p2_blocked, p2_churn_no_reach // 2, 0.18),
        "policy3_handoff_freeze": est_from(base, p3_blocked, p3_blocked // 3, 0.20),
        "policy4_dx_in_cap": {
            **est_from(base, p4_swaps // 2, in8.get("reached", 0) // 2, 0.15),
            "note": f"dx=4/in=8 reached={in8.get('reached',0)}/{in8.get('created',0)} vs in10={in10.get('reached',0)}/{in10.get('created',0)}",
        },
        "policy5_body_aware": {
            **est_from(base, p5_bad, p5_bad // 3, 0.10),
            "target_free_body_marked_cases": p5_bad,
        },
        "policy_combo": est_from(
            base,
            p1_blocked + p2_blocked + p3_blocked,
            (p1_save_reach + p2_churn_no_reach // 2 + p3_blocked // 3),
            0.25,
        ),
    }


def run_audit(v1_root: str, prior_root: str) -> dict[str, Any]:
    v1_rows, v1_label = load_batch(v1_root)
    prior_rows, prior_label = load_batch(prior_root)
    v1_asg = build_assignments(v1_rows)
    prior_asg = build_assignments(prior_rows)
    return {
        "v1_label": v1_label,
        "prior_label": prior_label,
        "v1_rows": len(v1_rows),
        "prior_rows": len(prior_rows),
        "v1_assignments": v1_asg,
        "prior_assignments": prior_asg,
        "v1_churn": churn_stats(v1_asg),
        "prior_churn": churn_stats(prior_asg),
        "v1_reach": reach_stats(v1_asg),
        "prior_reach": reach_stats(prior_asg),
        "v1_slots": slot_metrics(v1_asg),
        "prior_slots": slot_metrics(prior_asg),
        "v1_body": body_vs_target(v1_asg),
        "v1_handoff": handoff_stats(v1_asg),
        "gen_regression": generated_regression(v1_asg, prior_asg),
        "policies": simulate_policies(v1_asg),
    }


def print_report(result: dict[str, Any]) -> None:
    print("=" * 72)
    print("P9U11SlotGeometryV1ReachStabilityAudit")
    print("=" * 72)

    print("\nA. Lotes analisados")
    print(f"  V1:    {result['v1_label']} ({result['v1_rows']} events)")
    print(f"  Prior: {result['prior_label']} ({result['prior_rows']} events)")

    v1n = result["v1_churn"].get("n", 0)
    print(f"\nB. Assignments V1: {v1n}")

    c = result["v1_churn"]
    pc = result["prior_churn"]
    print("\nC. Target churn")
    print(f"  retargets/assignment: med {c.get('retarget_med',0):.1f} (prior {pc.get('retarget_med',0):.1f})")
    print(f"  target_changes/assignment: mean {c.get('target_changes_mean',0):.2f}")
    print(f"  target move med: {c.get('move_dist_med',0):.1f}m")
    print(f"  retarget before reach: {c.get('before_reach_moves',0)}")
    print(f"  retarget during handoff: {c.get('handoff_moves',0)}")
    print(f"  retarget non-heavy: {c.get('non_heavy_moves',0)}")
    print(f"  u11 dist decreasing at retarget: {c.get('decreasing_at_retarget',0)}")
    print(f"  high_churn assignments: {c.get('high_churn',0)} ({pct(c.get('high_churn',0), v1n)})")
    print(
        f"  high_churn & not reached: {c.get('high_churn_no_reach',0)} "
        f"({pct(c.get('high_churn_no_reach',0), max(c.get('high_churn',0),1))} of high churn)"
    )

    r = result["v1_reach"]
    rp = result["prior_reach"]
    print("\nD. Reach estimado vs real")
    print(f"  reach_est med (create): {r.get('est_med')} cyc (prior {rp.get('est_med')})")
    print(f"  cycles_to_reach med (real): {r.get('real_med')} (prior {rp.get('real_med')})")
    print(f"  estimator error med: {r.get('err_med'):+.1f} cyc (optimistic if negative)")
    if errs:
        opt_n = sum(1 for e in errs if e < -1)
        print(f"  optimistic (>1 cyc underestimate): {opt_n}/{len(errs)} ({pct(opt_n, len(errs))})")
    print("  reached rate by slot (V1):")
    for g in SLOT_GROUPS:
        cr = r.get("by_slot_created", {}).get(g, 0)
        re = r.get("by_slot_reached", {}).get(g, 0)
        p3 = r.get("by_slot_p3", {}).get(g, 0)
        if cr:
            print(f"    {g}: created={cr} reached={re} ({pct(re,cr)}) pocket@+3={p3}")

    print("\nE. Slot ranking real (V1)")
    slots = result["v1_slots"]
    for g in SLOT_GROUPS:
        s = slots.get(g, {})
        if not s.get("created"):
            continue
        cr = s["created"]
        print(
            f"  {g}: created={cr} reached={s.get('reached',0)} "
            f"pocket@0/1/3={s.get('pocket_p0',0)}/{s.get('pocket_p1',0)}/{s.get('pocket_p3',0)} "
            f"gen={s.get('gen',0)} safe={s.get('safe',0)} sel={s.get('selected',0)} "
            f"recv_marked={s.get('receiver_marked',0)} retarget_avg={s.get('retarget_sum',0)/cr:.1f}"
        )

    b = result["v1_body"]
    print("\nF. Receiver body vs target")
    print(f"  target_mark med: {b.get('target_mark_med')}")
    print(f"  u11 body mark med: {b.get('body_mark_med')}")
    print(f"  gap (target-body) med: {b.get('gap_med')}")
    print(f"  target free but body marked: {b.get('target_free_body_marked')}")
    print(f"  receiver_marked when u11 far: {b.get('receiver_marked_far')}")
    print(f"  receiver_marked when u11 near (<=4m): {b.get('receiver_marked_near')}")
    print(f"  receiver_marked by slot: {b.get('by_slot_marked')}")

    h = result["v1_handoff"]
    print("\n  Handoff timing")
    print(f"  alive_to_carrier med: {h.get('alive_to_carrier_med')}")
    print(f"  alive_to_p9+3 med: {h.get('alive_to_p3_med')}")
    print(f"  release/expire before p9+3: {h.get('release_before_p9_p3')}")
    print(f"  retarget in handoff window: {h.get('retarget_in_handoff')}")

    gr = result["gen_regression"]
    print("\n  Generated regression (V1 vs prior)")
    print(
        f"  gen: {gr['v1']['gen_pct']:.1f}% vs {gr['prior']['gen_pct']:.1f}% | "
        f"safe: {gr['v1']['safe_pct']:.1f}% vs {gr['prior']['safe_pct']:.1f}%"
    )
    print(f"  u11→target dist med: V1={gr['v1'].get('u11_dist_med')} prior={gr['prior'].get('u11_dist_med')}")
    print(f"  V1 reject: {gr['v1']['reject']}")
    print(f"  prior reject: {gr['prior']['reject']}")

    print("\nG. Causa principal (diagnóstico)")
    causes = []
    if c.get("handoff_moves", 0) > 20:
        causes.append("target_churn durante handoff")
    if c.get("high_churn_no_reach", 0) > 5:
        causes.append("target_churn impede reach")
    if r.get("err_med") is not None and r["err_med"] < -0.5:
        causes.append("reach estimator otimista")
    if b.get("gap_med") is not None and b["gap_med"] > 1.0:
        causes.append("u11 body mark pior que target slot")
    if b.get("receiver_marked_near", 0) < b.get("receiver_marked_far", 0):
        causes.append("marcação durante caminho (u11 longe)")
    else:
        causes.append("marcação no corpo mesmo perto do target")
    if gr["v1"]["gen_pct"] < gr["prior"]["gen_pct"] - 10:
        causes.append("generated regression (dist/reject)")
    if h.get("release_before_p9_p3", 0) > 10:
        causes.append("assignment morre antes de p9+3")
    for i, cause in enumerate(causes, 1):
        print(f"  {i}. {cause}")

    print("\nH. Políticas offline (counterfactual V1 logs)")
    pol = result["policies"]
    base = pol["baseline"]
    print(f"  baseline: reached={base['reached']} pocket@+3={base['pocket_p3']} recv_marked={base['receiver_marked']}")
    for name in (
        "policy1_reach_first",
        "policy2_stability",
        "policy3_handoff_freeze",
        "policy4_dx_in_cap",
        "policy5_body_aware",
        "policy_combo",
    ):
        p = pol[name]
        extra = ""
        if "note" in p:
            extra = f" | {p['note']}"
        if "target_free_body_marked_cases" in p:
            extra = f" | body_cases={p['target_free_body_marked_cases']}"
        print(
            f"  {name}: reached_est={p.get('reached_est')} "
            f"pocket@+3_est={p.get('pocket_p3_est')} "
            f"recv_marked_est={p.get('receiver_marked_est')} "
            f"blocked={p.get('retargets_blocked', '—')}{extra}"
        )

    print("\nI. Recomendação")
    combo = pol["policy_combo"]
    if combo.get("pocket_p3_est", 0) > base["pocket_p3"] + 2:
        print("  → Implementar V2 reach-stability: combo handoff-freeze + stability penalty.")
    elif pol["policy3_handoff_freeze"].get("pocket_p3_est", 0) > base["pocket_p3"]:
        print("  → Priorizar Policy 3 (handoff freeze) + Policy 2 (stability penalty).")
    elif pol["policy4_dx_in_cap"].get("note"):
        print("  → Ajustar pesos V1: cap dx=4/in=10; preferir dx=4/in=8 ou dx=3/in=8.")
    else:
        print("  → Ajustar pesos V1 antes de V2; se pocket continuar 0, pausar u11 e olhar u8.")


def main() -> int:
    parser = argparse.ArgumentParser(description="P9 u11 V1 reach/stability audit")
    parser.add_argument("v1_root", nargs="?", default=DEFAULT_V1)
    parser.add_argument("--prior", default=DEFAULT_PRIOR)
    args = parser.parse_args()
    if not os.path.isdir(args.v1_root):
        print(f"V1 batch not found: {args.v1_root}", file=sys.stderr)
        return 1
    result = run_audit(args.v1_root, args.prior)
    print_report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
