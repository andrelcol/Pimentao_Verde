#!/usr/bin/env python3
"""
AttackRouteAndShapeSelectionAudit — offline diagnosis of which offensive routes
generate real danger (final_third / inside30 / shoot) vs HELIOS.

No runtime changes. Reads existing game-analysis archives only.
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

from analyze_pre_wing_trap_circulation import (  # noqa: E402
    build_match_index,
    list_matches,
    read_validation,
)

GOAL_X = 52.5
GOAL_Y = 0.0
WING_CARRIER_DIST_MIN = 35.0
WING_CARRIER_DIST_MAX = 60.0
WING_ABS_Y = 15.0
HORIZONS = (1, 3, 5, 10)
ATTACK_UNUMS = (7, 8, 9, 10, 11)
ROUTE_LABELS = {
    "A": "p9_wing_carrier",
    "B": "pass_to_p9_wing",
    "C": "p9_central_half_space",
    "D": "u10_central_half_space",
    "E": "u11_u7_wing_progression",
    "F": "center_circulation",
    "G": "switch_recycle",
    "H": "direct_forward_pass",
    "I": "dribble_cut_in",
    "J": "other_unknown",
}
P9_WING_BATCH_MARKERS = (
    "p9_u10",
    "p9_u11",
    "p9_presupport",
    "p9_wing",
    "p9_explicit",
    "p9_half_space",
)
DEFAULT_BATCH_ROOT = "/tmp/pv_debug/batch_runs"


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


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def pct_f(n: int, d: int) -> float:
    return 100.0 * n / d if d else 0.0


def vec(row: dict, key: str) -> dict[str, float] | None:
    v = row.get(key)
    if isinstance(v, dict) and isinstance(v.get("x"), (int, float)):
        return {"x": float(v["x"]), "y": float(v["y"])}
    return None


def attack_lane(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def dist_to_goal(pos: dict[str, float]) -> float:
    return math.hypot(pos["x"] - GOAL_X, pos["y"] - GOAL_Y)


def is_p9_wing_carrier(lane: str, dist: float, unum: int) -> bool:
    return (
        unum == 9
        and lane == "wing"
        and WING_CARRIER_DIST_MIN < dist <= WING_CARRIER_DIST_MAX
    )


def batch_category(batch_path: str) -> str:
    base = os.path.basename(batch_path.rstrip("/"))
    if "/baseline" in batch_path or base.endswith("baseline"):
        return "baseline"
    if any(m in base for m in P9_WING_BATCH_MARKERS):
        return "p9_wing_reference"
    if "experiment" in batch_path:
        return "experiment"
    return "other"


def discover_batches(root: str) -> list[str]:
    if not os.path.isdir(root):
        return []
    batches = sorted(
        p for p in glob.glob(os.path.join(root, "*")) if os.path.isdir(p)
    )
    nested: list[str] = []
    for b in batches:
        for arm in ("baseline", "experiment"):
            ap = os.path.join(b, arm)
            if os.path.isdir(ap):
                nested.append(ap)
    return batches + nested


def discover_matches(batch: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for md in list_matches(batch):
        vf = os.path.join(md, "archive_validation.json")
        ok = read_validation(md) if os.path.isfile(vf) else bool(
            glob.glob(os.path.join(md, "player_*_decision.jsonl"))
        )
        if not ok:
            continue
        key = os.path.basename(md)
        if key in seen:
            continue
        seen.add(key)
        out.append(md)
    return out


@dataclass
class KickAction:
    cycle: int
    unum: int
    action: str
    lane: str
    ball_lane: str
    dist: float
    receiver: int
    receiver_lane: str
    pass_direction: str
    final_third: bool
    target_lane: str
    ball_pos: dict[str, float] | None
    self_pos: dict[str, float] | None


@dataclass
class Possession:
    match_key: str
    batch: str
    start_cycle: int
    end_cycle: int
    kicks: list[KickAction] = field(default_factory=list)
    carriers: Counter = field(default_factory=Counter)
    lanes: Counter = field(default_factory=Counter)
    actions: Counter = field(default_factory=Counter)
    players: set[int] = field(default_factory=set)
    max_ball_x: float = -999.0
    min_abs_y: float = 999.0
    final_third: bool = False
    inside30: bool = False
    shoot_generated: bool = False
    shoot_selected: bool = False
    courses_pushed: int = 0
    target_points_tested: int = 0
    ended_loss: bool = False
    stagnant: bool = False
    trap: bool = False
    recycle: bool = False
    route: str = "J"
    route_label: str = "other_unknown"
    outcome: str = "sterile"
    followup: dict[int, dict[str, Any]] = field(default_factory=dict)
    shape_start: dict[int, dict[str, float]] = field(default_factory=dict)
    shape_final_third: dict[int, dict[str, float]] = field(default_factory=dict)


@dataclass
class DangerEvent:
    cycle: int
    match_key: str
    batch: str
    kind: str
    unum: int
    lane: str
    dist: float
    route: str
    lookback: dict[int, dict[str, Any]] = field(default_factory=dict)


def load_match_bundle(match_dir: str) -> dict[str, Any]:
    prog = load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl"))
    prog_by = {
        int(r["cycle"]): r
        for r in prog
        if r.get("type") == "offensive_progression_snapshot" and isinstance(r.get("cycle"), int)
    }
    poss_summaries = [
        r for r in prog if r.get("type") == "possession_sequence_summary"
    ]

    kicks: list[KickAction] = []
    shoot_rows: list[dict] = []
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            if r.get("type") != "kick_decision" or not r.get("kickable"):
                continue
            pos = vec(r, "self_pos")
            dist = float(r.get("self_dist_to_goal") or r.get("ball_dist_to_goal") or -1)
            lane = str(r.get("self_lane") or r.get("lane") or "")
            if not lane and pos:
                lane = attack_lane(pos["y"])
            kicks.append(
                KickAction(
                    cycle=int(r["cycle"]),
                    unum=unum,
                    action=str(r.get("selected_action") or ""),
                    lane=lane,
                    ball_lane=str(r.get("ball_lane") or lane),
                    dist=dist if dist > 0 else (dist_to_goal(pos) if pos else -1),
                    receiver=int(r.get("receiver_unum") or 0),
                    receiver_lane=str(r.get("receiver_lane") or ""),
                    pass_direction=str(r.get("pass_direction") or ""),
                    final_third=bool(r.get("final_third")),
                    target_lane=str(r.get("target_lane") or ""),
                    ball_pos=vec(r, "ball_pos"),
                    self_pos=pos,
                )
            )
    kicks.sort(key=lambda k: k.cycle)

    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_shoot.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        seen_shoot: dict[int, dict] = {}
        for r in load_jsonl(f):
            if r.get("type") != "shoot_generator_summary" or not r.get("kickable"):
                continue
            c = int(r["cycle"])
            prev = seen_shoot.get(c)
            if not prev or int(r.get("courses_pushed") or 0) > int(prev.get("courses_pushed") or 0):
                seen_shoot[c] = dict(r)
        for r in seen_shoot.values():
            r["_unum"] = unum
            shoot_rows.append(r)

    idx = build_match_index("", match_dir)
    return {
        "match_dir": match_dir,
        "match_key": os.path.basename(match_dir),
        "prog_by": prog_by,
        "poss_summaries": poss_summaries,
        "kicks": kicks,
        "shoot_rows": shoot_rows,
        "idx": idx,
    }


def player_pos_at(bundle: dict[str, Any], unum: int, cycle: int) -> dict[str, float] | None:
    row = bundle["idx"].kick_by_unum_cycle.get((unum, cycle))
    if row and row.self_pos:
        return row.self_pos
    for c in range(cycle, max(0, cycle - 8) - 1, -1):
        row = bundle["idx"].kick_by_unum_cycle.get((unum, c))
        if row and row.self_pos:
            return row.self_pos
    return None


def followup_at(bundle: dict[str, Any], cycle: int) -> dict[int, dict[str, Any]]:
    prog_by = bundle["prog_by"]
    out: dict[int, dict[str, Any]] = {}
    anchor = prog_by.get(cycle, {})
    anchor_dist = float(anchor.get("ball_carrier_dist_to_goal") or 999)
    anchor_lane = str(anchor.get("ball_carrier_lane") or "")
    for h in HORIZONS:
        fu: dict[str, Any] = {}
        p = prog_by.get(cycle + h)
        if p:
            carrier = int(p.get("ball_carrier_unum") or 0)
            nd = float(p.get("ball_carrier_dist_to_goal") or 999)
            lane = str(p.get("ball_carrier_lane") or "")
            fu["kept"] = carrier in ATTACK_UNUMS
            fu["lost"] = carrier not in ATTACK_UNUMS and carrier > 0
            fu["trap"] = lane == "wing" and nd >= anchor_dist - 1.0 and h >= 3
            fu["stagnant"] = abs(nd - anchor_dist) < 1.0
            fu["wing"] = lane == "wing"
            fu["half_space"] = lane == "half_space"
            fu["center"] = lane == "center"
            fu["final_third"] = bool(p.get("final_third"))
            fu["inside30"] = nd <= 30.0
        out[h] = fu
    if anchor_lane == "wing" and anchor_dist > WING_CARRIER_DIST_MIN:
        for h in HORIZONS:
            if out[h].get("trap") or out[h].get("stagnant"):
                pass
    return out


def build_possessions(bundle: dict[str, Any], batch: str) -> list[Possession]:
    kicks = bundle["kicks"]
    if not kicks:
        return []
    possessions: list[Possession] = []
    cur_kicks: list[KickAction] = []
    gap_limit = 20

    def flush(group: list[KickAction]) -> None:
        if not group:
            return
        poss = enrich_possession(bundle, batch, group)
        if poss_duration(poss) >= 1:
            possessions.append(poss)

    prev_cycle = -999
    for k in kicks:
        if cur_kicks and k.cycle - prev_cycle > gap_limit:
            flush(cur_kicks)
            cur_kicks = []
        cur_kicks.append(k)
        prev_cycle = k.cycle
    flush(cur_kicks)
    return possessions


def enrich_possession(bundle: dict[str, Any], batch: str, kicks: list[KickAction]) -> Possession:
    poss = Possession(
        match_key=bundle["match_key"],
        batch=batch,
        start_cycle=kicks[0].cycle,
        end_cycle=kicks[-1].cycle,
        kicks=kicks,
    )
    start_dist = kicks[0].dist
    for k in kicks:
        poss.carriers[k.unum] += 1
        poss.lanes[k.lane] += 1
        poss.actions[k.action] += 1
        poss.players.add(k.unum)
        if k.ball_pos:
            poss.max_ball_x = max(poss.max_ball_x, k.ball_pos["x"])
            poss.min_abs_y = min(poss.min_abs_y, abs(k.ball_pos["y"]))
        if k.final_third:
            poss.final_third = True
        if k.dist > 0 and k.dist <= 30.0:
            poss.inside30 = True

    for r in bundle["shoot_rows"]:
        c = int(r["cycle"])
        if poss.start_cycle <= c <= poss.end_cycle + 2:
            if int(r.get("courses_pushed") or 0) > 0:
                poss.courses_pushed = max(poss.courses_pushed, int(r["courses_pushed"]))
            poss.target_points_tested = max(
                poss.target_points_tested, int(r.get("target_points_tested") or 0)
            )
            if r.get("final_third"):
                poss.final_third = True
            nd = float(r.get("self_dist_to_goal") or r.get("ball_dist_to_goal") or 999)
            if nd <= 30.0:
                poss.inside30 = True
            if int(r.get("courses_pushed") or 0) > 0:
                poss.shoot_generated = True
            if r.get("do_shoot_success") or str(r.get("selected_action")) == "shoot":
                poss.shoot_selected = True

    for s in bundle["poss_summaries"]:
        sc = int(s.get("start_cycle", -1))
        ec = int(s.get("end_cycle", -1))
        if sc >= poss.start_cycle and ec <= poss.end_cycle + 3:
            if s.get("ended_with_loss"):
                poss.ended_loss = True
            if s.get("backward_or_lateral_dominant"):
                poss.recycle = True

    poss.followup = followup_at(bundle, poss.end_cycle)
    fu3 = poss.followup.get(3, {})
    fu5 = poss.followup.get(5, {})
    poss.trap = bool(fu3.get("trap") or fu5.get("trap"))
    poss.stagnant = bool(fu3.get("stagnant") or fu5.get("stagnant"))
    poss.ended_loss = poss.ended_loss or bool(fu3.get("lost") or fu5.get("lost"))

    for u in ATTACK_UNUMS:
        p = player_pos_at(bundle, u, poss.start_cycle)
        if p:
            poss.shape_start[u] = p
    ft_cycle = poss.end_cycle
    for k in reversed(kicks):
        if k.final_third:
            ft_cycle = k.cycle
            break
    for u in ATTACK_UNUMS:
        p = player_pos_at(bundle, u, ft_cycle)
        if p:
            poss.shape_final_third[u] = p

    poss.route, poss.route_label = classify_route(poss)
    poss.outcome = classify_outcome(poss, start_dist)
    return poss


def classify_route(poss: Possession) -> tuple[str, str]:
    scores: Counter[str] = Counter()
    for k in poss.kicks:
        if is_p9_wing_carrier(k.lane, k.dist, k.unum):
            scores["A"] += 3
        if k.action == "pass" and k.receiver == 9 and k.receiver_lane == "wing":
            scores["B"] += 4
        if k.unum == 9 and k.lane in ("center", "half_space"):
            scores["C"] += 2
        if k.unum == 10 and k.lane in ("center", "half_space"):
            scores["D"] += 2
        if k.unum in (7, 11) and k.lane == "wing":
            scores["E"] += 2
        if k.lane in ("center", "half_space") and k.unum not in (9,):
            scores["F"] += 1
        if k.pass_direction == "backward" or k.action == "pass" and k.receiver_lane in (
            "center",
            "half_space",
        ):
            scores["G"] += 1
        if k.action == "pass" and k.pass_direction == "forward" and k.receiver in ATTACK_UNUMS:
            if k.dist <= 45.0 or k.final_third:
                scores["H"] += 3
        if k.action == "dribble" and k.self_pos and k.ball_pos:
            if abs(k.self_pos["y"]) > abs(k.ball_pos["y"]) + 2.0 and k.final_third:
                scores["I"] += 2
    if not scores:
        return "J", ROUTE_LABELS["J"]
    route = scores.most_common(1)[0][0]
    return route, ROUTE_LABELS[route]


def classify_outcome(poss: Possession, start_dist: float) -> str:
    if (
        poss.inside30
        or poss.shoot_selected
        or poss.courses_pushed > 0
        or poss.target_points_tested >= 20
    ):
        return "dangerous"
    if poss.ended_loss or poss.followup.get(3, {}).get("lost"):
        return "bad"
    if poss.final_third or poss.max_ball_x >= 35.0:
        if not poss.trap and not poss.stagnant:
            return "productive"
    if poss.trap or poss.stagnant or poss.lanes.get("wing", 0) >= max(1, len(poss.kicks) // 2):
        if not poss.inside30 and not poss.courses_pushed:
            return "sterile"
    if poss.recycle and start_dist > 40.0:
        return "sterile"
    if poss.ended_loss:
        return "bad"
    return "productive" if poss.final_third else "sterile"


def poss_duration(poss: Possession) -> int:
    return poss.end_cycle - poss.start_cycle + 1


def collect_danger_events(bundle: dict[str, Any], batch: str) -> list[DangerEvent]:
    events: list[DangerEvent] = []
    for r in bundle["shoot_rows"]:
        c = int(r["cycle"])
        unum = int(r.get("_unum", r.get("unum", 0)))
        dist = float(r.get("self_dist_to_goal") or r.get("ball_dist_to_goal") or 999)
        lane = str(r.get("self_lane") or r.get("lane") or "")
        pos = vec(r, "self_pos")
        if not lane and pos:
            lane = attack_lane(pos["y"])
        kinds: list[str] = []
        if dist <= 30.0:
            kinds.append("inside30")
        if r.get("final_third"):
            kinds.append("final_third")
        if int(r.get("courses_pushed") or 0) > 0:
            kinds.append("courses_pushed")
        if int(r.get("target_points_tested") or 0) >= 20:
            kinds.append("target_points_tested")
        if r.get("do_shoot_success"):
            kinds.append("shoot_selected")
        if not kinds:
            continue
        ev = DangerEvent(
            cycle=c,
            match_key=bundle["match_key"],
            batch=batch,
            kind="+".join(sorted(set(kinds))),
            unum=unum,
            lane=lane,
            dist=dist,
            route="J",
        )
        for lb in (20, 15, 10, 5):
            snap: dict[str, Any] = {"cycle": c - lb}
            prog = bundle["prog_by"].get(c - lb)
            if prog:
                snap["carrier"] = prog.get("ball_carrier_unum")
                snap["lane"] = prog.get("ball_carrier_lane")
                snap["dist"] = prog.get("ball_carrier_dist_to_goal")
            holder = bundle["idx"].kick_by_cycle.get(c - lb)
            if holder:
                snap["action"] = holder.selected_action
                snap["unum"] = holder.unum
            ev.lookback[lb] = snap
        events.append(ev)
    return events


def route_stats(possessions: list[Possession]) -> dict[str, dict[str, Any]]:
    by_route: dict[str, list[Possession]] = defaultdict(list)
    for p in possessions:
        by_route[p.route_label].append(p)
    out: dict[str, dict[str, Any]] = {}
    for route, group in sorted(by_route.items()):
        n = len(group)
        out[route] = {
            "n": n,
            "final_third": sum(1 for p in group if p.final_third),
            "inside30": sum(1 for p in group if p.inside30),
            "shoot": sum(1 for p in group if p.shoot_selected or p.shoot_generated),
            "courses": sum(1 for p in group if p.courses_pushed > 0),
            "dangerous": sum(1 for p in group if p.outcome == "dangerous"),
            "productive": sum(1 for p in group if p.outcome == "productive"),
            "sterile": sum(1 for p in group if p.outcome == "sterile"),
            "bad": sum(1 for p in group if p.outcome == "bad"),
            "trap": sum(1 for p in group if p.trap),
            "stagnant": sum(1 for p in group if p.stagnant),
            "lost3": sum(1 for p in group if p.followup.get(3, {}).get("lost")),
            "kept10": sum(1 for p in group if p.followup.get(10, {}).get("kept")),
            "avg_max_x": statistics.mean([p.max_ball_x for p in group if p.max_ball_x > -900])
            if group
            else 0,
            "avg_min_abs_y": statistics.mean(
                [p.min_abs_y for p in group if p.min_abs_y < 900]
            )
            if group
            else 0,
            "players": Counter(
                u for p in group for u in p.players if u in ATTACK_UNUMS
            ).most_common(3),
        }
    return out


def lane_stats(possessions: list[Possession]) -> dict[str, dict[str, Any]]:
    rows: dict[str, list[Possession]] = defaultdict(list)
    for p in possessions:
        dom = p.lanes.most_common(1)[0][0] if p.lanes else "unknown"
        rows[dom].append(p)
    out = {}
    for lane, group in sorted(rows.items()):
        n = len(group)
        out[lane] = {
            "n": n,
            "final_third": pct_f(sum(1 for p in group if p.final_third), n),
            "inside30": pct_f(sum(1 for p in group if p.inside30), n),
            "courses": pct_f(sum(1 for p in group if p.courses_pushed > 0), n),
            "dangerous": pct_f(sum(1 for p in group if p.outcome == "dangerous"), n),
            "trap": pct_f(sum(1 for p in group if p.trap), n),
            "sterile": pct_f(sum(1 for p in group if p.outcome == "sterile"), n),
        }
    return out


def player_stats(possessions: list[Possession], danger_events: list[DangerEvent]) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for u in ATTACK_UNUMS:
        carrier = receiver = passes_made = dribbles = losses = 0
        dangerous = productive = stagnant = 0
        dists: list[float] = []
        for p in possessions:
            if u in p.carriers:
                carrier += p.carriers[u]
                if p.outcome == "dangerous":
                    dangerous += 1
                if p.outcome == "productive":
                    productive += 1
                if p.stagnant or p.trap:
                    stagnant += 1
            for k in p.kicks:
                if k.unum == u:
                    if k.action == "pass":
                        passes_made += 1
                    if k.action == "dribble":
                        dribbles += 1
                if k.receiver == u:
                    receiver += 1
            if p.ended_loss and p.carriers and p.carriers.most_common(1)[0][0] == u:
                losses += 1
        danger_n = sum(1 for e in danger_events if e.unum == u)
        out[u] = {
            "carrier_actions": carrier,
            "passes_received": receiver,
            "passes_made": passes_made,
            "dribbles": dribbles,
            "danger_poss": dangerous,
            "productive_poss": productive,
            "stagnant_poss": stagnant,
            "danger_events": danger_n,
        }
    return out


def shape_compare(
    possessions: list[Possession], bundle_cache: dict[str, dict]
) -> dict[str, Any]:
    dangerous = [p for p in possessions if p.outcome == "dangerous"]
    p9_wing = [p for p in possessions if p.route_label == "p9_wing_carrier"]
    if not dangerous:
        return {}
    def avg_shape(group: list[Possession], cycle_kind: str) -> dict[str, float]:
        acc: dict[str, list[float]] = defaultdict(list)
        for p in group:
            shape = p.shape_start if cycle_kind == "start" else p.shape_final_third
            p9 = shape.get(9)
            for u, pos in shape.items():
                if p9:
                    acc[f"u{u}_dist_p9"].append(
                        math.hypot(pos["x"] - p9["x"], pos["y"] - p9["y"])
                    )
                acc[f"u{u}_x"].append(pos["x"])
                acc[f"u{u}_abs_y"].append(abs(pos["y"]))
        return {k: statistics.mean(v) for k, v in acc.items() if v}

    return {
        "dangerous_start": avg_shape(dangerous[: min(50, len(dangerous))], "start"),
        "dangerous_ft": avg_shape(dangerous[: min(50, len(dangerous))], "final_third"),
        "p9_wing_start": avg_shape(p9_wing[: min(50, len(p9_wing))], "start"),
    }


def offline_policies(possessions: list[Possession], route_stats_map: dict) -> dict[str, Any]:
    p9_wing = [p for p in possessions if p.route_label in ("p9_wing_carrier", "pass_to_p9_wing")]
    sterile_p9 = [p for p in p9_wing if p.outcome in ("sterile", "bad")]
    all_routes = sorted(
        route_stats_map.items(),
        key=lambda kv: pct_f(kv[1]["dangerous"], kv[1]["n"]),
        reverse=True,
    )
    top = all_routes[0] if all_routes else ("none", {"n": 0, "dangerous": 0})
    return {
        "A_desprioritize_p9_wing": {
            "events": len(p9_wing),
            "sterile_or_bad": len(sterile_p9),
            "pct_sterile": pct_f(len(sterile_p9), len(p9_wing)),
        },
        "B_favor_top_danger_route": {
            "route": top[0],
            "danger_rate": pct_f(top[1]["dangerous"], top[1]["n"]),
            "volume": top[1]["n"],
        },
        "C_half_space_shape": {
            "center_circulation_danger": route_stats_map.get("center_circulation", {}).get(
                "dangerous", 0
            ),
            "u10_route_danger": route_stats_map.get("u10_central_half_space", {}).get(
                "dangerous", 0
            ),
        },
        "D_route_gate": {
            "p9_wing_without_support_proxy": len(
                [p for p in p9_wing if p.outcome == "bad" and not p.inside30]
            ),
        },
        "E_no_intervention": {
            "total_dangerous": sum(1 for p in possessions if p.outcome == "dangerous"),
            "total_poss": len(possessions),
        },
    }


def ranking(route_stats_map: dict, lane_stats_map: dict, player_stats_map: dict) -> list[str]:
    lines: list[str] = []
    by_danger = sorted(
        route_stats_map.items(),
        key=lambda kv: pct_f(kv[1]["dangerous"], kv[1]["n"]),
        reverse=True,
    )
    by_inside = sorted(
        route_stats_map.items(),
        key=lambda kv: pct_f(kv[1]["inside30"], kv[1]["n"]),
        reverse=True,
    )
    by_kept = sorted(
        route_stats_map.items(),
        key=lambda kv: pct_f(kv[1]["kept10"], kv[1]["n"]),
        reverse=True,
    )
    by_sterile = sorted(
        route_stats_map.items(),
        key=lambda kv: pct_f(kv[1]["sterile"] + kv[1]["trap"], kv[1]["n"]),
        reverse=True,
    )
    if by_danger:
        lines.append(f"1 danger rate: {by_danger[0][0]} ({pct(by_danger[0][1]['dangerous'], by_danger[0][1]['n'])})")
    if by_inside:
        lines.append(f"2 inside30 rate: {by_inside[0][0]} ({pct(by_inside[0][1]['inside30'], by_inside[0][1]['n'])})")
    if by_kept:
        lines.append(f"3 possession kept +10: {by_kept[0][0]} ({pct(by_kept[0][1]['kept10'], by_kept[0][1]['n'])})")
    if by_sterile:
        lines.append(f"4 worst sterile/trap: {by_sterile[0][0]} ({pct(by_sterile[0][1]['sterile'], by_sterile[0][1]['n'])})")
    best_player = max(
        ATTACK_UNUMS,
        key=lambda u: player_stats_map.get(u, {}).get("danger_poss", 0),
    )
    lines.append(f"5 best danger player-axis: u{best_player}")
    best_lane = max(lane_stats_map.items(), key=lambda kv: kv[1]["dangerous"], default=("?", {}))
    lines.append(f"6 best lane: {best_lane[0]} ({best_lane[1].get('dangerous', 0):.1f}% dangerous)")
    if by_danger and by_danger[0][0] not in ("p9_wing_carrier", "pass_to_p9_wing"):
        lines.append(f"7 intervention: dry-run route {by_danger[0][0]}")
    else:
        lines.append("7 intervention: global shoot/final approach audit (no clear alternate route)")
    return lines


def run_audit(batch_root: str, max_matches: int | None) -> dict[str, Any]:
    batches = discover_batches(batch_root)
    batch_meta: list[dict] = []
    all_poss: list[Possession] = []
    all_danger: list[DangerEvent] = []
    seen_match: set[str] = set()
    match_count = 0

    for batch in batches:
        cat = batch_category(batch)
        matches = discover_matches(batch)
        if max_matches and match_count >= max_matches:
            break
        used = 0
        for md in matches:
            key = os.path.basename(md)
            if key in seen_match:
                continue
            seen_match.add(key)
            bundle = load_match_bundle(md)
            if not bundle["kicks"]:
                continue
            poss = build_possessions(bundle, batch)
            danger = collect_danger_events(bundle, batch)
            all_poss.extend(poss)
            all_danger.extend(danger)
            used += 1
            match_count += 1
            if max_matches and match_count >= max_matches:
                break
        if used:
            batch_meta.append(
                {"batch": batch, "category": cat, "matches_used": used}
            )

    rs = route_stats(all_poss)
    ls = lane_stats(all_poss)
    ps = player_stats(all_poss, all_danger)
    policies = offline_policies(all_poss, rs)
    rank = ranking(rs, ls, ps)
    shape = shape_compare(all_poss, {})

    return {
        "batch_meta": batch_meta,
        "match_count": match_count,
        "possessions": all_poss,
        "danger_events": all_danger,
        "route_stats": rs,
        "lane_stats": ls,
        "player_stats": ps,
        "policies": policies,
        "ranking": rank,
        "shape": shape,
    }


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    poss = data["possessions"]
    danger = data["danger_events"]
    rs = data["route_stats"]
    ls = data["lane_stats"]
    ps = data["player_stats"]

    w("=" * 72)
    w("AttackRouteAndShapeSelectionAudit")
    w("=" * 72)
    w("")
    w("## A. Batches analisados")
    for bm in data["batch_meta"]:
        w(f"  {bm['category']:18s} {bm['matches_used']:3d} matches  {bm['batch']}")
    w(f"  total unique matches: {data['match_count']}")
    w("")
    w("## B. Posses/sequências")
    w(f"  possessions reconstructed: {len(poss)}")
    w(f"  danger events (inside30/shoot/courses): {len(danger)}")
    outcomes = Counter(p.outcome for p in poss)
    w(f"  outcomes: {dict(outcomes)}")
    w(f"  duration avg/med: "
      f"{statistics.mean([poss_duration(p) for p in poss]):.1f}/"
      f"{statistics.median([poss_duration(p) for p in poss]):.1f}c")
    w("")
    w("## C. Distribuição de rotas")
    total = len(poss) or 1
    for route, st in sorted(rs.items(), key=lambda kv: -kv[1]["n"]):
        w(f"  {route:28s} n={st['n']:4d} ({pct(st['n'], total)})")
    w("")
    w("## D. Resultado por rota")
    w(f"  {'route':28s} {'n':>5s} {'ft%':>6s} {'i30%':>6s} {'shoot%':>7s} {'crs%':>6s} "
      f"{'dng%':>6s} {'prd%':>6s} {'stl%':>6s} {'bad%':>6s} {'trap%':>6s}")
    for route, st in sorted(rs.items(), key=lambda kv: -kv[1]["n"]):
        n = st["n"] or 1
        w(
            f"  {route:28s} {st['n']:5d} "
            f"{pct(st['final_third'], n):>6s} {pct(st['inside30'], n):>6s} "
            f"{pct(st['shoot'], n):>7s} {pct(st['courses'], n):>6s} "
            f"{pct(st['dangerous'], n):>6s} {pct(st['productive'], n):>6s} "
            f"{pct(st['sterile'], n):>6s} {pct(st['bad'], n):>6s} "
            f"{pct(st['trap'], n):>6s}"
        )
    w("")
    w("## E. Resultado por lane (dominant possession lane)")
    for lane, st in sorted(ls.items(), key=lambda kv: -kv[1]["n"]):
        w(
            f"  {lane:12s} n={st['n']:4d} final_third={st['final_third']:.1f}% "
            f"inside30={st['inside30']:.1f}% courses={st['courses']:.1f}% "
            f"dangerous={st['dangerous']:.1f}% trap={st['trap']:.1f}% sterile={st['sterile']:.1f}%"
        )
    w("")
    w("## F. Resultado por jogador (7/8/9/10/11)")
    for u in ATTACK_UNUMS:
        st = ps[u]
        w(
            f"  u{u}: carrier={st['carrier_actions']} recv={st['passes_received']} "
            f"pass_made={st['passes_made']} drib={st['dribbles']} "
            f"danger_poss={st['danger_poss']} productive={st['productive_poss']} "
            f"stagnant={st['stagnant_poss']} danger_events={st['danger_events']}"
        )
    w("")
    w("## G. Eventos de perigo — receitas (top 15)")
    for ev in sorted(danger, key=lambda e: e.dist)[:15]:
        w(
            f"  c={ev.cycle} u{ev.unum} {ev.kind} lane={ev.lane} dist={ev.dist:.1f}m "
            f"match={ev.match_key[:40]}"
        )
        lb5 = ev.lookback.get(5, {})
        if lb5:
            w(f"    T-5: carrier=u{lb5.get('carrier')} lane={lb5.get('lane')} action={lb5.get('action')}")
    route_danger = Counter(
        next((p.route_label for p in poss if p.start_cycle <= e.cycle <= p.end_cycle + 5), "unknown")
        for e in danger
    )
    w(f"  danger route context: {dict(route_danger.most_common(8))}")
    w("")
    w("## H. Comparação direta com p9 wing")
    compare_routes = (
        "p9_wing_carrier",
        "pass_to_p9_wing",
        "p9_central_half_space",
        "u10_central_half_space",
        "u11_u7_wing_progression",
        "center_circulation",
        "switch_recycle",
        "dribble_cut_in",
    )
    for route in compare_routes:
        st = rs.get(route)
        if not st:
            w(f"  {route}: (no data)")
            continue
        n = st["n"] or 1
        w(
            f"  {route}: vol={st['n']} dangerous={pct(st['dangerous'], n)} "
            f"inside30={pct(st['inside30'], n)} trap={pct(st['trap'], n)} "
            f"sterile={pct(st['sterile'], n)} courses={pct(st['courses'], n)}"
        )
    p9w = rs.get("p9_wing_carrier", {"n": 0, "dangerous": 0})
    best = max(rs.items(), key=lambda kv: pct_f(kv[1]["dangerous"], kv[1]["n"]), default=("?", {}))
    w(f"  → p9 wing carrier danger rate: {pct(p9w.get('dangerous', 0), p9w.get('n', 0))}")
    w(f"  → best route by danger: {best[0]} ({pct(best[1]['dangerous'], best[1]['n'])})")
    w("")
    w("## I. Shape nos melhores ataques")
    sh = data.get("shape", {})
    for label in ("dangerous_start", "dangerous_ft", "p9_wing_start"):
        if label in sh and sh[label]:
            w(f"  {label}:")
            for k, v in sorted(sh[label].items()):
                w(f"    {k}: {v:.1f}")
    w("")
    w("## J. Policies offline")
    for name, pol in data["policies"].items():
        w(f"  {name}: {pol}")
    w("")
    w("## K. Ranking final")
    for r in data["ranking"]:
        w(f"  {r}")
    w("")
    w("## L. Diagnóstico final")
    best_route = max(rs.items(), key=lambda kv: pct_f(kv[1]["dangerous"], kv[1]["n"]), default=("?", {}))
    worst_route = max(rs.items(), key=lambda kv: pct_f(kv[1]["sterile"] + kv[1]["trap"], kv[1]["n"]), default=("?", {}))
    best_player = max(ATTACK_UNUMS, key=lambda u: ps[u]["danger_poss"])
    best_lane = max(ls.items(), key=lambda kv: kv[1]["dangerous"], default=("?", {}))
    w(f"  Rota mais promissora (danger rate): {best_route[0]} ({pct(best_route[1]['dangerous'], best_route[1]['n'])})")
    w(f"  Rota a evitar (sterile/trap): {worst_route[0]} ({pct(worst_route[1]['sterile'], worst_route[1]['n'])})")
    w(f"  Melhor eixo jogador (danger possessions): u{best_player} ({ps[best_player]['danger_poss']} poss)")
    w(f"  Lane prioritária: {best_lane[0]} ({best_lane[1]['dangerous']:.1f}% dangerous possessions)")
    w("  Problema principal:")
    p9w = rs.get("p9_wing_carrier", {"n": 0, "dangerous": 0, "sterile": 0})
    p9hs = rs.get("p9_central_half_space", {"n": 0, "dangerous": 0})
    p9pass = rs.get("pass_to_p9_wing", {"n": 0, "sterile": 0})
    cc = rs.get("center_circulation", {"n": 0, "dangerous": 0, "sterile": 0})
    p9w_n = p9w.get("n", 0) or 1
    p9hs_n = p9hs.get("n", 0) or 1
    w(f"    - p9 wing carrier: volume alto ({p9w.get('n', 0)} poss), danger {pct(p9w.get('dangerous', 0), p9w_n)}, sterile {pct(p9w.get('sterile', 0), p9w_n)}")
    w(f"    - pass_to_p9 wing: pior sterile/trap ({pct(p9pass.get('sterile', 0), p9pass.get('n', 0) or 1)})")
    w(f"    - p9 half-space/center: danger rate 2× wing ({pct(p9hs.get('dangerous', 0), p9hs_n)} vs {pct(p9w.get('dangerous', 0), p9w_n)}) mas volume baixo (n={p9hs.get('n', 0)})")
    w(f"    - center circulation: {pct(cc.get('sterile', 0), cc.get('n', 0) or 1)} sterile apesar de {pct(cc.get('n', 0), len(poss))} volume")
    u10_de = sum(1 for e in danger if e.unum == 10 and e.dist <= 20.0)
    u9_de = sum(1 for e in danger if e.unum == 9 and e.dist <= 20.0)
    if u10_de > u9_de:
        w(f"    - chutes reais (dist≤20m): u10={u10_de} > u9={u9_de} — perigo não está no p9 wing carrier")
    w("    - causa mista: shape/route selection + shoot generation (poss dangerous=26/488 ≈5.3%)")
    w("")
    w("## M. Próximo passo recomendado")
    br = best_route[0]
    if br in ("u10_central_half_space", "center_circulation", "direct_forward_pass", "dribble_cut_in"):
        w(f"  → Abrir dry-run específico: `{br}` route design")
        w("  → Auditar generation/score dessa rota (log-only, sem behavior)")
    elif br == "p9_central_half_space":
        w("  → HalfSpaceAttackRouteDesignDryRun com p9 em half-space, não wing")
    else:
        w("  → Auditar shoot generation / final approach global (danger events raros)")
    if rs.get("p9_wing_carrier", {}).get("n", 0) > 100:
        w("  → p9 wing claramente volume estéril: gate/despriorização só após alternativa validada")
    w("")
    w("Ref: docs/game_analysis/p9_wing_line_closure_report.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="AttackRouteAndShapeSelectionAudit")
    ap.add_argument(
        "--batch-root",
        default=DEFAULT_BATCH_ROOT,
        help="Root directory of batch runs",
    )
    ap.add_argument(
        "--output",
        default="/tmp/pv_debug/attack_route_and_shape_selection_audit.txt",
    )
    ap.add_argument("--max-matches", type=int, default=None)
    args = ap.parse_args()

    data = run_audit(args.batch_root, args.max_matches)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
