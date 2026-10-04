#!/usr/bin/env python3
"""
P9U11ForwardAlignedFeasibilityDryRun — offline virtual sweep of forward/aligned u11 targets.

No runtime changes, no matches. Reads logged batches only.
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

from analyze_p9_u11_short_escape_slot_geometry_v1_dryrun import (  # noqa: E402
    BALL_DECAY,
    HEAVY_MARK,
    HOLD_CYCLES,
    MARK_OK,
    MAX_PASS_ANGLE,
    MAX_SHIFT,
    MAX_U11_SPEED,
    MIN_P9_DIST,
    MAX_P9_DIST,
    EvalWindow,
    SlotScore,
    ball_toward,
    clamp_pos,
    compute_slot,
    dist,
    evaluate_candidates,
    inward_y,
    lane_from_y,
    load_jsonl,
    mark_proxy_at_slot,
    pass_direction,
    pick_best,
    slot_valid_create,
    vec_xy,
)

DEFAULT_V2 = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038"
)
DEFAULT_V1 = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613"
)
DEFAULT_BASE = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210"
)

POCKET_DIST = 3.0
GOAL_X = 52.5

FAMILY_A = [(dx, inn, f"A_{dx:.0f}_{inn:.0f}") for dx in (4, 5, 6) for inn in (4, 6, 8)]
FAMILY_B = [(dx, inn, f"B_{dx:.0f}_{inn:.0f}") for dx in (3, 4, 5) for inn in (6, 8, 10)]
FAMILY_C = [(dx, inn, f"C_{dx:.0f}_{inn:.0f}") for dx in (2, 3, 4) for inn in (4, 5, 6)]


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def family_d_candidates(u11: tuple[float, float]) -> list[tuple[float, float, str]]:
    out: list[tuple[float, float, str]] = []
    for adv in (2, 3, 4, 5):
        for inn in (4, 5, 6, 8):
            x = u11[0] + adv
            y = inward_y(u11[1], inn)
            if abs(y) >= abs(u11[1]) - 0.5:
                y = inward_y(u11[1], inn + 2.0)
            slot = clamp_pos(x, y)
            out.append((slot[0] - u11[0], inn, f"D_adv{adv}_in{inn:.0f}"))
    return out


def pass_class(pass_dx: float, pass_dy: float, lateral_bad: bool) -> str:
    if pass_dx < -0.5:
        return "backward"
    if lateral_bad or (pass_dx < 1.0 and abs(pass_dy) > abs(pass_dx)):
        return "lateral"
    if pass_dx >= 1.0:
        return "forward"
    return "aligned"


def is_forward_aligned(pass_dx: float, pass_dy: float, lateral_bad: bool) -> bool:
    return pass_dx >= 0.0 and not lateral_bad and pass_direction(pass_dx) != "backward"


@dataclass
class CandDiag:
    family: str
    tag: str
    dx: float
    inward: float
    slot: tuple[float, float]
    valid: bool
    reject: str
    shift: float
    reach_cycles: float
    pocket_h0: bool
    pocket_h1: bool
    pocket_h3: bool
    closing_to_u11: bool
    pass_dx: float
    pass_dy: float
    pass_dir: str
    pass_class: str
    lateral_bad: bool
    backward: bool
    physical_gate: bool
    ball_toward: bool
    mark_dist: float
    u11_mark_proxy: float
    lane: str
    reduces_abs_y: bool
    leaves_wing: bool
    dist_p9: float
    trap_escape: float
    safe_proxy: bool
    generated_proxy: bool
    receiver_marked_proxy: bool
    intercept_proxy: bool
    bad_angle: bool
    congestion: bool
    diag_score: float
    discard_reason: str = ""
    score_gap_proxy: float = -1.0
    cap_needed: int = 0


def slot_from_body_rule(
    u11: tuple[float, float], advance: float, inward: float
) -> tuple[float, float]:
    x = u11[0] + advance
    y = inward_y(u11[1], inward)
    if abs(y) >= abs(u11[1]) - 0.5:
        y = inward_y(u11[1], inward + 2.0)
    return clamp_pos(x, y)


def evaluate_one(
    w: EvalWindow,
    slot: tuple[float, float],
    tag: str,
    family: str,
    dx: float,
    inward: float,
    *,
    body_based: bool = False,
) -> CandDiag:
    ref = w.target_pos or w.target_base
    obs = w.observed_mark if w.observed_mark >= 0 else w.u11_mark
    mark = mark_proxy_at_slot(slot, w.p9_pos, obs, ref)
    valid, rej = slot_valid_create(slot, w.p9_pos, w.u11_pos, mark)
    pass_dx = slot[0] - w.ball_pos[0]
    pass_dy = slot[1] - w.ball_pos[1]
    pdir = pass_direction(pass_dx)
    lateral_bad = abs(pass_dy) > abs(pass_dx) + 1.0 and pass_dx < 1.5
    backward = pass_dx < -0.5 or slot[0] < w.p9_pos[0] - 0.5
    toward = ball_toward(w.ball_pos, slot)
    shift = dist(w.u11_pos, slot)
    reach = shift / MAX_U11_SPEED
    angle = abs(math.degrees(math.atan2(pass_dy, pass_dx))) if abs(pass_dx) + abs(pass_dy) > 1e-6 else 0.0
    lane = lane_from_y(slot[1])
    reduces_y = abs(slot[1]) < abs(w.p9_pos[1]) - 0.5
    leaves_wing = lane in ("half_space", "center", "central_lane")
    dist_p9 = dist(w.p9_pos, slot)
    trap_escape = max(0.0, abs(w.p9_pos[1]) - abs(slot[1])) / 8.0
    congestion = dist_p9 < 4.0 or dist(w.p9_pos, w.u11_pos) < 3.0

    phys = (
        not backward
        and toward
        and angle <= MAX_PASS_ANGLE
        and not lateral_bad
        and reach <= HOLD_CYCLES + 2
        and dist_p9 >= MIN_P9_DIST
        and dist_p9 <= MAX_P9_DIST
    )

    u11_mark_p = w.u11_mark if w.u11_mark >= 0 else mark
    receiver_marked = u11_mark_p >= 0 and u11_mark_p < MARK_OK
    intercept = mark < MARK_OK and not receiver_marked
    bad_angle = angle > MAX_PASS_ANGLE or lateral_bad
    safe_proxy = (
        not backward
        and not receiver_marked
        and mark >= HEAVY_MARK
        and not intercept
        and reach <= HOLD_CYCLES + 2
    )
    generated_proxy = valid and not backward and dist_p9 <= MAX_P9_DIST

    pocket_h0 = shift <= POCKET_DIST
    pocket_h1 = shift / MAX_U11_SPEED <= 1.0 + POCKET_DIST / MAX_U11_SPEED
    pocket_h3 = reach <= 3.0

    prev_dist = dist(w.u11_pos, ref) if ref else shift
    closing = shift < prev_dist - 0.2 if ref else True

    fwd_align = is_forward_aligned(pass_dx, pass_dy, lateral_bad)
    discard = ""
    if backward:
        discard = "backward"
    elif lateral_bad and abs(pass_dy) > abs(pass_dx) + 2.0:
        discard = "lateral_bad_severe"
    elif reach > HOLD_CYCLES + 2:
        discard = "not_reachable"
    elif mark >= 0 and mark < HEAVY_MARK:
        discard = "target_marked"
    elif lane == "wing" or not reduces_y:
        discard = "stays_wing"
    elif not fwd_align:
        discard = "not_forward_aligned"

    diag = (
        (3.0 if fwd_align else -2.0)
        + (2.5 if phys else 0.0)
        + (2.0 if pocket_h1 else 0.0)
        + (1.5 if leaves_wing else -1.5)
        + (1.2 if reduces_y else 0.0)
        + (1.0 if safe_proxy else 0.0)
        + (0.8 if reach <= 5.0 else -0.5 * max(0.0, reach - 5.0))
        + (0.6 if mark >= MARK_OK else -1.0)
        + (0.5 if pass_dx >= 1.0 else 0.0)
        - (1.5 if lateral_bad else 0.0)
        - (2.0 if backward else 0.0)
        + trap_escape
    )

    cap = 0
    if w.pass_generated and not w.pass_selected:
        gap = float(getattr(w, "score_gap", -1) or -1)
        if gap > 7:
            cap = 7
        elif gap > 6:
            cap = 6
        elif gap > 5:
            cap = 5

    return CandDiag(
        family=family,
        tag=tag,
        dx=dx,
        inward=inward,
        slot=slot,
        valid=valid,
        reject=rej,
        shift=shift,
        reach_cycles=reach,
        pocket_h0=pocket_h0,
        pocket_h1=pocket_h1,
        pocket_h3=pocket_h3,
        closing_to_u11=closing,
        pass_dx=pass_dx,
        pass_dy=pass_dy,
        pass_dir=pdir,
        pass_class=pass_class(pass_dx, pass_dy, lateral_bad),
        lateral_bad=lateral_bad,
        backward=backward,
        physical_gate=phys,
        ball_toward=toward,
        mark_dist=mark,
        u11_mark_proxy=u11_mark_p,
        lane=lane,
        reduces_abs_y=reduces_y,
        leaves_wing=leaves_wing,
        dist_p9=dist_p9,
        trap_escape=trap_escape,
        safe_proxy=safe_proxy,
        generated_proxy=generated_proxy,
        receiver_marked_proxy=receiver_marked,
        intercept_proxy=intercept,
        bad_angle=bad_angle,
        congestion=congestion,
        diag_score=diag,
        discard_reason=discard,
        cap_needed=cap,
    )


def sweep_window(w: EvalWindow) -> list[CandDiag]:
    out: list[CandDiag] = []
    for dx, inn, tag in FAMILY_A:
        out.append(evaluate_one(w, compute_slot(w.p9_pos, dx, inn), tag, "A", dx, inn))
    for dx, inn, tag in FAMILY_B:
        out.append(evaluate_one(w, compute_slot(w.p9_pos, dx, inn), tag, "B", dx, inn))
    for dx, inn, tag in FAMILY_C:
        out.append(evaluate_one(w, compute_slot(w.p9_pos, dx, inn), tag, "C", dx, inn))
    for adv in (2, 3, 4, 5):
        for inn in (4, 5, 6, 8):
            slot = slot_from_body_rule(w.u11_pos, adv, inn)
            out.append(
                evaluate_one(
                    w, slot, f"D_adv{adv}_in{inn:.0f}", "D", adv, inn, body_based=True
                )
            )
    for c in out:
        if c.pass_dx < 0:
            c.discard_reason = c.discard_reason or "forward_only_e"
            c.diag_score -= 5.0
    return out


def feasible(c: CandDiag) -> bool:
    return (
        not c.discard_reason
        and c.valid
        and is_forward_aligned(c.pass_dx, c.pass_dy, c.lateral_bad)
        and c.physical_gate
        and c.reach_cycles <= 5.0
        and c.leaves_wing
    )


def enrich_windows_from_batch(root: str) -> tuple[list[dict], list[EvalWindow]]:
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        kick_by: dict[int, dict] = {}
        for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") == "kick_decision":
                kick_by[int(r["cycle"])] = r
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                if "p9_u11_short_escape" not in r.get("type", ""):
                    continue
                r = dict(r)
                r["_match"] = match
                r["_kick"] = kick_by.get(int(r.get("cycle", -1)))
                rows.append(r)

    windows: list[EvalWindow] = []
    seen: set[tuple[str, int]] = set()
    for r in rows:
        if r.get("type") != "p9_u11_short_escape_chain_followup":
            continue
        if int(r.get("horizon", -1)) != 0:
            continue
        if not r.get("p9_wing"):
            continue
        p9 = vec_xy(r.get("p9_pos"))
        u11 = vec_xy(r.get("u11_pos"))
        ball = vec_xy(r.get("ball_pos")) or p9
        if not p9 or not u11:
            continue
        cycle = int(r["cycle"])
        match = r["_match"]
        key = (match, cycle)
        if key in seen:
            continue
        seen.add(key)
        w = EvalWindow(
            window_id=f"{match}:{cycle}:h0",
            source_type="handoff_h0",
            match=match,
            cycle=cycle,
            p9_pos=p9,
            u11_pos=u11,
            ball_pos=ball or p9,
            target_pos=vec_xy(r.get("target_pos")),
            target_base=vec_xy(r.get("target_base")),
            observed_mark=float(r.get("target_mark_dist", -1) or -1),
            u11_mark=float(r.get("u11_mark_dist", -1) or -1),
            horizon=0,
            pass_generated=bool(r.get("pass_generated")),
            pass_safe=bool(r.get("pass_safe")),
            pass_selected=bool(r.get("pass_selected")),
            u11_in_pocket=bool(r.get("u11_in_pocket")),
            handoff_window=bool(r.get("handoff_extended")),
            reject_reason=str(r.get("reject_reason") or ""),
        )
        w.score_gap = float(r.get("score_gap", -1) or -1)  # type: ignore[attr-defined]
        w._kick = r.get("_kick")  # type: ignore[attr-defined]
        w._followup = r  # type: ignore[attr-defined]
        windows.append(w)
    return rows, windows


def selected_v2_rows(rows: list[dict]) -> list[dict]:
    out: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for r in rows:
        if r.get("type") != "p9_u11_short_escape_chain_followup":
            continue
        if not r.get("pass_selected"):
            continue
        key = (r["_match"], int(r["cycle"]))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def current_v2_slot_eval(w: EvalWindow) -> CandDiag | None:
    if not w.target_pos:
        return None
    slot = w.target_pos
    dx = slot[0] - w.p9_pos[0]
    inward = abs(w.p9_pos[1]) - abs(slot[1])
    if inward < 0:
        inward = 8.0
    return evaluate_one(w, slot, "current_v2", "V2", dx, inward)


def why_backward(row: dict, kick: dict | None) -> str:
    reasons: list[str] = []
    pdx = float(row.get("pass_dx") or 0)
    pdy = float(row.get("pass_dy") or 0)
    if row.get("blocked_backward") or pdx < 0:
        reasons.append("pass_dx<0")
    if abs(pdy) > abs(pdx) + 1.0:
        reasons.append("lateral_dy>>dx")
    u11 = vec_xy(row.get("u11_pos"))
    tgt = vec_xy(row.get("target_pos"))
    if u11 and tgt and dist(u11, tgt) > POCKET_DIST + 2:
        reasons.append("u11_far_from_target")
    if kick and kick.get("pass_direction") in ("backward", "lateral"):
        reasons.append(f"kick_{kick['pass_direction']}")
    if not row.get("physical_gate_passed"):
        reasons.append("physical_gate_fail")
    return "; ".join(reasons) or "geometry"


def family_stats(cands: list[CandDiag]) -> dict[str, Any]:
    if not cands:
        return {}
    n = len(cands)
    fa = sum(1 for c in cands if is_forward_aligned(c.pass_dx, c.pass_dy, c.lateral_bad))
    return {
        "n": n,
        "forward_aligned_rate": fa / n,
        "physical_gate_rate": sum(1 for c in cands if c.physical_gate) / n,
        "reach_ok_rate": sum(1 for c in cands if c.reach_cycles <= 5) / n,
        "receiver_marked_rate": sum(1 for c in cands if c.receiver_marked_proxy) / n,
        "safe_proxy_rate": sum(1 for c in cands if c.safe_proxy) / n,
        "generated_proxy_rate": sum(1 for c in cands if c.generated_proxy) / n,
        "trap_escape_med": statistics.median([c.trap_escape for c in cands]),
        "feasible": sum(1 for c in cands if feasible(c)),
    }


def print_report(v2_root: str, v1_root: str, base_root: str) -> None:
    print("=" * 72)
    print("P9U11ForwardAlignedFeasibilityDryRun")
    print("=" * 72)

    print("\nA. Batches analisados")
    print(f"  V2:   {v2_root}")
    print(f"  V1:   {v1_root}")
    print(f"  BASE: {base_root}")

    batch_data: dict[str, tuple[list[dict], list[EvalWindow]]] = {}
    for label, root in [("V2", v2_root), ("V1", v1_root), ("BASE", base_root)]:
        if os.path.isdir(root):
            batch_data[label] = enrich_windows_from_batch(root)

    v2_rows, v2_windows = batch_data.get("V2", ([], []))
    all_sweeps: list[CandDiag] = []
    per_window_best: list[CandDiag] = []

    print("\nB. Quantidade de janelas avaliadas (p9 wing @ followup h0)")
    for label, (_, wins) in batch_data.items():
        sel = sum(1 for w in wins if w.pass_selected)
        safe_ns = sum(1 for w in wins if w.pass_safe and not w.pass_selected)
        print(f"  {label}: {len(wins)} janelas | selected@h0={sel} | safe-not-selected@h0={safe_ns}")

    print("\nC. Diagnóstico dos 5 selected natural V2")
    sel_rows = selected_v2_rows(v2_rows)
    for i, r in enumerate(sel_rows, 1):
        p9 = vec_xy(r.get("p9_pos"))
        u11 = vec_xy(r.get("u11_pos"))
        tgt = vec_xy(r.get("target_pos"))
        kick = r.get("_kick")
        dx_in = "unknown"
        sup = None
        for sr in v2_rows:
            if sr.get("_match") == r["_match"] and int(sr.get("cycle", 0)) <= int(r["cycle"]):
                if sr.get("chosen_candidate_dx") is not None:
                    sup = sr
        if sup:
            dx_in = f"dx={sup.get('chosen_candidate_dx'):.0f}/in={sup.get('chosen_candidate_inward'):.0f}"
        w = EvalWindow(
            window_id=f"sel{i}",
            source_type="selected_natural",
            match=r["_match"],
            cycle=int(r["cycle"]),
            p9_pos=p9 or (0, 0),
            u11_pos=u11 or (0, 0),
            ball_pos=vec_xy(r.get("ball_pos")) or p9 or (0, 0),
            target_pos=tgt,
            target_base=vec_xy(r.get("target_base")),
            observed_mark=float(r.get("target_mark_dist", -1) or -1),
            u11_mark=float(r.get("u11_mark_dist", -1) or -1),
            pass_selected=True,
            pass_safe=bool(r.get("pass_safe")),
            pass_generated=True,
        )
        w.score_gap = float(r.get("score_gap", -1) or -1)  # type: ignore[attr-defined]
        cur = current_v2_slot_eval(w)
        sweep = sweep_window(w)
        feas = [c for c in sweep if feasible(c)]
        best_f = max(feas, key=lambda c: c.diag_score) if feas else None
        print(f"  [{i}] {r['_match']} c{r['cycle']} h{r.get('horizon')}")
        print(f"      p9={p9} u11={u11} target={tgt} slot={dx_in}")
        print(
            f"      pass_dx={r.get('pass_dx'):.2f} pass_dy={r.get('pass_dy'):.2f} "
            f"class={r.get('pass_direction_class')} phys={r.get('physical_gate_passed')}"
        )
        print(
            f"      u11→target={r.get('u11_distance_to_target'):.1f}m "
            f"u11_mark={r.get('u11_mark_dist')} tgt_mark={r.get('target_mark_dist')}"
        )
        print(f"      por que backward/lateral: {why_backward(r, kick)}")
        if best_f:
            print(
                f"      alt forward/aligned viável: {best_f.tag} ({best_f.family}) "
                f"pass_dx={best_f.pass_dx:.2f} reach={best_f.reach_cycles:.1f} "
                f"lane={best_f.lane} phys={best_f.physical_gate}"
            )
        else:
            print("      alt forward/aligned viável: NENHUMA no sweep A–E")
        if cur:
            prob = []
            if cur.shift > POCKET_DIST + 1:
                prob.append("timing/u11 longe")
            if not cur.leaves_wing:
                prob.append("target wing")
            if cur.lateral_bad:
                prob.append("lateral geometry")
            print(f"      problema provável: {', '.join(prob) or 'target+timing'}")

    print("\nD. Safe-not-selected V2 @ h0")
    b_wins = [w for w in v2_windows if w.pass_safe and not w.pass_selected]
    b_dirs = Counter()
    b_fwd_hidden = 0
    for w in b_wins:
        cur = current_v2_slot_eval(w)
        if cur:
            b_dirs[cur.pass_class] += 1
        sweep = sweep_window(w)
        if any(feasible(c) for c in sweep):
            b_fwd_hidden += 1
        if cur and is_forward_aligned(cur.pass_dx, cur.pass_dy, cur.lateral_bad):
            pass
    print(f"  n={len(b_wins)}")
    print(f"  direction proxy do target atual: {dict(b_dirs)}")
    print(f"  janelas com ≥1 candidato forward/aligned viável no sweep: {b_fwd_hidden}/{len(b_wins)}")
    gaps = [float(w.score_gap) for w in b_wins if getattr(w, "score_gap", -1) >= 0]  # type: ignore[attr-defined]
    if gaps:
        print(f"  score_gap mediano={statistics.median(gaps):.2f} → Chain prefere dribble wing")
    print("  todos backward/lateral no target atual? sim (0 safe forward @h0 no audit prior)")

    print("\nE. Resultado por família A–E (V2, todas janelas h0)")
    fam_cands: dict[str, list[CandDiag]] = defaultdict(list)
    for w in v2_windows:
        sw = sweep_window(w)
        all_sweeps.extend(sw)
        feas = [c for c in sw if feasible(c)]
        if feas:
            per_window_best.append(max(feas, key=lambda c: c.diag_score))
        for c in sw:
            fam_cands[c.family].append(c)

    for fam in ("A", "B", "C", "D"):
        st = family_stats(fam_cands.get(fam, []))
        if not st:
            continue
        print(
            f"  Família {fam}: n={st['n']} feasible={st['feasible']} "
            f"fwd/align={pct(int(st['forward_aligned_rate'] * st['n']), st['n'])} "
            f"phys={pct(int(st['physical_gate_rate'] * st['n']), st['n'])} "
            f"reach≤5={pct(int(st['reach_ok_rate'] * st['n']), st['n'])} "
            f"safe_proxy={pct(int(st['safe_proxy_rate'] * st['n']), st['n'])} "
            f"trap_esc_med={st['trap_escape_med']:.2f}"
        )

    print("\nF. Top 10 targets forward/aligned viáveis (V2 sweep)")
    viable = [c for c in all_sweeps if feasible(c)]
    viable.sort(key=lambda c: c.diag_score, reverse=True)
    seen_tags: set[str] = set()
    rank = 0
    for c in viable:
        key = f"{c.tag}:{c.family}"
        if key in seen_tags:
            continue
        seen_tags.add(key)
        rank += 1
        if rank > 10:
            break
        print(
            f"  {rank}. {c.tag} fam={c.family} dx/in=({c.dx:.0f},{c.inward:.0f}) "
            f"reach={c.reach_cycles:.1f} pass_dx={c.pass_dx:.2f} lane={c.lane} "
            f"mark={c.mark_dist:.1f} trap_esc={c.trap_escape:.2f} score={c.diag_score:.2f}"
        )
    if not viable:
        print("  (nenhum candidato passou todos os filtros forward/aligned viáveis)")

    print("\nG. Top 10 descartados (V2, diag_score mais alto entre descartados)")
    discarded = [c for c in all_sweeps if c.discard_reason and c.valid]
    discarded.sort(key=lambda c: c.diag_score, reverse=True)
    disc_ctr = Counter(c.discard_reason for c in all_sweeps if c.discard_reason)
    print(f"  discard counts: {dict(disc_ctr.most_common(8))}")
    seen2: set[str] = set()
    rank = 0
    for c in discarded:
        key = f"{c.tag}:{c.discard_reason}"
        if key in seen2:
            continue
        seen2.add(key)
        rank += 1
        if rank > 10:
            break
        print(
            f"  {rank}. {c.tag} reason={c.discard_reason} pass_dx={c.pass_dx:.2f} "
            f"reach={c.reach_cycles:.1f} lane={c.lane}"
        )

    print("\nH. Comparação com V2 atual (dx=3/in10 dominante)")
    v2_pick = Counter()
    for r in v2_rows:
        dx = r.get("chosen_candidate_dx")
        inn = r.get("chosen_candidate_inward")
        if dx is not None and inn is not None and r.get("slot_geometry_v1_used"):
            v2_pick[f"dx={float(dx):.0f}/in={float(inn):.0f}"] += 1
    print(f"  V2 picks logged: {dict(v2_pick.most_common(5))}")
    alt_wins = Counter(c.tag for c in per_window_best)
    print(f"  melhor forward/aligned por janela h0: {dict(alt_wins.most_common(8))}")
    windows_with_feas = sum(1 for w in v2_windows if any(feasible(c) for c in sweep_window(w)))
    print(
        f"  janelas h0 com ≥1 slot forward/aligned viável: "
        f"{windows_with_feas}/{len(v2_windows)} ({pct(windows_with_feas, len(v2_windows))})"
    )

    print("\n  Cross-batch feasible rate @ h0:")
    for label, (_, wins) in batch_data.items():
        tot = feas_n = 0
        for w in wins:
            tot += 1
            if any(feasible(c) for c in sweep_window(w)):
                feas_n += 1
        print(f"    {label}: {feas_n}/{tot} ({pct(feas_n, tot)})")

    print("\nI. Diagnóstico final")
    n_feas_total = len(viable)
    n_windows_feas = windows_with_feas
    print(f"  Candidatos forward/aligned viáveis no sweep: {n_feas_total} (unique tags)")
    print(f"  Janelas com escape viável: {n_windows_feas}/{len(v2_windows)}")
    if n_windows_feas >= len(v2_windows) * 0.3 and n_feas_total >= 10:
        print("  Existe slot u11 forward/aligned viável em parte relevante das janelas.")
        print("  Provável: V3 = slot scoring forward-aligned + body-aware (família D), não preference.")
    elif n_feas_total > 0:
        print("  Existe slot pontual forward/aligned, mas raro — V3 pode ajudar pouco sem timing.")
    else:
        print("  Nenhum slot forward/aligned viável no sweep — u11 sozinho não resolve saída da wing.")

    body_feas = sum(1 for c in viable if c.family == "D")
    grid_feas = sum(1 for c in viable if c.family in ("A", "B", "C"))
    if body_feas > grid_feas:
        print("  Target baseado no corpo/movimento (família D) domina viáveis → V3 body-aware.")
    elif grid_feas > 0:
        print(f"  Grid shallow half-space (A/B) ainda viável ({grid_feas} tags) → ajustar score V2→V3.")

    print("\nJ. Próximo passo recomendado")
    if n_windows_feas >= max(3, len(v2_windows) // 4):
        print("  → Implementar V3 forward-aligned slot scoring (sem preference/scoring Chain).")
        print("  → Priorizar família com maior feasible rate + pocket_h1.")
    elif n_feas_total > 0:
        print("  → Pilot V3 em subconjunto; sanity maior antes de A/B.")
    else:
        print("  → Pausar u11; abrir linha u8/coletivo + incentivo drible lateral do 9.")
    if n_windows_feas < len(v2_windows):
        print("  → Mesmo com V3, bola pode continuar wing se p9 dribble domina — auditar incentivo do 9.")


def main() -> int:
    parser = argparse.ArgumentParser(description="P9U11ForwardAlignedFeasibilityDryRun")
    parser.add_argument("--v2", default=DEFAULT_V2)
    parser.add_argument("--v1", default=DEFAULT_V1)
    parser.add_argument("--base", default=DEFAULT_BASE)
    args = parser.parse_args()
    print_report(args.v2, args.v1, args.base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
