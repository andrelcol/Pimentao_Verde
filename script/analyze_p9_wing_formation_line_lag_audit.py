#!/usr/bin/env python3
"""
P9WingFormationLineLagAudit — why u8 stays ~33m behind when p9 advances on wing.

Offline only: code-path summary + log replay + virtual line policies A–E.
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
from analyze_p9_wing_collective_support_line_dryrun import (  # noqa: E402
    DEFAULT_BATCHES,
    MAX_U8_SPEED,
    MIN_P9_PASS,
    MAX_P9_PASS,
    HEAVY_MARK,
    MAX_PASS_ANGLE,
    MARK_OK as COL_MARK_OK,
    compute_p9_slot,
    inward_y,
    clamp_pos,
    ball_toward,
    pass_direction,
    mark_proxy,
    discover_batches,
    filter_collective_events,
    insufficient_support,
    wing_trap_outcome,
)

LOOKBACK = (10, 8, 5, 3, 1)
GOAL_X = 52.5

CODE_SUMMARY = """
## Fluxo de movimento sem bola (u8)

1. `Bhv_BasicMove::execute` → `target_point = Strategy::i().getPosition(unum)` (`bhv_basic_move.cpp`).
2. Se não intercept/tackle/defesa: `pimentao_verde_offensive_move::execute` (`bhv_offensive_move.cpp`).
3. `Strategy::updatePosition` recalcula `M_positions[]` via `Formation::getPositions(ball_inertia)` (`strategy.cpp`).
4. u8 é `PostLine::half` na formação Helios/F433 (`strategy.cpp` tmLine).
5. Offside clamp reduz `M_positions[unum].x` para todos, incluindo u8.
6. **Advanced offensive support** altera target só para u10/u11 (`strategy.cpp`, flags pausadas).
7. **P9 presupport / u11 escape / half-space** alteram target só u10/u11 (`bhv_offensive_move.cpp`).
8. **v2SupportPlayers** inclui u9–u11, **exclui u8** (`bhv_offensive_move.cpp`).
9. **bhv_scape::can_scape** exige `PostLine::forward` → u8 **nunca** entra em scape (`bhv_scape.cpp:44`).
10. **pers_scap** só u9 ou u11 com bola de u9/u7 → u8 excluído (`bhv_offensive_move.cpp:2284`).
11. u8 segue unmark/scape_voronoi se habilitado, senão `GoToPoint(formation_home)`.
12. Dash power para half: stamina gates conservadores até ball.x>30 (`bhv_offensive_move.cpp:2221`).

## Target base u8 vs bola/p9

- Target = interpolação Delaunay da formação ofensiva (`formations-dt/F433_offense-formation.conf`) na posição **inércia da bola**.
- Ex.: bola wing x≈32 y=34 → home u8 x≈28 y≈26; p9 na mesma amostra x≈43 → **u8 ~15m atrás em x** só pela formação.
- u8 y fica **central/half-space** enquanto p9 está na wing → distância euclidiana sobe para ~25–35m.
- Não há regra que puxa u8 para p9/bola; só formação + unmark local.

## Por que ~33m na prática

- u8 **behind** mediana x_diff ≈ -10m vs p9, pass_distance mediana ≈ 33m (logs).
- 0/398 dentro de 15m: linha de meio não compacta com avanço wing do 9.
- Scape desligado (half); suporte avançado/p9 só nos forwards; unmark não compensa gap estrutural.
"""


@dataclass
class LookbackU8:
    cycle: int
    delta: int
    pos: tuple[float, float] | None = None
    dist_p9: float = -1.0
    dist_useful: float = -1.0
    x_diff: float = 0.0
    lane: str = ""
    rel: str = ""


@dataclass
class LineEvent:
    event: WingAdvanceEvent
    u8: MateCompanion | None = None
    lookbacks: list[LookbackU8] = field(default_factory=list)
    line_x_med: float = 0.0
    within_15: int = 0
    within_22: int = 0
    within_30: int = 0
    behind: int = 0
    avg_x_gap: float = 0.0
    snap_median_attack_x: float = 0.0


@dataclass
class PolicyResult:
    name: str
    events: int = 0
    reach_h0_le8: int = 0
    reach_h0_le5: int = 0
    reach_h3_le8: int = 0
    safe_proxy: int = 0
    phys: int = 0
    leaves_wing: int = 0
    too_far_fixed: int = 0
    useful_support: int = 0


def index_snaps_by_cycle(snaps: list[dict]) -> dict[int, dict]:
    return {int(s["cycle"]): s for s in snaps if isinstance(s.get("cycle"), int)}


def tm_at_cycle(snap: dict | None, unum: int) -> dict | None:
    if not snap:
        return None
    for t in snap.get("teammates") or []:
        if int(t.get("unum", 0)) == unum:
            return t
    return None


def load_all_events(batches: list[str]) -> tuple[list[WingAdvanceEvent], list[LineEvent], dict[str, int]]:
    all_raw: list[WingAdvanceEvent] = []
    batch_counts: dict[str, int] = Counter()
    snap_cache: dict[str, dict[int, dict]] = {}

    for batch in batches:
        if not os.path.isdir(batch):
            continue
        label = os.path.basename(batch.rstrip("/"))
        for md in sorted(glob.glob(os.path.join(batch, "match_*"))):
            sup_path = os.path.join(md, "support_analysis.jsonl")
            if not os.path.isfile(sup_path):
                continue
            idx = load_match_index(md, label)
            evs = build_events(idx)
            all_raw.extend(evs)
            batch_counts[label] += len(evs)
            snap_cache[md] = index_snaps_by_cycle(idx["snaps"])

    filtered = filter_collective_events(all_raw)
    line_events: list[LineEvent] = []

    for ev in filtered:
        md = None
        for batch in batches:
            for candidate in glob.glob(os.path.join(batch, "match_*")):
                if ev.match in candidate:
                    md = candidate
                    break
        snaps_by = snap_cache.get(md or "", {})
        snap_h0 = snaps_by.get(ev.cycle)

        le = LineEvent(event=ev, u8=ev.mates.get(8))
        if snap_h0:
            le.avg_x_gap = float(snap_h0.get("average_x_gap_from_carrier_to_support_line") or 0)
            le.snap_median_attack_x = float(
                snap_h0.get("team_attacking_line_median_attackers_x")
                or snap_h0.get("team_attacking_line_median_teammate_x")
                or 0
            )
            xs: list[float] = []
            for unum in FOCUS:
                tm = tm_at_cycle(snap_h0, unum)
                if not tm:
                    continue
                pos = vec_xy(tm.get("pos"))
                pd = float(tm.get("pass_distance", 999))
                if pd <= 15:
                    le.within_15 += 1
                if pd <= 22:
                    le.within_22 += 1
                if pd <= 30:
                    le.within_30 += 1
                if float(tm.get("x_diff_from_carrier", 0)) < -1.0:
                    le.behind += 1
                if pos:
                    xs.append(pos[0])
            if xs:
                le.line_x_med = statistics.median(xs)

        p9 = ev.p9_pos
        useful = useful_support_point(p9, ev.p9_lane) if p9 else None
        for delta in LOOKBACK:
            snap = snaps_by.get(ev.cycle - delta)
            tm8 = tm_at_cycle(snap, 8)
            lb = LookbackU8(cycle=ev.cycle, delta=delta)
            if tm8:
                lb.pos = vec_xy(tm8.get("pos"))
                lb.dist_p9 = float(tm8.get("pass_distance", -1))
                lb.x_diff = float(tm8.get("x_diff_from_carrier", 0))
                lb.lane = str(tm8.get("lane", ""))
                lb.rel = rel_pos(lb.x_diff)
                if lb.pos and useful:
                    lb.dist_useful = dist(lb.pos, useful)
            le.lookbacks.append(lb)
        line_events.append(le)

    return filtered, line_events, dict(batch_counts)


def eval_policy_slot(
    u8_pos: tuple[float, float],
    slot: tuple[float, float],
    p9: tuple[float, float],
    ball: tuple[float, float],
    mark: float,
) -> dict[str, Any]:
    shift = dist(u8_pos, slot)
    reach = shift / MAX_U8_SPEED
    pass_dx = slot[0] - ball[0]
    pass_dy = slot[1] - ball[1]
    lateral_bad = abs(pass_dy) > abs(pass_dx) + 1.0 and pass_dx < 1.5
    backward = pass_dx < -0.5
    dist_p9 = dist(p9, slot)
    angle = abs(math.degrees(math.atan2(pass_dy, pass_dx))) if abs(pass_dx) + abs(pass_dy) > 1e-6 else 0.0
    leaves_wing = lane_from_y(slot[1]) in ("half_space", "center", "central_lane")
    phys = (
        not backward
        and ball_toward(ball, slot)
        and not lateral_bad
        and angle <= MAX_PASS_ANGLE
        and MIN_P9_PASS <= dist_p9 <= MAX_P9_PASS
        and reach <= 10.0
    )
    safe = phys and mark >= HEAVY_MARK and reach <= 8.0
    return {
        "reach": reach,
        "shift": shift,
        "safe": safe,
        "phys": phys,
        "leaves_wing": leaves_wing,
        "dist_p9": dist_p9,
    }


def policy_a_slot(p9: tuple[float, float], inward: float = 12.0) -> tuple[float, float]:
    return compute_p9_slot(p9, -8.0, inward)


def policy_b_slot(p9: tuple[float, float], ball: tuple[float, float], inward: float = 12.0) -> tuple[float, float]:
    x = ball[0] - 6.0
    y = inward_y(p9[1], inward)
    return clamp_pos(x, y)


def policy_c_block(p9: tuple[float, float]) -> dict[int, tuple[float, float]]:
    return {
        11: compute_p9_slot(p9, 3.0, 8.0),
        8: compute_p9_slot(p9, -8.0, 12.0),
        10: compute_p9_slot(p9, 2.0, 10.0),
    }


def policy_d_slot(p9: tuple[float, float], formation_x: float, offset: float, inward: float = 12.0) -> tuple[float, float]:
    x = formation_x + offset
    y = inward_y(p9[1], inward)
    return clamp_pos(x, y)


def policy_e_slot(p9: tuple[float, float], ball: tuple[float, float], inward: float = 12.0) -> tuple[float, float]:
    x = min(p9[0] - 2.0, ball[0] + 2.0)
    y = inward_y(p9[1], inward)
    return clamp_pos(x, y)


def simulate_policies(line_events: list[LineEvent]) -> dict[str, PolicyResult]:
    policies = {
        "A_line_step_early": PolicyResult("A_line_step_early"),
        "B_second_wave": PolicyResult("B_second_wave"),
        "C_compact_block": PolicyResult("C_compact_block"),
        "D_form_offset_8": PolicyResult("D_form_offset_+8m"),
        "D_form_offset_10": PolicyResult("D_form_offset_+10m"),
        "E_line_step": PolicyResult("E_line_step"),
    }

    for le in line_events:
        ev = le.event
        p9 = ev.p9_pos
        ball = ev.ball_pos or p9
        u8 = ev.mates.get(8)
        if not p9 or not u8 or not u8.pos:
            continue
        mark = u8.mark_dist

        slots = {
            "A_line_step_early": policy_a_slot(p9),
            "B_second_wave": policy_b_slot(p9, ball),
            "E_line_step": policy_e_slot(p9, ball),
        }
        form_x = u8.pos[0] - float(
            next((lb.x_diff for lb in le.lookbacks if lb.delta == 1), 0.0)
        ) if u8.pos else p9[0] - 10.0
        slots["D_form_offset_8"] = policy_d_slot(p9, form_x, 8.0)
        slots["D_form_offset_10"] = policy_d_slot(p9, form_x, 10.0)

        for name, slot in slots.items():
            pr = policies[name]
            pr.events += 1
            m = eval_policy_slot(u8.pos, slot, p9, ball, mark)
            if u8.dist_p9 > 25:
                pr.too_far_fixed += 1
            if m["reach"] <= 8:
                pr.reach_h0_le8 += 1
            if m["reach"] <= 5:
                pr.reach_h0_le5 += 1
            if m["reach"] <= 8 + 3 / MAX_U8_SPEED:
                pr.reach_h3_le8 += 1
            if m["safe"]:
                pr.safe_proxy += 1
            if m["phys"]:
                pr.phys += 1
            if m["leaves_wing"]:
                pr.leaves_wing += 1
            if m["dist_p9"] <= 22 and m["leaves_wing"]:
                pr.useful_support += 1

        # Policy C — u8 slot only for reach compare
        pr = policies["C_compact_block"]
        pr.events += 1
        slot = policy_c_block(p9)[8]
        m = eval_policy_slot(u8.pos, slot, p9, ball, mark)
        if u8.dist_p9 > 25:
            pr.too_far_fixed += 1
        if m["reach"] <= 8:
            pr.reach_h0_le8 += 1
        if m["safe"]:
            pr.safe_proxy += 1
        if m["dist_p9"] <= 22 and m["leaves_wing"]:
            pr.useful_support += 1

        # Lookback triggers: if policy activated at T-10 with u8 pos then
        for pname, slot_fn, trigger_delta in (
            ("A_line_step_early", lambda: policy_a_slot(p9), 10),
            ("B_second_wave", lambda: policy_b_slot(p9, ball), 8),
        ):
            lb = next((x for x in le.lookbacks if x.delta == trigger_delta), None)
            if not lb or not lb.pos:
                continue
            m = eval_policy_slot(lb.pos, slot_fn(), p9, ball, mark)
            # counted separately via reach at h0 from early pos — aggregate in policy via reach_h3 proxy
            if m["reach"] <= 8 + trigger_delta / MAX_U8_SPEED:
                policies[pname].reach_h3_le8 += 1

    return policies


def print_report(
    batches: list[str],
    raw_count: int,
    events: list[WingAdvanceEvent],
    line_events: list[LineEvent],
    batch_counts: dict[str, int],
    policies: dict[str, PolicyResult],
) -> str:
    lines: list[str] = []
    w = lines.append

    w("=" * 72)
    w("P9WingFormationLineLagAudit")
    w("=" * 72)

    w("\nA. Código analisado")
    w(CODE_SUMMARY.strip())

    w("\nB. Logs analisados")
    w(f"  batches: {len(batches)}")
    for b, n in sorted(batch_counts.items()):
        w(f"    {b}: {n} raw wing events")
    w(f"  raw wing events: {raw_count}")
    w(f"  filtered collective events: {len(events)}")
    if events:
        w(f"  p9 actions: {dict(Counter(e.p9_action for e in events))}")
        fu3 = [e.followup.get(3, {}) for e in events if e.followup.get(3)]
        w(
            f"  follow-up +3 wing/trap/stagnant: "
            f"{pct(sum(1 for r in fu3 if r.get('ball_wing')), len(fu3))}/"
            f"{pct(sum(1 for r in fu3 if r.get('trap')), len(fu3))}/"
            f"{pct(sum(1 for r in fu3 if r.get('stagnant')), len(fu3))}"
        )

    u8_mates = [le.u8 for le in line_events if le.u8]
    n = len(u8_mates) or 1
    pdists = [m.dist_p9 for m in u8_mates if m.dist_p9 < 900]
    useful_d = [m.useful_support_dist for m in u8_mates if m.useful_support_dist >= 0]

    w("\nC. Diagnóstico do u8")
    w(f"  distância u8→p9 mediana: {statistics.median(pdists):.1f}m" if pdists else "  n/a")
    w(f"  distância ao ponto útil mediana: {statistics.median(useful_d):.1f}m" if useful_d else "  n/a")
    w(f"  ≤15m do p9: {sum(1 for m in u8_mates if m.dist_p9 <= 15)}/{n}")
    w(f"  lane: {dict(Counter(m.lane for m in u8_mates))}")
    w(f"  rel: {dict(Counter(m.rel for m in u8_mates))}")
    w(f"  pass gen/safe/sel: {sum(1 for m in u8_mates if m.pass_generated)}/"
      f"{sum(1 for m in u8_mates if m.pass_safe)}/"
      f"{sum(1 for m in u8_mates if m.pass_selected)}")
    w(f"  too_far (>25m): {sum(1 for m in u8_mates if m.too_far)}/{n}")
    w(f"  too_behind: {sum(1 for m in u8_mates if m.too_behind)}/{n}")

    w("\n  Reach lookback (dist útil mediana por delta):")
    for delta in LOOKBACK:
        ds = [lb.dist_useful for le in line_events for lb in le.lookbacks if lb.delta == delta and lb.dist_useful >= 0]
        pd = [lb.dist_p9 for le in line_events for lb in le.lookbacks if lb.delta == delta and lb.dist_p9 >= 0]
        if ds:
            w(f"    T-{delta}: dist_useful med={statistics.median(ds):.1f}m  dist_p9 med={statistics.median(pd):.1f}m")

    w("\nD. Diagnóstico da linha")
    w(f"  compact ≤15m (u7/8/10/11): med={statistics.median(le.within_15 for le in line_events):.0f}/4")
    w(f"  compact ≤22m: med={statistics.median(le.within_22 for le in line_events):.0f}/4")
    w(f"  behind count (focus): med={statistics.median(le.behind for le in line_events):.0f}/4")
    if line_events:
        w(f"  avg_x_gap support line med={statistics.median(le.avg_x_gap for le in line_events):.1f}m")
    for unum in FOCUS:
        ms = [e.mates[unum] for e in events if unum in e.mates]
        if not ms:
            continue
        w(
            f"  u{unum}: near≤15m={sum(1 for m in ms if m.dist_p9 <= NEARBY_M)}/{len(ms)} "
            f"gen={sum(1 for m in ms if m.pass_generated)} safe={sum(1 for m in ms if m.pass_safe)} "
            f"dist_med={statistics.median(m.dist_p9 for m in ms):.1f}m"
        )

    w("\nE. Policies A–E (virtual, posição u8 @ h0)")
    for key in ("A_line_step_early", "B_second_wave", "C_compact_block", "D_form_offset_8", "D_form_offset_10", "E_line_step"):
        pr = policies[key]
        ne = pr.events or 1
        w(
            f"  {pr.name}: reach≤8={pct(pr.reach_h0_le8, ne)} reach≤5={pct(pr.reach_h0_le5, ne)} "
            f"safe={pct(pr.safe_proxy, ne)} phys={pct(pr.phys, ne)} leaves_wing={pct(pr.leaves_wing, ne)} "
            f"would_fix_too_far={pct(pr.too_far_fixed, ne)} useful_central={pct(pr.useful_support, ne)} "
            f"reach_h3_proxy={pct(pr.reach_h3_le8, ne)}"
        )

    w("\nF. Melhor hipótese de implementação futura")
    best = max(policies.values(), key=lambda p: (p.safe_proxy, p.reach_h0_le8, p.useful_support))
    if best.safe_proxy > 0:
        w(f"  Trigger/slot promissor: {best.name} (safe={best.safe_proxy})")
    elif best.reach_h0_le8 > len(events) * 0.2:
        w(f"  Slot melhora reach mas não safe: {best.name} — precisa antecipação + linha subir")
    else:
        w("  Nenhuma policy atinge safe_proxy; gap é posição real + timing, não só slot.")

    w("\nG. Recomendação")
    if best.safe_proxy >= len(events) * 0.1:
        w("  → Próximo: sanity u8 pre-support (Policy A/B), sem preference/scoring.")
    elif best.reach_h0_le8 >= len(events) * 0.15:
        w("  → Próximo: design compact offensive block (Policy C) + trigger T-8 wing progression.")
    elif policies["D_form_offset_10"].reach_h0_le8 > policies["A_line_step_early"].reach_h0_le8:
        w("  → Próximo: experimento formation offset +5/+8/+10 quando ball.x>35 (Policy D), ainda sem u8 slot.")
    else:
        w("  → Pausar coletivo u8; abrir P9WingDribbleIncentiveAudit — reach inviável mesmo virtual.")
    w("  → Manter u10/u11 pausados; não reativar preference/scoring/Chain.")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="P9WingFormationLineLagAudit")
    parser.add_argument("--batches", nargs="*", default=DEFAULT_BATCHES)
    parser.add_argument("--root", default=DEFAULT_ROOT)
    parser.add_argument("-o", "--output", default="")
    parser.add_argument("--doc", default="")
    args = parser.parse_args()

    batches = discover_batches(args.batches, args.root)

    events, line_events, batch_counts = load_all_events(batches)
    raw_total = sum(batch_counts.values())
    policies = simulate_policies(line_events)
    report = print_report(batches, raw_total, events, line_events, batch_counts, policies)
    print(report)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"\nReport saved: {args.output}", file=sys.stderr)

    if args.doc:
        os.makedirs(os.path.dirname(args.doc), exist_ok=True)
        with open(args.doc, "w", encoding="utf-8") as f:
            f.write("# P9 Wing Formation Line Lag Audit\n\n")
            f.write("Diagnóstico offline — por que u8 fica ~33m atrás quando p9 avança na wing.\n\n")
            f.write("Gerado por `script/analyze_p9_wing_formation_line_lag_audit.py`.\n\n")
            f.write("```text\n")
            f.write(report)
            f.write("\n```\n")
        print(f"Doc saved: {args.doc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
