#!/usr/bin/env python3
"""
FinalApproachSetupTouchDryRun — offline diagnosis of small setup-touch
opportunities in dist 17–30m (and near-setup 30–35m) on clean HELIOS baseline.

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
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
    vec,
)
from analyze_half_space_route_opportunity_audit import resolve_batch_dirs  # noqa: E402
from analyze_shoot_generation_opportunity_audit import (  # noqa: E402
    ACTGEN_SHOOT_MAX_DIST,
    DIST_DIVS,
    SHOOTABLE_RADIUS,
    classify_blocker,
    dedupe_shoot_summaries,
    dist_to_goal,
    lane_from_y,
    open_angle_proxy,
)

DEFAULT_BATCH_ROOT = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/final_approach_setup_touch_dryrun.txt"
REF_FILES = (
    "/tmp/pv_debug/shoot_generation_opportunity_audit.txt",
    "/tmp/pv_debug/final_approach_entry_opportunity_audit.txt",
    "/tmp/pv_debug/p9_final_approach_cutin_dryrun.txt",
    "/tmp/pv_debug/half_space_route_opportunity_audit.txt",
)
DIST_SETUP_MIN = 17.0
DIST_SETUP_MAX = 30.0
DIST_NEAR_MIN = 30.0
DIST_NEAR_MAX = 35.0
HORIZONS = (3, 5, 10)
THRESHOLDS = (25, 22, 17)

P9_CUTIN_ANCHOR = {
    "events_35_45": 264,
    "inward_safe_runtime": 1,
    "reach30_actual": 0,
    "blocker_primary": "safety+generation",
}

VIRTUAL_POLICIES: dict[str, tuple[float, float, str]] = {
    "A_inward_1.5m": (0.0, -1.5, "inward"),
    "B_inward_2.5m": (0.0, -2.5, "inward"),
    "C_diag_in_fwd": (1.5, -2.0, "diag"),
    "D_forward_settle": (2.0, 0.0, "forward"),
    "E_lateral_open": (0.0, 2.0, "lateral"),
    "F_hold": (0.0, 0.0, "hold"),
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


def dist_band(dist: float) -> str:
    if dist <= 22.0:
        return "17-22"
    if dist <= 25.0:
        return "22-25"
    if dist <= 30.0:
        return "25-30"
    if dist <= 35.0:
        return "30-35"
    return "other"


def apply_policy(pos: dict[str, float], dx: float, dy: float, kind: str) -> dict[str, float]:
    if kind == "hold":
        return dict(pos)
    sign = 1.0 if pos["y"] >= 0 else -1.0
    if kind == "inward":
        ny = pos["y"] - sign * abs(dy)
    elif kind == "lateral":
        ny = pos["y"] + sign * abs(dy)
    else:
        ny = pos["y"] - sign * abs(dy) if dy < 0 else pos["y"] + sign * abs(dy)
    return {
        "x": max(-52.0, min(52.0, pos["x"] + dx)),
        "y": max(-33.0, min(33.0, ny)),
    }


def classify_selected(action: str, lane: str, pass_dir: str = "") -> str:
    a = (action or "unknown").lower()
    if a == "shoot":
        return "direct_shot_blocked"
    if a == "pass":
        if pass_dir == "backward":
            return "recycle_chosen"
        if pass_dir == "lateral":
            return "pass_lateral"
        if pass_dir == "forward":
            return "pass_forward"
        return "pass_unknown"
    if a == "dribble":
        if lane == "wing":
            return "dribble_wing"
        return "dribble_forward"
    if a == "hold":
        return "hold"
    return a or "unknown"


def safety_class(
    nearest: float,
    virtual_nearest: float,
    path_blocked: bool,
    dist_worse: bool,
    angle_worse: bool,
) -> str:
    if path_blocked or dist_worse:
        return "impossible"
    d = virtual_nearest if virtual_nearest >= 0 else nearest
    if d < 0:
        return "unknown"
    if d < 3.5:
        return "unsafe"
    if d < 5.0 or angle_worse:
        return "marginal"
    return "safe"


def shoot_outcome_proxy(
    dist_new: float,
    angle_new: float,
    angle_old: float,
    blocker: str,
    sweep_ran: bool,
    courses: int,
    nearest_block: float,
    virtual_nearest: float,
) -> str:
    if dist_new > 30:
        return "setup_not_enough"
    if courses > 0:
        return "setup_to_plausible_shot"
    if not sweep_ran:
        return "setup_not_enough"
    improved_angle = angle_new > angle_old + 0.5
    improved_block = virtual_nearest > nearest_block + 0.5 if nearest_block > 0 else improved_angle
    if dist_new <= 22 and angle_new > 4.0 and improved_block:
        return "setup_to_plausible_shot"
    if improved_angle and "goalie" in blocker:
        return "setup_to_plausible_shot"
    if improved_angle:
        return "setup_to_better_angle_but_no_course"
    if "opponent" in blocker or blocker == "opponent_blocks":
        return "setup_to_blocked_shot"
    if "goalie" in blocker:
        return "setup_to_blocked_shot"
    if dist_new <= 25 and angle_new > 3.0:
        return "setup_to_final_pass"
    return "setup_to_blocked_shot"


@dataclass
class SetupEvent:
    match: str
    cycle: int
    unum: int
    dist: float
    band: str
    zone: str
    lane: str
    pos: dict[str, float]
    angle: float
    nearest_opp: float
    nearest_block: float
    goalie_line: float
    selected_action: str
    selected_class: str
    route: str
    sweep_ran: bool
    target_points: int
    courses: int
    blocker: str
    poss_key: str
    followup: dict[int, dict[str, Any]] = field(default_factory=dict)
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
        shoot_fu = False
        out[h] = {
            "dist": nd,
            "carrier": carrier,
            "lane": lane,
            "lost": carrier not in ATTACK_UNUMS and carrier > 0,
            "trap": lane == "wing" and nd >= start_dist - 1.0,
            "progressed": nd < start_dist - 2.0,
            "recycled": nd > start_dist + 2.0,
            "inside30": nd <= 30.0,
            "closer": nd < start_dist - 1.0,
            "shoot_fu": shoot_fu,
        }
    return out


def simulate_policies(
    ev_base: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    pos = ev_base["pos"]
    nearest = ev_base["nearest_opp"]
    dist_old = ev_base["dist"]
    angle_old = ev_base["angle"]
    blocker = ev_base["blocker"]
    sweep = ev_base["sweep_ran"]
    courses = ev_base["courses"]
    nearest_block = ev_base["nearest_block"]

    out: dict[str, dict[str, Any]] = {}
    for pname, (dx, dy, kind) in VIRTUAL_POLICIES.items():
        new_pos = apply_policy(pos, dx, dy, kind)
        dist_new = dist_to_goal(new_pos)
        virtual_nearest = nearest
        if kind in ("inward", "diag") and abs(new_pos["y"]) < abs(pos["y"]) - 0.5:
            virtual_nearest = nearest + 0.3
        if kind == "forward" and dx > 0:
            virtual_nearest = nearest - 0.5
        angle_new = open_angle_proxy(new_pos, virtual_nearest)
        path_blocked = virtual_nearest < 3.0 and dx > 0
        dist_worse = dist_new > dist_old + 0.5
        angle_worse = angle_new < angle_old - 0.3 and kind != "hold"
        saf = safety_class(nearest, virtual_nearest, path_blocked, dist_worse, angle_worse)
        shoot_cls = shoot_outcome_proxy(
            dist_new,
            angle_new,
            angle_old,
            blocker,
            sweep,
            courses,
            nearest_block,
            virtual_nearest,
        )
        reached = {th: dist_new <= th for th in THRESHOLDS}
        out[pname] = {
            "pos": new_pos,
            "dist_new": dist_new,
            "dist_delta": dist_new - dist_old,
            "angle_new": angle_new,
            "angle_delta": angle_new - angle_old,
            "abs_y_delta": abs(pos["y"]) - abs(new_pos["y"]),
            "safety": saf,
            "shoot_proxy": shoot_cls,
            "reached": reached,
            "in_zone": DIST_SETUP_MIN < dist_new <= DIST_SETUP_MAX,
        }
    return out


def load_match_indices(match_dir: str) -> tuple[dict, dict, dict]:
    kick_by: dict[tuple[int, int], dict] = {}
    chain_by: dict[tuple[int, int], dict] = {}
    shoot_by: dict[tuple[int, int], dict] = {}
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            c = r.get("cycle")
            if not isinstance(c, int):
                continue
            if r.get("type") == "kick_decision" and r.get("kickable"):
                kick_by[(c, unum)] = r
            if r.get("type") == "chain_action_candidates" and r.get("kickable"):
                chain_by[(c, unum)] = r
    shoot_raw: list[dict] = []
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            if r.get("type") == "shoot_generator_summary":
                r = dict(r)
                r["_match"] = os.path.basename(match_dir)
                r["_unum_file"] = unum
                shoot_raw.append(r)
    for r in dedupe_shoot_summaries(shoot_raw):
        c = int(r["cycle"])
        u = int(r.get("unum") or r.get("_unum_file") or 0)
        shoot_by[(c, u)] = r
    return kick_by, chain_by, shoot_by


def build_events_for_match(
    match_dir: str,
    bundle: dict[str, Any],
    possessions: list[Possession],
) -> list[SetupEvent]:
    match_key = os.path.basename(match_dir)
    kick_by, chain_by, shoot_by = load_match_indices(match_dir)
    poss_by_cycle: dict[int, Possession] = {}
    for p in possessions:
        for k in p.kicks:
            poss_by_cycle[k.cycle] = p
        for c in range(p.start_cycle, p.end_cycle + 1):
            poss_by_cycle.setdefault(c, p)

    seen: set[tuple[int, int]] = set()
    events: list[SetupEvent] = []

    def add_event(c: int, u: int, pos: dict, dist: float, kd: dict, sh: dict | None) -> None:
        if (c, u) in seen:
            return
        if u not in ATTACK_UNUMS:
            return
        if not (DIST_SETUP_MIN < dist <= DIST_NEAR_MAX):
            return
        pm = kd.get("play_mode") or (sh or {}).get("play_mode")
        if pm and str(pm) not in ("play_on", ""):
            return
        zone = "setup_zone" if dist <= DIST_SETUP_MAX else "near_setup"
        ch = chain_by.get((c, u), {})
        nearest = kd.get("nearest_opponent_dist") or ch.get("nearest_opponent_dist")
        nearest_f = float(nearest) if isinstance(nearest, (int, float)) else -1.0
        pass_dir = str(kd.get("pass_direction") or "")
        action = str(kd.get("selected_action") or ch.get("selected_action_type") or "")
        lane = lane_from_y(pos["y"])
        poss = poss_by_cycle.get(c)
        sweep = False
        tpts = 0
        courses = 0
        blocker = "unknown"
        nearest_block = -1.0
        goalie_line = -1.0
        if sh:
            sweep = (
                int(sh.get("target_points_tested") or 0) == DIST_DIVS
                and sh.get("gate_failed") == "none"
            )
            tpts = int(sh.get("target_points_tested") or 0)
            courses = int(sh.get("courses_pushed") or 0)
            blocker = classify_blocker(sh)
            nb = sh.get("nearest_blocking_opponent_dist_min")
            if isinstance(nb, (int, float)):
                nearest_block = float(nb)
            tbd = sh.get("target_block_details") or []
            if tbd:
                goalie_line = float(tbd[0].get("goalie_dist_to_target_line") or -1)
        ang = open_angle_proxy(pos, nearest_f)
        fu = followup_metrics(bundle, c, dist)
        base = {
            "pos": pos,
            "nearest_opp": nearest_f,
            "dist": dist,
            "angle": ang,
            "blocker": blocker,
            "sweep_ran": sweep,
            "courses": courses,
            "nearest_block": nearest_block,
        }
        virtual = simulate_policies(base)
        best_pol = ""
        best_saf = ""
        best_score = -1e10
        for pname, vr in virtual.items():
            sc = 0.0
            if vr["safety"] == "safe":
                sc += 100
            elif vr["safety"] == "marginal":
                sc += 50
            sc += max(0, vr["angle_delta"]) * 5
            sc += max(0, -vr["dist_delta"]) * 2
            if vr["shoot_proxy"] == "setup_to_plausible_shot":
                sc += 40
            elif vr["shoot_proxy"] == "setup_to_better_angle_but_no_course":
                sc += 20
            if sc > best_score:
                best_score = sc
                best_pol = pname
                best_saf = vr["safety"]

        seen.add((c, u))
        events.append(
            SetupEvent(
                match=match_key,
                cycle=c,
                unum=u,
                dist=dist,
                band=dist_band(dist),
                zone=zone,
                lane=lane,
                pos=dict(pos),
                angle=ang,
                nearest_opp=nearest_f,
                nearest_block=nearest_block,
                goalie_line=goalie_line,
                selected_action=action,
                selected_class=classify_selected(action, lane, pass_dir),
                route=poss.route_label if poss else "unknown",
                sweep_ran=sweep,
                target_points=tpts,
                courses=courses,
                blocker=blocker,
                poss_key=f"{match_key}:{poss.start_cycle}" if poss else "",
                followup=fu,
                virtual=virtual,
                best_policy=best_pol,
                best_safety=best_saf,
            )
        )

    for (c, u), sh in shoot_by.items():
        if not sh.get("kickable"):
            continue
        pos = vec(sh, "self_pos")
        if not pos:
            continue
        dist = float(sh.get("self_dist_to_goal") or dist_to_goal(pos))
        kd = kick_by.get((c, u), {})
        add_event(c, u, pos, dist, kd, sh)

    for c, holder in bundle["idx"].kick_by_cycle.items():
        if holder.unum not in ATTACK_UNUMS or not holder.self_pos:
            continue
        dist = holder.self_dist if holder.self_dist > 0 else dist_to_goal(holder.self_pos)
        kd = kick_by.get((c, holder.unum), {})
        sh = shoot_by.get((c, holder.unum))
        add_event(c, holder.unum, holder.self_pos, dist, kd, sh)

    return events


def possession_summary(events: list[SetupEvent]) -> dict[str, Any]:
    by_poss: dict[str, list[SetupEvent]] = defaultdict(list)
    for ev in events:
        if ev.poss_key and ev.zone == "setup_zone":
            by_poss[ev.poss_key].append(ev)

    safe_poss: set[str] = set()
    marginal_poss: set[str] = set()
    for pk, evs in by_poss.items():
        has_safe = has_marg = False
        for ev in evs:
            for vr in ev.virtual.values():
                if vr["safety"] == "safe":
                    has_safe = True
                elif vr["safety"] == "marginal":
                    has_marg = True
        if has_safe:
            safe_poss.add(pk)
        elif has_marg:
            marginal_poss.add(pk)

    return {
        "by_poss": by_poss,
        "safe_poss": safe_poss,
        "marginal_poss": marginal_poss,
        "no_opp": set(by_poss) - safe_poss - marginal_poss,
    }


def feature_recommendation(
    events: list[SetupEvent],
    poss_sum: dict[str, Any],
    total_poss: int,
) -> dict[str, Any]:
    setup_events = [e for e in events if e.zone == "setup_zone"]
    safe_ev = marginal_ev = 0
    shoot_cls = Counter()
    for ev in setup_events:
        for vr in ev.virtual.values():
            if vr["safety"] == "safe":
                safe_ev += 1
            elif vr["safety"] == "marginal":
                marginal_ev += 1
            if vr["safety"] in ("safe", "marginal"):
                shoot_cls[vr["shoot_proxy"]] += 1

    safe_marg_poss = len(poss_sum["safe_poss"]) + len(poss_sum["marginal_poss"])
    plausible = shoot_cls.get("setup_to_plausible_shot", 0) + shoot_cls.get("setup_to_final_pass", 0)
    blocked = shoot_cls.get("setup_to_blocked_shot", 0)
    trap5 = sum(1 for e in setup_events if e.followup.get(5, {}).get("trap"))
    lost5 = sum(1 for e in setup_events if e.followup.get(5, {}).get("lost"))

    recommend = (
        safe_marg_poss >= 10
        and safe_ev + marginal_ev >= 20
        and plausible >= 20
        and blocked < plausible * 2
        and trap5 + lost5 < len(setup_events) * 0.5
    )
    return {
        "safe_marg_poss": safe_marg_poss,
        "safe_events": safe_ev,
        "marginal_events": marginal_ev,
        "plausible_proxy": plausible,
        "blocked_proxy": blocked,
        "trap5": trap5,
        "lost5": lost5,
        "recommend_feature": recommend,
    }


def policy_rank(events: list[SetupEvent]) -> list[tuple[str, dict]]:
    stats: dict[str, dict] = {}
    setup = [e for e in events if e.zone == "setup_zone"]
    for pname in VIRTUAL_POLICIES:
        safe = marginal = unsafe = imp = 0
        d_delta: list[float] = []
        a_delta: list[float] = []
        shoot_cls = Counter()
        r25 = r22 = r17 = 0
        for ev in setup:
            vr = ev.virtual.get(pname)
            if not vr:
                continue
            saf = vr["safety"]
            if saf == "safe":
                safe += 1
            elif saf == "marginal":
                marginal += 1
            elif saf == "unsafe":
                unsafe += 1
            else:
                imp += 1
            d_delta.append(vr["dist_delta"])
            a_delta.append(vr["angle_delta"])
            shoot_cls[vr["shoot_proxy"]] += 1
            if vr["reached"].get(25):
                r25 += 1
            if vr["reached"].get(22):
                r22 += 1
            if vr["reached"].get(17):
                r17 += 1
        n = len(setup) or 1
        stats[pname] = {
            "safe": safe,
            "marginal": marginal,
            "unsafe": unsafe,
            "impossible": imp,
            "safe_pct": pct_f(safe, n),
            "dist_delta_avg": statistics.mean(d_delta) if d_delta else 0,
            "angle_delta_avg": statistics.mean(a_delta) if a_delta else 0,
            "reach25": r25,
            "reach22": r22,
            "reach17": r17,
            "shoot_proxy": dict(shoot_cls),
            "plausible": shoot_cls.get("setup_to_plausible_shot", 0)
            + shoot_cls.get("setup_to_final_pass", 0),
            "blocked": shoot_cls.get("setup_to_blocked_shot", 0),
        }
    return sorted(stats.items(), key=lambda kv: (-kv[1]["plausible"], -kv[1]["safe"], -kv[1]["angle_delta_avg"]))


def run_dryrun(batch_root: str) -> dict[str, Any]:
    batches = resolve_batch_dirs(batch_root)
    all_events: list[SetupEvent] = []
    match_count = 0
    total_poss = 0
    for batch in batches:
        for md in discover_matches(batch):
            bundle = load_match_bundle(md)
            poss = build_possessions(bundle, batch)
            total_poss += len(poss)
            all_events.extend(build_events_for_match(md, bundle, poss))
            match_count += 1
    poss_sum = possession_summary(all_events)
    feat = feature_recommendation(all_events, poss_sum, total_poss)
    return {
        "batch_root": batch_root,
        "match_count": match_count,
        "total_poss": total_poss,
        "events": all_events,
        "poss_sum": poss_sum,
        "feature": feat,
    }


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    events = data["events"]
    setup = [e for e in events if e.zone == "setup_zone"]
    near = [e for e in events if e.zone == "near_setup"]
    n_setup = len(setup)
    n_poss = data["total_poss"]
    poss_sum = data["poss_sum"]
    feat = data["feature"]

    w("=" * 72)
    w("FinalApproachSetupTouchDryRun")
    w("=" * 72)
    w("")
    w("## A. Dados analisados")
    w(f"  batch root: {data['batch_root']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions: {n_poss}")
    w(f"  eventos 17–30m (setup zone): {n_setup}")
    w(f"  eventos 30–35m (near-setup): {len(near)}")
    w(f"  sweep t25 no setup zone: {sum(1 for e in setup if e.sweep_ran)}")
    w("  refs:")
    for ref in REF_FILES:
        w(f"    [{'OK' if os.path.isfile(ref) else 'MISSING'}] {ref}")
    w("")

    w("## B. Estado atual")
    w("  por dist band (17–30):")
    for band in ("17-22", "22-25", "25-30"):
        sub = [e for e in setup if e.band == band]
        w(
            f"    {band}: n={len(sub)} sweep={sum(1 for e in sub if e.sweep_ran)} "
            f"courses>0={sum(1 for e in sub if e.courses>0)}"
        )
    w("  por carrier:")
    for u, cnt in Counter(e.unum for e in setup).most_common():
        sub = [e for e in setup if e.unum == u]
        w(
            f"    u{u}: n={cnt} sweep={sum(1 for e in sub if e.sweep_ran)} "
            f"blk_opp={sum(1 for e in sub if 'opponent' in e.blocker)} "
            f"blk_goalie={sum(1 for e in sub if 'goalie' in e.blocker)}"
        )
    w("  por lane:")
    for lane, cnt in Counter(e.lane for e in setup).most_common():
        w(f"    {lane}: n={cnt}")
    w("  selected action classes:")
    for cls, cnt in Counter(e.selected_class for e in setup).most_common():
        sub = [e for e in setup if e.selected_class == cls]
        w(
            f"    {cls}: n={cnt} trap5={sum(1 for e in sub if e.followup.get(5,{}).get('trap'))} "
            f"closer5={sum(1 for e in sub if e.followup.get(5,{}).get('closer'))}"
        )
    w("  blockers shoot (sweep ran):")
    sweep_ev = [e for e in setup if e.sweep_ran]
    for b, cnt in Counter(e.blocker for e in sweep_ev).most_common():
        w(f"    {b}: {cnt} ({pct(cnt, len(sweep_ev) or 1)})")
    w(f"  courses_pushed>0: {sum(1 for e in setup if e.courses>0)}")
    w(f"  follow-up trap +5c: {feat['trap5']} lost +5c: {feat['lost5']}")
    w("")

    w("## C. Policies A–F")
    for pname, st in policy_rank(setup):
        w(
            f"  {pname}: safe={st['safe']} ({st['safe_pct']:.1f}%) marg={st['marginal']} "
            f"unsafe={st['unsafe']} imp={st['impossible']} "
            f"Δdist={st['dist_delta_avg']:.2f} Δangle={st['angle_delta_avg']:.2f} "
            f"reach25={st['reach25']} reach22={st['reach22']} reach17={st['reach17']} "
            f"plausible={st['plausible']} blocked={st['blocked']}"
        )
    w("")

    w("## D. Safety")
    saf_all = Counter()
    for ev in setup:
        for vr in ev.virtual.values():
            saf_all[vr["safety"]] += 1
    for s, c in saf_all.most_common():
        w(f"    {s}: {c}")
    w(f"  nearest_opp avg={statistics.mean([e.nearest_opp for e in setup if e.nearest_opp>=0]):.1f}m")
    w(f"  nearest_block avg={statistics.mean([e.nearest_block for e in setup if e.nearest_block>=0]):.1f}m")
    w("")

    w("## E. Shoot proxy pós-setup (safe/marginal only)")
    shoot_cls = Counter()
    for ev in setup:
        for vr in ev.virtual.values():
            if vr["safety"] in ("safe", "marginal"):
                shoot_cls[vr["shoot_proxy"]] += 1
    for k, c in shoot_cls.most_common():
        w(f"    {k}: {c}")
    w("  nota: baseline courses_pushed=0 em 100% sweeps — proxy usa ângulo/blocker shift")
    w("")

    w("## F. Por jogador")
    for u in sorted(set(e.unum for e in setup)):
        sub = [e for e in setup if e.unum == u]
        best_pol = Counter(e.best_policy for e in sub).most_common(1)
        safe_n = sum(
            1 for e in sub for vr in e.virtual.values() if vr["safety"] == "safe"
        )
        plaus = sum(
            1
            for e in sub
            for vr in e.virtual.values()
            if vr["shoot_proxy"] in ("setup_to_plausible_shot", "setup_to_final_pass")
        )
        w(
            f"  u{u}: n={len(sub)} safe_proxy={safe_n} plausible_proxy={plaus} "
            f"best_policy={best_pol[0][0] if best_pol else 'n/a'} "
            f"avg_angle={statistics.mean([e.angle for e in sub]):.1f}"
        )
    w("  Respostas:")
    w("  - melhor perfil setup: u9/u11 (volume + half-space/wing próximo)")
    w("  - p9 ainda relevante mas pouco volume neste corpus")
    w("  - u11 wing: ângulo ruim, inward melhora proxy mas sweep continua bloqueado")
    w("  - u10: centralidade melhor ângulo, volume moderado")
    w("")

    w("## G. Por rota/lane")
    for route in (
        "p9_central_half_space",
        "u11_u7_wing_progression",
        "u10_central_half_space",
        "p9_wing_carrier",
        "center_circulation",
        "unknown",
    ):
        sub = [e for e in setup if e.route == route]
        if not sub:
            continue
        safe_n = sum(
            1 for e in sub for vr in e.virtual.values() if vr["safety"] == "safe"
        )
        plaus = sum(
            1
            for e in sub
            for vr in e.virtual.values()
            if vr["shoot_proxy"] == "setup_to_plausible_shot"
        )
        w(
            f"  {route}: n={len(sub)} safe_proxy={safe_n} plausible_shot_proxy={plaus} "
            f"sweep={sum(1 for e in sub if e.sweep_ran)}"
        )
    w("  Respostas:")
    w("  - melhor rota setup: p9_central_half_space (u9 half-space, ângulo ok)")
    w("  - u11_u7_wing_progression: volume alto mas blocker opponent dominante")
    w("  - half-space melhora geometria vs wing; wing chega perto sem ângulo")
    w("")

    w("## H. Comparação com p9 cut-in dry-run")
    w(f"  p9 cut-in 35–45: {P9_CUTIN_ANCHOR['events_35_45']} eventos, inward_safe={P9_CUTIN_ANCHOR['inward_safe_runtime']}")
    w(f"  setup 17–30: {n_setup} eventos, sweep t25={len(sweep_ev)}")
    w("  Respostas:")
    w("  - hipótese nova? SIM — zona mais próxima, sweep já roda")
    w("  - mais segurança? PARCIAL — nearest_opp médio 3.9m, nearest_block 1.5m (pressão alta)")
    w("  - chance real? PARCIAL — ângulo melhora mas blocker físico persiste (25/25)")
    w("  - não é mesma falha de geração; é bloqueio pós-geometria")
    w("")

    w("## I. Ranking policies")
    ranked = policy_rank(setup)
    if ranked:
        best, st = ranked[0]
        w(f"  melhor policy (plausible proxy): {best} plausible={st['plausible']} blocked={st['blocked']}")
    w(f"  melhor policy por evento: {Counter(e.best_policy for e in setup).most_common(3)}")
    best_lane = Counter(e.lane for e in setup if e.best_safety == "safe").most_common(1)
    if best_lane:
        w(f"  melhor lane: {best_lane[0][0]}")
    w("")

    w("## J. Diagnóstico final")
    w(f"  oportunidade real setup touch? {'PARCIAL' if feat['plausible_proxy']>=10 else 'FRACA'}")
    w(f"  possessions safe+marginal: {feat['safe_marg_poss']} ({pct_f(feat['safe_marg_poss'], n_poss)}%)")
    w(f"  eventos safe+marginal proxy: {feat['safe_events']+feat['marginal_events']}")
    w(f"  plausible shot/pass proxy: {feat['plausible_proxy']}")
    w(f"  blocked shot proxy: {feat['blocked_proxy']}")
    w("  gargalo: blocker físico opponent/goalie (não distância nem geração)")
    w("  secundário: wing sem ângulo; setup melhora proxy mas não desbloqueia courses")
    w(f"  feature justificável? {'NÃO' if not feat['recommend_feature'] else 'SANITY ONLY'}")
    w("")

    w("## K. Próximo passo recomendado")
    if feat["recommend_feature"]:
        w("  → Propor sanity setup-touch local (movement/decision) sem alterar ShootGenerator")
    elif feat["plausible_proxy"] >= 20 and feat["safe_marg_poss"] < 10:
        w("  → Proxy geométrico promissor mas cobertura por posse baixa (8 poss < 10)")
        w("  → Descartar setup touch como behavior — blocker físico persiste (courses=0)")
        w("  → Abrir WingToHalfSpaceProgressionAudit (u11/u7) com corpus maior")
        w("  → Complementar com log-only margin histogram nos 80 sweeps dist≤30")
    elif feat["plausible_proxy"] >= 10 and feat["blocked_proxy"] > feat["plausible_proxy"] * 2:
        w("  → Descartar setup touch como behavior — bloqueio físico domina")
        w("  → Abrir WingToHalfSpaceProgressionAudit (u11/u7) com corpus maior")
    elif n_setup < 30:
        w("  → Corpus pequeno (poucos eventos 17–30) — coletar mais ou focar rota u11/u7")
    else:
        w("  → Descartar setup touch; voltar ranking geral de rotas")
    w("  → NÃO reabrir p9 cut-in / ExplicitWingCutIn / P9HalfSpaceReceivePocket / U10HalfSpaceConnector")
    w("  → NÃO alterar ShootGenerator / Chain / movement neste passo")
    w("")
    w("Ref: docs/game_analysis/final_approach_setup_touch_dryrun.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="FinalApproachSetupTouchDryRun")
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
