#!/usr/bin/env python3
"""Compare goal terminal rescore A/B archives (baseline vs experiment)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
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


def find_arms(root: str) -> dict[str, str]:
    arms = {}
    for name in os.listdir(root):
        p = os.path.join(root, name)
        if not os.path.isdir(p):
            continue
        if name.endswith("_baseline"):
            arms["baseline"] = p
        elif name.endswith("_experiment"):
            arms["experiment"] = p
    return arms


def collect_traces(arm_root: str) -> list[dict]:
    rows = []
    for f in glob.glob(os.path.join(arm_root, "**", "player_*_decision.jsonl"), recursive=True):
        for r in load_jsonl(f):
            if r.get("type") == "chain_shoot_generation_trace":
                rows.append(r)
    return rows


def collect_kick_decisions(arm_root: str) -> list[dict]:
    rows = []
    for f in glob.glob(os.path.join(arm_root, "**", "player_*_decision.jsonl"), recursive=True):
        for r in load_jsonl(f):
            if r.get("type") == "kick_decision":
                rows.append(r)
    return rows


def collect_shoot_summaries(arm_root: str) -> list[dict]:
    rows = []
    for f in glob.glob(os.path.join(arm_root, "**", "player_*_shoot.jsonl"), recursive=True):
        for r in load_jsonl(f):
            if r.get("type") == "shoot_generator_summary":
                rows.append(r)
    return rows


def match_scores(arm_root: str) -> dict:
    goals_for = goals_against = 0
    for f in glob.glob(os.path.join(arm_root, "**/match_meta.jsonl")):
        for r in load_jsonl(f):
            if r.get("type") == "match_result":
                goals_for += int(r.get("goals_for", 0) or 0)
                goals_against += int(r.get("goals_against", 0) or 0)
    for f in glob.glob(os.path.join(arm_root, "**/run.log")):
        text = open(f, encoding="utf-8", errors="replace").read()
        m = re.search(r"score[:\s]+(\d+)\s*[-:]\s*(\d+)", text, re.I)
        if m and goals_for == 0:
            goals_for = int(m.group(1))
            goals_against = int(m.group(2))
    return {"goals_for": goals_for, "goals_against": goals_against}


def summarize_arm(label: str, arm_root: str) -> dict:
    traces = collect_traces(arm_root)
    kicks = collect_kick_decisions(arm_root)
    shoots = collect_shoot_summaries(arm_root)
    ms = match_scores(arm_root)

    gaps = [
        float(r.get("score_gap_best_shoot_chain_vs_best_overall", 0) or 0)
        for r in traces
        if int(r.get("second_step_chain_contains_shoot_count", 0) or 0) > 0
    ]

    return {
        "label": label,
        "root": arm_root,
        "trace_rows": len(traces),
        "rescore_applied": sum(int(r.get("goal_terminal_rescore_applied", 0) or 0) for r in traces),
        "best_chain_contains_shoot": sum(1 for r in traces if r.get("best_chain_contains_shoot")),
        "selected_chain_has_shoot": sum(
            1 for r in traces if "shoot" in str(r.get("selected_chain_sequence", ""))
        ),
        "seq_counter": Counter(str(r.get("selected_chain_sequence", "")) for r in traces if r.get("selected_chain_sequence")),
        "first_action": Counter(str(r.get("selected_first_action", "")) for r in traces if r.get("selected_first_action")),
        "executed": Counter(str(r.get("executed_action_type", "")) for r in traces if r.get("executed_action_type")),
        "do_shoot_success": sum(1 for r in kicks if r.get("decision_path") == "do_shoot" or r.get("selected_action") == "do_shoot"),
        "smart_shoot": sum(1 for r in kicks if "smart_shoot" in str(r.get("decision_path", ""))),
        "courses_gt0": sum(1 for r in shoots if int(r.get("courses_pushed", 0) or 0) > 0),
        "gap_mean": round(statistics.mean(gaps), 1) if gaps else None,
        "gap_median": round(statistics.median(gaps), 1) if gaps else None,
        **ms,
    }


def print_arm(s: dict) -> None:
    print(f"\n### {s['label']} ({s['root']})")
    print(
        f"  traces={s['trace_rows']} rescore_applied={s['rescore_applied']} "
        f"best_chain_contains_shoot={s['best_chain_contains_shoot']} "
        f"selected_chain_has_shoot={s['selected_chain_has_shoot']}"
    )
    print(f"  gap_mean={s['gap_mean']} gap_median={s['gap_median']}")
    print(f"  do_shoot_success={s['do_shoot_success']} smart_shoot_kicks={s['smart_shoot']} courses_gt0={s['courses_gt0']}")
    print(f"  goals_for={s['goals_for']} goals_against={s['goals_against']}")
    print(f"  selected_sequences={dict(s['seq_counter'].most_common(6))}")
    print(f"  first_actions={dict(s['first_action'].most_common(6))}")
    print(f"  executed={dict(s['executed'].most_common(6))}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    arms = find_arms(args.root)
    if not arms:
        print(f"Nenhum braço baseline/experiment em {args.root}")
        return

    print("## Goal terminal rescore A/B")
    summaries = {}
    for arm_name in ("baseline", "experiment"):
        if arm_name not in arms:
            continue
        summaries[arm_name] = summarize_arm(arm_name, arms[arm_name])
        print_arm(summaries[arm_name])

    if "baseline" in summaries and "experiment" in summaries:
        b, e = summaries["baseline"], summaries["experiment"]
        print("\n## Delta (experiment - baseline)")
        print(f"  best_chain_contains_shoot: {b['best_chain_contains_shoot']} -> {e['best_chain_contains_shoot']}")
        print(f"  selected_chain_has_shoot: {b['selected_chain_has_shoot']} -> {e['selected_chain_has_shoot']}")
        print(f"  rescore_applied: {b['rescore_applied']} -> {e['rescore_applied']}")
        print(f"  do_shoot_success: {b['do_shoot_success']} -> {e['do_shoot_success']}")
        print(f"  goals: {b['goals_for']}-{b['goals_against']} -> {e['goals_for']}-{e['goals_against']}")


if __name__ == "__main__":
    main()
