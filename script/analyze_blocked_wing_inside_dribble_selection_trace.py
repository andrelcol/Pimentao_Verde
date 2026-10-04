#!/usr/bin/env python3
"""Analyze BlockedWingInsideDribbleSelectionTrace events."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter
from typing import Any


def load_jsonl(path: str):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def load_events(roots: list[str]) -> list[dict]:
    rows: list[dict] = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root)
        for d in sorted(glob.glob(os.path.join(root, "match_*"))):
            mid = os.path.basename(d)
            for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
                for r in load_jsonl(f):
                    if r.get("type") == "blocked_wing_inside_dribble_selection_trace":
                        r = dict(r)
                        r["_batch"] = batch
                        r["_match"] = mid
                        rows.append(r)
    return rows


def mean_or_none(vals: list[float]) -> float | None:
    return statistics.mean(vals) if vals else None


def nested(r: dict, *keys, default=None):
    cur = r
    for k in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
    return cur if cur is not None else default


def analyze_roots(roots: list[str]) -> dict[str, Any]:
    rows = load_events(roots)
    batches = sorted({r.get("_batch", "?") for r in rows})

    inside_wins_first = 0
    inside_loses_final = 0
    choose_better = 0
    safe_filter = 0
    reasons = Counter(r.get("inside_loses_reason", "unknown") for r in rows)

    cf_keys = [
        "would_select_inside_if_use_first_step_score_only",
        "would_select_inside_if_bonus_inside_plus_0_5",
        "would_select_inside_if_bonus_inside_plus_1",
        "would_select_inside_if_penalize_line_dribble_minus_1",
        "would_select_inside_if_ignore_second_step_advantage",
        "would_select_inside_if_choose_best_first_action_by_score",
    ]
    cf = Counter()
    for r in rows:
        c = r.get("counterfactual") or {}
        for k in cf_keys:
            if c.get(k):
                cf[k] += 1

        inside = r.get("best_inside_first_step") or {}
        sel = r.get("selected_final") or {}
        inside_score = float(inside.get("score", -1e10) or -1e10)
        sel_first = float(sel.get("selected_first_action_score", -1e10) or -1e10)
        sel_final = float(sel.get("selected_final_score", -1e10) or -1e10)
        if inside_score > sel_first + 1e-6:
            inside_wins_first += 1
        if inside_score > sel_final + 1e-6:
            inside_loses_final += 1
        if not sel.get("selected_is_raw_best", True):
            choose_better += 1
        if not sel.get("selected_from_safe_candidate") and inside_score > sel_first + 1e-6:
            safe_filter += 1

    ranked = []
    for r in rows:
        inside = r.get("best_inside_first_step") or {}
        sel = r.get("selected_final") or {}
        gap = float(nested(r, "gaps", "selected_final_minus_inside_first_step", default=0) or 0)
        ranked.append(
            {
                "batch": r.get("_batch"),
                "match": r.get("_match"),
                "cycle": r.get("cycle"),
                "gap": gap,
                "inside_score": inside.get("score"),
                "sel_type": sel.get("selected_action_type"),
                "sel_seq": sel.get("selected_chain_sequence"),
                "inside_chain": nested(r, "best_inside_chain", "chain_sequence"),
                "line_chain": nested(r, "best_line_chain", "chain_sequence"),
                "reason": r.get("inside_loses_reason"),
                "line_minus_inside": nested(r, "gaps", "best_line_chain_minus_best_inside_chain"),
            }
        )
    ranked.sort(key=lambda x: x["gap"])

    n = len(rows)
    diag = "insufficient_data"
    next_exp = "run dry-run batch with new log type"
    if n >= 5:
        first_win_rate = inside_wins_first / n
        multi_step = reasons.get("multi_step_future_score_prefers_line", 0)
        first_higher_chain_lower = reasons.get(
            "first_step_score_higher_but_chain_score_lower", 0
        )
        if first_win_rate >= 0.6 and multi_step + first_higher_chain_lower >= n * 0.4:
            diag = "multi_step_prefere_line_horizon"
            next_exp = (
                "Dry-run: comparar best_inside_chain vs best_line_chain follow-up +5; "
                "se inside chain score >= line, testar tie-break first-action central."
            )
        elif cf.get("would_select_inside_if_use_first_step_score_only", 0) >= n * 0.7:
            diag = "first_step_wins_but_final_chain_search_differs"
            next_exp = (
                "Investigar se firstStepCandidates score (1-link) diverge do chain score "
                "multi-step; dry-run escolher max first-step inside quando blocked corridor."
            )
        elif choose_better >= n * 0.25:
            diag = "choose_better_heuristic_overrides"
            next_exp = "Log choose_better_action inputs; dry-run desativar choose_better só p9 wing blocked."
        elif reasons.get("chain_pruned", 0) >= 2:
            diag = "inside_chain_pruned_before_queue"
            next_exp = "Aumentar max_evaluate_limit dry-run ou priorizar enqueue inside cut-in."
        else:
            diag = "final_chain_score_beats_inside"
            next_exp = (
                "Dry-run A/B +1 inside bonus quando corredor bloqueado; medir left_wing +5."
            )

    return {
        "A_batches": batches,
        "B_events": n,
        "C_inside_wins_first_step": inside_wins_first,
        "D_inside_score_beats_selected_final": inside_loses_final,
        "E_choose_better_overrides": choose_better,
        "E_safe_filter_signals": safe_filter,
        "F_reasons": dict(reasons),
        "G_top20": ranked[:20],
        "H_counterfactual": dict(cf),
        "I_diagnosis": diag,
        "J_next_experiment": next_exp,
        "mean_gap_final_minus_inside_first": mean_or_none(
            [float(nested(r, "gaps", "selected_final_minus_inside_first_step", default=0) or 0) for r in rows]
        ),
        "mean_line_minus_inside_chain": mean_or_none(
            [
                float(nested(r, "gaps", "best_line_chain_minus_best_inside_chain") or 0)
                for r in rows
                if nested(r, "gaps", "best_line_chain_minus_best_inside_chain") is not None
            ]
        ),
    }


def print_report(rep: dict[str, Any]) -> None:
    print("=== BlockedWingInsideDribbleSelectionTrace ===\n")
    print("A. Lotes:", ", ".join(rep["A_batches"]) or "(nenhum)")
    print("B. Eventos:", rep["B_events"])
    print("\nC. Inside vence first-step score:", rep["C_inside_wins_first_step"])
    print("D. Inside score > selected final:", rep["D_inside_score_beats_selected_final"])
    print("E. choose_better overrides:", rep["E_choose_better_overrides"])
    print("E. safe-filter signals:", rep["E_safe_filter_signals"])
    print("\nF. Motivos perda:", rep["F_reasons"])
    print(
        "\nGaps médios: final-inside_first=",
        rep["mean_gap_final_minus_inside_first"],
        " line_chain-inside_chain=",
        rep["mean_line_minus_inside_chain"],
    )
    print("\nH. Contrafactuais:")
    for k, v in sorted(rep["H_counterfactual"].items()):
        print(f"  {k}: {v}")
    print("\nG. Top 20 inside melhor mas não escolhido (gap final-inside_first crescente):")
    for i, c in enumerate(rep["G_top20"], 1):
        print(
            f"  {i}. {c['batch']}/{c['match']} c{c['cycle']} gap={c['gap']:.2f} "
            f"inside={c['inside_score']} sel={c['sel_type']} seq={c['sel_seq']} "
            f"reason={c['reason']} line-inside={c['line_minus_inside']}"
        )
    print("\nI. Diagnóstico:", rep["I_diagnosis"])
    print("\nJ. Próximo experimento:", rep["J_next_experiment"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "roots",
        nargs="*",
        default=[
            "/tmp/pv_debug/batch_runs/wing_blocked_corridor_exit_choice_score_20260528",
            "/tmp/pv_debug/batch_runs/wing_blocked_corridor_exit_audit_20260528",
            "/tmp/pv_debug/batch_runs/wing_pass_lane_blocker_audit_20260528",
        ],
    )
    args = ap.parse_args()
    rep = analyze_roots(args.roots)
    print_report(rep)


if __name__ == "__main__":
    main()
