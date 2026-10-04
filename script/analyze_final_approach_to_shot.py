#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import math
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


def dist_to_goal(pos: dict | None) -> float | None:
    if not isinstance(pos, dict):
        return None
    x = float(pos.get("x", 0.0))
    y = float(pos.get("y", 0.0))
    return math.hypot(52.5 - x, y)


def lane(abs_y: float) -> str:
    if abs_y <= 10.0:
        return "center"
    if abs_y <= 22.0:
        return "half_space"
    return "wing"


def dist_bucket(d: float) -> str:
    if d <= 17.0:
        return "<=17"
    if d <= 25.0:
        return "17-25"
    if d <= 30.0:
        return "25-30"
    if d <= 35.0:
        return "30-35"
    return ">35"


def direction_tag(src: dict | None, tgt: dict | None) -> str:
    if not isinstance(src, dict) or not isinstance(tgt, dict):
        return "unknown"
    dx = float(tgt.get("x", 0.0)) - float(src.get("x", 0.0))
    dy = float(tgt.get("y", 0.0)) - float(src.get("y", 0.0))
    abs_y0 = abs(float(src.get("y", 0.0)))
    abs_y1 = abs(float(tgt.get("y", 0.0)))
    if dx > 0.5:
        if abs_y1 < abs_y0 - 0.5:
            return "toward_center"
        return "forward"
    if dx < -0.5:
        return "backward"
    if abs_y1 < abs_y0 - 0.5:
        return "toward_center"
    if abs_y1 > abs_y0 + 0.5:
        return "toward_sideline"
    if abs(dy) > 0.5:
        return "lateral"
    return "other"


def rough_open_angle_proxy(pos: dict, nearest_opp: float | None) -> float:
    # Heuristic-only proxy for dry-run diagnostics.
    d = dist_to_goal(pos) or 99.0
    ay = abs(float(pos.get("y", 0.0)))
    base = max(0.0, 35.0 - d) * 0.8 + max(0.0, 22.0 - ay) * 0.5
    if nearest_opp is not None:
        base += max(-5.0, min(5.0, nearest_opp - 3.5))
    return max(0.0, base)


def build_dataset(label: str, root: str):
    rows = []
    by_match_unum = defaultdict(dict)  # (match,unum)->cycle->row

    for md in sorted(glob.glob(os.path.join(root, "**", "match_*"), recursive=True)):
        if not os.path.isfile(os.path.join(md, "match_meta.jsonl")):
            continue
        match_name = os.path.basename(md)

        chain_by_key = {}
        shoot_by_key = {}
        kick_by_key = {}
        smart_by_key = {}

        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                key = (r.get("cycle"), r.get("unum"))
                t = r.get("type")
                if t == "chain_shoot_generation_trace":
                    chain_by_key[key] = r
                elif t == "kick_decision":
                    kick_by_key[key] = r

        for f in glob.glob(os.path.join(md, "player_*_shoot.jsonl")):
            for r in load_jsonl(f):
                key = (r.get("cycle"), r.get("unum"))
                t = r.get("type")
                if t == "shoot_generator_summary":
                    shoot_by_key[key] = r
                elif t == "smart_shoot_eval":
                    smart_by_key[key] = r

        for key, kd in kick_by_key.items():
            cycle, unum = key
            if not isinstance(unum, int) or unum not in (9, 10, 11):
                continue
            chain = chain_by_key.get(key, {})
            shoot = shoot_by_key.get(key, {})
            smart = smart_by_key.get(key, {})

            self_pos = kd.get("self_pos")
            ball_pos = kd.get("ball_pos")
            if not isinstance(self_pos, dict) or not isinstance(ball_pos, dict):
                continue

            d_goal = float(kd.get("self_dist_to_goal", dist_to_goal(self_pos) or 999.0))
            in_scope = bool(kd.get("final_third")) or d_goal <= 35.0
            if not in_scope:
                continue

            abs_y = abs(float(self_pos.get("y", 0.0)))
            target = kd.get("target_point") if isinstance(kd.get("target_point"), dict) else None
            target_d = float(kd.get("target_dist_to_goal", dist_to_goal(target) or d_goal))
            target_abs_y = abs(float(target.get("y", self_pos.get("y", 0.0)))) if target else abs_y
            delta_d = target_d - d_goal
            delta_abs_y = target_abs_y - abs_y

            row = {
                "dataset": label,
                "match": match_name,
                "cycle": int(cycle),
                "unum": unum,
                "self_pos": self_pos,
                "ball_pos": ball_pos,
                "lane": kd.get("self_lane", lane(abs_y)),
                "abs_y": abs_y,
                "self_dist_to_goal": d_goal,
                "ball_dist_to_goal": float(kd.get("ball_dist_to_goal", dist_to_goal(ball_pos) or 999.0)),
                "dist_bucket": dist_bucket(d_goal),
                "nearest_opponent_dist": float(kd.get("nearest_opponent_dist", 999.0)),
                "opponents_between_ball_goal_count": None,  # not available in current logs
                "goalie_pos": None,  # not available in current logs
                "open_angle": float(chain.get("actgen_open_angle", 0.0) or 0.0),
                "can_shoot_from": bool(chain.get("field_analyzer_can_shoot", False)),
                "target_points_tested": int(shoot.get("target_points_tested", 0) or 0),
                "courses_pushed": int(shoot.get("courses_pushed", 0) or 0),
                "smart_shoot_valid": bool(smart.get("valid", False)),
                "selected_action": (kd.get("selected_action") or "").lower() or "unknown",
                "selected_target": target,
                "selected_direction": direction_tag(self_pos, target),
                "selected_target_dist_to_goal": target_d,
                "selected_target_abs_y": target_abs_y,
                "delta_dist_to_goal": delta_d,
                "delta_abs_y": delta_abs_y,
                "dribble_moves_forward": bool(kd.get("dribble_moves_forward", False)),
                "dribble_moves_toward_center": bool(kd.get("dribble_moves_toward_center", False)),
                "selected_chain_sequence": chain.get("selected_chain_sequence", ""),
                "second_step_shoot_candidates_created": int(chain.get("second_step_shoot_candidates_created", 0) or 0),
                "predicted_in_goal": (
                    isinstance(chain.get("best_overall_final_ball_x"), (int, float))
                    and chain.get("best_overall_final_ball_x") >= 52.35
                    and abs(float(chain.get("best_overall_final_ball_y", 999.0))) <= 9.0
                ),
            }
            rows.append(row)
            by_match_unum[(match_name, unum)][row["cycle"]] = row

    # 1-3 cycle follow-up progression
    for r in rows:
        seq = by_match_unum[(r["match"], r["unum"])]
        future = [seq.get(r["cycle"] + i) for i in (1, 2, 3)]
        future = [f for f in future if f]
        if not future:
            r["after13_stay_kickable"] = None
            r["after13_get_closer_goal"] = None
            r["after13_move_central"] = None
            r["after13_courses_gt0"] = None
            r["after13_lost_ball_like"] = None
            continue

        r["after13_stay_kickable"] = True  # per-row is already kickable sample
        r["after13_get_closer_goal"] = any(f["self_dist_to_goal"] < r["self_dist_to_goal"] - 0.1 for f in future)
        r["after13_move_central"] = any(abs(float(f["self_pos"]["y"])) < abs(float(r["self_pos"]["y"])) - 0.5 for f in future)
        r["after13_courses_gt0"] = any(f["courses_pushed"] > 0 for f in future)
        r["after13_lost_ball_like"] = not future[-1]["selected_action"] in {"dribble", "pass", "hold", "shoot", "smart_shoot"}

    return rows


def classify_case(r: dict) -> str:
    if r["lane"] == "wing" and r["self_dist_to_goal"] <= 30 and r["courses_pushed"] == 0:
        if r["selected_direction"] not in {"toward_center", "forward"}:
            return "needs_cut_inside"
    if 30 < r["self_dist_to_goal"] <= 35 and r["selected_action"] == "dribble":
        if r["selected_target_dist_to_goal"] <= 30:
            return "needs_final_dribble"
    if r["selected_action"] == "pass" and r["selected_target_dist_to_goal"] < r["self_dist_to_goal"] - 1.0:
        return "needs_pass_to_better_receiver"
    if r["nearest_opponent_dist"] <= 2.5:
        return "blocked_by_opponent"
    if r["open_angle"] <= 0.0 and r["self_dist_to_goal"] <= 30:
        return "blocked_by_goalie_angle"
    if r["courses_pushed"] <= 0:
        return "no_safe_progression"
    return "unknown"


def dry_run_candidates(r: dict):
    p = r["self_pos"]
    x = float(p["x"])
    y = float(p["y"])
    sign_y = -1.0 if y < 0 else 1.0
    candidates = {
        "current": (x, y),
        "2m_toward_center": (x, y - 2.0 * sign_y),
        "4m_toward_center": (x, y - 4.0 * sign_y),
        "2m_toward_goal": (x + 2.0, y),
        "2m_diag_center_goal": (x + 2.0, y - 2.0 * sign_y),
        "4m_diag_center_goal": (x + 4.0, y - 4.0 * sign_y),
    }
    out = []
    for name, (cx, cy) in candidates.items():
        pos = {"x": cx, "y": cy}
        d = dist_to_goal(pos) or 99.0
        ay = abs(cy)
        proxy = rough_open_angle_proxy(pos, r.get("nearest_opponent_dist"))
        out.append(
            {
                "name": name,
                "simulated_dist_to_goal": d,
                "simulated_abs_y": ay,
                "inside17": d <= 17.0,
                "inside30": d <= 30.0,
                "nearest_opponent_dist": r.get("nearest_opponent_dist"),
                "estimated_open_angle_proxy": proxy,
                "likely_courses_pushed": (proxy > 3.0 and d <= 30.0 and ay <= 24.0),
            }
        )
    return out


def top_n(rows, pred, n=20, key=None):
    subset = [r for r in rows if pred(r)]
    if key:
        subset.sort(key=key)
    return subset[:n]


def print_dataset_summary(label: str, rows: list[dict]):
    by_player = Counter(r["unum"] for r in rows)
    by_lane = Counter(r["lane"] for r in rows)
    by_dist = Counter(r["dist_bucket"] for r in rows)
    by_action = Counter(r["selected_action"] for r in rows)
    cls = Counter(classify_case(r) for r in rows)
    print(f"\n## {label}")
    print(f"- rows: {len(rows)}")
    print(f"- by player: {dict(by_player)}")
    print(f"- by lane: {dict(by_lane)}")
    print(f"- by dist bucket: {dict(by_dist)}")
    print(f"- actions: {dict(by_action)}")
    print(f"- class: {dict(cls)}")

    drib = [r for r in rows if r["selected_action"] == "dribble"]
    if drib:
        print(
            f"- dribble centraliza? toward_center={sum(1 for r in drib if r['selected_direction']=='toward_center')} "
            f"mantem_wing={sum(1 for r in drib if r['lane']=='wing' and r['selected_target_abs_y']>22)}"
        )
    pas = [r for r in rows if r["selected_action"] == "pass"]
    if pas:
        print(
            f"- pass progride? closer_goal={sum(1 for r in pas if r['selected_target_dist_to_goal'] < r['self_dist_to_goal'])} "
            f"backward={sum(1 for r in pas if r['selected_direction']=='backward')}"
        )


def print_case_list(title: str, rows: list[dict], dry_run=False):
    print(f"\n### {title} (top {len(rows)})")
    for r in rows:
        base = (
            f"- {r['dataset']} {r['match']} c{r['cycle']} u{r['unum']} lane={r['lane']} "
            f"d={r['self_dist_to_goal']:.1f} absY={r['abs_y']:.1f} act={r['selected_action']} "
            f"dir={r['selected_direction']} open={r['open_angle']:.2f} courses={r['courses_pushed']} "
            f"smart={r['smart_shoot_valid']}"
        )
        print(base)
        if dry_run:
            sims = dry_run_candidates(r)
            best = sorted(sims, key=lambda x: (-int(x["likely_courses_pushed"]), -x["estimated_open_angle_proxy"]))[:2]
            print(
                "  dry-run best: "
                + "; ".join(
                    f"{b['name']} d={b['simulated_dist_to_goal']:.1f} y={b['simulated_abs_y']:.1f} "
                    f"proxy={b['estimated_open_angle_proxy']:.2f} likely_courses={b['likely_courses_pushed']}"
                    for b in best
                )
            )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    datasets = {}
    for label, root in args.batch:
        if not os.path.isdir(root):
            continue
        datasets[label] = build_dataset(label, root)

    print("# FinalApproachToShotDiagnostic")
    print("## Batches")
    for label, root in args.batch:
        print(f"- {label}: {root}")

    for label, rows in datasets.items():
        print_dataset_summary(label, rows)

    helios = datasets.get("helios_experiment", [])
    if helios:
        near_1730 = [r for r in helios if 17.0 < r["self_dist_to_goal"] <= 30.0 and r["lane"] == "wing"]
        near_3035 = [r for r in helios if 30.0 < r["self_dist_to_goal"] <= 35.0]
        print_case_list(
            "Top 20 player9 wing 17-30m sem courses",
            top_n(
                near_1730,
                lambda r: r["unum"] == 9 and r["courses_pushed"] == 0,
                key=lambda r: (r["self_dist_to_goal"], r["nearest_opponent_dist"]),
            ),
            dry_run=True,
        )
        print_case_list(
            "Top 20 casos 30-35m onde drible curto entraria <=30",
            top_n(
                near_3035,
                lambda r: r["selected_action"] == "dribble" and r["selected_target_dist_to_goal"] <= 30.0,
                key=lambda r: (r["self_dist_to_goal"], -r["delta_dist_to_goal"]),
            ),
        )
        print_case_list(
            "Top 20 dribbles que nao centralizam",
            top_n(
                near_1730,
                lambda r: r["selected_action"] == "dribble" and r["selected_direction"] not in {"toward_center", "forward"},
                key=lambda r: (r["selected_target_abs_y"], r["self_dist_to_goal"]),
            ),
        )
        print_case_list(
            "Top 20 passes para tras perto do range",
            top_n(
                near_1730,
                lambda r: r["selected_action"] == "pass" and r["selected_direction"] == "backward",
                key=lambda r: (r["self_dist_to_goal"], r["selected_target_dist_to_goal"]),
            ),
        )
        print_case_list(
            "Top 20 casos com dry-run diagonal center+goal promissor",
            top_n(
                near_1730,
                lambda r: any(
                    s["name"] in {"2m_diag_center_goal", "4m_diag_center_goal"} and s["likely_courses_pushed"]
                    for s in dry_run_candidates(r)
                ),
                key=lambda r: (r["self_dist_to_goal"], -r["open_angle"]),
            ),
            dry_run=True,
        )


if __name__ == "__main__":
    main()
