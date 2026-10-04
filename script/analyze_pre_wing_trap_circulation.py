#!/usr/bin/env python3
"""PreWingTrapCirculationAudit — how p9 ends up trapped on blocked wing (dry-run).

Reconstructs trap origins from game-analysis archives (kick_decision, cycle_snapshot,
wing_blocked_corridor_exit_audit, safety_audit, chain_action_candidates).

Does not change gameplay.
"""

from __future__ import annotations

import argparse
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
DIST_MIN = 35.0
DIST_MAX = 60.0
MIN_CARRIER_ABS_Y = 15.0
LOOKBACKS = (1, 3, 5, 10, 20)
MARK_SAFE = 5.0

DEFAULT_ROOTS = [
    "/tmp/pv_debug/batch_runs/blocked_wing_inside_safety_collect_20260528_232047",
    "/tmp/pv_debug/batch_runs/blocked_wing_inside_opportunity_20260528_222926",
    "/tmp/pv_debug/batch_runs/wing_blocked_corridor_exit_audit_20260528",
    "/tmp/pv_debug/batch_runs/wing_pass_lane_blocker_audit_20260528",
]

ORIGIN_LABELS = (
    "pass_to_9_into_blocked_wing",
    "p9_dribbled_into_blocked_wing",
    "p9_received_already_trapped",
    "failed_forward_progression_then_wing",
    "recycle_available_but_not_used",
    "switch_available_but_not_used",
    "no_safe_alternative_before_trap",
    "unknown",
)


def load_jsonl(path: str):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def list_matches(root: str) -> list[str]:
    return sorted(glob.glob(os.path.join(root, "match_*")))


def read_validation(match_dir: str) -> bool:
    path = os.path.join(match_dir, "archive_validation.json")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as f:
        return bool(json.load(f).get("valid"))


def vec(row: dict, key: str) -> dict[str, float] | None:
    v = row.get(key)
    if isinstance(v, dict) and isinstance(v.get("x"), (int, float)) and isinstance(
        v.get("y"), (int, float)
    ):
        return {"x": float(v["x"]), "y": float(v["y"])}
    return None


def dist_to_goal(pos: dict[str, float]) -> float:
    return math.hypot(pos["x"] - GOAL_X, pos["y"] - GOAL_Y)


def attack_lane(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def is_wing_trap_zone(dist: float | None, lane: str | None, abs_y: float | None) -> bool:
    if dist is None or lane != "wing":
        return False
    if not (DIST_MIN < float(dist) <= DIST_MAX):
        return False
    if abs_y is not None and abs_y < MIN_CARRIER_ABS_Y:
        return False
    return True


def pass_direction(carrier_x: float, target_x: float) -> str:
    if target_x > carrier_x + 0.5:
        return "forward"
    if target_x < carrier_x - 0.5:
        return "backward"
    return "lateral"


@dataclass
class KickRow:
    cycle: int
    unum: int
    kickable: bool
    selected_action: str
    receiver_unum: int
    self_pos: dict[str, float] | None
    ball_pos: dict[str, float] | None
    target_point: dict[str, float] | None
    self_lane: str
    ball_lane: str
    self_dist: float
    ball_dist: float
    pass_direction: str
    chain_first_action: str
    raw: dict


@dataclass
class MatchIndex:
    batch: str
    match: str
    match_dir: str
    kick_by_cycle: dict[int, KickRow] = field(default_factory=dict)
    kick_by_unum_cycle: dict[tuple[int, int], KickRow] = field(default_factory=dict)
    p9_kick_by_cycle: dict[int, KickRow] = field(default_factory=dict)
    snapshot_by_cycle: dict[int, dict] = field(default_factory=dict)
    chain_by_cycle: dict[int, dict] = field(default_factory=dict)
    blocked_audit_by_cycle: dict[int, dict] = field(default_factory=dict)
    choice_score_by_cycle: dict[int, dict] = field(default_factory=dict)
    safety_audit_by_cycle: dict[int, dict] = field(default_factory=dict)


def build_match_index(batch: str, match_dir: str) -> MatchIndex:
    match = os.path.basename(match_dir)
    idx = MatchIndex(batch=batch, match=match, match_dir=match_dir)

    snap_path = os.path.join(match_dir, "cycle_snapshot.jsonl")
    for r in load_jsonl(snap_path):
        if r.get("type") != "cycle_snapshot":
            continue
        c = int(r.get("cycle", -1))
        if c >= 0:
            idx.snapshot_by_cycle[c] = r

    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            t = r.get("type")
            c = int(r.get("cycle", -1))
            if c < 0:
                continue
            if t == "kick_decision":
                row = KickRow(
                    cycle=c,
                    unum=unum,
                    kickable=bool(r.get("kickable")),
                    selected_action=str(r.get("selected_action") or ""),
                    receiver_unum=int(r.get("receiver_unum") or 0),
                    self_pos=vec(r, "self_pos"),
                    ball_pos=vec(r, "ball_pos"),
                    target_point=vec(r, "target_point"),
                    self_lane=str(r.get("self_lane") or r.get("lane") or ""),
                    ball_lane=str(r.get("ball_lane") or ""),
                    self_dist=float(r.get("self_dist_to_goal") or r.get("dist_to_goal") or -1),
                    ball_dist=float(r.get("ball_dist_to_goal") or -1),
                    pass_direction=str(r.get("pass_direction") or ""),
                    chain_first_action=str(r.get("chain_first_action_type") or ""),
                    raw=r,
                )
                idx.kick_by_unum_cycle[(unum, c)] = row
                if unum == 9:
                    idx.p9_kick_by_cycle[c] = row
                if row.kickable:
                    idx.kick_by_cycle[c] = row
            elif t == "chain_action_candidates" and unum == 9:
                idx.chain_by_cycle[c] = r
            elif t == "wing_blocked_corridor_exit_audit" and unum == 9:
                ac = int(r.get("anchor_cycle", c))
                idx.blocked_audit_by_cycle[ac] = r
            elif t == "wing_blocked_corridor_exit_choice_score" and unum == 9:
                ac = int(r.get("anchor_cycle", r.get("cycle", c)))
                idx.choice_score_by_cycle[ac] = r
            elif t == "blocked_wing_inside_dribble_safety_audit" and unum == 9:
                idx.safety_audit_by_cycle[c] = r
    return idx


def find_holder_at(idx: MatchIndex, cycle: int) -> KickRow | None:
    if cycle in idx.kick_by_cycle:
        return idx.kick_by_cycle[cycle]
    best: KickRow | None = None
    best_d = 10**9
    for c in range(cycle, max(0, cycle - 5) - 1, -1):
        if c in idx.kick_by_cycle:
            d = cycle - c
            if d < best_d:
                best_d = d
                best = idx.kick_by_cycle[c]
    return best


def snapshot_ball(idx: MatchIndex, cycle: int) -> dict[str, Any] | None:
    if cycle in idx.snapshot_by_cycle:
        return idx.snapshot_by_cycle[cycle]
    for c in range(cycle, max(0, cycle - 55) - 1, -1):
        if c in idx.snapshot_by_cycle:
            return idx.snapshot_by_cycle[c]
    return None


def p9_state_at(idx: MatchIndex, cycle: int) -> dict[str, Any]:
    row = idx.p9_kick_by_cycle.get(cycle)
    snap = snapshot_ball(idx, cycle)
    pos = row.self_pos if row and row.self_pos else None
    if not pos and snap:
        pos = vec(snap, "self_pos")
    dist = row.self_dist if row and row.self_dist > 0 else None
    lane = row.self_lane if row else ""
    abs_y = abs(pos["y"]) if pos else None
    if dist is None and pos:
        dist = dist_to_goal(pos)
    if not lane and pos:
        lane = attack_lane(pos["y"])
    return {
        "cycle": cycle,
        "pos": pos,
        "lane": lane,
        "dist_to_goal": dist,
        "abs_y": abs_y,
        "kickable": bool(row and row.kickable),
    }


def teammate_pos_at(idx: MatchIndex, unum: int, cycle: int) -> dict[str, float] | None:
    row = idx.kick_by_unum_cycle.get((unum, cycle))
    if row and row.self_pos:
        return row.self_pos
    for c in range(cycle, max(0, cycle - 8) - 1, -1):
        row = idx.kick_by_unum_cycle.get((unum, c))
        if row and row.self_pos:
            return row.self_pos
    return None


def lookback_snap(idx: MatchIndex, anchor: int, delta: int) -> dict[str, Any]:
    c = anchor - delta
    holder = find_holder_at(idx, c)
    p9 = p9_state_at(idx, c)
    snap = snapshot_ball(idx, c)
    ball_pos = vec(snap, "ball_pos") if snap else None
    if holder and holder.ball_pos:
        ball_pos = holder.ball_pos
    ball_lane = attack_lane(ball_pos["y"]) if ball_pos else ""
    ball_dist = dist_to_goal(ball_pos) if ball_pos else -1.0
    return {
        "cycle": c,
        "holder_unum": holder.unum if holder else 0,
        "holder_action": holder.selected_action if holder else "",
        "holder_receiver": holder.receiver_unum if holder else 0,
        "ball_pos": ball_pos,
        "ball_lane": ball_lane,
        "ball_dist_to_goal": ball_dist,
        "p9_pos": p9.get("pos"),
        "p9_lane": p9.get("lane"),
        "p9_dist_to_goal": p9.get("dist_to_goal"),
        "p10_pos": teammate_pos_at(idx, 10, c),
        "p11_pos": teammate_pos_at(idx, 11, c),
    }


def possession_path(idx: MatchIndex, anchor: int, max_back: int = 20) -> list[dict[str, Any]]:
    path: list[dict[str, Any]] = []
    for c in range(anchor, max(0, anchor - max_back) - 1, -1):
        holder = find_holder_at(idx, c)
        if not holder:
            continue
        path.append(
            {
                "cycle": c,
                "holder": holder.unum,
                "action": holder.selected_action,
                "receiver": holder.receiver_unum,
                "pass_dir": holder.pass_direction,
                "p9": p9_state_at(idx, c),
            }
        )
    return path


def find_pass_to_p9(path: list[dict[str, Any]]) -> dict[str, Any] | None:
    for step in path:
        if (
            step["action"] == "pass"
            and step["receiver"] == 9
            and step["holder"] != 9
        ):
            return step
    return None


def scan_chain_alternatives(chain: dict | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "safe_pass_10_11": None,
        "safe_pass_5_8": None,
        "safe_switch": None,
        "safe_recycle": None,
        "safe_central_dribble": None,
        "safe_backward_pass": None,
        "best_better_than_pass_to_wing": None,
    }
    if not chain:
        return out

    best_wing_to_9: dict | None = None
    for cand in chain.get("top_candidates") or []:
        at = cand.get("action_type") or cand.get("candidate_action_type")
        tp = cand.get("target_point") or {}
        tx = float(tp.get("x", 0))
        ty = float(tp.get("y", 0))
        lane = cand.get("target_lane") or attack_lane(ty)
        safe = bool(cand.get("safe_with_noise")) and float(cand.get("action_danger", 99)) <= 0
        margin = int(cand.get("opponent_min_dif_cycle", -99))
        if margin < 0:
            margin = 1 if safe else 0
        rec = {
            "action": at,
            "lane": lane,
            "target": tp,
            "score": float(cand.get("evaluation", 0)),
            "safe_with_noise": safe,
            "danger_eval": float(cand.get("danger_eval_penalty", 0)),
            "intercept_margin": margin,
            "target_dist_to_goal": float(cand.get("target_dist_to_goal", -1)),
            "target_abs_y": float(cand.get("target_abs_y", abs(ty))),
            "receiver": int(cand.get("receiver_unum") or 0),
        }
        if at == "pass":
            recv = int(cand.get("receiver_unum") or cand.get("target_player_unum") or 0)
            if recv in (10, 11) and safe and out["safe_pass_10_11"] is None:
                out["safe_pass_10_11"] = rec
            if recv in (5, 6, 7, 8) and safe and out["safe_pass_5_8"] is None:
                out["safe_pass_5_8"] = rec
            if lane in ("half_space", "center") and safe and out["safe_switch"] is None:
                out["safe_switch"] = rec
            if cand.get("pass_direction") == "backward" or tp.get("x", 0) < chain.get(
                "self_pos", {}
            ).get("x", 0):
                if safe and out["safe_backward_pass"] is None:
                    out["safe_backward_pass"] = rec
        if at == "dribble" and lane in ("center", "half_space") and safe:
            if out["safe_central_dribble"] is None:
                out["safe_central_dribble"] = rec
        if at == "dribble" and lane == "wing" and safe:
            if best_wing_to_9 is None or rec["score"] > best_wing_to_9["score"]:
                best_wing_to_9 = rec

    if best_wing_to_9:
        out["best_better_than_pass_to_wing"] = best_wing_to_9
    return out


def classify_origin(
    idx: MatchIndex,
    anchor: int,
    path: list[dict[str, Any]],
    audit: dict | None,
    pre_alt: dict[str, Any],
) -> str:
    alts = (audit or {}).get("alternatives") or {}
    pass9 = find_pass_to_p9(path)
    holder_m1 = find_holder_at(idx, anchor - 1)

    if pass9:
        p9_at_pass = pass9["p9"]
        if is_wing_trap_zone(
            p9_at_pass.get("dist_to_goal"),
            p9_at_pass.get("lane"),
            p9_at_pass.get("abs_y"),
        ):
            return "p9_received_already_trapped"
        if alts.get("safe_recycle"):
            return "recycle_available_but_not_used"
        if alts.get("switch_pass"):
            return "switch_available_but_not_used"
        return "pass_to_9_into_blocked_wing"

    if alts.get("safe_recycle"):
        return "recycle_available_but_not_used"
    if alts.get("switch_pass"):
        return "switch_available_but_not_used"

    if holder_m1 and holder_m1.unum == 9:
        act = holder_m1.selected_action
        if act == "dribble":
            tp = holder_m1.target_point
            if tp and is_wing_trap_zone(
                dist_to_goal(tp),
                attack_lane(tp["y"]),
                abs(tp["y"]),
            ):
                return "p9_dribbled_into_blocked_wing"
        if act == "pass" and holder_m1.receiver_unum in (10, 11):
            return "failed_forward_progression_then_wing"

    consecutive_p9 = sum(1 for s in path if s["holder"] == 9)
    if consecutive_p9 >= 3:
        return "p9_dribbled_into_blocked_wing"

    if (
        not pre_alt.get("safe_pass_10_11")
        and not pre_alt.get("safe_pass_5_8")
        and not pre_alt.get("safe_switch")
        and not pre_alt.get("safe_recycle")
        and not pre_alt.get("safe_backward_pass")
    ):
        return "no_safe_alternative_before_trap"

    return "unknown"


def followup_from_audit(audit: dict | None, key: str) -> dict[str, bool]:
    fu = (audit or {}).get(key) or {}
    return {
        "possession_kept": bool(fu.get("possession_kept") or fu.get("p9_kickable")),
        "lost_possession": bool(fu.get("lost_possession")),
        "dist_improved": bool(fu.get("dist_improved")),
        "abs_y_improved": bool(fu.get("abs_y_improved")),
        "left_wing": bool(fu.get("left_wing")),
        "went_backward": bool(fu.get("ball_dist_to_goal", 0) > 0)
        and audit
        and fu.get("dist_improved") is False
        and fu.get("ball_lane") == "wing",
    }


@dataclass
class TrapRecord:
    batch: str
    match: str
    cycle: int
    dist_to_goal: float
    abs_y: float
    origin: str
    prev_holder: int
    prev_action: str
    pass_to_9_cycle: int | None
    lookbacks: dict[int, dict]
    pre_alternatives: dict[str, Any]
    audit_alternatives: dict[str, Any]
    selected_at_trap: str
    follow: dict[int, dict[str, bool]]
    avoidable_score: float = 0.0

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.batch, self.match, self.cycle)


def discover_anchors(idx: MatchIndex) -> list[int]:
    """Only cycles with confirmed blocked-wing corridor diagnostic."""
    cycles: set[int] = set()
    cycles.update(idx.blocked_audit_by_cycle.keys())
    cycles.update(idx.safety_audit_by_cycle.keys())
    for c, r in idx.choice_score_by_cycle.items():
        if r.get("best_dribble_inside") or r.get("selected"):
            cycles.add(int(r.get("anchor_cycle", c)))
    return sorted(cycles)


def build_trap(idx: MatchIndex, cycle: int) -> TrapRecord | None:
    p9 = idx.p9_kick_by_cycle.get(cycle) or find_holder_at(idx, cycle)
    if not p9 or p9.unum != 9:
        p9s = p9_state_at(idx, cycle)
        if not p9s.get("kickable") and not idx.blocked_audit_by_cycle.get(cycle):
            return None
    row = idx.p9_kick_by_cycle.get(cycle)
    dist = row.self_dist if row else p9_state_at(idx, cycle).get("dist_to_goal", -1)
    lane = row.self_lane if row else p9_state_at(idx, cycle).get("lane", "")
    abs_y = abs(row.self_pos["y"]) if row and row.self_pos else p9_state_at(idx, cycle).get("abs_y")
    if not is_wing_trap_zone(dist, lane, abs_y):
        if cycle not in idx.blocked_audit_by_cycle and cycle not in idx.safety_audit_by_cycle:
            return None

    audit = (
        idx.blocked_audit_by_cycle.get(cycle)
        or idx.safety_audit_by_cycle.get(cycle)
        or idx.choice_score_by_cycle.get(cycle)
    )
    path = possession_path(idx, cycle, 20)
    pre_cycle = cycle - 1
    pre_holder = find_holder_at(idx, pre_cycle)
    chain_cycle = pre_holder.cycle if pre_holder else pre_cycle
    pre_alt = scan_chain_alternatives(idx.chain_by_cycle.get(chain_cycle))
    origin = classify_origin(idx, cycle, path, audit, pre_alt)

    lookbacks = {d: lookback_snap(idx, cycle, d) for d in LOOKBACKS}
    pass9 = find_pass_to_p9(path)

    prev_holder = pre_holder.unum if pre_holder else 0
    prev_action = pre_holder.selected_action if pre_holder else ""

    follow: dict[int, dict[str, bool]] = {}
    for h, label in ((1, "after_1"), (3, "after_3"), (5, "after_5"), (10, "after_10")):
        fu = followup_from_audit(audit, label)
        follow[h] = fu

    sel = ""
    if row:
        sel = row.selected_action
    elif audit:
        sel = str(audit.get("selected_action") or "")

    avoidable = 0.0
    alts = (audit or {}).get("alternatives") or {}
    if alts.get("safe_recycle") or alts.get("switch_pass"):
        avoidable += 2.0
    if origin in ("recycle_available_but_not_used", "switch_available_but_not_used"):
        avoidable += 3.0
    if origin == "pass_to_9_into_blocked_wing":
        avoidable += 2.0
    if follow.get(5, {}).get("lost_possession"):
        avoidable += 1.0

    return TrapRecord(
        batch=idx.batch,
        match=idx.match,
        cycle=cycle,
        dist_to_goal=float(dist or -1),
        abs_y=float(abs_y or -1),
        origin=origin,
        prev_holder=prev_holder,
        prev_action=prev_action,
        pass_to_9_cycle=pass9["cycle"] if pass9 else None,
        lookbacks=lookbacks,
        pre_alternatives=pre_alt,
        audit_alternatives=alts,
        selected_at_trap=sel,
        follow=follow,
        avoidable_score=avoidable,
    )


def collect_traps(roots: list[str]) -> list[TrapRecord]:
    traps: list[TrapRecord] = []
    seen: set[tuple[str, int]] = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root.rstrip("/"))
        for match_dir in list_matches(root):
            if not read_validation(match_dir):
                continue
            idx = build_match_index(batch, match_dir)
            for c in discover_anchors(idx):
                key = (idx.match, c)
                if key in seen:
                    continue
                tr = build_trap(idx, c)
                if tr:
                    seen.add(key)
                    traps.append(tr)
    return traps


def print_report(roots: list[str], traps: list[TrapRecord]) -> None:
    print("=== PreWingTrapCirculationAudit ===\n")

    print("A. Lotes analisados")
    for r in roots:
        if not os.path.isdir(r):
            print(f"  {r}  (missing)")
            continue
        nv = sum(1 for d in list_matches(r) if read_validation(d))
        print(f"  {r}  valid_matches={nv}")

    print("\nB. Traps p9 wing 35–60 (corredor bloqueado / audit)")
    print(f"  total={len(traps)}")

    origins = Counter(t.origin for t in traps)
    print("\nC. Como a trap nasceu")
    for lab in ORIGIN_LABELS:
        n = origins.get(lab, 0)
        if n:
            print(f"  {lab}: {n}")

    prev_actions = Counter(
        f"u{t.prev_holder}:{t.prev_action}" for t in traps if t.prev_holder
    )
    print("\nD. Ação imediatamente anterior mais comum")
    for k, n in prev_actions.most_common(10):
        print(f"  {k}: {n}")

    carriers = Counter()
    for t in traps:
        if t.pass_to_9_cycle:
            lb = t.lookbacks.get(min(LOOKBACKS, key=lambda x: abs(x - (t.cycle - t.pass_to_9_cycle))))
            for d in LOOKBACKS:
                snap = t.lookbacks.get(d)
                if snap and snap.get("cycle") == t.pass_to_9_cycle:
                    carriers[snap.get("holder_unum", 0)] += 1
                    break
            else:
                carriers[t.prev_holder] += 1
        elif t.prev_holder:
            carriers[t.prev_holder] += 1
    print("\nE. Carriers que mais colocam o 9 na trap (passe para 9 ou último holder)")
    for u, n in carriers.most_common(10):
        if u <= 0:
            continue
        print(f"  player_{u:02d}: {n}")

    recycle_avail = sum(1 for t in traps if t.audit_alternatives.get("safe_recycle"))
    switch_avail = sum(1 for t in traps if t.audit_alternatives.get("switch_pass"))
    prog_1011 = sum(1 for t in traps if t.pre_alternatives.get("safe_pass_10_11"))
    print("\nF. Alternativas antes / no momento da trap")
    print(f"  safe_recycle no audit (p9 com bola): {recycle_avail}/{len(traps)}")
    print(f"  switch_pass no audit: {switch_avail}/{len(traps)}")
    print(f"  safe_pass_10_11 em chain (ciclo anterior): {prog_1011}/{len(traps)}")

    sup_10 = sum(1 for t in traps if t.pre_alternatives.get("safe_pass_10_11"))
    sup_11 = sup_10
    print("\nG. Suporte 10/11 antes da trap (proxy chain safe pass)")
    print(f"  passe seguro 10/11 disponível no ciclo pré-trap: {sup_10}/{len(traps)}")

    print("\nH. Follow-up depois da trap")
    for h in (1, 3, 5, 10):
        fu = Counter()
        for t in traps:
            for k, v in (t.follow.get(h) or {}).items():
                if v:
                    fu[k] += 1
        print(f"  +{h}: {dict(fu)}")

    avoidable = sorted(traps, key=lambda t: -t.avoidable_score)
    print("\nI. Top 20 traps evitáveis")
    for i, t in enumerate(avoidable[:20], 1):
        print(
            f"  {i}. {t.match} c{t.cycle} origin={t.origin} prev=u{t.prev_holder}:{t.prev_action} "
            f"recycle={t.audit_alternatives.get('safe_recycle')} switch={t.audit_alternatives.get('switch_pass')} "
            f"sel={t.selected_at_trap} lost+5={t.follow.get(5, {}).get('lost_possession')}"
        )

    print("\n  Top 20: nenhuma variação safe / sem alternativa")
    hard = [t for t in traps if t.origin == "no_safe_alternative_before_trap"]
    for i, t in enumerate(hard[:20], 1):
        print(f"  {i}. {t.match} c{t.cycle} prev=u{t.prev_holder}:{t.prev_action}")

    print("\n  Top 20: safe no audit mas pouco ganho (+1 dist/abs_y)")
    weak = sorted(
        [t for t in traps if t.follow.get(1, {}).get("possession_kept")],
        key=lambda t: t.dist_to_goal,
    )
    for i, t in enumerate(weak[:20], 1):
        print(f"  {i}. {t.match} c{t.cycle} origin={t.origin} d={t.dist_to_goal:.1f}")

    print("\nJ. Diagnóstico")
    if origins.get("pass_to_9_into_blocked_wing", 0) >= len(traps) * 0.25:
        print("  - Evitar passe para o 9 na wing com corredor bloqueado.")
    if origins.get("p9_dribbled_into_blocked_wing", 0) >= len(traps) * 0.2:
        print("  - O 9 conduz sozinho até a armadilha; revisar progressão/drible na wing.")
    if recycle_avail + switch_avail >= len(traps) * 0.4:
        print("  - Recycle/switch existia no momento da trap mas não foi escolhido.")
    if prog_1011 >= len(traps) * 0.3:
        print("  - Havia passe seguro para 10/11 um ciclo antes; suporte central subutilizado.")
    if origins.get("no_safe_alternative_before_trap", 0) >= len(traps) * 0.3:
        print("  - Em muitos casos não havia alternativa segura clara no chain log.")
    if len(traps) < 30:
        print(f"  - Amostra pequena ({len(traps)} traps); rodar coleta até >=30 eventos.")

    print("\nK. Próximo experimento (sem implementar comportamento)")
    print("  1) Não A/B cut-in/inside preference.")
    print("  2) Coleta com PreWingTrapCirculationAudit dedicado se faltar lookback -20.")
    print("  3) Priorizar política de passe: não alimentar p9 na wing bloqueada; recycle/switch antes.")
    print("  4) Analisar carriers 10/11/8 que passam para 9 vs progressão falhada.")


def main() -> None:
    ap = argparse.ArgumentParser(description="PreWingTrapCirculationAudit")
    ap.add_argument("--roots", nargs="+", default=DEFAULT_ROOTS)
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]
    if not roots:
        raise SystemExit("no valid --roots")
    traps = collect_traps(roots)
    print_report(roots, traps)


if __name__ == "__main__":
    main()
