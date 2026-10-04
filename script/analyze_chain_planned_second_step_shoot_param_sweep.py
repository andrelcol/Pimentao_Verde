#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter, defaultdict
from statistics import median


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


def mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def summarize_case(label: str, root: str) -> dict:
    rows = collect(root, "chain_planned_second_step_shoot")
    follow = collect(root, "chain_shoot_plan_followup")

    phases = Counter(r.get("phase", "?") for r in rows)
    releases = Counter(
        r.get("release_reason", "")
        for r in rows
        if r.get("phase") == "plan_released" and r.get("release_reason")
    )
    kept_alive = sum(1 for r in rows if r.get("kept_alive_on_courses_zero"))
    released_zero_limit = sum(1 for r in rows if r.get("released_after_courses_zero_limit"))
    invalid_attempts = sum(
        1
        for r in rows
        if r.get("phase") in ("shoot_attempted", "shoot_success")
        and (int(r.get("courses_pushed", 0)) <= 0 or not bool(r.get("smart_shoot_valid", True)))
    )

    plan_age_shoot = [
        int(r.get("plan_age", 0))
        for r in rows
        if r.get("phase") == "plan_released" and r.get("release_reason") == "shoot_executed"
    ]
    plan_age_lost = [
        int(r.get("plan_age", 0))
        for r in rows
        if r.get("phase") == "plan_released" and r.get("release_reason") == "lost_kickable"
    ]
    plan_age_zero_limit = [
        int(r.get("plan_age", 0))
        for r in rows
        if r.get("phase") == "plan_released" and r.get("release_reason") == "courses_zero_limit"
    ]

    follow_results = Counter(
        r.get("followup_result", "?")
        for r in follow
        if r.get("event_phase") == "followup"
    )

    plan_created = phases.get("plan_created", 0)
    plan_active = phases.get("plan_active", 0)
    shoot_success = phases.get("shoot_success", 0)
    do_shoot_attributed = sum(1 for r in rows if r.get("phase") == "shoot_success" and r.get("do_shoot_success"))

    return {
        "label": label,
        "plan_created": plan_created,
        "plan_active": plan_active,
        "kept_alive_on_courses_zero": kept_alive,
        "shoot_success": shoot_success,
        "shoot_success_per_plan_created": (shoot_success / plan_created) if plan_created else 0.0,
        "shoot_success_per_plan_active": (shoot_success / plan_active) if plan_active else 0.0,
        "release_reasons": dict(releases),
        "plan_age_shoot_mean": mean(plan_age_shoot),
        "plan_age_shoot_median": (median(plan_age_shoot) if plan_age_shoot else None),
        "plan_age_lost_mean": mean(plan_age_lost),
        "plan_age_lost_median": (median(plan_age_lost) if plan_age_lost else None),
        "plan_age_zero_limit_mean": mean(plan_age_zero_limit),
        "plan_age_zero_limit_median": (median(plan_age_zero_limit) if plan_age_zero_limit else None),
        "followup_replan_dribble_shoot": follow_results.get("replanned_dribble_to_shoot", 0),
        "followup_lost_kickable": follow_results.get("lost_kickable", 0),
        "do_shoot_success_attributed": do_shoot_attributed,
        "invalid_or_no_course_attempts": invalid_attempts,
        "released_after_courses_zero_limit": released_zero_limit,
    }


def print_case(s: dict):
    print(
        f"{s['label']}: plans={s['plan_created']} active={s['plan_active']} "
        f"keepalive={s['kept_alive_on_courses_zero']} success={s['shoot_success']} "
        f"succ/plan={s['shoot_success_per_plan_created']:.3f} "
        f"succ/active={s['shoot_success_per_plan_active']:.3f} "
        f"lostKick={s['followup_lost_kickable']} replanDS={s['followup_replan_dribble_shoot']}"
    )
    print(f"  releases={s['release_reasons']}")
    print(
        "  plan_age mean/median shoot={}/{} lost={}/{} zero_limit={}/{}".format(
            s.get("plan_age_shoot_mean"),
            s.get("plan_age_shoot_median"),
            s.get("plan_age_lost_mean"),
            s.get("plan_age_lost_median"),
            s.get("plan_age_zero_limit_mean"),
            s.get("plan_age_zero_limit_median"),
        )
    )
    print(
        f"  do_shoot_success_attributed={s.get('do_shoot_success_attributed', 0)} "
        f"invalid_or_no_course_attempts={s.get('invalid_or_no_course_attempts', 0)} "
        f"released_after_zero_limit={s.get('released_after_courses_zero_limit', 0)}"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()

    arms = sorted([d for d in glob.glob(os.path.join(args.root, "arm_*")) if os.path.isdir(d)])
    if not arms:
        raise SystemExit("No arm_* dirs found")

    print("=" * 88)
    print("CHAIN PLANNED SECOND-STEP SHOOT PARAM SWEEP")
    print("=" * 88)
    all_rows = []
    by_arm_case = defaultdict(dict)
    for arm in arms:
        arm_name = os.path.basename(arm)
        for case in ("goalie_only_16m", "match_like_blockers_16m"):
            root = os.path.join(arm, case)
            if not os.path.isdir(root):
                continue
            s = summarize_case(f"{arm_name}/{case}", root)
            by_arm_case[arm_name][case] = s
            all_rows.append(s)
            print_case(s)
        print("")

    print("-" * 88)
    print("Aggregated by arm")
    print("-" * 88)
    for arm_name, cases in sorted(by_arm_case.items()):
        agg = {
            "label": arm_name,
            "plan_created": sum(c["plan_created"] for c in cases.values()),
            "plan_active": sum(c["plan_active"] for c in cases.values()),
            "kept_alive_on_courses_zero": sum(c["kept_alive_on_courses_zero"] for c in cases.values()),
            "shoot_success": sum(c["shoot_success"] for c in cases.values()),
            "followup_lost_kickable": sum(c["followup_lost_kickable"] for c in cases.values()),
            "followup_replan_dribble_shoot": sum(c["followup_replan_dribble_shoot"] for c in cases.values()),
            "do_shoot_success_attributed": sum(c["do_shoot_success_attributed"] for c in cases.values()),
            "invalid_or_no_course_attempts": sum(c["invalid_or_no_course_attempts"] for c in cases.values()),
            "released_after_courses_zero_limit": sum(c["released_after_courses_zero_limit"] for c in cases.values()),
            "release_reasons": dict(Counter(k for c in cases.values() for k, v in c["release_reasons"].items() for _ in range(v))),
        }
        agg["shoot_success_per_plan_created"] = (
            agg["shoot_success"] / agg["plan_created"] if agg["plan_created"] else 0.0
        )
        agg["shoot_success_per_plan_active"] = (
            agg["shoot_success"] / agg["plan_active"] if agg["plan_active"] else 0.0
        )
        print_case(agg)


if __name__ == "__main__":
    main()
