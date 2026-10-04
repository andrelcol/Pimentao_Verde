#!/usr/bin/env python3
"""PreTrapPassTo9DecisionAudit — why pass to p9 on blocked wing was chosen.

Reconstructs passer decision cycle from game-analysis archives (kick_decision,
chain_action_candidates, wing_blocked_corridor_exit_audit, trap recycle audit).

Does not change gameplay.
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

import analyze_pre_wing_trap_circulation as pre  # noqa: E402
import analyze_wing_trap_recycle_choice_score as recycle  # noqa: E402

DEFAULT_ROOT = "/tmp/pv_debug/batch_runs/wing_trap_recycle_choice_score_20260529_085040"

CLASS_LABELS = (
    "pass_to_9_was_best_safe_option",
    "pass_to_9_chosen_despite_safer_recycle",
    "pass_to_9_chosen_despite_forward_option",
    "pass_to_9_chosen_despite_switch",
    "pass_to_9_score_outlier",
    "no_good_alternative",
    "unknown",
)

CANDIDATE_BUCKETS = (
    "pass_to_9",
    "pass_to_10",
    "pass_to_11",
    "pass_to_5_8",
    "recycle",
    "switch",
    "dribble",
    "hold",
)


def pass_direction_xy(cx: float, cy: float, tx: float, ty: float, recv: int) -> str:
    if recv >= 5 and recv <= 8:
        return "support"
    if cy * ty < 0 and abs(ty) > 12:
        return "switch"
    if tx < cx - 1.0:
        return "backward"
    if tx > cx + 0.5:
        return "forward"
    return "lateral"


def is_safe_cand(c: dict) -> bool:
    return bool(c.get("safe_with_noise")) and float(c.get("action_danger", 99)) <= 0


def cand_detail(c: dict, chain: dict, selected: dict[str, Any]) -> dict[str, Any]:
    tp = c.get("target_point") or {}
    tx = float(tp.get("x", 0))
    ty = float(tp.get("y", 0))
    sp = chain.get("self_pos") or {}
    sx = float(sp.get("x", chain.get("self_x", 0)))
    sy = float(sp.get("y", 0))
    recv = int(c.get("receiver_unum") or c.get("target_player_unum") or 0)
    at = str(c.get("action_type") or c.get("candidate_action_type") or "")
    lane = str(c.get("target_lane") or pre.attack_lane(ty))
    score = float(c.get("evaluation", c.get("score", 0)))
    sel_at = str(selected.get("action_type", ""))
    sel_recv = int(selected.get("receiver_unum") or 0)
    sel_tp = selected.get("target_point") or selected.get("target") or {}
    selected_flag = False
    if at == sel_at:
        if at == "pass":
            selected_flag = recv == sel_recv and abs(tx - float(sel_tp.get("x", 0))) < 2.0
        elif at == "dribble":
            selected_flag = abs(tx - float(sel_tp.get("x", 0))) < 2.0
        else:
            selected_flag = at == sel_at
    return {
        "action_type": at,
        "receiver": recv,
        "target": tp,
        "lane": lane,
        "score": score,
        "safe_with_noise": is_safe_cand(c),
        "danger_eval": float(c.get("danger_eval_penalty", c.get("danger_eval", 0))),
        "normalized_intercept_margin": int(
            c.get("opponent_min_dif_cycle", c.get("normalized_intercept_margin", 0))
        ),
        "target_dist_to_goal": float(c.get("target_dist_to_goal", -1)),
        "target_abs_y": float(c.get("target_abs_y", abs(ty))),
        "target_x": tx,
        "pass_direction": pass_direction_xy(sx, sy, tx, ty, recv),
        "selected": selected_flag,
    }


def bucket_for_cand(d: dict[str, Any], sx: float) -> str | None:
    at = d["action_type"]
    recv = d["receiver"]
    lane = d["lane"]
    tp = d.get("target") or {}
    tx = float(tp.get("x", sx))
    if at == "hold":
        return "hold"
    if at == "dribble":
        return "dribble"
    if at != "pass":
        return None
    if recv == 9:
        return "pass_to_9"
    if recv == 10:
        return "pass_to_10"
    if recv == 11:
        return "pass_to_11"
    if recv in (5, 6, 7, 8):
        if d["pass_direction"] == "backward" or tx < sx - 1.0:
            return "recycle"
        return "pass_to_5_8"
    if d["pass_direction"] == "switch" or lane in ("center", "half_space"):
        return "switch"
    if d["pass_direction"] == "backward" or tx < sx - 1.0:
        return "recycle"
    return "pass_to_5_8"


def scan_pass_chain(chain: dict | None, pass_kick: dict) -> dict[str, Any]:
    out: dict[str, dict[str, Any] | None] = {b: None for b in CANDIDATE_BUCKETS}
    out["best_unsafe_pass_10_11"] = None
    out["best_unsafe_recycle"] = None
    if not chain:
        return out
    sp = chain.get("self_pos") or {}
    sx = float(sp.get("x", 0))
    selected = {
        "action_type": pass_kick.get("selected_action", chain.get("selected_action", "")),
        "receiver_unum": pass_kick.get("receiver_unum", 0),
        "target_point": pass_kick.get("target_point") or chain.get("selected_target"),
    }
    for c in chain.get("top_candidates") or []:
        d = cand_detail(c, chain, selected)
        bucket = bucket_for_cand(d, sx)
        if bucket:
            prev = out.get(bucket)
            if prev is None or d["score"] > prev["score"]:
                out[bucket] = d
        at = d["action_type"]
        recv = d["receiver"]
        if at == "pass" and recv in (10, 11) and not d["safe_with_noise"]:
            prev = out["best_unsafe_pass_10_11"]
            if prev is None or d["score"] > prev["score"]:
                out["best_unsafe_pass_10_11"] = d
        if bucket == "recycle" and not d["safe_with_noise"]:
            prev = out["best_unsafe_recycle"]
            if prev is None or d["score"] > prev["score"]:
                out["best_unsafe_recycle"] = d
    if out["pass_to_9"] is None and selected.get("action_type") == "pass":
        if int(selected.get("receiver_unum") or 0) == 9:
            tp = selected.get("target_point") or {}
            out["pass_to_9"] = {
                "action_type": "pass",
                "receiver": 9,
                "target": tp,
                "lane": str(pass_kick.get("target_lane") or pre.attack_lane(float(tp.get("y", 0)))),
                "score": float(
                    pass_kick.get("chain_score")
                    or chain.get("selected_score")
                    or chain.get("selected_chain_score")
                    or 0
                ),
                "safe_with_noise": True,
                "danger_eval": 0.0,
                "normalized_intercept_margin": 0,
                "target_dist_to_goal": float(pass_kick.get("target_dist_to_goal", -1)),
                "target_abs_y": abs(float(tp.get("y", 0))),
                "target_x": float(tp.get("x", 0)),
                "pass_direction": str(pass_kick.get("pass_direction") or ""),
                "selected": True,
            }
    return out


def corridor_blocked_for_p9(
    chain_at_pass: dict | None,
    audit_at_trap: dict | None,
) -> bool:
    alts = (audit_at_trap or {}).get("alternatives") or {}
    if audit_at_trap and alts.get("safe_recycle"):
        return True
    if audit_at_trap:
        cls = str(audit_at_trap.get("classification", ""))
        if cls.startswith("blocked_corridor"):
            return True
    pre_alt = pre.scan_chain_alternatives(chain_at_pass)
    return pre_alt.get("safe_pass_10_11") is None


@dataclass
class ExtendedIndex(pre.MatchIndex):
    chain_by_unum_cycle: dict[tuple[int, int], dict] = field(default_factory=dict)
    trap_recycle_by_cycle: dict[int, dict] = field(default_factory=dict)


def build_extended_index(batch: str, match_dir: str) -> ExtendedIndex:
    base = pre.build_match_index(batch, match_dir)
    idx = ExtendedIndex(
        batch=base.batch,
        match=base.match,
        match_dir=base.match_dir,
        kick_by_cycle=base.kick_by_cycle,
        kick_by_unum_cycle=base.kick_by_unum_cycle,
        p9_kick_by_cycle=base.p9_kick_by_cycle,
        snapshot_by_cycle=base.snapshot_by_cycle,
        chain_by_cycle=base.chain_by_cycle,
        blocked_audit_by_cycle=base.blocked_audit_by_cycle,
        choice_score_by_cycle=base.choice_score_by_cycle,
        safety_audit_by_cycle=base.safety_audit_by_cycle,
    )
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in pre.load_jsonl(f):
            t = r.get("type")
            c = int(r.get("cycle", -1))
            if c < 0:
                continue
            if t == "chain_action_candidates":
                idx.chain_by_unum_cycle[(unum, c)] = r
            if t == "wing_trap_recycle_choice_score_audit":
                ac = int(r.get("anchor_cycle", c))
                idx.trap_recycle_by_cycle[ac] = r
    return idx


def find_pass_to_9_step(idx: ExtendedIndex, trap_cycle: int, max_back: int = 25) -> dict[str, Any] | None:
    path = pre.possession_path(idx, trap_cycle, max_back)
    return pre.find_pass_to_p9(path)


def find_pass_to_9_kick(idx: ExtendedIndex, trap_cycle: int, max_back: int = 30) -> pre.KickRow | None:
    """Most recent pass to p9 by a teammate within max_back cycles before trap."""
    best: pre.KickRow | None = None
    for (unum, c), row in idx.kick_by_unum_cycle.items():
        if unum == 9 or c > trap_cycle or c < trap_cycle - max_back:
            continue
        if row.selected_action == "pass" and row.receiver_unum == 9:
            if best is None or c > best.cycle:
                best = row
    if best:
        return best
    # fallback: possession path (kickable holder timeline)
    pass_step = find_pass_to_9_step(idx, trap_cycle, max_back)
    if not pass_step:
        return None
    row = idx.kick_by_unum_cycle.get((int(pass_step["holder"]), int(pass_step["cycle"])))
    if row:
        return row
    for dc in range(0, 4):
        row = idx.kick_by_unum_cycle.get((int(pass_step["holder"]), int(pass_step["cycle"]) - dc))
        if row and row.selected_action == "pass" and row.receiver_unum == 9:
            return row
    return None


def chain_at_pass(idx: ExtendedIndex, passer: int, pass_cycle: int) -> dict | None:
    for dc in range(0, 4):
        chain = idx.chain_by_unum_cycle.get((passer, pass_cycle - dc))
        if chain:
            return chain
    return None


def p9_follow_after_pass(
    idx: ExtendedIndex,
    pass_cycle: int,
    trap_cycle: int,
    audit: dict | None,
) -> dict[str, Any]:
    fu: dict[str, Any] = {}
    for h in (1, 3, 5):
        key = f"after_{h}"
        row = pre.followup_from_audit(audit, key) if audit else {}
        fu[f"lost_possession_{h}"] = bool(row.get("lost_possession"))
        fu[f"possession_kept_{h}"] = bool(row.get("possession_kept"))

    stuck_wing = False
    recycled = False
    progressed = False
    went_backward = False
    for c in range(pass_cycle + 1, trap_cycle + 6):
        p9 = pre.p9_state_at(idx, c)
        if p9.get("lane") == "wing" and p9.get("dist_to_goal") and 35 < p9["dist_to_goal"] <= 60:
            stuck_wing = True
        row = idx.p9_kick_by_cycle.get(c)
        if row and row.selected_action == "pass":
            tp = row.target_point
            if tp and float(tp.get("x", 0)) < float((row.self_pos or {}).get("x", 0)) - 1.0:
                recycled = True
        if row and row.self_dist and c > pass_cycle:
            prev = pre.p9_state_at(idx, c - 1)
            if prev.get("dist_to_goal") and row.self_dist < prev["dist_to_goal"] - 0.5:
                progressed = True
            if prev.get("dist_to_goal") and row.self_dist > prev["dist_to_goal"] + 0.5:
                went_backward = True

    shoot_path = False
    for c in range(trap_cycle, trap_cycle + 11):
        row = idx.p9_kick_by_cycle.get(c)
        if row and row.raw.get("chain_has_shoot_candidate"):
            shoot_path = True
            break

    return {
        **fu,
        "p9_stuck_wing_until_trap": stuck_wing,
        "p9_recycled_after_receive": recycled,
        "p9_progressed_after_receive": progressed,
        "p9_went_backward": went_backward,
        "p9_shoot_path_near_trap": shoot_path,
    }


def classify_pass_decision(
    pass9_score: float,
    buckets: dict[str, Any],
    follow: dict[str, Any],
) -> str:
    p9 = buckets.get("pass_to_9") or {}
    safe_alts: list[tuple[str, dict]] = []
    for name in CANDIDATE_BUCKETS:
        if name == "pass_to_9":
            continue
        b = buckets.get(name)
        if b and b.get("safe_with_noise"):
            safe_alts.append((name, b))

    unsafe_fwd = buckets.get("best_unsafe_pass_10_11")
    if unsafe_fwd and not (buckets.get("pass_to_10") or buckets.get("pass_to_11")):
        if unsafe_fwd["score"] >= pass9_score - 1.0 and follow.get("lost_possession_1"):
            return "pass_to_9_chosen_despite_forward_option"

    if not safe_alts:
        if pass9_score > 15.0 and follow.get("lost_possession_1"):
            return "pass_to_9_score_outlier"
        return "no_good_alternative"

    best_name, best = max(safe_alts, key=lambda x: x[1]["score"])

    rec = buckets.get("recycle")
    if rec and rec.get("safe_with_noise"):
        if rec["score"] >= pass9_score - 0.5 and rec.get("normalized_intercept_margin", 0) >= (
            p9.get("normalized_intercept_margin", 0) + 1
        ):
            return "pass_to_9_chosen_despite_safer_recycle"
        if rec["score"] > pass9_score - 2.0 and follow.get("lost_possession_1"):
            return "pass_to_9_chosen_despite_safer_recycle"

    fwd = buckets.get("pass_to_10") or buckets.get("pass_to_11")
    if fwd and fwd.get("safe_with_noise") and fwd["score"] >= pass9_score - 1.0:
        return "pass_to_9_chosen_despite_forward_option"

    sw = buckets.get("switch")
    if sw and sw.get("safe_with_noise") and sw["score"] >= pass9_score - 1.0:
        return "pass_to_9_chosen_despite_switch"

    if pass9_score > best["score"] + 5.0 and follow.get("lost_possession_1"):
        return "pass_to_9_score_outlier"

    if p9.get("safe_with_noise") and pass9_score >= best["score"] - 0.5:
        return "pass_to_9_was_best_safe_option"

    return "unknown"


def counterfactuals(
    pass9_score: float,
    buckets: dict[str, dict[str, Any] | None],
) -> dict[str, bool]:
    rec = buckets.get("recycle") or {}
    rec_score = float(rec.get("score", -1e10))
    non9_scores = [
        float(b["score"])
        for name, b in buckets.items()
        if name != "pass_to_9" and b and b.get("safe_with_noise")
    ]
    best_non9 = max(non9_scores) if non9_scores else -1e10
    out: dict[str, bool] = {}
    for k in (1, 2, 3):
        out[f"would_not_pass_to_9_if_penalty_trap_risk_minus_{k}"] = best_non9 > pass9_score - k + 1e-6
        out[f"would_choose_recycle_before_trap_if_bonus_plus_{k}"] = rec_score + k > pass9_score + 1e-6
        out[f"would_choose_non9_safe_option_if_bonus_plus_{k}"] = best_non9 + k > pass9_score + 1e-6
    return out


@dataclass
class PassTo9Case:
    batch: str
    match: str
    trap_cycle: int
    pass_cycle: int
    passer_unum: int
    passer: dict[str, Any]
    p9_at_pass: dict[str, Any]
    pass_to_9_cand: dict[str, Any]
    buckets: dict[str, dict[str, Any] | None]
    classification: str
    follow_pass: dict[str, Any]
    follow_trap: dict[int, dict[str, bool]]
    counterfactual: dict[str, bool]
    corridor_blocked: bool
    trap_score_gap: float = 0.0
    severity: float = 0.0

    @property
    def key(self) -> tuple[str, int]:
        return (self.match, self.trap_cycle)


def build_pass_to_9_cases(roots: list[str]) -> list[PassTo9Case]:
    cases: list[PassTo9Case] = []
    seen: set[tuple[str, int]] = set()

    recycle_records = recycle.load_records(roots)

    for rr in recycle_records:
        if rr.trap_origin != "pass_to_9_into_blocked_wing":
            continue
        dist = float(rr.context.get("dist_to_goal") or -1)
        lane = pre.attack_lane(float(rr.context.get("abs_y") or 0))
        abs_y = float(rr.context.get("abs_y") or -1)
        if not pre.is_wing_trap_zone(dist, "wing" if abs_y >= 15 else lane, abs_y):
            continue
        if not (
            rr.follow.get(1, {}).get("lost_possession")
            or rr.follow.get(3, {}).get("lost_possession")
        ):
            continue

        match_dir = None
        for root in roots:
            cand = os.path.join(root, rr.match)
            if os.path.isdir(cand):
                match_dir = cand
                break
        if not match_dir:
            continue
        if (rr.match, rr.cycle) in seen:
            continue

        idx = build_extended_index(rr.batch, match_dir)
        audit = idx.blocked_audit_by_cycle.get(rr.cycle)
        if not audit and not idx.trap_recycle_by_cycle.get(rr.cycle):
            continue

        pass_row = find_pass_to_9_kick(idx, rr.cycle)
        if not pass_row:
            continue

        pass_cycle = pass_row.cycle
        passer_unum = pass_row.unum
        chain = chain_at_pass(idx, passer_unum, pass_cycle)
        if not corridor_blocked_for_p9(chain, audit):
            continue

        raw = pass_row.raw
        buckets = scan_pass_chain(chain, raw)
        pass9 = buckets.get("pass_to_9") or {}
        pass9_score = float(
            pass9.get("score") or raw.get("chain_score") or raw.get("selected_score") or 0
        )
        follow_pass = p9_follow_after_pass(idx, pass_cycle, rr.cycle, audit)
        follow_trap = {h: rr.follow.get(h, {}) for h in (1, 3, 5)}
        cf = counterfactuals(pass9_score, buckets)
        p9_at_pass = pre.p9_state_at(idx, pass_cycle)
        tp = pass_row.target_point or {}

        severity = float(rr.compare["score_gap_selected_minus_recycle"])
        if follow_trap.get(1, {}).get("lost_possession"):
            severity += 5.0
        if follow_trap.get(3, {}).get("lost_possession"):
            severity += 3.0

        seen.add((rr.match, rr.cycle))
        cases.append(
            PassTo9Case(
                batch=rr.batch,
                match=rr.match,
                trap_cycle=rr.cycle,
                pass_cycle=pass_cycle,
                passer_unum=passer_unum,
                passer={
                    "cycle": pass_cycle,
                    "passer_unum": passer_unum,
                    "passer_pos": pass_row.self_pos,
                    "passer_lane": pass_row.self_lane,
                    "passer_dist_to_goal": pass_row.self_dist,
                    "selected_action": pass_row.selected_action,
                    "selected_receiver": pass_row.receiver_unum,
                    "selected_target": tp,
                    "selected_score": pass9_score,
                    "pass_direction": raw.get("pass_direction") or pass9.get("pass_direction", ""),
                    "pass_type": raw.get("pass_type", "chain_pass"),
                    "target_lane": raw.get("target_lane") or pass9.get("lane", ""),
                    "target_dist_to_goal": float(raw.get("target_dist_to_goal", -1)),
                    "target_abs_y": abs(float(tp.get("y", 0))) if tp else -1.0,
                    "chain_score": float(raw.get("chain_score", 0)),
                    "forward_central_option_existed": bool(
                        raw.get("forward_central_option_existed_but_not_selected")
                    ),
                },
                p9_at_pass={
                    "p9_pos": p9_at_pass.get("pos") or pre.teammate_pos_at(idx, 9, pass_cycle),
                    "p9_lane": p9_at_pass.get("lane", ""),
                    "p9_dist_to_goal": p9_at_pass.get("dist_to_goal"),
                    "p9_mark_dist": float(raw.get("receiver_nearest_opp_dist", -1)),
                    "p9_nearest_opponent": float(raw.get("receiver_nearest_opp_dist", -1)),
                    "predicted_p9_after_receive_lane": raw.get("target_lane", ""),
                    "predicted_p9_after_receive_dist_to_goal": float(
                        raw.get("target_dist_to_goal", -1)
                    ),
                    "predicted_corridor_blocked_for_p9": True,
                },
                pass_to_9_cand=pass9,
                buckets=buckets,
                classification=classify_pass_decision(pass9_score, buckets, follow_pass),
                follow_pass=follow_pass,
                follow_trap=follow_trap,
                counterfactual=cf,
                corridor_blocked=True,
                trap_score_gap=float(rr.compare["score_gap_selected_minus_recycle"]),
                severity=severity,
            )
        )

    return cases


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def print_report(roots: list[str], cases: list[PassTo9Case]) -> None:
    print("=== PreTrapPassTo9DecisionAudit ===\n")

    print("A. Lote analisado")
    for r in roots:
        nv = sum(1 for d in pre.list_matches(r) if pre.read_validation(d)) if os.path.isdir(r) else 0
        print(f"  {r}  valid_matches={nv}")

    all_pass9 = sum(
        1
        for r in recycle.load_records(roots)
        if r.trap_origin == "pass_to_9_into_blocked_wing"
    )
    print(f"\nB. pass_to_9_into_blocked_wing (recycle audit, total lote)")
    print(f"  total={all_pass9}")

    print(f"\nC. Casos auditados (pass_to_9 + wing 35–60 + corredor bloqueado + lost +1/+3)")
    print(f"  total={len(cases)}")
    lost1 = sum(1 for c in cases if c.follow_trap.get(1, {}).get("lost_possession"))
    lost3 = sum(1 for c in cases if c.follow_trap.get(3, {}).get("lost_possession"))
    print(f"  perda posse +1 na trap: {lost1}/{len(cases)}")
    print(f"  perda posse +3 na trap: {lost3}/{len(cases)}")

    print("\nD. Quem mais passa para o 9 nessa trap")
    carriers = Counter(c.passer_unum for c in cases)
    for u, n in carriers.most_common():
        print(f"  player_{u:02d}: {n}")

    print("\nE. Score passe para 9 vs alternativas (mediana)")
    gaps_recycle = []
    gaps_fwd = []
    gaps_non9 = []
    for c in cases:
        p9s = float(c.passer.get("selected_score", 0))
        rec = c.buckets.get("recycle")
        if rec:
            gaps_recycle.append(p9s - rec["score"])
        fwd = c.buckets.get("pass_to_10") or c.buckets.get("pass_to_11")
        if fwd:
            gaps_fwd.append(p9s - fwd["score"])
        non9 = [
            b["score"]
            for k, b in c.buckets.items()
            if k != "pass_to_9" and b and b.get("safe_with_noise")
        ]
        if non9:
            gaps_non9.append(p9s - max(non9))
    if gaps_recycle:
        print(f"  pass9 - recycle: median={median(gaps_recycle):.2f} n={len(gaps_recycle)}")
    if gaps_fwd:
        print(f"  pass9 - forward 10/11: median={median(gaps_fwd):.2f} n={len(gaps_fwd)}")
    if gaps_non9:
        print(f"  pass9 - best non9 safe: median={median(gaps_non9):.2f} n={len(gaps_non9)}")

    print("\nF. Alternativas no ciclo do passe para 9")
    for bucket in CANDIDATE_BUCKETS:
        if bucket == "pass_to_9":
            continue
        n_safe = sum(1 for c in cases if (c.buckets.get(bucket) or {}).get("safe_with_noise"))
        n_any = sum(1 for c in cases if c.buckets.get(bucket))
        print(f"  {bucket}: safe={n_safe}/{len(cases)} any_in_top={n_any}/{len(cases)}")
    n_unsafe_fwd = sum(1 for c in cases if c.buckets.get("best_unsafe_pass_10_11"))
    print(f"  pass_10/11_unsafe_in_top: {n_unsafe_fwd}/{len(cases)}")

    lags = [c.trap_cycle - c.pass_cycle for c in cases]
    if lags:
        print(f"  ciclos pass→trap: median={median([float(x) for x in lags]):.0f} min={min(lags)} max={max(lags)}")

    print("\nG. Classificação do passe para 9")
    cls = Counter(c.classification for c in cases)
    for lab in CLASS_LABELS:
        if cls.get(lab):
            print(f"  {lab}: {cls[lab]}")
    reasons = Counter()
    for c in cases:
        if c.passer.get("forward_central_option_existed"):
            reasons["forward_central_existed_not_selected"] += 1
        if (c.buckets.get("recycle") or {}).get("safe_with_noise"):
            reasons["recycle_safe_at_pass"] += 1
        if (c.buckets.get("pass_to_10") or c.buckets.get("pass_to_11")):
            reasons["forward_10_11_in_chain"] += 1
    for k, n in reasons.most_common():
        print(f"  signal {k}: {n}")

    print("\nH. Contrafactuais penalidade trap risk / bônus recycle")
    cf_keys = [
        "would_not_pass_to_9_if_penalty_trap_risk_minus_1",
        "would_not_pass_to_9_if_penalty_trap_risk_minus_2",
        "would_not_pass_to_9_if_penalty_trap_risk_minus_3",
        "would_choose_recycle_before_trap_if_bonus_plus_1",
        "would_choose_recycle_before_trap_if_bonus_plus_2",
        "would_choose_recycle_before_trap_if_bonus_plus_3",
        "would_choose_non9_safe_option_if_bonus_plus_1",
        "would_choose_non9_safe_option_if_bonus_plus_2",
        "would_choose_non9_safe_option_if_bonus_plus_3",
    ]
    for k in cf_keys:
        n = sum(1 for c in cases if c.counterfactual.get(k))
        print(f"  {k}: {n}/{len(cases)}")

    print("\nI. Top 20 passes para 9 mais problemáticos")
    ranked = sorted(cases, key=lambda c: -c.severity)
    for i, c in enumerate(ranked[:20], 1):
        p = c.passer
        print(
            f"  {i}. {c.match} pass_c{c.pass_cycle} trap_c{c.trap_cycle} "
            f"passer=u{c.passer_unum} score={p.get('selected_score', 0):.2f} "
            f"cls={c.classification} trap_gap={c.trap_score_gap:.1f} "
            f"lost+1={c.follow_trap.get(1, {}).get('lost_possession')} "
            f"recycle_safe={bool((c.buckets.get('recycle') or {}).get('safe_with_noise'))} "
            f"fwd10/11={bool(c.buckets.get('pass_to_10') or c.buckets.get('pass_to_11'))}"
        )

    print("\nJ. Diagnóstico")
    if not cases:
        print("  - Sem casos pass_to_9 com perda +1/+3 no lote.")
    else:
        outlier = cls.get("pass_to_9_score_outlier", 0)
        if carriers.get(11, 0) >= len(cases) * 0.5:
            print("  - player_11 é o principal alimentador do 9 na wing bloqueada.")
        if cls.get("no_good_alternative", 0) >= len(cases) * 0.7:
            print("  - No top_candidates do passe, quase nunca há alternativa segura (recycle/10/11).")
        if reasons.get("forward_central_existed_not_selected", 0) >= len(cases) * 0.3:
            print("  - forward_central existia no kick_decision mas pass_to_9 wing foi escolhido.")
        if reasons.get("forward_10_11_in_chain", 0) >= 3:
            print("  - 10/11 aparecem no chain mas raramente como safeWithNoise no top.")
        if cls.get("pass_to_9_was_best_safe_option", 0) >= len(cases) * 0.15:
            print("  - Em alguns casos pass_to_9 era realmente a melhor opção segura no chain.")
        if outlier >= 3 or sum(1 for c in cases if c.passer.get("selected_score", 0) > 20) >= 3:
            print("  - Passes com score outlier alto (u11) alimentam trap mesmo sem alternativa safe logada.")
        cf2 = sum(1 for c in cases if c.counterfactual.get("would_not_pass_to_9_if_penalty_trap_risk_minus_2"))
        if cf2 == 0:
            print("  - Penalidade trap_risk offline não muda escolha: falta alternativa safe competitiva no log.")
        print("  - Evitar alimentar o 9 na wing bloqueada antes de recycle preference na trap.")

    print("\nK. Próximo experimento (sem implementar comportamento)")
    print("  1) Não A/B recycle preference na trap; problema está antes (passe para 9).")
    print("  2) Candidato: penalidade trap_risk no passe para 9 wing bloqueada (dry-run offline).")
    print("  3) Formação/suporte: reduzir carriers que passam para 9 na wing (ver seção D).")
    print("  4) Se pass_to_9_was_best_safe_option domina: revisar field eval do passe wing, não recycle.")


def main() -> None:
    ap = argparse.ArgumentParser(description="PreTrapPassTo9DecisionAudit")
    ap.add_argument("--roots", nargs="+", default=[DEFAULT_ROOT])
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]
    if not roots:
        print("WARN: no valid --roots")
        roots = [DEFAULT_ROOT]
    cases = build_pass_to_9_cases(roots)
    print_report(roots, cases)


if __name__ == "__main__":
    main()
