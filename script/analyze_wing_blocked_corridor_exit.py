#!/usr/bin/env python3
"""Analyze wing blocked corridor exit choices and follow-ups."""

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


def load_events(root: str) -> list[dict]:
    rows: list[dict] = []
    for d in sorted(glob.glob(os.path.join(root, "match_*"))):
        mid = os.path.basename(d)
        for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                if r.get("type") == "wing_blocked_corridor_exit_audit":
                    r = dict(r)
                    r["_match"] = mid
                    rows.append(r)
    return rows


def horizon_stats(rows: list[dict], key: str) -> dict[str, Any]:
    n = 0
    dist_imp = left = lost = 0
    for r in rows:
        h = r.get(key) or {}
        if not h.get("cycle"):
            continue
        n += 1
        if h.get("dist_improved"):
            dist_imp += 1
        if h.get("left_wing"):
            left += 1
        if h.get("lost_possession"):
            lost += 1
    return {"n": n, "dist_improved": dist_imp, "left_wing": left, "lost_possession": lost}


def analyze_root(root: str) -> dict[str, Any]:
    rows = load_events(root)
    actions = Counter(r.get("selected_action", "unknown") for r in rows)
    directions = Counter(r.get("selected_direction", "unknown") for r in rows)
    classifications = Counter(r.get("classification", "unknown") for r in rows)
    blockers = Counter(int(r.get("dominant_blocker_unum", 0) or 0) for r in rows)
    blockers.pop(0, None)

    alt_counts = Counter()
    for r in rows:
        alts = r.get("alternatives") or {}
        for k, v in alts.items():
            if v:
                alt_counts[k] += 1

    dribble_rows = [r for r in rows if r.get("selected_action") == "dribble"]
    pass_rows = [r for r in rows if r.get("selected_action") == "pass"]

    dribble_stuck = sum(
        1
        for r in dribble_rows
        if not (r.get("after_5") or {}).get("dist_improved")
        and not (r.get("after_5") or {}).get("left_wing")
    )
    recycle_progress = sum(
        1
        for r in rows
        if (r.get("alternatives") or {}).get("safe_recycle")
        and (r.get("after_5") or {}).get("dist_improved")
    )
    switch_avail = sum(1 for r in rows if (r.get("alternatives") or {}).get("switch_pass"))

    bad_dribbles = []
    for r in dribble_rows:
        a5 = r.get("after_5") or {}
        if a5 and not a5.get("dist_improved") and not a5.get("left_wing"):
            bad_dribbles.append(
                {
                    "match": r["_match"],
                    "cycle": r.get("anchor_cycle", r.get("cycle")),
                    "dir": r.get("selected_direction"),
                    "delta_x": r.get("delta_x"),
                    "blocker": r.get("dominant_blocker_unum"),
                }
            )

    support_progress = []
    for r in pass_rows:
        if (r.get("selected_direction") in ("backward", "lateral", "switch")
            and (r.get("after_5") or {}).get("dist_improved")):
            support_progress.append(
                {
                    "match": r["_match"],
                    "cycle": r.get("anchor_cycle", r.get("cycle")),
                    "dir": r.get("selected_direction"),
                    "recv": r.get("selected_receiver"),
                }
            )

    center_open = [
        r
        for r in rows
        if r.get("classification") == "blocked_corridor_safe_recycle_available"
        or (
            (r.get("alternatives") or {}).get("safe_recycle")
            and r.get("selected_action") != "pass"
        )
    ][:20]

    same_blocker = [
        r
        for r in rows
        if r.get("dominant_blocker_unum") == 8
        and r.get("classification") in (
            "blocked_corridor_no_good_exit",
            "blocked_corridor_bad_dribble_selected",
        )
    ][:20]

    reposition_would_help = sum(
        1
        for r in rows
        if (r.get("alternatives") or {}).get("dribble_inside")
        or (r.get("alternatives") or {}).get("switch_pass")
        or (r.get("alternatives") or {}).get("safe_recycle")
    )

    return {
        "root": root,
        "matches": len({r["_match"] for r in rows}),
        "blocked_cycles": len(rows),
        "selected_actions": dict(actions),
        "selected_directions": dict(directions),
        "classifications": dict(classifications),
        "blocker_unums": dict(blockers.most_common(12)),
        "alt_available": dict(alt_counts),
        "after_1": horizon_stats(rows, "after_1"),
        "after_3": horizon_stats(rows, "after_3"),
        "after_5": horizon_stats(rows, "after_5"),
        "after_10": horizon_stats(rows, "after_10"),
        "dribble_count": len(dribble_rows),
        "dribble_stuck_at_5": dribble_stuck,
        "recycle_with_progress_5": recycle_progress,
        "switch_available": switch_avail,
        "hypothetical_exit_options": reposition_would_help,
        "bad_dribbles": sorted(bad_dribbles, key=lambda x: x.get("delta_x", 0))[:20],
        "support_progress": support_progress[:20],
        "center_open": center_open,
        "same_blocker_cases": same_blocker,
    }


def diagnose(rep: dict) -> list[str]:
    lines: list[str] = []
    if rep["blocked_cycles"] == 0:
        lines.append("Sem eventos wing_blocked_corridor_exit_audit.")
        return lines
    n = max(1, rep["blocked_cycles"])
    act = rep["selected_actions"]
    if act.get("dribble", 0) > n // 2:
        lines.append("Corredor bloqueado: chain escolhe drible na maioria dos ciclos.")
    if rep["dribble_stuck_at_5"] > max(1, rep["dribble_count"]) // 2:
        lines.append("Drible do 9 mantém preso na asa (sem progressão em +5 ciclos).")
    if rep["alt_available"].get("safe_recycle", 0) > n // 3:
        lines.append("Reciclagem segura existia no grafo mas nem sempre foi escolhida.")
    if rep["alt_available"].get("switch_pass", 0) > n // 5:
        lines.append("Inversão/switch segura existia em alguns ciclos.")
    if rep["blocker_unums"].get(8, 0) > n // 3:
        lines.append("Oponente #8 continua dominante no corredor bloqueado.")
    if rep["classifications"].get("blocked_corridor_no_good_exit", 0) > n // 4:
        lines.append("Muitos ciclos sem saída boa no estado atual.")
    return lines or ["Ver métricas."]


def recommend(rep: dict) -> list[str]:
    if rep["alt_available"].get("switch_pass", 0) > rep["blocked_cycles"] // 4:
        return [
            "Próximo: log timing de switch (quando bola chega no 9 vs posição 6/7/8).",
            "Diagnóstico de circulação antes do 9 receber — sem mudar comportamento.",
        ]
    if rep["alt_available"].get("safe_recycle", 0) > rep["dribble_count"]:
        return [
            "Próximo: auditar por que recycle não vence score vs drible (dry-run score only).",
        ]
    return [
        "Próximo: correlacionar cut-in dribble_inside candidato vs oponente #8 no segmento.",
    ]


def print_report(rep: dict, label: str):
    print(f"\n## {label}")
    print(f"- matches: {rep['matches']}")
    print(f"- ciclos corredor bloqueado: {rep['blocked_cycles']}")
    print(f"- ações escolhidas: {rep['selected_actions']}")
    print(f"- direções: {rep['selected_directions']}")
    print(f"- classificações: {rep['classifications']}")
    print(f"- blockers: {rep['blocker_unums']}")
    print(f"- alternativas disponíveis: {rep['alt_available']}")
    for k in ("after_1", "after_3", "after_5", "after_10"):
        print(f"- {k}: {rep[k]}")
    print(f"- drible preso (+5): {rep['dribble_stuck_at_5']}/{rep['dribble_count']}")
    print(f"- recycle com progresso +5: {rep['recycle_with_progress_5']}")
    print(f"- switch disponível: {rep['switch_available']}")
    print("- top dribles sem progressão:")
    for x in rep["bad_dribbles"]:
        print(f"  {x}")
    print("- top passes apoio com progressão:")
    for x in rep["support_progress"]:
        print(f"  {x}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# Wing Blocked Corridor Exit Audit")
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
