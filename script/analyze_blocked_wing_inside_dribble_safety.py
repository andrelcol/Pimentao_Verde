#!/usr/bin/env python3
"""Analyze BlockedWingInsideDribbleSafetyAudit and fallback logs."""

from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter, defaultdict
from typing import Any

GATE_MIN_ABS_Y = 0.75
GATE_MAX_GAP = 1.5
GATE_OPP_MIN = 1.0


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


def list_matches(root: str) -> list[str]:
    return sorted(glob.glob(os.path.join(root, "match_*")))


def read_validation(match_dir: str) -> bool:
    path = os.path.join(match_dir, "archive_validation.json")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as f:
        return bool(json.load(f).get("valid"))


def load_events(roots: list[str], event_type: str) -> list[dict]:
    rows: list[dict] = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root.rstrip("/"))
        for match_dir in list_matches(root):
            if not read_validation(match_dir):
                continue
            match = os.path.basename(match_dir)
            for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
                for r in load_jsonl(f):
                    if r.get("type") == event_type:
                        r = dict(r)
                        r["_batch"] = batch
                        r["_match"] = match
                        r["_root"] = root
                        rows.append(r)
    return rows


def fallback_from_trace(roots: list[str]) -> list[dict]:
    """Reconstruct partial safety rows from selection_trace when audit absent."""
    rows: list[dict] = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root.rstrip("/"))
        for match_dir in list_matches(root):
            if not read_validation(match_dir):
                continue
            match = os.path.basename(match_dir)
            p = os.path.join(match_dir, "player_09_decision.jsonl")
            for r in load_jsonl(p):
                if r.get("type") != "blocked_wing_inside_dribble_selection_trace":
                    continue
                inside = r.get("best_inside_first_step") or {}
                sel = r.get("selected_final") or {}
                if not inside:
                    continue
                dist = sel.get("selected_final_dist_to_goal") or inside.get("target_dist_to_goal")
                if dist is None or not (35 < float(dist) <= 60):
                    continue
                inside_score = float(inside.get("score", -1e10))
                sel_score = float(
                    sel.get("selected_final_score")
                    or sel.get("selected_score")
                    or 0
                )
                safe = bool(inside.get("safe_with_noise")) and float(inside.get("danger", 99)) <= 0
                rows.append(
                    {
                        "type": "blocked_wing_inside_dribble_safety_audit_fallback",
                        "cycle": r.get("cycle"),
                        "_batch": batch,
                        "_match": match,
                        "_root": root,
                        "inside_safe": safe,
                        "inside_score": inside_score,
                        "selected_score": sel_score,
                        "inside_delta_abs_y": float(
                            inside.get("delta_abs_y")
                            or inside.get("expected_delta_abs_y")
                            or 0
                        ),
                        "unsafe_reason": "inside_not_safe" if not safe else "",
                        "inside_vs_selected": "",
                        "selected_action": sel.get("selected_action_type", ""),
                        "selected_safe": bool(sel.get("selected_from_safe_candidate")),
                        "inside_nearest_opponent_dist": float(
                            inside.get("nearest_opponent_dist", -1) or -1
                        ),
                        "micro_variations": [],
                        "after_5": {},
                        "_fallback": True,
                    }
                )
    return rows


def micro_safe_count(row: dict) -> int:
    micro = row.get("micro_variations") or []
    return sum(1 for m in micro if m.get("would_be_safe") or m.get("safe_proxy"))


def print_report(roots: list[str]) -> None:
    safety = load_events(roots, "blocked_wing_inside_dribble_safety_audit")
    using_fallback = False
    if not safety:
        safety = fallback_from_trace(roots)
        using_fallback = bool(safety)

    valid_count = 0
    invalid_count = 0
    for root in roots:
        for d in list_matches(root):
            if read_validation(d):
                valid_count += 1
            else:
                invalid_count += 1

    print("=== BlockedWingInsideDribbleSafetyAudit ===\n")
    print("A. Lotes analisados")
    for r in roots:
        print(f"  {r}")
    if using_fallback:
        print("  (sem safety_audit — usando fallback selection_trace)")

    print("\nB. Partidas válidas/inválidas")
    print(f"  valid={valid_count} invalid={invalid_count}")

    blocked_wing = load_events(roots, "wing_blocked_corridor_exit_choice_score")
    if not blocked_wing:
        blocked_wing = load_events(roots, "wing_blocked_corridor_exit_audit")

    print("\nC. Eventos p9 wing 35–60 corredor bloqueado")
    print(f"  safety_audit rows: {len(safety)}")
    print(f"  choice_score/audit blocked: {len(blocked_wing)}")

    inside_rows = [r for r in safety if r.get("inside_score", -1e10) > -1e8]
    unsafe = [r for r in safety if not r.get("inside_safe")]
    unsafe_reasons = Counter(r.get("unsafe_reason") or "unknown" for r in unsafe)

    print("\nD. Inside candidate count")
    print(f"  {len(inside_rows)}")

    print("\nE. Inside unsafe count")
    print(f"  {len(unsafe)}")

    print("\nF. Motivos inside_not_safe (unsafe_reason)")
    for reason, n in unsafe_reasons.most_common():
        print(f"  {reason}: {n}")

    vs = Counter(r.get("inside_vs_selected") or "unknown" for r in safety)
    print("\nG. Comparação inside vs selected")
    for k, n in vs.most_common():
        print(f"  {k}: {n}")

    print("\nH. Follow-up +5 selected quando inside unsafe")
    fu = Counter()
    for r in unsafe:
        a5 = r.get("after_5") or {}
        if a5.get("lost_possession"):
            fu["lost_possession"] += 1
        if a5.get("possession_kept"):
            fu["possession_kept"] += 1
        if a5.get("dist_improved"):
            fu["dist_improved"] += 1
    print(f"  {dict(fu)}")

    micro_any = sum(1 for r in safety if micro_safe_count(r) > 0)
    micro_total = sum(micro_safe_count(r) for r in safety)
    print("\nI. Micro-variações would_be_safe")
    print(f"  events with >=1 safe variant: {micro_any}/{len(safety)}")
    print(f"  total safe variants: {micro_total}")
    if not using_fallback:
        labels = Counter()
        for r in safety:
            for m in r.get("micro_variations") or []:
                if m.get("would_be_safe") or m.get("safe_proxy"):
                    labels[m.get("label", "?")] += 1
        for lab, n in labels.most_common(10):
            print(f"    {lab}: {n}")

    print("\nJ. Top 20 inside unsafe por pouco (opp dist target)")
    close = sorted(
        unsafe,
        key=lambda r: float(r.get("inside_nearest_opponent_dist", 999)),
    )[:20]
    for i, r in enumerate(close, 1):
        print(
            f"  {i}. {r['_match']} c{r.get('cycle')} reason={r.get('unsafe_reason')} "
            f"opp_tgt={r.get('inside_nearest_opponent_dist', r.get('inside_target_nearest_opponent')):.2f} "
            f"dY={r.get('inside_delta_abs_y', 0):.2f}"
        )

    print("\nK. Top 20 perdas +5 após selected dribble (inside unsafe)")
    lost = []
    for r in unsafe:
        a5 = r.get("after_5") or {}
        if a5.get("lost_possession") and r.get("selected_action") == "dribble":
            lost.append(r)
    for i, r in enumerate(lost[:20], 1):
        print(f"  {i}. {r['_match']} c{r.get('cycle')} unsafe={r.get('unsafe_reason')}")

    print("\nL. Diagnóstico")
    if not safety:
        print("  Sem eventos safety_audit — rodar coleta com binário novo.")
    elif unsafe_reasons.get("opponent_too_close_to_target", 0) + unsafe_reasons.get(
        "opponent_too_close_to_path", 0
    ) >= len(unsafe) * 0.4:
        print("  inside é marcado unsafe sobretudo por proximidade de adversário ao alvo/caminho.")
    elif unsafe_reasons.get("danger_eval_high", 0) >= len(unsafe) * 0.3:
        print("  danger_eval penaliza inside mais que line na mesma zona.")
    elif unsafe_reasons.get("target_not_reachable", 0) + unsafe_reasons.get(
        "actgen_opponent_reaches_first", 0
    ) >= len(unsafe) * 0.2:
        print("  alvo inside é agressivo demais (actgen reach falha).")
    elif vs.get("selected_safer", 0) >= len(safety) * 0.5:
        print("  selected line/mixed é sistematicamente mais seguro que inside no 1º passo.")
    else:
        print("  mix de fatores — ver failed_gates nos logs.")

    if micro_any > len(unsafe) * 0.3:
        print("  micro-variações: alvo menos agressivo poderia ser safe (dry-run).")
    elif micro_any == 0 and not using_fallback:
        print("  micro-variações: nem versões conservadoras passam safe_proxy.")

    print("\nM. Próximo experimento (sem implementar comportamento)")
    if using_fallback:
        print("  1) Re-coletar com BlockedWingInsideDribbleSafetyAudit habilitado.")
    if micro_any > 0:
        print("  2) Avaliar ajuste de alvo inside (gerador), não preference local.")
    else:
        print("  2) Inside cut-in pode ser intrinsecamente unsafe neste contexto — priorizar suporte/recycle.")
    print("  3) Não A/B inside preference até would_apply estimado >= 3.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--roots",
        nargs="+",
        default=[
            "/tmp/pv_debug/batch_runs/blocked_wing_inside_opportunity_20260528_222926",
            "/tmp/pv_debug/batch_runs/blocked_wing_inside_selection_trace_20260528",
            "/tmp/pv_debug/batch_runs/wing_blocked_corridor_exit_choice_score_20260528",
            "/tmp/pv_debug/batch_runs/wing_blocked_corridor_exit_audit_20260528",
        ],
    )
    args = ap.parse_args()
    existing = [r for r in args.roots if os.path.isdir(r)]
    if not existing:
        raise SystemExit("no valid roots")
    print_report(existing)


if __name__ == "__main__":
    main()
