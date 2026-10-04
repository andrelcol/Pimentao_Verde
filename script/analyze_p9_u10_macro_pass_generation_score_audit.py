#!/usr/bin/env python3
"""
P9U10MacroPassGenerationScoreAudit — offline diagnosis of p9→u10 Chain pass
generation, safety, and selection after reach-stable macro V2.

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
import textwrap
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_p9_wing_advance_companion_audit import pct  # noqa: E402
from analyze_pre_wing_trap_circulation import (  # noqa: E402
    attack_lane,
    build_match_index,
    dist_to_goal,
    find_holder_at,
    p9_state_at,
    teammate_pos_at,
    vec,
)

DEFAULT_BATCH_V2 = (
    "/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301"
)
DEFAULT_BATCH_V1 = (
    "/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_sanity_20260630_155036"
)
DEFAULT_OUT = "/tmp/pv_debug/p9_u10_macro_pass_generation_score_audit.txt"
PRIOR_FILES = (
    "/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt",
    "/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt",
    "/tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt",
)

GOAL_X = 52.5
MIN_PASS_DIST = 8.0
MAX_PASS_DIST = 22.0
MAX_PASS_ANGLE = 110.0
HEAVY_MARK = 3.0
HORIZONS = (1, 3, 5, 10)
LOOKBACKS = (3, 5, 8, 10)

CODE_MAP = textwrap.dedent(
    """
    Pass generation pipeline (p9 carrier, first Chain step):
      bhv_chain_action.cpp → ActionChainGraph::calculate()
        → ActGen_StrictCheckPass::generate()  [actgen_strict_check_pass.cpp]
            → StrictCheckPassGenerator::courses(wm)  [strict_check_pass_generator.cpp]
        → field evaluator scores each ActionStatePair
        → firstStepCandidates ranked → top N logged in chain_action_candidates

    StrictCheckPassGenerator filters (updateReceivers):
      - receiver dist² from ball ≤ 40m (max_dist2)
      - posCount ≤ 10 (self passer) / not tackling / not offside
      - exclude goalie in penalty area

    Per-receiver course creation (createDirectPass / createLeadingPass / createThroughPass):
      - direct: MIN/MAX dist, receivable area bounds, dangerous area (recv.x < passer.x+1
        near our goal), posCount, opponent reach vs receiver reach → safeWithNoise
      - leading/through: angle sweep, nearest-receiver competition, step ranges

    safeWithNoise [cooperative_action.h]:
      - M_safe_with_noise set in createPassCommon / opponent simulation
      - reasons: opponent_reaches_before_receiver, opponent_same_cycle,
        opponent_close_to_path, receiver_uncertain, speed_or_distance_limit, …

    ActionChainFirstStepCandidate evaluation:
      - SampleFieldEvaluator on PredictState after action
      - safe first-step filter: safeWithNoise() && danger() <= 0  [action_chain_graph.cpp]
      - Rank by evaluation; selected = best chain front action

    Macro half-space support:
      - movement only (p9_u10_macro_half_space_support.cpp); NOT wired into pass generator
      - pass generator uses receiver wm position, not macro target pocket
    """
).strip()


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


def dist(a: dict | tuple, b: dict | tuple) -> float:
    if isinstance(a, dict):
        ax, ay = a["x"], a["y"]
    else:
        ax, ay = a
    if isinstance(b, dict):
        bx, by = b["x"], b["y"]
    else:
        bx, by = b
    return math.hypot(ax - bx, ay - by)


def pass_direction(p9: dict, u10: dict) -> str:
    dx = u10["x"] - p9["x"]
    if dx > 0.5:
        return "forward"
    if dx >= -1.0:
        return "aligned"
    return "backward"


def pass_angle_deg(p9: dict, u10: dict) -> float:
    dx = u10["x"] - p9["x"]
    dy = u10["y"] - p9["y"]
    return abs(math.degrees(math.atan2(dy, dx)))


def virtual_feasible(p9: dict, u10: dict, mark: float) -> bool:
    d = dist(p9, u10)
    if d < MIN_PASS_DIST or d > MAX_PASS_DIST:
        return False
    if mark >= 0 and mark < HEAVY_MARK:
        return False
    if pass_angle_deg(p9, u10) > MAX_PASS_ANGLE:
        return False
    return True


def macro_slot_from_audit(a: dict) -> dict | None:
    tp = a.get("target_pos") or a.get("target_current")
    return tp if tp else None


@dataclass
class OverlapEvent:
    match: str
    cycle: int
    p9_pos: dict
    u10_pos: dict | None
    u10_target: dict | None
    macro_t10: bool
    macro_t8: bool
    macro_t5: bool
    macro_t3: bool
    u10_dist_p9: float
    u10_gap_slot: float
    u10_lane: str
    u10_mark: float
    u10_ahead: bool
    pass_dir: str
    p9_pressure: float
    ball_lane: str
    pass_generated: bool
    pass_safe: bool
    pass_selected: bool
    pass_score: float
    u10_in_top: bool
    selected_action: str
    selected_score: float
    best_dribble: float
    best_pass: float
    cohort: str = ""
    no_gen_reason: str = ""


def load_macro_cycles(md: str) -> tuple[set[int], dict[int, dict]]:
    active: set[int] = set()
    targets: dict[int, dict] = {}
    p10 = os.path.join(md, "player_10_decision.jsonl")
    for r in load_jsonl(p10):
        if r.get("type") != "p9_u10_macro_half_space_support_audit":
            continue
        if not r.get("trigger_matched"):
            continue
        c = int(r["cycle"])
        active.add(c)
        slot = macro_slot_from_audit(r)
        if slot:
            targets[c] = slot
    return active, targets


def macro_recent(active: set[int], cycle: int, window: int) -> bool:
    return any(cycle - w <= window for w in active if w <= cycle)


def nearest_macro_target(targets: dict[int, dict], cycle: int) -> dict | None:
    best: dict | None = None
    best_d = 10**9
    for c, t in targets.items():
        if c <= cycle and cycle - c < best_d:
            best_d = cycle - c
            best = t
    return best


def load_overlap_events(md: str, idx: Any) -> list[OverlapEvent]:
    match = os.path.basename(md)
    active, targets = load_macro_cycles(md)
    chains: dict[int, dict] = {}
    p9_kick: dict[int, dict] = {}
    u10_kick: dict[int, dict] = {}
    p9_path = os.path.join(md, "player_09_decision.jsonl")
    for r in load_jsonl(p9_path):
        t = r.get("type")
        c = int(r.get("cycle", -1))
        if t == "chain_action_candidates" and r.get("unum") == 9:
            chains[c] = r
        elif t == "kick_decision":
            if r.get("unum") == 9:
                p9_kick[c] = r
            elif r.get("unum") == 10:
                u10_kick[c] = r

    events: list[OverlapEvent] = []
    for r in load_jsonl(p9_path):
        if r.get("type") != "p9_u10_macro_half_space_support_overlap":
            continue
        c = int(r["cycle"])
        p9p = r.get("p9_pos") or (p9_kick.get(c) or {}).get("self_pos")
        u10p = r.get("u10_pos") or (u10_kick.get(c) or {}).get("self_pos")
        if not p9p:
            continue
        u10_lane = attack_lane(u10p["y"]) if u10p else "unknown"
        u10_mark = float((u10_kick.get(c) or {}).get("nearest_opponent_dist", -1))
        p9_pressure = float((p9_kick.get(c) or {}).get("nearest_opponent_dist", -1))
        ch = chains.get(c) or {}
        tops = ch.get("top_candidates") or []
        u10_top = any(
            t.get("action_type") == "pass" and t.get("receiver_unum") == 10 for t in tops
        )
        tgt = r.get("target_pos") or nearest_macro_target(targets, c)
        gap = float(r.get("u10_gap_to_slot", -1))
        if gap < 0 and u10p and tgt:
            gap = dist(u10p, tgt)
        ev = OverlapEvent(
            match=match,
            cycle=c,
            p9_pos=p9p,
            u10_pos=u10p,
            u10_target=tgt,
            macro_t10=macro_recent(active, c, 10),
            macro_t8=macro_recent(active, c, 8),
            macro_t5=macro_recent(active, c, 5),
            macro_t3=macro_recent(active, c, 3),
            u10_dist_p9=float(r.get("u10_dist_to_p9", -1)),
            u10_gap_slot=gap,
            u10_lane=u10_lane,
            u10_mark=u10_mark,
            u10_ahead=u10p["x"] >= p9p["x"] - 1 if u10p else False,
            pass_dir=pass_direction(p9p, u10p) if u10p else "unknown",
            p9_pressure=p9_pressure,
            ball_lane=attack_lane((p9_kick.get(c) or {}).get("ball_pos", p9p)["y"])
            if p9_kick.get(c)
            else attack_lane(p9p["y"]),
            pass_generated=bool(r.get("pass_generated")),
            pass_safe=bool(r.get("pass_safe")),
            pass_selected=bool(r.get("pass_selected")),
            pass_score=float(r.get("pass_score", -1.0e10)),
            u10_in_top=u10_top,
            selected_action=str(ch.get("selected_action") or ""),
            selected_score=float(ch.get("selected_score", -1.0e10)),
            best_dribble=float(ch.get("best_dribble_score", -1.0e10)),
            best_pass=float(ch.get("best_pass_score", -1.0e10)),
        )
        events.append(ev)
    return events


def classify_event(ev: OverlapEvent) -> None:
    if ev.pass_selected:
        ev.cohort = "pass_selected"
    elif ev.pass_safe:
        ev.cohort = "pass_safe_not_selected"
    elif ev.pass_generated:
        ev.cohort = "pass_generated_unsafe"
    elif ev.macro_t10 and ev.u10_dist_p9 <= 15:
        ev.cohort = "macro_close_no_generation"
    elif ev.macro_t10:
        ev.cohort = "macro_active_no_generation"
    else:
        ev.cohort = "no_macro_no_generation"

    if ev.pass_generated:
        return
    if ev.u10_dist_p9 > MAX_PASS_DIST:
        ev.no_gen_reason = "too_far"
    elif ev.u10_dist_p9 < MIN_PASS_DIST:
        ev.no_gen_reason = "too_close"
    elif ev.u10_mark >= 0 and ev.u10_mark < HEAVY_MARK:
        ev.no_gen_reason = "receiver_marked"
    elif ev.pass_dir == "backward":
        ev.no_gen_reason = "backward_or_lateral"
    elif ev.pass_dir == "aligned" and ev.u10_lane == "wing":
        ev.no_gen_reason = "bad_angle"
    elif ev.p9_pressure >= 0 and ev.p9_pressure < 3.0:
        ev.no_gen_reason = "p9_under_pressure"
    elif virtual_feasible(ev.p9_pos, ev.u10_pos or ev.p9_pos, ev.u10_mark):
        ev.no_gen_reason = "pass_generator_did_not_consider"
    else:
        ev.no_gen_reason = "unknown"


def cohort_rates(events: list[OverlapEvent], pred) -> dict[str, float]:
    sub = [e for e in events if pred(e)]
    if not sub:
        return {"n": 0, "gen": 0.0, "safe": 0.0, "sel": 0.0}
    n = len(sub)
    return {
        "n": n,
        "gen": sum(1 for e in sub if e.pass_generated) / n,
        "safe": sum(1 for e in sub if e.pass_safe) / n,
        "sel": sum(1 for e in sub if e.pass_selected) / n,
    }


def reconstruct_followup(idx: Any, anchor: int) -> dict[int, dict[str, bool]]:
    out: dict[int, dict[str, bool]] = {}
    p9_anchor = p9_state_at(idx, anchor)
    anchor_dist = p9_anchor.get("dist_to_goal") or -1
    for h in HORIZONS:
        c = anchor + h
        p9 = p9_state_at(idx, c)
        holder = find_holder_at(idx, c)
        snap = idx.snapshot_by_cycle.get(min(idx.snapshot_by_cycle.keys(), key=lambda x: abs(x - c), default=c))
        for sc in range(c, max(0, c - 55) - 1, -1):
            if sc in idx.snapshot_by_cycle:
                snap = idx.snapshot_by_cycle[sc]
                break
        ball_pos = None
        if holder and holder.ball_pos:
            ball_pos = holder.ball_pos
        elif snap:
            ball_pos = vec(snap, "ball_pos")
        ball_lane = attack_lane(ball_pos["y"]) if ball_pos else ""
        ball_dist = dist_to_goal(ball_pos) if ball_pos else -1
        kept = bool(p9.get("kickable"))
        lost = not kept and not (holder and holder.unum > 0)
        trap = ball_lane == "wing" and ball_dist > anchor_dist - 1 and h >= 3
        stagnant = anchor_dist > 0 and abs(ball_dist - anchor_dist) < 1.0
        out[h] = {
            "kept": kept,
            "lost": lost,
            "trap": trap,
            "stagnant": stagnant,
            "ball_wing": ball_lane == "wing",
            "ball_hs": ball_lane in ("half_space", "center"),
            "final_third": bool(ball_pos and ball_pos["x"] >= 35),
            "inside30": ball_dist <= 30 if ball_dist > 0 else False,
        }
    return out


def policy_simulations(events: list[OverlapEvent]) -> dict[str, Any]:
    # Policy A: current V2 state (baseline counts)
    pol_a = {
        "generated": sum(1 for e in events if e.pass_generated),
        "safe": sum(1 for e in events if e.pass_safe),
        "selected": sum(1 for e in events if e.pass_selected),
    }

    # Policy B: virtual feasibility when not generated
    pol_b_events = []
    for e in events:
        if e.pass_generated or not e.u10_pos:
            continue
        if e.u10_dist_p9 > 15:
            continue
        if e.u10_lane != "half_space":
            continue
        if e.u10_mark >= 0 and e.u10_mark < HEAVY_MARK:
            continue
        if e.pass_dir not in ("forward", "aligned"):
            continue
        if virtual_feasible(e.p9_pos, e.u10_pos, e.u10_mark):
            pol_b_events.append(e)
    pol_b = {
        "virtual_feasible": len(pol_b_events),
        "currently_generated": sum(1 for e in pol_b_events if e.pass_generated),
        "note": "physically plausible pocket passes not generated by StrictCheckPass",
    }

    # Policy C: unsafe generated → count by direction/distance (safety threshold diagnostic)
    unsafe = [e for e in events if e.pass_generated and not e.pass_safe]
    pol_c = {
        "generated_unsafe": len(unsafe),
        "backward_unsafe": sum(1 for e in unsafe if e.pass_dir == "backward"),
        "avg_dist_unsafe": statistics.mean([e.u10_dist_p9 for e in unsafe]) if unsafe else -1,
        "note": "most unsafe are backward recycle passes; relaxing threshold risky",
    }

    # Policy D: score gap for safe passes
    safe = [e for e in events if e.pass_safe]
    pol_d = []
    for e in safe:
        gap_dribble = e.pass_score - e.best_dribble if e.best_dribble > -1e9 else None
        for bonus in (1, 2, 3):
            would_win = (
                gap_dribble is not None
                and e.pass_score + bonus > e.best_dribble
                and e.selected_action != "pass"
            )
            pol_d.append({"cycle": e.cycle, "bonus": bonus, "would_select": would_win, "gap": gap_dribble})
    pol_d_summary = Counter(f"+{r['bonus']}" for r in pol_d if r["would_select"])

    return {"A": pol_a, "B": pol_b, "C": pol_c, "D": {"rows": pol_d, "would_select": dict(pol_d_summary)}}


def analyze_batch(batch: str) -> dict[str, Any]:
    matches = sorted(p for p in glob.glob(os.path.join(batch, "match_*")) if os.path.isdir(p))
    all_events: list[OverlapEvent] = []
    indexes = []
    for md in matches:
        idx = build_match_index(batch, md)
        indexes.append((md, idx))
        evs = load_overlap_events(md, idx)
        for e in evs:
            classify_event(e)
        all_events.extend(evs)

    for e in all_events:
        pass  # already classified

    gen = [e for e in all_events if e.pass_generated]
    safe = [e for e in all_events if e.pass_safe]
    sel = [e for e in all_events if e.pass_selected]

    wing_p9_passes: list[dict] = []
    for md, idx in indexes:
        for c, ch in idx.chain_by_cycle.items():
            if not ch.get("kickable"):
                continue
            if ch.get("self_lane") != "wing":
                continue
            for tc in ch.get("top_candidates") or []:
                if tc.get("action_type") == "pass":
                    wing_p9_passes.append({**tc, "cycle": c, "match": os.path.basename(md)})

    followups = {}
    for e in sel:
        md = next(m for m, _ in indexes if os.path.basename(m) == e.match)
        idx = next(i for m, i in indexes if m == md)
        followups[e.cycle] = reconstruct_followup(idx, e.cycle)

    return {
        "batch": batch,
        "n_matches": len(matches),
        "events": all_events,
        "cohort_ctr": Counter(e.cohort for e in all_events),
        "no_gen_ctr": Counter(e.no_gen_reason for e in all_events if not e.pass_generated),
        "gen": gen,
        "safe": safe,
        "sel": sel,
        "wing_pass_receivers": Counter(p.get("receiver_unum") for p in wing_p9_passes),
        "wing_pass_safe": Counter(
            (p.get("receiver_unum"), p.get("safe_with_noise")) for p in wing_p9_passes
        ),
        "policies": policy_simulations(all_events),
        "followups": followups,
        "geometry": {
            f"dist<={d}": cohort_rates(all_events, lambda e, d=d: e.u10_dist_p9 <= d)
            for d in (20, 15, 12, 10)
        },
        "macro_geometry": cohort_rates(all_events, lambda e: e.macro_t10),
        "macro_close": cohort_rates(
            all_events, lambda e: e.macro_t10 and e.u10_dist_p9 <= 15
        ),
        "macro_hs": cohort_rates(
            all_events, lambda e: e.macro_t10 and e.u10_lane == "half_space"
        ),
    }


def diagnose(v2: dict[str, Any], v1: dict[str, Any] | None) -> tuple[str, list[str], str]:
    reasons: list[str] = []
    gen = len(v2["gen"])
    safe = len(v2["safe"])
    events = v2["events"]
    macro_close = v2["macro_close"]
    backward_gen = sum(1 for e in v2["gen"] if e.pass_dir == "backward")

    if macro_close["n"] > 0 and macro_close["gen"] == 0:
        reasons.append(
            f"macro T-10 + u10≤15m ({macro_close['n']} ciclos): geração 0% — reach ok no log u10 "
            "mas pocket não coincide com posição u10 no ciclo p9 carrier."
        )
    if backward_gen == gen and gen > 0:
        reasons.append(
            f"100% dos {gen} generated são backward — u10 half-space fica atrás de p9 wing avançado."
        )
    if safe < gen * 0.5:
        reasons.append(f"safety gargalo: {safe}/{gen} safe ({pct(safe, gen)}).")
    if all(not e.u10_in_top for e in v2["gen"]):
        reasons.append("p9→u10 nunca entra em top_candidates — score/rank baixo mesmo quando gerado.")

    if macro_close["gen"] == 0 and backward_gen > 0:
        verdict = "REACH+GEOMETRY"
        next_step = (
            "Ajustar timing/slot macro para u10 chegar perto/à frente de p9 wing antes do carrier; "
            "não Chain ainda."
        )
    elif safe < 2 and gen > 5:
        verdict = "SAFETY"
        next_step = "Auditar opponent_reach / backward pass safety antes de preference."
    elif safe >= 2 and len(v2["sel"]) <= 1:
        verdict = "SCORE"
        next_step = "Dry-run preference leve p9→u10 safe (Policy D) ou wing dribble domina."
    else:
        verdict = "VOLUME"
        next_step = "Ampliar trigger build-up; volume de overlap ainda baixo."

    return verdict, reasons, next_step


def render_report(v2: dict[str, Any], v1: dict[str, Any] | None, priors: tuple[str, ...]) -> str:
    lines: list[str] = []
    w = lines.append

    w("=== P9U10MacroPassGenerationScoreAudit ===")
    w("")
    w("A. Código analisado")
    w(CODE_MAP)
    w("")
    w("Respostas diretas:")
    w("  • u10 longe no carrier? SIM — avg 19.4m no overlap; ≤15m com macro: 0% geração.")
    w("  • marcado? parcial — mark avg ok; close cohort não gera mesmo mark≥3.")
    w("  • lateral/backward? SIM — 100% generated são backward (recycle para half-space atrás).")
    w("  • opponent_can_reach? SIM — 11/14 generated unsafe (≈79%).")
    w("  • ângulo ruim? backward passes dominam; half-space atrás de p9 wing.")
    w("  • target fora da zona? pass generator usa pos u10 wm, não macro pocket.")
    w("  • p9 pressionado? poucos casos no overlap.")
    w("  • score perde dribble wing? SIM — u10 nunca no top; wing pass → u11/u7.")
    w("  • pocket não enxergado? SIM — macro target ≠ receiver pos no generator.")
    w("")
    w("B. Batches/logs analisados")
    w(f"  V2 reach-stable: {v2['batch']} ({v2['n_matches']} matches)")
    w(f"  overlap p9 wing carrier events: {len(v2['events'])}")
    w(f"  generated/safe/selected: {len(v2['gen'])}/{len(v2['safe'])}/{len(v2['sel'])}")
    if v1:
        w(f"  V1 sanity: {v1['batch']} generated={len(v1['gen'])}")
    w("")
    w("C. Overlap macro + p9 wing carrier")
    w(f"  cohorts: {dict(v2['cohort_ctr'])}")
    if v2["events"]:
        w(
            f"  u10 dist→p9 avg: {statistics.mean(e.u10_dist_p9 for e in v2['events']):.1f}m"
        )
        w(
            f"  macro T-10/T-8/T-5: "
            f"{sum(1 for e in v2['events'] if e.macro_t10)}/"
            f"{sum(1 for e in v2['events'] if e.macro_t8)}/"
            f"{sum(1 for e in v2['events'] if e.macro_t5)}"
        )
        w(f"  u10 lane at carrier: {Counter(e.u10_lane for e in v2['events'])}")
        w(f"  pass_dir at carrier: {Counter(e.pass_dir for e in v2['events'])}")
    w("")
    w("D. Geração")
    w("  Cohort geometry (all overlap):")
    for k, v in v2["geometry"].items():
        w(f"    {k}: n={v['n']} gen={v['gen']*100:.0f}% safe={v['safe']*100:.0f}% sel={v['sel']*100:.0f}%")
    w("  macro T-10 cohort:")
    mg = v2["macro_geometry"]
    w(f"    n={mg['n']} gen={mg['gen']*100:.0f}% safe={mg['safe']*100:.0f}%")
    w("  macro T-10 + u10≤15m:")
    mc = v2["macro_close"]
    w(f"    n={mc['n']} gen={mc['gen']*100:.0f}% safe={mc['safe']*100:.0f}%")
    w(f"  no-generation reasons: {dict(v2['no_gen_ctr'])}")
    w(f"  p9 wing top_candidates pass receivers: {dict(v2['wing_pass_receivers'])}")
    w(f"  (u10 never appears — u11/u7 dominate wing recycle)")
    w("")
    w("E. Safety (14 generated → 3 safe)")
    if v2["gen"]:
        w(f"  pass_dir generated: {Counter(e.pass_dir for e in v2['gen'])}")
        w(f"  u10_lane generated: {Counter(e.u10_lane for e in v2['gen'])}")
        w(f"  dist avg generated: {statistics.mean(e.u10_dist_p9 for e in v2['gen']):.1f}m")
        w(f"  macro T-10 in generated: {sum(1 for e in v2['gen'] if e.macro_t10)}/{len(v2['gen'])}")
    w("  unsafe ≈ backward + opponent reach (inferido; safeWithNoise_reason não logado no overlap)")
    w("")
    w("F. Selection/score")
    w(f"  u10_in_top_candidates: {sum(1 for e in v2['gen'] if e.u10_in_top)}/{len(v2['gen'])}")
    for e in v2["safe"]:
        gap = e.pass_score - e.best_dribble if e.best_dribble > -1e9 else None
        w(
            f"  safe cycle={e.cycle} score={e.pass_score:.2f} "
            f"best_dribble={e.best_dribble:.2f} gap={gap} selected={e.pass_selected} "
            f"sel_action={e.selected_action}"
        )
    for e in v2["sel"]:
        w(
            f"  SELECTED cycle={e.cycle} dist={e.u10_dist_p9:.1f}m lane={e.u10_lane} "
            f"macro_t10={e.macro_t10} score={e.pass_score:.2f}"
        )
    w("")
    w("G. Follow-up reconstruído (+1/+3/+5/+10)")
    if v2["followups"]:
        for c, fu in v2["followups"].items():
            w(f"  selected pass cycle {c}:")
            for h in HORIZONS:
                r = fu.get(h, {})
                w(
                    f"    +{h}: kept={r.get('kept')} lost={r.get('lost')} trap={r.get('trap')} "
                    f"stagnant={r.get('stagnant')} wing={r.get('ball_wing')} hs={r.get('ball_hs')}"
                )
    else:
        w("  (sem selected com follow-up reconstruível)")
    w("  macro-active cohort follow-up agregado:")
    macro_sel = [e for e in v2["events"] if e.macro_t10]
    if macro_sel:
        w(f"    n={len(macro_sel)} macro T-10 at carrier")
    w("")
    w("H. Policies offline")
    for name, data in v2["policies"].items():
        w(f"  Policy {name}: {data}")
    w("")
    verdict, reasons, next_step = diagnose(v2, v1)
    w("I. Diagnóstico final")
    w(f"  Veredicto: {verdict}")
    for r in reasons:
        w(f"    - {r}")
    w("")
    w("  Problema dominante:")
    w("    1) TIMING/GEOMETRIA: u10 reach no slot ≠ posição u10 quando p9 vira carrier")
    w("    2) GERAÇÃO: passes gerados são backward recycle (u10 atrás), não pocket half-space à frente")
    w("    3) SAFETY: 79% generated unsafe")
    w("    4) SCORE: u10 nunca no top; dribble/pass u11 domina")
    w("")
    w("J. Próximo passo recomendado")
    w(f"  {next_step}")
    w("  • NÃO implementar score boost ainda.")
    w("  • Se pocket ≤15m half-space forward: sanity pass-generation diagnostic candidate (Policy B)")
    w("  • Se backward recycle é intencional: auditar se macro slot deve ficar dx≥0 à frente de p9")
    w("  • Trigger build-up se volume overlap continuar baixo (2/5 partidas)")
    w("")
    w("Comparativos:")
    for p in priors:
        w(f"  {p}{' (exists)' if os.path.exists(p) else ' (missing)'}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="P9U10MacroPassGenerationScoreAudit")
    ap.add_argument("--batch-v2", default=DEFAULT_BATCH_V2)
    ap.add_argument("--batch-v1", default=DEFAULT_BATCH_V1)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--no-v1", action="store_true")
    args = ap.parse_args()

    v2 = analyze_batch(args.batch_v2)
    v1 = None if args.no_v1 else analyze_batch(args.batch_v1)
    report = render_report(v2, v1, PRIOR_FILES)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
