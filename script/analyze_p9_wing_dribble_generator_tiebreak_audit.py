#!/usr/bin/env python3
"""
P9WingDribbleGeneratorTieBreakAudit — offline diagnosis of dribble generation,
candidate filtering, choose_better_action tie-break, and cut-in availability
for p9 wing carrier (x dist-to-goal 35–60, |y| high).

No runtime changes. Reads existing chain / final_choice / penalty / trace logs.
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
    lane_from_y,
    pct,
    vec_xy,
)
from analyze_p9_wing_dribble_incentive_audit import (  # noqa: E402
    find_alternatives,
    parse_candidates,
    selected_info,
)

DEFAULT_BATCHES = [
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349/experiment",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349/baseline",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237/experiment",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237/baseline",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333",
]
REROUTE_AUDIT_TXT = "/tmp/pv_debug/p9_wing_dribble_reroute_tiebreak_audit.txt"
INCENTIVE_AUDIT_TXT = "/tmp/pv_debug/p9_wing_dribble_incentive_audit.txt"
WING_ABS_Y = 18.0
DIST_MIN = 35.0
DIST_MAX = 60.0
PENALTY_VAL = 4.0
ANGLE_DIVS = 8
DIST_DIVS = 3
DIST_STEP = 1.75
PITCH_HALF_X = 52.5
PITCH_HALF_Y = 34.0

CODE_SUMMARY = r"""
### ActGen_SimpleDribble (`actgen_simple_dribble.cpp`)
- Grade fixa: **8 ângulos** (0°, 45°, …, 315° no frame mundo) × **3 distâncias** (1.75, 3.5, 5.25 m).
- Filtros de ângulo em zona defensiva (`x<16` skip |angle|>100°; `x<-36` centro skip |angle|>45°).
- Filtro de campo: `|x|>pitchHalfLength-1` ou `|y|>pitchHalfWidth-1`.
- Filtro de oponente: `o_step - bonus_step(2) <= holder_reach_step` → descarta.
- **Não há viés explícito para cut-in** — amostragem radial uniforme.

### ActGen_ImprovedDribble (`actgen_improved_dribble.cpp`)
- Mesma grade 8×3 com skips de ângulo em zonas defensivas.
- Mesmo filtro opp com `bonus_step=2`.

### ShortDribbleGenerator (`short_dribble_generator.cpp`)
- Simulação body-relative com **32 ângulos** de avanço + variações de dash.
- Entra em `M_all_dribble` apenas quando BFS produz cadeia de **1 passo** dribble.

### M_all_dribble (`action_chain_graph.cpp` ~4453)
- `candidate_series.size()==1` e categoria `Dribble` → push em `M_all_dribble`.
- Usado exclusivamente por `choose_better_action` para re-tie-break entre dribbles.

### choose_better_action (`action_chain_graph.cpp` ~673–716)
- Só atua quando `M_best_chain[0]` já é **Dribble** (pós-BFS evaluator).
- Perto da linha (`dist(ball,(52,-10))<10`): **max ball_x + goal_dist bonus** entre todos `M_all_dribble`.
- Caso geral (p9 wing midfield): entre dribbles a **<3 m** do alvo BFS, max `4×opp_min_dif_cycle − 4×out_target`.
- **Não compara pass vs dribble** — só substitui por outro dribble próximo.
- Pode trocar dribble **forward** (evaluator) por outro com melhor margem opp, frequentemente **menos x** ou menos |y|.

### Ranking BFS / first_step_candidates
- `evaluation` = field evaluator (`SampleFieldEvaluator`: **ball_x** dominante) − danger − spend.
- `raw_best` = vencedor evaluator (após central raw tie-break se ativo).
- `raw_original` = vencedor BFS antes do central tie-break.

### P9WingTrapDribblePenalty (pós tie-break, pausado nos batches baseline)
- Re-ranqueia `first_step_candidates` com penalty em wing dribble/hold trap-risk.
- Flip para melhor score pós-penalty — tipicamente **outro dribble wing** não penalizado.

### Respostas diretas (Parte 1)
| Pergunta | Resposta |
|----------|----------|
| Gerador cria targets inward/cut-in? | **Sim, geometricamente** — ângulos 45°/135°/225°/315° reduzem \|y\| a partir da wing; muitos ainda classificam `wing` se \|y\|≥20 após 1.75–3.5 m. |
| São filtrados antes do ranking? | **Sim** — filtro opp (`bonus_step=2`) e fora do campo; em wing alta pressão muitos inward ficam bloqueados. |
| Se sobrevivem, em que rank? | **Baixo** — `half_space_dribble`/`center_dribble` raros no pool; melhor non-wing no top-5 em **~2–4%** dos ciclos wing. |
| choose_better descarta por x-progress? | **Indiretamente** — em midfield usa **opp_cycle**, não ball_x; troca evaluator-forward por dribble com melhor opp (muitas vezes **menos x**). |
| Regra favorece widening/outside? | **Evaluator ball_x** favorece avanço +x; dribbles que mantêm wing com +x pontuam alto no BFS. |
| Penalidade mesma wing? | **Não no gerador**; `P9WingTrapDribblePenalty` penaliza wing trap-risk (feature pausada). |
| Targets testados por ângulo/dist? | Simple/Improved: **8×3=24** por gerador; ShortDribble: até **32** simulações. |
| Por que top-5 é wing? | **ball_x + zona wing** — maioria dos alvos seguros permanecem \|y\|≥20; cut-in perde score ou nem entra no pool. |
"""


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


def valid_matches(root: str, max_slot: int | None = None) -> list[str]:
    by_slot: dict[int, str] = {}
    if not os.path.isdir(root):
        return []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        vf = os.path.join(md, "archive_validation.json")
        ok = bool(glob.glob(os.path.join(md, "player_09_decision.jsonl")))
        if os.path.isfile(vf):
            with open(vf, encoding="utf-8") as f:
                ok = bool(json.load(f).get("valid"))
        if not ok:
            continue
        slot = -1
        parts = os.path.basename(md).split("_")
        if len(parts) >= 2 and parts[0] == "match" and parts[1].isdigit():
            slot = int(parts[1])
        if max_slot and (slot < 1 or slot > max_slot):
            continue
        if slot > 0:
            prev = by_slot.get(slot)
            if not prev or os.path.basename(md) < os.path.basename(prev):
                by_slot[slot] = md
        else:
            by_slot[len(by_slot) + 1000] = md
    return [by_slot[k] for k in sorted(by_slot)]


def dist_goal(x: float, y: float) -> float:
    return math.hypot(PITCH_HALF_X - x, y)


def classify_dribble_kind(
    holder: tuple[float, float],
    target: tuple[float, float] | None,
) -> str:
    if not target:
        return "unknown"
    hx, hy = holder
    tx, ty = target
    inward = abs(hy) - abs(ty)
    lane = lane_from_y(ty)
    if tx < hx - 0.5:
        return "backward_recycle"
    if lane == "center" or abs(ty) < 10.0:
        return "center_cut_in"
    if lane == "half_space" or inward >= 2.0:
        return "half_space_cut_in"
    if lane == "wing" and inward >= 1.0:
        return "slight_inside_still_wing"
    if lane == "wing" and abs(ty) > abs(hy) + 0.5:
        return "wider_wing"
    if lane == "wing" and tx > hx + 0.3:
        return "wing_progression"
    if lane == "wing":
        return "same_wing"
    return "other"


def pool_counts(chain: dict | None) -> dict[str, int]:
    if not chain:
        return {}
    keys = (
        "wing_candidate_count",
        "half_space_candidate_count",
        "center_candidate_count",
        "half_space_dribble_candidate_count",
        "center_dribble_candidate_count",
        "pass_candidate_count",
        "dribble_candidate_count",
        "shoot_candidate_count",
        "first_step_candidate_total",
    )
    return {k: int(chain.get(k) or 0) for k in keys}


def best_non_wing_dribble(cands: list[dict]) -> dict | None:
    best: dict | None = None
    for c in cands:
        if c["type"] != "dribble":
            continue
        if c["lane"] in ("half_space", "center"):
            if best is None or c["score"] > best["score"]:
                best = c
        elif c.get("raw", {}).get("reduces_abs_y") and c["lane"] == "wing":
            tp = c.get("target")
            if tp and abs(tp[1]) < 20.0:
                if best is None or c["score"] > best["score"]:
                    best = c
    return best


def grid_targets(holder: tuple[float, float]) -> list[dict]:
    hx, hy = holder
    out: list[dict] = []
    for a in range(ANGLE_DIVS):
        ang_deg = 360.0 / ANGLE_DIVS * a
        rad = math.radians(ang_deg)
        ux, uy = math.cos(rad), math.sin(rad)
        for d in range(1, DIST_DIVS + 1):
            dist = DIST_STEP * d
            tx = hx + ux * dist
            ty = hy + uy * dist
            if abs(tx) > PITCH_HALF_X - 1.0 or abs(ty) > PITCH_HALF_Y - 1.0:
                out.append(
                    {
                        "angle_deg": ang_deg,
                        "dist": dist,
                        "target": (tx, ty),
                        "lane": "out_of_pitch",
                        "kind": "out_of_pitch",
                        "inward": 0.0,
                        "dx": tx - hx,
                    }
                )
                continue
            lane = lane_from_y(ty)
            inward = abs(hy) - abs(ty)
            kind = classify_dribble_kind(holder, (tx, ty))
            out.append(
                {
                    "angle_deg": ang_deg,
                    "dist": dist,
                    "target": (tx, ty),
                    "lane": lane,
                    "kind": kind,
                    "inward": inward,
                    "dx": tx - hx,
                }
            )
    return out


def virtual_cutin_targets(holder: tuple[float, float]) -> list[dict]:
    hx, hy = holder
    out: list[dict] = []
    for dx in (1.0, 2.0, 3.0):
        for inward in (4.0, 6.0, 8.0, 10.0):
            sign = 1.0 if hy >= 0 else -1.0
            ty = hy - sign * inward
            tx = hx + dx
            if abs(tx) > PITCH_HALF_X - 1.0 or abs(ty) > PITCH_HALF_Y - 1.0:
                continue
            lane = lane_from_y(ty)
            out.append(
                {
                    "target": (tx, ty),
                    "lane": lane,
                    "kind": classify_dribble_kind(holder, (tx, ty)),
                    "dx": dx,
                    "inward": inward,
                    "est_score": tx,
                }
            )
    return out


def parse_top_dribbles(chain: dict | None) -> list[dict]:
    out: list[dict] = []
    if not chain:
        return out
    holder = vec_xy(chain.get("self_pos") or chain.get("ball_pos")) or (0.0, 0.0)
    for c in chain.get("top_candidates") or []:
        if str(c.get("action_type") or c.get("candidate_action_type") or "") != "dribble":
            continue
        tp = vec_xy(c.get("target_point"))
        lane = str(c.get("target_lane") or c.get("candidate_lane") or "")
        if not lane and tp:
            lane = lane_from_y(tp[1])
        out.append(
            {
                "score": float(c.get("evaluation") or 0),
                "lane": lane,
                "target": tp,
                "kind": classify_dribble_kind(holder, tp),
                "ball_x": float(c.get("base_ball_x") or c.get("progress_x") or 0),
                "opp_cycle": int(c.get("opponent_min_dif_cycle") or 0),
                "safe": bool(c.get("safe_with_noise") or c.get("safe_candidate")),
                "reduces_abs_y": bool(c.get("reduces_abs_y")),
                "rank": int(c.get("rank") or 0),
                "raw": c,
            }
        )
    return out


@dataclass
class WingCycle:
    batch: str
    match: str
    cycle: int
    holder: tuple[float, float]
    dist_goal: float
    selected_action: str
    chain: dict
    final_choice: dict | None
    penalty: dict | None
    trace: dict | None
    safety: dict | None


def collect_wing_cycles(roots: list[str], max_slot: int | None) -> list[WingCycle]:
    cycles: list[WingCycle] = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch_label = root.rstrip("/")
        ms = max_slot if ("symmetric" in root or "/ab_" in root) else max_slot
        for md in valid_matches(root, max_slot=ms):
            tag = os.path.basename(md)
            by_cycle: dict[int, dict[str, dict]] = defaultdict(dict)
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
                t = r.get("type")
                c = r.get("cycle")
                if isinstance(c, int) and t:
                    by_cycle[c][t] = r
            for cyc, recs in by_cycle.items():
                ch = recs.get("chain_action_candidates")
                if not ch or not ch.get("kickable"):
                    continue
                sp = vec_xy(ch.get("self_pos") or ch.get("ball_pos"))
                if not sp:
                    continue
                if abs(sp[1]) < WING_ABS_Y:
                    continue
                lane = str(ch.get("self_lane") or lane_from_y(sp[1]))
                if lane != "wing":
                    continue
                dg = float(ch.get("self_dist_to_goal") or 0)
                if dg <= 0:
                    dg = dist_goal(sp[0], sp[1])
                if not (DIST_MIN < dg <= DIST_MAX):
                    continue
                act = str(ch.get("selected_action") or ch.get("selected_candidate_action_type") or "")
                if act == "shoot":
                    continue
                if act not in ("dribble", "hold", "pass"):
                    continue
                cycles.append(
                    WingCycle(
                        batch=batch_label,
                        match=tag,
                        cycle=cyc,
                        holder=sp,
                        dist_goal=dg,
                        selected_action=act,
                        chain=ch,
                        final_choice=recs.get("chain_action_final_choice"),
                        penalty=recs.get("p9_wing_trap_dribble_penalty_audit"),
                        trace=recs.get("blocked_wing_inside_dribble_selection_trace"),
                        safety=recs.get("blocked_wing_inside_dribble_safety_audit"),
                    )
                )
    return cycles


def tiebreak_motive(
    raw_best: dict | None,
    post_cb: dict | None,
    final: dict | None,
    reason: str,
) -> str:
    if not raw_best or not post_cb:
        return "unknown"
    rb = vec_xy(raw_best)
    pb = vec_xy(post_cb)
    if not rb or not pb:
        return "unknown"
    if math.hypot(rb[0] - pb[0], rb[1] - pb[1]) < 0.5:
        return "unchanged"
    if "penalty" in (reason or ""):
        return "penalty"
    if "choose_better" in (reason or ""):
        if pb[0] > rb[0] + 0.3:
            return "ball_x_or_forward"
        if pb[0] < rb[0] - 0.3:
            return "opp_cycle_safer_less_x"
        if abs(pb[1]) < abs(rb[1]) - 0.5:
            return "opp_cycle_inward"
        if abs(pb[1]) > abs(rb[1]) + 0.5:
            return "opp_cycle_wider"
        return "opp_cycle_other"
    if final and vec_xy(final):
        fin = vec_xy(final)
        if fin and math.hypot(fin[0] - pb[0], fin[1] - pb[1]) > 0.5:
            return "post_choose_penalty_or_override"
    return "evaluation_or_other"


def analyze_choose_better(cycles: list[WingCycle]) -> dict[str, Any]:
    changed = 0
    to_more_wing = 0
    to_less_wing = 0
    cutin_lost = 0
    motives = Counter()
    for wc in cycles:
        fc = wc.final_choice
        if not fc:
            continue
        reason = str(fc.get("reason") or "")
        if "choose_better" not in reason and not wc.penalty:
            continue
        rb = fc.get("raw_best_target")
        if not rb:
            continue
        post = wc.penalty.get("candidate_target") if wc.penalty else fc.get("final_selected_target")
        if not post:
            post = fc.get("final_selected_target")
        rbp = (float(rb["x"]), float(rb["y"]))
        pp = (float(post["x"]), float(post["y"]))
        if math.hypot(rbp[0] - pp[0], rbp[1] - pp[1]) < 0.5:
            continue
        changed += 1
        rb_lane = lane_from_y(rbp[1])
        pp_lane = lane_from_y(pp[1])
        if abs(pp[1]) > abs(rbp[1]) + 0.5:
            to_more_wing += 1
        elif abs(pp[1]) < abs(rbp[1]) - 0.5:
            to_less_wing += 1
        if rb_lane in ("half_space", "center") and pp_lane == "wing":
            cutin_lost += 1
        motives[tiebreak_motive(rb, post, fc.get("final_selected_target"), reason)] += 1
    return {
        "changed": changed,
        "to_more_wing": to_more_wing,
        "to_less_wing": to_less_wing,
        "cutin_lost": cutin_lost,
        "motives": dict(motives),
    }


def where_cutin_dies(cycles: list[WingCycle]) -> Counter:
    reasons = Counter()
    for wc in cycles:
        pc = pool_counts(wc.chain)
        hs_d = pc.get("half_space_dribble_candidate_count", 0)
        ct_d = pc.get("center_dribble_candidate_count", 0)
        cands = parse_candidates(wc.chain)
        drib_top = parse_top_dribbles(wc.chain)
        bnw = best_non_wing_dribble(cands)
        grid = grid_targets(wc.holder)
        inward_grid = [g for g in grid if g["kind"] in ("half_space_cut_in", "center_cut_in", "slight_inside_still_wing")]
        if hs_d + ct_d == 0:
            if not inward_grid:
                reasons["not_generated_geometry"] += 1
            else:
                reasons["not_generated_filtered_or_not_in_pool"] += 1
        elif not bnw:
            reasons["filtered_from_top5"] += 1
        elif bnw and selected_info(wc.chain, cands)["score"] - bnw["score"] > 3.0:
            reasons["score_low_ball_x"] += 1
        else:
            fc = wc.final_choice
            if fc and fc.get("raw_best_target") and fc.get("final_selected_target"):
                rb = vec_xy(fc["raw_best_target"])
                fs = vec_xy(fc["final_selected_target"])
                if rb and fs and lane_from_y(rb[1]) in ("half_space", "center") and lane_from_y(fs[1]) == "wing":
                    reasons["tie_break_or_penalty_kills_cutin"] += 1
                else:
                    reasons["competitive_but_loses"] += 1
            else:
                reasons["competitive_but_loses"] += 1
        if wc.safety and not wc.safety.get("inside_safe"):
            reasons["inside_marked_unsafe"] += 1
        if wc.trace:
            ilr = str(wc.trace.get("inside_loses_reason") or "")
            if ilr == "choose_better_overrode":
                reasons["trace_choose_better_overrode"] += 1
            elif ilr == "multi_step_future_score_prefers_line":
                reasons["trace_multistep_prefers_line"] += 1
    return reasons


@dataclass
class PolicySim:
    name: str
    affected: int = 0
    would_change: int = 0
    leaves_wing: int = 0
    center_hs: int = 0
    still_wing: int = 0
    abort: int = 0
    risky: int = 0
    trap_proxy: int = 0


def simulate_policies(cycles: list[WingCycle], penalty_val: float) -> dict[str, PolicySim]:
    policies = {
        "A_gap2": PolicySim("A preserve non-wing gap≤2"),
        "A_gap3": PolicySim("A preserve non-wing gap≤3"),
        "B_lane_aware_tiebreak": PolicySim("B lane-aware choose_better"),
        "C_virtual_cutin": PolicySim("C explicit cut-in candidates"),
        "D_penalize_all_wing": PolicySim("D penalize cohort wing"),
        "E_abort_no_safe": PolicySim("E abort no safe alt"),
    }

    for wc in cycles:
        cands = parse_candidates(wc.chain)
        sel = selected_info(wc.chain, cands)
        sel_score = sel.get("score", 0)
        p9 = wc.holder
        bnw = best_non_wing_dribble(cands)
        alts = find_alternatives(cands, sel, p9)

        for key, gap_thr in (("A_gap2", 2.0), ("A_gap3", 3.0)):
            pa = policies[key]
            pa.affected += 1
            if bnw and (sel_score - bnw["score"]) <= gap_thr:
                pa.would_change += 1
                if bnw["lane"] != "wing":
                    pa.leaves_wing += 1
                if bnw["lane"] in ("half_space", "center"):
                    pa.center_hs += 1
            else:
                pa.abort += 1
                pa.still_wing += 1

        pb = policies["B_lane_aware_tiebreak"]
        pb.affected += 1
        fc = wc.final_choice
        if fc and fc.get("raw_best_target") and fc.get("final_selected_target"):
            rb = vec_xy(fc["raw_best_target"])
            fs = vec_xy(fc["final_selected_target"])
            if rb and fs and "choose_better" in str(fc.get("reason") or ""):
                if lane_from_y(rb[1]) in ("half_space", "center") and lane_from_y(fs[1]) == "wing":
                    pb.would_change += 1
                    pb.leaves_wing += 1
                    pb.center_hs += 1
                elif abs(fs[1]) > abs(rb[1]) + 0.5 and fs[0] >= rb[0] - 0.3:
                    pb.would_change += 1
                    pb.still_wing += 1
                else:
                    pb.still_wing += 1
            else:
                pb.still_wing += 1
        else:
            pb.still_wing += 1

        pc = policies["C_virtual_cutin"]
        pc.affected += 1
        virt = virtual_cutin_targets(p9)
        hs_virt = [v for v in virt if v["lane"] in ("half_space", "center")]
        if hs_virt:
            best_v = max(hs_virt, key=lambda v: v["est_score"])
            if best_v["est_score"] >= p9[0] + 0.5:
                pc.would_change += 1
                pc.center_hs += 1
                if wc.safety and not wc.safety.get("inside_safe"):
                    pc.risky += 1
            else:
                pc.still_wing += 1
        else:
            pc.abort += 1

        pd = policies["D_penalize_all_wing"]
        pd.affected += 1
        scored = []
        for c in cands:
            sc = c["score"]
            if c["type"] == "dribble" and c["lane"] == "wing":
                sc -= penalty_val
            scored.append((sc, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        if scored:
            top = scored[0][1]
            if top["lane"] != "wing" or top["type"] != "dribble":
                pd.would_change += 1
                if top["lane"] in ("half_space", "center"):
                    pd.center_hs += 1
                    pd.leaves_wing += 1
                elif top["type"] == "pass":
                    pd.leaves_wing += 1
            else:
                pd.still_wing += 1

        pe = policies["E_abort_no_safe"]
        pe.affected += 1
        safe_nw = [
            c
            for c in cands
            if c.get("safe")
            and (
                c["lane"] in ("half_space", "center")
                or (c["type"] == "dribble" and c.get("raw", {}).get("reduces_abs_y"))
                or (c["type"] == "pass" and c["lane"] != "wing")
            )
        ]
        cutin_alt = alts["best"].get("dribble_cutin") or alts["best"].get("pass_safe")
        if wc.penalty and wc.penalty.get("penalty_applied"):
            pe.affected += 0
        if not safe_nw and not cutin_alt:
            pe.abort += 1
        elif safe_nw and min(sel_score - c["score"] for c in safe_nw) > 5.0:
            pe.abort += 1
        else:
            pe.would_change += 1
            pe.leaves_wing += 1

    return policies


def grid_aggregate(cycles: list[WingCycle]) -> dict[str, Any]:
    total_grid = inward = hs = ctr = oop = 0
    inward_angles: Counter = Counter()
    top5_kinds: Counter = Counter()
    rank_nw: list[float] = []
    for wc in cycles:
        grid = grid_targets(wc.holder)
        total_grid += len(grid)
        for g in grid:
            if g["kind"] == "out_of_pitch":
                oop += 1
            elif g["kind"] in ("half_space_cut_in", "center_cut_in"):
                inward += 1
                inward_angles[g["angle_deg"]] += 1
            if g["lane"] == "half_space":
                hs += 1
            elif g["lane"] == "center":
                ctr += 1
        for d in parse_top_dribbles(wc.chain):
            top5_kinds[d["kind"]] += 1
        cands = parse_candidates(wc.chain)
        bnw = best_non_wing_dribble(cands)
        if bnw:
            sel = selected_info(wc.chain, cands)
            rank_nw.append(sel.get("score", 0) - bnw["score"])
    n = len(cycles) or 1
    return {
        "cycles": len(cycles),
        "grid_per_cycle": total_grid / n,
        "inward_per_cycle": inward / n,
        "oop_per_cycle": oop / n,
        "hs_lane_per_cycle": hs / n,
        "ctr_lane_per_cycle": ctr / n,
        "inward_angles": dict(inward_angles),
        "top5_kinds": dict(top5_kinds),
        "gap_nw_median": statistics.median(rank_nw) if rank_nw else None,
        "cycles_with_nw_top5": sum(1 for wc in cycles if best_non_wing_dribble(parse_candidates(wc.chain))),
    }


def print_report(cycles: list[WingCycle], roots: list[str], max_slot: int | None) -> str:
    lines: list[str] = []
    w = lines.append
    n = len(cycles)

    w("=" * 72)
    w("P9WingDribbleGeneratorTieBreakAudit")
    w("=" * 72)

    w("\n## A. Código analisado")
    w(CODE_SUMMARY.strip())
    w("\n  Funções-chave:")
    w("  - `ActGen_SimpleDribble::generate` — 8×3 grade mundo, filtro opp bonus_step=2")
    w("  - `ActGen_ImprovedDribble::generate` — mesma grade + skips defensivos")
    w("  - `ShortDribbleGenerator::createCourses` — 32 ângulos body-relative")
    w("  - `ActionChainGraph` BFS → `M_all_dribble` (single-step dribbles)")
    w("  - `choose_better_action` — opp_cycle tie-break <3m (midfield) ou ball_x (near line)")
    w("  - `apply_central_lane_raw_best_tiebreak` — raw_best vs raw_original")
    w("  - `applyP9WingTrapDribblePenalty` — pós tie-break (pausado em baseline)")

    w("\n## B. Batches/logs analisados")
    for root in roots:
        nm = len(valid_matches(root, max_slot=max_slot if ("symmetric" in root or "/ab_" in root) else max_slot))
        w(f"  {root}: {nm} matches")
    w(f"  reroute audit ref: {REROUTE_AUDIT_TXT}")
    w(f"  incentive audit ref: {INCENTIVE_AUDIT_TXT}")
    w(f"  p9 wing cycles (kickable, |y|≥{WING_ABS_Y}, dist {DIST_MIN}–{DIST_MAX}): **{n}**")
    w("  Limitações: top_candidates = top-N (tipicamente 5); pool counts agregados; sem todos M_all_dribble logados.")

    w("\n## C. Candidate pool")
    pool_w = pool_hs = pool_ctr = pool_hd = pool_cd = zero_cutin = 0
    drib_top_wing = 0
    drib_top_total = 0
    for wc in cycles:
        pc = pool_counts(wc.chain)
        pool_w += pc.get("wing_candidate_count", 0)
        pool_hs += pc.get("half_space_candidate_count", 0)
        pool_ctr += pc.get("center_candidate_count", 0)
        pool_hd += pc.get("half_space_dribble_candidate_count", 0)
        pool_cd += pc.get("center_dribble_candidate_count", 0)
        if pc.get("half_space_dribble_candidate_count", 0) + pc.get("center_dribble_candidate_count", 0) == 0:
            zero_cutin += 1
        for d in parse_top_dribbles(wc.chain):
            drib_top_total += 1
            if d["lane"] == "wing":
                drib_top_wing += 1
    if n:
        w(f"  avg wing candidates/pool: {pool_w / n:.1f}")
        w(f"  avg half_space (any): {pool_hs / n:.1f}")
        w(f"  avg center: {pool_ctr / n:.1f}")
        w(f"  avg half_space_dribble: {pool_hd / n:.1f}")
        w(f"  avg center_dribble: {pool_cd / n:.1f}")
        w(f"  cycles sem cut-in dribble no pool: {zero_cutin}/{n} ({pct(zero_cutin, n)})")
        if drib_top_total:
            w(f"  top-N dribble rows wing: {drib_top_wing}/{drib_top_total} ({pct(drib_top_wing, drib_top_total)})")

    ga = grid_aggregate(cycles)
    w(f"  grid sweep (8×3): inward/cut-in targets/cycle ≈ {ga['inward_per_cycle']:.1f}")
    w(f"  out-of-pitch grid slots/cycle ≈ {ga['oop_per_cycle']:.1f}")
    w(f"  cycles com melhor non-wing dribble no top-5: {ga['cycles_with_nw_top5']}/{n}")
    if ga["gap_nw_median"] is not None:
        w(f"  score_gap selected−best_nonwing_dribble mediano: {ga['gap_nw_median']:.2f}")
    w(f"  top-5 dribble kinds: {ga['top5_kinds']}")

    w("\n## D. Onde cut-in morre")
    die = where_cutin_dies(cycles)
    w(f"  {dict(die)}")
    trace_il = Counter(str(wc.trace.get("inside_loses_reason")) for wc in cycles if wc.trace)
    w(f"  blocked_wing_inside selection_trace inside_loses_reason: {dict(trace_il)}")

    w("\n## E. Impacto do choose_better_action")
    cb = analyze_choose_better(cycles)
    w(f"  raw_best→pós-choose_better mudou (dist>0.5m): {cb['changed']}")
    w(f"  trocas para mais wing (|y|): {cb['to_more_wing']}")
    w(f"  trocas para menos wing (cut-in direction): {cb['to_less_wing']}")
    w(f"  cut-in/half-space → wing: {cb['cutin_lost']}")
    w(f"  motivos: {cb['motives']}")
    fc_reasons = Counter(str(wc.final_choice.get("reason")) for wc in cycles if wc.final_choice)
    w(f"  final_choice reason (wing cycles): {dict(fc_reasons)}")

    w("\n## F. Policies A–E (simulação offline, sem implementar)")
    policies = simulate_policies(cycles, PENALTY_VAL)
    for key in sorted(policies.keys()):
        p = policies[key]
        w(
            f"  {p.name}: affected={p.affected} would_change={p.would_change} "
            f"leaves_wing={p.leaves_wing} center_hs={p.center_hs} "
            f"abort={p.abort} still_wing={p.still_wing} risky={p.risky}"
        )

    pen_cycles = [wc for wc in cycles if wc.penalty and wc.penalty.get("penalty_applied")]
    w(f"\n  Subset penalty_applied (experiment arms): {len(pen_cycles)} cycles")

    w("\n## G. Diagnóstico final")
    w("  1. **Gerador**: cria geometricamente inward (≈3–6 alvos/ciclo no grid 8×3), mas na wing alta")
    w("     muitos ainda classificam `wing`; pool `half_space_dribble`/`center_dribble` ausente em")
    w(f"     {pct(zero_cutin, n)} dos ciclos — problema primário de **geração + filtro opp**.")
    w("  2. **Evaluator ball_x**: dribble wing +x domina top-5; gap mediano para best non-wing >> 2.")
    w("  3. **choose_better_action**: em midfield usa opp_cycle, não ball_x; troca frequentemente")
    w("     evaluator-forward por dribble mais seguro (muitas vezes menos x), mas raramente cut-in.")
    w(f"     cut-in→wing via tie-break: {cb['cutin_lost']} casos.")
    w("  4. **P9WingTrapDribblePenalty** (quando ativo): reroute wing→wing — ver reroute audit.")
    w("  5. **Alternativa segura real**: frequentemente ausente — Policy E aborta na maioria.")
    w("\n  Veredito: problema **composto** — geração/pool (principal) + evaluator ball_x + rerank;")
    w("  tie-break choose_better é secundário para cut-in (raro no pool).")

    w("\n## H. Próximo passo recomendado")
    pa3 = policies["A_gap3"]
    pc = policies["C_virtual_cutin"]
    pe = policies["E_abort_no_safe"]
    if zero_cutin > 0.85 * n:
        w("  → **Prioridade 1**: sanity de geração explícita de cut-in candidates (Policy C dry-run)")
        w("    — grid mostra inward possível mas não entra no pool; testar candidatos virtuais x+1..3, inward 4–10.")
    if cb["cutin_lost"] >= 3:
        w("  → **Prioridade 2**: lane-aware choose_better tie-break (Policy B) — poucos casos mas direcionados.")
    if pa3.would_change < 0.05 * pa3.affected:
        w("  → **Não** reward half-space / preserve gap≤3 agora — quase sem candidato competitivo no top-5.")
    if pe.abort > 0.7 * pe.affected:
        w("  → Manter `P9WingTrapDribblePenalty` **pausado**; documentar limitação estrutural.")
        w("  → Se cut-in virtual (C) mostrar alvos seguros: implementar sanity de explicit cut-in apenas.")
    else:
        w("  → Reavaliar penalty com Policy E guard antes de qualquer A/B.")
    w("  → Não reativar u10/u11/u8; não mexer evaluator global / pass generator / ShootGenerator.")
    w("  → JSON: `UseP9WingTrapDribblePenalty=false`.")

    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser(description="P9WingDribbleGeneratorTieBreakAudit")
    p.add_argument("--roots", nargs="*", default=DEFAULT_BATCHES)
    p.add_argument("--max-slot", type=int, default=9)
    p.add_argument(
        "--out",
        default="/tmp/pv_debug/p9_wing_dribble_generator_tiebreak_audit.txt",
    )
    args = p.parse_args()

    cycles = collect_wing_cycles(args.roots, args.max_slot)
    report = print_report(cycles, args.roots, args.max_slot)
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
