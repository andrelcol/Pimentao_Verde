#!/usr/bin/env python3
"""A/B analysis for UseProgressivePassTierBonus (baseline vs experiment batches)."""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import statistics
from collections import Counter


REQ_LOG_FIELDS = [
    "winning_bonus_receiver",
    "winning_bonus_tier",
    "winning_bonus_score_before",
    "winning_bonus_score_after",
    "winning_bonus_score_gap_before",
    "winning_bonus_score_gap_after",
    "winning_bonus_risk_class",
    "winning_bonus_normalized_intercept_margin",
    "winning_bonus_target_x_gain",
    "winning_bonus_target_dist_to_goal",
    "winning_bonus_changed_selection",
    "original_selected_receiver",
    "original_selected_tier",
    "original_selected_score",
    "final_selected_receiver",
    "final_selected_tier",
    "final_selected_score",
    "same_target_reclassified",
    "same_receiver_same_target",
    "real_selection_change",
]


def load_jsonl(path):
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def to_int(v, default=0):
    try:
        if v is None:
            return default
        return int(v)
    except Exception:
        return default


def to_float(v, default=0.0):
    try:
        if v is None:
            return default
        return float(v)
    except Exception:
        return default


def match_dirs(root: str) -> list[str]:
    out: list[str] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        if os.path.isfile(os.path.join(md, "match_meta.jsonl")):
            out.append(md)
            continue
        for sub in glob.glob(os.path.join(md, "match_*")):
            if os.path.isdir(sub) and os.path.isfile(os.path.join(sub, "match_meta.jsonl")):
                out.append(sub)
    return out


def goals_from_rcl(match_dir: str) -> tuple[int, int]:
    left = right = 0
    for rcl in glob.glob(os.path.join(match_dir, "raw_match", "*.rcl")):
        text = open(rcl, encoding="utf-8", errors="replace").read()
        left += len(re.findall(r"\(goal\s+l\b", text))
        right += len(re.findall(r"\(goal\s+r\b", text))
    return left, right


def analyze_batch(root: str, label: str) -> dict:
    bonus_applied = 0
    bonus_changed_legacy = 0
    real_selection_changes = 0
    same_target_reclassified = 0
    same_receiver_same_target = 0

    risk = Counter()
    from_to = Counter()
    from_to_real = Counter()
    recv_chg = Counter()
    recv_real = Counter()
    applied_tiers = Counter()
    pass_dir = Counter()
    kick_pass = 0
    recv_all = Counter()
    sel_tier = Counter()

    poss: list[dict] = []
    stagnant = 0
    shoot = {
        "final_third_kickable": 0,
        "inside30m": 0,
        "targets25": 0,
        "courses_pushed": 0,
        "do_shoot_success": 0,
    }

    meta_flags: list[bool] = []
    goals_lr: list[tuple[int, int]] = []
    bonus_events: list[tuple[str, int, int]] = []
    log_rows = 0
    log_missing_rows = 0

    for mdir in match_dirs(root):
        goals_lr.append(goals_from_rcl(mdir))
        for row in load_jsonl(os.path.join(mdir, "match_meta.jsonl")):
            if row.get("type") == "match_meta":
                meta_flags.append(bool(row.get("use_progressive_pass_tier_bonus")))

        for row in load_jsonl(os.path.join(mdir, "progression_analysis.jsonl")):
            if row.get("type") != "possession_sequence_summary":
                continue
            poss.append(row)
            dur = to_int(row.get("duration_cycles"), 0)
            net = to_float(row.get("net_x_progress"), 0.0)
            if dur >= 6 and abs(net) < 1.0:
                stagnant += 1

        for path in glob.glob(os.path.join(mdir, "player_*_shoot.jsonl")):
            for row in load_jsonl(path):
                if row.get("type") != "shoot_generator_summary" or not row.get("kickable"):
                    continue
                if row.get("final_third") or row.get("ball_in_final_third") or row.get("internal_ball_in_final_third"):
                    shoot["final_third_kickable"] += 1
                if min(to_float(row.get("self_dist_to_goal"), 999.0), to_float(row.get("ball_dist_to_goal"), 999.0)) <= 30:
                    shoot["inside30m"] += 1
                if to_int(row.get("target_points_tested"), 0) == 25:
                    shoot["targets25"] += 1
                if to_int(row.get("courses_pushed"), 0) > 0:
                    shoot["courses_pushed"] += 1

        for path in glob.glob(os.path.join(mdir, "player_*_decision.jsonl")):
            for row in load_jsonl(path):
                t = row.get("type")
                if t == "line_break_pass_preference":
                    log_rows += 1
                    if any(k not in row for k in REQ_LOG_FIELDS):
                        log_missing_rows += 1

                    st = row.get("selected_pass_tier")
                    if st is not None:
                        sel_tier[to_int(st, -1)] += 1

                    if row.get("progressive_pass_tier_bonus_applied"):
                        bonus_applied += 1
                        risk[str(row.get("risk_class") or "unknown")] += 1
                        applied_tiers[to_int(row.get("candidate_tier"), 0)] += 1

                    if row.get("bonus_changed_selection"):
                        bonus_changed_legacy += 1
                        a = to_int(row.get("changed_from_tier"), -1)
                        b = to_int(row.get("changed_to_tier"), -1)
                        from_to[(a, b)] += 1
                        recv_chg[to_int(row.get("candidate_receiver"), 0)] += 1

                    if row.get("same_target_reclassified"):
                        same_target_reclassified += 1
                    if row.get("same_receiver_same_target"):
                        same_receiver_same_target += 1

                    if row.get("real_selection_change"):
                        real_selection_changes += 1
                        a = to_int(row.get("original_selected_tier"), -1)
                        b = to_int(row.get("final_selected_tier"), -1)
                        from_to_real[(a, b)] += 1
                        recv_real[to_int(row.get("final_selected_receiver"), 0)] += 1
                        bonus_events.append((mdir, to_int(row.get("cycle"), 0), to_int(row.get("unum"), 0)))

                if t == "kick_decision" and row.get("selected_action") == "pass":
                    kick_pass += 1
                    d = row.get("pass_direction") or row.get("selected_pass_direction")
                    if d:
                        pass_dir[str(d)] += 1
                    ru = row.get("receiver_unum")
                    if isinstance(ru, int):
                        recv_all[ru] += 1
                if t == "kick_decision" and row.get("selected_action") == "shoot":
                    shoot["do_shoot_success"] += 1

    net_x = [to_float(p.get("net_x_progress"), 0.0) for p in poss]
    losses = sum(1 for p in poss if p.get("ended_with_loss"))

    loss_after = 0
    for mdir, cy, _unum in bonus_events:
        for row in load_jsonl(os.path.join(mdir, "progression_analysis.jsonl")):
            if row.get("type") != "possession_sequence_summary" or not row.get("ended_with_loss"):
                continue
            sc = to_int(row.get("start_cycle"), 0)
            ec = to_int(row.get("end_cycle"), 0)
            if sc <= cy <= ec or (cy < ec <= cy + 40):
                loss_after += 1
                break

    flags_ok = True
    if label.upper() == "BASELINE" and any(meta_flags):
        flags_ok = False
    if label.upper() == "EXPERIMENT" and meta_flags and not all(meta_flags):
        flags_ok = False

    our_goals = sum(g[1] for g in goals_lr)
    opp_goals = sum(g[0] for g in goals_lr)

    return {
        "label": label,
        "root": root,
        "matches": len(match_dirs(root)),
        "meta_flags": meta_flags,
        "flags_ok": flags_ok,
        "bonus_applied": bonus_applied,
        "bonus_changed_legacy": bonus_changed_legacy,
        "real_selection_changes": real_selection_changes,
        "same_target_reclassified": same_target_reclassified,
        "same_receiver_same_target": same_receiver_same_target,
        "risk": dict(risk),
        "from_to": {f"{a}->{b}": c for (a, b), c in from_to.items()},
        "from_to_real": {f"{a}->{b}": c for (a, b), c in from_to_real.items()},
        "recv_chg": dict(recv_chg),
        "recv_real": dict(recv_real),
        "applied_tiers": dict(applied_tiers),
        "sel_tier": dict(sel_tier),
        "kick_pass": kick_pass,
        "pass_dir": dict(pass_dir),
        "recv_all": dict(recv_all),
        "recv_911": {k: recv_all.get(k, 0) for k in (9, 10, 11)},
        "recv_real_911": {k: recv_real.get(k, 0) for k in (9, 10, 11)},
        "poss": len(poss),
        "avg_net_x": round(statistics.mean(net_x), 3) if net_x else 0.0,
        "stagnant": stagnant,
        "losses": losses,
        "loss_after_bonus": loss_after,
        "shoot": shoot,
        "goals": {"our": our_goals, "opp": opp_goals},
        "log_rows": log_rows,
        "log_missing_rows": log_missing_rows,
    }


def print_section(title: str) -> None:
    print() 
    print("=" * 72)
    print(title)
    print("=" * 72)


def compare(a: dict, b: dict) -> None:
    print_section("ProgressivePassTierBonus A/B")
    for side in (a, b):
        print(f"\n[{side['label']}] {side['root']}")
        print(f"  matches={side['matches']} flags_ok={side['flags_ok']} meta={side['meta_flags']}")
        print(f"  bonus_applied={side['bonus_applied']} legacy_changed={side['bonus_changed_legacy']} real_changed={side['real_selection_changes']}")
        print(f"  reclassified={side['same_target_reclassified']} same_receiver_target={side['same_receiver_same_target']}")
        print(f"  kick_pass={side['kick_pass']} pass_dir={side['pass_dir']}")
        print(f"  recv_911={side['recv_911']} recv_real_911={side['recv_real_911']}")
        print(f"  poss={side['poss']} avg_net_x={side['avg_net_x']} stagnant={side['stagnant']} losses={side['losses']}")
        print(f"  loss_after_bonus={side['loss_after_bonus']} shoot={side['shoot']} goals={side['goals']}")
        print(f"  sel_tier={side['sel_tier']} from_to_real={side['from_to_real']}")
        if side['label'].upper()== 'EXPERIMENT':
            print(f"  risk={side['risk']} applied_tiers={side['applied_tiers']} recv_real={side['recv_real']}")
        print(f"  logging_fields_missing_rows={side['log_missing_rows']} / {side['log_rows']}")

    print_section("Delta (experiment - baseline)")
    print(f"  bonus_applied: {b['bonus_applied'] - a['bonus_applied']:+d}")
    print(f"  real_selection_changes: {b['real_selection_changes'] - a['real_selection_changes']:+d}")
    print(f"  forward passes: {b['pass_dir'].get('forward',0) - a['pass_dir'].get('forward',0):+d}")
    print(f"  avg_net_x: {b['avg_net_x'] - a['avg_net_x']:+.3f}")
    print(f"  courses_pushed: {b['shoot']['courses_pushed'] - a['shoot']['courses_pushed']:+d}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--experiment", required=True)
    args = ap.parse_args()
    baseline = analyze_batch(args.baseline, "baseline")
    experiment = analyze_batch(args.experiment, "experiment")
    compare(baseline, experiment)


if __name__ == "__main__":
    main()
