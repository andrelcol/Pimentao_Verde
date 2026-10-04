#!/usr/bin/env python3
"""Analyze wing support pass lane blockers and receiver reposition dry-runs."""

from __future__ import annotations

import argparse
import glob
import json
import os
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


def load_targets(root: str) -> list[dict]:
    rows: list[dict] = []
    for d in sorted(glob.glob(os.path.join(root, "match_*"))):
        mid = os.path.basename(d)
        for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                if r.get("type") != "wing_support_pass_lane_blocker_audit":
                    continue
                for t in r.get("targets", []):
                    t = dict(t)
                    t["_match"] = mid
                    t["_cycle"] = int(r.get("cycle", -1))
                    rows.append(t)
    return rows


def analyze_root(root: str) -> dict[str, Any]:
    targets = load_targets(root)
    simple_r = Counter()
    strict_r = Counter()
    block_cls = Counter()
    repo_cls = Counter()
    blockers = Counter()
    by_kind = Counter()
    by_recv = Counter()
    single_clear = 0
    reposition_open = 0
    move_opens = Counter()

    center_open_cases: list[dict] = []
    same_opp_cases: list[dict] = []

    for t in targets:
        simple_r[t.get("simple_pass_reason", "unknown")] += 1
        strict_r[t.get("strict_reason", "unknown")] += 1
        block_cls[t.get("blockage_classification", "unknown")] += 1
        repo_cls[t.get("reposition_classification", "unknown")] += 1
        by_kind[t.get("alt_kind", "unknown")] += 1
        by_recv[t.get("receiver_unum", 0)] += 1

        for key in (
            "blocker_opponent_unum_cone",
            "blocker_opponent_unum_intercept",
            "strict_blocker_unum",
            "nearest_opponent_to_target_unum",
        ):
            u = int(t.get(key, 0) or 0)
            if u > 0:
                blockers[u] += 1

        if t.get("blockage_classification") == "single_blocker_clear":
            single_clear += 1

        opened = False
        for rt in t.get("receiver_reposition_tests", []):
            if rt.get("safe_with_noise_proxy"):
                opened = True
                move_opens[rt.get("move_kind", "?")] += 1
        if opened:
            reposition_open += 1

        if t.get("reposition_classification") == "small_center_move_opens_lane":
            center_open_cases.append(
                {
                    "match": t["_match"],
                    "cycle": t["_cycle"],
                    "recv": t.get("receiver_unum"),
                    "alt": t.get("alt_kind"),
                    "blocker": t.get("dominant_blocker_unum"),
                    "margin": t.get("cone_angle_margin_deg"),
                }
            )
        if t.get("reposition_classification") == "blocked_by_same_opponent_all_variants":
            same_opp_cases.append(
                {
                    "match": t["_match"],
                    "cycle": t["_cycle"],
                    "recv": t.get("receiver_unum"),
                    "alt": t.get("alt_kind"),
                    "blocker": t.get("dominant_blocker_unum"),
                    "reason": t.get("rejection_reason"),
                }
            )

    cone_block = sum(
        1
        for t in targets
        if t.get("simple_pass_reason") == "angle_invalid"
        or t.get("blockage_classification") == "defender_in_passing_lane"
    )
    path_block = sum(
        1
        for t in targets
        if t.get("simple_pass_reason") == "opponent_intercepts_before_receiver"
        or "intercept" in str(t.get("strict_reason", ""))
    )
    target_cong = sum(1 for t in targets if t.get("simple_pass_reason") == "target_congested")

    return {
        "root": root,
        "matches": len({t["_match"] for t in targets}),
        "rejected_better_targets": len(targets),
        "simple_reasons": dict(simple_r),
        "strict_reasons": dict(strict_r),
        "blockage_classifications": dict(block_cls),
        "reposition_classifications": dict(repo_cls),
        "blocker_unums": dict(blockers.most_common(15)),
        "by_alt_kind": dict(by_kind),
        "by_receiver": dict(by_recv),
        "single_blocker_clear": single_clear,
        "reposition_open_count": reposition_open,
        "move_opens": dict(move_opens.most_common(10)),
        "cone_or_path_blocks": cone_block,
        "path_intercept_blocks": path_block,
        "target_congestion": target_cong,
        "center_open_cases": center_open_cases[:20],
        "same_opp_cases": same_opp_cases[:20],
    }


def diagnose(rep: dict) -> list[str]:
    lines: list[str] = []
    if rep["rejected_better_targets"] == 0:
        lines.append("Sem eventos lane_blocker_audit.")
        return lines
    n = max(1, rep["rejected_better_targets"])
    if rep["reposition_open_count"] > n // 5:
        lines.append(
            f"{rep['reposition_open_count']}/{n} alvos melhoram com reposicionamento hipotético do receptor."
        )
    if rep["blockage_classifications"].get("defender_in_passing_lane", 0) > n // 3:
        lines.append("Linha bloqueada por defensor no corredor (cone ou intercept).")
    if rep["blockage_classifications"].get("target_marked", 0) > n // 4:
        lines.append("Alvo congestionado — marcador no ponto de receção.")
    if rep["reposition_classifications"].get("pass_lane_physical_block", 0) > n // 4:
        lines.append("Nenhum micro-movimento abre — bloqueio físico persistente.")
    if rep["reposition_classifications"].get("small_center_move_opens_lane", 0) > 0:
        lines.append("Pocket central curto pode abrir linha em alguns ciclos.")
    if rep["reposition_classifications"].get("blocked_by_same_opponent_all_variants", 0) > 0:
        lines.append("Mesmo oponente bloqueia todas as variantes de posição.")
    return lines or ["Ver tabelas."]


def recommend(rep: dict) -> list[str]:
    if rep["reposition_open_count"] > rep["rejected_better_targets"] // 4:
        return [
            "Próximo: correlacionar recv_hyp_plus_2m_center com AdvancedOffensiveSupport (log only).",
            "Testar se pocket 2m center é alcançável sem mudar formação.",
        ]
    if rep["path_intercept_blocks"] > rep["cone_or_path_blocks"]:
        return [
            "Próximo: log trajetória do blocking_opponent no segmento 9→alvo por ciclo.",
        ]
    return [
        "Próximo: ampliar lote e cruzar dominant_blocker_unum com roles defensivos HELIOS.",
    ]


def print_report(rep: dict, label: str):
    print(f"\n## {label}")
    print(f"- matches: {rep['matches']}")
    print(f"- alvos melhores rejeitados: {rep['rejected_better_targets']}")
    print(f"- simple_reasons: {rep['simple_reasons']}")
    print(f"- strict_reasons: {rep['strict_reasons']}")
    print(f"- blockage_classifications: {rep['blockage_classifications']}")
    print(f"- reposition_classifications: {rep['reposition_classifications']}")
    print(f"- blocker_unums (top): {rep['blocker_unums']}")
    print(f"- cone/path blocks: {rep['cone_or_path_blocks']}")
    print(f"- intercept blocks: {rep['path_intercept_blocks']}")
    print(f"- target_congestion: {rep['target_congestion']}")
    print(f"- single_blocker_clear: {rep['single_blocker_clear']}")
    print(f"- reposition opens safe proxy: {rep['reposition_open_count']}")
    print(f"- move_opens: {rep['move_opens']}")
    print("- top small_center_move_opens_lane:")
    for x in rep["center_open_cases"]:
        print(f"  {x}")
    print("- top blocked_by_same_opponent:")
    for x in rep["same_opp_cases"]:
        print(f"  {x}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# Wing Support Pass Lane Blocker Audit")
    print("## A. Lotes analisados")
    reps = []
    for label, root in args.batch:
        print(f"- {label}: {root}")
        if os.path.isdir(root):
            rep = analyze_root(root)
            rep["label"] = label
            reps.append(rep)
            print_report(rep, label)

    print("\n## I. Diagnóstico")
    for rep in reps:
        print(f"\n### {rep['label']}")
        for line in diagnose(rep):
            print(f"- {line}")

    print("\n## J. Próximo experimento")
    if reps:
        for line in recommend(reps[0]):
            print(f"- {line}")


if __name__ == "__main__":
    main()
