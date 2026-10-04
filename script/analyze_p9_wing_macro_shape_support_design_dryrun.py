#!/usr/bin/env python3
"""
P9WingMacroShapeSupportDesignDryRun — offline macro offensive shape design before pass-to-p9 wing.

No runtime changes. Reads existing archives + static code-path summary.
"""

from __future__ import annotations

import argparse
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

from analyze_p9_pre_entry_collective_support_dryrun import (  # noqa: E402
    DEFAULT_BATCHES,
    HEAVY_MARK,
    MAX_PASS_ANGLE,
    MAX_P9_PASS,
    MIN_P9_PASS,
    PLAYER_SPEED,
    PassTo9Event,
    SlotEval,
    best_player_slots,
    best_slot,
    build_pass_event,
    collect_pass_to_9_events,
    compute_slot,
    dist,
    evaluate_slot,
    inward_y,
    lane_from_y,
    mate_mark_at,
    mate_pos_at,
    pass_direction,
)
from analyze_p9_wing_advance_companion_audit import (  # noqa: E402
    HORIZONS,
    NEARBY_M,
    MateCompanion,
    pct,
    vec_xy,
)
from analyze_p9_wing_trap_entry_decision_audit import (  # noqa: E402
    attach_progression,
    classify_entry,
    discover_match_dirs,
    find_entry_cycle,
    followup_at,
    is_trap_anchor,
    support_at_entry,
)
from analyze_pre_wing_trap_circulation import (  # noqa: E402
    attack_lane,
    build_match_index,
    find_holder_at,
    is_wing_trap_zone,
    p9_state_at,
)

GOAL_X = 52.5
WING_ABS_Y = 18.0

# Policy A — u10 ball-side half-space (persistent shape)
POL_A_U10 = [(dx, inn) for dx in (-2, 0, 2) for inn in (8, 10, 12)]
# Policy B — u8 second-line trailer
POL_B_U8 = [(dx, inn) for dx in (-10, -8, -6) for inn in (10, 12, 14)]
# Policy C — passer follow-underlap (dx from passer, inward toward center)
POL_C_PASSER = [(dx, inn) for dx in (-1, 0, 1) for inn in (6, 8, 10)]
# Policy E — conservative formation shift
POL_E_U10 = [(0, 8), (1, 10), (2, 10)]
POL_E_U8 = [(-6, 10), (-4, 12)]
POL_E_PASSER = [(0, 6), (1, 8)]

VIABILITY_COVER = 0.40
VIABILITY_SAFE = 0.30

CODE_SUMMARY = """
## Parte 1 — Fluxo shape / movimento

1. **`Bhv_BasicMove::execute`** → `target = Strategy::getPosition(unum)` (`bhv_basic_move.cpp:79`).
2. Ofensivo: **`pimentao_verde_offensive_move::execute`** (`bhv_offensive_move.cpp:1728`).
3. **`Strategy::updatePosition`** → `Formation::getPositions(ball_inertia)` (`strategy.cpp`).
4. **F433/Fra roles:** u7=`PostLine::half` pp_lh; u8=`PostLine::forward` pp_rh; u9–u11 forward (`strategy.cpp:1408–1415`).
5. Home positions = Delaunay interp (`formations-dt/F433_offense-formation.conf`) na **inércia da bola** — sem anchor no p9.
6. **AdvancedOffensiveSupport** / V2 / V22: alteram target u10/u11 apenas (flags **off**).
7. **`v2SupportPlayers`**: u9–u11, **exclui u7/u8** (`bhv_offensive_move.cpp:277–294`).
8. **Scape** (`bhv_scape.cpp`): só `PostLine::forward` — u7 half **não** scape.
9. **P9 presupport / u11 escape / half-space**: u10/u11 only (`bhv_offensive_move.cpp`, flags **off**).
10. u8 segue formation + unmark; stamina conservadora half/forward até ball.x>30.

## Respostas diretas

| Pergunta | Resposta |
|----------|----------|
| Problema é home position? | **Sim, principalmente** — formação puxada pela bola, não pelo p9 wing |
| Regra por linha? | u7 half central; u8 pp_rh half-space; u10/u11 forwards — **sem compactação ball-side** |
| Ball-side compactness? | **Ausente** — avg_x_gap ~5m mas u8 ~32m euclidiano |
| Second-line trailer? | **Não existe** regra u8 trailer na wing |
| Atraso suporte? | Shape estático; não é T−5 delay, é **offset estrutural** |
| Conflito u11/u7 passam? | Passam de ~11m mas **passe p9→passador não gerado/safe** — papel passador ≠ suporte passável |

Ref: `P9WingFormationLineLagAudit`, `p9_wing_formation_line_lag_audit.txt`
"""


@dataclass
class DribbleGoodEvent:
    batch: str
    match: str
    cycle: int
    p9_pos: tuple[float, float] | None
    mates: dict[int, tuple[float, float] | None]
    mate_dist: dict[int, float]
    support: dict[str, Any]
    follow: dict[int, dict]


@dataclass
class MacroPolicyResult:
    name: str
    covered: int = 0
    at_shape: int = 0
    macro_safe: int = 0
    macro_phys: int = 0
    leaves_wing: int = 0
    recycle_central: int = 0
    trap_help: int = 0
    short_option: int = 0
    central_option: int = 0
    defensive_hole: int = 0
    still_no_alt: int = 0
    lost_risk: int = 0
    gap_le15: int = 0
    gap_med: float = 0.0
    shape_gaps: list[float] = field(default_factory=list)


def eval_macro_at_shape(
    player: int,
    tag: str,
    anchor: tuple[float, float],
    ball: tuple[float, float],
    dx: float,
    inward: float,
    mark: float = 5.0,
) -> SlotEval:
    """Player already at macro slot (persistent shape, reach=0)."""
    slot = compute_slot(anchor, dx, inward)
    return evaluate_slot(player, tag, anchor, ball, slot, dx, inward, PLAYER_SPEED[player], mark)


def passer_follow_slot(
    passer: tuple[float, float],
    p9_target: tuple[float, float],
    dx: float,
    inward: float,
) -> tuple[float, float]:
    sign = 1.0 if p9_target[1] > 0.0 else -1.0
    x = passer[0] + dx
    y = passer[1] - sign * inward
    if abs(y) >= abs(passer[1]) - 0.5:
        y = inward_y(p9_target[1], inward + 2.0)
    return (max(-52.0, min(52.0, x)), max(-33.0, min(33.0, y)))


def eval_passer_follow(
    passer_unum: int,
    passer_pos: tuple[float, float],
    p9_target: tuple[float, float],
    ball: tuple[float, float],
    dx: float,
    inward: float,
    mark: float,
) -> SlotEval:
    slot = passer_follow_slot(passer_pos, p9_target, dx, inward)
    tag = f"passer_u{passer_unum}_{dx:+d}_{inward:.0f}"
    dist_p9 = dist(p9_target, slot)
    dist_ball = dist(ball, slot)
    pass_dx = slot[0] - ball[0]
    pass_dy = slot[1] - ball[1]
    angle = abs(math.degrees(math.atan2(pass_dy, pass_dx))) if abs(pass_dx) + abs(pass_dy) > 1e-6 else 0.0
    lane = lane_from_y(slot[1])
    leaves_wing = lane in ("half_space", "center")
    backward = pass_dx < -0.5
    lateral_bad = abs(pass_dy) > abs(pass_dx) + 1.0 and pass_dx < 1.5
    pdir = pass_direction(pass_dx)
    phys = (
        not backward
        and not lateral_bad
        and angle <= MAX_PASS_ANGLE
        and MIN_P9_PASS <= dist_p9 <= MAX_P9_PASS
    )
    safe = phys and mark >= HEAVY_MARK and dist_p9 <= MAX_P9_PASS
    return SlotEval(
        player=passer_unum,
        tag=tag,
        dx=dx,
        inward=inward,
        slot=slot,
        shift=0.0,
        reach_cycles=0.0,
        dist_p9=dist_p9,
        dist_ball=dist_ball,
        lane=lane,
        pass_dir=pdir,
        leaves_wing=leaves_wing,
        recycle_central=pdir in ("lateral", "forward") and leaves_wing,
        trap_help=(1.0 if leaves_wing else 0.0) + (0.5 if not backward else -0.5),
        physical_gate=phys,
        safe_proxy=safe,
        mark_dist=mark,
        backward=backward,
        congestion=dist_p9 < 4.0,
        defensive_hole=slot[0] < p9_target[0] - 8.0 and lane == "center",
    )


def best_macro_grid(
    player: int,
    grid: list[tuple[float, float]],
    anchor: tuple[float, float],
    ball: tuple[float, float],
    mark: float = 5.0,
) -> SlotEval | None:
    slots = [
        eval_macro_at_shape(player, f"u{player}_{dx:+d}_{inn:.0f}", anchor, ball, dx, inn, mark)
        for dx, inn in grid
    ]
    return best_slot(slots)


def compactness(ev: PassTo9Event) -> dict[str, Any]:
    dists = {u: ev.mates[u].dist_p9 for u in (7, 8, 10, 11) if u in ev.mates and ev.mates[u].dist_p9 < 100}
    within_15 = sum(1 for d in dists.values() if d <= NEARBY_M)
    xs = []
    if ev.p9_target:
        for u in (7, 8, 10, 11):
            m = ev.mates.get(u)
            if m and m.pos:
                xs.append(m.pos[0])
    spread = max(xs) - min(xs) if len(xs) >= 2 else -1.0
    return {
        "within_15": within_15,
        "dists": dists,
        "x_spread": spread,
        "safe_fwd": ev.support_snap.get("safe_fwd", 0),
    }


def apply_policy_a(ev: PassTo9Event) -> SlotEval | None:
    if not ev.p9_target:
        return None
    mark = ev.mates.get(10).mark_dist if ev.mates.get(10) and ev.mates[10].mark_dist >= 0 else 5.0
    return best_macro_grid(10, POL_A_U10, ev.p9_target, ev.p9_target, mark)


def apply_policy_b(ev: PassTo9Event) -> SlotEval | None:
    if not ev.p9_target:
        return None
    mark = ev.mates.get(8).mark_dist if ev.mates.get(8) and ev.mates[8].mark_dist >= 0 else 5.0
    return best_macro_grid(8, POL_B_U8, ev.p9_target, ev.p9_target, mark)


def apply_policy_c(ev: PassTo9Event) -> SlotEval | None:
    if not ev.p9_target or not ev.ball_pos or not ev.passer_pos:
        return None
    if ev.passer_unum not in (7, 11):
        return None
    mark = ev.mates.get(ev.passer_unum)
    m = mark.mark_dist if mark and mark.mark_dist >= 0 else 5.0
    slots = [
        eval_passer_follow(ev.passer_unum, ev.passer_pos, ev.p9_target, ev.p9_target, dx, inn, m)
        for dx, inn in POL_C_PASSER
    ]
    return best_slot(slots)


def apply_policy_d(ev: PassTo9Event) -> dict[str, SlotEval | None]:
    return {
        "u10": apply_policy_a(ev),
        "u8": apply_policy_b(ev),
        "passer": apply_policy_c(ev),
    }


def apply_policy_e(ev: PassTo9Event) -> dict[str, SlotEval | None]:
    if not ev.p9_target:
        return {}
    m10 = ev.mates.get(10).mark_dist if ev.mates.get(10) and ev.mates[10].mark_dist >= 0 else 5.0
    m8 = ev.mates.get(8).mark_dist if ev.mates.get(8) and ev.mates[8].mark_dist >= 0 else 5.0
    out: dict[str, SlotEval | None] = {
        "u10": best_macro_grid(10, POL_E_U10, ev.p9_target, ev.p9_target, m10),
        "u8": best_macro_grid(8, POL_E_U8, ev.p9_target, ev.p9_target, m8),
    }
    if ev.passer_unum in (7, 11) and ev.passer_pos:
        mp = ev.mates.get(ev.passer_unum)
        mk = mp.mark_dist if mp and mp.mark_dist >= 0 else 5.0
        slots = [
            eval_passer_follow(ev.passer_unum, ev.passer_pos, ev.p9_target, ev.p9_target, dx, inn, mk)
            for dx, inn in POL_E_PASSER
        ]
        out["passer"] = best_slot(slots)
    return out


def has_safe_alt(ev: PassTo9Event) -> bool:
    alts = ev.alternatives.get("alts", {})
    return any(
        alts.get(k) and alts[k].get("safe_with_noise")
        for k in ("safe_switch", "safe_recycle", "safe_pass_10_11", "safe_backward_pass")
    )


def update_policy(
    pr: MacroPolicyResult,
    slot: SlotEval | None,
    ev: PassTo9Event,
    *,
    player: int | None = None,
    idx=None,
) -> None:
    pr.covered += 1
    if not slot:
        pr.still_no_alt += 1
        return
    if player and idx and ev.p9_target:
        cur = mate_pos_at(idx, player, ev.cycle_pass, idx.support_snaps)
        if cur:
            g = dist(cur, slot.slot)
            pr.shape_gaps.append(g)
            if g <= 15.0:
                pr.gap_le15 += 1
    pr.at_shape += 1
    if slot.physical_gate:
        pr.macro_phys += 1
    if slot.safe_proxy:
        pr.macro_safe += 1
    if slot.leaves_wing:
        pr.leaves_wing += 1
    if slot.recycle_central:
        pr.recycle_central += 1
    if slot.trap_help > 0.5:
        pr.trap_help += 1
    if slot.dist_p9 <= 16.0:
        pr.short_option += 1
    if slot.lane in ("half_space", "center"):
        pr.central_option += 1
    if slot.defensive_hole:
        pr.defensive_hole += 1
    if slot.backward and not slot.leaves_wing:
        pr.lost_risk += 1
    if not slot.safe_proxy and not has_safe_alt(ev):
        pr.still_no_alt += 1


def update_policy_d(
    pr: MacroPolicyResult,
    parts: dict[str, SlotEval | None],
    ev: PassTo9Event,
    idx,
) -> None:
    pr.covered += 1
    safe_slots = [s for s in parts.values() if s and s.safe_proxy]
    short = [s for s in parts.values() if s and s.dist_p9 <= 16.0 and s.safe_proxy]
    central = [s for s in parts.values() if s and s.recycle_central and s.safe_proxy]
    if len(safe_slots) >= 2 and short and central:
        pr.macro_safe += 1
        pr.short_option += 1
        pr.central_option += 1
        pr.trap_help += 1
    elif safe_slots:
        pr.macro_safe += 1
    for name, s in parts.items():
        if not s:
            continue
        u = {"u10": 10, "u8": 8}.get(name)
        if u and idx:
            cur = mate_pos_at(idx, u, ev.cycle_pass, idx.support_snaps)
            if cur:
                g = dist(cur, s.slot)
                pr.shape_gaps.append(g)
                if g <= 15.0:
                    pr.gap_le15 += 1
        if s.leaves_wing:
            pr.leaves_wing += 1
        if s.defensive_hole:
            pr.defensive_hole += 1
    if not safe_slots:
        pr.still_no_alt += 1


def simulate_macro_policies(
    traps: list[PassTo9Event], idx_by_match: dict[str, Any]
) -> dict[str, MacroPolicyResult]:
    pol = {
        "A_u10_half_space": MacroPolicyResult("A u10 ball-side half-space"),
        "B_u8_second_line": MacroPolicyResult("B u8 second-line trailer"),
        "C_passer_follow": MacroPolicyResult("C passer follow-underlap"),
        "D_compact_block": MacroPolicyResult("D compact mini-block"),
        "E_conservative_shift": MacroPolicyResult("E conservative formation shift"),
        "F_no_viable": MacroPolicyResult("F no viable macro"),
    }
    for ev in traps:
        idx = idx_by_match.get(ev.match)
        sa = apply_policy_a(ev)
        update_policy(pol["A_u10_half_space"], sa, ev, player=10, idx=idx)
        sb = apply_policy_b(ev)
        update_policy(pol["B_u8_second_line"], sb, ev, player=8, idx=idx)
        sc = apply_policy_c(ev)
        if ev.passer_unum in (7, 11):
            update_policy(pol["C_passer_follow"], sc, ev)
        sd = apply_policy_d(ev)
        if idx:
            update_policy_d(pol["D_compact_block"], sd, ev, idx)
        se = apply_policy_e(ev)
        pol["E_conservative_shift"].covered += 1
        safe_e = [s for s in se.values() if s and s.safe_proxy]
        if safe_e:
            pol["E_conservative_shift"].macro_safe += 1
        else:
            pol["E_conservative_shift"].still_no_alt += 1
        if idx and se.get("u10"):
            cur = mate_pos_at(idx, 10, ev.cycle_pass, idx.support_snaps)
            if cur:
                g = dist(cur, se["u10"].slot)
                pol["E_conservative_shift"].shape_gaps.append(g)
                if g <= 15.0:
                    pol["E_conservative_shift"].gap_le15 += 1
        pf = pol["F_no_viable"]
        pf.covered += 1
        if not any(s and s.safe_proxy for s in (sa, sb, sc) if s is not None):
            pf.macro_safe += 1
    for p in pol.values():
        if p.shape_gaps:
            p.gap_med = statistics.median(p.shape_gaps)
    return pol


def collect_dribble_good(roots: list[str], max_slot: int | None) -> list[DribbleGoodEvent]:
    out: list[DribbleGoodEvent] = []
    seen: set[tuple[str, int]] = set()
    for root in roots:
        for batch, md in discover_match_dirs(root, max_slot):
            idx = build_match_index(batch, md)
            attach_progression(idx, md)
            if not idx.prog_by_cycle:
                continue
            for c in sorted(idx.support_snaps.keys()):
                snap = idx.support_snaps[c]
                if str(snap.get("play_mode", "PlayOn")) not in ("PlayOn", "play_on", ""):
                    continue
                if snap.get("ball_carrier_unum") != 9 or not snap.get("kickable_by_us"):
                    continue
                dist_g = float(snap.get("ball_carrier_dist_to_goal") or 0)
                lane = str(snap.get("ball_carrier_lane") or "")
                pos = vec_xy(snap.get("ball_carrier_pos"))
                abs_y = abs(pos[1]) if pos else 0
                if not is_wing_trap_zone(dist_g, lane, abs_y):
                    continue
                if is_trap_anchor(idx, c):
                    continue
                et = classify_entry(idx, c, c + 5)
                if "dribble" not in et:
                    continue
                fu = followup_at(idx, c)
                fu3 = fu.get(3, {})
                fu5 = fu.get(5, {})
                if not (
                    fu3.get("ball_center_hs")
                    or fu5.get("ball_center_hs")
                    or fu3.get("inside30")
                    or fu5.get("inside30")
                    or fu3.get("shoot")
                    or fu5.get("shoot")
                    or (fu3.get("ball_wing") and not (fu3.get("trap") or fu3.get("stagnant")))
                ):
                    continue
                key = (idx.match, c)
                if key in seen:
                    continue
                seen.add(key)
                mates_pos: dict[int, tuple[float, float] | None] = {}
                mate_dist: dict[int, float] = {}
                for u in (7, 8, 10, 11):
                    p = mate_pos_at(idx, u, c, idx.support_snaps)
                    mates_pos[u] = p
                    mate_dist[u] = dist(p, pos) if p and pos else -1.0
                sup = support_at_entry(idx, c)
                out.append(
                    DribbleGoodEvent(
                        batch=batch,
                        match=idx.match,
                        cycle=c,
                        p9_pos=pos,
                        mates=mates_pos,
                        mate_dist=mate_dist,
                        support={
                            "safe_fwd": sup.get("safe_fwd", 0),
                            "within_15": sup.get("within_15", 0),
                        },
                        follow=fu,
                    )
                )
    return out


def cohort_compare(
    traps: list[PassTo9Event],
    good_pass: list[PassTo9Event],
    good_dribble: list[DribbleGoodEvent],
) -> dict[str, Any]:
    def avg_dist(evs, u):
        ds = []
        for ev in evs:
            if isinstance(ev, PassTo9Event):
                m = ev.mates.get(u)
                if m and m.dist_p9 < 100:
                    ds.append(m.dist_p9)
            elif isinstance(ev, DribbleGoodEvent):
                d = ev.mate_dist.get(u, -1)
                if d >= 0:
                    ds.append(d)
        return statistics.mean(ds) if ds else -1.0

    return {
        "trap_n": len(traps),
        "good_pass_n": len(good_pass),
        "good_dribble_n": len(good_dribble),
        "trap_u8": avg_dist(traps, 8),
        "good_pass_u8": avg_dist(good_pass, 8),
        "good_drib_u8": avg_dist(good_dribble, 8),
        "trap_u10": avg_dist(traps, 10),
        "good_pass_u10": avg_dist(good_pass, 10),
        "good_drib_u10": avg_dist(good_dribble, 10),
        "trap_u11": avg_dist(traps, 11),
        "good_drib_u11": avg_dist(good_dribble, 11),
        "trap_safe_fwd": statistics.mean([ev.support_snap.get("safe_fwd", 0) for ev in traps]) if traps else 0,
        "good_pass_safe_fwd": statistics.mean([ev.support_snap.get("safe_fwd", 0) for ev in good_pass]) if good_pass else 0,
        "good_drib_safe_fwd": statistics.mean([ev.support.get("safe_fwd", 0) for ev in good_dribble]) if good_dribble else 0,
        "trap_compact15": statistics.mean([compactness(ev)["within_15"] for ev in traps]) if traps else 0,
        "good_pass_compact15": statistics.mean([compactness(ev)["within_15"] for ev in good_pass]) if good_pass else 0,
    }


def viability_verdict(pr: MacroPolicyResult, n: int) -> str:
    """Theoretical safe at shape + gap feasibility (already near macro slot)."""
    safe_cov = pr.macro_safe / n if n else 0
    gap_cov = pr.gap_le15 / n if n else 0
    if safe_cov >= VIABILITY_SAFE and gap_cov >= VIABILITY_COVER:
        return "VIÁVEL"
    if safe_cov >= VIABILITY_SAFE and gap_cov >= 0.25:
        return "MARGINAL (shape OK, gap alto)"
    if safe_cov >= 0.20:
        return "MARGINAL"
    return "NÃO VIÁVEL"


def print_report(
    roots: list[str],
    traps: list[PassTo9Event],
    good_pass: list[PassTo9Event],
    good_dribble: list[DribbleGoodEvent],
    idx_by_match: dict[str, Any],
    max_slot: int | None,
) -> str:
    lines: list[str] = []
    w = lines.append
    n = len(traps) or 1

    w("=" * 72)
    w("P9WingMacroShapeSupportDesignDryRun")
    w("=" * 72)

    w("\n## A. Código/shape analisado")
    w(CODE_SUMMARY.strip())

    w("\n## B. Cohorts analisados")
    total = sum(len(discover_match_dirs(r, max_slot)) for r in roots)
    w(f"  batches/matches: {len(roots)} roots, {total} matches")
    w(f"  trap pass_to_p9_wing_entry: **{len(traps)}**")
    w(f"  good pass_to_p9 (non-trap): **{len(good_pass)}**")
    w(f"  good p9 wing dribble entries: **{len(good_dribble)}**")
    w("  refs: p9_pre_entry_collective_support_dryrun.txt, p9_wing_trap_entry_decision_audit.txt")
    w("        p9_wing_formation_line_lag_audit.txt, p9_wing_dribble_generator_tiebreak_audit.txt")

    cmp = cohort_compare(traps, good_pass, good_dribble)
    w("\n## C. Diferença trap vs good")
    w(f"  u8 dist→p9: trap={cmp['trap_u8']:.1f}m good_pass={cmp['good_pass_u8']:.1f}m good_drib={cmp['good_drib_u8']:.1f}m")
    w(f"  u10 dist→p9: trap={cmp['trap_u10']:.1f}m good_pass={cmp['good_pass_u10']:.1f}m good_drib={cmp['good_drib_u10']:.1f}m")
    w(f"  u11 dist→p9: trap={cmp['trap_u11']:.1f}m good_drib={cmp['good_drib_u11']:.1f}m")
    w(f"  safe_fwd: trap={cmp['trap_safe_fwd']:.2f} good_pass={cmp['good_pass_safe_fwd']:.2f} good_drib={cmp['good_drib_safe_fwd']:.2f}")
    w(f"  compact ≤15m: trap={cmp['trap_compact15']:.1f} good_pass={cmp['good_pass_compact15']:.1f}")
    passers = Counter(ev.passer_unum for ev in traps)
    w(f"  trap passers: {dict(passers.most_common())}")

    w("\n## D. Por que u8/u10/u11/u7 estão fora de função")
    w("  u8: home pp_rh centralizado; mediana ~32m; 0/398 ≤15m (formation lag audit); sem regra trailer")
    w("  u10: home CF central; ~20m no pass-to-p9 trap vs ~15m good; fora half-space passável")
    w("  u11/u7: ~11m visualmente perto mas **0** passe p9→mate gerado/safe — passador não vira outlet")
    w("  safe_fwd≈0: Chain não vê opção forward; formação não compacta ball-side antes do passe")

    policies = simulate_macro_policies(traps, idx_by_match)

    def pol_line(key: str) -> None:
        p = policies[key]
        w(
            f"  {p.name}: covered={p.covered} macro_safe={p.macro_safe}/{n} ({pct(p.macro_safe, n)}) "
            f"gap≤15m={p.gap_le15}/{n} ({pct(p.gap_le15, n)}) gap_med={p.gap_med:.1f}m "
            f"phys={p.macro_phys} recycle={p.recycle_central} def_hole={p.defensive_hole} "
            f"still_no_alt={p.still_no_alt} verdict={viability_verdict(p, n)}"
        )

    w("\n## E. Policy A — u10 ball-side half-space (shape persistente)")
    pol_line("A_u10_half_space")

    w("\n## F. Policy B — u8 second-line trailer")
    pol_line("B_u8_second_line")

    w("\n## G. Policy C — passer follow-underlap (u7/u11)")
    pc = policies["C_passer_follow"]
    w(
        f"  {pc.name}: passer_events={pc.covered} macro_safe={pc.macro_safe}/{pc.covered or 1} "
        f"({pct(pc.macro_safe, pc.covered or 1)}) verdict={viability_verdict(pc, pc.covered or 1)}"
    )

    w("\n## H. Policy D — compact mini-block")
    pol_line("D_compact_block")

    w("\n## I. Policy E — conservative formation shift")
    pol_line("E_conservative_shift")

    pf = policies["F_no_viable"]
    w(f"\n## J. Policy F — no viable macro: {pf.macro_safe}/{n} ({pct(pf.macro_safe, n)}) sem safe em A/B/C")

    w("\n## K. Melhor desenho macro offline + riscos")
    ranked = sorted(
        [(k, p) for k, p in policies.items() if k != "F_no_viable"],
        key=lambda x: (-x[1].macro_safe, x[1].defensive_hole),
    )
    best_k, best_p = ranked[0]
    w(f"  melhor policy por macro_safe: **{best_p.name}** ({best_p.macro_safe}/{n} = {pct(best_p.macro_safe, n)})")
    w(f"  risco def_hole (Policy D): {policies['D_compact_block'].defensive_hole}/{n}")
    w(f"  risco lost/backward wing: Policy C lost_risk={pc.lost_risk if (pc := policies['C_passer_follow']) else 0}")
    w("  risco: bloco compacto concentra jogadores same-side; u8 trailer atrás expõe transição")

    w("\n## L. Recomendação final")
    pa = policies["A_u10_half_space"]
    pc = policies["C_passer_follow"]
    best_cov = pa.macro_safe / n
    gap_a = pa.gap_le15 / n
    if gap_a >= VIABILITY_COVER and best_cov >= VIABILITY_SAFE:
        w("  → Implementar sanity **u10 macro half-space** (shape persistente ball-side), sem Chain preference.")
    elif gap_a >= 0.25:
        w("  → **Marginal**: u10 macro shape teórico OK mas gap mediano alto — sanity formação + u10 offset.")
    else:
        w("  → **Pausar linha p9 wing**; shape teórico não alcançável pela formação actual.")
        w("  → Despriorizar p9 wing até redesign F433 ball-side compactness.")
    if pc.macro_safe > pa.macro_safe * 0.5 and pc.covered:
        w(f"  → Passer follow-underlap ajuda subset ({pc.macro_safe}/{pc.covered}) — combinar com u10 macro.")
    if policies["B_u8_second_line"].macro_safe < n * 0.10:
        w("  → **Não usar u8** como eixo (0% safe — slots backward/recycle inviáveis na distância).")
    w(f"  → Policy F: {policies['F_no_viable'].macro_safe}/{n} sem safe teórico em A/B/C — macro cobre todos.")

    w("\n## Critérios viabilidade (40% cover, 30% safe, shape persistente)")
    for key in ("A_u10_half_space", "B_u8_second_line", "C_passer_follow", "D_compact_block", "E_conservative_shift"):
        p = policies[key]
        denom = p.covered if key == "C_passer_follow" else n
        w(
            f"  {p.name}: safe={pct(p.macro_safe, denom)} cover={pct(p.covered, n)} "
            f"→ {viability_verdict(p, denom if key == 'C_passer_follow' else n)}"
        )

    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser(description="P9WingMacroShapeSupportDesignDryRun")
    p.add_argument("--roots", nargs="*", default=DEFAULT_BATCHES)
    p.add_argument("--max-slot", type=int, default=9)
    p.add_argument("--out", default="/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt")
    args = p.parse_args()

    roots = [r for r in args.roots if os.path.isdir(r)]
    traps, good_pass, idx_by_match = collect_pass_to_9_events(roots, args.max_slot)
    good_dribble = collect_dribble_good(roots, args.max_slot)
    report = print_report(roots, traps, good_pass, good_dribble, idx_by_match, args.max_slot)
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
