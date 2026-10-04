#!/usr/bin/env python3
"""Analyze chain_shoot_plan_followup plan/followup persistence."""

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
    if os.path.isfile(os.path.join(root, "match_meta.jsonl")):
        return [root]
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        if os.path.isfile(os.path.join(md, "match_meta.jsonl")):
            out.append(md)
            continue
        for sub in glob.glob(os.path.join(md, "match_*")):
            if os.path.isfile(os.path.join(sub, "match_meta.jsonl")):
                out.append(sub)
    if not out and os.path.isdir(root):
        for sub in glob.glob(os.path.join(root, "*")):
            if os.path.isfile(os.path.join(sub, "match_meta.jsonl")):
                out.append(sub)
    return out


def collect_events(root: str) -> tuple[list[dict], list[dict]]:
    plans: list[dict] = []
    followups: list[dict] = []
    for md in match_dirs(root):
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != "chain_shoot_plan_followup":
                    continue
                if r.get("event_phase") == "plan":
                    plans.append(r)
                elif r.get("event_phase") == "followup":
                    followups.append(r)
    return plans, followups


def reclassify_followup(plan: dict, fu: dict) -> str:
  if not fu.get("current_kickable", True):
    return "lost_kickable"
  seq = fu.get("current_chain_sequence") or ""
  if "dribble" in seq and "shoot" in seq:
    return "replanned_dribble_to_shoot"
  act = fu.get("current_selected_action_type") or ""
  if fu.get("current_do_shoot_success") or act == "shoot":
    return "executed_shoot"
  if act in ("pass", "hold"):
    return "selected_pass_or_hold"
  if act == "dribble" and "shoot" not in seq:
    return "replanned_non_shoot"
  if seq and "shoot" not in seq:
    return "replanned_non_shoot"
  return fu.get("followup_result", "unknown")


def pos_dist(a: dict, b: dict) -> float | None:
    if not a or not b:
        return None
    ax, ay = float(a.get("x", 0)), float(a.get("y", 0))
    bx, by = float(b.get("x", 0)), float(b.get("y", 0))
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5


def analyze_root(label: str, root: str) -> dict:
    plans, followups = collect_events(root)

    dribble_shoot_plans = [
        p
        for p in plans
        if "dribble" in (p.get("selected_chain_sequence") or "")
        and "shoot" in (p.get("selected_chain_sequence") or "")
    ]

    follow_by_plan = {(f.get("unum"), f.get("previous_plan_cycle")): f for f in followups}

    paired = []
    for p in dribble_shoot_plans:
        key = (p.get("unum"), p.get("cycle"))
        f = follow_by_plan.get(key)
        if f:
            paired.append((p, f))

    follow_results = Counter(reclassify_followup(p, f) for p, f in paired)
    all_follow_results = Counter(f.get("followup_result", "unknown") for f in followups)

    plan_cycle_shoot = sum(
        1 for p, f in paired if p.get("plan_cycle_do_shoot_invoked") or f.get("plan_cycle_do_shoot_invoked")
    )
    plan_cycle_success = sum(1 for p, f in paired if p.get("plan_cycle_do_shoot_success"))
    recl = [(p, f, reclassify_followup(p, f)) for p, f in paired]
    next_cycle_shoot = sum(1 for _, _, r in recl if r == "executed_shoot")
    next_cycle_success = sum(
        1 for _, f, r in recl if r == "executed_shoot" and f.get("current_do_shoot_success")
    )
    replanned_ds = sum(1 for _, _, r in recl if r == "replanned_dribble_to_shoot")
    another_dribble = sum(1 for _, _, r in recl if r == "replanned_non_shoot")

    dist_deltas = [
        float(f.get("dist_to_goal_delta_from_plan", 0))
        for _, f in paired
        if f.get("dist_to_goal_delta_from_plan") is not None
    ]

    never_shoot = Counter()
    for p, f in paired:
        if reclassify_followup(p, f) != "executed_shoot":
            never_shoot[p.get("selected_chain_sequence", "?")] += 1

    top_never = never_shoot.most_common(20)

    diagnosis = []
    replan_rate = (
        follow_results.get("replanned_dribble_to_shoot", 0) / len(paired) if paired else 0.0
    )
    if replan_rate > 0.4:
        diagnosis.append("moving_horizon_replan_loop")
    if follow_results.get("lost_kickable", 0) > len(paired) * 0.2:
        diagnosis.append("kickable_loss")
    if next_cycle_success == 0 and plan_cycle_success == 0 and len(paired) > 5:
        diagnosis.append("second_link_never_executed")
    if dist_deltas and statistics.mean(dist_deltas) > 0.5:
        diagnosis.append("dribble_moves_away_from_goal")

    rec = "continue_diagnosis"
    if "moving_horizon_replan_loop" in diagnosis:
        rec = "test_second_link_execution_or_behavior_commit"
    elif "kickable_loss" in diagnosis:
        rec = "fix_kickable_window_before_shoot"
    elif "second_link_never_executed" in diagnosis and replan_rate < 0.2:
        rec = "test_first_step_shoot_or_chain_executor"

    return {
        "label": label,
        "root": root,
        "plans_total": len(plans),
        "followups_total": len(followups),
        "dribble_shoot_plans": len(dribble_shoot_plans),
        "paired_followups": len(paired),
        "followup_results_paired": dict(follow_results),
        "followup_results_all": dict(all_follow_results),
        "plan_cycle_do_shoot_invoked": plan_cycle_shoot,
        "plan_cycle_do_shoot_success": plan_cycle_success,
        "next_cycle_do_shoot_invoked": next_cycle_shoot,
        "next_cycle_do_shoot_success": next_cycle_success,
        "replan_dribble_shoot_rate": replan_rate,
        "replanned_dribble_shoot_count": replanned_ds,
        "replanned_non_shoot_dribble_count": another_dribble,
        "lost_kickable_count": follow_results.get("lost_kickable", 0),
        "dist_to_goal_delta_mean": statistics.mean(dist_deltas) if dist_deltas else None,
        "dist_to_goal_delta_median": statistics.median(dist_deltas) if dist_deltas else None,
        "diagnosis_tags": diagnosis,
        "recommendation": rec,
        "top_never_shoot_sequences": top_never,
    }


def print_report(results: list[dict]) -> None:
    print("=" * 72)
    print("CHAIN SHOOT PLAN FOLLOWUP ANALYSIS")
    print("=" * 72)
    for r in results:
        print(f"\n--- {r['label']} ({r['root']}) ---")
        print(f"A. Cases analyzed (match dirs): {len(match_dirs(r['root']))}")
        print(f"B. Plans with shoot in chain: {r['plans_total']}")
        print(f"   dribble->shoot plans: {r['dribble_shoot_plans']}")
        print(f"C. Follow-ups (paired): {r['paired_followups']}")
        print(f"   followup results: {r['followup_results_paired']}")
        print(f"D. Replan dribble->shoot rate: {r['replan_dribble_shoot_rate']:.3f} "
              f"(n={r.get('replanned_dribble_shoot_count', 0)})")
        print(f"   lost_kickable: {r.get('lost_kickable_count', 0)}  "
              f"replanned_other_dribble: {r.get('replanned_non_shoot_dribble_count', 0)}")
        print(f"E. Shoot execution:")
        print(f"   plan-cycle do_shoot invoked: {r['plan_cycle_do_shoot_invoked']}")
        print(f"   plan-cycle do_shoot success: {r['plan_cycle_do_shoot_success']}")
        print(f"   next-cycle do_shoot invoked: {r['next_cycle_do_shoot_invoked']}")
        print(f"   next-cycle do_shoot success: {r['next_cycle_do_shoot_success']}")
        print(f"F. Dist to goal delta after plan (mean/median): "
              f"{r['dist_to_goal_delta_mean']} / {r['dist_to_goal_delta_median']}")
        print(f"G. Diagnosis: {', '.join(r['diagnosis_tags']) or 'none'}")
        print(f"H. Top never-shoot sequences:")
        for seq, cnt in r["top_never_shoot_sequences"][:20]:
            print(f"   {cnt:4d}  {seq}")
        print(f"I. Recommendation: {r['recommendation']}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("roots", nargs="*", help="Archive roots or match dirs")
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"))
    args = ap.parse_args()

    jobs: list[tuple[str, str]] = []
    if args.batch:
        jobs.extend((label, root) for label, root in args.batch)
    for root in args.roots:
        jobs.append((os.path.basename(root.rstrip("/")), root))

    if not jobs:
        ap.error("provide roots or --batch LABEL ROOT")

    results = [analyze_root(label, root) for label, root in jobs]
    print_report(results)


if __name__ == "__main__":
    main()
