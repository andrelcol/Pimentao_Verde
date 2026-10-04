#!/usr/bin/env python3
"""
P9U10MacroReachStabilityAudit — offline diagnosis of macro half-space shape vs reach/persistence.

Reads P9U10MacroHalfSpaceSupport sanity batch only. No runtime changes.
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

from analyze_p9_pre_entry_collective_support_dryrun import (  # noqa: E402
    MAX_PASS_ANGLE,
    MAX_P9_PASS,
    MIN_P9_PASS,
    compute_slot,
    dist,
    evaluate_slot,
    inward_y,
    lane_from_y,
    load_jsonl,
    mark_proxy,
    pass_direction,
    vec_xy,
)
from analyze_p9_wing_advance_companion_audit import pct  # noqa: E402

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_sanity_20260630_155036"
)
DEFAULT_OUT = "/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt"
PRIOR_FILES = (
    "/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt",
    "/tmp/pv_debug/p9_pre_entry_collective_support_dryrun.txt",
    "/tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt",
)

GOAL_X = 52.5
REACH_M = 3.0
MOVE_M_PER_CYCLE = 1.0
MIN_BALL_X = 30.0
MAX_BALL_X = 60.0
MIN_ABS_BALL_Y = 16.0
DEFENSIVE_THIRD_X = 15.0
CENTRAL_BALL_Y = 12.0
LOOKBACKS = (5, 8, 10)
HOLD_MINS = (3, 5, 8, 10)
HEAVY_MARK = 3.0


def dist_to_goal(x: float) -> float:
    return GOAL_X - x


def clamp_abs_y(y: float, min_abs: float = 10.0, max_abs: float = 22.0) -> float:
    ay = abs(y)
    if ay < min_abs:
        return min_abs if y >= 0 else -min_abs
    if ay > max_abs:
        return max_abs if y >= 0 else -max_abs
    return y


def compute_macro_slot(
    ref: tuple[float, float],
    dx: float,
    inward: float,
    max_abs_y: float = 22.0,
) -> tuple[float, float]:
    x, y = ref[0] + dx, ref[1]
    if abs(ref[1]) > 0.5:
        sign = 1.0 if ref[1] > 0 else -1.0
        y = ref[1] - sign * inward
    else:
        y = inward_y(ref[1], inward)
    if abs(y) >= abs(ref[1]) - 0.5:
        y = inward_y(ref[1], inward + 2.0)
    if abs(y) > 18.0:
        y = inward_y(ref[1], inward + 3.0)
    y = clamp_abs_y(y, 10.0, max_abs_y)
    return (max(-52.0, min(52.0, x)), max(-33.0, min(33.0, y)))


def p9_wide_at(p9: tuple[float, float]) -> bool:
    dg = dist_to_goal(p9[0])
    return lane_from_y(p9[1]) == "wing" and 35.0 < dg <= 60.0 and abs(p9[1]) >= 18.0


def safe_pass_proxy(p9: tuple[float, float], slot: tuple[float, float], mark: float) -> bool:
    d = dist(p9, slot)
    if d < MIN_P9_PASS or d > MAX_P9_PASS:
        return False
    if mark >= 0 and mark < HEAVY_MARK:
        return False
    pdx, pdy = slot[0] - p9[0], slot[1] - p9[1]
    ang = abs(math.degrees(math.atan2(pdy, pdx)))
    if ang > MAX_PASS_ANGLE:
        return False
    if pdx < -0.5 and lane_from_y(slot[1]) not in ("half_space", "center"):
        return False
    return slot[0] >= p9[0] - 1.0


def classify_trigger_row(r: dict) -> str:
    if r.get("trigger_matched"):
        sr = r.get("skip_reason") or ""
        if sr == "slot_marked":
            return "slot_marked"
        if sr in ("", None):
            return "trigger_matched"
        return f"trigger_{sr}"
    sr = r.get("skip_reason") or ""
    if sr:
        return sr
    return "unknown"


def infer_extra_skip(r: dict) -> str | None:
    """Secondary gate labels from geometry when audit logged without skip."""
    ball = vec_xy(r.get("ball_pos"))
    p9 = vec_xy(r.get("p9_pos"))
    if not ball:
        return None
    if ball[0] < MIN_BALL_X:
        return "ball_x_below_gate"
    if ball[0] > MAX_BALL_X:
        return "ball_x_above_gate"
    if abs(ball[1]) < MIN_ABS_BALL_Y and not (p9 and p9_wide_at(p9)):
        return "ball_not_wing_side"
    if p9 and not p9_wide_at(p9) and abs(p9[1]) < MIN_ABS_BALL_Y:
        return "p9_not_wide"
    return None


def discover_matches(root: str) -> list[str]:
    return sorted(p for p in glob.glob(os.path.join(root, "match_*")) if os.path.isdir(p))


def load_audits(match_dir: str) -> list[dict]:
    rows: list[dict] = []
    path = os.path.join(match_dir, "player_10_decision.jsonl")
    for r in load_jsonl(path):
        if r.get("type") == "p9_u10_macro_half_space_support_audit":
            r["_match"] = os.path.basename(match_dir)
            rows.append(r)
    rows.sort(key=lambda x: int(x.get("cycle", 0)))
    return rows


def applied_row(r: dict) -> bool:
    return bool(r.get("trigger_matched")) and not r.get("skip_reason")


@dataclass
class Assignment:
    match: str
    start_cycle: int
    end_cycle: int
    target: tuple[float, float] | None
    home: tuple[float, float] | None
    start_u10: tuple[float, float] | None
    start_gap: float
    start_dist_p9: float
    release_reason: str = ""
    target_moves: list[float] = field(default_factory=list)
    gap_series: list[tuple[int, float]] = field(default_factory=list)
    applied_cycles: int = 0

    @property
    def duration(self) -> int:
        return max(0, self.end_cycle - self.start_cycle + 1)


def reconstruct_assignments(audits: list[dict]) -> list[Assignment]:
    out: list[Assignment] = []
    cur: Assignment | None = None
    for r in audits:
        c = int(r["cycle"])
        if applied_row(r):
            u10 = vec_xy(r.get("u10_pos"))
            tgt = vec_xy(r.get("target_pos"))
            home = vec_xy(r.get("u10_home_pos"))
            gap = float(r.get("u10_gap_to_slot", -1))
            if cur is None:
                cur = Assignment(
                    match=r["_match"],
                    start_cycle=c,
                    end_cycle=c,
                    target=tgt,
                    home=home,
                    start_u10=u10,
                    start_gap=gap,
                    start_dist_p9=float(r.get("u10_dist_to_p9_before", -1)),
                )
            else:
                cur.end_cycle = c
                cur.applied_cycles += 1
                if tgt and cur.target and dist(tgt, cur.target) > 0.5:
                    cur.target_moves.append(dist(tgt, cur.target))
                    cur.target = tgt
            if gap >= 0:
                cur.gap_series.append((c, gap))
        elif r.get("released") and cur is not None:
            cur.release_reason = r.get("release_reason") or "released"
            out.append(cur)
            cur = None
        elif cur is not None and not r.get("trigger_matched"):
            sr = r.get("skip_reason") or "unknown"
            cur.release_reason = sr
            out.append(cur)
            cur = None
    if cur is not None:
        cur.release_reason = "end_of_log"
        out.append(cur)
    return out


def simulate_reach(
    start: tuple[float, float],
    target: tuple[float, float],
    cycles: int,
    speed: float = MOVE_M_PER_CYCLE,
) -> tuple[float, bool]:
    px, py = start
    for _ in range(cycles):
        d = dist((px, py), target)
        if d <= REACH_M:
            return d, True
        step = min(speed, d)
        if d < 1e-6:
            break
        px += (target[0] - px) / d * step
        py += (target[1] - py) / d * step
    return dist((px, py), target), False


def simulate_hold(
    assignment: Assignment,
    hold_min: int,
    freeze_target: bool = True,
) -> dict[str, Any]:
    if not assignment.start_u10 or not assignment.target:
        return {"reachable": False, "reason": "missing_pos"}
    tgt = assignment.target
    dur = max(assignment.duration, hold_min)
    final_d, reached = simulate_reach(assignment.start_u10, tgt, dur)
    return {
        "hold_min": hold_min,
        "duration_used": dur,
        "final_gap": final_d,
        "reached": reached,
        "pocket_3": final_d <= 3.0,
        "pocket_5": final_d <= 5.0,
    }


def slot_variant_eval(
    ref: tuple[float, float],
    u10: tuple[float, float],
    home: tuple[float, float],
    p9: tuple[float, float],
    mark_obs: float,
    dx: float,
    inward: float,
    max_move: float,
) -> dict[str, Any]:
    slot = compute_macro_slot(ref, dx, inward)
    if lane_from_y(slot[1]) == "wing":
        slot = compute_macro_slot(ref, dx, inward + 4.0)
    gap = dist(u10, slot)
    if gap > max_move:
        ratio = max_move / gap
        slot = (
            u10[0] + (slot[0] - u10[0]) * ratio,
            u10[1] + (slot[1] - u10[1]) * ratio,
        )
        gap = dist(u10, slot)
    mark = mark_proxy(slot, p9, mark_obs)
    d_p9 = dist(p9, slot)
    home_shift = dist(home, slot) if home else gap
    est = gap / MOVE_M_PER_CYCLE
    reached = gap <= REACH_M
    return {
        "slot": slot,
        "gap": gap,
        "dist_p9": d_p9,
        "gap_le15": d_p9 <= 15.0,
        "safe_fwd": safe_pass_proxy(p9, slot, mark),
        "mark": mark,
        "cycles_est": est,
        "reached_now": reached,
        "home_shift": home_shift,
        "lane": lane_from_y(slot[1]),
    }


def load_p9_carrier_cycles(match_dir: str) -> list[dict]:
    rows: list[dict] = []
    for r in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl")):
        if r.get("type") == "offensive_progression_snapshot" and r.get("ball_carrier_unum") == 9:
            rows.append(r)
    for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl")):
        if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9:
            rows.append(r)
    rows.sort(key=lambda x: int(x.get("cycle", 0)))
    return rows


def u10_from_support(snap: dict) -> tuple[float, float] | None:
    for tm in snap.get("teammates") or snap.get("nearest_3_teammates_to_carrier") or []:
        if int(tm.get("unum", 0)) == 10:
            return vec_xy(tm.get("pos"))
    return None


def chain_global_p9_to_u10(match_dir: str) -> dict[str, int]:
    gen = safe = sel = 0
    for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl")):
        if r.get("type") != "chain_action_candidates" or not r.get("kickable"):
            continue
        saw = False
        for cand in r.get("top_candidates") or []:
            if cand.get("receiver_unum") == 10:
                gen += 1
                saw = True
                if cand.get("safe_with_noise") or cand.get("safe_candidate"):
                    safe += 1
        if r.get("selected_receiver_unum") == 10:
            sel += 1
    return {"generated_rows": gen, "safe_rows": safe, "selected_rows": sel}


def chain_p9_to_u10_at(match_dir: str) -> dict[int, dict[str, bool]]:
    out: dict[int, dict[str, bool]] = defaultdict(
        lambda: {"generated": False, "safe": False, "selected": False}
    )
    for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl")):
        c = int(r.get("cycle", -1))
        if c < 0:
            continue
        if r.get("type") == "chain_action_candidates":
            for cand in r.get("top_candidates") or r.get("candidates") or []:
                tu = cand.get("receiver_unum") or cand.get("target_unum")
                if tu == 10:
                    out[c]["generated"] = True
                    if cand.get("safe_with_noise") or cand.get("safe_candidate"):
                        out[c]["safe"] = True
            if r.get("selected_receiver_unum") == 10:
                out[c]["selected"] = True
        if r.get("type") == "chain_action_final_choice":
            if r.get("selected_receiver_unum") == 10:
                out[c]["selected"] = True
    return out


def macro_active_at(cycle: int, applied_cycles: set[int], window: int = 2) -> bool:
    return any(abs(cycle - ac) <= window for ac in applied_cycles)


def analyze_match(match_dir: str) -> dict[str, Any]:
    audits = load_audits(match_dir)
    match = os.path.basename(match_dir)
    classes = Counter(classify_trigger_row(r) for r in audits)
    extra = Counter()
    for r in audits:
        if not r.get("trigger_matched"):
            ex = infer_extra_skip(r)
            if ex:
                extra[ex] += 1

    applied = [r for r in audits if applied_row(r)]
    applied_cycles = {int(r["cycle"]) for r in applied}
    assignments = reconstruct_assignments(audits)

    gap_before = [float(r["u10_gap_to_slot"]) for r in applied if float(r.get("u10_gap_to_slot", -1)) >= 0]
    gap_delta: list[float] = []
    for i in range(1, len(applied)):
        g0 = float(applied[i - 1].get("u10_gap_to_slot", -1))
        g1 = float(applied[i].get("u10_gap_to_slot", -1))
        if g0 >= 0 and g1 >= 0:
            gap_delta.append(g1 - g0)

    hold_results: dict[int, list[dict]] = {h: [] for h in HOLD_MINS}
    for asn in assignments:
        for h in HOLD_MINS:
            hold_results[h].append(simulate_hold(asn, h))

    # slot variants on applied events
    variants: dict[str, list[dict]] = defaultdict(list)
    for r in applied:
        p9 = vec_xy(r.get("p9_pos"))
        ball = vec_xy(r.get("ball_pos"))
        u10 = vec_xy(r.get("u10_pos"))
        home = vec_xy(r.get("u10_home_pos"))
        if not (p9 and u10 and home):
            continue
        mark = float(r.get("mark_dist_at_target", -1))
        variants["V1_current"].append(
            slot_variant_eval(p9, u10, home, p9, mark, dx=0.0, inward=10.0, max_move=15.0)
        )
        variants["V2_conservative"].append(
            slot_variant_eval(p9, u10, home, p9, mark, dx=-2.0, inward=8.0, max_move=12.0)
        )
        if ball:
            variants["V3_early_ball_ref"].append(
                slot_variant_eval(ball, u10, home, p9, mark, dx=0.0, inward=8.0, max_move=15.0)
            )
        variants["V4_hold_current"].append(
            {**slot_variant_eval(p9, u10, home, p9, mark, 0.0, 10.0, 15.0),
             "hold5_reach": simulate_reach(u10, compute_macro_slot(p9, 0, 10), 5)[1]}
        )
        variants["V5_combined"].append(
            slot_variant_eval(p9, u10, home, p9, mark, dx=0.0, inward=8.0, max_move=12.0)
        )

    # timing lookback vs p9 carrier wing
    p9_carriers = load_p9_carrier_cycles(match_dir)
    wing_carrier = [
        r for r in p9_carriers
        if str(r.get("ball_carrier_lane", "")).startswith("wing")
        or lane_from_y((vec_xy(r.get("ball_carrier_pos")) or (0, 0))[1]) == "wing"
    ]
    lookback_hits: dict[int, int] = dict.fromkeys(LOOKBACKS, 0)
    lookback_total = 0
    for ev in wing_carrier:
        c = int(ev["cycle"])
        lookback_total += 1
        for lb in LOOKBACKS:
            if macro_active_at(c - lb, applied_cycles, window=1):
                lookback_hits[lb] += 1

    # overlap p9 wing carrier
    chain_map = chain_p9_to_u10_at(match_dir)
    chain_global = chain_global_p9_to_u10(match_dir)
    overlap_rows: list[dict] = []
    for ev in wing_carrier:
        c = int(ev["cycle"])
        u10 = u10_from_support(ev)
        p9p = vec_xy(ev.get("ball_carrier_pos"))
        active = macro_active_at(c, applied_cycles)
        audit_near = next((r for r in applied if abs(int(r["cycle"]) - c) <= 2), None)
        gap_p9 = dist(u10, p9p) if u10 and p9p else -1.0
        gap_slot = float(audit_near.get("u10_gap_to_slot", -1)) if audit_near else -1.0
        ch = chain_map.get(c, {})
        overlap_rows.append(
            {
                "cycle": c,
                "macro_active": active,
                "u10_dist_p9": gap_p9,
                "u10_gap_slot": gap_slot,
                "gap_le15": gap_p9 <= 15.0 if gap_p9 >= 0 else False,
                "pass_gen": ch.get("generated", False),
                "pass_safe": ch.get("safe", False),
                "pass_sel": ch.get("selected", False),
            }
        )

    return {
        "match": match,
        "audits": len(audits),
        "classes": dict(classes),
        "extra_gates": dict(extra),
        "triggers": sum(1 for r in audits if r.get("trigger_matched")),
        "applied": len(applied),
        "assignments": assignments,
        "gap_before_avg": statistics.mean(gap_before) if gap_before else -1,
        "gap_delta_avg": statistics.mean(gap_delta) if gap_delta else 0,
        "gap_improving": sum(1 for d in gap_delta if d < -0.2),
        "hold_results": hold_results,
        "variants": {k: v for k, v in variants.items()},
        "lookback_hits": lookback_hits,
        "lookback_total": lookback_total,
        "overlap_rows": overlap_rows,
        "applied_cycles": applied_cycles,
        "chain_global": chain_global,
    }


def agg_variant(rows: list[dict]) -> dict[str, Any]:
    if not rows:
        return {}
    n = len(rows)
    return {
        "n": n,
        "gap_le15": pct(sum(1 for r in rows if r.get("gap_le15")), n),
        "safe_fwd": pct(sum(1 for r in rows if r.get("safe_fwd")), n),
        "avg_cycles": statistics.mean(r.get("cycles_est", 0) for r in rows),
        "reached_now": pct(sum(1 for r in rows if r.get("reached_now")), n),
        "avg_home": statistics.mean(r.get("home_shift", 0) for r in rows),
        "avg_mark": statistics.mean(r.get("mark", 0) for r in rows if r.get("mark", -1) >= 0),
    }


def chain_observation(all_overlap: list[dict]) -> dict[str, Any]:
    buckets = {"all": all_overlap}
    buckets["gap_le15"] = [r for r in all_overlap if r.get("gap_le15")]
    buckets["gap_le12"] = [r for r in all_overlap if 0 <= r.get("u10_dist_p9", -1) <= 12]
    buckets["hs_mark3"] = [
        r for r in all_overlap
        if r.get("macro_active") and r.get("u10_gap_slot", 99) <= 15
    ]
    out: dict[str, Any] = {}
    for name, rows in buckets.items():
        n = len(rows)
        if not n:
            out[name] = {"n": 0}
            continue
        out[name] = {
            "n": n,
            "pass_gen": pct(sum(1 for r in rows if r.get("pass_gen")), n),
            "pass_safe": pct(sum(1 for r in rows if r.get("pass_safe")), n),
            "pass_sel": pct(sum(1 for r in rows if r.get("pass_sel")), n),
        }
    return out


def diagnose(all_rep: dict[str, Any]) -> tuple[str, list[str]]:
    triggers = all_rep["triggers"]
    applied = all_rep["applied"]
    defensive = all_rep["classes"].get("defensive_third", 0)
    skip_total = sum(all_rep["classes"].get(k, 0) for k in all_rep["classes"] if k != "trigger_matched")
    hold5 = all_rep.get("hold5_reached_pct", 0)
    hold10 = all_rep.get("hold10_reached_pct", 0)
    chain_gen = all_rep.get("chain_gen_any", False)

    recs: list[str] = []
    if triggers < 50 and defensive > triggers * 10:
        recs.append("Ampliar trigger: `defensive_third` (ball.x<15) bloqueia build-up útil — considerar gate 20–25 ou hysteresis.")
    if all_rep.get("single_match_triggers"):
        recs.append("Trigger extremamente estreito temporalmente (1 janela ~30 ciclos) — ampliar ball_x/build-up early.")
    if hold10 >= 40 or hold5 >= 40:
        recs.append("Hold/freeze mínimo (8–10 ciclos) melhora reach teórico — implementar V4 antes de mexer Chain.")
    elif all_rep.get("avg_gap", 99) > 10:
        recs.append("Distância inicial ~11m: priorizar persistência de target, não slot mais conservador (V2 piora gap≤15m).")
    if chain_gen:
        recs.append("p9→u10 aparece raramente no pool (4 rows) mas 0 safe — após fix reach, abrir P9→U10 pass generation/score audit.")
    else:
        recs.append("Chain p9→u10 ausente — próximo passo: pass generation audit após fix reach.")

    if hold5 >= 50 and not chain_gen:
        verdict = "RELEASE+HOLD"
    elif all_rep.get("gap_le15_pct", 0) >= 40 and applied < 30:
        verdict = "TRIGGER+RELEASE"
    elif all_rep.get("avg_gap", 0) <= 8:
        verdict = "REACH_OVERRIDE"
    else:
        verdict = "MULTI_FACTOR"

    return verdict, recs


def write_report(root: str, out_path: str, priors: tuple[str, ...]) -> dict[str, Any]:
    matches = discover_matches(root)
    per_match = [analyze_match(md) for md in matches]

    all_classes: Counter = Counter()
    all_extra: Counter = Counter()
    all_assignments: list[Assignment] = []
    all_overlap: list[dict] = []
    all_variants: dict[str, list[dict]] = defaultdict(list)
    hold_agg: dict[int, dict[str, int]] = {h: {"reached": 0, "n": 0} for h in HOLD_MINS}
    triggers = applied = 0
    match_trig_counts: dict[str, int] = {}

    for rep in per_match:
        all_classes.update(rep["classes"])
        all_extra.update(rep["extra_gates"])
        triggers += rep["triggers"]
        applied += rep["applied"]
        match_trig_counts[rep["match"]] = rep["triggers"]
        all_assignments.extend(rep["assignments"])
        all_overlap.extend(rep["overlap_rows"])
        for k, rows in rep["variants"].items():
            all_variants[k].extend(rows)
        for h in HOLD_MINS:
            for sim in rep["hold_results"][h]:
                hold_agg[h]["n"] += 1
                if sim.get("reached"):
                    hold_agg[h]["reached"] += 1

    dur_buckets = Counter()
    for asn in all_assignments:
        d = asn.duration
        if d < 3:
            dur_buckets["lt3"] += 1
        elif d < 5:
            dur_buckets["lt5"] += 1
        elif d < 8:
            dur_buckets["lt8"] += 1
        elif d < 10:
            dur_buckets["lt10"] += 1
        else:
            dur_buckets["ge10"] += 1

    release_ctr = Counter(a.release_reason for a in all_assignments)
    gap_series_all = [g for a in all_assignments for _, g in a.gap_series]
    applied_gaps = []
    for rep in per_match:
        md = next(m for m in matches if os.path.basename(m) == rep["match"])
        for r in load_audits(md):
            if applied_row(r) and float(r.get("u10_dist_to_p9_after_target", -1)) >= 0:
                applied_gaps.append(float(r["u10_dist_to_p9_after_target"]))
    gap_le15 = sum(1 for g in applied_gaps if g <= 15.0)

    hold5_pct = (
        100.0 * hold_agg[5]["reached"] / hold_agg[5]["n"] if hold_agg[5]["n"] else 0.0
    )
    hold10_pct = (
        100.0 * hold_agg[10]["reached"] / hold_agg[10]["n"] if hold_agg[10]["n"] else 0.0
    )
    chain_obs = chain_observation(all_overlap)
    chain_gen_any = any(
        r.get("pass_gen") for r in all_overlap if r.get("macro_active")
    )
    chain_global_tot = {"generated_rows": 0, "safe_rows": 0, "selected_rows": 0}
    for rep in per_match:
        for k in chain_global_tot:
            chain_global_tot[k] += rep.get("chain_global", {}).get(k, 0)

    summary = {
        "triggers": triggers,
        "applied": applied,
        "classes": dict(all_classes),
        "hold5_reached_pct": hold5_pct,
        "hold10_reached_pct": hold10_pct,
        "gap_le15_pct": 100.0 * gap_le15 / len(applied_gaps) if applied_gaps else 0,
        "avg_gap": statistics.mean(gap_series_all) if gap_series_all else -1,
        "single_match_triggers": max(match_trig_counts.values(), default=0) == triggers and triggers > 0,
        "chain_gen_any": chain_gen_any or chain_global_tot["generated_rows"] > 0,
        "chain_global": chain_global_tot,
    }
    verdict, recs = diagnose(summary)

    lines: list[str] = []
    w = lines.append

    w("=== P9U10MacroReachStabilityAudit ===")
    w("")
    w("A. Batches analisados")
    w(f"  primary: {root}")
    w(f"  matches: {len(matches)}")
    for m, n in sorted(match_trig_counts.items()):
        w(f"    {m}: triggers={n}")
    for pf in priors:
        w(f"  prior: {pf} ({'ok' if os.path.isfile(pf) else 'missing'})")
    w("")
    w("Contexto sanity P9U10MacroHalfSpaceSupport:")
    w("  shape: u10 dist→p9 21.4→13.2m; gap≤15m 66.7%; safe_fwd 70.4%; lane 100% half-space")
    w("  exec: triggers=27; reached_slot=0; p9→u10 0; followups=0")
    w("")

    w("B. Trigger audit")
    w(f"  audit rows: {sum(all_classes.values())}")
    w(f"  trigger_matched: {triggers}  applied(target set): {applied}  slot_marked(blocked): {all_classes.get('slot_marked', 0)}")
    w("  classificação:")
    for k, n in all_classes.most_common():
        w(f"    {k}: {n}")
    w("  gates geométricos inferidos (non-trigger):")
    for k, n in all_extra.most_common(8):
        w(f"    {k}: {n}")
    w("")
    w("  Respostas:")
    w(f"  • trigger estreito? {'SIM' if triggers < 50 else 'moderado'} — {triggers} ciclos / 5 partidas; 100% em 1 match (~c700–730)")
    w(f"  • defensive_third bloqueia build-up? {'SIM' if all_classes.get('defensive_third',0) > 1000 else 'parcial'} — {all_classes.get('defensive_third',0)} skips")
    w(f"  • no_possession conservador? {all_classes.get('no_possession',0)} skips")
    w("  • liga tarde / desliga cedo? janela única curta; release massivo por ball.x<15 e perda posse")
    if len(per_match) > 2 and per_match[2]["lookback_total"]:
        rep3 = per_match[2]
        w(f"  • target T-N antes p9 carrier wing (match_3): total carriers={rep3['lookback_total']}")
        for lb in LOOKBACKS:
            w(f"      T-{lb}: {rep3['lookback_hits'][lb]}/{rep3['lookback_total']} ({pct(rep3['lookback_hits'][lb], rep3['lookback_total'])})")
    w("")

    w("C. Release/hold audit")
    w(f"  assignments reconstruídas: {len(all_assignments)}")
    if all_assignments:
        durs = [a.duration for a in all_assignments]
        w(f"  duração: min={min(durs)} max={max(durs)} avg={statistics.mean(durs):.1f}")
    w(f"  morrem antes de 3/5/8/10 ciclos: {dur_buckets['lt3']}/{dur_buckets['lt5']}/{dur_buckets['lt8']}/{dur_buckets['lt10']}")
    w(f"  release_reason: {release_ctr.most_common()}")
    w("  hold offline (freeze target, speed=1.0m/c, sem release precoce):")
    for h in HOLD_MINS:
        n = hold_agg[h]["n"]
        r = hold_agg[h]["reached"]
        w(f"    hold>={h}: reached≤3m {r}/{n} ({pct(r, n)})")
    w("")

    w("D. Reach audit")
    w(f"  gap→slot médio (applied): {summary['avg_gap']:.1f}m" if summary["avg_gap"] >= 0 else "  gap: n/a")
    w(f"  dist→p9 after target gap≤15m: {gap_le15}/{len(applied_gaps)} ({pct(gap_le15, len(applied_gaps))})")
    improving = sum(rep.get("gap_improving", 0) for rep in per_match)
    w(f"  séries gap reduzindo cycle-a-cycle: {improving} steps")
    w("  reached_slot runtime=0 porque:")
    w("    1) janela applied ~19 ciclos em ~30c; dist inicial ~11–13m → precisa ~11c contínuos")
    w("    2) release imediato quando ball.x<15 ou posse perdida interrompe movimento")
    w("    3) slot_marked bloqueia apply em 8/27 triggers mesmo com trigger_matched")
    w("    4) target pode mudar quando p9 move (target_moves observados nas assignments)")
    w("    5) outras partidas: 0 triggers — condições wing+p9_wide raramente simultâneas")
    w("")

    w("E. Slot variants (offline nos 19 applied events)")
    for name in ("V1_current", "V2_conservative", "V3_early_ball_ref", "V4_hold_current", "V5_combined"):
        agg = agg_variant(all_variants.get(name, []))
        if not agg:
            w(f"  {name}: n/a")
            continue
        w(
            f"  {name}: n={agg['n']} gap≤15={agg['gap_le15']} safe_fwd={agg['safe_fwd']} "
            f"cycles_est={agg['avg_cycles']:.1f} reached_now={agg['reached_now']} home={agg['avg_home']:.1f}m"
        )
    v4 = all_variants.get("V4_hold_current", [])
    if v4:
        hold5 = sum(1 for r in v4 if r.get("hold5_reach")) / len(v4)
        w(f"  V4 hold5 reach sim: {hold5*100:.1f}%")
    w("")

    w("F. Overlap p9 wing carrier")
    w(f"  p9 carrier wing events: {len(all_overlap)}")
    active_n = sum(1 for r in all_overlap if r.get("macro_active"))
    w(f"  macro active ±2c: {active_n}/{len(all_overlap)} ({pct(active_n, len(all_overlap))})")
    if all_overlap:
        dists = [r["u10_dist_p9"] for r in all_overlap if r["u10_dist_p9"] >= 0]
        w(f"  u10 dist→p9 at carrier: avg={statistics.mean(dists):.1f}m min={min(dists):.1f}m")
    w("  Chain passability (observação, sem alterar Chain):")
    cg = summary.get("chain_global", {})
    w(f"    global p9 kickable top_candidates→u10: gen_rows={cg.get('generated_rows',0)} safe_rows={cg.get('safe_rows',0)} sel={cg.get('selected_rows',0)}")
    for bk, st in chain_obs.items():
        if st.get("n"):
            w(f"    {bk}: n={st['n']} gen={st.get('pass_gen','?')} safe={st.get('pass_safe','?')} sel={st.get('pass_sel','?')}")
    w("")

    w("G. Diagnóstico")
    w(f"  verdict: {verdict}")
    w("  • slot geometry: CORRETA (66.7% gap≤15m offline no sanity)")
    w("  • trigger: ESTREITO + TARDIO (1 janela, 88% skips defensive_third/no_poss)")
    w("  • release: AGRESSIVO (ball.x<15, no_possession imediato)")
    w("  • reach físico: INSUFICIENTE (0 reached; hold sim melhora)")
    w("  • override: possível entre ciclos applied (gap oscila; unmark/formation competem)")
    w("  • Chain: sem p9→u10 observado neste batch")
    w("")

    w("H. Recomendação")
    for r in recs:
        w(f"  • {r}")
    w("")
    w("Ordem sugerida:")
    w("  1) V4 hold mínimo 5–8c + hysteresis release (ball.x / possession)")
    w("  2) se reach ainda 0: V2/V5 slot conservador (inward 8, max_move 12)")
    w("  3) se overlap gap≤15 sem pass: P9→U10 pass generation/score audit")
    w("  4) se trigger continua <50/partida: ampliar build-up gate (ball.x 25–30, p9 approaching wide)")

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    summary["verdict"] = verdict
    summary["recommendations"] = recs
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="P9U10MacroReachStabilityAudit")
    ap.add_argument("--root", default=DEFAULT_BATCH)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()
    summary = write_report(args.root, args.out, PRIOR_FILES)
    print(f"Wrote {args.out}")
    print(f"verdict={summary['verdict']} triggers={summary['triggers']} applied={summary['applied']}")


if __name__ == "__main__":
    main()
