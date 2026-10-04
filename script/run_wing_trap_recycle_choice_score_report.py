#!/usr/bin/env python3
"""Full A-L report for WingTrapRecycleChoiceScoreAudit collection."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter

import analyze_wing_trap_recycle_choice_score as audit


def load_validation(match_dir: str) -> dict:
    path = os.path.join(match_dir, "archive_validation.json")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"valid": False, "missing": ["archive_validation.json"]}


def count_event(root: str, event_type: str) -> int:
    n = 0
    for d in audit.list_matches(root):
        p = os.path.join(d, "player_09_decision.jsonl")
        for r in audit.load_jsonl(p):
            if r.get("type") == event_type:
                n += 1
    return n


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def mean(vals: list[float]) -> float | None:
    return statistics.mean(vals) if vals else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--roots", nargs="+", required=True)
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]

    records = audit.load_records(roots)

    print("=== WingTrapRecycleChoiceScoreAudit — Collection Report ===\n")

    print("A. Pasta do lote gerado")
    for r in roots:
        print(f"  {r}")

    print("\nB. Partidas válidas/inválidas")
    valid_dirs: list[str] = []
    invalid: list[tuple[str, list]] = []
    for root in roots:
        for d in audit.list_matches(root):
            v = load_validation(d)
            if v.get("valid"):
                valid_dirs.append(d)
            else:
                invalid.append((os.path.basename(d), v.get("missing") or []))
    print(f"  valid={len(valid_dirs)} invalid={len(invalid)}")
    for name, miss in invalid:
        print(f"    INVALID {name}: {miss}")

    print("\nC. Eventos wing_trap_recycle_choice_score_audit")
    ev_new = sum(count_event(r, "wing_trap_recycle_choice_score_audit") for r in roots)
    ev_old = sum(count_event(r, "wing_blocked_corridor_exit_choice_score") for r in roots)
    print(f"  wing_trap_recycle_choice_score_audit: {ev_new}")
    print(f"  wing_blocked_corridor_exit_choice_score (legacy): {ev_old}")

    print("\nD. Traps com safe_recycle disponível (análise)")
    print(f"  total={len(records)}")

    print("\nE. Ações escolhidas")
    sel = Counter(r.selected.get("action_type", "?") for r in records)
    recycle_selected = sum(
        1
        for r in records
        if r.selected.get("action_type") == "pass"
        and r.recycle.get("valid")
        and r.selected.get("receiver_unum") == r.recycle.get("receiver_unum")
    )
    for k, n in sel.most_common():
        print(f"  {k}: {n}")
    print(f"  recycle_already_selected (pass to recycle receiver): {recycle_selected}")
    print(f"  other: {sum(n for k, n in sel.items() if k not in ('dribble', 'pass', 'hold'))}")

    print("\nF. Score selected vs recycle")
    gaps = [r.compare["score_gap_selected_minus_recycle"] for r in records]
    bases = [r.compare["base_gap"] for r in records]
    dangers = [r.compare["danger_delta"] for r in records]
    spends = [r.compare["spend_delta"] for r in records]
    safety = [r.compare["safety_margin"] for r in records]
    print(f"  score_gap mean={mean(gaps):.2f} median={median(gaps):.2f}" if gaps else "  (no data)")
    print(f"  base_gap mean={mean(bases):.2f} median={median(bases):.2f}" if bases else "")
    print(f"  danger_delta mean={mean(dangers):.2f} median={median(dangers):.2f}" if dangers else "")
    print(f"  spend_delta mean={mean(spends):.2f} median={median(spends):.2f}" if spends else "")
    print(f"  safety_margin mean={mean(safety):.2f} median={median(safety):.2f}" if safety else "")

    print("\nG. Follow-up real da ação selecionada")
    for h in (1, 3, 5, 10):
        lost = sum(1 for r in records if r.follow.get(h, {}).get("lost_possession"))
        kept = sum(1 for r in records if r.follow.get(h, {}).get("possession_kept"))
        dist = sum(1 for r in records if r.follow.get(h, {}).get("dist_improved"))
        wing = sum(1 for r in records if r.follow.get(h, {}).get("left_wing"))
        b35 = sum(1 for r in records if r.follow.get(h, {}).get("bucket_35_45"))
        b30 = sum(1 for r in records if r.follow.get(h, {}).get("bucket_30_35"))
        print(
            f"  +{h}: lost={lost}/{len(records)} kept={kept} dist_improved={dist} "
            f"left_wing={wing} bucket_35_45={b35} bucket_30_35={b30}"
        )

    pref = sum(1 for r in records if r.recycle_preferable_by_followup)
    print("\nH. Recycle preferível pelo follow-up (+1 perdeu posse, recycle existe)")
    print(f"  {pref}/{len(records)}")

    print("\nI. Contrafactuais")
    cf_map = {
        "recycle_bonus_plus_1": "would_choose_recycle_if_bonus_plus_1",
        "recycle_bonus_plus_2": "would_choose_recycle_if_bonus_plus_2",
        "recycle_bonus_plus_3": "would_choose_recycle_if_bonus_plus_3",
        "dribble_penalty_minus_1": "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_1",
        "dribble_penalty_minus_2": "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_2",
        "dribble_penalty_minus_3": "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_3",
        "lost_possession_risk_minus_2": "would_choose_recycle_if_lost_possession_risk_penalty_minus_2",
    }
    for label, key in cf_map.items():
        n = sum(1 for r in records if r.counterfactual.get(key))
        print(f"  {label}: {n}/{len(records)}")

    print("\nJ. Top 20 traps onde recycle parecia melhor")
    ranked = sorted(
        records,
        key=lambda r: (
            -float(r.recycle_preferable_by_followup),
            -r.compare["score_gap_selected_minus_recycle"],
            r.follow.get(1, {}).get("lost_possession", False),
        ),
        reverse=True,
    )
    for i, r in enumerate(ranked[:20], 1):
        print(
            f"  {i}. {r.match} c{r.cycle} sel={r.selected.get('action_type')} "
            f"rec={r.recycle.get('pass_direction')} gap={r.compare['score_gap_selected_minus_recycle']:.2f} "
            f"lost+1={r.follow.get(1, {}).get('lost_possession')} cf+2={r.counterfactual.get('would_choose_recycle_if_bonus_plus_2')}"
        )

    cls = Counter(r.classification for r in records)
    print("\nK. Diagnóstico")
    if len(records) == 0:
        print("  - Sem traps com recycle; verificar binário e coleta.")
    else:
        if pref >= len(records) * 0.35:
            print("  - Recycle é saída real: follow-up piora com selected (+1 perde posse).")
        if cls.get("recycle_loses_by_base_score", 0) >= len(records) * 0.25:
            print("  - Recycle perde sobretudo por base_field_score / score total.")
        if cls.get("recycle_loses_by_backward_penalty", 0) >= len(records) * 0.1:
            print("  - Recycle penalizado por backward/spend.")
        if cls.get("selected_dribble_high_risk", 0) >= len(records) * 0.25:
            print("  - Selected dribble é alto risco no follow-up.")
        cf2 = sum(1 for r in records if r.counterfactual.get("would_choose_recycle_if_bonus_plus_2"))
        if cf2 == 0 and len(records) > 5:
            print("  - Recycle também é fraco no score (cf+2 raramente muda).")
        elif cf2 >= len(records) * 0.25:
            print(f"  - Bônus recycle +2 mudaria {cf2}/{len(records)} offline.")

    print("\nL. Recomendação (sem implementar comportamento)")
    if len(records) < 30:
        print(f"  - Amostra {len(records)}<30: continuar coleta antes de preference.")
    if pref >= len(records) * 0.35 and cf2 >= max(3, len(records) * 0.2):
        print("  - Candidato a testar preferência por recycle offline (não A/B ainda).")
    elif cls.get("recycle_loses_by_base_score"):
        print("  - Priorizar ajuste scoring backward/recycle no field eval (design only).")
    print("  - Evitar alimentar p9 na wing bloqueada (PreWingTrap); pausar cut-in.")
    print("  - Não alterar gameplay nesta fase.")


if __name__ == "__main__":
    main()
