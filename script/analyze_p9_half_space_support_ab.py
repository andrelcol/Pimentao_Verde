#!/usr/bin/env python3
"""Analyze P9HalfSpaceSupport A/B batch."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_advance_support_audit as p9audit  # noqa: E402
import analyze_match_events as match_events  # noqa: E402


def load_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def assignment_stats(rows: list[dict]) -> dict[str, Any]:
    ctr = Counter()
    by_player: Counter = Counter()
    for r in rows:
        if r.get("assignment_created"):
            ctr["created"] += 1
            by_player[int(r.get("player_unum", 0))] += 1
        if r.get("assignment_executed"):
            ctr["executed"] += 1
        if r.get("reached_target"):
            ctr["reached"] += 1
        if r.get("assignment_overridden_by_unmark"):
            ctr["overridden_by_unmark"] += 1
        if r.get("assignment_overridden_by_formation"):
            ctr["overridden_by_formation"] += 1
        if r.get("hold_window_expired"):
            ctr["expired"] += 1
    return {"totals": dict(ctr), "by_player": dict(by_player), "n_events": len(rows)}


def chain_u10_u11_stats(match_dirs: list[str]) -> dict[str, int]:
    ctr: Counter = Counter()
    for md in match_dirs:
        for f in glob.glob(os.path.join(md, "player_09_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != "chain_action_candidates":
                    continue
                for c in r.get("top_candidates") or []:
                    if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
                        continue
                    ru = c.get("receiver_unum") or c.get("target_receiver")
                    if ru not in (10, 11):
                        continue
                    ctr["pass_generated"] += 1
                    if c.get("safe_candidate") or c.get("safe_with_noise"):
                        ctr["pass_safe"] += 1
                sel = r.get("selected_receiver")
                if sel in (10, 11) and r.get("selected_action") == "pass":
                    ctr["pass_selected"] += 1
    return dict(ctr)


def progression_agg(match_dirs: list[str]) -> dict[str, float]:
    poss = stagnant = loss = 0
    net_x: list[float] = []
    for md in match_dirs:
        for r in load_jsonl(os.path.join(md, "progression_analysis.jsonl")):
            if r.get("type") != "possession_sequence_summary":
                continue
            poss += 1
            nx = float(r.get("net_x_progress") or 0)
            net_x.append(nx)
            if abs(nx) < 1.0:
                stagnant += 1
            if r.get("ended_with_loss"):
                loss += 1
    return {
        "possessions": poss,
        "stagnant": stagnant,
        "ended_loss": loss,
        "avg_net_x": statistics.mean(net_x) if net_x else 0.0,
    }


def shoot_agg(match_dirs: list[str]) -> dict[str, int]:
    inside30 = t25 = courses = shoot_ok = 0
    for md in match_dirs:
        for r in load_jsonl(os.path.join(md, "player_09_shoot.jsonl")):
            if r.get("type") != "shoot_generator_summary":
                continue
            if r.get("kickable") and float(r.get("dist_to_goal") or 999) <= 30:
                inside30 += 1
            if int(r.get("target_points_tested") or 0) == 25:
                t25 += 1
            if int(r.get("courses_pushed") or 0) > 0:
                courses += 1
            if r.get("do_shoot_success"):
                shoot_ok += 1
    return {
        "inside30_kickable": inside30,
        "target_points_tested_25": t25,
        "courses_pushed": courses,
        "do_shoot_success": shoot_ok,
    }


def analyze_arm(arm_root: str, arm: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(arm_root, "match_*")))
    p9_rows: list[dict] = []
    assign_rows: list[dict] = []
    for md in match_dirs:
        idx = p9audit.load_match_index(md)
        p9_rows.extend(p9audit.build_situations(idx, arm))
        for r in load_jsonl(os.path.join(md, "support_analysis.jsonl")):
            if r.get("type") == "p9_half_space_support":
                assign_rows.append(r)
    return {
        "arm": arm,
        "root": arm_root,
        "match_dirs": match_dirs,
        "p9_rows": p9_rows,
        "assign": assignment_stats(assign_rows),
        "chain": chain_u10_u11_stats(match_dirs),
        "prog": progression_agg(match_dirs),
        "shoot": shoot_agg(match_dirs),
    }


def metric_summary(rows: list[dict]) -> dict[str, float]:
    if not rows:
        return {}
    keys = (
        "nearby_support_count",
        "central_support_count",
        "forward_support_count",
        "safe_pass_support_count",
        "possession_escape_count",
        "isolation_score",
    )
    out: dict[str, float] = {}
    for k in keys:
        vals = [r[k] for r in rows]
        out[f"{k}_mean"] = statistics.mean(vals)
        out[f"{k}_med"] = statistics.median(vals)
    return out


def print_report(root: str, baseline: dict, experiment: dict) -> None:
    print("=== P9HalfSpaceSupport A/B Report ===\n")
    print("C. Baseline vs experiment folders")
    print(f"  baseline:   {baseline['root']}")
    print(f"  experiment: {experiment['root']}")

    print("\nF. Assignment stats")
    for arm_name, arm in [("baseline", baseline), ("experiment", experiment)]:
        a = arm["assign"]
        print(f"  {arm_name}: {a['totals']} by_player={a['by_player']} events={a['n_events']}")

    br, er = baseline["p9_rows"], experiment["p9_rows"]
    print("\nG. Suporte ao 9 (offensive_support_snapshot carrier=9)")
    for arm_name, rows in [("baseline", br), ("experiment", er)]:
        m = metric_summary(rows)
        print(f"  {arm_name} n={len(rows)}:")
        for k in (
            "forward_support_count",
            "central_support_count",
            "safe_pass_support_count",
            "isolation_score",
        ):
            print(f"    {k}: mean={m.get(k+'_mean',0):.2f} med={m.get(k+'_med',0):.2f}")

    print("\nH. Distribuição classes p9 audit")
    for arm_name, rows in [("baseline", br), ("experiment", er)]:
        ctr = Counter(r["class"] for r in rows)
        print(f"  {arm_name}:")
        for c in p9audit.CLASSES:
            n = ctr.get(c, 0)
            print(f"    {c}: {n} ({pct(n, len(rows))})")

    print("\nI. Progressão / chute")
    for arm_name, arm in [("baseline", baseline), ("experiment", experiment)]:
        s = arm["shoot"]
        print(
            f"  {arm_name}: inside30={s['inside30_kickable']} t25={s['target_points_tested_25']} "
            f"courses={s['courses_pushed']} shoot_ok={s['do_shoot_success']}"
        )

    print("\nJ. Posse")
    for arm_name, arm in [("baseline", baseline), ("experiment", experiment)]:
        p = arm["prog"]
        print(
            f"  {arm_name}: poss={p['possessions']} avg_net_x={p['avg_net_x']:.2f} "
            f"stagnant={p['stagnant']} loss={p['ended_loss']}"
        )

    print("\nK. Chain u10/u11")
    for arm_name, arm in [("baseline", baseline), ("experiment", experiment)]:
        print(f"  {arm_name}: {arm['chain']}")

    print("\nM. Comparação vs objetivo")
    bm = metric_summary(br)
    em = metric_summary(er)
    bp = baseline["prog"]
    ep = experiment["prog"]
    checks = [
        ("forward_support med ↑", em.get("forward_support_count_med", 0), bm.get("forward_support_count_med", 0)),
        ("central_support med ↑", em.get("central_support_count_med", 0), bm.get("central_support_count_med", 0)),
        ("isolation_score mean ↓", em.get("isolation_score_mean", 0), bm.get("isolation_score_mean", 0)),
        ("stagnant ↓", ep["stagnant"], bp["stagnant"]),
        ("possessions", ep["possessions"], bp["possessions"]),
    ]
    for label, exp_v, base_v in checks:
        arrow = "↑" if exp_v > base_v else ("↓" if exp_v < base_v else "=")
        print(f"  {label}: {base_v:.2f} → {exp_v:.2f} {arrow}")

    lat_b = sum(1 for r in br if r["class"] == "lateral_support_only")
    lat_e = sum(1 for r in er if r["class"] == "lateral_support_only")
    print(f"  lateral_support_only: {lat_b} → {lat_e}")

    print("\nN. Recomendação")
    success = (
        em.get("forward_support_count_med", 0) > bm.get("forward_support_count_med", 0)
        and em.get("isolation_score_mean", 99) <= bm.get("isolation_score_mean", 99)
        and lat_e <= lat_b + max(2, len(er) // 10)
        and ep["stagnant"] <= bp["stagnant"] + 2
    )
    if success:
        print("  Manter enabled para iteração (ajustar slots/hold); sinais positivos no suporte.")
    elif experiment["assign"]["totals"].get("executed", 0) == 0:
        print("  Ajustar gates/slots — assignments não executaram.")
    elif lat_e > lat_b + 3 or ep["stagnant"] > bp["stagnant"] + 3:
        print("  Ajustar u11 inside ou reduzir hold; lateral/stagnant piorou.")
    else:
        print("  Manter disabled; efeito marginal — testar u10-only ou u11-only antes de abandonar.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    baseline = analyze_arm(os.path.join(args.root, "baseline"), "baseline")
    experiment = analyze_arm(os.path.join(args.root, "experiment"), "experiment")
    print_report(args.root, baseline, experiment)


if __name__ == "__main__":
    main()
