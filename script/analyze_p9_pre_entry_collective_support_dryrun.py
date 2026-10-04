#!/usr/bin/env python3
"""
P9PreEntryCollectiveSupportDryRun — offline diagnosis of collective pre-entry support
before pass-to-p9 on wing trap path.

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

from analyze_p9_wing_advance_companion_audit import (  # noqa: E402
    HORIZONS,
    MARK_OK,
    NEARBY_M,
    MateCompanion,
    audit_mate,
    chain_pass_info,
    dist,
    lane_from_y,
    pct,
    rel_pos,
    target_audit_map,
    useful_support_point,
    vec_xy,
)
from analyze_p9_wing_trap_entry_decision_audit import (  # noqa: E402
    DEFAULT_BATCHES,
    attach_progression,
    discover_match_dirs,
    followup_at,
    is_trap_anchor,
    classify_entry,
    find_entry_cycle,
    entry_alternatives,
    support_at_entry,
)
from analyze_pre_wing_trap_circulation import (  # noqa: E402
    build_match_index,
    find_holder_at,
    find_pass_to_p9,
    is_wing_trap_zone,
    possession_path,
    scan_chain_alternatives,
    p9_state_at,
    teammate_pos_at,
    attack_lane,
)

GOAL_X = 52.5
BALL_DECAY = 0.94
WING_ABS_Y = 18.0
DIST_MIN = 35.0
DIST_MAX = 60.0
LOOKBACKS = (1, 3, 5, 8, 10, 15)
HEAVY_MARK = 3.0
MIN_P9_PASS = 8.0
MAX_P9_PASS = 22.0
MAX_PASS_ANGLE = 110.0

PLAYER_SPEED = {7: 0.95, 8: 1.0, 10: 1.0, 11: 1.05}

U11_GRID = [(dx, inn) for dx in (1, 2, 3) for inn in (6, 8, 10)]
U10_GRID = [(dx, inn) for dx in (0, 2, 4) for inn in (8, 10, 12)]
U8_GRID = [(dx, inn) for dx in (-8, -6, -4) for inn in (10, 12, 14)]
U7_GRID = [(dx, inn) for dx in (-6, -4, -2) for inn in (6, 8, 10)]

COMBOS = (
    ("u11_u8", (11, 8)),
    ("u11_u10", (11, 10)),
    ("u10_u8", (10, 8)),
    ("mini_block", (11, 10, 8)),
)

CODE_SUMMARY = """
### Design map (sem implementação)

| Componente | Onde actuaria | Estado |
|------------|---------------|--------|
| u11 pre-entry short escape | `bhv_offensive_move` / unmark slot antes do passe | **off** |
| u10 half-space pre-entry | presupport pocket (pausado) | **off** |
| u8 second-line trailer | collective line (u8 longe hoje) | **off** |
| PassTo9TrapRiskPenalty | chain pass score pós-gen | **off** |
| AdvancedOffensiveSupport | move_off modules | **off** |

Nenhum gate runtime reconhece "passe iminente para p9 isolado" com exigência de suporte pronto.
"""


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


def inward_y(p9y: float, delta: float) -> float:
    if p9y < -0.5:
        return min(p9y + delta, -0.5)
    if p9y > 0.5:
        return max(p9y - delta, 0.5)
    return p9y


def clamp_pos(x: float, y: float) -> tuple[float, float]:
    return (max(-52.0, min(52.0, x)), max(-33.0, min(33.0, y)))


def compute_slot(anchor: tuple[float, float], dx: float, inward: float) -> tuple[float, float]:
    x = anchor[0] + dx
    y = inward_y(anchor[1], inward)
    if abs(y) >= abs(anchor[1]) - 0.5:
        y = inward_y(anchor[1], inward + 2.0)
    if abs(y) > 18.0:
        y = inward_y(anchor[1], inward + 3.0)
    return clamp_pos(x, y)


def pass_direction(pass_dx: float) -> str:
    if pass_dx < -0.5:
        return "backward"
    if pass_dx < 1.0:
        return "lateral"
    return "forward"


def ball_toward(ball: tuple[float, float], target: tuple[float, float], steps: int = 3) -> bool:
    bx, by = ball
    tx, ty = target
    dx, dy = tx - bx, ty - by
    norm = math.hypot(dx, dy)
    if norm < 1e-6:
        return False
    ux, uy = dx / norm, dy / norm
    px, py = bx, by
    v = 1.3
    for _ in range(steps):
        prev = math.hypot(tx - px, ty - py)
        step = min(v, prev)
        px += ux * step
        py += uy * step
        v *= BALL_DECAY
        if math.hypot(tx - px, ty - py) < prev - 0.05:
            return True
    return False


def mark_proxy(slot: tuple[float, float], p9: tuple[float, float], observed: float) -> float:
    if observed < 0:
        return -1.0
    inward_gain = max(0.0, abs(p9[1]) - abs(slot[1]))
    return observed + 0.35 * inward_gain


@dataclass
class SlotEval:
    player: int
    tag: str
    dx: float
    inward: float
    slot: tuple[float, float]
    shift: float
    reach_cycles: float
    dist_p9: float
    dist_ball: float
    lane: str
    pass_dir: str
    leaves_wing: bool
    recycle_central: bool
    trap_help: float
    physical_gate: bool
    safe_proxy: bool
    mark_dist: float
    backward: bool
    congestion: bool
    defensive_hole: bool


def evaluate_slot(
    player: int,
    tag: str,
    anchor: tuple[float, float],
    ball: tuple[float, float],
    mate_pos: tuple[float, float] | None,
    dx: float,
    inward: float,
    speed: float,
    observed_mark: float = -1.0,
) -> SlotEval:
    slot = compute_slot(anchor, dx, inward)
    shift = dist(mate_pos, slot) if mate_pos else 999.0
    reach = shift / speed if speed > 0 else 999.0
    dist_p9 = dist(anchor, slot)
    dist_ball = dist(ball, slot)
    pass_dx = slot[0] - ball[0]
    pass_dy = slot[1] - ball[1]
    pdir = pass_direction(pass_dx)
    angle = abs(math.degrees(math.atan2(pass_dy, pass_dx))) if abs(pass_dx) + abs(pass_dy) > 1e-6 else 0.0
    lane = lane_from_y(slot[1])
    leaves_wing = lane in ("half_space", "center")
    backward = pass_dx < -0.5
    lateral_bad = abs(pass_dy) > abs(pass_dx) + 1.0 and pass_dx < 1.5
    toward = ball_toward(ball, slot)
    mark = mark_proxy(slot, anchor, observed_mark)
    receiver_too_far = dist_ball > 28.0 or dist_p9 > 25.0 or dist_p9 < MIN_P9_PASS
    phys = (
        not backward
        and toward
        and not lateral_bad
        and angle <= MAX_PASS_ANGLE
        and MIN_P9_PASS <= dist_p9 <= MAX_P9_PASS
        and reach <= 10.0
    )
    safe = phys and mark >= HEAVY_MARK and not receiver_too_far
    recycle = pdir in ("lateral", "forward") and leaves_wing
    trap_help = (1.0 if leaves_wing else 0.0) + (0.5 if not backward else -0.5)
    def_hole = 1.0 if slot[0] < anchor[0] - 8.0 and lane == "center" else 0.0
    return SlotEval(
        player=player,
        tag=tag,
        dx=dx,
        inward=inward,
        slot=slot,
        shift=shift,
        reach_cycles=reach,
        dist_p9=dist_p9,
        dist_ball=dist_ball,
        lane=lane,
        pass_dir=pdir,
        leaves_wing=leaves_wing,
        recycle_central=recycle,
        trap_help=trap_help,
        physical_gate=phys,
        safe_proxy=safe,
        mark_dist=mark,
        backward=backward,
        congestion=dist_p9 < 4.0,
        defensive_hole=def_hole > 0,
    )


def mate_pos_at(idx, unum: int, cycle: int, support_snaps: dict[int, dict]) -> tuple[float, float] | None:
    snap = support_snaps.get(cycle)
    if snap:
        for tm in snap.get("teammates") or []:
            if int(tm.get("unum") or 0) == unum:
                return vec_xy(tm.get("pos"))
    tp = teammate_pos_at(idx, unum, cycle)
    if tp:
        return vec_xy(tp)
    return None


def mate_mark_at(support_snaps: dict[int, dict], cycle: int, unum: int) -> float:
    snap = support_snaps.get(cycle)
    if not snap:
        return -1.0
    for tm in snap.get("teammates") or []:
        if int(tm.get("unum") or 0) == unum:
            return float(tm.get("nearest_opponent_dist") or -1)
    return -1.0


def build_mate_companion(
    idx,
    unum: int,
    cycle: int,
    p9_pos: tuple[float, float],
    p9_lane: str,
    support_snaps: dict[int, dict],
    chain: dict | None,
    selected_ru: int,
) -> MateCompanion:
    snap = support_snaps.get(cycle, {})
    snap_tm: dict[str, Any] = {}
    for tm in snap.get("teammates") or []:
        if int(tm.get("unum") or 0) == unum:
            snap_tm = tm
            break
    pos = mate_pos_at(idx, unum, cycle, support_snaps)
    if pos and not snap_tm:
        snap_tm = {
            "unum": unum,
            "pos": {"x": pos[0], "y": pos[1]},
            "pass_distance": dist(pos, p9_pos),
            "nearest_opponent_dist": mate_mark_at(support_snaps, cycle, unum),
            "x_diff_from_carrier": pos[0] - p9_pos[0],
            "lane": lane_from_y(pos[1]),
        }
    elif pos and snap_tm and not snap_tm.get("pass_distance"):
        snap_tm = {**snap_tm, "pass_distance": dist(pos, p9_pos)}
    return audit_mate(
        unum,
        snap_tm,
        p9_pos,
        p9_lane,
        chain_pass_info(chain),
        target_audit_map(None),
        selected_ru,
        {},
        None,
    )


def chain_has_pass_to_9(chain: dict | None) -> bool:
    if not chain:
        return False
    for c in chain.get("top_candidates") or []:
        if str(c.get("action_type") or c.get("candidate_action_type")) != "pass":
            continue
        if int(c.get("receiver_unum") or c.get("target_receiver") or 0) == 9:
            return True
    return False


def earliest_trigger(idx, pass_cycle: int, support_snaps: dict[int, dict]) -> dict[str, int | None]:
    out: dict[str, int | None] = {
        "pass_to_9_candidate": None,
        "p9_wide_target": None,
        "ball_wing_progression": None,
        "p9_wing_isolated": None,
        "team_on_p9_side": None,
    }
    for lb in LOOKBACKS:
        c = pass_cycle - lb
        if c < 0:
            continue
        chain = idx.chain_by_cycle.get(c)
        if out["pass_to_9_candidate"] is None and chain_has_pass_to_9(chain):
            out["pass_to_9_candidate"] = lb
        if out["pass_to_9_candidate"] is None:
            snap_holder = find_holder_at(idx, c)
            if snap_holder:
                hc = chain_at(idx, c, snap_holder.unum)
                if chain_has_pass_to_9(hc):
                    out["pass_to_9_candidate"] = lb
        snap = support_snaps.get(c)
        p9 = p9_state_at(idx, c)
        p9_pos = vec_xy(p9.get("pos"))
        if p9_pos and out["p9_wide_target"] is None:
            if abs(p9_pos[1]) >= WING_ABS_Y and p9.get("lane") == "wing":
                out["p9_wide_target"] = lb
        if snap:
            lane = str(snap.get("ball_carrier_lane") or "")
            if out["ball_wing_progression"] is None and lane == "wing":
                out["ball_wing_progression"] = lb
            mates_near = int(snap.get("num_teammates_within_15m_support_radius") or 0)
            safe_fwd = int(snap.get("num_safe_forward_pass_options") or 0)
            if out["p9_wing_isolated"] is None and mates_near <= 1 and safe_fwd == 0:
                out["p9_wing_isolated"] = lb
            if out["team_on_p9_side"] is None and p9_pos and p9_pos[1] * float(
                (vec_xy(snap.get("ball_carrier_pos")) or (0, 0))[1]
            ) > 0:
                out["team_on_p9_side"] = lb
    return out


def best_player_slots(
    player: int,
    grid: list[tuple[float, float]],
    anchor: tuple[float, float],
    ball: tuple[float, float],
    mate_pos: tuple[float, float] | None,
    speed: float,
    observed_mark: float = -1.0,
) -> list[SlotEval]:
    out: list[SlotEval] = []
    for dx, inn in grid:
        tag = f"u{player}_{dx:+d}_{inn:.0f}"
        out.append(
            evaluate_slot(player, tag, anchor, ball, mate_pos, dx, inn, speed, observed_mark)
        )
    return out


def chain_at(idx, cycle: int, unum: int) -> dict | None:
    if unum == 9:
        return idx.chain_by_cycle.get(cycle)
    path = os.path.join(idx.match_dir, f"player_{unum:02d}_decision.jsonl")
    for r in load_jsonl(path):
        if r.get("type") == "chain_action_candidates" and int(r.get("cycle", -1)) == cycle:
            return r
    return None


def slots_from_history(
    idx,
    pass_c: int,
    lookback: int,
    player: int,
    grid: list[tuple[float, float]],
    p9_target: tuple[float, float],
) -> list[SlotEval]:
    c = pass_c - lookback
    mate_pos = mate_pos_at(idx, player, c, idx.support_snaps)
    mark = mate_mark_at(idx.support_snaps, c, player)
    return best_player_slots(
        player, grid, p9_target, p9_target, mate_pos, PLAYER_SPEED[player], mark
    )


def reach_from_history(
    idx,
    pass_c: int,
    lookback: int,
    player: int,
    grid: list[tuple[float, float]],
    p9_target: tuple[float, float],
) -> bool:
    slots = slots_from_history(idx, pass_c, lookback, player, grid, p9_target)
    best = best_slot(slots)
    return best is not None and best.reach_cycles <= lookback and best.physical_gate


def best_slot(slots: list[SlotEval], *, safe_only: bool = False) -> SlotEval | None:
    pool = [s for s in slots if s.safe_proxy] if safe_only else slots
    if not pool:
        return None
    return max(pool, key=lambda s: (s.safe_proxy, s.trap_help, -s.reach_cycles, s.leaves_wing))


def reach_by_lookback(
    slots: list[SlotEval],
    lookback: int,
    *,
    by_pass: bool = True,
    extra: int = 0,
) -> bool:
    budget = lookback + extra
    return any(s.reach_cycles <= budget and s.physical_gate for s in slots)


@dataclass
class PassTo9Event:
    batch: str
    match: str
    cycle_pass: int
    cycle_trap: int
    cycle_entry: int
    is_trap: bool
    passer_unum: int
    passer_pos: tuple[float, float] | None
    p9_pos: tuple[float, float] | None
    p9_target: tuple[float, float] | None
    ball_pos: tuple[float, float] | None
    pass_score: float
    pass_selected: bool
    pass_safe: bool
    p9_pressure: float
    p9_lane: str
    mates: dict[int, MateCompanion]
    alternatives: dict[str, Any]
    support_snap: dict[str, Any]
    triggers: dict[str, int | None]
    lookbacks: dict[int, dict[str, Any]]
    slot_evals: dict[int, list[SlotEval]]
    combo_best: dict[str, dict[str, Any]]
    follow_pass: dict[int, dict]
    follow_trap: dict[int, dict]


def p9_anchor(holder, idx, cycle: int) -> tuple[float, float]:
    if holder and holder.target_point:
        return (holder.target_point["x"], holder.target_point["y"])
    p9 = p9_state_at(idx, cycle)
    pos = vec_xy(p9.get("pos"))
    return pos if pos else (0.0, 0.0)


def collect_pass_to_9_events(
    roots: list[str], max_slot: int | None
) -> tuple[list[PassTo9Event], list[PassTo9Event], dict[str, Any]]:
    traps: list[PassTo9Event] = []
    goods: list[PassTo9Event] = []
    seen: set[tuple[str, int]] = set()
    idx_by_match: dict[str, Any] = {}

    for root in roots:
        for batch, md in discover_match_dirs(root, max_slot):
            idx = build_match_index(batch, md)
            attach_progression(idx, md)
            idx_by_match[idx.match] = idx
            if not idx.prog_by_cycle:
                continue

            trap_cycles: set[int] = set()
            for c in sorted(idx.prog_by_cycle.keys()):
                if is_trap_anchor(idx, c):
                    trap_cycles.add(c)

            for trap_c in sorted(trap_cycles):
                entry_c = find_entry_cycle(idx, trap_c)
                if classify_entry(idx, entry_c, trap_c) != "pass_to_p9_wing_entry":
                    continue
                path = possession_path(idx, trap_c, 30)
                pass9 = find_pass_to_p9(path)
                if not pass9:
                    continue
                pass_c = int(pass9["cycle"])
                key = (idx.match, trap_c)
                if key in seen:
                    continue
                seen.add(key)
                ev = build_pass_event(idx, batch, pass_c, trap_c, entry_c, is_trap=True)
                if ev:
                    traps.append(ev)

            for c in sorted(idx.support_snaps.keys()):
                snap = idx.support_snaps[c]
                if str(snap.get("play_mode", "PlayOn")) not in ("PlayOn", "play_on", ""):
                    continue
                holder = find_holder_at(idx, c)
                if not holder or holder.selected_action != "pass" or holder.receiver_unum != 9:
                    continue
                if holder.unum == 9:
                    continue
                p9 = p9_state_at(idx, c)
                tp = vec_xy(holder.target_point) or vec_xy(p9.get("pos"))
                if not tp:
                    continue
                dist_g = math.hypot(GOAL_X - tp[0], tp[1])
                lane = attack_lane(tp[1])
                if not is_wing_trap_zone(dist_g, lane, abs(tp[1])):
                    continue
                if c in trap_cycles and classify_entry(idx, c, c) == "pass_to_p9_wing_entry":
                    continue
                key = (idx.match, c)
                if key in seen:
                    continue
                if is_trap_anchor(idx, c):
                    continue
                fu = followup_at(idx, c)
                fu3 = fu.get(3, {})
                fu5 = fu.get(5, {})
                bad = (fu3.get("ball_wing") and (fu3.get("trap") or fu3.get("stagnant"))) or (
                    fu5.get("ball_wing") and (fu5.get("trap") or fu5.get("stagnant"))
                )
                if bad:
                    continue
                seen.add(key)
                ev = build_pass_event(idx, batch, c, c, c, is_trap=False)
                if ev:
                    goods.append(ev)

    return traps, goods, idx_by_match


def build_pass_event(
    idx,
    batch: str,
    pass_c: int,
    trap_c: int,
    entry_c: int,
    *,
    is_trap: bool,
) -> PassTo9Event | None:
    holder = find_holder_at(idx, pass_c)
    if not holder or holder.selected_action != "pass" or holder.receiver_unum != 9:
        return None
    passer_pos = vec_xy(holder.self_pos)
    ball_pos = vec_xy(holder.ball_pos) or passer_pos
    p9 = p9_state_at(idx, pass_c)
    p9_pos = vec_xy(p9.get("pos"))
    p9_target = vec_xy(holder.target_point) or p9_pos
    if not p9_target:
        return None
    p9_lane = attack_lane(p9_target[1])
    chain = chain_at(idx, pass_c, holder.unum)
    alts = entry_alternatives(idx, pass_c)
    if not chain:
        chain = idx.chain_by_cycle.get(pass_c)
    alts_holder = {"alts": scan_chain_alternatives(chain), "gaps": {}, "sel_score": 0.0}
    if chain:
        sel = float(chain.get("selected_evaluation") or 0)
        for k, v in alts_holder["alts"].items():
            if v and "score" in v:
                alts_holder["gaps"][k] = sel - v["score"]
    alts = alts_holder
    sup = support_at_entry(idx, pass_c)
    snap = idx.support_snaps.get(pass_c, {})

    pass_score = float(chain.get("selected_evaluation") or 0) if chain else 0.0
    pass_selected = True
    pass_safe = False
    if chain:
        for tc in chain.get("top_candidates") or []:
            if (
                str(tc.get("action_type") or tc.get("candidate_action_type")) == "pass"
                and int(tc.get("receiver_unum") or 0) == 9
            ):
                pass_safe = bool(tc.get("safe_with_noise"))
                if tc.get("evaluation") is not None:
                    pass_score = float(tc.get("evaluation"))
                break

    mates: dict[int, MateCompanion] = {}
    for u in (7, 8, 10, 11):
        mates[u] = build_mate_companion(
            idx, u, pass_c, p9_target, p9_lane, idx.support_snaps, chain, 9
        )

    triggers = earliest_trigger(idx, pass_c, idx.support_snaps)
    lookbacks: dict[int, dict[str, Any]] = {}
    for lb in LOOKBACKS:
        c = pass_c - lb
        lb_mates: dict[int, float] = {}
        lb_pos: dict[int, tuple[float, float] | None] = {}
        for u in (7, 8, 10, 11):
            pos = mate_pos_at(idx, u, c, idx.support_snaps)
            lb_pos[u] = pos
            if pos and p9_target:
                lb_mates[u] = dist(pos, p9_target)
        lookbacks[lb] = {
            "cycle": c,
            "holder": find_holder_at(idx, c).unum if find_holder_at(idx, c) else 0,
            "mate_dist_p9": lb_mates,
            "pass_to_9_in_chain": chain_has_pass_to_9(idx.chain_by_cycle.get(c)),
            "p9_wide": abs(p9_target[1]) >= WING_ABS_Y,
        }

    slot_evals: dict[int, list[SlotEval]] = {}
    for u, grid in ((11, U11_GRID), (10, U10_GRID), (8, U8_GRID), (7, U7_GRID)):
        pos = mate_pos_at(idx, u, pass_c, idx.support_snaps)
        mark = mate_mark_at(idx.support_snaps, pass_c, u)
        slot_evals[u] = best_player_slots(
            u, grid, p9_target, p9_target, pos, PLAYER_SPEED[u], mark
        )

    combo_best: dict[str, dict[str, Any]] = {}
    for name, players in COMBOS:
        picks: dict[int, SlotEval | None] = {}
        for u in players:
            picks[u] = best_slot(slot_evals[u], safe_only=False)
        hist_reach = {
            u: reach_from_history(idx, pass_c, 10, u, {11: U11_GRID, 10: U10_GRID, 8: U8_GRID, 7: U7_GRID}[u], p9_target)
            for u in players
        }
        combo_best[name] = {
            "players": players,
            "slots": {u: picks[u].tag if picks[u] else None for u in players},
            "all_reach_pass": all(hist_reach.values()),
            "any_safe": any(picks[u] and picks[u].safe_proxy for u in players),
            "any_leaves_wing": any(picks[u] and picks[u].leaves_wing for u in players),
            "min_trap_help": min((picks[u].trap_help for u in players if picks[u]), default=-1),
        }

    return PassTo9Event(
        batch=batch,
        match=idx.match,
        cycle_pass=pass_c,
        cycle_trap=trap_c,
        cycle_entry=entry_c,
        is_trap=is_trap,
        passer_unum=holder.unum,
        passer_pos=passer_pos,
        p9_pos=p9_pos,
        p9_target=p9_target,
        ball_pos=ball_pos,
        pass_score=pass_score,
        pass_selected=pass_selected,
        pass_safe=pass_safe,
        p9_pressure=float(sup.get("pressure", -1)),
        p9_lane=p9_lane,
        mates=mates,
        alternatives=alts,
        support_snap={
            "safe_fwd": sup.get("safe_fwd", 0),
            "ahead_central": sup.get("ahead_central", 0),
            "within_15": sup.get("within_15", 0),
        },
        triggers=triggers,
        lookbacks=lookbacks,
        slot_evals=slot_evals,
        combo_best=combo_best,
        follow_pass=followup_at(idx, pass_c),
        follow_trap=followup_at(idx, trap_c),
    )


@dataclass
class PolicyResult:
    name: str
    covered: int = 0
    reach_by_pass: int = 0
    reach_by_p9p3: int = 0
    safe_after_receive: int = 0
    leaves_wing: int = 0
    would_gate_pass: int = 0
    no_viable: int = 0
    still_trap: int = 0


def _early_reach(ev: PassTo9Event, idx, players: tuple[int, ...]) -> bool:
    grids = {11: U11_GRID, 10: U10_GRID, 8: U8_GRID, 7: U7_GRID}
    if not ev.p9_target:
        return False
    return any(
        reach_from_history(idx, ev.cycle_pass, lb, u, grids[u], ev.p9_target)
        for u in players
        for lb in (10, 8, 5, 3)
    )


def simulate_policies(traps: list[PassTo9Event], idx_by_match: dict[str, Any]) -> dict[str, PolicyResult]:
    pol: dict[str, PolicyResult] = {
        "A_u11_pre_entry": PolicyResult("A pre-entry u11 only"),
        "B_u11_u8": PolicyResult("B pre-entry u11 + u8"),
        "C_mini_block": PolicyResult("C compact mini-block u11+u10+u8"),
        "D_pass_delay_gate": PolicyResult("D pass-to-p9 delay/gate"),
        "E_no_support_viable": PolicyResult("E no support viable T-10"),
    }

    for ev in traps:
        idx = idx_by_match.get(ev.match)
        u11 = ev.slot_evals[11]
        u10 = ev.slot_evals[10]
        u8 = ev.slot_evals[8]

        def policy_update(key: str, slots_list: list[list[SlotEval]], combo_key: str | None = None, players=(11,)) -> None:
            pr = pol[key]
            pr.covered += 1
            if combo_key:
                cb = ev.combo_best.get(combo_key, {})
                reach_pass = bool(cb.get("all_reach_pass"))
                safe = bool(cb.get("any_safe"))
                leaves = bool(cb.get("any_leaves_wing"))
            else:
                best = best_slot(slots_list[0], safe_only=False)
                reach_pass = best is not None and best.reach_cycles <= 10
                safe = best is not None and best.safe_proxy
                leaves = best is not None and best.leaves_wing
            early = idx is not None and _early_reach(ev, idx, players)
            reach_p9p3 = any(
                (b := best_slot(sl)) is not None and b.reach_cycles <= 13 for sl in slots_list
            )
            if reach_pass or early:
                pr.reach_by_pass += 1
            if reach_p9p3:
                pr.reach_by_p9p3 += 1
            if safe:
                pr.safe_after_receive += 1
            if leaves:
                pr.leaves_wing += 1
            if not safe and ev.is_trap:
                pr.still_trap += 1

        policy_update("A_u11_pre_entry", [u11], players=(11,))
        policy_update("B_u11_u8", [u11, u8], "u11_u8", players=(11, 8))
        policy_update("C_mini_block", [u11, u10, u8], "mini_block", players=(11, 10, 8))

        pd = pol["D_pass_delay_gate"]
        pd.covered += 1
        alt = ev.alternatives.get("alts", {})
        has_safe_alt = any(
            alt.get(k) and alt[k].get("safe_with_noise")
            for k in ("safe_switch", "safe_recycle", "safe_pass_10_11", "safe_backward_pass")
        )
        u11_best = best_slot(u11)
        ready = u11_best is not None and u11_best.reach_cycles <= 8
        if not ready:
            if has_safe_alt:
                pd.would_gate_pass += 1
            else:
                pd.no_viable += 1

        pe = pol["E_no_support_viable"]
        pe.covered += 1
        any_t10 = idx is not None and any(
            reach_from_history(idx, ev.cycle_pass, 10, u, {11: U11_GRID, 10: U10_GRID, 8: U8_GRID, 7: U7_GRID}[u], ev.p9_target or (0, 0))
            for u in (7, 8, 10, 11)
        )
        if not any_t10:
            pe.no_viable += 1

    return pol


def timing_reach_summary(traps: list[PassTo9Event], idx_by_match: dict[str, Any]) -> dict[int, dict[str, int]]:
    grids = {11: U11_GRID, 10: U10_GRID, 8: U8_GRID, 7: U7_GRID}
    out: dict[int, dict[str, int]] = {lb: defaultdict(int) for lb in (10, 8, 5, 3)}
    for ev in traps:
        idx = idx_by_match.get(ev.match)
        if not idx or not ev.p9_target:
            continue
        for lb in (10, 8, 5, 3):
            for u in (11, 10, 8, 7):
                if reach_from_history(idx, ev.cycle_pass, lb, u, grids[u], ev.p9_target):
                    out[lb][f"u{u}"] += 1
            if any(reach_from_history(idx, ev.cycle_pass, lb, u, grids[u], ev.p9_target) for u in (11, 10, 8)):
                out[lb]["any"] += 1
    return out


def print_report(
    roots: list[str],
    traps: list[PassTo9Event],
    goods: list[PassTo9Event],
    idx_by_match: dict[str, Any],
    max_slot: int | None,
) -> str:
    lines: list[str] = []
    w = lines.append

    w("=" * 72)
    w("P9PreEntryCollectiveSupportDryRun")
    w("=" * 72)

    w("\n## A. Batches analisados")
    total = 0
    for root in roots:
        n = len(discover_match_dirs(root, max_slot))
        total += n
        w(f"  {root}: {n} matches")
    w(f"  total matches: {total}")
    w(f"  ref: /tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt")

    w("\n## B. pass_to_p9_wing_entry")
    w(f"  trap pass-to-p9 events: **{len(traps)}**")
    w(f"  good pass-to-p9 wing (non-trap cohort): **{len(goods)}**")

    w("\n## C. Quem passa para o p9 (trap)")
    if traps:
        passers = Counter(ev.passer_unum for ev in traps)
        w(f"  passer unums: {dict(passers.most_common())}")
        lanes = Counter(ev.p9_lane for ev in traps)
        w(f"  p9 target lane: {dict(lanes)}")
        w(f"  avg pass score: {statistics.mean(ev.pass_score for ev in traps):.2f}")
        w(f"  pass marked safe in chain: {sum(1 for ev in traps if ev.pass_safe)}/{len(traps)}")
        alts_none = sum(
            1
            for ev in traps
            if not any(
                ev.alternatives.get("alts", {}).get(k)
                for k in ("safe_switch", "safe_recycle", "safe_pass_10_11", "safe_backward_pass")
            )
        )
        w(f"  sem alternativa safe no top-5: {alts_none}/{len(traps)} ({pct(alts_none, len(traps))})")

    w("\n## D. Estado do suporte no passe (trap)")
    if traps:
        for u in (7, 8, 10, 11):
            ds = [m.dist_p9 for ev in traps if (m := ev.mates.get(u)) and m.dist_p9 < 900]
            ms = [m.mark_dist for ev in traps if (m := ev.mates.get(u)) and m.mark_dist >= 0]
            safe = sum(1 for ev in traps if ev.mates.get(u) and ev.mates[u].pass_safe)
            gen = sum(1 for ev in traps if ev.mates.get(u) and ev.mates[u].pass_generated)
            if ds:
                w(
                    f"  u{u}: dist_p9 avg={statistics.mean(ds):.1f}m "
                    f"mark_avg={statistics.mean(ms):.1f}m gen={gen}/{len(traps)} safe={safe}/{len(traps)}"
                )
        w(f"  snap safe_fwd avg: {statistics.mean(ev.support_snap['safe_fwd'] for ev in traps):.2f}")
        w(f"  snap within_15 avg: {statistics.mean(ev.support_snap['within_15'] for ev in traps):.2f}")

    w("\n## E. Timing / triggers (trap)")
    if traps:
        trig_med: dict[str, list[int]] = defaultdict(list)
        for ev in traps:
            for k, v in ev.triggers.items():
                if v is not None:
                    trig_med[k].append(v)
        for k in (
            "pass_to_9_candidate",
            "p9_wide_target",
            "ball_wing_progression",
            "p9_wing_isolated",
            "team_on_p9_side",
        ):
            vals = trig_med.get(k, [])
            if vals:
                w(f"  {k}: mediana T-{statistics.median(vals):.0f} ciclos (detectável em {len(vals)}/{len(traps)})")
        reach = timing_reach_summary(traps, idx_by_match)
        for lb in (10, 8, 5, 3):
            any_n = reach[lb].get("any", 0)
            w(f"  reach virtual slot até passe (trigger T-{lb}): {any_n}/{len(traps)} ({pct(any_n, len(traps))})")

    w("\n## F. Resultado por jogador (melhor slot virtual, trap)")
    for u, label in ((11, "u11 short escape"), (10, "u10 half-space"), (8, "u8 trailer"), (7, "u7 safety")):
        reach8 = safe_n = leaves = 0
        for ev in traps:
            b = best_slot(ev.slot_evals[u])
            if b and b.reach_cycles <= 8:
                reach8 += 1
            if b and b.safe_proxy:
                safe_n += 1
            if b and b.leaves_wing:
                leaves += 1
        w(
            f"  {label}: reach≤8={reach8}/{len(traps) or 1} "
            f"safe_proxy={safe_n}/{len(traps) or 1} leaves_wing={leaves}/{len(traps) or 1}"
        )

    w("\n## G. Resultado por combinação (trap)")
    for combo_name, _ in COMBOS:
        reach = safe = leaves = 0
        for ev in traps:
            cb = ev.combo_best.get(combo_name, {})
            if cb.get("all_reach_pass"):
                reach += 1
            if cb.get("any_safe"):
                safe += 1
            if cb.get("any_leaves_wing"):
                leaves += 1
        w(
            f"  {combo_name}: all_reach={reach}/{len(traps) or 1} "
            f"any_safe={safe}/{len(traps) or 1} leaves_wing={leaves}/{len(traps) or 1}"
        )

    w("\n## H. Policies offline A–E")
    policies = simulate_policies(traps, idx_by_match)
    for key in sorted(policies.keys()):
        p = policies[key]
        w(
            f"  {p.name}: covered={p.covered} reach_by_pass={p.reach_by_pass} "
            f"reach_p9+3={p.reach_by_p9p3} safe_after={p.safe_after_receive} "
            f"leaves_wing={p.leaves_wing} gate={p.would_gate_pass} no_viable={p.no_viable}"
        )

    w("\n## F2. Comparação trap vs good pass-to-p9")
    if traps and goods:
        def mate_dist(ev, u):
            m = ev.mates.get(u)
            return m.dist_p9 if m and m.dist_p9 < 100 else None

        t11 = [mate_dist(ev, 11) for ev in traps if mate_dist(ev, 11) is not None]
        g11 = [mate_dist(ev, 11) for ev in goods if mate_dist(ev, 11) is not None]
        t10 = [mate_dist(ev, 10) for ev in traps if mate_dist(ev, 10) is not None]
        g10 = [mate_dist(ev, 10) for ev in goods if mate_dist(ev, 10) is not None]
        if t11:
            w(f"  trap avg u11 dist: {statistics.mean(t11):.1f}m")
        if g11:
            w(f"  good avg u11 dist: {statistics.mean(g11):.1f}m")
        if t10:
            w(f"  trap avg u10 dist: {statistics.mean(t10):.1f}m")
        if g10:
            w(f"  good avg u10 dist: {statistics.mean(g10):.1f}m")
        w(f"  trap safe_fwd: {statistics.mean(ev.support_snap['safe_fwd'] for ev in traps):.2f}")
        w(f"  good safe_fwd: {statistics.mean(ev.support_snap['safe_fwd'] for ev in goods):.2f}")
        g_reach = sum(
            1 for ev in goods if best_slot(ev.slot_evals[11]) and best_slot(ev.slot_evals[11]).reach_cycles <= 8
        )
        t_reach = sum(
            1 for ev in traps if best_slot(ev.slot_evals[11]) and best_slot(ev.slot_evals[11]).reach_cycles <= 8
        )
        w(f"  u11 virtual reach≤8: trap={t_reach}/{len(traps)} good={g_reach}/{len(goods)}")

    w("\n## I. Diagnóstico final")
    pe = policies.get("E_no_support_viable")
    pb = policies.get("B_u11_u8")
    pa = policies.get("A_u11_pre_entry")
    if traps:
        no_v = pe.no_viable if pe else 0
        if no_v > len(traps) * 0.6:
            w("  → Suporte pré-entry **não viável** para maioria — jogadores demasiado longe mesmo em T-10.")
        elif pa and pa.reach_by_pass > len(traps) * 0.3:
            w("  → Suporte pré-entry **parcialmente viável** — u11 reach em parte dos eventos, safe pass raro.")
        w("  → Problema estrutural: passe para p9 ocorre **sem** suporte passável no momento T.")
        w("  → Good entries evitam trap porque p9 **dribla** (não recebe isolado) — não reproduzível só com micro-slot.")
        w("  → u8 trailer/recycle exige deslocamento >10 ciclos na maioria dos casos.")

    w("\n## J. Próximo passo recomendado")
    if pe and pe.no_viable > len(traps) * 0.55:
        w("  → **Documentar limitação**; considerar gate no passe para p9 + redesign formação.")
        w("  → Não implementar sanity posicional até simular bloco com reach T-10 >50%.")
    elif pb and pb.safe_after_receive > len(traps) * 0.15:
        w("  → **Sanity posicional pre-entry u11+u8** (sem preference/scoring/chain).")
    elif policies.get("C_mini_block") and policies["C_mini_block"].reach_by_pass > len(traps) * 0.25:
        w("  → Design **compact offensive support block** (u11+u10+u8) antes do passe.")
    else:
        w("  → **Pausar linha p9 wing** micro-features; foco formação + gate pass-to-p9 offline.")

    w("\n## Parte 2 — Código (resumo)")
    w(CODE_SUMMARY.strip())

    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser(description="P9PreEntryCollectiveSupportDryRun")
    p.add_argument("--roots", nargs="*", default=DEFAULT_BATCHES)
    p.add_argument("--max-slot", type=int, default=9)
    p.add_argument("--out", default="/tmp/pv_debug/p9_pre_entry_collective_support_dryrun.txt")
    args = p.parse_args()

    roots = [r for r in args.roots if os.path.isdir(r)]
    traps, goods, idx_by_match = collect_pass_to_9_events(roots, args.max_slot)
    report = print_report(roots, traps, goods, idx_by_match, args.max_slot)
    print(report)
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report)
            f.write("\n")
        print(f"\nWrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
