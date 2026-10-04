#!/usr/bin/env python3
"""
P9U10WingEscapePreferenceDryRun — offline simulation of local p9→u10 escape preference.

Does NOT change runtime behavior. Replays logged candidates/scores only.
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
from typing import Any, Callable

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_to_u10_safe_but_not_selected as sba  # noqa: E402

DEFAULT_PRIMARY = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_escape_score_sanity_20260627_095558"
)
DEFAULT_SECONDARY = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_slot_escape_sanity_20260627_091600"
    "/arm_a_aligned_dx0_in8"
)

FOLLOWUP_H = (1, 3, 5, 10)
MARK_OK = 5.0
GAP_LARGE = 7.0


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def vec_xy(v: Any) -> tuple[float, float] | None:
    return sba.vec_xy(v)


@dataclass
class DryRunEvent:
    batch: str
    match: str
    cycle: int
    source: str

    pass_score: float
    selected_score: float
    score_gap: float
    ball_x_gap: float

    pass_rank: int | None
    pass_safe: bool
    pass_selected: bool
    added_to_chain: bool

    u10_lane: str
    pass_target_lane: str
    selected_action_type: str
    selected_target_lane: str
    selected_keeps_wing: bool
    selected_wing_dribble: bool
    selected_moves_center_hs: bool

    u10_mark_dist: float
    target_mark_dist: float
    intercept_margin: int
    receiver_marked: bool
    opponent_intercept: bool
    congestion: bool

    presupport_active: bool
    isolation_context: bool
    p9_dist_to_goal: float

    abs_y_delta: float
    ball_x_delta: float

    eligible: bool = False
    eligibility_notes: list[str] = field(default_factory=list)
    followup_selected: dict[int, dict] = field(default_factory=dict)

    def flip_bonus(self, bonus: float) -> bool:
        if self.pass_selected:
            return False
        return self.pass_score + bonus > self.selected_score + 1e-9

    def risk_score(self) -> float:
        s = 0.0
        if self.u10_mark_dist >= 0 and self.u10_mark_dist < MARK_OK:
            s += 2.0
        if self.target_mark_dist >= 0 and self.target_mark_dist < MARK_OK:
            s += 2.0
        if self.receiver_marked:
            s += 3.0
        if self.opponent_intercept:
            s += 3.0
        if self.congestion:
            s += 1.0
        if not self.pass_safe:
            s += 10.0
        if self.score_gap > GAP_LARGE:
            s += 1.0
        return s


def load_jsonl(path: str) -> list[dict]:
    return sba.load_jsonl(path)


def load_match_bundle(match_dir: str) -> dict[str, Any]:
    match = os.path.basename(match_dir)
    dec = load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
    support = load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))
    prog = load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl"))

    by_type_dec: dict[tuple[int, str], dict] = {}
    for r in dec:
        by_type_dec[(int(r.get("cycle", -1)), r.get("type", ""))] = r

    score_audits = [r for r in dec if r.get("type") == "p9_to_u10_escape_chain_score_audit"]
    rescore = [r for r in dec if r.get("type") == "wing_support_pass_rescore_dryrun"]
    wing_drib = [r for r in dec if r.get("type") == "wing_dribble_vs_support_pass_score"]
    chain = [r for r in dec if r.get("type") == "chain_action_candidates"]
    target_audit = [r for r in dec if r.get("type") == "wing_support_pass_target_audit"]
    followups = [r for r in support if r.get("type") == "p9_presupport_u10_chain_followup"]
    support_snaps = [
        r for r in support if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9
    ]

    return {
        "match": match,
        "match_dir": match_dir,
        "score_audits": score_audits,
        "rescore": {int(r["cycle"]): r for r in rescore},
        "wing_drib": {int(r["cycle"]): r for r in wing_drib},
        "chain": {int(r["cycle"]): r for r in chain},
        "target_audit": {int(r["cycle"]): r for r in target_audit},
        "followup_by_cycle": {int(r["cycle"]): r for r in followups},
        "support_by_cycle": sba.index_by_cycle(support_snaps),
        "idx": sba.load_match_index(match_dir),
    }


def u10_from_target_audit(audit: dict | None) -> dict | None:
    if not audit:
        return None
    for recv in audit.get("receivers") or []:
        if int(recv.get("receiver_unum") or 0) == 10:
            return recv
    return None


def isolation_context(snap: dict | None, presupport: bool) -> bool:
    if presupport:
        return True
    if not snap:
        return False
    safe_fwd = int(snap.get("num_safe_forward_pass_options") or 0)
    central = int(snap.get("num_teammates_ahead_central_half_space") or 0)
    nearby = int(snap.get("num_teammates_nearby") or snap.get("nearby_support_count") or 0)
    if safe_fwd <= 1 and central <= 1:
        return True
    if nearby <= 1:
        return True
    return False


def selected_bucket(ev: DryRunEvent) -> str:
    if ev.selected_wing_dribble or (
        ev.selected_action_type == "dribble" and ev.selected_target_lane == "wing"
    ):
        return "wing_dribble"
    if ev.selected_action_type == "pass":
        if ev.selected_target_lane in ("center", "half_space"):
            return "pass_central"
        if ev.selected_target_lane == "wing":
            return "pass_lateral"
        return "pass_other"
    if ev.selected_action_type == "hold":
        return "hold"
    if ev.selected_action_type in ("shoot", "strict_shoot", "smart_shoot"):
        return "shoot"
    return "other"


def better_inside_pass(chain: dict | None, pass_score: float, margin: float = 2.0) -> bool:
    if not chain:
        return False
    for c in chain.get("top_candidates") or []:
        if c.get("action_type") != "pass":
            continue
        ru = int(c.get("receiver_unum") or 0)
        if ru == 10:
            continue
        lane = c.get("candidate_lane") or c.get("receiver_lane") or ""
        if lane not in ("center", "half_space"):
            continue
        if float(c.get("evaluation") or -1e10) > pass_score + margin:
            return True
    return False


def build_event_from_audit(batch: str, match: str, r: dict, bundle: dict) -> DryRunEvent:
    p10 = r.get("p9_to_u10") or {}
    sel = r.get("selected") or {}
    sc = r.get("score_component_gap") or {}
    cyc = int(r["cycle"])
    ta = bundle["target_audit"].get(cyc)
    u10a = u10_from_target_audit(ta)
    bg = (u10a or {}).get("best_generated_pass") or {}
    snap = bundle["support_by_cycle"].get(cyc) or bundle["support_by_cycle"].get(cyc - 1)

    u10_mark = float(r.get("u10_mark_dist") or bg.get("receiver_mark_dist") or -1)
    if u10_mark < 0 and u10a:
        u10_mark = float(u10a.get("receiver_mark_dist") or -1)

    intercept = int(
        bg.get("normalized_intercept_margin")
        or bg.get("safety_margin")
        or p10.get("normalized_intercept_margin")
        or 0
    )

    ev = DryRunEvent(
        batch=batch,
        match=match,
        cycle=cyc,
        source="score_audit",
        pass_score=float(p10.get("score_total") or 0),
        selected_score=float(sel.get("score_total") or r.get("score_gap", 0) + float(p10.get("score_total") or 0)),
        score_gap=float(r.get("score_gap") or 0),
        ball_x_gap=float(sc.get("ball_x_term") or 0),
        pass_rank=int(p10["rank"]) if p10.get("rank") is not None else None,
        pass_safe=bool(r.get("pass_safe")),
        pass_selected=bool(r.get("pass_selected")),
        added_to_chain=bool(p10.get("added_to_chain")),
        u10_lane=str(r.get("u10_lane") or ""),
        pass_target_lane=str(p10.get("target_lane") or ""),
        selected_action_type=str(r.get("selected_action_type") or sel.get("action_type") or ""),
        selected_target_lane=str(sel.get("target_lane") or ""),
        selected_keeps_wing=bool(r.get("selected_keeps_ball_in_wing")),
        selected_wing_dribble=bool(r.get("selected_wing_dribble")),
        selected_moves_center_hs=bool(r.get("selected_moves_to_center_or_half_space")),
        u10_mark_dist=u10_mark,
        target_mark_dist=float(p10.get("nearest_opp_to_target") or -1),
        intercept_margin=intercept,
        receiver_marked=u10_mark >= 0 and u10_mark < MARK_OK,
        opponent_intercept=intercept < 1 and not bool(p10.get("safe_with_noise", True)),
        congestion=str(bg.get("rejection_reason") or "") == "target_congested",
        presupport_active=bool(r.get("presupport_active")),
        isolation_context=isolation_context(snap, bool(r.get("presupport_active"))),
        p9_dist_to_goal=float(r.get("p9_dist_to_goal") or 0),
        abs_y_delta=float(p10.get("abs_y_delta") or 0),
        ball_x_delta=float(p10.get("ball_x_delta") or 0),
    )
    if ev.target_mark_dist < 0:
        ev.target_mark_dist = float(bg.get("nearest_opponent_to_target") or -1)

    for h in FOLLOWUP_H:
        ev.followup_selected[h] = sba.followup_state(bundle["idx"], cyc, h)
    return ev


def build_event_from_rescore(batch: str, match: str, r: dict, bundle: dict) -> DryRunEvent | None:
    bp = r.get("best_rescore_pass") or {}
    if int(bp.get("receiver_unum") or 0) != 10:
        return None
    if not bp.get("safe_with_noise"):
        return None
    cyc = int(r["cycle"])
    wd = bundle["wing_drib"].get(cyc)
    ta = bundle["target_audit"].get(cyc)
    u10a = u10_from_target_audit(ta)
    chain = bundle["chain"].get(cyc)
    snap = bundle["support_by_cycle"].get(cyc) or bundle["support_by_cycle"].get(cyc - 1)

    pass_score = float(bp.get("score") or 0)
    sel_score = float(r.get("selected_score") or 0)
    gap = float(r.get("score_gap_before_bonus") or (sel_score - pass_score))

    sc = (wd or {}).get("score_component_gap") or {}
    ball_x_gap = float(sc.get("ball_x") or sc.get("ball_x_term") or 0)

    sel_action = str(r.get("selected_action") or "")
    sel_lane = str(bp.get("target_lane") or "")
    sel_tgt = vec_xy(r.get("selected_target"))
    if chain:
        sel_lane = str(chain.get("selected_lane") or sel_lane)
    keeps_wing = sel_lane == "wing" or (
        sel_action == "dribble" and sel_tgt and lane_from_y(sel_tgt[1]) == "wing"
    )

    u10_mark = float(bp.get("receiver_mark_dist") or (u10a or {}).get("receiver_mark_dist") or -1)
    intercept = int(bp.get("normalized_intercept_margin") or 0)

    p9_pos = vec_xy((chain or {}).get("self_pos"))
    p9_dist = float(r.get("dist_to_goal") or 0)
    if p9_dist <= 0 and p9_pos:
        p9_dist = 52.5 - p9_pos[0]

    fu = bundle["followup_by_cycle"].get(cyc, {})
    presupport = bool(fu.get("handoff_extended")) or fu.get("type") == "p9_presupport_u10_chain_followup"

    ev = DryRunEvent(
        batch=batch,
        match=match,
        cycle=cyc,
        source="rescore_synth",
        pass_score=pass_score,
        selected_score=sel_score,
        score_gap=gap,
        ball_x_gap=ball_x_gap,
        pass_rank=None,
        pass_safe=True,
        pass_selected=gap <= 0 and sel_action == "pass",
        added_to_chain=bool(bp.get("found_in_generated_courses", True)),
        u10_lane=str((u10a or {}).get("receiver_lane") or bp.get("target_lane") or ""),
        pass_target_lane=str(bp.get("target_lane") or ""),
        selected_action_type=sel_action,
        selected_target_lane=sel_lane,
        selected_keeps_wing=keeps_wing,
        selected_wing_dribble=sel_action == "dribble" and keeps_wing,
        selected_moves_center_hs=sel_lane in ("center", "half_space"),
        u10_mark_dist=u10_mark,
        target_mark_dist=float(bp.get("nearest_opponent_to_target") or -1),
        intercept_margin=intercept,
        receiver_marked=u10_mark >= 0 and u10_mark < MARK_OK,
        opponent_intercept=intercept < 1,
        congestion=False,
        presupport_active=presupport,
        isolation_context=isolation_context(snap, presupport),
        p9_dist_to_goal=p9_dist,
        abs_y_delta=float(bp.get("expected_delta_abs_y") or 0),
        ball_x_delta=float(bp.get("target_x_gain") or 0),
    )
    for h in FOLLOWUP_H:
        ev.followup_selected[h] = sba.followup_state(bundle["idx"], cyc, h)
    return ev


def apply_eligibility(ev: DryRunEvent, bundle: dict) -> None:
    notes: list[str] = []
    ok = True

    if not ev.pass_safe:
        ok = False
        notes.append("pass_not_safe")
    if not (35.0 < ev.p9_dist_to_goal <= 60.0):
        ok = False
        notes.append("p9_not_wing_35_60")
    if not ev.isolation_context and not ev.presupport_active:
        ok = False
        notes.append("no_isolation_or_presupport")
    if ev.u10_lane not in ("center", "half_space", "") and ev.pass_target_lane not in ("center", "half_space"):
        ok = False
        notes.append("u10_not_central")
    if ev.pass_target_lane not in ("center", "half_space"):
        ok = False
        notes.append("target_not_escape")
    if ev.abs_y_delta <= 0 and ev.pass_target_lane in ("center", "half_space"):
        # still allow if target lane is escape even with small delta
        if ev.abs_y_delta < 1.0:
            notes.append("weak_abs_y_delta")
    if ev.selected_action_type in ("shoot", "strict_shoot", "smart_shoot"):
        ok = False
        notes.append("shoot_selected")
    if not (ev.selected_keeps_wing or ev.selected_wing_dribble):
        if not ev.selected_moves_center_hs:
            # allow pass lateral wing
            if ev.selected_target_lane != "wing" and ev.selected_action_type != "dribble":
                pass
            elif ev.selected_target_lane == "wing" or ev.selected_wing_dribble:
                pass
            else:
                ok = False
                notes.append("selected_not_wing_trap")
        else:
            ok = False
            notes.append("selected_already_escapes")
    if ev.receiver_marked or ev.opponent_intercept:
        ok = False
        notes.append("unsafe_strict")
    chain = bundle["chain"].get(ev.cycle)
    if better_inside_pass(chain, ev.pass_score):
        ok = False
        notes.append("better_inside_pass")

    ev.eligible = ok
    ev.eligibility_notes = notes


def load_events(batch_label: str, root: str) -> list[DryRunEvent]:
    events: list[DryRunEvent] = []
    seen: set[tuple[str, int]] = set()

    for match_dir in sorted(glob.glob(os.path.join(root, "match_*"))):
        bundle = load_match_bundle(match_dir)
        match = bundle["match"]

        for r in bundle["score_audits"]:
            cyc = int(r["cycle"])
            key = (match, cyc)
            if key in seen:
                continue
            seen.add(key)
            ev = build_event_from_audit(batch_label, match, r, bundle)
            apply_eligibility(ev, bundle)
            events.append(ev)

        for cyc, r in bundle["rescore"].items():
            key = (match, cyc)
            if key in seen:
                continue
            ev = build_event_from_rescore(batch_label, match, r, bundle)
            if not ev:
                continue
            if not (35.0 < ev.p9_dist_to_goal <= 60.0):
                continue
            seen.add(key)
            apply_eligibility(ev, bundle)
            events.append(ev)

    return events


@dataclass
class PolicyResult:
    name: str
    param: str
    eligible: int
    flips: int
    flip_vs_dribble: int
    flip_vs_pass_other: int
    gap_mean: float
    flip_wing_followup: int
    flip_stagnant_trap: int
    flip_gap_large: int
    flip_risky: int
    flip_details: list[dict] = field(default_factory=list)


def eval_flips(
    events: list[DryRunEvent],
    name: str,
    param: str,
    bonus_fn: Callable[[DryRunEvent], float | None],
    extra_filter: Callable[[DryRunEvent], bool] | None = None,
) -> PolicyResult:
    pool = [e for e in events if e.eligible and not e.pass_selected]
    flips: list[DryRunEvent] = []
    for ev in pool:
        if extra_filter and not extra_filter(ev):
            continue
        bonus = bonus_fn(ev)
        if bonus is None:
            continue
        if ev.flip_bonus(bonus):
            flips.append(ev)

    gaps = [f.score_gap for f in flips]
    res = PolicyResult(
        name=name,
        param=param,
        eligible=len(pool),
        flips=len(flips),
        flip_vs_dribble=sum(1 for f in flips if selected_bucket(f) == "wing_dribble"),
        flip_vs_pass_other=sum(
            1 for f in flips if selected_bucket(f) in ("pass_lateral", "pass_other", "pass_central")
        ),
        gap_mean=statistics.mean(gaps) if gaps else 0.0,
        flip_wing_followup=sum(
            1 for f in flips if f.followup_selected.get(3, {}).get("ball_in_wing")
        ),
        flip_stagnant_trap=sum(
            1
            for f in flips
            if f.followup_selected.get(3, {}).get("stagnant")
            or f.followup_selected.get(5, {}).get("stagnant")
            or f.followup_selected.get(3, {}).get("trap")
            or f.followup_selected.get(5, {}).get("trap")
        ),
        flip_gap_large=sum(1 for f in flips if f.score_gap > GAP_LARGE),
        flip_risky=sum(1 for f in flips if f.risk_score() >= 2.0),
    )
    res.flip_details = [
        {
            "batch": f.batch,
            "match": f.match,
            "cycle": f.cycle,
            "gap": f.score_gap,
            "ball_x_gap": f.ball_x_gap,
            "rank": f.pass_rank,
            "selected": f.selected_action_type,
            "risk": f.risk_score(),
        }
        for f in flips
    ]
    return res


def print_policy_block(title: str, results: list[PolicyResult]) -> None:
    print(f"\n{title}")
    for r in results:
        print(
            f"  [{r.param}] eligible={r.eligible} flips={r.flips} "
            f"vs_dribble={r.flip_vs_dribble} vs_pass={r.flip_vs_pass_other} "
            f"gap_mean={r.gap_mean:.2f} wing_fu+3={r.flip_wing_followup} "
            f"stag/trap={r.flip_stagnant_trap} gap>{GAP_LARGE}={r.flip_gap_large} risky={r.flip_risky}"
        )


def print_report(primary: str, secondary: str, events: list[DryRunEvent]) -> None:
    print("=== P9U10WingEscapePreferenceDryRun ===")
    print("(Simulação offline — NÃO altera comportamento real)\n")

    print("A. Lotes analisados")
    print(f"  primary 9×120s: {primary}")
    print(f"  secondary 3×120s: {secondary}")
    by_batch = Counter(e.batch for e in events)
    by_source = Counter(e.source for e in events)
    print(f"  eventos brutos: {len(events)} ({dict(by_batch)}) sources={dict(by_source)}")
    print()

    eligible = [e for e in events if e.eligible]
    print("B. Eventos elegíveis")
    print(f"  total elegíveis: {len(eligible)} / {len(events)}")
    ineligible_ctr = Counter()
    for e in events:
        if not e.eligible:
            for n in e.eligibility_notes:
                ineligible_ctr[n] += 1
    if ineligible_ctr:
        print(f"  filtros rejeitados: {dict(ineligible_ctr.most_common())}")
    print()

    buckets = Counter(selected_bucket(e) for e in eligible)
    print("C. Distribuição selected atual (elegíveis)")
    for k in ("wing_dribble", "pass_lateral", "pass_central", "hold", "shoot", "other"):
        if buckets.get(k):
            print(f"  {k}: {buckets[k]} ({pct(buckets[k], len(eligible))})")
    print()

    gaps = [e.score_gap for e in eligible if not e.pass_selected]
    bx = [e.ball_x_gap for e in eligible if not e.pass_selected]
    print("D. Distribuição score_gap e ball_x_gap (elegíveis, not already u10 selected)")
    if gaps:
        print(
            f"  score_gap: n={len(gaps)} med={statistics.median(gaps):.2f} "
            f"mean={statistics.mean(gaps):.2f} min={min(gaps):.2f} max={max(gaps):.2f}"
        )
        for lo, hi in [(0, 2), (2, 5), (5, 7), (7, 99)]:
            c = sum(1 for g in gaps if lo <= g < hi)
            print(f"    [{lo},{hi}): {c}")
    if bx:
        print(
            f"  ball_x_gap: n={len(bx)} med={statistics.median(bx):.2f} "
            f"mean={statistics.mean(bx):.2f} min={min(bx):.2f} max={max(bx):.2f}"
        )
    print()

    pool = [e for e in eligible if not e.pass_selected]

    # Policy A
    res_a = [
        eval_flips(events, "A_fixed", f"+{b}", lambda _e, b=b: float(b))
        for b in (2, 3, 4, 5, 6, 7)
    ]
    print_policy_block("E. Política A — fixed local bonus", res_a)

    # Policy B
    res_b = [
        eval_flips(
            events,
            "B_ball_x_cap",
            f"cap={cap}",
            lambda e, cap=cap: min(float(cap), max(0.0, e.ball_x_gap)),
        )
        for cap in (3, 4, 5, 6, 7)
    ]
    print_policy_block("F. Política B — ball_x compensation capped", res_b)

    # Policy C
    def bonus_c(ev: DryRunEvent) -> float | None:
        if ev.selected_moves_center_hs:
            return 0.0
        if ev.selected_keeps_wing or ev.selected_wing_dribble:
            stag = any(
                ev.followup_selected.get(h, {}).get("stagnant")
                or ev.followup_selected.get(h, {}).get("trap")
                for h in (3, 5)
            )
            return 5.0 if stag else 3.0
        return None

    res_c = [eval_flips(events, "C_wing_escape", "contextual", bonus_c)]
    print_policy_block("G. Política C — wing escape bonus", res_c)

    # Policy D
    def filt_d(ev: DryRunEvent) -> bool:
        return (
            ev.score_gap <= 5.0
            and ev.u10_mark_dist >= MARK_OK
            and ev.pass_target_lane in ("center", "half_space")
            and (ev.selected_wing_dribble or selected_bucket(ev) == "wing_dribble")
            and not ev.opponent_intercept
            and not ev.receiver_marked
        )

    res_d = [
        eval_flips(
            events,
            "D_conservative",
            "gap<=5+filters+5bonus",
            lambda _e: 5.0,
            filt_d,
        )
    ]
    print_policy_block("H. Política D — conservative flip only", res_d)

    # Policy E
    res_e = []
    for rank_lim in (50, 100, 150, 99999):
        label = "no_limit" if rank_lim > 1000 else f"rank<={rank_lim}"

        def filt_e(ev: DryRunEvent, lim=rank_lim) -> bool:
            if not ev.added_to_chain or not ev.pass_safe:
                return False
            if ev.pass_rank is None:
                return lim >= 99999
            return ev.pass_rank <= lim

        res_e.append(
            eval_flips(events, "E_rank_aware", f"{label}+5", lambda _e: 5.0, filt_e)
        )
    print_policy_block("I. Política E — rank-aware (+5 bonus)", res_e)

    # Top flips safest/riskiest using policy B cap=5 and A +5
    ref = eval_flips(events, "ref", "+5", lambda _e: 5.0)
    ref_flips = { (d["match"], d["cycle"]): d for d in ref.flip_details }
    flip_events = [
        e for e in pool if (e.match, e.cycle) in ref_flips or e.flip_bonus(5.0)
    ]
    flip_events = list({(e.match, e.cycle): e for e in flip_events if e.flip_bonus(5.0)}.values())

    print("\nJ. Top 20 flips mais seguros (+5 simulado)")
    safe_sorted = sorted(flip_events, key=lambda e: (e.risk_score(), e.score_gap))
    for e in safe_sorted[:20]:
        print(
            f"  {e.match} c={e.cycle} gap={e.score_gap:.2f} bx={e.ball_x_gap:.2f} "
            f"rank={e.pass_rank} mark={e.u10_mark_dist:.1f} sel={e.selected_action_type}"
        )

    print("\nK. Top 20 flips mais arriscados (+5 simulado)")
    risky_sorted = sorted(flip_events, key=lambda e: (-e.risk_score(), -e.score_gap))
    for e in risky_sorted[:20]:
        print(
            f"  {e.match} c={e.cycle} gap={e.score_gap:.2f} bx={e.ball_x_gap:.2f} "
            f"rank={e.pass_rank} mark={e.u10_mark_dist:.1f} risk={e.risk_score():.1f} "
            f"sel={e.selected_action_type}"
        )

    print("\nL. Diagnóstico")
    a3 = next(r for r in res_a if r.param == "+3")
    a5 = next(r for r in res_a if r.param == "+5")
    b5 = next(r for r in res_b if r.param == "cap=5")
    if a3.flips <= 1:
        print("  → +3 fixo insuficiente na amostra elegível.")
    elif a3.flips < a5.flips:
        print(f"  → +3 vira {a3.flips} flips; +5 vira {a5.flips} — gap mediano ~5 precisa mais.")
    if b5.flips >= a5.flips:
        print("  → compensar ball_x capped ≈ ou melhor que bônus fixo (alinha com causa raiz).")
    else:
        print("  → ball_x capped sozinho não basta; gap chain inclui spend/danger além de ball_x.")
    if res_d[0].flip_risky == 0 and res_d[0].flips > 0:
        print("  → filtro conservador (D) evita flips arriscados no subset gap<=5.")
    elif res_d[0].flips == 0:
        print("  → filtro conservador muito restritivo — quase nenhum flip.")
    big_gap = sum(1 for e in pool if e.score_gap > 5)
    if big_gap > len(pool) // 2:
        print("  → maioria gap>5: preferência local pura não cobre sem cap alto ou ball_x comp.")
    if len(eligible) < 15:
        print(f"  → amostra elegível pequena ({len(eligible)}); cautela.")
    print()

    print("M. Próximo passo recomendado")
    best_a = max(res_a, key=lambda r: r.flips)
    best_b = max(res_b, key=lambda r: r.flips)
    if best_b.flips >= 2 and best_b.flip_risky <= best_b.flips // 2:
        print(
            f"  - Sanity comportamental pequeno com política B cap={best_b.param.split('=')[1]} "
            f"ou A {best_a.param} (dry-run offline favorável)."
        )
    elif best_a.flips >= 2:
        print(f"  - Testar sanity com bônus fixo {best_a.param} + filtro D combinado.")
    else:
        print("  - Coletar mais dados ou auditar evaluator global antes de qualquer bônus.")
    print("  - NÃO implementar comportamento neste passo.")
    print("  - A/B ainda não recomendado.")

    out_path = os.path.join(primary, "p9_u10_wing_escape_preference_dryrun_summary.json")
    payload = {
        "eligible": len(eligible),
        "policy_a": [r.__dict__ for r in res_a],
        "policy_b": [r.__dict__ for r in res_b],
        "policy_c": res_c[0].__dict__,
        "policy_d": res_d[0].__dict__,
        "policy_e": [r.__dict__ for r in res_e],
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, default=str)
        f.write("\n")
    print(f"\nSummary JSON: {out_path}")


def main() -> None:
    ap = argparse.ArgumentParser(description="P9U10WingEscapePreferenceDryRun")
    ap.add_argument("--primary", default=DEFAULT_PRIMARY)
    ap.add_argument("--secondary", default=DEFAULT_SECONDARY)
    args = ap.parse_args()

    events: list[DryRunEvent] = []
    if os.path.isdir(args.primary):
        events.extend(load_events("primary_9x120", args.primary))
    if os.path.isdir(args.secondary):
        events.extend(load_events("secondary_3x120", args.secondary))

    if not events:
        print("No events loaded.", file=sys.stderr)
        sys.exit(1)

    print_report(args.primary, args.secondary, events)


if __name__ == "__main__":
    main()
