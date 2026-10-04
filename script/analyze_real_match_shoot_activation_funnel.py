#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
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


def lane_from_pos(pos: dict | None) -> str:
    if not isinstance(pos, dict):
        return "unknown"
    y = abs(float(pos.get("y", 999.0)))
    if y <= 10.0:
        return "center"
    if y <= 22.0:
        return "half_space"
    return "wing"


def dist_bucket(d: float | None) -> str:
    if d is None:
        return "unknown"
    if d <= 17.0:
        return "<=17"
    if d <= 25.0:
        return "17-25"
    if d <= 30.0:
        return "25-30"
    if d <= 35.0:
        return "30-35"
    return ">35"


def player_group(unum: int) -> str:
    return str(unum) if unum in (9, 10, 11) else "others"


def match_dirs(root: str) -> list[str]:
    out = []
    for md in sorted(glob.glob(os.path.join(root, "**", "match_*"), recursive=True)):
        if os.path.isfile(os.path.join(md, "match_meta.jsonl")):
            out.append(md)
    return out


def build_rows(root: str):
    rows = []
    for md in match_dirs(root):
        match_name = os.path.basename(md)
        shoot = {}
        chain = {}
        planned = {}
        kick = {}
        smart = {}

        for f in glob.glob(os.path.join(md, "player_*_shoot.jsonl")):
            for r in load_jsonl(f):
                key = (r.get("cycle"), r.get("unum"))
                t = r.get("type")
                if t == "shoot_generator_summary":
                    shoot[key] = r
                elif t == "smart_shoot_eval":
                    smart[key] = r

        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                key = (r.get("cycle"), r.get("unum"))
                t = r.get("type")
                if t == "chain_shoot_generation_trace":
                    chain[key] = r
                elif t == "chain_planned_second_step_shoot":
                    planned.setdefault(key, []).append(r)
                elif t == "kick_decision":
                    kick[key] = r

        for key, s in shoot.items():
            c = chain.get(key, {})
            p_events = planned.get(key, [])
            p = p_events[-1] if p_events else {}
            k = kick.get(key, {})
            sm = smart.get(key, {})
            cycle, unum = key
            d = s.get("self_dist_to_goal")
            d = float(d) if isinstance(d, (int, float)) else None

            rows.append(
                {
                    "match": match_name,
                    "cycle": cycle,
                    "unum": int(unum) if isinstance(unum, int) else -1,
                    "player_group": player_group(int(unum) if isinstance(unum, int) else -1),
                    "lane": lane_from_pos(s.get("self_pos")),
                    "dist_bucket": dist_bucket(d),
                    "selected_action": (k.get("selected_action") or c.get("selected_action_type") or "").lower() or "unknown",
                    "kickable": bool(s.get("kickable")),
                    "final_third": bool(s.get("final_third")),
                    "d35": (d is not None and d <= 35.0),
                    "d30": (d is not None and d <= 30.0),
                    "d17": (d is not None and d <= 17.0),
                    "gate_none": (s.get("gate_failed") == "none"),
                    "t25": int(s.get("target_points_tested", 0) or 0) == 25,
                    "courses_gt0": int(s.get("courses_pushed", 0) or 0) > 0,
                    "smart_valid": bool(sm.get("valid")),
                    "open_angle_pos": float(c.get("actgen_open_angle", 0.0) or 0.0) > 0.0,
                    "bfs_path1": int(c.get("second_step_path_expansions", 0) or 0) > 0,
                    "second_step_actgen_called": bool(c.get("second_step_actgen_called")),
                    "second_step_shoot_candidates": int(c.get("second_step_shoot_candidates_created", 0) or 0) > 0,
                    "chain_contains_shoot": bool(c.get("chain_contains_shoot")),
                    "pred_in_goal": (
                        isinstance(c.get("best_overall_final_ball_x"), (int, float))
                        and c.get("best_overall_final_ball_x") >= 52.35
                        and abs(float(c.get("best_overall_final_ball_y", 999.0))) <= 9.0
                    ),
                    "rescore_applied": int(c.get("goal_terminal_rescore_applied", 0) or 0) > 0,
                    "best_chain_contains_shoot": bool(c.get("best_chain_contains_shoot")),
                    "selected_ends_shoot": str(c.get("selected_chain_sequence", "")).endswith("shoot"),
                    "plan_created": any(e.get("phase") == "plan_created" for e in p_events),
                    "shoot_attempted": any(e.get("phase") == "shoot_attempted" for e in p_events),
                    "shoot_success": any(e.get("phase") == "shoot_success" for e in p_events),
                }
            )
    return rows


STAGES = [
    ("kickable", lambda r: r["kickable"]),
    ("final_third", lambda r: r["final_third"]),
    ("dist<=35", lambda r: r["d35"]),
    ("dist<=30", lambda r: r["d30"]),
    ("dist<=17", lambda r: r["d17"]),
    ("gate_failed=none", lambda r: r["gate_none"]),
    ("target_points_tested=25", lambda r: r["t25"]),
    ("courses_pushed>0", lambda r: r["courses_gt0"]),
    ("smart_shoot_valid", lambda r: r["smart_valid"]),
    ("open_angle>0", lambda r: r["open_angle_pos"]),
    ("bfs_path_size1", lambda r: r["bfs_path1"]),
    ("second_step_actgen_called", lambda r: r["second_step_actgen_called"]),
    ("second_step_shoot_candidates", lambda r: r["second_step_shoot_candidates"]),
    ("chain_contains_shoot", lambda r: r["chain_contains_shoot"]),
    ("predicted_in_goal", lambda r: r["pred_in_goal"]),
    ("goal_terminal_rescore_applied", lambda r: r["rescore_applied"]),
    ("best_chain_contains_shoot", lambda r: r["best_chain_contains_shoot"]),
    ("selected_sequence_ends_shoot", lambda r: r["selected_ends_shoot"]),
    ("plan_created", lambda r: r["plan_created"]),
    ("shoot_attempted", lambda r: r["shoot_attempted"]),
    ("shoot_success", lambda r: r["shoot_success"]),
]


def summarize_rows(label: str, rows: list[dict]):
    out = {"label": label, "total_rows": len(rows), "stages": []}
    for name, fn in STAGES:
        subset = [r for r in rows if fn(r)]
        by_player = Counter(r["player_group"] for r in subset)
        by_lane = Counter(r["lane"] for r in subset)
        by_dist = Counter(r["dist_bucket"] for r in subset)
        by_action = Counter(r["selected_action"] for r in subset)
        out["stages"].append(
            {
                "stage": name,
                "count": len(subset),
                "by_player": dict(by_player),
                "by_lane": dict(by_lane),
                "by_dist": dict(by_dist),
                "by_action": dict(by_action),
            }
        )
    return out


def top_cases(rows: list[dict], pred, n=20):
    selected = [r for r in rows if pred(r)]
    selected.sort(key=lambda r: (r["match"], r["cycle"], r["unum"]))
    return selected[:n]


def print_summary(summary):
    print(f"\n## {summary['label']} (rows={summary['total_rows']})")
    for s in summary["stages"]:
        print(f"- {s['stage']}: {s['count']}")


def print_top(title, cases):
    print(f"\n### {title} (top {len(cases)})")
    for r in cases:
        print(
            f"- {r['match']} c{r['cycle']} u{r['unum']} lane={r['lane']} dist={r['dist_bucket']} "
            f"action={r['selected_action']} t25={r['t25']} courses={r['courses_gt0']} "
            f"open={r['open_angle_pos']} secondShoot={r['second_step_shoot_candidates']} "
            f"inGoal={r['pred_in_goal']} rescore={r['rescore_applied']}"
        )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"))
    args = ap.parse_args()
    if not args.batch:
        raise SystemExit("Provide at least one --batch LABEL ROOT")

    all_summaries = []
    data_by_label = {}
    for label, root in args.batch:
        if not os.path.isdir(root):
            continue
        rows = build_rows(root)
        data_by_label[label] = rows
        summary = summarize_rows(label, rows)
        all_summaries.append(summary)
        print_summary(summary)

    # top cases only for HELIOS experiment if present
    helios_exp = data_by_label.get("helios_experiment", [])
    if helios_exp:
        print_top(
            "Closest to rescore activation",
            top_cases(
                helios_exp,
                lambda r: r["d17"] and r["gate_none"] and r["t25"] and not r["rescore_applied"],
            ),
        )
        print_top(
            "inside30 but courses_pushed=0",
            top_cases(helios_exp, lambda r: r["d30"] and not r["courses_gt0"]),
        )
        print_top(
            "courses_pushed>0 but no predicted in-goal",
            top_cases(helios_exp, lambda r: r["courses_gt0"] and not r["pred_in_goal"]),
        )
        print_top(
            "second-step shoot candidate but no rescore",
            top_cases(helios_exp, lambda r: r["second_step_shoot_candidates"] and not r["rescore_applied"]),
        )
        print_top(
            "players 9/10/11 near range but non-shoot action",
            top_cases(
                helios_exp,
                lambda r: r["player_group"] in {"9", "10", "11"}
                and r["d30"]
                and r["selected_action"] in {"pass", "dribble", "hold"},
            ),
        )


if __name__ == "__main__":
    main()
