#!/usr/bin/env python3
"""WingTrapRecycleChoiceScoreAudit — selected vs best safe recycle at wing trap.

Uses wing_trap_recycle_choice_score_audit or wing_blocked_corridor_exit_choice_score
when present; otherwise reconstructs from audit + chain_action_candidates.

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
DIST_MIN = 35.0
DIST_MAX = 60.0
MIN_CARRIER_ABS_Y = 15.0

DEFAULT_ROOTS = [
    "/tmp/pv_debug/batch_runs/blocked_wing_inside_safety_collect_20260528_232047",
    "/tmp/pv_debug/batch_runs/blocked_wing_inside_opportunity_20260528_222926",
]

EVENT_TYPES = (
    "wing_trap_recycle_choice_score_audit",
    "wing_blocked_corridor_exit_choice_score",
)

CLASS_LABELS = (
    "recycle_loses_by_base_score",
    "recycle_loses_by_backward_penalty",
    "recycle_loses_despite_better_followup",
    "selected_dribble_high_risk",
    "selected_action_reasonable",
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


def is_safe_pass(cand: dict) -> bool:
    return bool(cand.get("safe_with_noise")) and float(cand.get("action_danger", 99)) <= 0


def pass_direction(self_x: float, self_y: float, target: dict, recv: int) -> str:
    tx, ty = float(target.get("x", 0)), float(target.get("y", 0))
    if recv >= 5 and recv <= 8:
        return "support"
    if self_y * ty < 0 and abs(ty) > 12:
        return "switch"
    if tx < self_x - 1.0:
        return "backward"
    return "lateral"


def detail_from_choice_block(d: dict | None) -> dict[str, Any]:
    if not d:
        return {"valid": False}
    tp = d.get("target") or {}
    return {
        "valid": True,
        "action_type": d.get("action_type", ""),
        "target": tp,
        "receiver_unum": int(d.get("receiver_unum") or 0),
        "pass_direction": d.get("pass_direction") or "",
        "score": float(d.get("score", 0)),
        "base_field_score": float(d.get("base_field_score", 0)),
        "danger_eval": float(d.get("danger_eval", 0)),
        "spend_time": int(d.get("spend_time", 0)),
        "safe_with_noise": bool(d.get("safe_with_noise")),
        "normalized_intercept_margin": int(d.get("normalized_intercept_margin", 0)),
        "receiver_mark_dist": float(d.get("receiver_mark_dist", -1)),
        "target_dist_to_goal": float(d.get("target_dist_to_goal", -1)),
        "target_abs_y": float(d.get("target_abs_y", -1)),
        "target_lane": d.get("target_lane", ""),
        "delta_dist_to_goal": float(d.get("delta_dist_to_goal", 0)),
        "delta_abs_y": float(d.get("delta_abs_y", 0)),
        "nearest_opponent_dist": float(d.get("nearest_opponent_dist", -1)),
        "predicted_final_ball_x": float(d.get("predicted_final_ball_x", 0)),
    }


def find_recycle_in_chain(chain: dict | None) -> dict[str, Any]:
    if not chain:
        return {"valid": False}
    self_pos = chain.get("self_pos") or {}
    sx = float(self_pos.get("x", chain.get("self_x", 0)))
    sy = float(self_pos.get("y", 0))
    best: dict | None = None
    best_score = -1e10
    for c in chain.get("top_candidates") or []:
        if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
            continue
        if not is_safe_pass(c):
            continue
        tp = c.get("target_point") or {}
        if float(tp.get("x", 0)) >= sx - 1.0:
            continue
        sc = float(c.get("evaluation", -1e10))
        if sc > best_score:
            best_score = sc
            best = c
    if not best:
        return {"valid": False}
    tp = best.get("target_point") or {}
    recv = int(best.get("receiver_unum") or best.get("target_player_unum") or 0)
    tdist = float(best.get("target_dist_to_goal", -1))
    tabs = float(best.get("target_abs_y", abs(float(tp.get("y", 0)))))
    carrier_dist = float(chain.get("self_dist_to_goal") or -1)
    carrier_abs = float(chain.get("self_pos", {}).get("y", 0))
    carrier_abs = abs(float(carrier_abs)) if chain.get("self_pos") else tabs
    return {
        "valid": True,
        "action_type": "pass",
        "target": tp,
        "receiver_unum": recv,
        "pass_direction": pass_direction(sx, sy, tp, recv),
        "score": float(best.get("evaluation", 0)),
        "base_field_score": float(best.get("score_before_centrality", best.get("base_field_score", 0))),
        "danger_eval": float(best.get("danger_eval_penalty", 0)),
        "spend_time": int(best.get("spend_time", 0) or 0),
        "safe_with_noise": True,
        "normalized_intercept_margin": int(best.get("opponent_min_dif_cycle", 1)),
        "receiver_mark_dist": -1.0,
        "target_dist_to_goal": tdist,
        "target_abs_y": tabs,
        "target_lane": best.get("target_lane", attack_lane(float(tp.get("y", 0)))),
        "delta_dist_to_goal": carrier_dist - tdist if carrier_dist > 0 and tdist > 0 else 0,
        "delta_abs_y": carrier_abs - tabs if carrier_abs > 0 else 0,
        "nearest_opponent_dist": float(best.get("nearest_opp_to_target", -1)),
        "predicted_final_ball_x": float(tp.get("x", 0)),
        "_from_chain": True,
    }


def find_holder_kick(match_dir: str, cycle: int) -> dict | None:
    for f in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            if r.get("type") != "kick_decision" or int(r.get("cycle", -1)) != cycle:
                continue
            if not r.get("kickable"):
                continue
            return {
                "unum": unum,
                "action": r.get("selected_action", ""),
                "receiver": int(r.get("receiver_unum") or 0),
            }
    return None


def classify_trap_origin(match_dir: str, cycle: int) -> str:
    holder = find_holder_kick(match_dir, cycle - 1)
    for f in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
        for r in load_jsonl(f):
            if r.get("type") != "kick_decision":
                continue
            c = int(r.get("cycle", -1))
            if c < cycle - 20 or c >= cycle:
                continue
            if r.get("selected_action") == "pass" and int(r.get("receiver_unum") or 0) == 9:
                if int(r.get("unum", 0)) != 9:
                    return "pass_to_9_into_blocked_wing"
    if holder and holder["unum"] == 9 and holder["action"] == "dribble":
        return "p9_dribbled_into_blocked_wing"
    if holder and holder["unum"] == 9:
        return "p9_dribbled_into_blocked_wing"
    return "unknown"


def would_choose_alt(sel: float, alt: float, bonus: float) -> bool:
    return alt + bonus > sel + 1e-6


def would_choose_penalty(sel: float, alt: float, pen: float) -> bool:
    return alt > sel - pen + 1e-6


def classify_recycle_loss(
    sel: dict,
    rec: dict,
    probable: str,
    follow: dict[int, dict],
) -> str:
    pr = probable or ""
    if "recycle_lower_base_score" in pr or "lower_base" in pr:
        return "recycle_loses_by_base_score"
    if "backward" in pr or "recycle_backward" in pr:
        return "recycle_loses_by_backward_penalty"
    if rec.get("valid") and sel.get("valid"):
        if rec["base_field_score"] < sel["base_field_score"] - 0.25:
            return "recycle_loses_by_base_score"
        if rec.get("pass_direction") == "backward" and sel.get("spend_time", 99) < rec.get(
            "spend_time", 0
        ):
            return "recycle_loses_by_backward_penalty"
    fu1 = follow.get(1) or {}
    if fu1.get("lost_possession") and not (follow.get(5) or {}).get("lost_possession"):
        pass
    if fu1.get("lost_possession") and sel.get("action_type") == "dribble":
        if rec.get("valid") and rec.get("pass_direction") in ("backward", "support", "lateral"):
            return "recycle_loses_despite_better_followup"
        return "selected_dribble_high_risk"
    if sel.get("action_type") == "dribble" and fu1.get("lost_possession"):
        return "selected_dribble_high_risk"
    if pr == "unknown" and sel.get("score", 0) >= rec.get("score", 0):
        return "selected_action_reasonable"
    return "unknown"


def followup_row(audit: dict, h: int) -> dict[str, bool]:
    key = f"selected_followup_after_{h}"
    fu = audit.get(key) or audit.get(f"after_{h}") or {}
    return {
        "possession_kept": bool(fu.get("possession_kept") or fu.get("kickable")),
        "lost_possession": bool(fu.get("lost_possession")),
        "dist_improved": bool(fu.get("dist_improved")),
        "abs_y_improved": bool(fu.get("abs_y_improved")),
        "left_wing": bool(fu.get("left_wing")),
        "safer_lane": bool(fu.get("left_wing")),
        "bucket_35_45": bool(fu.get("bucket_35_45")),
        "bucket_30_35": bool(fu.get("bucket_30_35")),
        "bucket_17_30": bool(fu.get("bucket_17_30")),
    }


@dataclass
class RecycleRecord:
    batch: str
    match: str
    match_dir: str
    cycle: int
    source_event: str
    trap_origin: str
    context: dict[str, Any]
    selected: dict[str, Any]
    recycle: dict[str, Any]
    compare: dict[str, float]
    counterfactual: dict[str, bool]
    classification: str
    follow: dict[int, dict[str, bool]]
    probable_reason: str
    recycle_preferable_by_followup: bool = False

    @property
    def key(self) -> tuple[str, int]:
        return (self.match, self.cycle)


def normalize_event(
    r: dict,
    batch: str,
    match: str,
    match_dir: str,
    chain_by_cycle: dict[int, dict],
    audit_by_cycle: dict[int, dict],
) -> RecycleRecord | None:
    cycle = int(r.get("anchor_cycle", r.get("cycle", -1)))
    if cycle < 0:
        return None

    sel = detail_from_choice_block(r.get("selected"))
    rec = detail_from_choice_block(r.get("best_safe_recycle"))
    if not rec.get("valid"):
        rec = find_recycle_in_chain(chain_by_cycle.get(cycle))

    if not rec.get("valid"):
        alts = (audit_by_cycle.get(cycle) or {}).get("alternatives") or {}
        if not alts.get("safe_recycle"):
            return None

    if not sel.get("valid"):
        audit = audit_by_cycle.get(cycle) or {}
        sel = {
            "valid": True,
            "action_type": audit.get("selected_action") or r.get("selected_action", ""),
            "target": vec(audit, "selected_target") or {},
            "receiver_unum": int(audit.get("selected_receiver") or 0),
            "pass_direction": audit.get("selected_direction", ""),
            "score": float(audit.get("selected_score", 0)),
            "base_field_score": float(audit.get("selected_score", 0)),
            "danger_eval": 0.0,
            "spend_time": 0,
            "safe_with_noise": True,
            "normalized_intercept_margin": 0,
            "receiver_mark_dist": -1.0,
            "target_dist_to_goal": -1.0,
            "target_abs_y": -1.0,
            "target_lane": "",
            "delta_dist_to_goal": float(audit.get("delta_dist_to_goal", 0)),
            "delta_abs_y": float(audit.get("delta_abs_y", 0)),
            "nearest_opponent_dist": float(audit.get("nearest_opponent_dist", -1)),
            "predicted_final_ball_x": 0.0,
        }

    ctx_src = audit_by_cycle.get(cycle) or r
    self_pos = vec(ctx_src, "self_pos") or vec(r, "self_pos")
    ball_pos = vec(ctx_src, "ball_pos") or vec(r, "ball_pos")
    dist = float(ctx_src.get("dist_to_goal") or ctx_src.get("self_dist_to_goal") or -1)
    abs_y = float(ctx_src.get("abs_y") or (abs(self_pos["y"]) if self_pos else -1))

    deltas = r.get("deltas") or {}
    compare = {
        "score_gap_selected_minus_recycle": float(
            deltas.get("selected_score_minus_recycle_score", sel.get("score", 0) - rec.get("score", 0))
        ),
        "base_gap": float(
            deltas.get("selected_base_minus_recycle_base", sel.get("base_field_score", 0) - rec.get("base_field_score", 0))
        ),
        "danger_delta": float(
            deltas.get("selected_danger_minus_recycle_danger", sel.get("danger_eval", 0) - rec.get("danger_eval", 0))
        ),
        "spend_delta": float(
            deltas.get("selected_spend_minus_recycle_spend", sel.get("spend_time", 0) - rec.get("spend_time", 0))
        ),
        "dist_to_goal_delta": float(
            deltas.get("selected_delta_dist_minus_recycle", sel.get("delta_dist_to_goal", 0) - rec.get("delta_dist_to_goal", 0))
        ),
        "abs_y_delta": float(
            deltas.get("selected_delta_abs_y_minus_recycle", sel.get("delta_abs_y", 0) - rec.get("delta_abs_y", 0))
        ),
        "safety_margin": float(rec.get("normalized_intercept_margin", 0) - sel.get("normalized_intercept_margin", 0)),
        "receiver_mark_dist": float(rec.get("receiver_mark_dist", -1)),
    }

    cf = r.get("counterfactual") or {}
    sel_score = float(sel.get("score", 0))
    rec_score = float(rec.get("score", 0))
    dribble_penalty = 2.0 if sel.get("action_type") == "dribble" else 0.0
    counterfactual = {
        "would_choose_recycle_if_bonus_plus_1": bool(
            cf.get("would_choose_recycle_if_bonus_safe_recycle_plus_1")
            or would_choose_alt(sel_score, rec_score, 1.0)
        ),
        "would_choose_recycle_if_bonus_plus_2": bool(
            cf.get("would_choose_recycle_if_bonus_safe_recycle_plus_2")
            or would_choose_alt(sel_score, rec_score, 2.0)
        ),
        "would_choose_recycle_if_bonus_plus_3": bool(
            cf.get("would_choose_recycle_if_bonus_safe_recycle_plus_3")
            or would_choose_alt(sel_score, rec_score, 3.0)
        ),
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_1": bool(
            cf.get("would_choose_recycle_if_penalize_blocked_wing_dribble_minus_1")
            or would_choose_penalty(sel_score, rec_score, 1.0)
        ),
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_2": bool(
            cf.get("would_choose_recycle_if_penalize_blocked_wing_dribble_minus_2")
            or would_choose_penalty(sel_score, rec_score, 2.0)
        ),
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_3": bool(
            cf.get("would_choose_recycle_if_penalize_blocked_wing_dribble_minus_3")
            or would_choose_penalty(sel_score, rec_score, 3.0)
        ),
        "would_choose_recycle_if_lost_possession_risk_penalty_minus_2": bool(
            cf.get("would_choose_recycle_if_lost_possession_risk_penalty_minus_2")
            or would_choose_penalty(sel_score - dribble_penalty, rec_score, 0.0)
        ),
    }

    follow = {h: followup_row(r, h) for h in (1, 3, 5, 10)}
    for h in (1, 3, 5, 10):
        if not any(follow[h].values()):
            follow[h] = followup_row(audit_by_cycle.get(cycle) or {}, h)

    probable = str(r.get("probable_reason") or r.get("recycle_loss_classification") or "")
    classification = classify_recycle_loss(sel, rec, probable, follow)
    if r.get("recycle_classification"):
        classification = str(r["recycle_classification"])

    origin = str(r.get("trap_origin") or classify_trap_origin(match_dir, cycle))
    if origin == "unknown" and classification == "recycle_loses_by_base_score":
        origin = "recycle_available_but_not_used"

    preferable = bool(follow.get(1, {}).get("lost_possession")) and rec.get("valid")

    return RecycleRecord(
        batch=batch,
        match=match,
        match_dir=match_dir,
        cycle=cycle,
        source_event=r.get("type", ""),
        trap_origin=origin,
        context={
            "self_pos": self_pos,
            "ball_pos": ball_pos,
            "dist_to_goal": dist,
            "abs_y": abs_y,
            "dominant_blocker_unum": int(ctx_src.get("dominant_blocker_unum") or 0),
            "nearest_opponent_dist": float(ctx_src.get("nearest_opponent_dist") or -1),
        },
        selected=sel,
        recycle=rec,
        compare=compare,
        counterfactual=counterfactual,
        classification=classification,
        follow=follow,
        probable_reason=probable,
        recycle_preferable_by_followup=preferable,
    )


def load_records(roots: list[str]) -> list[RecycleRecord]:
    records: list[RecycleRecord] = []
    seen: set[tuple[str, int]] = set()

    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root.rstrip("/"))
        for match_dir in list_matches(root):
            if not read_validation(match_dir):
                continue
            match = os.path.basename(match_dir)
            chain_by_cycle: dict[int, dict] = {}
            audit_by_cycle: dict[int, dict] = {}
            events: list[dict] = []

            p9 = os.path.join(match_dir, "player_09_decision.jsonl")
            for r in load_jsonl(p9):
                t = r.get("type")
                c = int(r.get("cycle", r.get("anchor_cycle", -1)))
                if t == "chain_action_candidates" and c >= 0:
                    chain_by_cycle[c] = r
                if t == "wing_blocked_corridor_exit_audit" and c >= 0:
                    audit_by_cycle[int(r.get("anchor_cycle", c))] = r
                if t in EVENT_TYPES:
                    events.append(r)

            for r in events:
                rec = normalize_event(r, batch, match, match_dir, chain_by_cycle, audit_by_cycle)
                if not rec or rec.key in seen:
                    continue
                seen.add(rec.key)
                records.append(rec)

            for c, audit in audit_by_cycle.items():
                if (match, c) in seen:
                    continue
                if not (audit.get("alternatives") or {}).get("safe_recycle"):
                    continue
                pseudo = {
                    "type": "wing_blocked_corridor_exit_audit_fallback",
                    "anchor_cycle": c,
                    "cycle": c,
                    "selected": None,
                    "best_safe_recycle": None,
                }
                rec = normalize_event(pseudo, batch, match, match_dir, chain_by_cycle, audit_by_cycle)
                if rec:
                    seen.add(rec.key)
                    records.append(rec)

    return records


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def print_report(roots: list[str], records: list[RecycleRecord]) -> None:
    print("=== WingTrapRecycleChoiceScoreAudit ===\n")

    print("A. Lotes analisados")
    for r in roots:
        if not os.path.isdir(r):
            print(f"  {r}  (missing)")
            continue
        nv = sum(1 for d in list_matches(r) if read_validation(d))
        print(f"  {r}  valid_matches={nv}")

    print("\nB. Traps com safe_recycle disponível")
    print(f"  total={len(records)}")
    by_source = Counter(r.source_event for r in records)
    for k, n in by_source.most_common():
        print(f"    {k}: {n}")

    print("\nC. Ações escolhidas (selected_action)")
    sel_actions = Counter(r.selected.get("action_type", "?") for r in records)
    for k, n in sel_actions.most_common():
        print(f"  {k}: {n}")
    origins = Counter(r.trap_origin for r in records)
    print("  trap_origin:")
    for k, n in origins.most_common():
        print(f"    {k}: {n}")

    print("\nD. Score selected vs recycle")
    gaps = [r.compare["score_gap_selected_minus_recycle"] for r in records]
    bases = [r.compare["base_gap"] for r in records]
    print(f"  median score_gap (sel-recycle): {median(gaps):.2f}" if gaps else "  (no data)")
    print(f"  median base_gap: {median(bases):.2f}" if bases else "")
    print(f"  selected_score >= recycle: {sum(1 for g in gaps if g >= 0)}/{len(gaps)}")

    print("\nE. Componentes que fazem recycle perder")
    cls = Counter(r.classification for r in records)
    for k in CLASS_LABELS:
        if cls.get(k):
            print(f"  {k}: {cls[k]}")
    reasons = Counter(r.probable_reason for r in records if r.probable_reason)
    for k, n in reasons.most_common(8):
        print(f"  probable_reason {k}: {n}")

    print("\nF. Follow-up real da ação selecionada")
    for h in (1, 3, 5, 10):
        agg = Counter()
        for r in records:
            for k, v in r.follow.get(h, {}).items():
                if v:
                    agg[k] += 1
        print(f"  +{h}: {dict(agg)}")

    pref = sum(1 for r in records if r.recycle_preferable_by_followup)
    print("\nG. Recycle teria sido preferível pelo follow-up (+1 perdeu posse)")
    print(f"  {pref}/{len(records)} ({100 * pref / max(1, len(records)):.1f}%)")

    print("\nH. Contrafactuais")
    cf_keys = (
        "would_choose_recycle_if_bonus_plus_1",
        "would_choose_recycle_if_bonus_plus_2",
        "would_choose_recycle_if_bonus_plus_3",
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_1",
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_2",
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_3",
        "would_choose_recycle_if_lost_possession_risk_penalty_minus_2",
    )
    for k in cf_keys:
        n = sum(1 for r in records if r.counterfactual.get(k))
        print(f"  {k}: {n}/{len(records)}")

    print("\nI. Top 20 traps onde recycle parecia melhor")
    ranked = sorted(
        records,
        key=lambda r: (
            -r.compare["score_gap_selected_minus_recycle"],
            -float(r.recycle_preferable_by_followup),
            -r.compare["base_gap"],
        ),
    )
    for i, r in enumerate(ranked[:20], 1):
        rec = r.recycle
        sel = r.selected
        print(
            f"  {i}. {r.match} c{r.cycle} origin={r.trap_origin} "
            f"sel={sel.get('action_type')}({sel.get('score', 0):.2f}) "
            f"rec={rec.get('pass_direction')}({rec.get('score', 0):.2f}) "
            f"gap={r.compare['score_gap_selected_minus_recycle']:.2f} "
            f"lost+1={r.follow.get(1, {}).get('lost_possession')} "
            f"cf+2={r.counterfactual.get('would_choose_recycle_if_bonus_plus_2')}"
        )

    print("\nJ. Diagnóstico")
    if len(records) == 0:
        print("  - Sem eventos com recycle detalhado nos lotes; rodar collect_pre_wing_trap_circulation.sh")
    elif pref >= len(records) * 0.4:
        print("  - Recycle é saída real: follow-up mostra selected pior (+1 perde posse).")
    if cls.get("recycle_loses_by_base_score", 0) >= len(records) * 0.3:
        print("  - Recycle perde sobretudo por base_field_score / score total.")
    if cls.get("recycle_loses_by_backward_penalty", 0) >= len(records) * 0.15:
        print("  - Recycle é backward demais (penalidade tempo/score).")
    if cls.get("selected_dribble_high_risk", 0) >= len(records) * 0.3:
        print("  - Drible selecionado é alto risco; recycle não compensa no score mas follow-up pior.")
    cf2 = sum(1 for r in records if r.counterfactual.get("would_choose_recycle_if_bonus_plus_2"))
    if cf2 >= len(records) * 0.3:
        print(f"  - Bônus recycle +2 mudaria escolha em {cf2}/{len(records)} casos (offline).")
    elif len(records) > 0 and cf2 == 0:
        print("  - Mesmo com bônus +2, recycle raramente venceria — gap de score grande ou recycle fraco.")

    print("\nK. Próximo experimento (sem implementar comportamento)")
    print("  1) Não A/B cut-in; não alterar scoring ainda.")
    print("  2) Coletar com binário que emite wing_trap_recycle_choice_score_audit (choice_score hook).")
    print("  3) Se cf+2 >= 30% e follow-up confirma: estudar recycle preference offline (não implementar).")
    print("  4) Se recycle perde por base: revisar field eval backward antes de preference.")


def main() -> None:
    ap = argparse.ArgumentParser(description="WingTrapRecycleChoiceScoreAudit")
    ap.add_argument("--roots", nargs="+", default=DEFAULT_ROOTS)
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]
    if not roots:
        print("WARN: no valid --roots; expected collect output under /tmp/pv_debug/batch_runs/")
        roots = [r for r in DEFAULT_ROOTS]
    records = load_records(roots)
    print_report(roots, records)


if __name__ == "__main__":
    main()
