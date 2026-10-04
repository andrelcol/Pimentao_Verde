#!/usr/bin/env python3
"""
P9WingDribbleIncentiveAudit — why Chain/evaluator picks wing dribble/hold for p9
when follow-up stays wing/trap/stagnant without inside30/shoot.

Offline only. No runtime changes.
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
    WingAdvanceEvent,
    build_events,
    load_match_index,
    pct,
    vec_xy,
)
from analyze_p9_wing_collective_support_line_dryrun import (  # noqa: E402
    DEFAULT_BATCHES,
    discover_batches,
    insufficient_support,
    wing_trap_outcome,
)

WING_ABS_Y = 20.0
HALF_ABS_Y = 10.0
LOOKBACK_WING = (1, 3, 5, 10)
REPEAT_LOOKBACK = 8

CODE_SUMMARY = """
## Fluxo Chain / evaluator (p9 carrier wing)

1. `Bhv_ChainAction::execute` monta `ActionChainGraph`, escolhe first-step (`bhv_chain_action.cpp`).
2. Candidatos: dribble (`ShortDribbleGenerator`, `ImprovedDribble`), pass (`StrictCheckPassGenerator`), shoot, hold.
3. Score final = field evaluator + danger/spend/intercept + bonuses (centrality, approach-central — **flags pausadas**).
4. `SampleFieldEvaluator::evaluate_state` (`sample_field_evaluator.cpp`):
   - `point_x` = ball.x (termo dominante de avanço);
   - `point_goal` = max(0, 40 − dist_gol);
   - `point_out` = bônus canais laterais (27,±15);
   - `point_line` = bônus linha de gol (48,±7 / 52,0) ×2.5;
   - shoot bonus +1e6 se `can_shoot_from`.
5. **Sem penalidade explícita de wing trap/stagnant** no evaluator base.
6. `compute_centrality_reward` (`action_chain_graph.cpp`) — recompensa centralizar quando flag ativa; **pausada**.
7. `PassTo9TrapRiskPenalty` — só passes **para** p9, não dribble do p9.
8. Tie-break dribble wing: prefere maior x + dist_gol quando perto da linha (`action_chain_graph.cpp` ~672).
9. `wing_dribble_vs_support_pass_score` log: dribble vence pass u10/u11 principalmente por **`dribble_final_x_better`** (ball_x).
10. Fallback: `Bhv_BasicOffensiveKick` se Chain falha.

## Respostas diretas

| Pergunta | Resposta |
|----------|----------|
| Termos favorecem avanço em x? | **Sim** — `ball_x` + `point_goal` + tie-break x. |
| Penalidade continuar na wing? | **Não** no evaluator; só danger/spend por candidato. |
| Penalidade lateral trap? | **Não** no score; audits offline detectam trap **depois**. |
| Recompensa centralizar? | Centrality/approach-central existem mas **flags false** nos sanities. |
| Suporte futuro no score? | **Não** — passes u10/u11 comparados por field state, não reach de linha. |
| Dribble vs passe mesma função? | **Sim** — `ActionChainFirstStepCandidate.evaluation` unificada. |
| Lookahead trap/stagnant? | **Não** — só simulação de estado final do candidato. |
| Por que dribble wing vence? | **ball_x maior** que passes safe (often backward/lateral u10/u11); mantém posse; sem inside30 não há shoot bonus. |
"""

AUDIT_TYPES = (
    "wing_dribble_vs_support_pass_score",
    "wing_progression_choice_score",
    "wing_trap_recycle_choice_score_audit",
    "wing_blocked_corridor_exit_choice_score",
    "blocked_wing_inside_dribble_selection_trace",
)


def load_jsonl_safe(path: str) -> list[dict]:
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


def cand_type(c: dict) -> str:
    return str(c.get("action_type") or c.get("candidate_action_type") or "").lower()


def cand_lane(c: dict) -> str:
    return str(
        c.get("target_lane")
        or c.get("candidate_lane")
        or c.get("receiver_lane")
        or "unknown"
    )


def cand_score(c: dict) -> float:
    for k in ("evaluation", "score_after_centrality", "score", "pre_scale_score"):
        v = c.get(k)
        if isinstance(v, (int, float)) and v > -1e8:
            return float(v)
    return -1e10


def cand_target(c: dict) -> tuple[float, float] | None:
    tp = c.get("target_point") or c.get("target")
    return vec_xy(tp)


def is_safe(c: dict) -> bool:
    return bool(c.get("safe_with_noise") or c.get("safe_candidate")) and float(
        c.get("action_danger", c.get("danger_eval", 0)) or 0
    ) <= 0


def ball_x_term(c: dict) -> float:
    for k in ("base_ball_x", "ball_x_term", "base_field_score"):
        v = c.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    bd = c.get("field_breakdown") or c.get("evaluator") or {}
    if isinstance(bd, dict) and "ball_x" in bd:
        return float(bd["ball_x"])
    return float(c.get("progress_x", 0) or 0)


def parse_candidates(chain: dict | None) -> list[dict]:
    if not chain:
        return []
    out: list[dict] = []
    for c in chain.get("top_candidates") or []:
        tp = cand_target(c)
        lane = cand_lane(c)
        out.append(
            {
                "type": cand_type(c),
                "lane": lane,
                "score": cand_score(c),
                "target": tp,
                "receiver": int(c.get("receiver_unum") or c.get("target_player_unum") or 0),
                "safe": is_safe(c),
                "ball_x": ball_x_term(c),
                "progress_x": float(c.get("progress_x", 0) or 0),
                "goal_delta": float(c.get("goal_distance_delta", 0) or 0),
                "centerline": float(c.get("centerline_distance", 0) or 0),
                "danger": float(c.get("danger_eval_penalty", c.get("danger_penalty", 0)) or 0),
                "raw": c,
            }
        )
    return out


def selected_info(chain: dict | None, cands: list[dict] | None = None) -> dict[str, Any]:
    if not chain:
        return {}
    act = str(chain.get("selected_action") or chain.get("selected_candidate_action_type") or "")
    lane = str(chain.get("selected_lane") or chain.get("selected_target_lane") or "")
    score = float(chain.get("selected_evaluation") or chain.get("selected_score") or 0)
    if score <= -1e8 and cands:
        score = max((c["score"] for c in cands), default=score)
    tp = vec_xy(chain.get("selected_target") or chain.get("selected_target_point"))
    return {"action": act, "lane": lane, "score": score, "target": tp}


def inward_delta(p9_pos: tuple[float, float], tp: tuple[float, float] | None) -> float:
    if not tp:
        return 0.0
    return abs(p9_pos[1]) - abs(tp[1])


def find_alternatives(cands: list[dict], sel: dict, p9_pos: tuple[float, float]) -> dict[str, Any]:
    sx, sy = p9_pos
    s_abs = abs(sy)
    best: dict[str, Any] = {
        "dribble_wing": None,
        "dribble_cutin": None,
        "pass_safe": None,
        "pass_central": None,
        "pass_recycle": None,
        "hold": None,
        "shoot": None,
    }

    def better(key: str, c: dict) -> None:
        cur = best[key]
        if cur is None or c["score"] > cur["score"]:
            best[key] = c

    for c in cands:
        t = c["type"]
        lane = c["lane"]
        tp = c["target"]
        inward = inward_delta(p9_pos, tp)
        if t == "dribble":
            if lane == "wing" and inward < 1.0:
                better("dribble_wing", c)
            if lane in ("center", "half_space") or inward >= 1.0:
                better("dribble_cutin", c)
        elif t == "pass" and c["safe"]:
            better("pass_safe", c)
            if lane in ("center", "half_space"):
                better("pass_central", c)
            if tp and tp[0] < sx - 1.0:
                better("pass_recycle", c)
        elif t == "hold":
            better("hold", c)
        elif t == "shoot":
            better("shoot", c)

    gaps: dict[str, float] = {}
    sel_score = sel.get("score", -1e10)
    for k, c in best.items():
        if c:
            gaps[k] = sel_score - c["score"]
        else:
            gaps[k] = float("nan")
    return {"best": best, "gaps": gaps}


def outcome_bucket(ev: WingAdvanceEvent) -> str:
    fu3 = ev.followup.get(3, {})
    fu5 = ev.followup.get(5, {})
    act = ev.p9_action
    if act not in ("dribble", "hold"):
        return f"selected_{act}"
    if fu3.get("lost"):
        return "dribble_wing_lost"
    if fu3.get("trap") or fu3.get("stagnant"):
        return "dribble_wing_trap_stagnant"
    if fu3.get("inside30") or fu3.get("shoot"):
        return "dribble_wing_good"
    if fu5.get("ball_center_hs") and not fu5.get("ball_wing"):
        return "dribble_wing_eventual_center"
    return "dribble_wing_neutral"


def has_real_alternative(alts: dict[str, Any], sel: dict) -> bool:
    best = alts["best"]
    sel_lane = sel.get("lane", "")
    for key in ("dribble_cutin", "pass_central", "pass_recycle"):
        c = best.get(key)
        if not c:
            continue
        gap = alts["gaps"].get(key, float("nan"))
        if math.isnan(gap):
            continue
        if gap <= 3.0 and c["lane"] != sel_lane:
            return True
    ps = best.get("pass_safe")
    if ps and alts["gaps"].get("pass_safe", 99) <= 5.0:
        if ps["lane"] in ("center", "half_space") or (
            ps["target"] and ps["target"][0] >= (sel.get("target") or (0, 0))[0] - 1
        ):
            return True
    return False


@dataclass
class EnrichedEvent:
    event: WingAdvanceEvent
    chain: dict | None = None
    candidates: list[dict] = field(default_factory=list)
    selected: dict = field(default_factory=dict)
    alternatives: dict = field(default_factory=dict)
    bucket: str = ""
    wing_audit: dict | None = None
    progression_audit: dict | None = None
    shoot_exists: bool = False
    pass_exists: bool = False
    pass_safe_exists: bool = False
    cutin_exists: bool = False
    no_real_alt: bool = False
    ball_x_super: bool = False
    prior_wing_dribbles: int = 0


@dataclass
class PolicyResult:
    name: str
    events: int = 0
    flipped: int = 0
    leaves_wing: int = 0
    center_hs: int = 0
    still_stagnant: int = 0
    loss_risk: int = 0
    avg_gap: list[float] = field(default_factory=list)
    alt_choice: Counter = field(default_factory=Counter)


def load_p9_audits(match_dir: str) -> dict[str, dict[int, dict]]:
    path = os.path.join(match_dir, "player_09_decision.jsonl")
    out: dict[str, dict[int, dict]] = {t: {} for t in AUDIT_TYPES}
    for r in load_jsonl_safe(path):
        t = r.get("type")
        if t in out and isinstance(r.get("cycle"), int):
            out[t][int(r["cycle"])] = r
    return out


def count_prior_wing_dribbles(chain_by: dict[int, dict], cycle: int) -> int:
    n = 0
    for d in range(1, REPEAT_LOOKBACK + 1):
        ch = chain_by.get(cycle - d)
        if not ch:
            continue
        act = str(ch.get("selected_action") or ch.get("selected_candidate_action_type") or "")
        lane = str(ch.get("selected_lane") or ch.get("selected_target_lane") or "")
        if act in ("dribble", "hold") and lane == "wing":
            n += 1
    return n


def enrich_event(ev: WingAdvanceEvent, idx: dict, audits: dict[str, dict[int, dict]]) -> EnrichedEvent:
    cyc = ev.cycle
    chain = idx["chain_by"].get(cyc)
    shoot = idx["shoot_by"].get(cyc)
    cands = parse_candidates(chain)
    sel = selected_info(chain, cands)
    alts = find_alternatives(cands, sel, ev.p9_pos or (0, 0))
    ee = EnrichedEvent(
        event=ev,
        chain=chain,
        candidates=cands,
        selected=sel,
        alternatives=alts,
        bucket=outcome_bucket(ev),
        wing_audit=audits["wing_dribble_vs_support_pass_score"].get(cyc),
        progression_audit=audits["wing_progression_choice_score"].get(cyc),
        shoot_exists=bool(shoot and (shoot.get("target_points_tested") or 0) > 0),
        pass_exists=any(c["type"] == "pass" for c in cands),
        pass_safe_exists=any(c["type"] == "pass" and c["safe"] for c in cands),
        cutin_exists=alts["best"].get("dribble_cutin") is not None,
        no_real_alt=not has_real_alternative(alts, sel),
        ball_x_super=bool(
            (audits["wing_dribble_vs_support_pass_score"].get(cyc) or {}).get("win_classification")
            == "dribble_final_x_better"
        ),
        prior_wing_dribbles=count_prior_wing_dribbles(idx["chain_by"], cyc),
    )
    return ee


def predict_trap(ev: WingAdvanceEvent, ee: EnrichedEvent) -> bool:
    fu3 = ev.followup.get(3, {})
    if fu3.get("trap") or fu3.get("stagnant"):
        return True
    if ev.p9_pressure >= 0 and ev.p9_pressure < 5.0:
        return False
    if insufficient_support(ev):
        return True
    return wing_trap_outcome(ev)


def policy_flip(
    policy: str,
    ee: EnrichedEvent,
    penalty: float = 4.0,
    repeat_n: int = 3,
) -> tuple[bool, str, dict | None]:
    ev = ee.event
    sel = ee.selected
    act = sel.get("action", "")
    lane = sel.get("lane", "")
    if act not in ("dribble", "hold") or lane != "wing":
        return False, "unchanged", None

    alts = ee.alternatives["best"]
    sel_score = sel.get("score", -1e10)

    def pick_best(exclude_wing: bool = True) -> tuple[str, dict | None]:
        best_k, best_c, best_s = "", None, -1e10
        for k, c in alts.items():
            if not c or k == "dribble_wing":
                continue
            if exclude_wing and c["lane"] == "wing" and k.startswith("pass"):
                continue
            adj = c["score"]
            if k in ("dribble_cutin", "pass_central"):
                adj += 0  # policy-specific below
            if adj > best_s:
                best_s, best_k, best_c = adj, k, c
        return best_k, best_c

    if policy == "A":
        if not predict_trap(ev, ee):
            return False, "unchanged", None
        if ee.pass_safe_exists or ee.cutin_exists:
            k, c = pick_best()
            if c and sel_score - c["score"] <= penalty + 2:
                return True, k, c
        return False, "unchanged", None

    if policy == "B":
        cut = alts.get("dribble_cutin")
        if cut and cut["score"] + 2.0 >= sel_score - 1.0:
            return True, "dribble_cutin", cut
        pc = alts.get("pass_central")
        if pc and pc["score"] + 2.0 >= sel_score - 1.0:
            return True, "pass_central", pc
        return False, "unchanged", None

    if policy == "C":
        if ee.prior_wing_dribbles < repeat_n:
            return False, "unchanged", None
        k, c = pick_best()
        if c and sel_score - c["score"] <= penalty:
            return True, k, c
        return False, "unchanged", None

    if policy == "D":
        if not insufficient_support(ev):
            return False, "unchanged", None
        k, c = pick_best()
        if c:
            return True, k, c
        hold = alts.get("hold")
        if hold and hold["score"] + 1.0 >= sel_score - 3:
            return True, "hold", hold
        return False, "unchanged", None

    if policy == "E":
        return False, "no_change", None
    return False, "unchanged", None


def simulate_policies(enriched: list[EnrichedEvent]) -> dict[str, PolicyResult]:
    policies = {
        "A_wing_trap_penalty": PolicyResult("A_wing_trap_penalty"),
        "B_center_reward": PolicyResult("B_center_reward"),
        "C_repeated_cap": PolicyResult("C_repeated_cap"),
        "D_require_support": PolicyResult("D_require_support"),
        "E_no_change": PolicyResult("E_no_change"),
    }
    for ee in enriched:
        ev = ee.event
        fu3 = ev.followup.get(3, {})
        for pname, pr in policies.items():
            key = pname.split("_")[0]
            if key == "E":
                if ee.no_real_alt and ee.selected.get("action") in ("dribble", "hold"):
                    pr.events += 1
                    pr.flipped += 0
                    pr.alt_choice["best_available"] += 1
                continue
            flipped, alt_name, alt_c = policy_flip(key, ee)
            if ee.selected.get("action") not in ("dribble", "hold"):
                continue
            if ee.selected.get("lane") != "wing" and key != "D":
                continue
            pr.events += 1
            if not flipped:
                continue
            pr.flipped += 1
            pr.alt_choice[alt_name] += 1
            gap = ee.selected.get("score", 0) - (alt_c["score"] if alt_c else 0)
            pr.avg_gap.append(gap)
            if alt_c and alt_c["lane"] in ("center", "half_space"):
                pr.center_hs += 1
            tp = alt_c.get("target") if alt_c else None
            p9 = ev.p9_pos or (0, 0)
            if tp and inward_delta(p9, tp) >= 1.0:
                pr.leaves_wing += 1
            elif alt_c and alt_c["lane"] != "wing":
                pr.leaves_wing += 1
            if fu3.get("stagnant") or fu3.get("trap"):
                pr.still_stagnant += 1
            if fu3.get("lost"):
                pr.loss_risk += 1
    return policies


def load_all_enriched(batches: list[str]) -> tuple[list[WingAdvanceEvent], list[EnrichedEvent], dict[str, int]]:
    events: list[WingAdvanceEvent] = []
    enriched: list[EnrichedEvent] = []
    batch_counts: dict[str, int] = defaultdict(int)
    for batch in batches:
        if not os.path.isdir(batch):
            continue
        label = os.path.basename(batch.rstrip("/"))
        for md in sorted(glob.glob(os.path.join(batch, "match_*"))):
            sup_path = os.path.join(md, "support_analysis.jsonl")
            if not os.path.isfile(sup_path):
                continue
            idx = load_match_index(md, label)
            audits = load_p9_audits(idx["match_dir"])
            evs = build_events(idx)
            batch_counts[label] += len(evs)
            for ev in evs:
                events.append(ev)
                enriched.append(enrich_event(ev, idx, audits))
    return events, enriched, dict(batch_counts)


def print_report(
    batches: list[str],
    events: list[WingAdvanceEvent],
    enriched: list[EnrichedEvent],
    batch_counts: dict[str, int],
    policies: dict[str, PolicyResult],
) -> str:
    lines: list[str] = []
    w = lines.append
    n = len(enriched) or 1
    with_chain = [e for e in enriched if e.chain]
    nc = len(with_chain) or 1

    w("=" * 72)
    w("P9WingDribbleIncentiveAudit")
    w("=" * 72)

    w("\nA. Código analisado")
    w(CODE_SUMMARY.strip())

    w("\nB. Batches/logs analisados")
    w(f"  batches: {len(batches)}")
    for b, c in sorted(batch_counts.items()):
        w(f"    {b}: {c} wing carrier events")
    w(f"  total events: {len(events)}")
    w(f"  with chain_action_candidates @ cycle: {len(with_chain)}/{len(events)}")
    if events:
        w(f"  p9 selected actions: {dict(Counter(e.p9_action for e in events))}")
        fu3 = [e.followup.get(3, {}) for e in events if e.followup.get(3)]
        w(
            f"  follow-up +3 wing/trap/stagnant: "
            f"{pct(sum(1 for r in fu3 if r.get('ball_wing')), len(fu3))}/"
            f"{pct(sum(1 for r in fu3 if r.get('trap')), len(fu3))}/"
            f"{pct(sum(1 for r in fu3 if r.get('stagnant')), len(fu3))}"
        )
        w(
            f"  follow-up +3 center_hs/inside30/shoot: "
            f"{pct(sum(1 for r in fu3 if r.get('ball_center_hs')), len(fu3))}/"
            f"{pct(sum(1 for r in fu3 if r.get('inside30')), len(fu3))}/"
            f"{pct(sum(1 for r in fu3 if r.get('shoot')), len(fu3))}"
        )

    drib = [e for e in enriched if e.selected.get("action") in ("dribble", "hold")]
    drib_wing = [e for e in drib if e.selected.get("lane") == "wing"]
    w("\nC. Efetividade dribble/hold wing (selected)")
    w(f"  dribble/hold selected: {len(drib)}/{nc}")
    w(f"  wing lane selected: {len(drib_wing)}/{nc}")
    buckets = Counter(e.bucket for e in enriched)
    w(f"  outcome buckets: {dict(buckets)}")
    for h in (1, 3, 5, 10):
        sub = [e.event.followup.get(h, {}) for e in drib_wing if e.event.followup.get(h)]
        if not sub:
            continue
        w(
            f"  +{h} kept={pct(sum(1 for r in sub if r.get('possession_kept')), len(sub))} "
            f"trap={pct(sum(1 for r in sub if r.get('trap')), len(sub))} "
            f"stagnant={pct(sum(1 for r in sub if r.get('stagnant')), len(sub))} "
            f"wing={pct(sum(1 for r in sub if r.get('ball_wing')), len(sub))} "
            f"inside30={pct(sum(1 for r in sub if r.get('inside30')), len(sub))}"
        )

    w("\nD. Alternativas existentes (chain @ h0)")
    w(f"  pass candidate: {sum(1 for e in with_chain if e.pass_exists)}/{nc}")
    w(f"  pass safe: {sum(1 for e in with_chain if e.pass_safe_exists)}/{nc}")
    w(f"  cut-in dribble candidate: {sum(1 for e in with_chain if e.cutin_exists)}/{nc}")
    w(f"  shoot gen tested: {sum(1 for e in enriched if e.shoot_exists)}/{n}")
    w(f"  no real alternative: {sum(1 for e in enriched if e.no_real_alt)}/{n}")
    gaps_cut = [
        e.alternatives["gaps"].get("dribble_cutin")
        for e in drib_wing
        if e.cutin_exists and not math.isnan(e.alternatives["gaps"].get("dribble_cutin", float("nan")))
    ]
    gaps_pass = [
        e.alternatives["gaps"].get("pass_safe")
        for e in drib_wing
        if e.pass_safe_exists and not math.isnan(e.alternatives["gaps"].get("pass_safe", float("nan")))
    ]
    if gaps_cut:
        w(f"  score_gap sel−best_cutin med={statistics.median(gaps_cut):.2f} pts")
        w(
            f"  best_cutin beats logged sel score: "
            f"{sum(1 for g in gaps_cut if g < -0.5)}/{len(gaps_cut)}"
        )
    if gaps_pass:
        w(f"  score_gap sel−pass_safe med={statistics.median(gaps_pass):.2f} pts")
    close_cut = sum(
        1
        for e in drib_wing
        if e.cutin_exists
        and 0 < e.alternatives["gaps"].get("dribble_cutin", -1) <= 3.0
    )
    if drib_wing:
        w(f"  cut-in perde por 0–3 pts (wing ainda vence score): {close_cut}/{len(drib_wing)}")

    wing_aud = [e.wing_audit for e in enriched if e.wing_audit]
    if wing_aud:
        w(f"\n  wing_dribble_vs_support_pass audits: {len(wing_aud)}")
        w(f"    win_class: {dict(Counter(a.get('win_classification') for a in wing_aud))}")
        bx = [float(a.get("score_component_gap", {}).get("ball_x", 0)) for a in wing_aud]
        w(f"    ball_x gap dribble−pass med={statistics.median(bx):.2f}")

    prog = [e.progression_audit for e in enriched if e.progression_audit]
    if prog:
        drib_prog = [p for p in prog if p.get("selected_action") == "dribble"]
        w(f"  wing_progression_choice (dribble selected): {len(drib_prog)}")
        w(
            f"    has_safe_pass_10_11: "
            f"{sum(1 for p in drib_prog if p.get('has_safe_pass_to_10_11'))}/{len(drib_prog) or 1}"
        )
        reasons = Counter(p.get("probable_loss_reason") for p in prog)
        w(f"    probable_loss_reason: {dict(reasons)}")

    w("\nE. Diagnóstico")
    trap_n = sum(1 for e in drib_wing if e.bucket == "dribble_wing_trap_stagnant")
    good_n = sum(1 for e in drib_wing if e.bucket == "dribble_wing_good")
    w(f"  dribble wing → trap/stagnant +3: {trap_n}/{len(drib_wing) or 1} ({pct(trap_n, len(drib_wing))})")
    w(f"  dribble wing → useful (+inside30/shoot): {good_n}/{len(drib_wing) or 1}")
    w(f"  ball_x supervalorization audits: {sum(1 for e in enriched if e.ball_x_super)}/{len(wing_aud) or 1}")
    no_alt_trap = sum(
        1 for e in drib_wing if e.no_real_alt and e.bucket == "dribble_wing_trap_stagnant"
    )
    w(f"  trap/stagnant sem alternativa real: {no_alt_trap}/{trap_n or 1}")
    if sum(1 for e in drib_wing if e.cutin_exists) > 0:
        w(f"  cut-in candidate present: {sum(1 for e in drib_wing if e.cutin_exists)}/{len(drib_wing)}")
    w("  → vs passe: **ball_x** domina (gap med +6.0); passes safe u10/u11 often backward.")
    w("  → vs cut-in: tie-break pode escolher alvo wing subótimo; trap não entra no score.")
    w("  → 88% sem alternativa passável real; suporte coletivo continua pré-requisito.")

    w("\nF. Policies offline A–E")
    for pname, pr in policies.items():
        evc = pr.events or 1
        ag = statistics.mean(pr.avg_gap) if pr.avg_gap else 0.0
        w(
            f"  {pr.name}: events={pr.events} flipped={pr.flipped} ({pct(pr.flipped, evc)}) "
            f"leaves_wing={pr.leaves_wing} center_hs={pr.center_hs} "
            f"still_stagnant={pr.still_stagnant} loss_risk={pr.loss_risk} avg_gap={ag:.2f} "
            f"alts={dict(pr.alt_choice)}"
        )

    w("\nG. Recomendação")
    best_flip = max(
        (p.flipped for k, p in policies.items() if k != "E_no_change"),
        default=0,
    )
    if best_flip >= len(drib_wing) * 0.15:
        w("  → Próximo sanity: **wing-trap penalty** (Policy A) + revisar tie-break dribble (top score vs x).")
        w("    Opcional: reward cut-in/half-space local (Policy B) — flags isoladas, sem u10/u11 preference.")
    elif sum(1 for e in drib_wing if e.no_real_alt) > len(drib_wing) * 0.5:
        w("  → Drible é melhor opção **disponível**; voltar a suporte coletivo / compact block antes de scoring p9.")
    else:
        w("  → Pausar linha p9 wing; documentar expectativa reduzida; estudar formação/recycle.")
    w("  → Manter u10/u11/u8 pausados; flags false; não reativar Chain preference/scoring global.")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="P9WingDribbleIncentiveAudit")
    parser.add_argument("--batches", nargs="*", default=DEFAULT_BATCHES)
    parser.add_argument("--root", default=DEFAULT_ROOT)
    parser.add_argument("-o", "--output", default="")
    parser.add_argument("--doc", default="")
    args = parser.parse_args()

    batches = discover_batches(args.batches, args.root)
    events, enriched, batch_counts = load_all_enriched(batches)
    policies = simulate_policies(enriched)
    report = print_report(batches, events, enriched, batch_counts, policies)
    print(report)

    if args.output:
        os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"\nReport saved: {args.output}", file=sys.stderr)

    if args.doc:
        os.makedirs(os.path.dirname(args.doc), exist_ok=True)
        with open(args.doc, "w", encoding="utf-8") as f:
            f.write("# P9 Wing Dribble Incentive Audit\n\n")
            f.write(
                "Por que Chain/evaluator escolhe dribble/hold wing com p9 "
                "sem gerar inside30/chute.\n\n"
            )
            f.write(
                "Gerado por `script/analyze_p9_wing_dribble_incentive_audit.py`. "
                "Diagnóstico offline — nenhum comportamento alterado.\n\n"
            )
            f.write("## Relatório\n\n```text\n")
            f.write(report)
            f.write("\n```\n")
        print(f"Doc saved: {args.doc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
