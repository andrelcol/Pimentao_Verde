#!/usr/bin/env python3
"""Analyze WingBlockedCorridorExitChoiceScore: selected vs recycle vs inside."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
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
        for d in sorted(glob.glob(os.path.join(root, "match_*"))):
            mid = os.path.basename(d)
            for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
                for r in load_jsonl(f):
                    if r.get("type") == "wing_blocked_corridor_exit_choice_score":
                        r = dict(r)
                        r["_batch"] = os.path.basename(root)
                        r["_match"] = mid
                        rows.append(r)
    return rows


def mean_or_none(vals: list[float]) -> float | None:
    if not vals:
        return None
    return statistics.mean(vals)


def pct(n: int, d: int) -> str:
    if d == 0:
        return "n/a"
    return f"{100.0 * n / d:.1f}%"


def horizon_stats(rows: list[dict], key: str) -> dict[str, Any]:
    n = 0
    counters = Counter()
    for r in rows:
        h = r.get(key) or {}
        if not h.get("cycle"):
            continue
        n += 1
        for k in (
            "possession_kept",
            "kickable",
            "dist_improved",
            "abs_y_improved",
            "left_wing",
            "lost_possession",
            "bucket_35_45",
            "bucket_30_35",
            "bucket_17_30",
        ):
            if h.get(k):
                counters[k] += 1
    return {"n": n, **{k: counters[k] for k in counters}}


def score_summary(rows: list[dict], key: str) -> dict[str, Any]:
    scores = []
    bases = []
    dangers = []
    for r in rows:
        d = r.get(key)
        if not d:
            continue
        if d.get("score") is not None:
            scores.append(float(d["score"]))
        if d.get("base_field_score") is not None:
            bases.append(float(d["base_field_score"]))
        if d.get("danger_eval") is not None:
            dangers.append(float(d["danger_eval"]))
    return {
        "n": len(scores),
        "mean_score": mean_or_none(scores),
        "mean_base": mean_or_none(bases),
        "mean_danger": mean_or_none(dangers),
    }


def counterfactual_counts(rows: list[dict]) -> dict[str, int]:
    keys = [
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_1",
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_2",
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_3",
        "would_choose_recycle_if_bonus_safe_recycle_plus_1",
        "would_choose_recycle_if_bonus_safe_recycle_plus_2",
        "would_choose_recycle_if_bonus_safe_recycle_plus_3",
        "would_choose_inside_if_bonus_dribble_inside_plus_1",
        "would_choose_inside_if_bonus_dribble_inside_plus_2",
        "would_choose_inside_if_bonus_dribble_inside_plus_3",
    ]
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        cf = r.get("counterfactual") or {}
        for k in keys:
            if cf.get(k):
                out[k] += 1
    return dict(out)


def top_cases(
    rows: list[dict],
    alt_key: str,
    delta_key: str,
    n: int = 20,
) -> list[dict]:
    ranked = []
    for r in rows:
        alt = r.get(alt_key)
        if not alt:
            continue
        deltas = r.get("deltas") or {}
        gap = deltas.get(delta_key)
        if gap is None:
            gap = float(r.get("selected", {}).get("score", 0)) - float(
                alt.get("score", 0)
            )
        ranked.append(
            {
                "batch": r.get("_batch"),
                "match": r.get("_match"),
                "cycle": r.get("anchor_cycle", r.get("cycle")),
                "gap": gap,
                "selected_type": (r.get("selected") or {}).get("action_type"),
                "selected_score": (r.get("selected") or {}).get("score"),
                "alt_score": alt.get("score"),
                "alt_base": alt.get("base_field_score"),
                "alt_predicted_x": alt.get("predicted_final_ball_x"),
                "sel_predicted_x": (r.get("selected") or {}).get("predicted_final_ball_x"),
                "reason": r.get("probable_reason"),
                "pass_direction": alt.get("pass_direction"),
            }
        )
    ranked.sort(key=lambda x: x["gap"])
    return ranked[:n]


def diagnose(rows: list[dict], cf: dict[str, int]) -> tuple[str, str]:
    n = len(rows)
    if n == 0:
        return "insufficient_data", "run dry-run batch with new log type"

    reasons = Counter(r.get("probable_reason", "unknown") for r in rows)
    sel_types = Counter((r.get("selected") or {}).get("action_type") for r in rows)
    dribble_n = sel_types.get("dribble", 0)

    recycle_wins_p1 = cf.get("would_choose_recycle_if_bonus_safe_recycle_plus_1", 0)
    inside_wins_p1 = cf.get("would_choose_inside_if_bonus_dribble_inside_plus_1", 0)
    penalize_p1 = cf.get(
        "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_1", 0
    )

    ball_x = reasons.get("selected_dribble_has_higher_ball_x", 0)
    recycle_base = reasons.get("recycle_lower_base_score", 0)

    inside_rows = sum(1 for r in rows if r.get("best_dribble_inside"))
    inside_flip_rate = inside_wins_p1 / inside_rows if inside_rows else 0.0
    recycle_rows = sum(1 for r in rows if r.get("best_safe_recycle"))
    recycle_flip_rate = recycle_wins_p1 / recycle_rows if recycle_rows else 0.0

    if inside_flip_rate >= 0.75 and inside_rows >= 5:
        primary = "preferir_cut_in_dribble_inside"
        exp = (
            "Dry-run A/B: bônus +1 em dribble_inside (cut-in) com corredor 10/11 bloqueado; "
            "medir left_wing +5, dist_to_goal e posse; não mexer em recycle backward ainda."
        )
    elif ball_x >= n * 0.4 or recycle_base >= n * 0.35:
        primary = "preferir_recycle_ou_penalizar_drible_bloqueado"
        exp = (
            "A/B leve: penalidade -1..-2 em drible wing line quando corredor 10/11 "
            "bloqueado, ou bônus +1 em safe_recycle; medir posse +5 e dist_to_goal."
        )
    elif recycle_flip_rate >= 0.4:
        primary = "preferir_recycle"
        exp = "Bônus +1 em safe_recycle backward/support; validar se posse +5 melhora vs drible line."
    elif penalize_p1 >= dribble_n * 0.5 and dribble_n >= 5:
        primary = "penalizar_drible_bloqueado"
        exp = "Dry-run penalidade -1 no score do drible line/mixed selecionado; validar recycle escolhido."
    else:
        primary = "manter_comportamento_atual"
        exp = (
            "Ampliar amostra (6×300s) antes de scoring; gaps pequenos ou follow-up "
            "ruim também em recycle/inside."
        )
    return primary, exp


def analyze_roots(roots: list[str]) -> dict[str, Any]:
    rows = load_events(roots)
    batches = sorted({r.get("_batch", "?") for r in rows})

    sel_types = Counter((r.get("selected") or {}).get("action_type") for r in rows)
    reasons = Counter(r.get("probable_reason", "unknown") for r in rows)
    recycle_dirs = Counter(
        (r.get("best_safe_recycle") or {}).get("pass_direction", "n/a") for r in rows
    )
    recycle_dirs.pop("n/a", None)

    has_recycle = sum(1 for r in rows if r.get("best_safe_recycle"))
    has_inside = sum(1 for r in rows if r.get("best_dribble_inside"))

    deltas_recycle = [
        float(r["deltas"]["selected_score_minus_recycle_score"])
        for r in rows
        if (r.get("deltas") or {}).get("selected_score_minus_recycle_score") is not None
    ]
    deltas_inside = [
        float(r["deltas"]["selected_score_minus_inside_score"])
        for r in rows
        if (r.get("deltas") or {}).get("selected_score_minus_inside_score") is not None
    ]

    cf = counterfactual_counts(rows)
    dribble_rows = [
        r for r in rows if (r.get("selected") or {}).get("action_type") == "dribble"
    ]

    follow_1 = horizon_stats(dribble_rows, "selected_followup_after_1")
    follow_5 = horizon_stats(dribble_rows, "selected_followup_after_5")

    diag, next_exp = diagnose(rows, cf)

    return {
        "A_batches": batches,
        "B_events": len(rows),
        "has_recycle": has_recycle,
        "has_inside": has_inside,
        "C_selected_types": dict(sel_types),
        "C_score_selected": score_summary(rows, "selected"),
        "C_score_recycle": score_summary(rows, "best_safe_recycle"),
        "C_score_inside": score_summary(rows, "best_dribble_inside"),
        "C_mean_delta_selected_minus_recycle": mean_or_none(deltas_recycle),
        "C_mean_delta_selected_minus_inside": mean_or_none(deltas_inside),
        "D_probable_reasons": dict(reasons),
        "D_recycle_pass_directions": dict(recycle_dirs),
        "E_dribble_followup_1": follow_1,
        "E_dribble_followup_5": follow_5,
        "F_counterfactual": cf,
        "G_top_recycle_better": top_cases(
            rows,
            "best_safe_recycle",
            "selected_score_minus_recycle_score",
        ),
        "H_top_inside_better": top_cases(
            rows,
            "best_dribble_inside",
            "selected_score_minus_inside_score",
        ),
        "I_diagnosis": diag,
        "J_next_experiment": next_exp,
    }


def print_report(rep: dict[str, Any]) -> None:
    print("=== WingBlockedCorridorExitChoiceScore ===\n")
    print("A. Lotes analisados:", ", ".join(rep["A_batches"]) or "(nenhum)")
    print("B. Eventos:", rep["B_events"], f"(recycle={rep['has_recycle']}, inside={rep['has_inside']})")
    print("\nC. Scores (médias)")
    for label, key in (
        ("selected", "C_score_selected"),
        ("recycle", "C_score_recycle"),
        ("inside", "C_score_inside"),
    ):
        s = rep[key]
        print(
            f"  {label}: n={s['n']} score={s['mean_score']} base={s['mean_base']} danger={s['mean_danger']}"
        )
    print(
        f"  Δ selected-recycle (média): {rep['C_mean_delta_selected_minus_recycle']}"
    )
    print(
        f"  Δ selected-inside (média): {rep['C_mean_delta_selected_minus_inside']}"
    )
    print("\nC. Selected action types:", rep["C_selected_types"])

    print("\nD. Motivos prováveis:", rep["D_probable_reasons"])
    print("D. Recycle pass_direction:", rep["D_recycle_pass_directions"])

    e1 = rep["E_dribble_followup_1"]
    e5 = rep["E_dribble_followup_5"]
    print("\nE. Follow-up dribbles selecionados")
    for tag, e in [("+1", e1), ("+5", e5)]:
        n = e.get("n", 0)
        print(
            f"  {tag}: n={n} lost={e.get('lost_possession',0)} ({pct(e.get('lost_possession',0),n)}) "
            f"dist+={e.get('dist_improved',0)} left_wing={e.get('left_wing',0)}"
        )

    print("\nF. Contrafactuais (contagens true):")
    for k, v in sorted(rep["F_counterfactual"].items()):
        print(f"  {k}: {v}")

    print("\nG. Top 20 recycle parecia melhor (menor gap selected-recycle):")
    for i, c in enumerate(rep["G_top_recycle_better"][:20], 1):
        print(
            f"  {i}. {c['batch']}/{c['match']} c{c['cycle']} gap={c['gap']:.2f} "
            f"sel={c['selected_type']}@{c['selected_score']:.1f} rec={c['alt_score']:.1f} "
            f"px sel={c['sel_predicted_x']} rec={c['alt_predicted_x']} {c['reason']}"
        )

    print("\nH. Top 20 inside parecia melhor:")
    for i, c in enumerate(rep["H_top_inside_better"][:20], 1):
        print(
            f"  {i}. {c['batch']}/{c['match']} c{c['cycle']} gap={c['gap']:.2f} "
            f"sel={c['selected_type']} inside={c['alt_score']:.1f} {c['reason']}"
        )

    print("\nI. Diagnóstico:", rep["I_diagnosis"])
    print("\nJ. Próximo experimento (não implementar agora):", rep["J_next_experiment"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "roots",
        nargs="*",
        default=[
            "/tmp/pv_debug/batch_runs/wing_blocked_corridor_exit_audit_20260528",
            "/tmp/pv_debug/batch_runs/wing_pass_lane_blocker_audit_20260528",
            "/tmp/pv_debug/batch_runs/wing_choice_score_diag_20260528",
        ],
    )
    args = ap.parse_args()
    rep = analyze_roots(args.roots)
    print_report(rep)


if __name__ == "__main__":
    main()
