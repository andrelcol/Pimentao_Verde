#!/usr/bin/env python3
"""
P9WingDribbleRerouteTieBreakAudit — offline diagnosis of wing→wing reroutes
when P9WingTrapDribblePenalty flips a penalized wing dribble/hold.

No runtime changes. Reads existing penalty/chain logs only.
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
    build_events,
    lane_from_y,
    load_match_index,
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
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237/experiment",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333",
]
INCENTIVE_AUDIT_TXT = "/tmp/pv_debug/p9_wing_dribble_incentive_audit.txt"
PENALTY_VALUE_DEFAULT = 4.0
PENALTY_MAX = 6.0
HORIZONS = (1, 3, 5, 10)

CODE_SUMMARY = """
## Ordem de seleção (p9 kickable)

1. `ActionChainGraph::calculateResultBestFirstSearch` — gera `M_first_step_candidates` e escolhe `M_best_chain` por `evaluation` (field evaluator + danger/spend).
2. `applyPassTo9TrapRiskPenalty` — **off** nos batches analisados.
3. `choose_better_action()` — se dribble, re-tie-break entre `M_all_dribble`:
   - perto da linha (`dist(52,-10)<10`): **max ball_x + goal_dist bonus**;
   - caso geral: **max 4×opp_cycle − 4×out_target** entre dribbles a <3m do alvo atual.
4. `applyP9WingTrapDribblePenalty` — **depois** do tie-break:
   - penaliza candidatos dribble/hold que **mantêm wing** + trap risk;
   - re-ranqueia **todos** `first_step_candidates` pelo score pós-penalty;
   - flip só se selected era wing dribble/hold penalizado e alternativa tem score **estritamente maior** pós-penalty.

## Geração de dribbles

- `ActGen_SimpleDribble` / `ShortDribbleGenerator`: grade 8 ângulos × distâncias — amostra radial, **não** prioriza cut-in.
- `ActGen_ImprovedDribble`: 8 ângulos × 2 distâncias, faixas forward-ish.
- Com p9 na wing (|y|>20), a maioria dos alvos simulados permanece em `wing` lane.

## Respostas diretas

| Pergunta | Resposta |
|----------|----------|
| Pool contém cut-in/half-space? | **Às vezes** no pool total (`half_space_dribble_candidate_count>0`), mas **raro** no top-5 e **0** na maioria dos ciclos penalizados. |
| Se contém, por que perde? | **ball_x / evaluation** — dribble wing avançado pontua mais; passes safe costumam ser laterais/back. |
| Se não contém? | **Geração + zona wing** — amostragem radial mantém |y| alto. |
| Penalty só troca wing→wing? | **Sim** — alternativa típica é outro dribble wing **não penalizado** ou com x maior / trap_risk menor. |
| Onde corrigir? | **Policy A/B** (bloquear wing→wing reroute ou penalizar todos wing dribbles do cohort); ou **geração** de cut-in; tie-break x **antes** da penalty favorece wing. |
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


def lane_from_target(t: dict | None) -> str:
    if not t or "y" not in t:
        return "unknown"
    return lane_from_y(float(t.get("y", 0)))


def valid_matches(root: str, max_slot: int | None = None) -> list[str]:
    by_slot: dict[int, str] = {}
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        vf = os.path.join(md, "archive_validation.json")
        ok = False
        if os.path.isfile(vf):
            with open(vf, encoding="utf-8") as f:
                ok = bool(json.load(f).get("valid"))
        elif glob.glob(os.path.join(md, "player_09_decision.jsonl")):
            ok = True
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


def load_chain_by_cycle(match_dir: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl")):
        if r.get("type") == "chain_action_candidates" and isinstance(r.get("cycle"), int):
            out[int(r["cycle"])] = r
    return out


def load_penalty_rows(root: str, max_slot: int | None = 9) -> list[dict]:
    rows: list[dict] = []
    for md in valid_matches(root, max_slot=max_slot):
        rows.extend(
            r
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
            if r.get("type") == "p9_wing_trap_dribble_penalty_audit"
        )
    by: dict[tuple[str, int], dict] = {}
    for r in rows:
        key = (r.get("_match", ""), int(r.get("cycle", -1)))
        if key[1] < 0:
            continue
        prev = by.get(key)
        if not prev or (r.get("followup_after_3") and not prev.get("followup_after_3")):
            by[key] = r
    return list(by.values())


def classify_flip(ev: dict) -> str:
    if not ev.get("flipped"):
        return "no_flip"
    ft = str(ev.get("flip_to") or ev.get("selected_after") or "")
    alt = ev.get("alternative_target") or {}
    before = ev.get("candidate_target") or {}
    alt_lane = lane_from_target(alt)
    if ft == "pass":
        return "wing_to_pass"
    if ft == "hold":
        return "wing_to_hold"
    if ft == "dribble":
        if alt_lane == "half_space":
            return "wing_to_half_space"
        if alt_lane == "center":
            return "wing_to_center"
        if alt_lane == "wing":
            bx, by = float(before.get("x", 0)), float(before.get("y", 0))
            ax, ay = float(alt.get("x", 0)), float(alt.get("y", 0))
            if abs(ay) + 1.5 < abs(by):
                return "wing_to_slightly_inside_but_still_wing"
            if abs(ay) > abs(by) + 0.5:
                return "wing_to_wider_wing"
            if ax > bx + 0.3:
                return "wing_to_same_wing_progression"
            if math.hypot(ax - bx, ay - by) < 1.0:
                return "no_real_change"
            return "wing_to_dribble_wing_other"
    return "other"


def followup_from_penalty(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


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


def best_non_wing(cands: list[dict]) -> dict | None:
    best: dict | None = None
    for c in cands:
        if c["lane"] in ("center", "half_space") or (
            c["type"] == "pass" and c["lane"] != "wing"
        ):
            if best is None or c["score"] > best["score"]:
                best = c
        elif c["type"] == "dribble" and c["lane"] in ("center", "half_space"):
            if best is None or c["score"] > best["score"]:
                best = c
        elif c["type"] == "pass" and c.get("safe"):
            tp = c.get("target")
            if tp and tp[0] >= 0 and c["lane"] != "wing":
                if best is None or c["score"] > best["score"]:
                    best = c
    return best


def rank_in_top(cands: list[dict], target: dict) -> int:
    sorted_c = sorted(cands, key=lambda x: x["score"], reverse=True)
    for i, c in enumerate(sorted_c, 1):
        if c["type"] == target.get("type") and c["lane"] == target.get("lane"):
            if c["score"] == target.get("score"):
                return i
    return -1


def dominance_reason(ev: dict, chain: dict | None, cands: list[dict], sel: dict) -> str:
    pc = pool_counts(chain)
    hs_drib = pc.get("half_space_dribble_candidate_count", 0)
    ctr_drib = pc.get("center_dribble_candidate_count", 0)
    hs_all = pc.get("half_space_candidate_count", 0)
    if hs_drib + ctr_drib == 0 and hs_all == 0:
        return "no_nonwing_in_pool"
    bnw = best_non_wing(cands)
    if not bnw:
        return "no_nonwing_in_logged_top"
    gap = sel.get("score", 0) - bnw["score"]
    if gap < -0.5:
        return "nonwing_beats_selected"
    if bnw["type"] == "dribble" and bnw.get("ball_x", 0) < sel.get("score", 0) * 0 + (
        cands[0]["ball_x"] if cands else 0
    ):
        pass
    if gap > 3.0:
        return "nonwing_loses_by_score_gap"
    if not bnw.get("safe") and bnw["type"] == "pass":
        return "nonwing_pass_not_safe"
    if ev.get("flipped") and classify_flip(ev).startswith("wing_to_"):
        if "wing" in classify_flip(ev):
            return "tie_break_wing_x_progression"
    return "other"


@dataclass
class PolicySim:
    name: str
    affected: int = 0
    would_flip: int = 0
    leaves_wing: int = 0
    center_hs: int = 0
    still_wing_dribble: int = 0
    abort_no_alt: int = 0
    risky: int = 0
    trap_proxy: int = 0
    stagnant_proxy: int = 0


def simulate_policies(
    events: list[dict],
    penalty_val: float,
) -> dict[str, PolicySim]:
    policies = {
        "A_no_wing_to_wing_reroute": PolicySim("A"),
        "B_penalize_all_wing_dribbles": PolicySim("B"),
        "C_threshold_1": PolicySim("C1"),
        "C_threshold_2": PolicySim("C2"),
        "C_threshold_3": PolicySim("C3"),
        "C_threshold_5": PolicySim("C5"),
        "D_cutin_reward_1": PolicySim("D1"),
        "D_cutin_reward_2": PolicySim("D2"),
        "D_cutin_reward_3": PolicySim("D3"),
        "E_abort_no_safe_nonwing": PolicySim("E"),
    }

    for ev in events:
        if not ev.get("penalty_applied"):
            continue
        cyc = int(ev.get("cycle", -1))
        chain = ev.get("_chain")
        cands = parse_candidates(chain)
        p9 = vec_xy(ev.get("p9_pos")) or (0.0, 0.0)
        sel = selected_info(chain, cands)
        pen = float(ev.get("penalty_value") or penalty_val)
        sel_score = float(ev.get("candidate_score_before") or sel.get("score", 0))
        flipped = bool(ev.get("flipped"))
        flip_cls = classify_flip(ev)

        def pick_best(scored: list[tuple[float, dict]], block_wing_dribble: bool) -> tuple[float, dict] | None:
            for sc, c in sorted(scored, key=lambda x: x[0], reverse=True):
                if block_wing_dribble and c["type"] == "dribble" and c["lane"] == "wing":
                    continue
                return (sc, c)
            return None

        scored: list[tuple[float, dict]] = [(c["score"], c) for c in cands]
        scored_pen_all = []
        for sc, c in scored:
            adj = sc
            if c["type"] in ("dribble", "hold") and c["lane"] == "wing":
                adj -= pen
            scored_pen_all.append((adj, c))

        # Policy A
        pa = policies["A_no_wing_to_wing_reroute"]
        pa.affected += 1
        if flipped and "wing" in flip_cls:
            alt = pick_best(scored_pen_all, block_wing_dribble=True)
            if alt:
                pa.would_flip += 1
                if alt[1]["lane"] != "wing":
                    pa.leaves_wing += 1
                if alt[1]["lane"] in ("center", "half_space"):
                    pa.center_hs += 1
            else:
                pa.abort_no_alt += 1
                pa.still_wing_dribble += 1

        # Policy B
        pb = policies["B_penalize_all_wing_dribbles"]
        pb.affected += 1
        alt = pick_best(scored_pen_all, block_wing_dribble=False)
        if alt and alt[0] > sel_score - pen + 1e-6:
            pb.would_flip += 1
            if alt[1]["lane"] != "wing":
                pb.leaves_wing += 1
            if alt[1]["lane"] in ("center", "half_space"):
                pb.center_hs += 1
        else:
            pb.still_wing_dribble += 1

        bnw = best_non_wing(cands)
        for key, thr in (
            ("C_threshold_1", 1.0),
            ("C_threshold_2", 2.0),
            ("C_threshold_3", 3.0),
            ("C_threshold_5", 5.0),
        ):
            pc = policies[key]
            pc.affected += 1
            if bnw and (sel_score - pen - bnw["score"]) <= thr:
                pc.would_flip += 1
                if bnw["lane"] != "wing":
                    pc.leaves_wing += 1
                if bnw["lane"] in ("center", "half_space"):
                    pc.center_hs += 1
            else:
                pc.abort_no_alt += 1

        for key, bonus in (("D_cutin_reward_1", 1.0), ("D_cutin_reward_2", 2.0), ("D_cutin_reward_3", 3.0)):
            pd = policies[key]
            pd.affected += 1
            boosted = []
            for sc, c in scored_pen_all:
                b = sc
                if c["type"] == "dribble" and c["lane"] in ("half_space", "center"):
                    b += bonus
                boosted.append((b, c))
            alt = pick_best(boosted, block_wing_dribble=False)
            if alt and alt[1]["lane"] in ("half_space", "center"):
                pd.would_flip += 1
                pd.center_hs += 1
            else:
                pd.still_wing_dribble += 1

        pe = policies["E_abort_no_safe_nonwing"]
        pe.affected += 1
        safe_nw = [
            c
            for c in cands
            if c["lane"] in ("center", "half_space")
            or (c["type"] == "pass" and c.get("safe") and c["lane"] != "wing")
        ]
        if not safe_nw or all(sel_score - pen - c["score"] > 5 for c in safe_nw):
            pe.abort_no_alt += 1
        else:
            pe.would_flip += 1
            pe.leaves_wing += 1

        fu3 = followup_from_penalty(ev, 3)
        if fu3.get("trap") or fu3.get("stagnant"):
            for p in policies.values():
                if flipped:
                    p.trap_proxy += 1

    return policies


def attach_prog_followups(events: list[dict], roots: list[str], max_slot: int | None) -> None:
    match_dirs: dict[tuple[str, int], str] = {}
    for root in roots:
        for md in valid_matches(root, max_slot=max_slot):
            tag = os.path.basename(md)
            for r in load_jsonl(os.path.join(md, "progression_analysis.jsonl")):
                if r.get("type") == "offensive_progression_snapshot" and isinstance(r.get("cycle"), int):
                    match_dirs[(tag, int(r["cycle"]))] = md
    prog_cache: dict[str, dict[int, dict]] = {}
    for ev in events:
        if not ev.get("flipped"):
            continue
        md = None
        for root in roots:
            for m in valid_matches(root, max_slot=max_slot):
                if os.path.basename(m) == ev.get("_match"):
                    md = m
                    break
        if not md:
            continue
        if md not in prog_cache:
            idx: dict[int, dict] = {}
            for r in load_jsonl(os.path.join(md, "progression_analysis.jsonl")):
                if r.get("type") == "offensive_progression_snapshot" and isinstance(r.get("cycle"), int):
                    idx[int(r["cycle"])] = r
            prog_cache[md] = idx
        idx = prog_cache[md]
        cyc = int(ev.get("cycle", -1))
        ball = ev.get("ball_pos") or {}
        anchor_dist = math.hypot(52.5 - float(ball.get("x", 0)), float(ball.get("y", 0))) if ball else 0.0
        for h in HORIZONS:
            p = idx.get(cyc + h)
            if not p:
                continue
            carrier = p.get("ball_carrier_unum")
            lane = str(p.get("ball_carrier_lane") or "")
            nd = float(p.get("ball_carrier_dist_to_goal") or 0)
            ev[f"followup_after_{h}"] = {
                "possession_kept": carrier == 9,
                "lost": carrier not in (None, 9),
                "trap": lane == "wing" and nd > anchor_dist - 1.0 and h >= 3,
                "stagnant": abs(nd - anchor_dist) < 1.0,
                "ball_wing": lane == "wing",
                "ball_center_hs": lane in ("center", "half_space"),
                "final_third": bool(p.get("final_third")),
                "inside30": nd <= 30.0,
            }


def collect_events(roots: list[str], max_slot: int | None) -> tuple[list[dict], dict[str, dict[int, dict]]]:
    all_rows: list[dict] = []
    chains_by_match: dict[str, dict[int, dict]] = {}
    for root in roots:
        if not os.path.isdir(root):
            continue
        for md in valid_matches(root, max_slot=max_slot):
            tag = os.path.basename(md)
            chains_by_match[tag] = load_chain_by_cycle(md)
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
                if r.get("type") != "p9_wing_trap_dribble_penalty_audit":
                    continue
                r = dict(r)
                r["_match"] = tag
                all_rows.append(r)
    by: dict[tuple[str, int], dict] = {}
    for r in all_rows:
        key = (r["_match"], int(r.get("cycle", -1)))
        prev = by.get(key)
        if not prev or (r.get("followup_after_3") and not prev.get("followup_after_3")):
            by[key] = r
    events = list(by.values())
    for ev in events:
        ch = chains_by_match.get(ev["_match"], {}).get(int(ev["cycle"]))
        if ch:
            ev["_chain"] = ch
    attach_prog_followups(events, roots, max_slot)
    return events, chains_by_match


def print_report(events: list[dict], roots: list[str], max_slot: int | None) -> str:
    lines: list[str] = []
    w = lines.append

    applied = [e for e in events if e.get("penalty_applied")]
    flipped = [e for e in applied if e.get("flipped")]
    flip_classes = Counter(classify_flip(e) for e in applied)

    w("=" * 72)
    w("P9WingDribbleRerouteTieBreakAudit")
    w("=" * 72)

    w("\nA. Código analisado")
    w(CODE_SUMMARY.strip())
    w("\n  Funções-chave:")
    w("  - `ActGen_SimpleDribble::generate`, `ShortDribbleGenerator::createCourses`")
    w("  - `ActionChainGraph::choose_better_action` (tie-break dribble por x/opp)")
    w("  - `applyP9WingTrapDribblePenalty` (pós tie-break; rerank pós-penalty)")
    w("  - `SampleFieldEvaluator::evaluate_state` (ball_x dominante)")

    w("\nB. Batches analisados")
    for root in roots:
        n = len(valid_matches(root, max_slot=max_slot)) if os.path.isdir(root) else 0
        w(f"  {root}: {n} matches")
    w(f"  incentive audit ref: {INCENTIVE_AUDIT_TXT}")
    w(f"  penalty_applied events (dedup): {len(applied)}")
    w(f"  flips: {len(flipped)}")
    w(f"  wing→wing flips: {sum(1 for e in flipped if 'wing' in classify_flip(e) and classify_flip(e) != 'wing_to_pass')}")

    w("\nC. Distribuição do candidate pool (ciclos penalty_applied + chain)")
    pool_wing = pool_hs = pool_ctr = pool_pass = pool_drib = pool_sh = pool_total = 0
    n_chain = 0
    zero_cutin = 0
    for e in applied:
        ch = e.get("_chain")
        if not ch:
            continue
        n_chain += 1
        pc = pool_counts(ch)
        pool_total += pc.get("first_step_candidate_total", 0)
        pool_wing += pc.get("wing_candidate_count", 0)
        pool_hs += pc.get("half_space_candidate_count", 0)
        pool_ctr += pc.get("center_candidate_count", 0)
        pool_pass += pc.get("pass_candidate_count", 0)
        pool_drib += pc.get("dribble_candidate_count", 0)
        pool_sh += pc.get("shoot_candidate_count", 0)
        if pc.get("half_space_dribble_candidate_count", 0) + pc.get("center_dribble_candidate_count", 0) == 0:
            zero_cutin += 1
    if n_chain:
        w(f"  cycles com chain @ penalty: {n_chain}")
        w(f"  avg pool total: {pool_total / n_chain:.1f}")
        w(f"  avg wing candidates: {pool_wing / n_chain:.1f}")
        w(f"  avg half_space (any): {pool_hs / n_chain:.1f}")
        w(f"  avg center: {pool_ctr / n_chain:.1f}")
        w(f"  avg pass: {pool_pass / n_chain:.1f}")
        w(f"  avg dribble: {pool_drib / n_chain:.1f}")
        w(f"  cycles sem cut-in dribble no pool: {zero_cutin}/{n_chain} ({pct(zero_cutin, n_chain)})")

    w("\nD. Por que wing→wing domina")
    reasons = Counter()
    gaps_nw: list[float] = []
    ranks_nw: list[int] = []
    for e in applied:
        ch = e.get("_chain")
        cands = parse_candidates(ch)
        sel = selected_info(ch, cands)
        reasons[dominance_reason(e, ch, cands, sel)] += 1
        bnw = best_non_wing(cands)
        if bnw:
            gaps_nw.append(sel.get("score", 0) - bnw["score"])
            ranks_nw.append(rank_in_top(cands, bnw))
    w(f"  dominance reasons: {dict(reasons)}")
    if gaps_nw:
        w(f"  score_gap selected−best_nonwing (top5) med={statistics.median(gaps_nw):.2f}")
    w(f"  flip classes: {dict(flip_classes)}")

    w("\nE. Melhor alternativa não-wing (top-5 logged)")
    has_nw = sum(1 for e in applied if best_non_wing(parse_candidates(e.get("_chain"))))
    w(f"  cycles com melhor não-wing no top-5: {has_nw}/{len(applied) or 1}")
    if gaps_nw:
        w(f"  gap mediano: {statistics.median(gaps_nw):.2f} (positivo = wing vence)")
        w(f"  gap ≤3pp (competitivo): {sum(1 for g in gaps_nw if g <= 3)}/{len(gaps_nw)}")
    safe_pass = sum(
        1
        for e in applied
        for c in parse_candidates(e.get("_chain"))
        if c["type"] == "pass" and c.get("safe")
    )
    w(f"  pass safe rows in top-5 (total): {safe_pass}")

    w("\n  Parte 2 — follow-up por classe de flip (+3)")
    by_cls: dict[str, list[dict]] = defaultdict(list)
    for e in flipped:
        by_cls[classify_flip(e)].append(followup_from_penalty(e, 3))
    for cls, fus in sorted(by_cls.items()):
        n = len(fus) or 1
        w(
            f"  {cls} (n={len(fus)}): trap={pct(sum(1 for r in fus if r.get('trap')), len(fus))} "
            f"stagnant={pct(sum(1 for r in fus if r.get('stagnant')), len(fus))} "
            f"lost={pct(sum(1 for r in fus if r.get('lost')), len(fus))} "
            f"wing={pct(sum(1 for r in fus if r.get('ball_wing')), len(fus))}"
        )

    w("\nF. Policies A–E (simulação offline)")
    policies = simulate_policies(applied, PENALTY_VALUE_DEFAULT)
    for key in sorted(policies.keys()):
        p = policies[key]
        w(
            f"  {key}: affected={p.affected} would_flip={p.would_flip} "
            f"leaves_wing={p.leaves_wing} center_hs={p.center_hs} "
            f"abort={p.abort_no_alt} still_wing={p.still_wing_dribble}"
        )

    w("\nG. Recomendação")
    pa = policies["A_no_wing_to_wing_reroute"]
    pb = policies["B_penalize_all_wing_dribbles"]
    pe = policies["E_abort_no_safe_nonwing"]
    if pe.abort_no_alt > 0.8 * pe.affected:
        w("  → **Pausar penalty** — na maioria dos ciclos não há alternativa não-wing segura competitiva.")
        w("  → Documentar falta de alternativa real; não testar penalty 3/cap5 nem half-space reward ainda.")
    if pa.would_flip > 0 and pa.leaves_wing > pa.would_flip * 0.2:
        w("  → Policy A (bloquear wing→wing reroute) mostra saída parcial — candidato a nova versão da feature.")
    elif pb.leaves_wing > pb.would_flip * 0.15:
        w("  → Policy B (penalizar todos wing dribbles do cohort) revela cut-in/pass — implementar só após dry-run.")
    else:
        w("  → Problema primário é **geração de candidatos** + evaluator ball_x — abrir diagnóstico do dribble generator.")
    w("  → Tie-break `choose_better_action` (x-progress) corre **antes** da penalty e empurra para wing dribble avançado.")
    w("  → Reward half-space **não** recomendado até Policy D mostrar flip material com bonus ≤3 em dados reais.")
    w("  → `P9WingTrapDribblePenalty` permanece **pausado** (JSON false).")

    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser(description="P9WingDribbleRerouteTieBreakAudit")
    p.add_argument("--roots", nargs="*", default=DEFAULT_BATCHES)
    p.add_argument("--max-slot", type=int, default=9, help="dedupe match slots (symmetric batch)")
    p.add_argument("--out", default="")
    args = p.parse_args()

    events, _ = collect_events(args.roots, args.max_slot)
    report = print_report(events, args.roots, args.max_slot)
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
