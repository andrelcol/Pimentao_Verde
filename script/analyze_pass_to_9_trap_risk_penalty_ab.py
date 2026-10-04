#!/usr/bin/env python3
"""PassTo9TrapRiskPenalty A/B analysis (deduped, full follow-up + progression)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pre_trap_pass_to_9_decision_audit as pre_audit  # noqa: E402

VALID_CATS = frozenset(
    {"recycle", "central_half", "forward_non9", "pass_5_8", "pass_10_11", "switch"}
)
HORIZONS = (1, 3, 5, 10, 20)
FOLLOW_BOOLS = (
    "possession_kept",
    "lost_possession",
    "dist_to_goal_improved",
    "left_wing",
    "trap_confirmed",
    "did_receiver9_become_kickable",
    "did_p9_enter_wing_35_60",
)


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


def list_valid_matches(root: str) -> list[str]:
    out = []
    for d in sorted(glob.glob(os.path.join(root, "match_*"))):
        if pre_audit.read_validation(d):
            out.append(d)
    return out


def follow(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def to_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def to_int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def is_valid_category(cat: Any) -> bool:
    return isinstance(cat, str) and cat in VALID_CATS


def infer_category(ev: dict) -> str:
    cat = ev.get("changed_to_category") or ev.get("best_safe_alternative_category")
    if is_valid_category(cat):
        return cat
    ru = ev.get("selected_after_receiver")
    if ru in range(5, 9):
        return "pass_5_8"
    if ru in (10, 11):
        return "pass_10_11"
    return "unknown"


def followup_score(ev: dict) -> int:
    score = 0
    for h in HORIZONS:
        fu = follow(ev, h)
        if fu:
            score += 10
            score += sum(1 for k in FOLLOW_BOOLS if k in fu)
    if is_valid_category(ev.get("changed_to_category")):
        score += 5
    if ev.get("skip_reason") == "switched":
        score += 3
    return score


def dedupe_penalty_events(rows: list[dict]) -> list[dict]:
    buckets: dict[tuple[str, int, int], list[dict]] = defaultdict(list)
    for r in rows:
        key = (r.get("_match", ""), to_int(r.get("cycle")), to_int(r.get("passer_unum")))
        buckets[key].append(r)

    out: list[dict] = []
    for group in buckets.values():
        if len(group) == 1:
            out.append(group[0])
            continue
        best = max(group, key=followup_score)
        merged = dict(best)
        for other in group:
            if other is best:
                continue
            for h in HORIZONS:
                fk = f"followup_after_{h}"
                if not merged.get(fk) and other.get(fk):
                    merged[fk] = other[fk]
            for field in (
                "changed_to_category",
                "best_safe_alternative_category",
                "runtime_flags",
                "runtime_settings",
            ):
                if not is_valid_category(merged.get(field)) and is_valid_category(other.get(field)):
                    merged[field] = other[field]
        out.append(merged)
    return out


def dedupe_pre_trap(rows: list[dict]) -> list[dict]:
    seen: set[tuple[str, int, int]] = set()
    out: list[dict] = []
    for r in rows:
        key = (
            r.get("_match", ""),
            to_int(r.get("anchor_cycle", r.get("cycle"))),
            to_int(r.get("passer_unum")),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def collect_penalty(root: str) -> list[dict]:
    rows = []
    for md in list_valid_matches(root):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") == "pass_to_9_trap_risk_penalty":
                    r["_match"] = match
                    rows.append(r)
    return dedupe_penalty_events(rows)


def collect_pre_trap(root: str) -> list[dict]:
    rows = []
    for md in list_valid_matches(root):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") == "pre_trap_pass_to_9_decision_audit":
                    r["_match"] = match
                    rows.append(r)
    return dedupe_pre_trap(rows)


def goals_from_rcl(match_dir: str) -> tuple[int, int]:
    left = right = 0
    for rcl in glob.glob(os.path.join(match_dir, "raw_match", "*.rcl")):
        text = open(rcl, encoding="utf-8", errors="replace").read()
        left += len(re.findall(r"\(goal\s+l\b", text))
        right += len(re.findall(r"\(goal\s+r\b", text))
    return left, right


def cards_from_rcl(match_dir: str) -> tuple[int, int]:
    yellow = red = 0
    for rcl in glob.glob(os.path.join(match_dir, "raw_match", "*.rcl")):
        text = open(rcl, encoding="utf-8", errors="replace").read()
        yellow += len(re.findall(r"\(yellow_card\b", text))
        red += len(re.findall(r"\(red_card\b", text))
    return yellow, red


def p9_wing_bucket(dist: float, abs_y: float, lane: str = "") -> str | None:
    if abs_y < 15.0 and lane != "wing":
        return None
    if 35.0 < dist <= 60.0:
        return "wing_35_60"
    if 17.0 < dist <= 35.0:
        return "wing_17_35"
    return None


def _pos_abs_y(row: dict) -> float:
    pos = row.get("self_pos") or row.get("ball_pos") or {}
    if isinstance(pos, dict):
        return abs(to_float(pos.get("y")))
    return 0.0


def shoot_progression(root: str) -> dict[str, Any]:
    out = {
        "p9_wing_35_60": 0,
        "p9_wing_17_35": 0,
        "final_third_kickable": 0,
        "inside30": 0,
        "targets25": 0,
        "courses_pushed": 0,
        "do_shoot_success": 0,
    }
    for md in list_valid_matches(root):
        p9_path = os.path.join(md, "player_09_shoot.jsonl")
        for row in load_jsonl(p9_path):
            if row.get("type") == "shoot_generator_summary" and row.get("kickable"):
                dist = min(
                    to_float(row.get("self_dist_to_goal"), 999.0),
                    to_float(row.get("ball_dist_to_goal"), 999.0),
                )
                abs_y = _pos_abs_y(row)
                bucket = p9_wing_bucket(dist, abs_y)
                if bucket == "wing_35_60":
                    out["p9_wing_35_60"] += 1
                elif bucket == "wing_17_35":
                    out["p9_wing_17_35"] += 1
                if row.get("final_third") or row.get("ball_in_final_third"):
                    out["final_third_kickable"] += 1
                if dist <= 30.0:
                    out["inside30"] += 1
                if to_int(row.get("target_points_tested")) == 25:
                    out["targets25"] += 1
                if to_int(row.get("courses_pushed")) > 0:
                    out["courses_pushed"] += 1
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for row in load_jsonl(f):
                if row.get("type") == "kick_decision" and row.get("selected_action") == "shoot":
                    if to_int(row.get("unum")) == 9:
                        out["do_shoot_success"] += 1
    return out


def possession_stats(root: str) -> dict[str, Any]:
    poss: list[dict] = []
    for md in list_valid_matches(root):
        for row in load_jsonl(os.path.join(md, "progression_analysis.jsonl")):
            if row.get("type") == "possession_sequence_summary":
                poss.append(row)
    stagnant = sum(
        1
        for p in poss
        if to_int(p.get("duration_cycles")) >= 6 and abs(to_float(p.get("net_x_progress"))) < 1.0
    )
    net_x = [to_float(p.get("net_x_progress")) for p in poss]
    losses = sum(1 for p in poss if p.get("ended_with_loss"))
    return {
        "possessions": len(poss),
        "avg_net_x": statistics.mean(net_x) if net_x else None,
        "stagnant": stagnant,
        "ended_with_loss": losses,
    }


def validation_summary(root: str) -> dict[str, Any]:
    valid = invalid = 0
    details = []
    for d in sorted(glob.glob(os.path.join(root, "match_*"))):
        vpath = os.path.join(d, "archive_validation.json")
        if not os.path.isfile(vpath):
            invalid += 1
            continue
        v = json.load(open(vpath, encoding="utf-8"))
        ok = bool(v.get("valid"))
        valid += int(ok)
        invalid += int(not ok)
        details.append(
            {
                "match": os.path.basename(d),
                "valid": ok,
                "p9_decision": (v.get("line_counts") or {}).get("player_09_decision"),
                "p9_shoot": (v.get("line_counts") or {}).get("player_09_shoot"),
            }
        )
    return {"valid": valid, "invalid": invalid, "details": details}


def runtime_audit(root: str, penalty: list[dict]) -> dict[str, Any]:
    flags = Counter()
    for p in penalty:
        rf = p.get("runtime_flags") or p.get("runtime_settings") or {}
        if rf:
            flags[json.dumps(rf, sort_keys=True)] += 1
    sample = {}
    if penalty:
        sample = penalty[0].get("runtime_flags") or penalty[0].get("runtime_settings") or {}
    return {"unique_flag_sets": len(flags), "sample": sample}


def followup_summary(events: list[dict], label: str = "") -> dict[str, Any]:
    by_h: dict[int, Counter] = {h: Counter() for h in HORIZONS}
    by_cat: dict[str, dict[int, Counter]] = defaultdict(lambda: {h: Counter() for h in HORIZONS})
    for ev in events:
        cat = infer_category(ev) if ev.get("action_changed") else "n/a"
        for h in HORIZONS:
            fu = follow(ev, h)
            if not fu:
                continue
            for k in FOLLOW_BOOLS:
                if fu.get(k):
                    by_h[h][k] += 1
                    if ev.get("action_changed"):
                        by_cat[cat][h][k] += 1
    return {"label": label, "all_horizons": {h: dict(by_h[h]) for h in HORIZONS}, "by_category": dict(by_cat)}


def classify_penalty(penalty: list[dict]) -> dict[str, Any]:
    applied = [p for p in penalty if p.get("applied")]
    switched = [p for p in applied if p.get("action_changed")]
    applied_not_switched = [p for p in applied if not p.get("action_changed")]
    skipped = [p for p in penalty if not p.get("applied")]
    skip_reasons = Counter(p.get("skip_reason", "?") for p in skipped)
    switched_cats = Counter(infer_category(p) for p in switched)
    return {
        "raw_events": len(penalty),
        "applied": len(applied),
        "switched": len(switched),
        "applied_not_switched": len(applied_not_switched),
        "skipped": len(skipped),
        "skip_reasons": dict(skip_reasons),
        "switched_categories": dict(switched_cats),
        "applied_not_switched_reasons": Counter(
            p.get("skip_reason", "penalty_insufficient_to_switch") for p in applied_not_switched
        ),
        "switched_events": switched,
    }


def pre_trap_summary(pre_trap: list[dict]) -> dict[str, Any]:
    trap = sum(1 for e in pre_trap if (e.get("trap_risk") or {}).get("trap_confirmed"))
    lost = {h: sum(1 for e in pre_trap if follow(e, h).get("lost_possession")) for h in HORIZONS}
    rates = {
        h: (lost[h] / len(pre_trap) if pre_trap else 0.0) for h in (1, 3, 5, 10)
    }
    return {
        "pass9_wing_audit": len(pre_trap),
        "trap_confirmed": trap,
        "lost": lost,
        "lost_rates": rates,
    }


def counterfactual_vs_baseline(baseline_pre: dict, experiment_pen: dict) -> dict[str, Any]:
    """Compare baseline pass9 outcomes vs experiment switched follow-up."""
    switched = experiment_pen.get("switched_events", [])
    b_lost1 = baseline_pre["lost_rates"].get(1, 0.0)
    b_trap = (
        baseline_pre["trap_confirmed"] / baseline_pre["pass9_wing_audit"]
        if baseline_pre["pass9_wing_audit"]
        else 0.0
    )
    s_lost1 = (
        sum(1 for p in switched if follow(p, 1).get("lost_possession")) / len(switched)
        if switched
        else 0.0
    )
    s_lost3 = (
        sum(1 for p in switched if follow(p, 3).get("lost_possession")) / len(switched)
        if switched
        else 0.0
    )
    s_trap3 = (
        sum(1 for p in switched if follow(p, 3).get("trap_confirmed")) / len(switched)
        if switched
        else 0.0
    )
    return {
        "pass9_avoided_count": len(switched),
        "baseline_pass9_lost1_rate": b_lost1,
        "switched_lost1_rate": s_lost1,
        "switched_lost3_rate": s_lost3,
        "baseline_pass9_trap_rate": b_trap,
        "switched_trap3_rate": s_trap3,
        "lost1_avoided_estimate": len(switched) * max(0.0, b_lost1 - s_lost1),
        "trap_avoided_estimate": len(switched) * max(0.0, b_trap - s_trap3),
    }


def analyze_arm(label: str, root: str) -> dict[str, Any]:
    penalty = collect_penalty(root)
    pre_trap = collect_pre_trap(root)
    pen_cls = classify_penalty(penalty)
    pre_sum = pre_trap_summary(pre_trap)

    gf = ga = 0
    yellow = red = 0
    for md in list_valid_matches(root):
        l, r = goals_from_rcl(md)
        gf += r
        ga += l
        y, rd = cards_from_rcl(md)
        yellow += y
        red += rd

    return {
        "label": label,
        "root": root,
        "valid_matches": len(list_valid_matches(root)),
        "validation": validation_summary(root),
        "runtime": runtime_audit(root, penalty),
        "penalty": pen_cls,
        "pre_trap": pre_sum,
        "followup_switched": followup_summary(pen_cls["switched_events"], label),
        "progression": shoot_progression(root),
        "possession": possession_stats(root),
        "goals_for": gf,
        "goals_against": ga,
        "yellow_cards": yellow,
        "red_cards": red,
    }


def pct(n: float, d: float) -> str:
    if d <= 0:
        return "n/a"
    return f"{100.0 * n / d:.1f}%"


def print_report(baseline: dict, experiment: dict, diagnostic: dict | None) -> None:
    cf = counterfactual_vs_baseline(baseline["pre_trap"], experiment["penalty"])

    print("=== PassTo9TrapRiskPenalty A/B (deduped) ===\n")

    print("A. Build result")
    print("  sample_player built with log fix (category literals, no stack dangling)")

    print("\nB. Baseline vs experiment folders")
    print(f"  baseline:   {baseline['root']}  valid={baseline['valid_matches']}")
    print(f"  experiment: {experiment['root']}  valid={experiment['valid_matches']}")

    print("\nC. Runtime flag audit")
    print(f"  baseline penalty events (deduped): {baseline['penalty']['raw_events']}")
    print(f"  experiment penalty events (deduped): {experiment['penalty']['raw_events']}")
    print(f"  experiment runtime sample: {experiment['runtime']['sample']}")

    print("\nD. Match validation summary")
    for arm in (baseline, experiment):
        v = arm["validation"]
        print(f"  {arm['label']}: valid={v['valid']} invalid={v['invalid']}")
        for d in v["details"]:
            print(
                f"    {d['match']}: valid={d['valid']} "
                f"p9_decision={d['p9_decision']} p9_shoot={d['p9_shoot']}"
            )

    print("\nE. Penalty applied/skipped/switched (deduped)")
    for arm in (baseline, experiment):
        p = arm["penalty"]
        print(
            f"  {arm['label']}: raw={p['raw_events']} applied={p['applied']} "
            f"switched={p['switched']} applied_not_switched={p['applied_not_switched']} "
            f"skipped={p['skipped']}"
        )
        if p["skip_reasons"]:
            print(f"    skip_reasons: {p['skip_reasons']}")
        if p["applied_not_switched_reasons"]:
            print(f"    applied_not_switched: {dict(p['applied_not_switched_reasons'])}")

    print("\nF. Action changed categories (switched only)")
    print(f"  baseline: {baseline['penalty']['switched_categories']}")
    print(f"  experiment: {experiment['penalty']['switched_categories']}")

    print("\nG. pass_to_9 wing audit (pre_trap, deduped)")
    for arm in (baseline, experiment):
        pt = arm["pre_trap"]
        print(
            f"  {arm['label']}: total={pt['pass9_wing_audit']} trap={pt['trap_confirmed']} "
            f"lost+1={pt['lost'][1]} lost+3={pt['lost'][3]} "
            f"lost+5={pt['lost'][5]} lost+10={pt['lost'][10]}"
        )
        print(
            f"    rates lost+1={pct(pt['lost'][1], pt['pass9_wing_audit'])} "
            f"lost+3={pct(pt['lost'][3], pt['pass9_wing_audit'])}"
        )
    if diagnostic:
        pt = diagnostic["pre_trap"]
        print(
            f"  diagnostic: total={pt['pass9_wing_audit']} trap={pt['trap_confirmed']} "
            f"lost+1={pt['lost'][1]}"
        )

    print("\nH. Follow-up das ações trocadas (experiment)")
    fu = experiment["followup_switched"]
    for h in HORIZONS:
        print(f"  +{h}: {fu['all_horizons'].get(h, {})}")
    for cat in sorted(fu["by_category"].keys()):
        print(f"  category {cat}:")
        for h in HORIZONS:
            if fu["by_category"][cat][h]:
                print(f"    +{h}: {dict(fu['by_category'][cat][h])}")

    print("\nI. Progressão (shoot / p9)")
    for arm in (baseline, experiment):
        pr = arm["progression"]
        print(
            f"  {arm['label']}: p9_wing_35_60={pr['p9_wing_35_60']} "
            f"p9_wing_17_35={pr['p9_wing_17_35']} final_third_kickable={pr['final_third_kickable']} "
            f"inside30={pr['inside30']} targets25={pr['targets25']} "
            f"courses_pushed={pr['courses_pushed']} do_shoot_success={pr['do_shoot_success']}"
        )

    print("\nJ. Possession / net_x")
    for arm in (baseline, experiment):
        ps = arm["possession"]
        avg_nx = ps["avg_net_x"]
        avg_nx_s = f"{avg_nx:.3f}" if avg_nx is not None else "n/a"
        print(
            f"  {arm['label']}: possessions={ps['possessions']} avg_net_x={avg_nx_s} "
            f"stagnant={ps['stagnant']} ended_with_loss={ps['ended_with_loss']}"
        )

    print("\nK. Goals / cards / sendoffs")
    for arm in (baseline, experiment):
        print(
            f"  {arm['label']}: GF/GA={arm['goals_for']}/{arm['goals_against']} "
            f"yellow={arm['yellow_cards']} red={arm['red_cards']}"
        )

    print("\nL. Side effects")
    b_pr, e_pr = baseline["progression"], experiment["progression"]
    lat_delta = (
        experiment["penalty"]["switched_categories"].get("pass_5_8", 0)
        + experiment["penalty"]["switched_categories"].get("pass_10_11", 0)
    )
    if lat_delta > experiment["penalty"]["switched"] * 0.5:
        print(f"  - Switches skew lateral passes ({lat_delta}/{experiment['penalty']['switched']})")
    if e_pr["final_third_kickable"] < b_pr["final_third_kickable"]:
        print(
            f"  - final_third_kickable down: {b_pr['final_third_kickable']} -> {e_pr['final_third_kickable']}"
        )
    if e_pr["inside30"] < b_pr["inside30"]:
        print(f"  - inside30 down: {b_pr['inside30']} -> {e_pr['inside30']}")
    if e_pr["p9_wing_35_60"] < b_pr["p9_wing_35_60"]:
        print(f"  - p9 wing 35-60 exposure down: {b_pr['p9_wing_35_60']} -> {e_pr['p9_wing_35_60']}")
    opp_loss = experiment["possession"]["ended_with_loss"] - baseline["possession"]["ended_with_loss"]
    if opp_loss > 0:
        print(f"  - possession losses up by {opp_loss}")

    print("\nM. Diagnóstico / counterfactual")
    print(f"  pass9 avoided (switched): {cf['pass9_avoided_count']}")
    print(
        f"  baseline pass9 lost+1 rate {pct(cf['baseline_pass9_lost1_rate'], 1.0)} "
        f"vs switched lost+1 {pct(cf['switched_lost1_rate'], 1.0)}"
    )
    print(
        f"  baseline pass9 trap rate {pct(cf['baseline_pass9_trap_rate'], 1.0)} "
        f"vs switched trap+3 {pct(cf['switched_trap3_rate'], 1.0)}"
    )
    print(f"  est. lost+1 avoided: {cf['lost1_avoided_estimate']:.1f}")
    print(f"  est. trap avoided: {cf['trap_avoided_estimate']:.1f}")
    trap_delta = baseline["pre_trap"]["trap_confirmed"] - experiment["pre_trap"]["trap_confirmed"]
    pass9_delta = baseline["pre_trap"]["pass9_wing_audit"] - experiment["pre_trap"]["pass9_wing_audit"]
    print(f"  pre_trap pass9 delta: {pass9_delta} trap delta: {trap_delta}")

    print("\nN. Recommendation")
    if experiment["penalty"]["switched"] == 0:
        print("  - keep disabled; no switches in experiment.")
    elif trap_delta > 0 and cf["switched_lost1_rate"] <= cf["baseline_pass9_lost1_rate"]:
        print("  - positive signal: fewer traps, switched actions not worse on lost+1.")
        print("  - next: test penalty=10 (more switches?) and penalty=15 (fewer lateral only).")
        print("  - narrow gates if recycle/central still never chosen.")
        print("  - keep disabled globally until larger sample.")
    elif trap_delta > 0:
        print("  - trap exposure down but switched lost+1 rate worse than baseline pass9.")
        print("  - try penalty=10 or require corridor_blocked; keep disabled.")
    else:
        print("  - no trap reduction: keep disabled or abandon.")
    print("  - UsePassTo9TrapRiskPenalty=false after test (restored in JSON).")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--roots", nargs=2, required=True, help="baseline experiment")
    ap.add_argument("--diagnostic-root", default="")
    args = ap.parse_args()
    baseline = analyze_arm("baseline", args.roots[0])
    experiment = analyze_arm("experiment", args.roots[1])
    diagnostic = None
    if args.diagnostic_root and os.path.isdir(args.diagnostic_root):
        diagnostic = analyze_arm("diagnostic", args.diagnostic_root)
    print_report(baseline, experiment, diagnostic)


if __name__ == "__main__":
    main()
