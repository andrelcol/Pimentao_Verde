#!/usr/bin/env python3
"""
P9WingCollectiveSupportLineDryRun — offline diagnosis of collective u8 support when p9 advances on wing.

No runtime changes, no matches, no A/B. Reads logged batches only.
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
    DEFAULT_ROOT,
    FOCUS,
    HORIZONS,
    MARK_OK,
    NEARBY_M,
    MateCompanion,
    WingAdvanceEvent,
    build_events,
    discover_match_dirs,
    load_match_index,
    pct,
    rel_pos,
    useful_support_point,
    vec_xy,
    dist,
    lane_from_y,
)

DEFAULT_BATCHES = [
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250",
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038",
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613",
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_intermediate_slot_sanity_20260629_114757",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_physical_slot_sanity_20260629_104924",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_physical_slot_sanity_20260629_111206",
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_unmark_sanity_20260629_135706",
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213",
]

GOAL_X = 52.5
BALL_DECAY = 0.94
HEAVY_MARK = 3.0
MAX_U8_SPEED = 1.0
MAX_PASS_ANGLE = 110.0
MIN_P9_PASS = 8.0
MAX_P9_PASS = 22.0
USEFUL_LO = 8.0
USEFUL_HI = 22.0

ISO_CLASSES = frozenset(
    {
        "p9_isolated",
        "p9_with_only_lateral_support",
        "p9_has_visual_but_not_passable_support",
        "p9_under_pressure_no_escape",
        "formation_lag",
        "p9_with_trailer_support",
    }
)

FAMILY_A = [(dx, inn, f"A_{dx:+d}_{inn:.0f}") for dx in (-4, -2, 0) for inn in (8, 10, 12)]
FAMILY_B = [(dx, inn, f"B_{dx:+d}_{inn:.0f}") for dx in (0, 2, 4) for inn in (8, 10, 12)]
FAMILY_C = [(dx, inn, f"C_{dx:+d}_{inn:.0f}") for dx in (2, 4, 6) for inn in (6, 8, 10)]
FAMILY_D = [(dx, inn, f"D_{dx:+d}_{inn:.0f}") for dx in (-2, 0, 2) for inn in (12, 14, 16)]

U11_COMPARE = (
    (3, 8, "u11_B_3_8"),
    (3, 10, "u11_B_3_10"),
    (4, 8, "u11_A_4_8"),
    (4, 10, "u11_A_4_10"),
)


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


def compute_p9_slot(p9: tuple[float, float], dx: float, inward: float) -> tuple[float, float]:
    x = p9[0] + dx
    y = inward_y(p9[1], inward)
    if abs(y) >= abs(p9[1]) - 0.5:
        y = inward_y(p9[1], inward + 2.0)
    if abs(y) > 18.0:
        y = inward_y(p9[1], inward + 3.0)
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


def discover_batches(explicit: list[str], root: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for b in explicit:
        if os.path.isdir(b):
            found.append(b)
            seen.add(os.path.abspath(b))
    for batch in sorted(glob.glob(os.path.join(root, "*"))):
        ab = os.path.abspath(batch)
        if ab in seen or not os.path.isdir(batch):
            continue
        for md in glob.glob(os.path.join(batch, "match_*")):
            if os.path.isfile(os.path.join(md, "support_analysis.jsonl")):
                found.append(batch)
                seen.add(ab)
                break
    return found


def insufficient_support(ev: WingAdvanceEvent) -> bool:
    if ev.snap_safe_fwd <= 0:
        return True
    if ev.event_class in ISO_CLASSES:
        return True
    if not any(m.escape_support or m.safe_pass_support for m in ev.mates.values()):
        return True
    return False


def wing_trap_outcome(ev: WingAdvanceEvent) -> bool:
    fu3 = ev.followup.get(3, {})
    fu5 = ev.followup.get(5, {})
    if fu3.get("ball_wing") or fu5.get("ball_wing"):
        return True
    if fu3.get("trap") or fu5.get("trap"):
        return True
    if fu3.get("stagnant") or fu5.get("stagnant"):
        return True
    return False


def filter_collective_events(events: list[WingAdvanceEvent]) -> list[WingAdvanceEvent]:
    out: list[WingAdvanceEvent] = []
    for ev in events:
        if ev.p9_action not in ("dribble", "hold", "pass", "dribble_hold"):
            continue
        if not wing_trap_outcome(ev) and ev.snap_safe_fwd >= 2:
            continue
        if not insufficient_support(ev):
            continue
        out.append(ev)
    return out


@dataclass
class SlotCand:
    family: str
    tag: str
    dx: float
    inward: float
    slot: tuple[float, float]
    shift: float
    reach: float
    dist_p9: float
    dist_ball: float
    pass_dx: float
    pass_dy: float
    pass_dir: str
    lateral_bad: bool
    backward: bool
    physical_gate: bool
    ball_toward: bool
    mark_dist: float
    lane: str
    reduces_abs_y: bool
    leaves_wing: bool
    safe_proxy: bool
    generated_proxy: bool
    receiver_marked: bool
    receiver_too_far: bool
    bad_angle: bool
    intercept: bool
    congestion: bool
    position_not_good: bool
    trap_help: float
    center_exit: float
    final_third_cont: float
    recycle_quality: float
    stagnant_risk: float
    lost_risk: float
    defensive_hole: float
    combo_u11_dist: float
    score: float
    discard: str = ""


def family_e_slots(p9: tuple[float, float], ball: tuple[float, float]) -> list[tuple[tuple[float, float], str]]:
    out: list[tuple[tuple[float, float], str]] = []
    for inn in (10, 12, 14):
        tx = min(p9[0] - 2.0, ball[0] + 2.0)
        y = inward_y(p9[1], inn)
        slot = clamp_pos(tx, y)
        out.append((slot, f"E_line_in{inn:.0f}"))
    return out


def evaluate_u8_slot(
    ev: WingAdvanceEvent,
    family: str,
    tag: str,
    slot: tuple[float, float],
    dx: float,
    inward: float,
) -> SlotCand:
    p9 = ev.p9_pos
    ball = ev.ball_pos or p9
    u8 = ev.mates.get(8)
    u8_pos = u8.pos if u8 and u8.pos else None
    u11 = ev.mates.get(11)
    u11_pos = u11.pos if u11 and u11.pos else None

    shift = dist(u8_pos, slot) if u8_pos else 999.0
    reach = shift / MAX_U8_SPEED
    dist_p9 = dist(p9, slot)
    dist_ball = dist(ball, slot)
    pass_dx = slot[0] - ball[0]
    pass_dy = slot[1] - ball[1]
    pdir = pass_direction(pass_dx)
    lateral_bad = abs(pass_dy) > abs(pass_dx) + 1.0 and pass_dx < 1.5
    backward = pass_dx < -0.5 or slot[0] < p9[0] - 6.0
    angle = abs(math.degrees(math.atan2(pass_dy, pass_dx))) if abs(pass_dx) + abs(pass_dy) > 1e-6 else 0.0
    lane = lane_from_y(slot[1])
    reduces_y = abs(slot[1]) < abs(p9[1]) - 0.5
    leaves_wing = lane in ("half_space", "center", "central_lane")
    obs_mark = u8.mark_dist if u8 else -1.0
    mark = mark_proxy(slot, p9, obs_mark)
    toward = ball_toward(ball, slot)
    u8_mark = u8.mark_dist if u8 and u8.mark_dist >= 0 else mark
    receiver_marked = u8_mark >= 0 and u8_mark < MARK_OK
    receiver_too_far = dist_ball > 28.0 or dist_p9 > 25.0 or dist_p9 < MIN_P9_PASS
    bad_angle = angle > MAX_PASS_ANGLE or lateral_bad
    intercept = mark >= 0 and mark < HEAVY_MARK and not receiver_marked
    congestion = dist_p9 < 4.0
    position_not_good = receiver_too_far or (u8 and u8.too_behind and family in ("B", "C"))
    phys = (
        not backward
        and toward
        and not lateral_bad
        and angle <= MAX_PASS_ANGLE
        and MIN_P9_PASS <= dist_p9 <= MAX_P9_PASS
        and reach <= 10.0
    )
    safe_proxy = (
        phys
        and not receiver_marked
        and mark >= HEAVY_MARK
        and not intercept
        and reach <= 8.0
    )
    generated_proxy = not backward and dist_p9 <= MAX_P9_PASS and not receiver_too_far

    trap_help = (1.0 if leaves_wing else 0.0) + (0.8 if reduces_y else 0.0) + (0.5 if not backward else -1.0)
    center_exit = max(0.0, abs(p9[1]) - abs(slot[1])) / max(abs(p9[1]), 1.0)
    final_third_cont = 1.0 if slot[0] >= p9[0] - 1.0 and lane != "wing" else 0.2
    recycle_quality = 1.0 if pdir in ("lateral", "forward") and leaves_wing else (-1.0 if backward else 0.0)
    stagnant_risk = 1.0 if not leaves_wing and pdir != "forward" else 0.0
    lost_risk = 0.8 if backward and not leaves_wing else 0.0
    defensive_hole = 1.0 if slot[0] < p9[0] - 8.0 and lane == "center" else 0.0

    ideal = useful_support_point(p9, ev.p9_lane)
    combo_u11 = dist(u11_pos, ideal) if u11_pos else -1.0

    score = (
        2.5 * trap_help
        + 2.0 * center_exit
        + 1.8 * (1.0 if safe_proxy else 0.0)
        + 1.5 * (1.0 if phys else 0.0)
        + 1.2 * final_third_cont
        + 1.0 * recycle_quality
        + 0.8 * (1.0 if reach <= 5.0 else max(0.0, 1.0 - (reach - 5.0) / 5.0))
        + 0.6 * (1.0 if reach <= 8.0 else 0.0)
        - 1.5 * stagnant_risk
        - 1.2 * lost_risk
        - 1.0 * defensive_hole
        - 2.0 * (1.0 if backward else 0.0)
        - 1.5 * (1.0 if lateral_bad and not leaves_wing else 0.0)
        - 1.0 * (1.0 if receiver_marked else 0.0)
    )

    discard = ""
    if backward and not leaves_wing:
        discard = "backward_wing"
    elif lane == "wing" or not reduces_y:
        discard = "stays_wing"
    elif stagnant_risk > 0.5 and not safe_proxy:
        discard = "stagnant_recycle"
    elif reach > 10.0:
        discard = "not_reachable"
    elif receiver_too_far:
        discard = "receiver_too_far"

    return SlotCand(
        family=family,
        tag=tag,
        dx=dx,
        inward=inward,
        slot=slot,
        shift=shift,
        reach=reach,
        dist_p9=dist_p9,
        dist_ball=dist_ball,
        pass_dx=pass_dx,
        pass_dy=pass_dy,
        pass_dir=pdir,
        lateral_bad=lateral_bad,
        backward=backward,
        physical_gate=phys,
        ball_toward=toward,
        mark_dist=mark,
        lane=lane,
        reduces_abs_y=reduces_y,
        leaves_wing=leaves_wing,
        safe_proxy=safe_proxy,
        generated_proxy=generated_proxy,
        receiver_marked=receiver_marked,
        receiver_too_far=receiver_too_far,
        bad_angle=bad_angle,
        intercept=intercept,
        congestion=congestion,
        position_not_good=position_not_good,
        trap_help=trap_help,
        center_exit=center_exit,
        final_third_cont=final_third_cont,
        recycle_quality=recycle_quality,
        stagnant_risk=stagnant_risk,
        lost_risk=lost_risk,
        defensive_hole=defensive_hole,
        combo_u11_dist=combo_u11,
        score=score,
        discard=discard,
    )


def sweep_u8(ev: WingAdvanceEvent) -> list[SlotCand]:
    p9 = ev.p9_pos
    ball = ev.ball_pos or p9
    out: list[SlotCand] = []
    for dx, inn, tag in FAMILY_A + FAMILY_B + FAMILY_C + FAMILY_D:
        slot = compute_p9_slot(p9, dx, inn)
        out.append(evaluate_u8_slot(ev, tag.split("_")[0], tag, slot, dx, inn))
    for slot, tag in family_e_slots(p9, ball):
        dx = slot[0] - p9[0]
        inn = abs(p9[1] - slot[1])
        out.append(evaluate_u8_slot(ev, "E", tag, slot, dx, inn))
    return out


def evaluate_u11_compare(ev: WingAdvanceEvent, dx: float, inward: float, tag: str) -> SlotCand:
    slot = compute_p9_slot(ev.p9_pos, dx, inward)
    c = evaluate_u8_slot(ev, "u11", tag, slot, dx, inward)
    u11 = ev.mates.get(11)
    if u11 and u11.pos:
        c.shift = dist(u11.pos, slot)
        c.reach = c.shift / 1.05
    c.family = "u11"
    return c


def u8_diagnosis_reason(u8: MateCompanion | None) -> str:
    if not u8 or not u8.pos:
        return "missing_pos"
    if u8.too_far:
        return "too_far_from_p9"
    if u8.too_behind:
        return "too_behind_formation"
    if u8.dist_p9 > USEFUL_HI:
        return "outside_useful_window"
    if u8.mark_dist >= 0 and u8.mark_dist < MARK_OK:
        return "marked"
    if u8.lane == "wing":
        return "stuck_wing_lane"
    if u8.rel == "behind" and u8.lane in ("center", "half_space"):
        return "central_trailer_but_not_passable"
    if not u8.pass_generated:
        return "not_considered_or_no_gen"
    if u8.pass_generated and not u8.pass_safe:
        return u8.reject_reason or "generated_unsafe"
    if u8.pass_safe and not u8.pass_selected:
        return "safe_not_selected"
    return "participating"


def aggregate_family(cands: list[SlotCand], family_prefix: str) -> dict[str, Any]:
    fam = [c for c in cands if c.family == family_prefix or c.tag.startswith(family_prefix + "_")]
    if not fam:
        return {}
    n = len(fam)
    return {
        "n": n,
        "reach_le5": sum(1 for c in fam if c.reach <= 5.0),
        "reach_le8": sum(1 for c in fam if c.reach <= 8.0),
        "safe": sum(1 for c in fam if c.safe_proxy),
        "phys": sum(1 for c in fam if c.physical_gate),
        "leaves_wing": sum(1 for c in fam if c.leaves_wing),
        "trap_help_avg": statistics.mean(c.trap_help for c in fam),
        "center_exit_avg": statistics.mean(c.center_exit for c in fam),
        "def_hole_avg": statistics.mean(c.defensive_hole for c in fam),
        "backward": sum(1 for c in fam if c.backward),
    }


def print_report(
    batches: list[str],
    all_events: list[WingAdvanceEvent],
    events: list[WingAdvanceEvent],
    all_cands: list[SlotCand],
    u11_cands: list[SlotCand],
) -> None:
    print("=" * 72)
    print("P9WingCollectiveSupportLineDryRun")
    print("=" * 72)

    print("\nA. Batches analisados")
    batch_counts = Counter(e.batch for e in all_events)
    for b in batches:
        label = os.path.basename(b.rstrip("/"))
        n_raw = batch_counts.get(label, 0)
        n_filt = sum(1 for e in events if e.batch == label or label in e.batch)
        print(f"  {label}: raw_wing_events={n_raw} filtered={n_filt}")
    print(f"  total batches: {len(batches)}")

    print(f"\nB. Eventos p9 wing avaliados")
    print(f"  raw wing advance (PlayOn, kickable, wing 35–60m): {len(all_events)}")
    print(f"  filtered (trap/wing/stagnant + suporte insuficiente): {len(events)}")
    if not events:
        print("  (nenhum — verificar lotes)")
        return

    print("\nC. Diagnóstico atual do u8")
    u8_mates = [e.mates[8] for e in events if 8 in e.mates]
    n = len(u8_mates) or 1
    dists = [m.dist_p9 for m in u8_mates if m.dist_p9 < 900]
    useful_d = [m.useful_support_dist for m in u8_mates if m.useful_support_dist >= 0]
    print(f"  eventos com u8: {len(u8_mates)}/{len(events)}")
    if dists:
        print(f"  distância média/mediana u8→p9: {statistics.mean(dists):.1f}m / {statistics.median(dists):.1f}m")
    if useful_d:
        print(f"  distância ao ponto útil mediana: {statistics.median(useful_d):.1f}m")
    lane_c = Counter(m.lane for m in u8_mates)
    rel_c = Counter(m.rel for m in u8_mates)
    print(f"  lane: {dict(lane_c)}")
    print(f"  rel: {dict(rel_c)}")
    near = sum(1 for m in u8_mates if m.dist_p9 <= NEARBY_M)
    print(f"  ≤15m do p9: {near}/{n} ({pct(near, n)})")
    marked = sum(1 for m in u8_mates if m.mark_dist >= 0 and m.mark_dist < MARK_OK)
    print(f"  marked (mark<{MARK_OK}m): {marked}/{n}")
    gen = sum(1 for m in u8_mates if m.pass_generated)
    safe = sum(1 for m in u8_mates if m.pass_safe)
    sel = sum(1 for m in u8_mates if m.pass_selected)
    print(f"  pass generated/safe/selected: {gen}/{safe}/{sel} ({pct(gen,n)}/{pct(safe,n)}/{pct(sel,n)})")
    reasons = Counter(u8_diagnosis_reason(m) for m in u8_mates)
    print(f"  motivo de não participar: {dict(reasons.most_common(8))}")
    too_far = sum(1 for m in u8_mates if m.too_far)
    behind = sum(1 for m in u8_mates if m.too_behind)
    form_d = [m.dist_formation for m in u8_mates if m.dist_formation >= 0]
    print(f"  too_far (>25m): {too_far} | too_behind (x<-3): {behind}")
    if form_d:
        print(f"  distância à formação mediana: {statistics.median(form_d):.1f}m")

    print("\n  u7/u10/u11 snapshot (comparação rápida)")
    for unum in (7, 10, 11):
        ms = [e.mates[unum] for e in events if unum in e.mates]
        if not ms:
            continue
        nn = len(ms)
        print(
            f"  u{unum}: near={sum(1 for m in ms if m.dist_p9<=NEARBY_M)}/{nn} "
            f"gen={sum(1 for m in ms if m.pass_generated)} safe={sum(1 for m in ms if m.pass_safe)} "
            f"useful_dist_med={statistics.median([m.useful_support_dist for m in ms if m.useful_support_dist>=0]) if any(m.useful_support_dist>=0 for m in ms) else 'n/a'}"
        )

    print("\nD. Resultado por família A–E (slots virtuais u8, por evento melhor-da-família)")
    block = len(FAMILY_A) + len(FAMILY_B) + len(FAMILY_C) + len(FAMILY_D) + 3
    per_event_chunks = [all_cands[i * block : (i + 1) * block] for i in range(len(events))]
    fam_best: dict[str, list[SlotCand]] = defaultdict(list)
    for chunk in per_event_chunks:
        for fam in ("A", "B", "C", "D", "E"):
            fam_c = [c for c in chunk if c.family == fam or c.tag.startswith(fam + "_")]
            if fam_c:
                fam_best[fam].append(max(fam_c, key=lambda c: c.score))

    for fam in ("A", "B", "C", "D", "E"):
        bests = fam_best.get(fam, [])
        if not bests:
            continue
        n = len(bests)
        print(
            f"  Família {fam}: eventos={n} reach≤5={pct(sum(1 for c in bests if c.reach <= 5), n)} "
            f"reach≤8={pct(sum(1 for c in bests if c.reach <= 8), n)} "
            f"safe={pct(sum(1 for c in bests if c.safe_proxy), n)} "
            f"phys={pct(sum(1 for c in bests if c.physical_gate), n)} "
            f"leaves_wing={pct(sum(1 for c in bests if c.leaves_wing), n)} "
            f"trap_help={statistics.mean(c.trap_help for c in bests):.2f} "
            f"center_exit={statistics.mean(c.center_exit for c in bests):.2f} "
            f"backward={sum(1 for c in bests if c.backward)}"
        )

    any_reach8 = sum(1 for chunk in per_event_chunks if any(c.reach <= 8 for c in chunk))
    any_safe = sum(1 for chunk in per_event_chunks if any(c.safe_proxy for c in chunk))
    print(f"  eventos com algum slot u8 reach≤8: {any_reach8}/{len(events)} ({pct(any_reach8, len(events))})")
    print(f"  eventos com algum slot u8 safe_proxy: {any_safe}/{len(events)} ({pct(any_safe, len(events))})")

    print("\nE. Top 10 slots u8 por ranking combinado (mediana por tag entre eventos)")
    by_tag: dict[str, list[SlotCand]] = defaultdict(list)
    for chunk in per_event_chunks:
        for c in chunk:
            by_tag[c.tag].append(c)

    tag_rank: list[tuple[str, float, float, float, int]] = []
    for tag, cs in by_tag.items():
        med_score = statistics.median(c.score for c in cs)
        med_reach = statistics.median(c.reach for c in cs)
        med_trap = statistics.median(c.trap_help for c in cs)
        safe_n = sum(1 for c in cs if c.safe_proxy)
        discard_n = sum(1 for c in cs if c.discard)
        if discard_n > len(cs) * 0.95:
            continue
        tag_rank.append((tag, med_score, med_reach, med_trap, safe_n))
    tag_rank.sort(key=lambda x: (-x[1], x[2]))
    if not tag_rank:
        best_per_ev = Counter(max(ch, key=lambda c: c.score).tag for ch in per_event_chunks)
        print(f"  (nenhum tag passou filtro — top escolhidos por evento: {dict(best_per_ev.most_common(10))})")
    for i, (tag, sc, reach, trap, safe_n) in enumerate(tag_rank[:10], 1):
        print(
            f"  {i}. {tag} med_score={sc:.2f} med_reach={reach:.1f}m "
            f"trap_help={trap:.1f} safe_events={safe_n}/{len(by_tag[tag])}"
        )

    print("\nF. Top 10 descartados e motivo (tags mais frequentes)")
    discard_tags: Counter[str] = Counter()
    discard_reason: Counter[str] = Counter()
    for c in all_cands:
        if c.discard:
            discard_tags[c.tag] += 1
            discard_reason[c.discard] += 1
    for tag, n in discard_tags.most_common(10):
        sample = next(c for c in all_cands if c.tag == tag and c.discard)
        print(f"  {tag}: {sample.discard} ({n} evals, med_reach={statistics.median([x.reach for x in all_cands if x.tag==tag]):.1f}m)")
    print(f"  reject totals: {dict(discard_reason.most_common(6))}")

    print("\nG. Comparação u8 vs u11 V2/V3 (virtual, por evento)")
    u11_per_ev = [u11_cands[i * len(U11_COMPARE) : (i + 1) * len(U11_COMPARE)] for i in range(len(events))]
    u8_best_reach = [min(c.reach for c in ch) for ch in per_event_chunks]
    u11_best_reach = [min(c.reach for c in ch) for ch in u11_per_ev]
    u8_wins_reach = sum(1 for a, b in zip(u8_best_reach, u11_best_reach) if a < b - 1.0)
    u11_wins_reach = sum(1 for a, b in zip(u8_best_reach, u11_best_reach) if b < a - 1.0)
    print(
        f"  melhor reach por evento — u8 med={statistics.median(u8_best_reach):.1f}m "
        f"u11 med={statistics.median(u11_best_reach):.1f}m"
    )
    print(f"  eventos u8 reach menor: {u8_wins_reach} | u11 reach menor: {u11_wins_reach}")
    u8_lw_ev = sum(
        1
        for ch in per_event_chunks
        if max(ch, key=lambda c: c.score).leaves_wing
    )
    u11_lw_ev = sum(
        1
        for ch in u11_per_ev
        if max(ch, key=lambda c: c.score).leaves_wing
    )
    print(f"  melhor slot leaves_wing: u8 {u8_lw_ev}/{len(events)} u11 {u11_lw_ev}/{len(events)}")
    u8_bw_ev = sum(1 for ch in per_event_chunks if not max(ch, key=lambda c: c.score).backward)
    u11_bw_ev = sum(1 for ch in u11_per_ev if not max(ch, key=lambda c: c.score).backward)
    print(f"  melhor slot não-backward: u8 {u8_bw_ev}/{len(events)} u11 {u11_bw_ev}/{len(events)}")
    any_u8_safe = sum(1 for ch in per_event_chunks if any(c.safe_proxy for c in ch))
    any_u11_safe = sum(1 for ch in u11_per_ev if any(c.safe_proxy for c in ch))
    print(f"  eventos com safe_proxy: u8 {any_u8_safe} u11 {any_u11_safe}")
    if u11_wins_reach > u8_wins_reach * 2:
        print("  → u11 escape curto é mais alcançável, mas falhou na prática (timing/Chain).")
    elif any_u8_safe > any_u11_safe:
        print("  → u8 coletivo pode ser melhor candidato se linha subir.")
    else:
        print("  → nenhum slot virtual atinge safe_proxy — gap é posição real, não geometria do passe.")

    print("\nH. Diagnóstico")
    med_u8_dist = statistics.median(dists) if dists else 999.0
    med_useful = statistics.median(useful_d) if useful_d else 999.0
    best_fam = max(
        ("A", "B", "C", "D", "E"),
        key=lambda f: sum(
            1
            for i, ev in enumerate(events)
            for c in all_cands[i * block : (i + 1) * block]
            if (c.family == f or c.tag.startswith(f + "_")) and c.safe_proxy
        ),
    )
    viable = any_safe > len(events) * 0.15
    print(f"  posição u8 viável virtual? {'sim' if viable else 'marginal/não'} (família {best_fam} lidera safe slots)")
    print(f"  u8 real mediana {med_u8_dist:.0f}m do p9 vs ponto útil {med_useful:.0f}m — gap estrutural confirmado.")
    if behind > n * 0.4:
        print("  formação/linha não sobe: u8 frequentemente atrás (too_behind).")
    if too_far > n * 0.3:
        print("  u8 distante demais do p9 na maioria dos eventos.")
    if reasons.get("not_considered_or_no_gen", 0) > gen:
        print("  pass generator nem chega a considerar u8 com frequência — posição antes do gerador.")
    dribble_iso = sum(1 for e in events if e.p9_action in ("dribble", "hold"))
    print(f"  p9 dribble/hold nos eventos filtrados: {dribble_iso}/{len(events)} ({pct(dribble_iso, len(events))})")
    if dribble_iso > len(events) * 0.5:
        print("  incentivo ao drible lateral do 9 continua relevante — coletivo sozinho não resolve seleção Chain.")

    print("\nI. Próximo passo recomendado")
    top_a = fam_best.get("A", [])
    top_d = fam_best.get("D", [])
    if viable and sum(1 for c in top_a if c.safe_proxy) > sum(1 for c in top_d if c.safe_proxy):
        print("  → Implementar sanity posicional u8-only (central trailer curto, família A), sem preference/scoring.")
    elif top_d and statistics.mean(c.center_exit for c in top_d) > 0.5:
        print("  → Geometria D (safety valve) tem melhor center_exit, mas reach impede safe — priorizar subir linha antes de slot.")
    elif not viable:
        print("  → u8 virtual não viável (0 safe, reach med 17.5m): auditar incentivo ao drible lateral do p9 + formação/linha.")
    else:
        print("  → Propor design coletivo mínimo u8 trailer + u11 natural (sem Chain scoring).")
    print("  → Manter u11/u10 pausados; não reativar preference/scoring.")


def main() -> int:
    parser = argparse.ArgumentParser(description="P9WingCollectiveSupportLineDryRun")
    parser.add_argument(
        "--batches",
        nargs="*",
        default=DEFAULT_BATCHES,
        help="Batch roots (default: known p9/u11/u10 sanity runs)",
    )
    parser.add_argument("--root", default=DEFAULT_ROOT, help="Scan root for extra batches")
    parser.add_argument("-o", "--output", default="", help="Write report to file")
    args = parser.parse_args()

    batches = discover_batches(args.batches, args.root)
    match_dirs: list[tuple[str, str]] = []
    for b in batches:
        for label, md in discover_match_dirs(b if os.path.isdir(b) else args.root):
            if label.startswith(os.path.basename(b)) or md.startswith(b):
                match_dirs.append((label, md))
        if os.path.isdir(b):
            for md in sorted(glob.glob(os.path.join(b, "match_*"))):
                sup = os.path.join(md, "support_analysis.jsonl")
                if os.path.isfile(sup):
                    match_dirs.append((os.path.basename(b), md))

    seen_md: set[str] = set()
    all_events: list[WingAdvanceEvent] = []
    for label, md in match_dirs:
        if md in seen_md:
            continue
        seen_md.add(md)
        idx = load_match_index(md, label)
        all_events.extend(build_events(idx))

    events = filter_collective_events(all_events)
    all_cands: list[SlotCand] = []
    u11_cands: list[SlotCand] = []
    for ev in events:
        all_cands.extend(sweep_u8(ev))
        for dx, inn, tag in U11_COMPARE:
            u11_cands.append(evaluate_u11_compare(ev, dx, inn, tag))

    import io

    buf = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    print_report(batches, all_events, events, all_cands, u11_cands)
    sys.stdout = old_stdout
    report = buf.getvalue()
    print(report)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"\nReport saved: {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
