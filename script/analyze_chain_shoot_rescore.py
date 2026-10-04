#!/usr/bin/env python3
"""
Offline contrafactual rescore for chain shoot traces.

Reads chain_shoot_generation_trace JSONL (with score decomposition fields).
Does NOT change gameplay — simulates alternative goal-terminal raw scores only
when the best shoot chain final state is in the opponent goal.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable, Optional

# Rinobot attacks +x; opponent goal line ~ +52.5
GOAL_LINE_X = 52.5
GOAL_LINE_EPS = 0.15
PITCH_HALF_LENGTH = 52.5
GOAL_HALF_WIDTH = 7.01

VARIANTS: dict[str, str] = {
    "A": "goal_terminal_score = 2_000_000",
    "B": "goal_terminal_score = 1_600_000",
    "C": "goal_terminal_score = 1_500_000 + current_shoot_raw",
    "D": "goal_terminal_score = can_shoot_bonus + self_bonus + current_shoot_raw",
    "E": "goal_terminal_score = max(current_raw, 2_000_000) in_goal only",
    "F": "goal_terminal_score = 1_500_000 + 1000 * open_angle",
}

CAN_SHOOT_BONUS = 1_000_000.0
SELF_SHOOT_BONUS = 500_000.0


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


def trainer_case_from_row(row: dict, archive_root: str) -> str:
    tc = row.get("trainer_case") or ""
    if tc:
        return tc
    for part in archive_root.split(os.sep):
        if part.endswith("_16m") or "blockers" in part or "open_goal" in part:
            return part
    return "unknown"


def g(row: dict, key: str, default=None):
    v = row.get(key, default)
    return default if v is None else v


def g_float(row: dict, key: str, default: float) -> float:
    v = row.get(key)
    if v is None:
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def has_decomposition(row: dict) -> bool:
    return g(row, "best_shoot_chain_raw_eval") is not None and g(
        row, "best_overall_score"
    ) is not None


def ball_in_opponent_goal(row: dict) -> bool:
    """Shoot-chain final state is in opponent goal (predict terminal)."""
    bx = g_float(row, "best_shoot_chain_final_ball_x", 0.0)
    by = abs(g_float(row, "best_shoot_chain_final_ball_y", 99.0))
    dist = g_float(row, "best_shoot_chain_final_dist_to_goal", 99.0)
    if bx >= GOAL_LINE_X - GOAL_LINE_EPS and by <= GOAL_HALF_WIDTH + 2.0:
        return True
    if dist <= 1.0 and bx > PITCH_HALF_LENGTH - 1.0:
        return True
    return False


def shoot_chain_eligible(row: dict) -> bool:
    if not has_decomposition(row):
        return False
    seq = str(g(row, "best_shoot_chain_sequence", "") or "")
    if "shoot" not in seq or int(g(row, "second_step_chain_contains_shoot_count", 0) or 0) <= 0:
        return False
    if not ball_in_opponent_goal(row):
        return False
    raw = g_float(row, "best_shoot_chain_raw_eval", 0.0)
    # In-goal branch uses 1000*open_angle (~ tens of thousands), not +1.5M can_shoot bonus
    if raw > 800_000.0:
        return False
    return True


def contrafactual_raw(row: dict, variant: str) -> Optional[float]:
    if not shoot_chain_eligible(row):
        return None
    current_raw = g_float(row, "best_shoot_chain_raw_eval", 0.0)
    open_angle = g_float(row, "best_shoot_chain_open_angle", 0.0)
    if variant == "A":
        return 2_000_000.0
    if variant == "B":
        return 1_600_000.0
    if variant == "C":
        return 1_500_000.0 + current_raw
    if variant == "D":
        return CAN_SHOOT_BONUS + SELF_SHOOT_BONUS + current_raw
    if variant == "E":
        return max(current_raw, 2_000_000.0)
    if variant == "F":
        return 1_500_000.0 + 1000.0 * open_angle
    return None


def rescore_shoot_chain(row: dict, variant: str) -> Optional[float]:
    new_raw = contrafactual_raw(row, variant)
    if new_raw is None:
        return None
    old_raw = g_float(row, "best_shoot_chain_raw_eval", 0.0)
    old_score = g_float(row, "best_shoot_chain_score", -1e15)
    # danger/spend/z_kick unchanged: final = old_score + (new_raw - old_raw)
    return old_score + (new_raw - old_raw)


def parse_first_second(seq: str) -> tuple[str, str]:
    parts = [p.strip() for p in seq.split("->") if p.strip()]
    first = parts[0] if parts else ""
    second = parts[1] if len(parts) > 1 else ""
    return first, second


def original_selected_action(row: dict) -> str:
    sel = str(g(row, "selected_action_type", "") or "").strip()
    if sel:
        return sel
    # Infer from best overall first action when chain picked dribble/pass/hold
    return str(g(row, "best_overall_first_action", "") or "unknown")


@dataclass
class VariantStats:
    cycles_total: int = 0
    eligible: int = 0
    shoot_wins: int = 0
    overall_unchanged: int = 0
    gaps_after: list = field(default_factory=list)
    first_actions: Counter = field(default_factory=Counter)
    second_actions: Counter = field(default_factory=Counter)
    contrafactual_selected: Counter = field(default_factory=Counter)
    seq_wins: Counter = field(default_factory=Counter)


def analyze_rows(rows: list[dict]) -> dict:
    by_case: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_case[r.get("_trainer_case", "unknown")].append(r)

    out: dict = {"cases": {}, "variants": {}}

    for case, case_rows in sorted(by_case.items()):
        case_report = {
            "n_trace": len(case_rows),
            "n_decomp": sum(1 for r in case_rows if has_decomposition(r)),
            "n_eligible": sum(1 for r in case_rows if shoot_chain_eligible(r)),
            "n_with_2nd_shoot": sum(
                1 for r in case_rows if int(g(r, "second_step_chain_contains_shoot_count", 0) or 0) > 0
            ),
            "original_gap_mean": None,
            "original_gap_median": None,
            "variants": {},
        }
        gaps_orig = [
            g_float(r, "score_gap_best_shoot_chain_vs_best_overall", 0.0)
            for r in case_rows
            if shoot_chain_eligible(r)
        ]
        if gaps_orig:
            case_report["original_gap_mean"] = round(statistics.mean(gaps_orig), 1)
            case_report["original_gap_median"] = round(statistics.median(gaps_orig), 1)

        for vid in VARIANTS:
            vs = VariantStats()
            for r in case_rows:
                vs.cycles_total += 1
                if not shoot_chain_eligible(r):
                    continue
                vs.eligible += 1
                overall = g_float(r, "best_overall_score", g_float(r, "best_overall_chain_score", -1e15))
                first_drib = g_float(r, "best_first_dribble_score", -1e15)
                new_shoot = rescore_shoot_chain(r, vid)
                if new_shoot is None:
                    continue
                competitor = max(overall, first_drib)
                gap_after = competitor - new_shoot
                vs.gaps_after.append(gap_after)
                seq = str(g(r, "best_shoot_chain_sequence", "") or "")
                fa, sa = parse_first_second(seq)
                if new_shoot > competitor + 1e-6:
                    vs.shoot_wins += 1
                    vs.first_actions[fa] += 1
                    vs.second_actions[sa] += 1
                    vs.seq_wins[seq] += 1
                    vs.contrafactual_selected["shoot"] += 1
                else:
                    vs.overall_unchanged += 1
                    orig_sel = original_selected_action(r)
                    vs.contrafactual_selected[orig_sel] += 1

            case_report["variants"][vid] = {
                "label": VARIANTS[vid],
                "eligible": vs.eligible,
                "shoot_wins": vs.shoot_wins,
                "win_rate": round(vs.shoot_wins / max(vs.eligible, 1), 4),
                "would_best_chain_contains_shoot": vs.shoot_wins,
                "gap_after_mean": round(statistics.mean(vs.gaps_after), 1) if vs.gaps_after else None,
                "gap_after_median": round(statistics.median(vs.gaps_after), 1) if vs.gaps_after else None,
                "first_action_if_shoot_wins": dict(vs.first_actions.most_common(6)),
                "second_action_if_shoot_wins": dict(vs.second_actions.most_common(6)),
                "winning_sequences": dict(vs.seq_wins.most_common(6)),
                "contrafactual_selected": dict(vs.contrafactual_selected.most_common(8)),
            }
        out["cases"][case] = case_report

    # Global variant rollup
    all_rows = rows
    for vid in VARIANTS:
        vs = VariantStats()
        for r in all_rows:
            if not shoot_chain_eligible(r):
                continue
            vs.eligible += 1
            overall = float(g(r, "best_overall_score", g(r, "best_overall_chain_score", -1e15)) or -1e15)
            first_drib = float(g(r, "best_first_dribble_score", -1e15) or -1e15)
            new_shoot = rescore_shoot_chain(r, vid)
            if new_shoot is None:
                continue
            competitor = max(overall, first_drib)
            vs.gaps_after.append(competitor - new_shoot)
            if new_shoot > competitor + 1e-6:
                vs.shoot_wins += 1
                fa, sa = parse_first_second(str(g(r, "best_shoot_chain_sequence", "")))
                vs.first_actions[fa] += 1
                vs.second_actions[sa] += 1
                vs.seq_wins[str(g(r, "best_shoot_chain_sequence", ""))] += 1
        out["variants"][vid] = {
            "label": VARIANTS[vid],
            "eligible": vs.eligible,
            "shoot_wins": vs.shoot_wins,
            "win_rate": round(vs.shoot_wins / max(vs.eligible, 1), 4),
            "gap_after_median": round(statistics.median(vs.gaps_after), 1) if vs.gaps_after else None,
            "first_action_if_shoot_wins": dict(vs.first_actions.most_common(5)),
            "winning_sequences": dict(vs.seq_wins.most_common(5)),
        }

    return out


def load_batch_roots(roots: list[str]) -> list[dict]:
    """Load traces; later batches with decomp override same (case,cycle,unum)."""
    index: dict[tuple, dict] = {}
    for root in roots:
        if not os.path.isdir(root):
            continue
        for case_dir in sorted(glob.glob(os.path.join(root, "*"))):
            if not os.path.isdir(case_dir):
                continue
            case_name = os.path.basename(case_dir)
            for f in glob.glob(os.path.join(case_dir, "**", "player_*_decision.jsonl"), recursive=True):
                for r in load_jsonl(f):
                    if r.get("type") != "chain_shoot_generation_trace":
                        continue
                    key = (
                        case_name,
                        int(g(r, "cycle", -1)),
                        int(g(r, "unum", -1)),
                    )
                    r["_trainer_case"] = trainer_case_from_row(r, case_dir)
                    r["_batch_root"] = root
                    prev = index.get(key)
                    if prev is None:
                        index[key] = r
                    elif has_decomposition(r) and not has_decomposition(prev):
                        index[key] = r
                    elif has_decomposition(r) and has_decomposition(prev):
                        index[key] = r
                    # else: keep prev when new row lacks decomposition
    return list(index.values())


# Lower index = less aggressive terminal rescale
VARIANT_AGGRESSIVENESS = ["F", "C", "D", "B", "E", "A"]


def minimal_variant_to_win(report: dict, threshold: float = 0.95) -> Optional[str]:
    winners = [
        vid
        for vid, v in report.get("variants", {}).items()
        if v.get("eligible", 0) > 0 and v.get("win_rate", 0) >= threshold
    ]
    if not winners:
        cand = [
            (vid, v["win_rate"])
            for vid, v in report.get("variants", {}).items()
            if v.get("eligible", 0) > 0
        ]
        return max(cand, key=lambda x: x[1])[0] if cand else None
    winners.sort(key=lambda v: VARIANT_AGGRESSIVENESS.index(v))
    return winners[0]


def print_report(report: dict, batch_label: str) -> None:
    print(f"\n# Batch: {batch_label}")
    print("## A. Casos analisados")
    for case, cr in report["cases"].items():
        print(
            f"- [{case}] traces={cr['n_trace']} decomp={cr['n_decomp']} "
            f"eligible_in_goal={cr['n_eligible']} 2nd_shoot={cr['n_with_2nd_shoot']}"
        )

    print("\n## B. Score original (gap overall - shoot chain)")
    for case, cr in report["cases"].items():
        print(
            f"- [{case}] gap_mean={cr['original_gap_mean']} "
            f"gap_median={cr['original_gap_median']}"
        )

    print("\n## C–D. Variantes (global rollup)")
    for vid in sorted(VARIANTS):
        v = report["variants"].get(vid, {})
        print(
            f"  {vid}: {v.get('label')} | eligible={v.get('eligible')} "
            f"shoot_wins={v.get('shoot_wins')} win_rate={v.get('win_rate')} "
            f"gap_after_median={v.get('gap_after_median')}"
        )
        if v.get("winning_sequences"):
            print(f"      sequences={v.get('winning_sequences')}")
        if v.get("first_action_if_shoot_wins"):
            print(f"      1st_action={v.get('first_action_if_shoot_wins')}")

    mv = minimal_variant_to_win(report, threshold=0.95)
    mv50 = minimal_variant_to_win(report, threshold=0.5)
    print(f"\n## E. Variante mínima (≥95% win): {mv or 'nenhuma'}")
    print(f"## E. Variante mínima (≥50% win): {mv50 or 'nenhuma'}")

    print("\n## F–G. Por caso trainer")
    for case, cr in report["cases"].items():
        print(f"\n### {case}")
        for vid in sorted(VARIANTS):
            v = cr["variants"].get(vid, {})
            print(
                f"  {vid}: wins={v.get('shoot_wins')}/{v.get('eligible')} "
                f"({v.get('win_rate')}) gap_after_med={v.get('gap_after_median')}"
            )
            if v.get("first_action_if_shoot_wins"):
                print(f"    1st={v.get('first_action_if_shoot_wins')} 2nd={v.get('second_action_if_shoot_wins')}")

    print("\n## H. Diagnóstico e recomendação")
    g_elig = report["variants"].get("A", {}).get("eligible", 0)
    g_wins_a = report["variants"].get("A", {}).get("shoot_wins", 0)
    if g_elig == 0:
        print(
            "- Sem traces com decomposição + bola no gol. "
            "Use batch inside17_score_decomp_* ou re-rode controlled 120s."
        )
    elif g_wins_a >= g_elig * 0.95:
        print(
            "- Rescale terminal do gol (variantes A–F) faria dribble->shoot vencer "
            "na maioria dos ciclos elegíveis **sem** first-step shoot."
        )
        print(
            "- Primeira ação contrafactual continua **dribble** (shoot no 2º elo); "
            "selected_action executado pode seguir SmartShoot fora da chain."
        )
    else:
        print(
            "- Rescale terminal sozinho **não** basta em todos os ciclos; "
            "avaliar variante mínima acima ou first-step shoot em experimento separado."
        )
    print("\n### Riscos por variante")
    print("- A/E (2M): pode supervalorizar qualquer predict in-goal falso-positivo.")
    print("- B (1.6M): ainda acima do bônus can_shoot; risco moderado.")
    print("- C/D/F: escalonado com open_angle/raw; mais seletivo em chutes ruins.")
    print("- D: replica bônus can_shoot+self no terminal — alinhado ao dribble ~1.5M.")
    print("\n### Próximo passo comportamental (não implementar agora)")
    print("1. A/B só de terminal goal score no evaluator (uma variante, ex. D ou F).")
    print("2. Se first-step selection ainda falhar: experimento separado min=1 shoot.")

    print("\n## I. Top perdas por pouco (variante D, gap_after < 50k)")
    close = []
    for r in report.get("_rows", []):
        if not shoot_chain_eligible(r):
            continue
        overall = g_float(r, "best_overall_score", g_float(r, "best_overall_chain_score", -1e15))
        first_drib = g_float(r, "best_first_dribble_score", -1e15)
        ns = rescore_shoot_chain(r, "D")
        if ns is None:
            continue
        gap_after = max(overall, first_drib) - ns
        if 0 <= gap_after < 50_000:
            close.append((gap_after, r))
    for gap_after, r in sorted(close, key=lambda t: t[0])[:20]:
        print(
            f"  cycle={r.get('cycle')} case={r.get('_trainer_case')} gap_after={gap_after:.1f} "
            f"seq={r.get('best_shoot_chain_sequence')}"
        )

    print("\n## J. Top dribble outlier (1-pass, bonus>=1.5M, shoot still loses)")
    outliers = []
    for r in report.get("_rows", []):
        if not shoot_chain_eligible(r):
            continue
        if g_float(r, "best_first_dribble_eval_shoot_bonus", 0) < 1_400_000:
            continue
        gap = g_float(r, "score_gap_best_shoot_chain_vs_best_overall", 0)
        outliers.append((gap, r))
    for gap, r in sorted(outliers, key=lambda t: t[0], reverse=True)[:20]:
        print(
            f"  cycle={r.get('cycle')} gap_orig={gap:.0f} "
            f"overall={r.get('best_overall_sequence')} shoot={r.get('best_shoot_chain_sequence')}"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="Offline chain shoot rescore dry-run")
    ap.add_argument(
        "--batch-root",
        action="append",
        default=[],
        help="Archive root(s); later roots override same cycle if decomp present",
    )
    ap.add_argument(
        "--label",
        default="combined",
        help="Label for printed report",
    )
    args = ap.parse_args()

    default_roots = [
        "/tmp/pv_debug/batch_runs/inside17_trace_20260527",
        "/tmp/pv_debug/batch_runs/inside17_second_step_20260527",
        "/tmp/pv_debug/batch_runs/inside17_score_decomp_20260527",
    ]
    roots = args.batch_root or default_roots
    rows = load_batch_roots(roots)
    if not rows:
        print("Nenhum chain_shoot_generation_trace encontrado.")
        return

    report = analyze_rows(rows)
    report["_rows"] = rows
    print_report(report, args.label)


if __name__ == "__main__":
    main()
