#!/usr/bin/env python3
"""Minimal batch helpers for CenterInsideSelectionPreference analysis scripts."""

from __future__ import annotations

import glob
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

GOAL_X = 52.5
GOAL_Y = 0.0
WING_CARRIER_DIST_MIN = 35.0
WING_CARRIER_DIST_MAX = 60.0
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


def list_matches(root: str) -> list[str]:
    return sorted(glob.glob(os.path.join(root, "match_*")))


def read_validation(match_dir: str) -> bool:
    path = os.path.join(match_dir, "archive_validation.json")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as f:
        return bool(json.load(f).get("valid"))


@dataclass
class KickIndexRow:
    cycle: int
    unum: int
    selected_action: str
    self_pos: dict[str, float] | None


@dataclass
class MatchIndex:
    match_dir: str
    kick_by_cycle: dict[int, KickIndexRow] = field(default_factory=dict)
    kick_by_unum_cycle: dict[tuple[int, int], KickIndexRow] = field(default_factory=dict)


def build_match_index(_batch: str, match_dir: str) -> MatchIndex:
    idx = MatchIndex(match_dir=match_dir)
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            if r.get("type") != "kick_decision" or not r.get("kickable"):
                continue
            c = int(r.get("cycle", -1))
            if c < 0:
                continue
            row = KickIndexRow(
                cycle=c,
                unum=unum,
                selected_action=str(r.get("selected_action") or ""),
                self_pos=vec(r, "self_pos"),
            )
            idx.kick_by_unum_cycle[(unum, c)] = row
            idx.kick_by_cycle[c] = row
    return idx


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


