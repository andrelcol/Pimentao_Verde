#!/usr/bin/env python3
"""A/B analysis for chain_planned_second_step_shoot experiment."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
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


def collect(root: str, event_type: str) -> list[dict]:
    rows = []
    for f in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            if r.get("type") == event_type:
                rows.append(r)
    return rows


def trainer_goals(root: str) -> dict:
    goals = 0
    for f in glob.glob(os.path.join(root, "**/match_meta.jsonl")):
        for r in load_jsonl(f):
            if r.get("type") == "match_result":
                goals += int(r.get("goals_for", 0) or 0)
    for f in glob.glob(os.path.join(root, "**/run.log")):
        text = open(f, encoding="utf-8", errors="replace").read()
        m = re.search(r"score[:\s]+(\d+)\s*[-:]\s*(\d+)", text, re.I)
        if m and goals == 0:
            goals = int(m.group(1))
    return {"goals_for": goals}


def summarize_arm(name: str, root: str) -> dict:
    if not os.path.isdir(root):
        return {"label": name, "root": root, "missing": True}

    planned = collect(root, "chain_planned_second_step_shoot")
    follow = collect(root, "chain_shoot_plan_followup")
    shoot_lines = []
    for f in glob.glob(os.path.join(root, "**", "player_*_shoot.jsonl"), recursive=True):
        for r in load_jsonl(f):
            if r.get("type") in ("do_shoot_success", "do_shoot_invoked"):
                shoot_lines.append(r)

    phases = Counter(r.get("phase", "?") for r in planned)
    releases = Counter(
        r.get("release_reason", "")
        for r in planned
        if r.get("phase") == "plan_released" and r.get("release_reason")
    )

    follow_results = Counter(
        r.get("followup_result", "?")
        for r in follow
        if r.get("event_phase") == "followup"
    )

    return {
        "label": name,
        "root": root,
        "goals": trainer_goals(root),
        "plan_created": phases.get("plan_created", 0),
        "plan_active": phases.get("plan_active", 0),
        "shoot_attempted": phases.get("shoot_attempted", 0),
        "shoot_success": phases.get("shoot_success", 0),
        "plan_released": phases.get("plan_released", 0),
        "kept_alive_on_courses_zero": sum(1 for r in planned if r.get("kept_alive_on_courses_zero")),
        "released_after_courses_zero_limit": sum(1 for r in planned if r.get("released_after_courses_zero_limit")),
        "release_reasons": dict(releases),
        "do_shoot_success": sum(1 for r in shoot_lines if r.get("type") == "do_shoot_success"),
        "do_shoot_invoked": sum(1 for r in shoot_lines if r.get("type") == "do_shoot_invoked"),
        "followup_results": dict(follow_results),
        "followup_replan_ds": follow_results.get("replanned_dribble_to_shoot", 0),
        "followup_lost_kick": follow_results.get("lost_kickable", 0),
        "followup_executed": follow_results.get("executed_shoot", 0),
        "shoot_success_per_plan": (phases.get("shoot_success", 0) / phases.get("plan_created", 1))
        if phases.get("plan_created", 0) else 0.0,
    }


def print_report(arms: list[dict]) -> None:
    print("=" * 72)
    print("CHAIN PLANNED SECOND-STEP SHOOT A/B")
    print("=" * 72)
    for a in arms:
        print(f"\n--- {a['label']} ---")
        if a.get("missing"):
            print("  (missing)")
            continue
        print(f"  goals_for (trainer): {a['goals']['goals_for']}")
        print(f"  plan_created: {a['plan_created']}")
        print(f"  plan_active: {a['plan_active']}")
        print(f"  shoot_attempted: {a['shoot_attempted']}")
        print(f"  shoot_success (phase): {a['shoot_success']}")
        print(f"  shoot_success/plan_created: {a['shoot_success_per_plan']:.3f}")
        print(f"  kept_alive_on_courses_zero: {a['kept_alive_on_courses_zero']}")
        print(f"  released_after_courses_zero_limit: {a['released_after_courses_zero_limit']}")
        print(f"  do_shoot_success (log): {a['do_shoot_success']}")
        print(f"  release_reasons: {a['release_reasons']}")
        print(f"  followup: {a['followup_results']}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    root = args.root

    arms = []
    for name in ("inside17_baseline", "inside17_experiment", "helios_baseline", "helios_experiment"):
        p = os.path.join(root, name)
        if os.path.isdir(p):
            arms.append(summarize_arm(name, p))

    for case in ("open_goal_no_blockers_16m", "goalie_only_16m", "match_like_blockers_16m"):
        for arm in ("baseline", "experiment"):
            p = os.path.join(root, f"inside17_{arm}", case)
            if os.path.isdir(p):
                arms.append(summarize_arm(f"{arm}/{case}", p))

    print_report(arms)

    b = next((a for a in arms if a.get("label") == "inside17_baseline" and not a.get("missing")), None)
    e = next((a for a in arms if a.get("label") == "inside17_experiment" and not a.get("missing")), None)
    if b and e:
        print("\n--- inside17 delta (experiment - baseline) ---")
        for k in ("plan_created", "shoot_attempted", "shoot_success", "do_shoot_success",
                  "followup_replan_ds", "followup_lost_kick", "followup_executed"):
            print(f"  {k}: {e.get(k, 0) - b.get(k, 0):+d}")


if __name__ == "__main__":
    main()
