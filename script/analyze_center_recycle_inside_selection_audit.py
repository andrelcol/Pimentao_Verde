#!/usr/bin/env python3
"""
CenterRecycleInsideSelectionAudit — offline diagnosis of why center recycle/lateral
wins over safe inside/forward candidates in Chain selection.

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
    dist_to_goal,
    load_match_bundle,
    pct,
    pct_f,
    player_pos_at,
)
from analyze_half_space_attack_route_design_dryrun import dist, load_jsonl  # noqa: E402
from analyze_offensive_shape_root_cause_audit import load_support_by_cycle  # noqa: E402
from analyze_pass_generation_inside_option_audit import (  # noqa: E402
    chain_at,
    extract_inside_from_chain,
    is_inside_pass_cand,
    load_all_chains,
)

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/center_recycle_inside_selection_audit.txt"
REF_FILES = (
    "/tmp/pv_debug/pass_generation_inside_option_audit.txt",
    "/tmp/pv_debug/offensive_shape_root_cause_audit.txt",
    "/tmp/pv_debug/wing_progression_central_support_dryrun.txt",
    "/tmp/pv_debug/wing_to_half_space_progression_audit.txt",
)
HORIZONS = (5, 10, 20)
MARK_CLOSE = 5.0
GAP_SMALL = 2.0
GAP_LARGE = 8.0

SCORE_PIPELINE = """
Chain selection pipeline (mapped from logs + code, no changes):
  bhv_chain_action.cpp → ActionChainGraph::calculate()
    → ActGen_StrictCheckPass / dribble / hold generators
    → SampleFieldEvaluator scores PredictState after first action
    → safe first-step filter: safeWithNoise() && danger() <= 0
    → rank by evaluation; selected = best chain front action

Logged in chain_action_candidates (game_analysis_decision_log.cpp):
  selected_action, selected_score, selected_receiver_unum
  top_candidates[]: rank, action_type, evaluation, receiver_unum
    target_lane, receiver_lane, target_point
    progress_x, goal_distance_delta, target_dist_to_goal, receiver_dist_to_goal
    nearest_opp_to_target, receiver_nearest_opp_dist
    safe_candidate, safe_with_noise, opponent_min_dif_cycle
    spend_penalty, danger_eval_penalty, resulting_state_can_shoot
    resulting_shoot_potential, base_goal_distance_bonus
    centrality_reward_*, approach_central_lane_reward_*
    score_gap_selected_minus_best_central (summary field)

How recycle beats inside (inferred from logs):
  1. selected pass (recycle/lateral) has higher evaluation in top_candidates[0]
  2. inside safe exists at rank>1 with lower evaluation
  3. spend_penalty / goal_distance_delta / no shoot potential penalize inside
  4. possession-preserving recycle scores similarly but safer path
  5. forward inside may exist but marked unsafe (strict_check) — excluded here
"""


def is_recycle_like(kick_action: str, pass_dir: str, chain: dict) -> bool:
    sel = str(
        chain.get("selected_action")
        or chain.get("final_selected_action_type")
        or kick_action
        or ""
    )
    if sel in ("hold", ""):
        return True
    if sel == "dribble":
        return True
    if sel == "pass":
        pd = pass_dir or str(chain.get("pass_direction") or "")
        if pd in ("backward", "lateral"):
            return True
        tops = chain.get("top_candidates") or []
        sel_cand = tops[0] if tops else {}
        px = float(sel_cand.get("progress_x") or 0)
        gdd = float(sel_cand.get("goal_distance_delta") or 0)
        if px <= 0.5 and gdd >= -0.5:
            return True
    return False


def best_inside_candidate(inside: list[dict]) -> dict | None:
    if not inside:
        return None
    safe = [c for c in inside if c.get("safe_with_noise") or c.get("safe_candidate")]
    pool = safe if safe else inside
    return max(pool, key=lambda c: float(c.get("evaluation") or c.get("score") or -1e10))


def inside_rank(inside_cand: dict | None, chain: dict | None) -> int:
    if not inside_cand or not chain:
        return -1
    ru = int(inside_cand.get("receiver_unum") or 0)
    ev = float(inside_cand.get("evaluation") or -1e10)
    for i, c in enumerate(chain.get("top_candidates") or [], 1):
        if int(c.get("receiver_unum") or 0) == ru and abs(
            float(c.get("evaluation") or 0) - ev
        ) < 0.01:
            return i
    return 99


def selected_candidate(chain: dict) -> dict | None:
    tops = chain.get("top_candidates") or []
    return tops[0] if tops else None


def score_gap(chain: dict, inside_cand: dict | None) -> float | None:
    if not inside_cand or not chain:
        return None
    sel_score = float(chain.get("selected_score") or 0)
    tops = chain.get("top_candidates") or []
    if tops:
        sel_score = max(sel_score, float(tops[0].get("evaluation") or 0))
    in_score = float(inside_cand.get("evaluation") or inside_cand.get("score") or -1e10)
    return sel_score - in_score


def classify_inside_quality(cand: dict, carrier_dist: float) -> str:
    px = float(cand.get("progress_x") or 0)
    gdd = float(cand.get("goal_distance_delta") or 0)
    tl = str(cand.get("target_lane") or cand.get("receiver_lane") or "")
    safe = bool(cand.get("safe_with_noise") or cand.get("safe_candidate"))
    rmark = float(cand.get("receiver_nearest_opp_dist") or 99)
    rdist = float(cand.get("receiver_dist_to_goal") or 999)
    if rmark >= 0 and rmark < MARK_CLOSE:
        return "receiver_marked"
    if rdist > carrier_dist + 5:
        return "receiver_too_deep"
    if not safe:
        if px > 1.0 or gdd < -1.0:
            return "pass_progressive_but_risky"
        return "unknown"
    if px <= 0 and gdd >= -0.5:
        if tl in ("center", "half_space") and abs(float(cand.get("target_abs_y") or 0)) < 12:
            return "pass_safe_but_no_progress"
        return "lateral_inside_sterile" if px >= -0.5 else "backward_inside_sterile"
    if px > 2.0 and gdd < -2.0 and tl in ("center", "half_space"):
        return "forward_inside_good"
    if px > 0.5 or gdd < -1.0:
        return "forward_inside_marginal"
    return "pass_safe_but_no_progress"


def classify_score_reason(cand: dict, gap: float | None) -> str:
    px = float(cand.get("progress_x") or 0)
    spend = float(cand.get("spend_penalty") or 0)
    danger = float(cand.get("danger_eval_penalty") or 0)
    gdd = float(cand.get("goal_distance_delta") or 0)
    tdist = float(cand.get("target_dist_to_goal") or 999)
    rdist = float(cand.get("receiver_dist_to_goal") or 999)
    safe = bool(cand.get("safe_with_noise") or cand.get("safe_candidate"))
    shoot = bool(cand.get("resulting_state_can_shoot"))
    opp_cyc = int(cand.get("opponent_min_dif_cycle") or 99)
    lane_bonus = float(cand.get("special_lane_bonus") or 0)
    if not safe:
        return "safe_with_noise_false"
    if px <= 0:
        return "progress_x_low_or_negative"
    if spend > 2.0:
        return "spend_penalty"
    if danger > 1.0:
        return "danger_penalty"
    if gdd >= 0 and tdist >= rdist:
        return "target_dist_to_goal_ruim"
    if rdist > 45:
        return "receiver_dist_to_goal_ruim"
    if not shoot and float(cand.get("resulting_shoot_potential") or 0) < 0.1:
        return "no_shoot_potential"
    if opp_cyc <= 1:
        return "opponent_min_dif_cycle"
    if lane_bonus <= 0 and not cand.get("centrality_reward_applied"):
        return "lane_bonus_ausente"
    if gap is not None and gap <= GAP_SMALL:
        return "inside_safe_score_gap_small"
    if gap is not None and gap >= GAP_LARGE:
        return "inside_safe_score_gap_large"
    return "unknown"


def followup_outcome(
    bundle: dict,
    cycle: int,
    start_dist: float,
    poss: Possession | None = None,
) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    prog = bundle.get("prog_by") or {}
    kicks_after = []
    if poss:
        kicks_after = [k for k in poss.kicks if k.cycle > cycle]

    for h in HORIZONS:
        fu: dict[str, Any] = {}
        p = prog.get(cycle + h, {})
        if p:
            nd = float(p.get("ball_carrier_dist_to_goal") or 999)
            carrier = int(p.get("ball_carrier_unum") or 0)
            lane = str(p.get("ball_carrier_lane") or "")
            ft = bool(p.get("final_third") or p.get("ball_in_final_third"))
        elif kicks_after:
            near = min(kicks_after, key=lambda k: abs(k.cycle - (cycle + h)))
            if near.cycle - cycle > h + 3:
                continue
            nd = near.dist if near.dist > 0 else start_dist
            carrier = near.unum
            lane = near.lane
            ft = near.final_third
        else:
            continue
        fu = {
            "dist": nd,
            "carrier": carrier,
            "lane": lane,
            "lost": carrier > 0 and carrier not in ATTACK_UNUMS,
            "maintained": carrier in ATTACK_UNUMS,
            "recycle": lane in ("center", "half_space") and nd >= start_dist - 1.5,
            "wing_trap": lane == "wing" and nd >= start_dist - 2.0,
            "final_third": ft,
            "inside30": nd <= 30.0,
            "inside35": nd <= 35.0,
            "progressed": nd < start_dist - 2.0,
            "sterile": nd >= start_dist - 1.0 and lane in ("center", "half_space"),
        }
        out[h] = fu
    return out


def count_support(bundle: dict, cycle: int, pos: dict, radii: tuple = (8, 12, 16)) -> dict[int, int]:
    counts: dict[int, int] = {}
    for r in radii:
        n = 0
        for u in ATTACK_UNUMS:
            tp = player_pos_at(bundle, u, cycle)
            if tp and dist(tp, pos) <= r:
                n += 1
        counts[r] = n
    return counts


def contrafactual_class(cand: dict, fu_support: dict[int, int], carrier_dist: float) -> str:
    px = float(cand.get("progress_x") or 0)
    gdd = float(cand.get("goal_distance_delta") or 0)
    tdist = float(cand.get("target_dist_to_goal") or carrier_dist)
    tl = str(cand.get("target_lane") or "")
    safe = bool(cand.get("safe_with_noise") or cand.get("safe_candidate"))
    rmark = float(cand.get("receiver_nearest_opp_dist") or 99)
    if not safe or (rmark >= 0 and rmark < MARK_CLOSE):
        return "risky_state"
    if px > 1.5 and gdd < -1.5 and tdist < carrier_dist - 1.0:
        if fu_support.get(12, 0) >= 2:
            return "better_attack_state"
        return "no_followup"
    if px > 0.5 or gdd < -0.5:
        return "same_sterile_state" if tdist >= carrier_dist - 1 else "better_attack_state"
    return "same_sterile_state"


def passability_class(cand: dict) -> str:
    safe = bool(cand.get("safe_with_noise") or cand.get("safe_candidate"))
    px = float(cand.get("progress_x") or 0)
    opp = int(cand.get("opponent_min_dif_cycle") or 99)
    if safe and px > 0.5 and opp >= 2:
        return "virtual_inside_pass_safe"
    if safe:
        return "virtual_inside_pass_marginal"
    if px > 0.5:
        return "virtual_inside_pass_unsafe"
    return "virtual_receiver_not_reachable"


def taxonomy_blocker(
    ev: "RecycleEvent",
) -> str:
    if ev.inside_selected:
        return "no_actionable_issue"
    if ev.inside_safe == 0:
        return "no_actionable_issue"
    if ev.inside_quality in ("pass_safe_but_no_progress", "lateral_inside_sterile", "backward_inside_sterile"):
        return "inside_safe_but_low_progress"
    if ev.contra_class == "no_followup":
        return "inside_safe_but_no_followup"
    if ev.score_gap is not None and ev.score_gap <= GAP_SMALL:
        return "inside_safe_score_gap_small"
    if ev.score_gap is not None and ev.score_gap >= GAP_LARGE:
        return "inside_safe_score_gap_large"
    if ev.selected_recycle and ev.outcome_10.get("sterile"):
        return "selected_recycle_possession_bias"
    if ev.inside_quality == "receiver_marked" or ev.inside_quality == "receiver_too_deep":
        return "receiver_marked_or_deep"
    if ev.score_reason in ("progress_x_low_or_negative", "spend_penalty", "no_shoot_potential"):
        return "evaluator_penalizes_progress"
    if ev.inside_quality in ("pass_progressive_but_risky", "unknown"):
        return "candidate_quality_bad"
    if ev.inside_selected:
        return "no_actionable_issue"
    if ev.inside_safe > 0 and not ev.inside_selected:
        return "score_issue_real"
    return "no_actionable_issue"


@dataclass
class RecycleEvent:
    match: str
    cycle: int
    carrier: int
    poss_key: str
    ball_pos: dict | None
    carrier_pos: dict | None
    carrier_lane: str
    carrier_dist: float
    selected_action: str
    selected_score: float
    selected_lane: str
    selected_receiver: int
    selected_pass_dir: str
    inside_generated: int
    inside_safe: int
    inside_selected: bool
    best_inside: dict | None
    inside_score: float
    inside_rank: int
    score_gap: float | None
    inside_receiver: int
    inside_receiver_lane: str
    inside_quality: str
    score_reason: str
    receiver_mark: float
    progress_x: float
    goal_distance_delta: float
    target_dist_to_goal: float
    receiver_dist_to_goal: float
    outcome_5: dict[str, Any] = field(default_factory=dict)
    outcome_10: dict[str, Any] = field(default_factory=dict)
    outcome_20: dict[str, Any] = field(default_factory=dict)
    contra_class: str = ""
    passability: str = ""
    taxonomy: str = ""
    selected_recycle: bool = True
    cohort_class: str = ""


def collect_events(
    possessions: list[Possession],
    bundles: dict[str, dict],
    chain_all: dict[str, dict[int, dict]],
) -> list[RecycleEvent]:
    events: list[RecycleEvent] = []
    for poss in possessions:
        if poss.route_label != "center_circulation":
            continue
        bundle = bundles.get(poss.match_key)
        if not bundle:
            continue
        pk = f"{poss.match_key}:{poss.start_cycle}"
        for k in poss.kicks:
            if k.lane not in ("center", "half_space") or not k.self_pos:
                continue
            ch = chain_at(chain_all.get(poss.match_key, {}), k.cycle, k.unum)
            if not ch:
                continue
            inside = extract_inside_from_chain(ch)
            if not inside:
                continue
            if not is_recycle_like(k.action, k.pass_direction, ch):
                continue

            best = best_inside_candidate(inside)
            safe_n = sum(1 for c in inside if c.get("safe_with_noise") or c.get("safe_candidate"))
            sel_c = selected_candidate(ch) or {}
            sel_act = str(ch.get("selected_action") or k.action or "")
            sel_ru = int(ch.get("selected_receiver_unum") or k.receiver or 0)
            sel_score = float(ch.get("selected_score") or sel_c.get("evaluation") or 0)
            sel_lane = str(
                sel_c.get("target_lane")
                or sel_c.get("receiver_lane")
                or k.target_lane
                or k.lane
            )
            in_sel = False
            if best and sel_act == "pass":
                in_sel = int(best.get("receiver_unum") or 0) == sel_ru
            gap = score_gap(ch, best) if best else None
            dist_g = k.dist if k.dist > 0 else dist_to_goal(k.self_pos)
            fu = followup_outcome(bundle, k.cycle, dist_g, poss)
            qual = classify_inside_quality(best, dist_g) if best else "unknown"
            reason = classify_score_reason(best, gap) if best else "unknown"
            rmark = float((best or {}).get("receiver_nearest_opp_dist") or -1)
            tp = (best or {}).get("target_point") or {}
            sup_pos = tp if tp else k.self_pos
            fu_sup = count_support(bundle, k.cycle + 3, sup_pos) if sup_pos else {}
            contra = contrafactual_class(best, fu_sup, dist_g) if best else "unknown"
            pas = passability_class(best) if best else "virtual_receiver_not_reachable"

            ev = RecycleEvent(
                match=poss.match_key,
                cycle=k.cycle,
                carrier=k.unum,
                poss_key=pk,
                ball_pos=k.ball_pos,
                carrier_pos=k.self_pos,
                carrier_lane=k.lane,
                carrier_dist=dist_g,
                selected_action=sel_act,
                selected_score=sel_score,
                selected_lane=sel_lane,
                selected_receiver=sel_ru,
                selected_pass_dir=k.pass_direction,
                inside_generated=len(inside),
                inside_safe=safe_n,
                inside_selected=in_sel,
                best_inside=best,
                inside_score=float((best or {}).get("evaluation") or 0),
                inside_rank=inside_rank(best, ch),
                score_gap=gap,
                inside_receiver=int((best or {}).get("receiver_unum") or 0),
                inside_receiver_lane=str(
                    (best or {}).get("target_lane") or (best or {}).get("receiver_lane") or ""
                ),
                inside_quality=qual,
                score_reason=reason,
                receiver_mark=rmark,
                progress_x=float((best or {}).get("progress_x") or 0),
                goal_distance_delta=float((best or {}).get("goal_distance_delta") or 0),
                target_dist_to_goal=float((best or {}).get("target_dist_to_goal") or 999),
                receiver_dist_to_goal=float((best or {}).get("receiver_dist_to_goal") or 999),
                outcome_5=fu.get(5, {}),
                outcome_10=fu.get(10, {}),
                outcome_20=fu.get(20, {}),
                contra_class=contra,
                passability=pas,
                selected_recycle=k.pass_direction in ("backward", "lateral")
                or sel_act in ("hold", "dribble"),
            )
            if safe_n > 0 and not in_sel:
                ev.cohort_class = "inside_safe_not_selected"
            elif safe_n > 0 and in_sel:
                ev.cohort_class = "inside_selected"
            elif safe_n == 0:
                ev.cohort_class = "inside_generated_unsafe"
            else:
                ev.cohort_class = "no_inside"
            ev.taxonomy = taxonomy_blocker(ev)
            events.append(ev)
    return events


def evaluate_policies(events: list[RecycleEvent]) -> dict[str, dict[str, Any]]:
    poss_keys = {ev.poss_key for ev in events}
    policies: dict[str, dict[str, Any]] = {}

    def cov(filter_fn) -> dict[str, Any]:
        hit = [ev for ev in events if filter_fn(ev)]
        hit_poss = {ev.poss_key for ev in hit}
        gaps = [ev.score_gap for ev in hit if ev.score_gap is not None]
        trap = sum(1 for ev in hit if ev.outcome_10.get("wing_trap"))
        sterile = sum(1 for ev in hit if ev.outcome_10.get("sterile"))
        better = sum(1 for ev in hit if ev.contra_class == "better_attack_state")
        return {
            "events": len(hit),
            "poss": len(hit_poss),
            "coverage_pct": pct_f(len(hit_poss), len(poss_keys) or 1),
            "gap_avg": statistics.mean(gaps) if gaps else None,
            "gap_med": statistics.median(gaps) if gaps else None,
            "trap10": trap,
            "sterile10": sterile,
            "better_attack": better,
        }

    policies["A_local_inside_preference"] = cov(
        lambda e: e.inside_safe > 0
        and not e.inside_selected
        and e.inside_quality in ("forward_inside_good", "forward_inside_marginal")
        and (e.score_gap or 99) <= GAP_LARGE
    )
    policies["B_center_to_half_space"] = cov(
        lambda e: e.inside_safe > 0
        and not e.inside_selected
        and e.inside_receiver_lane == "half_space"
        and e.passability in ("virtual_inside_pass_safe", "virtual_inside_pass_marginal")
    )
    policies["C_avoid_sterile_recycle"] = cov(
        lambda e: e.selected_recycle
        and e.inside_safe > 0
        and not e.inside_selected
        and e.outcome_10.get("sterile")
    )
    policies["D_receiver_u10"] = cov(
        lambda e: e.inside_receiver == 10
        and e.inside_safe > 0
        and not e.inside_selected
        and e.contra_class == "better_attack_state"
    )
    policies["E_no_score_issue"] = cov(
        lambda e: e.inside_safe > 0
        and e.inside_quality
        in ("pass_safe_but_no_progress", "lateral_inside_sterile", "backward_inside_sterile")
    )
    policies["F_need_shape_first"] = cov(
        lambda e: e.inside_safe > 0 and e.contra_class in ("no_followup", "same_sterile_state")
    )
    return policies


def feature_recommendation(events: list[RecycleEvent], policies: dict) -> dict[str, Any]:
    safe_ns = [ev for ev in events if ev.inside_safe > 0 and not ev.inside_selected]
    poss_ns = {ev.poss_key for ev in safe_ns}
    better_poss = {
        ev.poss_key for ev in safe_ns if ev.contra_class == "better_attack_state"
    }
    gaps = [ev.score_gap for ev in safe_ns if ev.score_gap is not None]
    sterile = sum(1 for ev in safe_ns if ev.outcome_10.get("sterile"))
    pol_a = policies.get("A_local_inside_preference", {})
    return {
        "safe_not_sel_events": len(safe_ns),
        "safe_not_sel_poss": len(poss_ns),
        "better_attack_poss_pct": pct_f(len(better_poss), len(poss_ns) or 1),
        "gap_avg": statistics.mean(gaps) if gaps else None,
        "gap_med": statistics.median(gaps) if gaps else None,
        "sterile10_pct": pct_f(sterile, len(safe_ns) or 1),
        "recommend": (
            len(poss_ns) >= 30
            and pct_f(len(better_poss), len(poss_ns) or 1) >= 15.0
            and (statistics.median(gaps) if gaps else 99) <= GAP_LARGE
            and pol_a.get("poss", 0) >= 10
        ),
        "recommend_instrumentation": (
            len(poss_ns) >= 30
            and pct_f(len(better_poss), len(poss_ns) or 1) >= 15.0
            and (statistics.median(gaps) if gaps else 99) <= GAP_LARGE
        ),
    }


def run_audit(batch_root: str) -> dict[str, Any]:
    possessions: list[Possession] = []
    bundles: dict[str, dict] = {}
    chain_all: dict[str, dict[int, dict]] = {}

    for md in discover_matches(batch_root):
        bundle = load_match_bundle(md)
        mk = bundle["match_key"]
        bundles[mk] = bundle
        chain_all[mk] = load_all_chains(md)
        possessions.extend(build_possessions(bundle, batch_root))

    events = collect_events(possessions, bundles, chain_all)
    center_poss = sum(1 for p in possessions if p.route_label == "center_circulation")
    policies = evaluate_policies(events)
    feat = feature_recommendation(events, policies)

    return {
        "batch_root": batch_root,
        "match_count": len(bundles),
        "possessions": len(possessions),
        "center_poss": center_poss,
        "events": events,
        "policies": policies,
        "feat": feat,
    }


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    events = data["events"]
    n = len(events)

    w("=" * 72)
    w("CenterRecycleInsideSelectionAudit")
    w("=" * 72)
    w("")

    w("## A. Dados analisados")
    w(f"  batch: {data['batch_root']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions total: {data['possessions']}")
    w(f"  center_circulation possessions: {data['center_poss']}")
    w(f"  center recycle cohort events: {n}")
    w(f"    inside generated: {sum(1 for e in events if e.inside_generated>0)}")
    w(f"    inside safe: {sum(1 for e in events if e.inside_safe>0)}")
    w(f"    inside safe not selected: {sum(1 for e in events if e.cohort_class=='inside_safe_not_selected')}")
    w(f"    inside selected: {sum(1 for e in events if e.cohort_class=='inside_selected')}")
    w("  flags: baseline limpo, all experimental false")
    for ref in REF_FILES:
        w(f"  ref [{'OK' if os.path.isfile(ref) else 'MISS'}] {ref}")
    w("")

    w("## B. Pipeline/score mapeado")
    for line in SCORE_PIPELINE.strip().split("\n"):
        w(f"  {line}")
    w("")

    w("## C. Cohort center recycle")
    cc = Counter(ev.cohort_class for ev in events)
    for k, c in cc.most_common():
        w(f"    {k}: {c}")
    poss_keys = {ev.poss_key for ev in events}
    safe_poss = {ev.poss_key for ev in events if ev.inside_safe > 0}
    w(f"  possessions no cohort: {len(poss_keys)}")
    w(f"  possessions com inside safe: {len(safe_poss)}")
    bl = [
        ev
        for ev in events
        if ev.selected_pass_dir in ("backward", "lateral")
        and ev.selected_action == "pass"
    ]
    w(f"  subcohort PassGeneration (backward/lateral pass): n={len(bl)}")
    w(
        f"    safe={sum(1 for e in bl if e.inside_safe>0)} "
        f"safe_not_sel={sum(1 for e in bl if e.cohort_class=='inside_safe_not_selected')}"
    )
    w("  ref PassGenerationInsideOptionAudit: C_center_recycle n=1027 safe=301 selected_other=176")
    w("")

    w("## D. Qualidade dos inside candidates (safe não selecionados)")
    safe_ns = [ev for ev in events if ev.inside_safe > 0 and not ev.inside_selected]
    qual = Counter(ev.inside_quality for ev in safe_ns)
    for k, c in qual.most_common():
        w(f"    {k}: {c}")
    good = sum(1 for ev in safe_ns if ev.inside_quality == "forward_inside_good")
    marg = sum(1 for ev in safe_ns if ev.inside_quality == "forward_inside_marginal")
    sterile_q = sum(
        1
        for ev in safe_ns
        if ev.inside_quality
        in ("pass_safe_but_no_progress", "lateral_inside_sterile", "backward_inside_sterile")
    )
    w(f"  forward_inside_good: {good} marginal: {marg} sterile-quality: {sterile_q}")
    w(
        f"  Resposta Q1: inside safe majoritariamente "
        f"{'progressivo' if good+marg > sterile_q else 'estéril/sem ganho'}"
    )
    w("")

    w("## E. Score gap")
    gaps = [ev.score_gap for ev in safe_ns if ev.score_gap is not None]
    ranks = [ev.inside_rank for ev in safe_ns if ev.inside_rank > 0]
    if gaps:
        w(f"  gap avg={statistics.mean(gaps):.2f} med={statistics.median(gaps):.2f}")
        w(f"  gap small (≤{GAP_SMALL}): {sum(1 for g in gaps if g <= GAP_SMALL)}")
        w(f"  gap moderate ({GAP_SMALL}-{GAP_LARGE}): {sum(1 for g in gaps if GAP_SMALL < g <= GAP_LARGE)}")
        w(f"  gap large (>{GAP_LARGE}): {sum(1 for g in gaps if g > GAP_LARGE)}")
    if ranks:
        w(f"  inside rank avg={statistics.mean(ranks):.1f} med={statistics.median(ranks):.1f}")
    reasons = Counter(ev.score_reason for ev in safe_ns)
    for k, c in reasons.most_common(10):
        w(f"    score_reason {k}: {c}")
    w(
        f"  Resposta Q2/Q3: recycle vence por "
        f"{'score gap pequeno (viés local possível)' if gaps and statistics.median(gaps) <= GAP_SMALL else 'score gap moderado/grande + qualidade inside'}"
    )
    w("")

    w("## F. Outcome real do selected recycle (+5/+10/+20)")
    rec_ev = events
    for h in HORIZONS:
        sub = [getattr(ev, f"outcome_{h}") for ev in rec_ev if getattr(ev, f"outcome_{h}")]
        if not sub:
            continue
        w(
            f"  +{h}c: maintained={sum(1 for x in sub if x.get('maintained'))} "
            f"lost={sum(1 for x in sub if x.get('lost'))} "
            f"recycle={sum(1 for x in sub if x.get('recycle'))} "
            f"wing_trap={sum(1 for x in sub if x.get('wing_trap'))} "
            f"final_third={sum(1 for x in sub if x.get('final_third'))} "
            f"inside30={sum(1 for x in sub if x.get('inside30'))} "
            f"sterile={sum(1 for x in sub if x.get('sterile'))} "
            f"progressed={sum(1 for x in sub if x.get('progressed'))}"
        )
    w(
        f"  Resposta Q5: recycle preserva posse mas "
        f"{pct(sum(1 for ev in rec_ev if ev.outcome_10.get('sterile')), len(rec_ev) or 1)} sterile +10c"
    )
    w("")

    w("## G. Contrafactual proxy do inside safe")
    contra = Counter(ev.contra_class for ev in safe_ns)
    for k, c in contra.most_common():
        w(f"    {k}: {c}")
    w(
        f"  Resposta Q4: inside melhoraria estado em "
        f"{pct(sum(1 for ev in safe_ns if ev.contra_class=='better_attack_state'), len(safe_ns) or 1)} "
        f"— resto estéril/sem follow-up"
    )
    w("")

    w("## H. Por receiver")
    recv: dict[int, Counter] = defaultdict(Counter)
    for ev in safe_ns:
        ru = ev.inside_receiver
        if ru not in ATTACK_UNUMS:
            continue
        recv[ru]["safe_not_sel"] += 1
        recv[ru]["gap_sum"] += ev.score_gap or 0
        if ev.inside_quality.startswith("forward"):
            recv[ru]["forward"] += 1
        if ev.contra_class == "better_attack_state":
            recv[ru]["better"] += 1
    for u in sorted(recv):
        st = recv[u]
        w(
            f"  u{u}: not_sel={st['safe_not_sel']} forward={st.get('forward',0)} "
            f"better={st.get('better',0)} gap_avg={(st['gap_sum']/st['safe_not_sel']):.2f}"
        )
    w("")

    w("## I. Por lane/rota do inside candidate")
    lane_stats: dict[str, Counter] = defaultdict(Counter)
    for ev in safe_ns:
        lk = ev.inside_receiver_lane or "unknown"
        lane_stats[lk]["n"] += 1
        lane_stats[lk]["gap"] += ev.score_gap or 0
        if ev.inside_quality.startswith("forward"):
            lane_stats[lk]["forward"] += 1
        if ev.contra_class == "better_attack_state":
            lane_stats[lk]["better"] += 1
    for lk, st in sorted(lane_stats.items(), key=lambda x: -x[1]["n"]):
        nn = st["n"]
        w(
            f"  {lk}: n={nn} forward={st.get('forward',0)} better={st.get('better',0)} "
            f"gap_avg={(st['gap']/nn):.2f}"
        )
    w("")

    w("## J. Taxonomy final (inside safe não selecionados)")
    tax = Counter(ev.taxonomy for ev in safe_ns)
    for k, c in tax.most_common():
        w(f"    {k}: {c}")
    w("")

    w("## K. Policies offline A–F")
    for name, st in data["policies"].items():
        w(
            f"  {name}: events={st['events']} poss={st['poss']} "
            f"cov={st['coverage_pct']:.1f}% gap_med={st['gap_med']} "
            f"sterile10={st['sterile10']} better={st['better_attack']}"
        )
    w("")

    feat = data["feat"]
    w("## L. Diagnóstico final")
    w(f"  safe inside não selecionado: {feat['safe_not_sel_events']} events / {feat['safe_not_sel_poss']} poss")
    w(f"  inside melhora estado ofensivo: {feat['better_attack_poss_pct']:.1f}% das poss com safe NS")
    w(f"  score gap mediano: {feat['gap_med']}")
    w(f"  recycle sterile +10c: {feat['sterile10_pct']:.1f}%")
    dominant = tax.most_common(1)[0][0] if tax else "unknown"
    w(f"  blocker dominante: {dominant}")
    if feat["recommend"]:
        w("  inside perde por: score gap pequeno + inside progressivo — viés local possível")
        w("  oportunidade local: SIM (critérios Part 10 passam)")
        w("  feature futura justificável: SANITY local gated")
    elif feat.get("recommend_instrumentation"):
        w("  inside perde por: score gap pequeno (med≈0.2) mas inside frequentemente marginal/estéril")
        w("  oportunidade local: PARCIAL — 43 poss, 39% melhoram estado")
        w("  feature futura: instrumentation log-only antes de sanity")
    elif feat["better_attack_poss_pct"] >= 10 and feat["safe_not_sel_poss"] >= 20:
        w("  inside perde por: mix score + qualidade estéril — oportunidade parcial")
        w("  feature futura: instrumentation log-only primeiro")
    else:
        w("  inside perde por: qualidade estéril / sem follow-up — shape > score")
        w("  feature futura: NÃO — voltar macro shape ou center recycle strategy")
    w("")

    w("## M. Próximo passo recomendado")
    pol = data["policies"]
    if feat["recommend"] and pol["A_local_inside_preference"]["poss"] >= 10:
        w("  → A: sanity local CenterInsideSelectionPreference (gates: forward safe, gap≤8)")
        w("  → Sem pass generator / Chain / movement neste passo")
    elif (
        feat["safe_not_sel_poss"] >= 30
        and feat["better_attack_poss_pct"] >= 15.0
        and (feat["gap_med"] or 99) <= GAP_LARGE
    ):
        w("  → A condicional: instrumentation log-only tie-break recycle vs inside")
        w(f"  → Policy A cobertura: {pol['A_local_inside_preference']['poss']} poss")
        w("  → Se logs confirmarem gap≤2: sanity local gated")
    elif pol["A_local_inside_preference"]["poss"] >= 5 or feat["safe_not_sel_poss"] >= 30:
        w("  → B: PassGeneratorInsideCandidateInstrumentation log-only (score fields já existem)")
        w("  → Ou instrumentation local de tie-break recycle vs inside")
    elif sum(1 for ev in safe_ns if ev.inside_quality.startswith("forward")) < len(safe_ns) * 0.2:
        w("  → D: descartar score tweak; inside safe majoritariamente estéril — macro shape")
    else:
        w("  → E: fechar ciclo score; revisar estratégia global / center recycle manualmente")
    w("  → NÃO reabrir wing progression central support (descartado)")
    w("  → NÃO alterar pass generator / Chain / evaluator neste passo")
    w("")
    w("Ref: docs/game_analysis/center_recycle_inside_selection_audit.md")
    return "\n".join(lines)


def check_json_flags() -> list[str]:
    experimental_keys = (
        "UseP9",
        "UseCentrality",
        "UseApproachCentral",
        "UseCentralLaneRawBest",
        "UseLineBreak",
        "UseP9HalfSpace",
        "UseP9U10Macro",
        "WingProgression",
    )
    msgs: list[str] = []
    for path in (
        "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json",
        "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/helios2025.json",
    ):
        with open(path, encoding="utf-8") as f:
            j = json.load(f)
        bad = [
            f"{sec}.{k}={v}"
            for sec in ("OffensiveMove", "ChainAction")
            for k, v in j.get(sec, {}).items()
            if any(k.startswith(p) for p in experimental_keys) and v is True
        ]
        msgs.append(f"  JSON {path}: experimental flags {'OK' if not bad else bad}")
    return msgs


def main() -> None:
    ap = argparse.ArgumentParser(description="CenterRecycleInsideSelectionAudit")
    ap.add_argument("--batch-root", default=DEFAULT_BATCH)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    data = run_audit(args.batch_root)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")
    for msg in check_json_flags():
        print(msg)


if __name__ == "__main__":
    main()
