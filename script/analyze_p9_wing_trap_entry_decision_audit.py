#!/usr/bin/env python3
"""
P9WingTrapEntryDecisionAudit — offline diagnosis of how p9/ball enters wing trap
and whether safe alternatives existed at entry time.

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
    pct,
    vec_xy,
)
from analyze_pre_wing_trap_circulation import (  # noqa: E402
    KickRow,
    build_match_index,
    find_holder_at,
    find_pass_to_p9,
    is_wing_trap_zone,
    list_matches,
    possession_path,
    read_validation,
    scan_chain_alternatives,
    snapshot_ball,
    p9_state_at,
    teammate_pos_at,
    lookback_snap,
)

DEFAULT_BATCHES = [
    "/tmp/pv_debug/batch_runs/p9_explicit_wing_cut_in_dribble_sanity_20260630_131907",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333",
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250",
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_intermediate_slot_sanity_20260629_114757",
]

WING_ABS_Y = 18.0
DIST_MIN = 35.0
DIST_MAX = 60.0
LOOKBACKS = (1, 3, 5, 10, 20)
ENTRY_TYPES = (
    "pass_to_p9_wing_entry",
    "p9_self_dribble_entry",
    "p9_repeated_wing_dribble_entry",
    "teammate_dribble_to_p9_wing_side",
    "lateral_pass_entry",
    "forced_clearance_or_no_alternative",
    "unknown",
)

CODE_SUMMARY = """
### Onde a decisão de entrada é tomada

| Decisão | Onde |
|---------|------|
| Passe para p9 na wing | `StrictCheckPassGenerator` + BFS `ActionChainGraph`; score unificado evaluator |
| Dribble p9 para wing | `ShortDribbleGenerator`, `ActGen_ImprovedDribble`, `ActGen_SimpleDribble` |
| Repeated wing dribble | Mesmo pool; sem memória de trap no gerador |
| Score / tie-break | `SampleFieldEvaluator` (**ball_x** dominante); `choose_better_action` opp_cycle/x |
| PassTo9TrapRiskPenalty | Só passes **para** p9 — **pausado**; não cobre dribble self-entry |
| P9WingTrapDribblePenalty | **Pós-entry** rerank — pausado; reroute wing→wing |
| Explicit cut-in | **Pós-entry** pool injection — pausado; safety 100% block |

### Gates existentes?

| Gate | Existe? |
|------|---------|
| "passar para p9 isolado na wing" | **Parcial** — `PassTo9TrapRiskPenalty` (off); sem gate dribble-entry |
| "entrar na wing sem suporte" | **Não** no score; audits offline (`offensive_support_snapshot`) |
| Penalidade trap state | **Não** no evaluator; só features pausadas pós-seleção |
| Detectar trap antes de entrar | **Não** — progression/support mede depois |

### Respostas diretas

- Entrada vem mais de **passe para p9** ou **drible do p9**? → medido em C (distribuição entry types).
- Suporte chega tarde? → medido em E (distância u8/u10/u11 no entry).
- Alternativa segura no entry? → medido em F + Policy D/E.
- Intervenção correta antes de receber bola? → Policy B se pass_to_p9 domina com alt.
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


def discover_match_dirs(root: str, max_slot: int | None = None) -> list[tuple[str, str]]:
    """Return (batch_label, match_dir) deduped by slot when max_slot set."""
    out: list[tuple[str, str]] = []
    if not os.path.isdir(root):
        return out
    label = root.rstrip("/")
    arms = [
        p
        for p in (
            glob.glob(os.path.join(root, "experiment"))
            + glob.glob(os.path.join(root, "baseline"))
            + glob.glob(os.path.join(root, "arm_*"))
        )
        if os.path.isdir(p)
    ]
    roots = arms if arms else [root]
    for r in roots:
        blabel = label if r == root else f"{label}/{os.path.basename(r)}"
        by_slot: dict[int, str] = {}
        for md in list_matches(r):
            vf = os.path.join(md, "archive_validation.json")
            ok = read_validation(md) or bool(glob.glob(os.path.join(md, "player_09_decision.jsonl")))
            if not ok:
                continue
            parts = os.path.basename(md).split("_")
            slot = int(parts[1]) if len(parts) >= 2 and parts[0] == "match" and parts[1].isdigit() else 999
            if max_slot and (slot < 1 or slot > max_slot):
                continue
            if slot < 900:
                prev = by_slot.get(slot)
                if not prev or os.path.basename(md) < os.path.basename(prev):
                    by_slot[slot] = md
            else:
                out.append((blabel, md))
        for slot in sorted(by_slot):
            out.append((blabel, by_slot[slot]))
    return out


def attach_progression(idx, match_dir: str) -> None:
    prog = load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl"))
    idx.prog_by_cycle = {
        int(r["cycle"]): r
        for r in prog
        if r.get("type") == "offensive_progression_snapshot" and isinstance(r.get("cycle"), int)
    }
    support = load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))
    idx.support_snaps = {
        int(r["cycle"]): r
        for r in support
        if r.get("type") == "offensive_support_snapshot" and isinstance(r.get("cycle"), int)
    }
    shoot = load_jsonl(os.path.join(match_dir, "player_09_shoot.jsonl"))
    idx.shoot_by_cycle = {
        int(r["cycle"]): r
        for r in shoot
        if r.get("type") == "shoot_generator_summary" and r.get("kickable") and isinstance(r.get("cycle"), int)
    }


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def in_wing_zone(dist: float | None, lane: str | None, abs_y: float | None) -> bool:
    return is_wing_trap_zone(dist, lane, abs_y if abs_y is not None else WING_ABS_Y)


def followup_at(idx, anchor: int) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    anchor_prog = idx.prog_by_cycle.get(anchor, {})
    anchor_dist = float(anchor_prog.get("ball_carrier_dist_to_goal") or 0)
    for h in HORIZONS:
        cyc = anchor + h
        fu: dict[str, Any] = {}
        prog = idx.prog_by_cycle.get(cyc)
        shoot = idx.shoot_by_cycle.get(cyc)
        if prog:
            carrier = prog.get("ball_carrier_unum")
            lane = str(prog.get("ball_carrier_lane") or "")
            nd = float(prog.get("ball_carrier_dist_to_goal") or 0)
            fu["possession_kept"] = carrier == 9
            fu["lost"] = carrier not in (None, 9) and carrier != 9
            fu["trap"] = lane == "wing" and nd > anchor_dist - 1.0 and h >= 3
            fu["stagnant"] = abs(nd - anchor_dist) < 1.0 if anchor_dist > 0 else False
            fu["ball_wing"] = lane == "wing"
            fu["ball_center_hs"] = lane in ("center", "half_space")
            fu["final_third"] = bool(prog.get("final_third"))
            fu["inside30"] = nd <= 30.0
        if shoot:
            fu["shoot"] = bool(shoot.get("do_shoot_success"))
        out[h] = fu
    return out


def is_trap_anchor(idx, cycle: int) -> bool:
    """Trap event at cycle: p9 wing zone + bad follow-up +3/+5."""
    snap = idx.support_snaps.get(cycle)
    p9 = idx.p9_kick_by_cycle.get(cycle)
    play_ok = True
    if snap:
        play_ok = str(snap.get("play_mode", "PlayOn")) in ("PlayOn", "play_on", "")
    if not play_ok:
        return False

    dist = lane = abs_y = None
    kickable = False
    if snap and snap.get("ball_carrier_unum") == 9:
        dist = float(snap.get("ball_carrier_dist_to_goal") or 0)
        lane = str(snap.get("ball_carrier_lane") or "")
        pos = vec_xy(snap.get("ball_carrier_pos"))
        abs_y = abs(pos[1]) if pos else None
        kickable = bool(snap.get("kickable_by_us"))
    elif p9:
        dist = p9.self_dist
        lane = p9.self_lane
        abs_y = abs(p9.self_pos["y"]) if p9.self_pos else None
        kickable = p9.kickable
    else:
        ps = p9_state_at(idx, cycle)
        dist = ps.get("dist_to_goal")
        lane = ps.get("lane", "")
        abs_y = ps.get("abs_y")
        kickable = ps.get("kickable", False)

    if abs_y is not None and abs_y < WING_ABS_Y:
        return False
    if not in_wing_zone(dist, lane, abs_y):
        return False
    if not kickable and snap is None:
        return False

    fu = followup_at(idx, cycle)
    fu3 = fu.get(3, {})
    fu5 = fu.get(5, {})
    bad3 = fu3.get("ball_wing") and (fu3.get("trap") or fu3.get("stagnant")) and not fu3.get("inside30") and not fu3.get("shoot")
    bad5 = fu5.get("ball_wing") and (fu5.get("trap") or fu5.get("stagnant")) and not fu5.get("inside30") and not fu5.get("shoot")
    if not (bad3 or bad5):
        return False
    return True


def ball_state_at(idx, cycle: int) -> dict[str, Any]:
    snap = snapshot_ball(idx, cycle)
    holder = find_holder_at(idx, cycle)
    ball_pos = vec_xy(snap.get("ball_pos")) if snap else None
    if holder and holder.ball_pos:
        ball_pos = (holder.ball_pos["x"], holder.ball_pos["y"])
    lane = lane_from_y(ball_pos[1]) if ball_pos else ""
    dist = math.hypot(52.5 - ball_pos[0], ball_pos[1]) if ball_pos else -1.0
    return {
        "cycle": cycle,
        "ball_pos": ball_pos,
        "ball_lane": lane,
        "ball_dist": dist,
        "holder": holder.unum if holder else 0,
        "holder_action": holder.selected_action if holder else "",
    }


def was_in_wing_zone(idx, cycle: int) -> bool:
    st = ball_state_at(idx, cycle)
    p9 = p9_state_at(idx, cycle)
    if in_wing_zone(st["ball_dist"], st["ball_lane"], abs(st["ball_pos"][1]) if st["ball_pos"] else None):
        return True
    if in_wing_zone(p9.get("dist_to_goal"), p9.get("lane"), p9.get("abs_y")):
        return True
    return False


def find_entry_cycle(idx, trap_cycle: int, max_back: int = 40) -> int:
    """First cycle where wing trap zone is entered (ball or p9)."""
    for c in range(trap_cycle, max(0, trap_cycle - max_back) - 1, -1):
        if not was_in_wing_zone(idx, c):
            nxt = c + 1
            if nxt <= trap_cycle and was_in_wing_zone(idx, nxt):
                return nxt
    for c in range(trap_cycle, max(0, trap_cycle - max_back) - 1, -1):
        if was_in_wing_zone(idx, c):
            return c
    return max(0, trap_cycle - 5)


def classify_entry(idx, entry_cycle: int, trap_cycle: int) -> str:
    path = possession_path(idx, trap_cycle, 25)
    pass9 = find_pass_to_p9(path)
    if pass9 and pass9["cycle"] >= entry_cycle - 2:
        return "pass_to_p9_wing_entry"

    holder = find_holder_at(idx, entry_cycle)
    if not holder:
        return "unknown"

    if holder.unum == 9:
        if holder.selected_action == "dribble":
            p9_dribbles = sum(
                1 for s in path if s["holder"] == 9 and s["action"] == "dribble" and s["cycle"] >= entry_cycle - 8
            )
            if p9_dribbles >= 2:
                return "p9_repeated_wing_dribble_entry"
            return "p9_self_dribble_entry"
        if holder.selected_action == "pass":
            return "lateral_pass_entry"
        if holder.selected_action == "hold":
            return "forced_clearance_or_no_alternative"

    if holder.selected_action == "dribble" and holder.unum != 9:
        return "teammate_dribble_to_p9_wing_side"
    if holder.selected_action == "pass" and holder.receiver_unum == 9:
        return "pass_to_p9_wing_entry"
    if holder.selected_action == "pass":
        return "lateral_pass_entry"
    return "unknown"


def support_at_entry(idx, entry_cycle: int) -> dict[str, Any]:
    snap = idx.support_snaps.get(entry_cycle)
    out: dict[str, Any] = {
        "safe_fwd": 0,
        "ahead_central": 0,
        "within_15": 0,
        "pressure": -1.0,
    }
    if snap:
        out["safe_fwd"] = int(snap.get("num_safe_forward_pass_options") or 0)
        out["ahead_central"] = int(snap.get("num_teammates_ahead_central_half_space") or 0)
        out["within_15"] = int(snap.get("num_teammates_within_15m_support_radius") or 0)
    prog = idx.prog_by_cycle.get(entry_cycle, {})
    out["pressure"] = float(prog.get("nearest_opponent_dist") or -1)
    p9_pos = vec_xy(p9_state_at(idx, entry_cycle).get("pos"))
    mates: dict[int, float] = {}
    for u in (7, 8, 10, 11):
        tp = teammate_pos_at(idx, u, entry_cycle)
        if p9_pos and tp:
            mates[u] = math.hypot(p9_pos[0] - tp["x"], p9_pos[1] - tp["y"])
        else:
            mates[u] = -1.0
    out["mate_dist"] = mates
    return out


def entry_alternatives(idx, entry_cycle: int) -> dict[str, Any]:
    holder = find_holder_at(idx, entry_cycle)
    chain_cyc = holder.cycle if holder else entry_cycle
    chain = idx.chain_by_cycle.get(chain_cyc)
    alts = scan_chain_alternatives(chain)
    sel_score = float(chain.get("selected_evaluation") or 0) if chain else 0.0
    sel_lane = str(chain.get("selected_lane") or chain.get("selected_target_lane") or "") if chain else ""
    gaps: dict[str, float] = {}
    for k, v in alts.items():
        if v and isinstance(v, dict) and "score" in v:
            gaps[k] = sel_score - v["score"]
    return {"alts": alts, "sel_score": sel_score, "sel_lane": sel_lane, "gaps": gaps, "chain": chain}


def prior_lines(entry: dict) -> dict[str, bool]:
    et = entry.get("entry_type", "")
    alts = entry.get("alternatives", {}).get("alts", {})
    return {
        "PassTo9TrapRiskPenalty": et == "pass_to_p9_wing_entry",
        "P9WingTrapDribblePenalty": et in ("p9_self_dribble_entry", "p9_repeated_wing_dribble_entry"),
        "explicit_cut_in": et in ("p9_self_dribble_entry", "p9_repeated_wing_dribble_entry"),
        "u11_short_escape": True,
        "u10_presupport": True,
        "u8_collective": True,
    }


@dataclass
class TrapEntryEvent:
    batch: str
    match: str
    cycle_trap: int
    cycle_entry: int
    cycles_to_trap: int
    entry_type: str
    entry_holder: int
    entry_action: str
    entry_target: dict | None
    lane_before: str
    lane_after: str
    entry_score: float
    support: dict[str, Any]
    alternatives: dict[str, Any]
    lookbacks: dict[int, dict]
    follow_entry: dict[int, dict]
    follow_trap: dict[int, dict]
    prior_lines: dict[str, bool]
    is_trap: bool = True


@dataclass
class GoodEntryEvent:
    batch: str
    match: str
    cycle_entry: int
    entry_type: str
    entry_action: str
    support: dict[str, Any]
    follow_entry: dict[int, dict]


@dataclass
class PolicySim:
    name: str
    affected: int = 0
    would_flip: int = 0
    leaves_wing: int = 0
    still_wing: int = 0
    abort: int = 0
    risky: int = 0


def collect_events(roots: list[str], max_slot: int | None) -> tuple[list[TrapEntryEvent], list[GoodEntryEvent]]:
    traps: list[TrapEntryEvent] = []
    goods: list[GoodEntryEvent] = []
    seen_trap: set[tuple[str, int]] = set()
    seen_good: set[tuple[str, int]] = set()

    for root in roots:
        for batch, md in discover_match_dirs(root, max_slot):
            idx = build_match_index(batch, md)
            attach_progression(idx, md)
            if not idx.prog_by_cycle:
                continue

            for c in sorted(idx.prog_by_cycle.keys()):
                if not is_trap_anchor(idx, c):
                    continue
                key = (idx.match, c)
                if key in seen_trap:
                    continue
                seen_trap.add(key)

                entry_c = find_entry_cycle(idx, c)
                et = classify_entry(idx, entry_c, c)
                holder = find_holder_at(idx, entry_c)
                before = ball_state_at(idx, entry_c - 1)
                after = ball_state_at(idx, entry_c)
                alts = entry_alternatives(idx, entry_c)
                sup = support_at_entry(idx, entry_c)
                ev = TrapEntryEvent(
                    batch=batch,
                    match=idx.match,
                    cycle_trap=c,
                    cycle_entry=entry_c,
                    cycles_to_trap=c - entry_c,
                    entry_type=et,
                    entry_holder=holder.unum if holder else 0,
                    entry_action=holder.selected_action if holder else "",
                    entry_target=holder.target_point if holder else None,
                    lane_before=before["ball_lane"],
                    lane_after=after["ball_lane"],
                    entry_score=alts["sel_score"],
                    support=sup,
                    alternatives=alts,
                    lookbacks={d: lookback_snap(idx, entry_c, d) for d in LOOKBACKS},
                    follow_entry=followup_at(idx, entry_c),
                    follow_trap=followup_at(idx, c),
                    prior_lines={},
                )
                ev.prior_lines = prior_lines({"entry_type": et, "alternatives": alts})
                traps.append(ev)

            for c in sorted(idx.support_snaps.keys()):
                snap = idx.support_snaps[c]
                if str(snap.get("play_mode", "PlayOn")) not in ("PlayOn", "play_on", ""):
                    continue
                if snap.get("ball_carrier_unum") != 9 or not snap.get("kickable_by_us"):
                    continue
                dist = float(snap.get("ball_carrier_dist_to_goal") or 0)
                lane = str(snap.get("ball_carrier_lane") or "")
                pos = vec_xy(snap.get("ball_carrier_pos"))
                abs_y = abs(pos[1]) if pos else 0
                if not in_wing_zone(dist, lane, abs_y):
                    continue
                if is_trap_anchor(idx, c):
                    continue
                fu = followup_at(idx, c)
                fu3 = fu.get(3, {})
                fu5 = fu.get(5, {})
                if fu3.get("ball_center_hs") or fu5.get("ball_center_hs"):
                    pass  # good
                elif fu3.get("inside30") or fu5.get("inside30") or fu3.get("shoot") or fu5.get("shoot"):
                    pass
                elif fu3.get("ball_wing") and not (fu3.get("trap") or fu3.get("stagnant")):
                    pass
                elif fu5.get("ball_wing") and not (fu5.get("trap") or fu5.get("stagnant")):
                    pass
                else:
                    continue
                key = (idx.match, c)
                if key in seen_good:
                    continue
                seen_good.add(key)
                et = classify_entry(idx, c, c + 5)
                holder = find_holder_at(idx, c)
                goods.append(
                    GoodEntryEvent(
                        batch=batch,
                        match=idx.match,
                        cycle_entry=c,
                        entry_type=et,
                        entry_action=holder.selected_action if holder else "",
                        support=support_at_entry(idx, c),
                        follow_entry=fu,
                    )
                )
    return traps, goods


def simulate_policies(traps: list[TrapEntryEvent]) -> dict[str, PolicySim]:
    policies = {
        "A_entry_trap_risk_penalty": PolicySim("A entry trap risk penalty"),
        "B_pass_to_p9_gate_1": PolicySim("B pass-to-p9 gap≤1"),
        "B_pass_to_p9_gate_2": PolicySim("B pass-to-p9 gap≤2"),
        "B_pass_to_p9_gate_3": PolicySim("B pass-to-p9 gap≤3"),
        "B_pass_to_p9_gate_5": PolicySim("B pass-to-p9 gap≤5"),
        "C_p9_self_dribble_gate": PolicySim("C p9 self-dribble gate"),
        "D_recycle_before_trap": PolicySim("D recycle-before-trap"),
        "E_no_alternative": PolicySim("E no safe alternative"),
    }

    for ev in traps:
        alts = ev.alternatives.get("alts", {})
        gaps = ev.alternatives.get("gaps", {})
        sup = ev.support
        no_support = sup.get("safe_fwd", 0) == 0 and sup.get("ahead_central", 0) == 0
        mates_far = all(d < 0 or d > 15 for d in sup.get("mate_dist", {}).values())
        pressure = sup.get("pressure", 99) < 5.0

        pa = policies["A_entry_trap_risk_penalty"]
        pa.affected += 1
        if no_support and mates_far and pressure:
            pa.would_flip += 1
            if alts.get("safe_switch") or alts.get("safe_recycle") or alts.get("safe_pass_10_11"):
                pa.leaves_wing += 1
            else:
                pa.still_wing += 1
        else:
            pa.abort += 1

        if ev.entry_type == "pass_to_p9_wing_entry":
            for key, thr in (
                ("B_pass_to_p9_gate_1", 1.0),
                ("B_pass_to_p9_gate_2", 2.0),
                ("B_pass_to_p9_gate_3", 3.0),
                ("B_pass_to_p9_gate_5", 5.0),
            ):
                pb = policies[key]
                pb.affected += 1
                best_alt = None
                best_sc = -1e10
                for k in ("safe_switch", "safe_recycle", "safe_pass_10_11", "safe_pass_5_8", "safe_backward_pass"):
                    a = alts.get(k)
                    if a and a.get("safe_with_noise"):
                        if a["score"] > best_sc:
                            best_sc = a["score"]
                            best_alt = a
                if best_alt and gaps.get(
                    next((kk for kk in ("safe_switch", "safe_recycle", "safe_pass_10_11", "safe_pass_5_8", "safe_backward_pass") if alts.get(kk) == best_alt), ""),
                    999,
                ) <= thr:
                    pb.would_flip += 1
                    if best_alt.get("lane") != "wing":
                        pb.leaves_wing += 1
                else:
                    pb.abort += 1

        pc = policies["C_p9_self_dribble_gate"]
        if ev.entry_type in ("p9_self_dribble_entry", "p9_repeated_wing_dribble_entry"):
            pc.affected += 1
            alt = alts.get("safe_central_dribble") or alts.get("safe_recycle") or alts.get("safe_backward_pass")
            if alt and gaps.get(
                "safe_central_dribble" if alts.get("safe_central_dribble") == alt else "safe_recycle", 999
            ) <= 3.0:
                pc.would_flip += 1
                pc.leaves_wing += 1
            else:
                pc.abort += 1

        pd = policies["D_recycle_before_trap"]
        pd.affected += 1
        if alts.get("safe_recycle") or alts.get("safe_switch") or alts.get("safe_backward_pass"):
            pd.would_flip += 1
            pd.leaves_wing += 1
        else:
            pd.abort += 1

        pe = policies["E_no_alternative"]
        pe.affected += 1
        has_safe = any(
            alts.get(k) and alts[k].get("safe_with_noise")
            for k in ("safe_switch", "safe_recycle", "safe_pass_10_11", "safe_pass_5_8", "safe_central_dribble", "safe_backward_pass")
        )
        if not has_safe:
            pe.would_flip += 1
        else:
            pe.abort += 1

    return policies


def print_report(
    roots: list[str],
    traps: list[TrapEntryEvent],
    goods: list[GoodEntryEvent],
    max_slot: int | None,
) -> str:
    lines: list[str] = []
    w = lines.append

    w("=" * 72)
    w("P9WingTrapEntryDecisionAudit")
    w("=" * 72)

    w("\n## A. Batches analisados")
    total_matches = 0
    for root in roots:
        mds = discover_match_dirs(root, max_slot)
        total_matches += len(mds)
        w(f"  {root}: {len(mds)} matches")
    w(f"  total matches: {total_matches}")

    w("\n## B. Trap entries identificadas")
    w(f"  trap events (wing x35–60, follow-up trap/stagnant +3/+5): **{len(traps)}**")
    w(f"  good wing entries (comparison cohort): **{len(goods)}**")

    w("\n## C. Distribuição tipos de entry (trap cohort)")
    et_counts = Counter(t.entry_type for t in traps)
    for et in ENTRY_TYPES:
        if et_counts.get(et):
            w(f"  {et}: {et_counts[et]} ({pct(et_counts[et], len(traps))})")
    w(f"  entry actions: {dict(Counter(f'{t.entry_action}' for t in traps))}")

    w("\n## D. Tempo entre entry e trap")
    if traps:
        gaps = [t.cycles_to_trap for t in traps]
        w(f"  mediana: {statistics.median(gaps):.0f} ciclos")
        w(f"  p25/p75: {statistics.quantiles(gaps, n=4)[0]:.0f} / {statistics.quantiles(gaps, n=4)[2]:.0f}")
        w(f"  ≤3 ciclos: {sum(1 for g in gaps if g <= 3)}/{len(gaps)} ({pct(sum(1 for g in gaps if g <= 3), len(gaps))})")
        w(f"  ≤5 ciclos: {sum(1 for g in gaps if g <= 5)}/{len(gaps)}")

    w("\n## E. Estado de suporte no entry (trap)")
    if traps:
        w(f"  avg safe_fwd passes: {statistics.mean(t.support.get('safe_fwd', 0) for t in traps):.1f}")
        w(f"  avg ahead_central: {statistics.mean(t.support.get('ahead_central', 0) for t in traps):.1f}")
        w(f"  avg within_15m mates: {statistics.mean(t.support.get('within_15', 0) for t in traps):.1f}")
        w(f"  avg nearest_opp: {statistics.mean(t.support.get('pressure', -1) for t in traps if t.support.get('pressure', -1) > 0):.1f}")
        for u in (7, 8, 10, 11):
            ds = [t.support.get("mate_dist", {}).get(u, -1) for t in traps if t.support.get("mate_dist", {}).get(u, 0) > 0]
            if ds:
                w(f"  avg dist p9→u{u}: {statistics.mean(ds):.1f}m")

    w("\n## F. Alternativas no entry (trap)")
    has_switch = sum(1 for t in traps if t.alternatives.get("alts", {}).get("safe_switch"))
    has_recycle = sum(1 for t in traps if t.alternatives.get("alts", {}).get("safe_backward_pass"))
    has_1011 = sum(1 for t in traps if t.alternatives.get("alts", {}).get("safe_pass_10_11"))
    has_central_drib = sum(1 for t in traps if t.alternatives.get("alts", {}).get("safe_central_dribble"))
    w(f"  safe_switch: {has_switch}/{len(traps) or 1}")
    w(f"  safe_backward/recycle: {has_recycle}/{len(traps) or 1}")
    w(f"  safe_pass_10_11: {has_1011}/{len(traps) or 1}")
    w(f"  safe_central_dribble: {has_central_drib}/{len(traps) or 1}")
    no_alt = sum(
        1
        for t in traps
        if not any(
            t.alternatives.get("alts", {}).get(k)
            for k in ("safe_switch", "safe_recycle", "safe_pass_10_11", "safe_pass_5_8", "safe_central_dribble", "safe_backward_pass")
        )
    )
    w(f"  sem alternativa safe no top-5 chain: {no_alt}/{len(traps) or 1}")

    w("\n## G. Comparação trap vs non-trap (good cohort)")
    if traps and goods:
        w(f"  trap pass_to_p9: {pct(sum(1 for t in traps if t.entry_type == 'pass_to_p9_wing_entry'), len(traps))}")
        w(f"  good pass_to_p9: {pct(sum(1 for g in goods if g.entry_type == 'pass_to_p9_wing_entry'), len(goods))}")
        w(f"  trap p9_self_dribble: {pct(sum(1 for t in traps if 'p9' in t.entry_type and 'dribble' in t.entry_type), len(traps))}")
        w(f"  good p9 dribble entries: {pct(sum(1 for g in goods if 'dribble' in g.entry_type), len(goods))}")
        w(f"  trap avg safe_fwd: {statistics.mean(t.support.get('safe_fwd', 0) for t in traps):.1f}")
        w(f"  good avg safe_fwd: {statistics.mean(g.support.get('safe_fwd', 0) for g in goods):.1f}")
        w(f"  trap avg u10 dist: {statistics.mean([t.support.get('mate_dist', {}).get(10, 99) for t in traps if t.support.get('mate_dist', {}).get(10, 0) > 0] or [0]):.1f}")
        w(f"  good avg u10 dist: {statistics.mean([g.support.get('mate_dist', {}).get(10, 99) for g in goods if g.support.get('mate_dist', {}).get(10, 0) > 0] or [0]):.1f}")

    w("\n## H. Policies offline A–E")
    policies = simulate_policies(traps)
    for key in sorted(policies.keys()):
        p = policies[key]
        w(f"  {p.name}: affected={p.affected} would_flip={p.would_flip} leaves_wing={p.leaves_wing} abort={p.abort}")

    w("\n## I. Diagnóstico final")
    pass_n = et_counts.get("pass_to_p9_wing_entry", 0)
    drib_n = et_counts.get("p9_self_dribble_entry", 0) + et_counts.get("p9_repeated_wing_dribble_entry", 0)
    if pass_n >= drib_n and pass_n > len(traps) * 0.25:
        w("  → Entrada dominada por **passe para p9** na wing.")
    if drib_n >= pass_n and drib_n > len(traps) * 0.25:
        w("  → Entrada dominada por **drible/repeated dribble do p9**.")
    if no_alt > len(traps) * 0.4:
        w("  → **Falta alternativa segura real** no momento da entry (limitação estrutural).")
    else:
        w("  → Alternativas safe existem em parte dos entries — problema de **scoring/seleção** (ball_x).")
    med_gap = traps and statistics.median([t.cycles_to_trap for t in traps]) or 0
    if med_gap <= 5:
        w(f"  → Janela entry→trap curta (med={med_gap:.0f}) — suporte raramente chega a tempo.")
    w("  → Features pausadas (penalty/cut-in/u10/u11) actuam **depois** da entry; não resolvem root cause.")
    w("  → `PassTo9TrapRiskPenalty` seria linha mais alinhada se pass_to_p9 domina com alt safe.")

    w("\n## J. Próximo passo recomendado")
    pb3 = policies.get("B_pass_to_p9_gate_3")
    pe = policies.get("E_no_alternative")
    if pass_n > drib_n and pb3 and pb3.would_flip > len(traps) * 0.15:
        w("  → Retomar **penalidade/gate de entrada** (PassTo9 / entry trap risk), não trap penalty pós-entry.")
    elif drib_n >= pass_n and policies.get("C_p9_self_dribble_gate", PolicySim("")).would_flip > 0:
        w("  → Sanity **entry-dribble gate** (Policy C) antes de cut-in/penalty pós-trap.")
    elif pe and pe.would_flip > len(traps) * 0.5:
        w("  → **Pausar micro-features**; documentar limitação; design formação/coletivo (u8 longe, timing).")
    else:
        w("  → Dry-run entry gate com pool completo antes de qualquer A/B.")

    w("\n## Parte 2 — Código (resumo)")
    w(CODE_SUMMARY.strip())

    w("\n## Relação linhas anteriores (trap cohort)")
    pl = Counter()
    for t in traps:
        for k, v in t.prior_lines.items():
            if v:
                pl[k] += 1
    w(f"  {dict(pl)}")

    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser(description="P9WingTrapEntryDecisionAudit")
    p.add_argument("--roots", nargs="*", default=DEFAULT_BATCHES)
    p.add_argument("--max-slot", type=int, default=9)
    p.add_argument("--out", default="/tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt")
    args = p.parse_args()

    roots = [r for r in args.roots if os.path.isdir(r)]
    traps, goods = collect_events(roots, args.max_slot)
    report = print_report(roots, traps, goods, args.max_slot)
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
