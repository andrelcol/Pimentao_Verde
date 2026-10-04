#!/usr/bin/env python3
"""Analyze inside17 controlled chain/shoot trainer runs."""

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


def analyze_batch(label: str, root: str) -> dict:
    shoot_rows = []
    chain_rows = []
    smart_eval = Counter()
    strict_rows = 0
    do_shoot_ok = 0

    for md in match_dirs(root):
        for f in glob.glob(md + "/player_*_shoot.jsonl"):
            for r in load_jsonl(f):
                if r.get("type") == "shoot_generator_summary":
                    shoot_rows.append(r)
                elif r.get("type") == "smart_shoot_eval":
                    smart_eval[r.get("invalid_reason") or "valid"] += 1
                elif r.get("type") == "strict_check_shoot":
                    strict_rows += 1
                elif r.get("type") == "do_shoot_invoked" and r.get("do_shoot_success"):
                    do_shoot_ok += 1
        for f in glob.glob(md + "/player_*_decision.jsonl"):
            for r in load_jsonl(f):
                if r.get("type") == "chain_action_candidates" and r.get("kickable"):
                    chain_rows.append(r)

    inside17_shoot = [
        r
        for r in shoot_rows
        if r.get("kickable")
        and float(r.get("self_dist_to_goal") or 999) <= 17.0
    ]
    inside17_chain = [
        r
        for r in chain_rows
        if r.get("inside17_context")
        or float(r.get("self_dist_to_goal") or 999) <= 17.0
    ]

    dists = [float(r.get("self_dist_to_goal") or 0) for r in inside17_shoot if r.get("self_dist_to_goal")]
    t25 = [r for r in inside17_shoot if int(r.get("target_points_tested") or 0) == 25]
    pushed = [r for r in t25 if int(r.get("courses_pushed") or 0) > 0]
    zero = [
        r
        for r in t25
        if int(r.get("courses_pushed") or 0) == 0 and r.get("gate_failed") == "none"
    ]
    detailed = [r for r in zero if r.get("target_block_details")]

    chain_with_shoot = [r for r in inside17_chain if int(r.get("shoot_candidate_count") or 0) > 0]
    chain_selected_shoot = [
        r for r in inside17_chain if r.get("shoot_not_selected_reason") == "generated_and_selected"
    ]
    chain_reasons = Counter(r.get("shoot_not_selected_reason") or "unknown" for r in inside17_chain)
    absence = Counter(r.get("chain_shoot_absence_reason") or "" for r in inside17_chain if r.get("chain_shoot_absence_reason"))
    open_angles = [
        float(r.get("actgen_can_shoot_open_angle") or 0)
        for r in inside17_chain
        if float(r.get("actgen_can_shoot_open_angle") or 0) > 0
    ]
    selected_actions = Counter(
        r.get("selected_action") or r.get("selected_action_type") or "unknown"
        for r in inside17_chain
    )

    blockers = Counter()
    for r in detailed:
        for d in r.get("target_block_details") or []:
            u = int(d.get("blocking_opponent_unum") or 0)
            if u > 0:
                blockers[u] += 1

    return {
        "label": label,
        "root": root,
        "matches": len(match_dirs(root)),
        "dist_min": round(min(dists), 2) if dists else None,
        "dist_avg": round(statistics.mean(dists), 2) if dists else None,
        "dist_max": round(max(dists), 2) if dists else None,
        "inside17_shoot_rows": len(inside17_shoot),
        "t25": len(t25),
        "courses_pushed_gt0": len(pushed),
        "t25_zero": len(zero),
        "detailed_zero": len(detailed),
        "gate_none": len([r for r in inside17_shoot if r.get("gate_failed") == "none"]),
        "chain_inside17": len(inside17_chain),
        "chain_shoot_candidate_gt0": len(chain_with_shoot),
        "chain_selected_shoot": len(chain_selected_shoot),
        "chain_reasons": chain_reasons,
        "absence": absence,
        "open_angle_avg": round(statistics.mean(open_angles), 2) if open_angles else None,
        "open_angle_gt0_cycles": len(open_angles),
        "selected_actions": selected_actions,
        "smart_eval": smart_eval,
        "strict_rows": strict_rows,
        "do_shoot_success": do_shoot_ok,
        "blockers": blockers,
    }


def diagnose(r: dict) -> list[str]:
    lines = []
    if not r["inside17_shoot_rows"]:
        lines.append("Sem logs inside17 — verificar coordenadas do trainer (carrier ~-36.5 abs).")
        return lines
    if r["dist_avg"] and (r["dist_avg"] < 14.5 or r["dist_avg"] > 17.5):
        lines.append(f"self_dist_to_goal médio={r['dist_avg']} fora da faixa 15–16m.")
    if r["courses_pushed_gt0"] > 0:
        lines.append("ShootGenerator empurra cursos dentro de 17m.")
    else:
        lines.append("ShootGenerator não empurrou cursos (ver gate/alcance).")
    if r["chain_shoot_candidate_gt0"] > 0:
        lines.append("ActGen_Shoot / Chain geram candidato de chute dentro de 17m.")
    else:
        lines.append("Chain sem shoot candidate — ver actgen_open_angle e absence.")
    if r["chain_selected_shoot"] > 0:
        lines.append("Chain chegou a escolher shoot em alguns ciclos.")
    elif r["chain_shoot_candidate_gt0"] > 0:
        lines.append("Shoot gerado mas não selecionado — ver generated_but_lower_score / unsafe.")
    if r["do_shoot_success"] > 0:
        lines.append("do_shoot_success observado.")
    else:
        lines.append("Sem do_shoot_success — SmartShoot/StrictCheck pode não executar.")
    return lines


def report(results: list[dict]) -> None:
    print("## A. Caso trainer")
    for r in results:
        print(f"- [{r['label']}] {r['root']} matches={r['matches']}")

    print("\n## B. self_dist_to_goal (shoot_generator_summary, inside17)")
    for r in results:
        print(
            f"[{r['label']}] n={r['inside17_shoot_rows']} "
            f"min={r['dist_min']} avg={r['dist_avg']} max={r['dist_max']} gate_none={r['gate_none']}"
        )

    print("\n## C. ShootGenerator (t25 / courses_pushed)")
    for r in results:
        print(
            f"[{r['label']}] t25={r['t25']} courses_pushed_gt0={r['courses_pushed_gt0']} "
            f"t25_zero={r['t25_zero']} detailed_zero={r['detailed_zero']}"
        )

    print("\n## D. SmartShoot eval")
    for r in results:
        print(f"[{r['label']}] {dict(r['smart_eval'])}")

    print("\n## E. ActGen open_angle (chain)")
    for r in results:
        print(
            f"[{r['label']}] open_angle_gt0_cycles={r['open_angle_gt0_cycles']} "
            f"avg={r['open_angle_avg']}"
        )

    print("\n## F. Chain shoot_candidate_count")
    for r in results:
        print(
            f"[{r['label']}] inside17_chain={r['chain_inside17']} "
            f"shoot_candidate_gt0={r['chain_shoot_candidate_gt0']}"
        )

    print("\n## G. Chain selected action")
    for r in results:
        print(f"[{r['label']}] selected={dict(r['selected_actions'])}")

    print("\n## H. shoot_not_selected_reason")
    for r in results:
        print(f"[{r['label']}] reasons={dict(r['chain_reasons'])} absence={dict(r['absence'])}")

    print("\n## I. do_shoot_success / strict")
    for r in results:
        print(f"[{r['label']}] do_shoot_success={r['do_shoot_success']} strict_log_rows={r['strict_rows']}")

    print("\n## J. Bloqueadores (se t25_zero)")
    for r in results:
        print(f"[{r['label']}] blockers={dict(r['blockers'].most_common(6))}")

    print("\n## K. Diagnóstico")
    for r in results:
        print(f"[{r['label']}]")
        for line in diagnose(r):
            print(f"  - {line}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "PATH"))
    args = ap.parse_args()
    if not args.batch:
        print("Nenhum batch.")
        return
    results = [analyze_batch(l, p) for l, p in args.batch if os.path.isdir(p)]
    report(results)


if __name__ == "__main__":
    main()
