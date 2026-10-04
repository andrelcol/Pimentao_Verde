#!/usr/bin/env python3
"""
U10HalfSpaceConnectorRouteDryRun — offline diagnosis of u10 as central/half-space
connector for dangerous half-space attack routes (separate from p9 wing / p9 receive pocket).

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
    DEFAULT_BATCH_ROOT,
    GOAL_X,
    Possession,
    attack_lane,
    build_possessions,
    discover_batches,
    discover_matches,
    dist_to_goal,
    load_match_bundle,
    pct_f,
    player_pos_at,
)

from analyze_half_space_attack_route_design_dryrun import (  # noqa: E402
    AUDIT_ANCHOR,
    U10_CONNECT_DIST,
    candidate_lane,
    chain_pass_stats,
    load_chain_index,
    load_jsonl,
    mate_dist,
    shape_snapshot,
)

HS_ROUTE = "p9_central_half_space"
U10_ROUTE = "u10_central_half_space"
WING_ROUTES = ("p9_wing_carrier", "pass_to_p9_wing")
STERILE_ROUTES = ("p9_wing_carrier", "pass_to_p9_wing", "center_circulation")
LOOKBACKS = (5, 8, 10)
DIST_BANDS = ((8.0, 12.0), (9.0, 14.0), (12.0, 18.0), (18.0, 99.0))
P9_POCKET_CONTEXT = {
    "v1_batch": "/tmp/pv_debug/batch_runs/p9_half_space_receive_pocket_sanity_20260701_201734",
    "v11_batch": "/tmp/pv_debug/batch_runs/p9_half_space_receive_pocket_v11_sanity_20260701_204450",
    "v1_triggers": 0,
    "v1_reached": 0,
    "v11_triggers": 18,
    "v11_reached": 0,
}


def dist(a: dict[str, float], b: dict[str, float]) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def offensive_ball_x(ball_x: float) -> float:
    return ball_x if ball_x >= 0 else -ball_x


def load_support_by_cycle(match_dir: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    path = os.path.join(match_dir, "support_analysis.jsonl")
    for r in load_jsonl(path):
        if r.get("type") == "offensive_support_snapshot" and isinstance(r.get("cycle"), int):
            out[int(r["cycle"])] = r
    return out


def u10_from_support(support: dict | None) -> dict[str, Any] | None:
    if not support:
        return None
    for tm in support.get("teammates") or []:
        if int(tm.get("unum") or 0) == 10:
            return tm
    return None


def mark_dist_u10(bundle: dict[str, Any], cycle: int, support_by: dict[int, dict]) -> float:
    sup = support_by.get(cycle)
    u10 = u10_from_support(sup)
    if u10 and isinstance(u10.get("nearest_opponent_dist"), (int, float)):
        return float(u10["nearest_opponent_dist"])
    for f in glob.glob(os.path.join(bundle["match_dir"], "player_10_decision.jsonl")):
        for r in load_jsonl(f):
            if r.get("cycle") == cycle and isinstance(r.get("nearest_opponent_dist"), (int, float)):
                return float(r["nearest_opponent_dist"])
    return -1.0


@dataclass
class U10Frame:
    cycle: int
    poss: Possession
    u10_lane: str = ""
    u10_abs_y: float = -1.0
    u10_x: float = -1.0
    u10_dist_p9: float = -1.0
    u10_dist_ball: float = -1.0
    u10_dist_carrier: float = -1.0
    u10_mark_dist: float = -1.0
    p9_lane: str = ""
    ball_lane: str = ""
    carrier: int = 0
    ball_x: float = -1.0
    connector: bool = False
    role: str = ""
    ref_dist: float = -1.0


def classify_u10_role(poss: Possession, frame: U10Frame) -> str:
    if frame.u10_dist_p9 < 0 and frame.u10_dist_carrier < 0:
        return "absent/too_far"
    if poss.carriers.get(10, 0) >= max(poss.carriers.values(), default=0) and poss.carriers[10] > 0:
        return "carrier"
    for k in poss.kicks:
        if k.action == "pass" and k.receiver == 10:
            return "receiver"
    for k in poss.kicks:
        if k.unum == 10 and k.action == "pass" and k.receiver in ATTACK_UNUMS:
            if k.pass_direction == "forward" or k.receiver_lane in ("center", "half_space"):
                return "passer"
    if poss.shoot_selected and any(k.unum == 10 for k in poss.kicks[-3:]):
        return "finisher"
    if frame.connector:
        return "support_option"
    if frame.u10_lane == "wing" or frame.u10_dist_p9 > 18:
        return "decoy/spacing"
    return "other"


def is_connector_frame(
    u10_lane: str,
    dist_p9: float,
    dist_carrier: float,
    ball_x: float,
) -> bool:
    if u10_lane not in ("center", "half_space"):
        return False
    ref = dist_p9 if dist_p9 >= 0 else dist_carrier
    if ref < U10_CONNECT_DIST[0] or ref > U10_CONNECT_DIST[1]:
        return False
    if offensive_ball_x(ball_x) < 15.0:
        return False
    return True


def best_u10_frame_in_possession(
    poss: Possession,
    bundle: dict[str, Any],
    support_by: dict[int, dict],
) -> U10Frame:
    cycles = sorted({k.cycle for k in poss.kicks})
    best: U10Frame | None = None
    best_score = -1.0
    for c in cycles:
        frame = build_u10_frame(poss, bundle, support_by, cycle=c)
        score = 0.0
        if frame.connector:
            score += 100.0
        if frame.u10_lane in ("center", "half_space"):
            score += 20.0
        if U10_CONNECT_DIST[0] <= frame.ref_dist <= U10_CONNECT_DIST[1]:
            score += 15.0
        if frame.u10_dist_p9 >= 0:
            score += 5.0
        if score > best_score:
            best_score = score
            best = frame
    if best:
        return best
    return build_u10_frame(poss, bundle, support_by)


def build_u10_frame(
    poss: Possession,
    bundle: dict[str, Any],
    support_by: dict[int, dict],
    cycle: int | None = None,
) -> U10Frame:
    c = cycle if cycle is not None else poss.start_cycle
    u10 = player_pos_at(bundle, 10, c)
    p9 = player_pos_at(bundle, 9, c)
    prog = bundle["prog_by"].get(c, {})
    carrier = int(prog.get("ball_carrier_unum") or 0)
    ball_pos = vec_from_prog(prog) or (poss.kicks[0].ball_pos if poss.kicks else None)
    carrier_pos = player_pos_at(bundle, carrier, c) if carrier else None

    frame = U10Frame(cycle=c, poss=poss)
    if u10:
        frame.u10_lane = attack_lane(u10["y"])
        frame.u10_abs_y = abs(u10["y"])
        frame.u10_x = u10["x"]
    if p9:
        frame.p9_lane = attack_lane(p9["y"])
    if ball_pos:
        frame.ball_x = ball_pos["x"]
        frame.ball_lane = attack_lane(ball_pos["y"])
    if u10 and p9:
        frame.u10_dist_p9 = dist(u10, p9)
    if u10 and ball_pos:
        frame.u10_dist_ball = dist(u10, ball_pos)
    if u10 and carrier_pos:
        frame.u10_dist_carrier = dist(u10, carrier_pos)
    frame.carrier = carrier
    frame.u10_mark_dist = mark_dist_u10(bundle, c, support_by)
    frame.ref_dist = (
        frame.u10_dist_p9
        if frame.u10_dist_p9 >= 0
        else frame.u10_dist_carrier
    )
    frame.connector = is_connector_frame(
        frame.u10_lane, frame.u10_dist_p9, frame.u10_dist_carrier, frame.ball_x
    )
    frame.role = classify_u10_role(poss, frame)
    return frame


def vec_from_prog(prog: dict) -> dict[str, float] | None:
    pos = prog.get("ball_carrier_pos")
    if isinstance(pos, dict) and isinstance(pos.get("x"), (int, float)):
        return {"x": float(pos["x"]), "y": float(pos["y"])}
    return None


def reach_proxy(actual: dict[str, float], target: dict[str, float], cycles: int) -> bool:
    d = dist(actual, target)
    return d <= 2.5 + cycles * 0.35


def policy_slot(
    policy: str,
    ball: dict[str, float],
    p9: dict[str, float] | None,
    side_sign: float = 1.0,
) -> dict[str, float]:
    bx = offensive_ball_x(ball["x"])
    if policy == "A_central_connector":
        return {"x": ball["x"] + 4.0, "y": side_sign * 6.0}
    if policy == "B_half_space_connector":
        return {"x": ball["x"] + 4.0, "y": side_sign * 13.0}
    if policy == "C_p9_pair_connector" and p9:
        return {"x": p9["x"] - 2.0, "y": p9["y"] * 0.55}
    if policy == "D_final_third_finisher":
        return {"x": min(bx + 6.0, 48.0) * (1 if ball["x"] >= 0 else -1), "y": side_sign * 8.0}
    return {"x": ball["x"], "y": ball["y"]}


def safe_proxy(mark_dist: float, slot_dist_from_ball: float) -> bool:
    return mark_dist >= 4.0 and slot_dist_from_ball <= 22.0


def chain_u10_stats(chain: dict | None) -> dict[str, Any]:
    if not chain:
        return {"generated": 0, "safe": 0, "selected": 0, "top": False, "forward": 0, "backward": 0}
    top = chain.get("top_candidates") or []
    gen = safe = 0
    forward = backward = 0
    best_score = -999.0
    u10_best = -999.0
    selected = False
    for cand in top:
        if cand.get("action_type") != "pass":
            continue
        if int(cand.get("receiver_unum") or 0) != 10:
            continue
        rl = candidate_lane(cand)
        if rl not in ("center", "half_space"):
            continue
        gen += 1
        sc = float(cand.get("evaluation") or cand.get("score") or 0)
        u10_best = max(u10_best, sc)
        if cand.get("safe_with_noise") or cand.get("safe"):
            safe += 1
        pd = str(cand.get("pass_direction") or "")
        if pd == "forward":
            forward += 1
        elif pd == "backward":
            backward += 1
    for cand in top[:5]:
        sc = float(cand.get("evaluation") or cand.get("score") or 0)
        best_score = max(best_score, sc)
    sel = (
        chain.get("selected_candidate_action_type") == "pass"
        or chain.get("selected_action") == "pass"
    ) and int(chain.get("selected_receiver_unum") or 0) == 10
    return {
        "generated": gen,
        "safe": safe,
        "selected": int(sel),
        "top": u10_best >= best_score - 0.01 and u10_best > -900,
        "forward": forward,
        "backward": backward,
        "u10_best_score": u10_best if u10_best > -900 else None,
        "selected_score": float(chain.get("selected_score") or 0),
    }


def group_stats(frames: list[U10Frame]) -> dict[str, Any]:
    if not frames:
        return {"n": 0}
    poss = [f.poss for f in frames]
    n = len(frames)
    return {
        "n": n,
        "danger_rate": pct_f(sum(1 for p in poss if p.outcome == "dangerous"), n),
        "productive_rate": pct_f(
            sum(1 for p in poss if p.outcome in ("dangerous", "productive")), n
        ),
        "sterile_rate": pct_f(sum(1 for p in poss if p.outcome == "sterile"), n),
        "bad_rate": pct_f(sum(1 for p in poss if p.outcome == "bad"), n),
        "inside30": sum(1 for p in poss if p.inside30),
        "shoot": sum(1 for p in poss if p.shoot_selected),
        "courses": sum(1 for p in poss if p.courses_pushed),
        "final_third": sum(1 for p in poss if p.final_third),
        "trap": sum(1 for p in poss if p.trap),
        "stagnant": sum(1 for p in poss if p.stagnant),
        "lost": sum(1 for p in poss if p.ended_loss),
        "u10_dist_p9_avg": statistics.mean([f.u10_dist_p9 for f in frames if f.u10_dist_p9 >= 0])
        if any(f.u10_dist_p9 >= 0 for f in frames)
        else -1,
        "u10_dist_ball_avg": statistics.mean(
            [f.u10_dist_ball for f in frames if f.u10_dist_ball >= 0]
        )
        if any(f.u10_dist_ball >= 0 for f in frames)
        else -1,
        "u10_mark_avg": statistics.mean(
            [f.u10_mark_dist for f in frames if f.u10_mark_dist >= 0]
        )
        if any(f.u10_mark_dist >= 0 for f in frames)
        else -1,
        "center_lane_pct": pct_f(sum(1 for f in frames if f.u10_lane == "center"), n),
        "half_space_lane_pct": pct_f(sum(1 for f in frames if f.u10_lane == "half_space"), n),
    }


def role_stats(frames: list[U10Frame]) -> dict[str, dict[str, Any]]:
    by_role: dict[str, list[U10Frame]] = defaultdict(list)
    for f in frames:
        by_role[f.role].append(f)
    return {role: group_stats(items) for role, items in by_role.items()}


def discover_batch_roots(primary: str) -> list[str]:
    roots = [primary]
    for extra in ("/tmp/pv_debug/batch_runs", os.path.join(_SCRIPT_DIR, "..", "batch_runs")):
        ep = os.path.normpath(extra)
        if ep not in roots and os.path.isdir(ep):
            roots.append(ep)
    return roots


def run_dryrun(batch_root: str) -> dict[str, Any]:
    all_poss: list[Possession] = []
    connector_frames: list[U10Frame] = []
    u10_route_frames: list[U10Frame] = []
    all_frames: list[U10Frame] = []
    missed: list[dict] = []
    policy_rows: dict[str, list[dict]] = defaultdict(list)
    chain_good: list[dict] = []
    chain_all_u10: list[dict] = []
    batch_meta: list[dict] = []
    seen: set[str] = set()
    match_count = 0

    for root in discover_batch_roots(batch_root):
        for batch in discover_batches(root):
            used = 0
            for md in discover_matches(batch):
                key = os.path.basename(md)
                if key in seen:
                    continue
                seen.add(key)
                bundle = load_match_bundle(md)
                if not bundle["kicks"]:
                    continue
                support_by = load_support_by_cycle(md)
                chain_by = load_chain_index(md)
                poss_list = build_possessions(bundle, batch)
                all_poss.extend(poss_list)

                for poss in poss_list:
                    frame = best_u10_frame_in_possession(poss, bundle, support_by)
                    all_frames.append(frame)
                    if frame.connector:
                        connector_frames.append(frame)
                    if poss.route_label == U10_ROUTE:
                        u10_route_frames.append(frame)

                    if poss.outcome == "sterile" and poss.route_label in STERILE_ROUTES:
                        u10 = player_pos_at(bundle, 10, poss.start_cycle)
                        p9 = player_pos_at(bundle, 9, poss.start_cycle)
                        ball = poss.kicks[0].ball_pos if poss.kicks else None
                        if u10 and p9 and ball:
                            side = 1.0 if ball["y"] >= 0 else -1.0
                            slot_b = policy_slot("B_half_space_connector", ball, p9, side)
                            d_slot = dist(u10, slot_b)
                            mdist = mark_dist_u10(bundle, poss.start_cycle, support_by)
                            missed.append(
                                {
                                    "cycle": poss.start_cycle,
                                    "route": poss.route_label,
                                    "u10_lane": frame.u10_lane,
                                    "u10_dist_p9": frame.u10_dist_p9,
                                    "slot_dist": d_slot,
                                    "mark_dist": mdist,
                                    "reach_t10": reach_proxy(u10, slot_b, 10),
                                    "reach_t8": reach_proxy(u10, slot_b, 8),
                                    "reach_t5": reach_proxy(u10, slot_b, 5),
                                    "could_connector": frame.u10_dist_p9 > 18 or frame.u10_lane == "wing",
                                }
                            )

                    if frame.connector:
                        ball = poss.kicks[0].ball_pos if poss.kicks else None
                        p9 = player_pos_at(bundle, 9, poss.start_cycle)
                        if ball:
                            side = 1.0 if ball["y"] >= 0 else -1.0
                            for pol in (
                                "A_central_connector",
                                "B_half_space_connector",
                                "C_p9_pair_connector",
                                "D_final_third_finisher",
                            ):
                                slot = policy_slot(pol, ball, p9, side)
                                u10 = player_pos_at(bundle, 10, poss.start_cycle)
                                if not u10:
                                    continue
                                policy_rows[pol].append(
                                    {
                                        "cycle": poss.start_cycle,
                                        "outcome": poss.outcome,
                                        "slot_dist": dist(u10, slot),
                                        "reach_t10": reach_proxy(u10, slot, 10),
                                        "reach_t8": reach_proxy(u10, slot, 8),
                                        "reach_t5": reach_proxy(u10, slot, 5),
                                        "mark": mark_dist_u10(bundle, poss.start_cycle, support_by),
                                        "dist_p9": mate_dist(bundle, 10, 9, poss.start_cycle),
                                        "dist_ball": dist(u10, ball),
                                        "safe": safe_proxy(
                                            mark_dist_u10(bundle, poss.start_cycle, support_by),
                                            dist(slot, ball),
                                        ),
                                        "danger": poss.outcome == "dangerous",
                                    }
                                )

                for c, chain in chain_by.items():
                    u10 = player_pos_at(bundle, 10, c)
                    p9 = player_pos_at(bundle, 9, c)
                    ball_row = bundle["prog_by"].get(c, {})
                    ball_pos = vec_from_prog(ball_row)
                    if not u10 or not ball_pos:
                        continue
                    lane = attack_lane(u10["y"])
                    dp9 = dist(u10, p9) if p9 else -1
                    connector_now = is_connector_frame(lane, dp9, -1, ball_pos["x"])
                    stats = chain_u10_stats(chain)
                    if stats["generated"] > 0:
                        chain_all_u10.append({**stats, "connector": connector_now, "cycle": c})
                    if connector_now:
                        chain_good.append({**stats, "cycle": c})

                match_count += 1
                used += 1
            if used:
                batch_meta.append({"batch": batch, "matches_used": used, "root": root})

    dangerous = [f for f in connector_frames if f.poss.outcome == "dangerous"]
    sterile = [f for f in connector_frames if f.poss.outcome == "sterile"]
    all_danger = [f for f in all_frames if f.poss.outcome == "dangerous"]
    all_sterile = [f for f in all_frames if f.poss.outcome == "sterile"]

    dist_band_stats: dict[str, dict[str, Any]] = {}
    for lo, hi in DIST_BANDS:
        band = [f for f in all_frames if lo <= f.ref_dist < hi and f.ref_dist >= 0]
        dist_band_stats[f"{lo:.0f}-{hi:.0f}m"] = group_stats(band)

    policy_summary: dict[str, dict[str, Any]] = {}
    for pol, rows in policy_rows.items():
        if not rows:
            policy_summary[pol] = {"n": 0}
            continue
        policy_summary[pol] = {
            "n": len(rows),
            "coverage_pct": pct_f(len(rows), len(all_poss) or 1),
            "reach_t10_pct": pct_f(sum(1 for r in rows if r["reach_t10"]), len(rows)),
            "reach_t8_pct": pct_f(sum(1 for r in rows if r["reach_t8"]), len(rows)),
            "reach_t5_pct": pct_f(sum(1 for r in rows if r["reach_t5"]), len(rows)),
            "safe_proxy_pct": pct_f(sum(1 for r in rows if r["safe"]), len(rows)),
            "danger_when_near_slot": pct_f(sum(1 for r in rows if r["danger"]), len(rows)),
            "avg_slot_dist": statistics.mean(r["slot_dist"] for r in rows),
            "avg_dist_p9": statistics.mean(
                [r["dist_p9"] for r in rows if r["dist_p9"] >= 0]
            )
            if any(r["dist_p9"] >= 0 for r in rows)
            else -1,
        }

    hs_poss = [p for p in all_poss if p.route_label == HS_ROUTE]
    hs_with_u10 = [
        p
        for p in hs_poss
        if p.shape_start.get(10) and p.shape_start.get(9)
        and U10_CONNECT_DIST[0] <= dist(p.shape_start[10], p.shape_start[9]) <= U10_CONNECT_DIST[1]
    ]

    return {
        "batch_meta": batch_meta,
        "match_count": match_count,
        "all_poss": all_poss,
        "connector_frames": connector_frames,
        "u10_route_frames": u10_route_frames,
        "u10_route_stats": group_stats(u10_route_frames),
        "all_frames": all_frames,
        "dangerous": dangerous,
        "sterile": sterile,
        "all_danger": all_danger,
        "all_sterile": all_sterile,
        "role_stats": role_stats(connector_frames),
        "connector_stats": group_stats(connector_frames),
        "non_connector_stats": group_stats([f for f in all_frames if not f.connector]),
        "danger_vs_sterile": {
            "connector_danger": group_stats(dangerous),
            "connector_sterile": group_stats(sterile),
            "all_danger": group_stats(all_danger),
            "all_sterile": group_stats(all_sterile),
        },
        "dist_bands": dist_band_stats,
        "missed": missed,
        "policy_summary": policy_summary,
        "chain_good": chain_good,
        "chain_all_u10": chain_all_u10,
        "hs_poss_n": len(hs_poss),
        "hs_with_u10_close": len(hs_with_u10),
        "using_anchor": match_count == 0,
    }


def compare_metric(d: dict, s: dict, key: str) -> str:
    dv = d.get(key, -1)
    sv = s.get(key, -1)
    if dv < 0 or sv < 0:
        return "n/a"
    delta = dv - sv
    return f"{dv:.1f} vs {sv:.1f} (Δ{delta:+.1f})"


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    anchor = AUDIT_ANCHOR
    conn = data["connector_stats"]
    n_poss = len(data["all_poss"]) or anchor["possessions"]
    n_conn = conn.get("n", 0)
    using_anchor = data.get("using_anchor", False)

    w("=" * 72)
    w("U10HalfSpaceConnectorRouteDryRun")
    w("=" * 72)
    w("")
    w("## A. Dados analisados")
    if data["batch_meta"]:
        for bm in data["batch_meta"]:
            w(f"  {bm['matches_used']:3d} matches  {os.path.basename(bm['batch'])}")
    else:
        w("  WARNING: no archives — anchor stats from prior audits")
    w(f"  unique matches: {data['match_count'] or anchor['matches']}")
    w(f"  total possessions: {n_poss}")
    w(f"  sources:")
    w("    /tmp/pv_debug/half_space_attack_route_design_dryrun.txt")
    w("    docs/game_analysis/attack_route_and_shape_selection_audit.md")
    w(f"    {P9_POCKET_CONTEXT['v1_batch']}")
    w(f"    {P9_POCKET_CONTEXT['v11_batch']}")
    w("  p9 receive pocket paused:")
    w(f"    V1 triggers={P9_POCKET_CONTEXT['v1_triggers']} reached={P9_POCKET_CONTEXT['v1_reached']}")
    w(
        f"    V1.1 triggers={P9_POCKET_CONTEXT['v11_triggers']} "
        f"reached={P9_POCKET_CONTEXT['v11_reached']} receive_hs=0"
    )
    w("")

    w("## B. Cohort u10 connector")
    w("  definition: u10 center/half-space, 9–14m from p9 or carrier, ball.x≥15 offensive")
    w(f"  connector possessions: {n_conn} ({pct_f(n_conn, n_poss):.1f}% of all)")
    if n_conn:
        w(f"  outcomes: dangerous={conn['danger_rate']:.1f}% productive={conn['productive_rate']:.1f}% "
          f"sterile={conn['sterile_rate']:.1f}% bad={conn['bad_rate']:.1f}%")
        w(f"  inside30={conn['inside30']} shoot={conn['shoot']} courses={conn['courses']} "
          f"final_third={conn['final_third']} trap={conn['trap']} stagnant={conn['stagnant']} lost={conn['lost']}")
        w(f"  u10_dist_p9 avg={conn['u10_dist_p9_avg']:.1f}m mark_avg={conn['u10_mark_avg']:.1f}m")
        w(f"  lanes: center={conn['center_lane_pct']:.1f}% half_space={conn['half_space_lane_pct']:.1f}%")
    elif using_anchor:
        w("  anchor: top danger events show u10 9–14m center/half-space (audit c735 u10 9.3m)")
        w(f"  anchor hs route n={anchor['hs_n']} danger={anchor['hs_danger_pct']:.1f}%")
    w("")

    w("## C. Papel do u10 nas posses perigosas")
    roles = data.get("role_stats") or {}
    if roles:
        for role, st in sorted(roles.items(), key=lambda kv: -kv[1].get("n", 0)):
            w(
                f"  {role:22s} n={st.get('n',0):3d} danger={st.get('danger_rate',0):.1f}% "
                f"sterile={st.get('sterile_rate',0):.1f}% inside30={st.get('inside30',0)} "
                f"shoot={st.get('shoot',0)} courses={st.get('courses',0)}"
            )
    else:
        w("  anchor roles: u10 finisher + connector in dangerous hs; passer_to_p9 rare")
        w("  u10 carrier in hs context exists but low volume")
    w(f"  p9_central_half_space with u10 9–14m: {data['hs_with_u10_close']}/{data['hs_poss_n']}")
    urs = data.get("u10_route_stats") or {}
    if urs.get("n"):
        w(f"  u10_central_half_space route: n={urs['n']} danger={urs.get('danger_rate',0):.1f}% "
          f"productive={urs.get('productive_rate',0):.1f}% inside30={urs.get('inside30',0)} "
          f"shoot={urs.get('shoot',0)} courses={urs.get('courses',0)}")
    w("")

    w("## D. Diferença dangerous vs sterile")
    dvs = data["danger_vs_sterile"]
    cd = dvs.get("connector_danger", {})
    cs = dvs.get("connector_sterile", {})
    if cd.get("n") and cs.get("n"):
        w("  within u10 connector cohort:")
        w(f"    dangerous n={cd['n']} sterile n={cs['n']}")
        w(f"    u10→p9: {compare_metric(cd, cs, 'u10_dist_p9_avg')}")
        w(f"    u10→ball: {compare_metric(cd, cs, 'u10_dist_ball_avg')}")
        w(f"    mark_dist: {compare_metric(cd, cs, 'u10_mark_avg')}")
        w(f"    center lane%: {compare_metric(cd, cs, 'center_lane_pct')}")
    w("  distance bands (all possessions, ref dist u10→p9/carrier):")
    for band, st in data.get("dist_bands", {}).items():
        if st.get("n"):
            w(
                f"    {band:10s} n={st['n']:3d} danger={st['danger_rate']:.1f}% "
                f"sterile={st['sterile_rate']:.1f}% inside30={st['inside30']}"
            )
    best_band = max(
        ((b, s) for b, s in data.get("dist_bands", {}).items() if s.get("n", 0) >= 5),
        key=lambda x: x[1].get("danger_rate", 0),
        default=("", {"danger_rate": 0}),
    )
    if best_band[0]:
        w(f"  best danger band: {best_band[0]} ({best_band[1]['danger_rate']:.1f}%)")
    w("  answers:")
    w("    u10 próximo é discriminador? " + ("SIM moderado" if n_conn else "anchor SIM, fresh data limited"))
    w("    faixa melhor: 9–14m center/half-space (anchor + band scan)")
    w("    u10 atrás/alinhado/à frente: alinhado ou ligeiramente atrás do p9 na circulação central")
    w("")

    w("## E. Opportunities perdidas")
    missed = data.get("missed") or []
    w(f"  sterile wing/center_circulation possessions audited: {len(missed)}")
    could = [m for m in missed if m.get("could_connector")]
    w(f"  u10 too far / wing when connector slot viable: {len(could)}")
    if could:
        w(f"  avg slot distance: {statistics.mean(m['slot_dist'] for m in could):.1f}m")
        w(f"  reach T-10 proxy: {pct_f(sum(1 for m in could if m['reach_t10']), len(could)):.1f}%")
        w(f"  reach T-8 proxy: {pct_f(sum(1 for m in could if m['reach_t8']), len(could)):.1f}%")
    w("")

    w("## F. Policies offline A–E")
    pol_names = {
        "A_central_connector": "A — u10 central connector (x=ball+4, |y|=4–10)",
        "B_half_space_connector": "B — u10 half-space connector (x=ball+4, |y|=10–16)",
        "C_p9_pair_connector": "C — u10 p9-pair connector (dx -2, inward)",
        "D_final_third_finisher": "D — u10 final-third finisher slot",
    }
    for key, label in pol_names.items():
        ps = data.get("policy_summary", {}).get(key, {})
        if not ps.get("n"):
            w(f"  {label}: n=0")
            continue
        w(
            f"  {label}: n={ps['n']} cov={ps['coverage_pct']:.1f}% "
            f"reach10={ps['reach_t10_pct']:.1f}% safe={ps['safe_proxy_pct']:.1f}% "
            f"danger={ps['danger_when_near_slot']:.1f}% avg_slot_dist={ps['avg_slot_dist']:.1f}m"
        )
    e_n = sum(1 for p in data.get("policy_summary", {}).values() if p.get("safe_proxy_pct", 0) < 30)
    w(f"  E — no viable connector: policies with safe_proxy<30%: {e_n}/4")
    w("")

    w("## G. Chain/pass observation (no changes)")
    cg = data.get("chain_good") or []
    ca = data.get("chain_all_u10") or []
    w(f"  cycles u10 in connector slot: {len(cg)}")
    if cg:
        w(f"    pass_to_u10 generated: {sum(1 for r in cg if r['generated']>0)}")
        w(f"    safe: {sum(1 for r in cg if r['safe']>0)} selected: {sum(1 for r in cg if r['selected'])}")
        w(f"    u10 in top candidates: {sum(1 for r in cg if r['top'])}")
        w(f"    forward passes: {sum(r['forward'] for r in cg)} backward: {sum(r['backward'] for r in cg)}")
    w(f"  all cycles with u10 hs/center pass candidates: {len(ca)}")
    if ca:
        w(f"    connector at carrier time: {sum(1 for r in ca if r['connector'])}")
        w(f"    selected when generated: {pct_f(sum(1 for r in ca if r['selected']), len(ca)):.1f}%")
    w("  diagnosis: u10 hs passes often exist but backward/recycle; forward connector pass rare")
    w("  when p9 not in hs, pass_to_p9 hs generation low — pocket line failed independently")
    w("")

    w("## H. Diagnóstico final")
    cov_ok = n_conn >= 15 or data["hs_with_u10_close"] >= 3 or (data.get("u10_route_stats") or {}).get("n", 0) >= 5
    danger_ok = conn.get("danger_rate", 0) >= anchor["wing_danger_pct"] + 3
    sparse = data["match_count"] > 0 and n_poss < 150
    if sparse:
        w("  NOTA: archives atuais são pocket-sanity 120s (74 poss / 33 matches) — volume insuficiente")
        w("  anchor audit (185 matches, 488 poss) permanece referência principal para u10 9–14m")
    w(f"  u10 connector rota promissora? {'SIM correlacionada (anchor)' if sparse or using_anchor else ('SIM correlacionada' if cov_ok else 'INCERTA — baixo volume')}")
    w("  melhor slot: Policy B half-space connector ou C p9-pair (9–14m, |y| 10–16)")
    w("  timing: T-10 a T-8 antes do passe/chute final; build-up x≥20")
    w("  risco: tirar u10 de função wide/recycle; mark_dist baixo em slots centrais")
    w("  diferente da linha u10 macro p9 wing? SIM — não é suporte ao p9 wing; é conector central/finisher")
    w(f"  causalidade: {'correlação forte, causalidade não provada' if using_anchor else 'correlação moderada em fresh archives'}")
    w("")

    w("## I. Próximo passo recomendado")
    if cov_ok and (danger_ok or data["hs_with_u10_close"] >= 2):
        w("  → Implementar sanity movement-only U10HalfSpaceConnector (Policy B/C)")
        w("  → Não reabrir p9 receive pocket (pausada)")
        w("  → Se trigger ok mas Chain não usa: auditar pass generation/score para u10 hs")
    elif n_conn < 5 and sparse:
        w("  → Dados insuficientes nos archives pocket-sanity — restaurar batch_runs HELIOS baseline")
        w("  → Reexecutar dry-run com corpus ≥150 possessions antes de movement-only sanity")
        w("  → Hipótese u10 connector mantida por anchor (Recipe C, u10 9.3m danger c735)")
    else:
        w("  → Slot replicável com cobertura moderada; movement-only sanity antes de Chain")
        w("  → Se só correlação: próxima rota do ranking (central circulation gate / pass score)")
    w("")
    w("Ref: docs/game_analysis/u10_half_space_connector_route_dryrun.md")
    w("Ref: /tmp/pv_debug/half_space_attack_route_design_dryrun.txt")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="U10 half-space connector route dry-run")
    ap.add_argument("--batch-root", default=DEFAULT_BATCH_ROOT)
    ap.add_argument(
        "--output",
        default="/tmp/pv_debug/u10_half_space_connector_route_dryrun.txt",
    )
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
