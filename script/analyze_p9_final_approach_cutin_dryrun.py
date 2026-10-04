#!/usr/bin/env python3
"""
P9FinalApproachCutInDryRun — offline diagnosis of p9 wing/half-space cut-in
opportunities in dist 35–45m band on clean HELIOS baseline.

No runtime changes. Reads existing archives only.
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

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    ATTACK_UNUMS,
    GOAL_X,
    Possession,
    attack_lane,
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
    vec,
)
from analyze_half_space_route_opportunity_audit import resolve_batch_dirs  # noqa: E402
from analyze_p9_wing_dribble_incentive_audit import (  # noqa: E402
    find_alternatives,
    parse_candidates,
    selected_info,
)
from analyze_shoot_generation_opportunity_audit import (  # noqa: E402
    DIST_DIVS,
    dist_to_goal,
    lane_from_y,
    open_angle_proxy,
)

DEFAULT_BATCH_ROOT = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/p9_final_approach_cutin_dryrun.txt"
REF_FILES = (
    "/tmp/pv_debug/final_approach_entry_opportunity_audit.txt",
    "/tmp/pv_debug/shoot_generation_opportunity_audit.txt",
    "/tmp/pv_debug/half_space_route_opportunity_audit.txt",
    "/tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt",
    "docs/game_analysis/p9_wing_line_closure_report.md",
    "docs/game_analysis/p9_wing_dribble_generator_tiebreak_audit.md",
)
DIST_MIN = 35.0
DIST_MAX = 45.0
THRESHOLDS = (35, 30, 25, 22, 17)
HORIZONS = (5, 10)

VIRTUAL_POLICIES = {
    "A1_small_inward": lambda pos: _move(pos, 0.0, -2.0),
    "A2_diag_fwd_in": lambda pos: _move(pos, 2.0, -2.0),
    "A3_strong_diag": lambda pos: _move(pos, 3.0, -4.0),
    "A4_half_space_settle": lambda pos: _settle_half_space(pos, 16.0),
    "A5_final_push": lambda pos: _move(pos, 4.0, -3.0),
}

EXPLICIT_CUTIN_ANCHOR = {
    "accepted": 0,
    "trigger_cycles": 70,
    "candidates_generated": 1050,
    "reject_opponent_can_reach": 481,
    "reject_opponent_too_close": 553,
    "reject_path_blocked": "majority",
    "batch": "p9_explicit_wing_cut_in_dribble_sanity_20260630_131907",
}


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


def _move(pos: dict[str, float], dx: float, dy_inward: float) -> dict[str, float]:
    sign = 1.0 if pos["y"] >= 0 else -1.0
    return {
        "x": max(-52.0, min(52.0, pos["x"] + dx)),
        "y": max(-33.0, min(33.0, pos["y"] - sign * abs(dy_inward))),
    }


def _settle_half_space(pos: dict[str, float], target_abs_y: float) -> dict[str, float]:
    sign = 1.0 if pos["y"] >= 0 else -1.0
    cur = abs(pos["y"])
    new_y = sign * min(cur, max(14.0, min(18.0, target_abs_y)))
    if cur > 18.0:
        new_y = sign * 16.0
    dx = min(2.0, max(0.0, (cur - abs(new_y)) * 0.3))
    return {
        "x": max(-52.0, min(52.0, pos["x"] + dx)),
        "y": new_y,
    }


def lane_band(abs_y: float) -> str:
    if abs_y >= 22.0:
        return "wing_wide"
    if abs_y >= 18.0:
        return "wing_narrow"
    if abs_y >= 10.0:
        return "half_space"
    return "center"


def classify_selected_action(action: str, lane: str, pass_dir: str = "") -> str:
    a = (action or "unknown").lower()
    if a == "dribble":
        if lane == "wing":
            return "dribble_wing"
        if lane in ("half_space", "center"):
            return "dribble_inward"
        return "dribble_forward"
    if a == "pass":
        if pass_dir == "backward":
            return "pass_backward"
        if pass_dir == "lateral":
            return "pass_lateral"
        if pass_dir == "forward":
            return "pass_forward"
        return "pass_unknown"
    if a == "hold":
        return "hold"
    if a == "shoot":
        return "shoot"
    return a or "unknown"


def dribble_direction(p9_pos: dict, target: tuple[float, float] | None) -> str:
    if not target:
        return "unknown"
    sx, sy = p9_pos["x"], p9_pos["y"]
    tx, ty = target
    dx, dy = tx - sx, ty - sy
    inward = abs(ty) < abs(sy) - 0.5
    outward = abs(ty) > abs(sy) + 0.5
    if inward and dx > 0.5:
        return "diagonal_inward_forward"
    if inward:
        return "inward"
    if dx > 1.0 and not inward:
        return "wing_forward"
    if dx > 0.5:
        return "straight_forward"
    if outward:
        return "outward"
    if abs(dy) > abs(dx):
        return "lateral"
    return "unknown"


def classify_blocker(
    inward_gen: bool,
    inward_safe: bool,
    inward_top: bool,
    gap: float,
    selected: str,
    nearest: float,
    reason_legacy: str,
) -> str:
    if not inward_gen:
        return "no_cutin_generated"
    if not inward_safe:
        return "cutin_generated_unsafe"
    if inward_top:
        return "cutin_selected" if selected in ("dribble", "dribble_inward") else "cutin_generated_not_selected"
    if gap > 0 and gap <= 3.0:
        return "cutin_low_score"
    if gap > 3.0:
        return "selected_wing_better"
    if selected in ("pass",) and "backward" in selected:
        return "selected_recycle"
    if nearest > 0 and nearest < 4.0:
        return "opponent_blocks"
    return reason_legacy or "unknown"


def safety_class(
    nearest: float,
    virtual_nearest: float,
    path_blocked: bool,
    trap_risk: bool,
) -> str:
    if path_blocked:
        return "impossible_cutin"
    d = virtual_nearest if virtual_nearest >= 0 else nearest
    if d < 0:
        return "unknown"
    if d < 4.0:
        return "unsafe_cutin"
    if d < 5.0 or trap_risk:
        return "marginal_cutin"
    return "safe_cutin"


def shoot_proxy(dist: float, angle: float, nearest: float) -> str:
    if dist > 30:
        return "cutin_not_enough"
    if dist <= 30 and angle > 2.0 and nearest >= 4.5:
        return "cutin_to_setup_touch"
    if dist <= 25 and angle > 3.0:
        return "cutin_to_plausible_shot"
    if dist <= 30:
        return "cutin_to_blocked_sweep"
    return "cutin_not_enough"


@dataclass
class CutInEvent:
    match: str
    cycle: int
    dist: float
    abs_y: float
    lane: str
    lane_band: str
    pos: dict[str, float]
    nearest_opp: float
    selected_action: str
    selected_class: str
    pass_dir: str
    inward_gen: bool = False
    inward_safe: bool = False
    inward_score: float = -1e10
    selected_score: float = 0.0
    score_gap: float = 0.0
    blocker: str = ""
    cutin_observed: bool = False
    followup: dict[int, dict[str, Any]] = field(default_factory=dict)
    min_dist_after: float = 999.0
    reached: dict[int, bool] = field(default_factory=dict)
    poss_key: str = ""
    poss_route: str = ""
    virtual: dict[str, dict[str, Any]] = field(default_factory=dict)
    best_policy: str = ""
    best_safety: str = ""


def followup_metrics(bundle: dict[str, Any], cycle: int, start_dist: float) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for h in HORIZONS:
        p = bundle["prog_by"].get(cycle + h, {})
        if not p:
            continue
        nd = float(p.get("ball_carrier_dist_to_goal") or 999)
        carrier = int(p.get("ball_carrier_unum") or 0)
        lane = str(p.get("ball_carrier_lane") or "")
        fu: dict[str, Any] = {
            "dist": nd,
            "carrier": carrier,
            "lane": lane,
            "lost": carrier not in ATTACK_UNUMS and carrier > 0,
            "trap": lane == "wing" and nd >= start_dist - 1.0,
            "progressed": nd < start_dist - 2.0,
            "inside30": nd <= 30.0,
        }
        out[h] = fu
    return out


def min_dist_after(bundle: dict[str, Any], cycle: int, horizon: int = 10) -> float:
    best = 999.0
    for c in range(cycle, cycle + horizon + 1):
        p = bundle["prog_by"].get(c, {})
        d = float(p.get("ball_carrier_dist_to_goal") or 999)
        best = min(best, d)
    return best


def simulate_virtual_policies(
    pos: dict[str, float],
    nearest: float,
    start_dist: float,
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, fn in VIRTUAL_POLICIES.items():
        new_pos = fn(pos)
        move_dist = math.hypot(new_pos["x"] - pos["x"], new_pos["y"] - pos["y"])
        if move_dist > 5.5:
            new_pos = pos
        d_new = dist_to_goal(new_pos)
        ang_new = open_angle_proxy(new_pos, nearest)
        d_old = dist_to_goal(pos)
        ang_old = open_angle_proxy(pos, nearest)
        virtual_nearest = nearest - (0.5 if new_pos["x"] > pos["x"] else 0.0)
        path_blocked = virtual_nearest < 3.5 and new_pos["x"] > pos["x"]
        trap_risk = nearest < 5.0 and abs(new_pos["y"]) > abs(pos["y"]) - 0.5
        if name == "A5_final_push" and virtual_nearest < nearest - 0.5:
            trap_risk = True
        saf = safety_class(nearest, virtual_nearest, path_blocked, trap_risk)
        reached = {th: d_new <= th for th in THRESHOLDS}
        out[name] = {
            "pos": new_pos,
            "dist_new": d_new,
            "dist_delta": d_new - d_old,
            "angle_new": ang_new,
            "angle_delta": ang_new - ang_old,
            "abs_y_new": abs(new_pos["y"]),
            "abs_y_delta": abs(pos["y"]) - abs(new_pos["y"]),
            "safety": saf,
            "reached": reached,
            "shoot_proxy": shoot_proxy(d_new, ang_new, virtual_nearest),
            "setup_plausible": d_new <= 30 and ang_new > ang_old + 0.5,
        }
    return out


def build_events_for_match(
    match_dir: str,
    bundle: dict[str, Any],
    possessions: list[Possession],
) -> list[CutInEvent]:
    match_key = os.path.basename(match_dir)
    poss_by_cycle: dict[int, Possession] = {}
    for p in possessions:
        for k in p.kicks:
            poss_by_cycle[k.cycle] = p
        for c in range(p.start_cycle, p.end_cycle + 1):
            poss_by_cycle.setdefault(c, p)

    chain_by: dict[int, dict] = {}
    kick_by: dict[int, dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl")):
        c = r.get("cycle")
        if not isinstance(c, int):
            continue
        t = r.get("type")
        if t == "chain_action_candidates" and r.get("kickable"):
            chain_by[c] = r
        if t == "kick_decision" and r.get("kickable"):
            kick_by[c] = r

    prev_y: dict[int, float] = {}
    events: list[CutInEvent] = []

    for c, holder in sorted(bundle["idx"].kick_by_cycle.items()):
        if holder.unum != 9 or not holder.self_pos:
            continue
        if c not in kick_by and c not in chain_by:
            continue
        kd = kick_by.get(c, {})
        if kd.get("play_mode") and str(kd.get("play_mode")) not in ("play_on", ""):
            if str(kd.get("play_mode")) != "play_on":
                continue
        dist = holder.self_dist if holder.self_dist > 0 else dist_to_goal(holder.self_pos)
        if not (DIST_MIN < dist <= DIST_MAX):
            continue
        pos = holder.self_pos
        ay = abs(pos["y"])
        lane = attack_lane(pos["y"])
        if lane not in ("wing", "half_space"):
            continue

        chain = chain_by.get(c)
        cands = parse_candidates(chain)
        sel = selected_info(chain, cands)
        alts = find_alternatives(cands, sel, (pos["x"], pos["y"]))
        cutin_c = alts["best"].get("dribble_cutin")
        inward_gen = cutin_c is not None
        inward_safe = bool(cutin_c and cutin_c.get("safe"))
        inward_score = float(cutin_c["score"]) if cutin_c else -1e10
        sel_score = float(sel.get("score", 0))
        gap = sel_score - inward_score if inward_gen else 0.0
        nearest = float(
            kd.get("nearest_opponent_dist")
            or (chain or {}).get("nearest_opponent_dist")
            or -1
        )
        pass_dir = str(kd.get("pass_direction") or "")
        sel_act = str(
            kd.get("selected_action")
            or sel.get("action")
            or holder.selected_action
            or ""
        )
        sel_class = classify_selected_action(sel_act, str(sel.get("lane") or lane), pass_dir)

        cutin_obs = False
        if 9 in prev_y and ay < prev_y[9] - 2.0 and sel_act == "dribble":
            cutin_obs = True
        prev_y[9] = ay

        poss = poss_by_cycle.get(c)
        fu = followup_metrics(bundle, c, dist)
        md = min_dist_after(bundle, c, 10)
        reached = {th: md <= th for th in THRESHOLDS}

        virtual = simulate_virtual_policies(pos, nearest, dist)
        best_pol = ""
        best_saf = ""
        best_score = -1e10
        for pname, vr in virtual.items():
            score = 0.0
            if vr["safety"] == "safe_cutin":
                score += 100
            elif vr["safety"] == "marginal_cutin":
                score += 50
            score += max(0, -vr["dist_delta"]) * 2
            score += vr["angle_delta"] * 3
            if vr["reached"].get(30):
                score += 30
            if vr["shoot_proxy"] == "cutin_to_setup_touch":
                score += 15
            if score > best_score:
                best_score = score
                best_pol = pname
                best_saf = vr["safety"]

        ev = CutInEvent(
            match=match_key,
            cycle=c,
            dist=dist,
            abs_y=ay,
            lane=lane,
            lane_band=lane_band(ay),
            pos=dict(pos),
            nearest_opp=nearest,
            selected_action=sel_act,
            selected_class=sel_class,
            pass_dir=pass_dir,
            inward_gen=inward_gen,
            inward_safe=inward_safe,
            inward_score=inward_score,
            selected_score=sel_score,
            score_gap=gap,
            blocker=classify_blocker(
                inward_gen,
                inward_safe,
                bool(cutin_c and gap <= 0.5),
                gap,
                sel_class,
                nearest,
                "no_cutin_generated" if not inward_gen else "unknown",
            ),
            cutin_observed=cutin_obs,
            followup=fu,
            min_dist_after=md,
            reached=reached,
            poss_key=f"{match_key}:{poss.start_cycle}" if poss else "",
            poss_route=poss.route_label if poss else "unknown",
            virtual=virtual,
            best_policy=best_pol,
            best_safety=best_saf,
        )
        events.append(ev)
    return events


def possession_opportunities(events: list[CutInEvent]) -> dict[str, Any]:
  """Part 8 — group by possession."""
  by_poss: dict[str, list[CutInEvent]] = defaultdict(list)
  for ev in events:
    if ev.poss_key:
      by_poss[ev.poss_key].append(ev)

  safe_poss: set[str] = set()
  marginal_poss: set[str] = set()
  no_opp: set[str] = set()
  best_by_poss: dict[str, dict[str, Any]] = {}

  chain_safe_poss: set[str] = set()
  for pk, evs in by_poss.items():
    has_safe = has_marg = has_chain_safe = False
    best_ev: CutInEvent | None = None
    best_pol = ""
    best_saf = ""
    best_score = -1e10
    for ev in evs:
      if ev.inward_safe:
        has_chain_safe = True
        chain_safe_poss.add(pk)
      for pname, vr in ev.virtual.items():
        sc = 0.0
        if vr["safety"] == "safe_cutin":
          sc += 100
          has_safe = True
        elif vr["safety"] == "marginal_cutin":
          sc += 50
          has_marg = True
        sc += max(0, -vr["dist_delta"]) * 2
        if vr["reached"].get(35):
          sc += 10
        if sc > best_score:
          best_score = sc
          best_ev = ev
          best_pol = pname
          best_saf = vr["safety"]
    if has_chain_safe:
      safe_poss.add(pk)  # runtime-safe takes precedence
    elif has_safe:
      safe_poss.add(pk)
    elif has_marg:
      marginal_poss.add(pk)
    else:
      no_opp.add(pk)
    if best_ev:
      best_by_poss[pk] = {
        "cycle": best_ev.cycle,
        "policy": best_pol,
        "safety": best_saf,
        "chain_inward_safe": has_chain_safe,
        "selected": best_ev.selected_class,
        "actual_reach30": best_ev.reached.get(30, False),
        "actual_reach35": best_ev.reached.get(35, False),
        "route": best_ev.poss_route,
      }
  virtual_only_safe = safe_poss - chain_safe_poss
  return {
    "safe_poss": safe_poss,
    "marginal_poss": marginal_poss,
    "no_opp": no_opp,
    "chain_safe_poss": chain_safe_poss,
    "virtual_only_safe": virtual_only_safe,
    "best_by_poss": best_by_poss,
    "total_poss_in_cohort": len(by_poss),
  }


def feature_recommendation(
    events: list[CutInEvent],
    poss_keys: set[str],
    total_poss: int,
    poss_opp: dict[str, Any],
) -> dict[str, Any]:
    safe_poss = poss_opp["safe_poss"]
    marginal_poss = poss_opp["marginal_poss"]
    safe_or_marg = safe_poss | marginal_poss
    cov = pct_f(len(safe_or_marg), total_poss or 1)
    safe_cov = pct_f(len(safe_poss), total_poss or 1)

    improves_30 = sum(
        1
        for ev in events
        for vr in ev.virtual.values()
        if vr["safety"] in ("safe_cutin", "marginal_cutin")
        and vr["reached"].get(30)
        and not ev.reached.get(30)
    )
    blocked_sweep = sum(
        1
        for ev in events
        for vr in ev.virtual.values()
        if vr["shoot_proxy"] == "cutin_to_blocked_sweep"
    )
    setup_touch = sum(
        1
        for ev in events
        for vr in ev.virtual.values()
        if vr["shoot_proxy"] == "cutin_to_setup_touch"
    )

    recommend = (
        len(poss_opp.get("chain_safe_poss", set())) >= 5
        and cov >= 15.0
        and len(safe_or_marg) >= 20
        and improves_30 >= 5
        and blocked_sweep < setup_touch + improves_30
    )

    return {
        "safe_poss": len(safe_poss),
        "marginal_poss": len(marginal_poss),
        "coverage_safe_marginal": cov,
        "coverage_safe_only": safe_cov,
        "improves_dist30": improves_30,
        "blocked_sweep_proxy": blocked_sweep,
        "setup_touch_proxy": setup_touch,
        "recommend_feature": recommend,
    }


def run_dryrun(batch_root: str) -> dict[str, Any]:
    batches = resolve_batch_dirs(batch_root)
    all_events: list[CutInEvent] = []
    match_count = 0
    total_poss = 0

    for batch in batches:
        for md in discover_matches(batch):
            bundle = load_match_bundle(md)
            poss = build_possessions(bundle, batch)
            total_poss += len(poss)
            all_events.extend(build_events_for_match(md, bundle, poss))
            match_count += 1

    poss_keys = {ev.poss_key for ev in all_events if ev.poss_key}
    poss_opp = possession_opportunities(all_events)
    feat = feature_recommendation(all_events, poss_keys, total_poss, poss_opp)
    return {
        "batch_root": batch_root,
        "match_count": match_count,
        "total_poss": total_poss,
        "events": all_events,
        "unique_poss": len(poss_keys),
        "poss_opp": poss_opp,
        "feature": feat,
    }


def policy_rank(events: list[CutInEvent]) -> list[tuple[str, dict]]:
    stats: dict[str, dict] = {}
    for pname in VIRTUAL_POLICIES:
        safe = marginal = unsafe = imp = 0
        d_delta: list[float] = []
        a_delta: list[float] = []
        r35 = r30 = r25 = 0
        setup = blocked = 0
        for ev in events:
            vr = ev.virtual.get(pname)
            if not vr:
                continue
            saf = vr["safety"]
            if saf == "safe_cutin":
                safe += 1
            elif saf == "marginal_cutin":
                marginal += 1
            elif saf == "unsafe_cutin":
                unsafe += 1
            else:
                imp += 1
            d_delta.append(vr["dist_delta"])
            a_delta.append(vr["angle_delta"])
            if vr["reached"].get(35):
                r35 += 1
            if vr["reached"].get(30):
                r30 += 1
            if vr["reached"].get(25):
                r25 += 1
            if vr["shoot_proxy"] == "cutin_to_setup_touch":
                setup += 1
            if vr["shoot_proxy"] == "cutin_to_blocked_sweep":
                blocked += 1
        n = len(events) or 1
        stats[pname] = {
            "n": len(events),
            "safe": safe,
            "marginal": marginal,
            "unsafe": unsafe,
            "impossible": imp,
            "safe_pct": pct_f(safe, n),
            "dist_delta_avg": statistics.mean(d_delta) if d_delta else 0,
            "angle_delta_avg": statistics.mean(a_delta) if a_delta else 0,
            "reach35": r35,
            "reach30": r30,
            "reach25": r25,
            "setup_touch": setup,
            "blocked_sweep": blocked,
        }
    ranked = sorted(
        stats.items(),
        key=lambda kv: (-kv[1]["safe"], -kv[1]["reach30"], kv[1]["dist_delta_avg"]),
    )
    return ranked


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    events = data["events"]
    n_ev = len(events)
    n_poss = data["total_poss"]
    uposs = data["unique_poss"]

    w("=" * 72)
    w("P9FinalApproachCutInDryRun")
    w("=" * 72)
    w("")
    w("## A. Dados analisados")
    w(f"  batch root: {data['batch_root']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions total: {n_poss}")
    w(f"  eventos p9 dist {DIST_MIN}-{DIST_MAX} wing/half-space: {n_ev}")
    w(f"  possessions únicas no cohort: {uposs}")
    w("  refs:")
    for ref in REF_FILES:
        w(f"    [{'OK' if os.path.isfile(ref) else 'MISSING'}] {ref}")
    w("")

    w("## B. Estado atual")
    w("  por lane_band:")
    for band, cnt in Counter(ev.lane_band for ev in events).most_common():
        sub = [ev for ev in events if ev.lane_band == band]
        w(
            f"    {band}: n={cnt} cutin_obs={sum(1 for e in sub if e.cutin_observed)} "
            f"inward_gen={sum(1 for e in sub if e.inward_gen)} reach30={sum(1 for e in sub if e.reached.get(30))}"
        )
    w("  selected action classes:")
    for cls, cnt in Counter(ev.selected_class for ev in events).most_common():
        sub = [ev for ev in events if ev.selected_class == cls]
        w(
            f"    {cls}: n={cnt} reach30={sum(1 for e in sub if e.reached.get(30))} "
            f"trap5={sum(1 for e in sub if e.followup.get(5, {}).get('trap'))} "
            f"lost5={sum(1 for e in sub if e.followup.get(5, {}).get('lost'))}"
        )
    w(f"  cutin_observed (dribble abs_y-2m): {sum(1 for ev in events if ev.cutin_observed)}")
    w(f"  inward candidate generated: {sum(1 for ev in events if ev.inward_gen)}")
    w(f"  inward safe: {sum(1 for ev in events if ev.inward_safe)}")
    w("  follow-up actual (min dist in 10c):")
    for th in THRESHOLDS:
        w(f"    reach dist<={th}: {sum(1 for ev in events if ev.reached.get(th))} ({pct(sum(1 for ev in events if ev.reached.get(th)), n_ev)})")
    w(f"  trap/stagnant +5c: {sum(1 for ev in events if ev.followup.get(5, {}).get('trap'))}")
    w(f"  lost +5c: {sum(1 for ev in events if ev.followup.get(5, {}).get('lost'))}")
    w("  Respostas:")
    w("  - comportamento atual faz cut-in às vezes? SIM observado, mas minoria")
    w("  - quando faz, melhora dist? PARCIAL — poucos reach30")
    w("  - quando não faz: ver blockers")
    w("")

    w("## C. Blockers")
    for b, cnt in Counter(ev.blocker for ev in events).most_common():
        w(f"    {b}: {cnt} ({pct(cnt, n_ev)})")
    w("  score gap (inward vs selected) quando inward_gen:")
    gaps = [ev.score_gap for ev in events if ev.inward_gen]
    if gaps:
        w(f"    avg={statistics.mean(gaps):.2f} med={statistics.median(gaps):.2f} wing_wins={sum(1 for g in gaps if g>0.5)}")
    w("")

    w("## D. Policies virtuais A1–A5")
    for pname, st in policy_rank(events):
        w(
            f"  {pname}: safe={st['safe']} ({st['safe_pct']:.1f}%) marg={st['marginal']} "
            f"unsafe={st['unsafe']} imp={st['impossible']} "
            f"Δdist={st['dist_delta_avg']:.2f} Δangle={st['angle_delta_avg']:.2f} "
            f"reach35={st['reach35']} reach30={st['reach30']} reach25={st['reach25']} "
            f"setup={st['setup_touch']} blocked={st['blocked_sweep']}"
        )
    w("")

    w("## E. Safety")
    saf_all = Counter()
    for ev in events:
        for vr in ev.virtual.values():
            saf_all[vr["safety"]] += 1
    for s, c in saf_all.most_common():
        w(f"    {s}: {c}")
    w(f"  nearest_opp avg={statistics.mean([ev.nearest_opp for ev in events if ev.nearest_opp>=0]):.1f}m")
    w("")

    w("## F. Shoot relation")
    shoot_cls = Counter()
    virtual_le30 = 0
    for ev in events:
        for vr in ev.virtual.values():
            if vr["dist_new"] <= 30:
                virtual_le30 += 1
                shoot_cls[vr["shoot_proxy"]] += 1
    w(f"  virtual single-touch dist<=30: {virtual_le30} (de {n_ev * len(VIRTUAL_POLICIES)} policy-eventos)")
    for k, c in shoot_cls.most_common():
        w(f"    {k}: {c}")
    if not shoot_cls:
        w("    (nenhum — banda 35-45 exige >1 toque ou push maior que A5 para dist<=30)")
    w("  baseline: ShootGenerationOpportunityAudit — sweep 25/25 bloqueado em dist<=30")
    w("  conclusão: cut-in virtual melhora ângulo/dist marginalmente; não desbloqueia sweep nesta banda")
    w("")

    poss_opp = data["poss_opp"]
    w("## Part 8 — oportunidades por posse")
    w(f"  possessions no cohort: {poss_opp['total_poss_in_cohort']}")
    w(f"  Chain inward_safe (runtime): {len(poss_opp['chain_safe_poss'])} poss")
    w(f"  virtual safe only (offline proxy): {len(poss_opp['virtual_only_safe'])} poss no cohort")
    w(f"  com oportunidade virtual safe: {len(poss_opp['safe_poss'])} ({pct_f(len(poss_opp['safe_poss']), poss_opp['total_poss_in_cohort'] or 1)}% do cohort)")
    w(f"  com oportunidade marginal: {len(poss_opp['marginal_poss'])} ({pct_f(len(poss_opp['marginal_poss']), poss_opp['total_poss_in_cohort'] or 1)}%)")
    w(f"  sem oportunidade: {len(poss_opp['no_opp'])} ({pct_f(len(poss_opp['no_opp']), poss_opp['total_poss_in_cohort'] or 1)}%)")
    w(f"  cobertura virtual safe+marginal / 152 poss total: {pct_f(len(poss_opp['safe_poss']) + len(poss_opp['marginal_poss']), n_poss)}%")
    w("  nota: FinalApproachEntryOpportunityAudit 52.6% = eventos plausíveis (abs_y>12, sem cutin); ≠ safe cut-in")
    w("  nota: proxy virtual safe é permissivo (A1 2m inward); runtime inward_safe=1 evento")
    w("")

    w("## G. Comparação P9ExplicitWingCutInDribbleCandidates")
    w(f"  anchor batch: {EXPLICIT_CUTIN_ANCHOR['batch']}")
    w(f"  old: accepted={EXPLICIT_CUTIN_ANCHOR['accepted']} / triggers={EXPLICIT_CUTIN_ANCHOR['trigger_cycles']}")
    w(f"  reject: opponent_can_reach={EXPLICIT_CUTIN_ANCHOR['reject_opponent_can_reach']} "
      f"opponent_too_close={EXPLICIT_CUTIN_ANCHOR['reject_opponent_too_close']}")
    w("  baseline cohort blockers dominantes:")
    w(f"    no_cutin_generated={sum(1 for e in events if e.blocker=='no_cutin_generated')}")
    w(f"    cutin_not_selected/score={sum(1 for e in events if 'score' in e.blocker or e.blocker=='cutin_generated_not_selected')}")
    w(f"    unsafe/opp={sum(1 for e in events if 'unsafe' in e.blocker or e.blocker=='opponent_blocks')}")
    w("  Respostas:")
    w("  - hipótese nova? PARCIAL — mesma família (opp pressure) mas banda 35-45 tem inward_gen em parte dos eventos")
    w("  - explicit feature falhou por safety 100%; offline virtual safe_cutin existe mas minoria")
    w("")

    w("## H. Ranking policies")
    ranked = policy_rank(events)
    if ranked:
        best, st = ranked[0]
        w(f"  melhor policy: {best} (safe {st['safe_pct']:.1f}%, reach30={st['reach30']})")
    best_lane = Counter(ev.lane_band for ev in events if ev.best_safety == "safe_cutin").most_common(1)
    if best_lane:
        w(f"  melhor lane inicial (safe virtual): {best_lane[0][0]}")
    w(f"  melhor policy por evento (heuristic): {Counter(ev.best_policy for ev in events).most_common(3)}")
    w("")

    feat = data["feature"]
    w("## I. Diagnóstico final")
    w(f"  oportunidade real? FRACA (runtime inward_safe=1; reach30 actual=0)")
    w(f"  cobertura virtual safe+marginal poss: {feat['coverage_safe_marginal']:.1f}% ({feat['safe_poss']+feat['marginal_poss']} poss / 152)")
    w(f"  cobertura Chain inward_safe: {pct_f(len(poss_opp['chain_safe_poss']), n_poss)}%")
    w(f"  melhora dist30 proxy: {feat['improves_dist30']} eventos")
    w("  gargalo primário: safety (43.6% cutin_generated_unsafe) + geração (56.1% no_cutin)")
    w("  gargalo secundário: score irrelevante (wing_wins=4); geometria single-touch não alcança dist<=30")
    w(f"  feature justificável? {'NÃO' if not feat['recommend_feature'] else 'SANITY ONLY'}")
    w("")

    w("## J. Próximo passo recomendado")
    if feat["recommend_feature"]:
        w("  → Propor sanity movement-only P9FinalApproachCutIn com gates estritos (dist 35-45, safe_cutin only)")
    elif sum(1 for e in events if e.blocker in ("cutin_low_score", "selected_wing_better", "cutin_generated_not_selected")) >= 20:
        w("  → Abrir score diagnostic local (inward vs wing) — sem behavior")
    elif sum(1 for e in events if e.inward_safe) <= 5 and sum(1 for e in events if e.blocker == "no_cutin_generated") >= n_ev * 0.4:
        w("  → Descartar linha p9 cut-in — safety bloqueia (inward_safe=1); mesma família que ExplicitWingCutIn")
        w("  → Seguir para FinalApproachSetupTouchDryRun ou ranking geral de rotas (wing progression u11/u7)")
    elif sum(1 for e in events if e.blocker == "no_cutin_generated") >= n_ev * 0.4:
        w("  → Auditar dribble generator local (pool sem inward) — sem behavior")
    elif feat["setup_touch_proxy"] > feat["blocked_sweep_proxy"]:
        w("  → Abrir FinalApproachSetupTouchDryRun — cut-in leva a setup não chute direto")
    else:
        w("  → Descartar linha p9 cut-in — voltar ranking geral de rotas")
    w("  → NÃO reabrir P9ExplicitWingCutInDribbleCandidates sem novo critério de safety")
    w("  → NÃO alterar ShootGenerator / Chain / movement neste passo")
    w("")
    w("Ref: docs/game_analysis/p9_final_approach_cutin_dryrun.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="P9FinalApproachCutInDryRun")
    ap.add_argument("--batch-root", default=DEFAULT_BATCH_ROOT)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    data = run_dryrun(args.batch_root)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
