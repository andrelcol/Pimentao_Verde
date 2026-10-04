#!/usr/bin/env python3
"""A/B report for BlockedWingInsideDribblePreference (baseline vs experiment)."""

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


def match_dirs(root: str) -> list[str]:
    return sorted(glob.glob(os.path.join(root, "match_*")))


def collect_pref(root: str) -> list[dict]:
    rows = []
    for d in match_dirs(root):
        for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                if r.get("type") == "blocked_wing_inside_dribble_preference":
                    rows.append(r)
    return rows


def collect_scores(root: str) -> dict:
    our = their = 0
    for d in match_dirs(root):
        for f in glob.glob(os.path.join(d, "**", "cycle_snapshot.jsonl"), recursive=True):
            for r in load_jsonl(f):
                if r.get("type") != "cycle_snapshot":
                    continue
                our = max(our, int(r.get("score_us") or 0))
                their = max(their, int(r.get("score_them") or 0))
    return {"goals_scored": our, "goals_conceded": their}


def collect_cards(root: str) -> dict:
    cards = sendoffs = 0
    for d in match_dirs(root):
        for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                t = r.get("type")
                if t in ("yellow_card", "red_card"):
                    cards += 1
                elif t == "player_sent_off":
                    sendoffs += 1
    return {"cards": cards, "sendoffs": sendoffs}


def p9_wing_events(root: str, dmin: float, dmax: float) -> int:
    n = 0
    for d in match_dirs(root):
        f = os.path.join(d, "player_09_decision.jsonl")
        for r in load_jsonl(f):
            if r.get("type") != "kick_decision":
                continue
            dist = r.get("dist_to_goal")
            lane = r.get("lane") or r.get("carrier_lane")
            if dist is None:
                continue
            if dmin < float(dist) <= dmax and lane == "wing":
                n += 1
    return n


def shoot_stats(root: str) -> dict:
    courses = do_ok = strict = final_third = inside30 = t25 = 0
    for d in match_dirs(root):
        for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                t = r.get("type")
                if t == "shoot_generator_summary":
                    if int(r.get("courses_pushed") or 0) > 0:
                        courses += 1
                    if r.get("kickable") and r.get("final_third"):
                        if int(r.get("target_points_tested") or 0) == 25:
                            t25 += 1
                elif t == "do_shoot_success":
                    do_ok += 1
                elif t == "strict_check_shoot":
                    strict += 1
                if t in ("kick_decision", "cycle_snapshot") and int(r.get("unum", -1)) == 9:
                    dist = r.get("dist_to_goal") or r.get("self_dist_to_goal")
                    if dist is not None and float(dist) <= 35:
                        final_third += 1
                    if dist is not None and float(dist) <= 30:
                        inside30 += 1
    return {
        "courses_pushed_gt0": courses,
        "do_shoot_success": do_ok,
        "strict_shoot_rows": strict,
        "p9_final_third_kickable": final_third,
        "p9_inside30": inside30,
        "target_points_tested_25": t25,
    }


def bucket_label(dist: float) -> str:
    if dist > 60:
        return ">60"
    if dist > 45:
        return "45-60"
    if dist > 35:
        return "35-45"
    if dist > 30:
        return "30-35"
    if dist > 17:
        return "17-30"
    return "<=17"


def bucket_progress(anchor_dist: float, after_dist: float) -> str | None:
    if after_dist < 0 or anchor_dist < 0:
        return None
    a = bucket_label(anchor_dist)
    b = bucket_label(after_dist)
    if a == "45-60" and b == "35-45":
        return "45-60->35-45"
    if a == "35-45" and b == "30-35":
        return "35-45->30-35"
    if a == "30-35" and b == "17-30":
        return "30-35->17-30"
    return None


def side_effects_after_apply(root: str, applied: list[dict]) -> dict:
    """Count goal conceded within 20/40 cycles after apply."""
    conceded_20 = conceded_40 = 0
    for r in applied:
        if not r.get("applied"):
            continue
        anchor = int(r.get("cycle") or 0)
        match_dir = None
        for d in match_dirs(root):
            for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
                for row in load_jsonl(f):
                    if (
                        row.get("type") == "blocked_wing_inside_dribble_preference"
                        and row.get("cycle") == anchor
                        and row.get("applied")
                    ):
                        match_dir = d
                        break
                if match_dir:
                    break
            if match_dir:
                break
        if not match_dir:
            continue
        score_at = None
        for f in glob.glob(os.path.join(match_dir, "**", "cycle_snapshot.jsonl"), recursive=True):
            for snap in load_jsonl(f):
                c = int(snap.get("cycle") or 0)
                if c <= anchor:
                    score_at = int(snap.get("score_them") or 0)
                if c == anchor + 20 and score_at is not None:
                    if int(snap.get("score_them") or 0) > score_at:
                        conceded_20 += 1
                if c == anchor + 40 and score_at is not None:
                    if int(snap.get("score_them") or 0) > score_at:
                        conceded_40 += 1
    return {
        "goals_conceded_within_20": conceded_20,
        "goals_conceded_within_40": conceded_40,
        "possession_lost_after_10": sum(
            1 for r in applied if (r.get("after_10") or {}).get("lost_possession")
        ),
        "possession_lost_after_5": sum(
            1 for r in applied if (r.get("after_5") or {}).get("lost_possession")
        ),
    }


def summarize_arm(root: str) -> dict[str, Any]:
    rows = collect_pref(root)
    applied = [r for r in rows if r.get("applied")]
    skip = Counter(r.get("skip_reason", "") for r in rows if not r.get("applied"))
    enabled_rows = [r for r in rows if r.get("enabled")]

    left_wing = abs_y_reduced = dist_imp = poss = kick_lost = buckets = (
        Counter()
    )
    per_possession: Counter[str] = Counter()

    for r in applied:
        anchor_dist = float(r.get("dist_to_goal", -1))
        anchor_abs_y = float(r.get("abs_y", -1))
        pid = r.get("possession_id") or r.get("match_id") or "unknown"
        per_possession[str(pid)] += 1

        for h in (1, 3, 5, 10):
            key = f"after_{h}"
            a = r.get(key) or {}
            if not a.get("cycle"):
                continue
            lane = a.get("lane", "")
            if lane and lane != "wing":
                left_wing[h] += 1
            after_abs = float(a.get("abs_y", anchor_abs_y))
            if anchor_abs_y > 0 and after_abs < anchor_abs_y - 0.3:
                abs_y_reduced[h] += 1
            after_dist = float(a.get("dist_to_goal", 999))
            if anchor_dist > 0 and after_dist < anchor_dist - 0.5:
                dist_imp[h] += 1
            if a.get("possession_kept"):
                poss[h] += 1
            if a.get("still_kickable") is False:
                kick_lost[h] += 1
            bp = bucket_progress(anchor_dist, after_dist)
            if bp:
                buckets[bp] += 1

    scores = collect_scores(root)
    cards = collect_cards(root)

    return {
        "root": root,
        "pref_rows": len(rows),
        "enabled_evals": len(enabled_rows),
        "applied": len(applied),
        "skip_reasons": dict(skip),
        "replaced_dribble": sum(
            1 for r in applied if r.get("replaced_action_type") == "dribble"
        ),
        "replaced_pass": sum(
            1 for r in applied if r.get("replaced_action_type") == "pass"
        ),
        "left_wing": dict(left_wing),
        "abs_y_reduced": dict(abs_y_reduced),
        "dist_improved": dict(dist_imp),
        "possession_kept": dict(poss),
        "kickable_lost": dict(kick_lost),
        "bucket_progress": dict(buckets),
        "meta": {**scores, **cards},
        "p9_wing_35_60": p9_wing_events(root, 35, 60),
        "p9_wing_17_35": p9_wing_events(root, 17, 35),
        "shoot": shoot_stats(root),
        "lost_after_1": sum(
            1 for r in applied if (r.get("after_1") or {}).get("lost_possession")
        ),
        "lost_after_5": sum(
            1 for r in applied if (r.get("after_5") or {}).get("lost_possession")
        ),
        "lost_after_10": sum(
            1 for r in applied if (r.get("after_10") or {}).get("lost_possession")
        ),
        "applications_per_possession": dict(per_possession),
        "side_effects": side_effects_after_apply(root, applied),
        "applied_rows": applied,
    }


def flag_audit(root: str) -> dict:
    flags = {}
    for d in match_dirs(root):
        meta = os.path.join(d, "match_meta.jsonl")
        for r in load_jsonl(meta):
            if r.get("type") != "match_meta":
                continue
            for k in (
                "use_blocked_wing_inside_dribble_preference",
                "UseBlockedWingInsideDribblePreference",
                "blocked_wing_inside_max_score_gap",
                "BlockedWingInsideMaxScoreGap",
                "blocked_wing_inside_min_abs_y_reduction",
                "BlockedWingInsideMinAbsYReduction",
                "blocked_wing_inside_min_nearest_opponent_dist",
                "BlockedWingInsideMinNearestOpponentDist",
                "use_smart_shoot",
                "UseSmartShoot",
                "enable_game_analysis_log",
                "EnableGameAnalysisLog",
            ):
                if k in r:
                    flags[k] = r[k]
            # infer from first preference row if meta lacks keys
            break
    pref = collect_pref(root)
    if pref:
        r0 = next((r for r in pref if r.get("enabled")), pref[0])
        flags.setdefault("enabled_in_logs", r0.get("enabled"))
    return flags


def recommend_calibrated(b: dict, e: dict, sweep_expected: float) -> str:
    if e["applied"] == 0:
        return (
            "keep_disabled — still zero applications at 0.75/1.5/1.0; "
            "try MinAbsYReduction=0.5 or MaxScoreGap=2.0"
        )
    if e["lost_after_5"] >= max(1, e["applied"] // 2):
        return "abandon — possession loss rate too high at +5"
    if e["meta"]["goals_conceded"] > b["meta"]["goals_conceded"] + 1:
        return "abandon — conceded more goals than baseline"
    geom5 = e["left_wing"].get(5, 0) + e["abs_y_reduced"].get(5, 0) + e["dist_improved"].get(5, 0)
    poss5 = e["possession_kept"].get(5, 0)
    if e["applied"] >= sweep_expected * 0.5 and geom5 >= e["applied"] // 2 and poss5 >= e["applied"] // 2:
        return "keep_enabled — calibrated gates apply with geometry gain and possession preserved"
    if e["applied"] < sweep_expected * 0.3:
        return "adjust_MinAbsYReduction — try 0.5 to increase apply count"
    if geom5 < e["applied"] // 3:
        return "adjust_MaxScoreGap — geometry weak; try 2.0 or abandon"
    if e["meta"]["goals_scored"] >= b["meta"]["goals_scored"]:
        return "keep_enabled — neutral/better goals with modest cut-in volume"
    return "keep_disabled — insufficient gain vs baseline at this apply rate"


def print_report(
    archive: str,
    build_ok: bool,
    prev_ab: str | None,
    sweep_expected: float,
    matches_per_arm: int,
) -> None:
    base = summarize_arm(os.path.join(archive, "baseline"))
    exp = summarize_arm(os.path.join(archive, "experiment"))

    print("=== BlockedWingInsideDribblePreference A/B (calibrated gates) ===\n")

    print("A. Build result:", "OK" if build_ok else "FAILED")

    print("\nB. Baseline vs experiment folders")
    print(f"  baseline:   {base['root']}  ({matches_per_arm}×300s)")
    print(f"  experiment: {exp['root']}  ({matches_per_arm}×300s)")

    print("\nC. Runtime flag audit")
    print(f"  baseline:   {flag_audit(base['root'])}")
    print(f"  experiment: {flag_audit(exp['root'])}")

    print("\nD. Applied / skipped")
    for label, s in [("baseline", base), ("experiment", exp)]:
        print(
            f"  [{label}] pref_rows={s['pref_rows']} enabled_evals={s['enabled_evals']} "
            f"applied={s['applied']}"
        )
        if s["skip_reasons"]:
            for reason, cnt in sorted(s["skip_reasons"].items(), key=lambda x: -x[1]):
                print(f"    skip {reason}: {cnt}")
    print(f"  experiment replaced: dribble={exp['replaced_dribble']} pass={exp['replaced_pass']}")
    print(f"  applications_per_possession (experiment): {exp['applications_per_possession']}")

    print("\nE. Geometry after application (experiment, horizons 1/3/5/10)")
    print(f"  left_wing (not wing lane): {exp['left_wing']}")
    print(f"  abs_y_reduced (>0.3m):     {exp['abs_y_reduced']}")
    print(f"  dist_to_goal improved:     {exp['dist_improved']}")

    print("\nF. Possession / kickable after application (experiment)")
    print(f"  possession_kept: {exp['possession_kept']}")
    print(f"  kickable_lost:   {exp['kickable_lost']}")
    print(
        f"  lost_possession: +1={exp['lost_after_1']} +5={exp['lost_after_5']} "
        f"+10={exp['lost_after_10']}"
    )
    print(f"  side_effects: {exp['side_effects']}")

    print("\nG. Bucket progression (experiment)")
    print(f"  {exp['bucket_progress']}")

    print("\nH. Shooting pipeline")
    for label, s in [("baseline", base), ("experiment", exp)]:
        sh = s["shoot"]
        print(
            f"  [{label}] t25={sh['target_points_tested_25']} courses>0={sh['courses_pushed_gt0']} "
            f"do_shoot_ok={sh['do_shoot_success']} final_third_kickable={sh['p9_final_third_kickable']} "
            f"inside30={sh['p9_inside30']}"
        )

    print("\nI. Goals / cards / sendoffs")
    for label, s in [("baseline", base), ("experiment", exp)]:
        m = s["meta"]
        print(
            f"  [{label}] scored={m['goals_scored']} conceded={m['goals_conceded']} "
            f"cards={m['cards']} sendoffs={m['sendoffs']}"
        )

    print("\nJ. Side effects (p9 wing counts)")
    print(f"  p9 wing 35-60: {base['p9_wing_35_60']} -> {exp['p9_wing_35_60']}")
    print(f"  p9 wing 17-35: {base['p9_wing_17_35']} -> {exp['p9_wing_17_35']}")

    print("\nK. Diagnóstico")
    applies = exp["applied"]
    print(f"  cut-in aplica? applied={applies} (sweep esperava ~{sweep_expected} em 5×300)")
    if applies:
        g5 = exp["left_wing"].get(5, 0)
        ay5 = exp["abs_y_reduced"].get(5, 0)
        d5 = exp["dist_improved"].get(5, 0)
        p5 = exp["possession_kept"].get(5, 0)
        print(f"  melhora geometria? +5 left_wing={g5} abs_y↓={ay5} dist↓={d5}")
        print(f"  preserva posse? +5 kept={p5}/{applies}")
        print(f"  aproximação real? buckets={exp['bucket_progress']}")
    else:
        print("  melhora geometria? N/A (0 applies)")
        print("  preserva posse? N/A")
        print("  aproximação real? N/A")

    if prev_ab and os.path.isdir(prev_ab):
        prev_exp = summarize_arm(os.path.join(prev_ab, "experiment"))
        print("\n  vs A/B anterior (3×300, gates 2.0/0.5):")
        print(f"    prev applied={prev_exp['applied']} -> now={applies}")
        print(f"    prev skip top: {dict(Counter(prev_exp['skip_reasons']).most_common(3))}")
        print(f"    now skip top: {dict(Counter(exp['skip_reasons']).most_common(3))}")

    print("\nL. Recomendação:", recommend_calibrated(base, exp, sweep_expected))

    if exp["applied_rows"]:
        print("\n--- Applied event detail (experiment) ---")
        for r in exp["applied_rows"]:
            print(
                f"  cycle={r.get('cycle')} dist={r.get('dist_to_goal'):.1f} "
                f"abs_y={r.get('abs_y'):.1f} replaced={r.get('replaced_action_type')} "
                f"gap={r.get('score_gap_inside_vs_selected')} "
                f"delta_abs_y={r.get('inside_delta_abs_y')}"
            )
            for h in (1, 3, 5, 10):
                a = r.get(f"after_{h}") or {}
                if a.get("cycle"):
                    print(
                        f"    +{h}: lane={a.get('lane')} dist={a.get('dist_to_goal'):.1f} "
                        f"abs_y={a.get('abs_y'):.1f} kept={a.get('possession_kept')} "
                        f"lost={a.get('lost_possession')}"
                    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--build-ok", type=lambda x: x.lower() == "true", default=True)
    ap.add_argument("--prev-ab", default=None)
    ap.add_argument("--sweep-expected-applies", type=float, default=5.0)
    ap.add_argument("--matches-per-arm", type=int, default=5)
    args = ap.parse_args()
    print_report(
        args.root,
        args.build_ok,
        args.prev_ab,
        args.sweep_expected_applies,
        args.matches_per_arm,
    )


if __name__ == "__main__":
    main()
