#!/usr/bin/env python3
"""Analyze chain_shoot_generation_trace with score decomposition."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict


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


def match_dirs(root: str) -> list[str]:
    out: list[str] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        if os.path.isfile(os.path.join(md, "match_meta.jsonl")):
            out.append(md)
            continue
        for sub in glob.glob(os.path.join(md, "match_*")):
            if os.path.isfile(os.path.join(sub, "match_meta.jsonl")):
                out.append(sub)
    return out


def g(row: dict, key: str, default=0):
    return row.get(key, default)


def analyze_batch(label: str, root: str) -> dict:
    rows = []
    for md in match_dirs(root):
        for f in glob.glob(md + "/player_*_decision.jsonl"):
            for r in load_jsonl(f):
                if r.get("type") == "chain_shoot_generation_trace":
                    rows.append(r)

    gaps = [
        float(g(r, "score_gap_best_shoot_chain_vs_best_overall"))
        for r in rows
        if int(g(r, "second_step_chain_contains_shoot_count")) > 0
        and float(g(r, "best_shoot_chain_score", -1e15)) > -1e9
    ]

    lengths_overall = Counter(int(g(r, "best_overall_chain_length")) for r in rows if g(r, "best_overall_chain_length"))
    lengths_shoot = Counter(int(g(r, "best_shoot_chain_length")) for r in rows if g(r, "best_shoot_chain_length"))

    shoot_seq = Counter(
        g(r, "best_shoot_chain_sequence", "")
        for r in rows
        if g(r, "best_shoot_chain_sequence")
    )
    loss_reasons = Counter(g(r, "likely_score_loss_reason", "unknown") for r in rows)

    bonus_gap = []
    for r in rows:
        ob = float(g(r, "best_overall_eval_shoot_bonus", 0))
        sb = float(g(r, "best_shoot_chain_eval_shoot_bonus", 0))
        if ob > 0 or sb > 0:
            bonus_gap.append(ob - sb)

    close_loss = sorted(
        [
            r
            for r in rows
            if int(g(r, "second_step_chain_contains_shoot_count")) > 0
            and float(g(r, "score_gap_best_shoot_chain_vs_best_overall", 1e15)) < 50000
        ],
        key=lambda r: float(g(r, "score_gap_best_shoot_chain_vs_best_overall")),
    )[:20]

    outlier_dribble = sorted(
        [
            r
            for r in rows
            if int(g(r, "best_overall_chain_length")) == 1
            and float(g(r, "best_overall_eval_shoot_bonus", 0)) > 500000
        ],
        key=lambda r: -float(g(r, "best_overall_score", 0)),
    )[:20]

    def row_brief(r: dict) -> dict:
        return {
            "cycle": r.get("cycle"),
            "gap": r.get("score_gap_best_shoot_chain_vs_best_overall"),
            "overall": f"{r.get('best_overall_sequence')} score={r.get('best_overall_score')}",
            "overall_bonus": r.get("best_overall_eval_shoot_bonus"),
            "overall_can_shoot": r.get("best_overall_eval_can_shoot_final"),
            "shoot": f"{r.get('best_shoot_chain_sequence')} score={r.get('best_shoot_chain_score')}",
            "shoot_bonus": r.get("best_shoot_chain_eval_shoot_bonus"),
            "shoot_can_shoot": r.get("best_shoot_chain_eval_can_shoot_final"),
            "reason": r.get("likely_score_loss_reason"),
        }

    return {
        "label": label,
        "root": root,
        "n": len(rows),
        "with_2nd_shoot": sum(1 for r in rows if int(g(r, "second_step_chain_contains_shoot_count")) > 0),
        "gap_mean": round(statistics.mean(gaps), 1) if gaps else None,
        "gap_median": round(statistics.median(gaps), 1) if gaps else None,
        "gap_min": round(min(gaps), 1) if gaps else None,
        "lengths_overall": dict(lengths_overall),
        "lengths_shoot": dict(lengths_shoot),
        "shoot_seq": dict(shoot_seq.most_common(8)),
        "loss_reasons": dict(loss_reasons.most_common(12)),
        "bonus_gap_mean": round(statistics.mean(bonus_gap), 1) if bonus_gap else None,
        "close_loss": [row_brief(r) for r in close_loss],
        "outlier_dribble": [row_brief(r) for r in outlier_dribble],
    }


def report(results: list[dict]) -> None:
    print("## A. Casos analisados")
    for r in results:
        print(f"- [{r['label']}] n={r['n']} with_2nd_shoot={r['with_2nd_shoot']}")

    print("\n## B. Score gap (overall - shoot chain)")
    for r in results:
        print(
            f"[{r['label']}] mean={r['gap_mean']} median={r['gap_median']} "
            f"min={r['gap_min']} bonus_gap_mean={r['bonus_gap_mean']}"
        )

    print("\n## C. Chain length distribution")
    for r in results:
        print(f"[{r['label']}] overall={r['lengths_overall']} shoot={r['lengths_shoot']}")

    print("\n## D. Best shoot chain sequences")
    for r in results:
        print(f"[{r['label']}] {r['shoot_seq']}")

    print("\n## E. likely_score_loss_reason")
    for r in results:
        print(f"[{r['label']}] {r['loss_reasons']}")

    print("\n## F. Top perdas por pouco (gap < 50k)")
    for r in results:
        print(f"[{r['label']}]")
        for row in r["close_loss"][:5]:
            print(" ", row)

    print("\n## G. Top dribble outlier (bonus > 500k, len=1)")
    for r in results:
        print(f"[{r['label']}]")
        for row in r["outlier_dribble"][:5]:
            print(" ", row)

    print("\n## H. Diagnóstico")
    for r in results:
        reasons = r["loss_reasons"]
        dom = max(reasons, key=reasons.get) if reasons else "unknown"
        print(f"[{r['label']}] dominante={dom}")
        if dom in ("shoot_terminal_state_low_value", "dribble_score_outlier"):
            print(
                "  - Estado final do dribble mantém can_shoot_from (+1e6/+5e5); "
                "estado final após shoot no predict não recebe o mesmo bônus."
            )
        elif r["with_2nd_shoot"] == 0:
            print("  - Sem chains shoot no 2º elo neste batch.")
        elif r["gap_mean"] and r["gap_mean"] > 100000:
            print("  - Gap enorme: evaluator infla 1-pass dribble com bônus de chute viável.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "PATH"))
    args = ap.parse_args()
    if not args.batch:
        print("Sem batches.")
        return
    report([analyze_batch(l, p) for l, p in args.batch if os.path.isdir(p)])


if __name__ == "__main__":
    main()
