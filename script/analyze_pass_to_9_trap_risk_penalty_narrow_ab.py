#!/usr/bin/env python3
"""Narrow-gate PassTo9TrapRiskPenalty A/B (passer=11, trap>=3, penalty=15)."""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pass_to_9_trap_risk_penalty_ab as ab  # noqa: E402
import analyze_pass_to_9_penalty_progression_impact as impact  # noqa: E402

H = (1, 3, 5, 10, 20)


def follow(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


def fu_metric(fu: dict, *keys: str) -> bool:
    for k in keys:
        if fu.get(k):
            return True
    return False


def analyze_arm(label: str, root: str) -> dict:
    data = ab.analyze_arm(label, root)
    penalty = ab.collect_penalty(root)
    pre = ab.collect_pre_trap(root)
    switches = impact.load_switches(root) if "penalty=15" in label or "experiment" in label else []

    skip_all = Counter()
    skip_pass9 = Counter()
    for p in penalty:
        skip_all[p.get("skip_reason", "?")] += 1
        if p.get("receiver_unum") == 9 or p.get("pass9_score_before", -1e8) > -1e8:
            skip_pass9[p.get("skip_reason", "?")] += 1

    pre_by_passer = Counter(int(e.get("passer_unum", 0)) for e in pre)
    trap_by_passer = Counter(
        int(e.get("passer_unum", 0))
        for e in pre
        if (e.get("trap_risk") or {}).get("trap_confirmed")
    )

    sw_fu: dict[int, dict] = {h: {} for h in H}
    for h in H:
        sw = [s for s in switches]
        n = len(sw)
        if n == 0:
            continue
        sw_fu[h] = {
            "lost": sum(1 for s in sw if s.horizons.get(h, {}).get("lost_possession")),
            "kept": sum(1 for s in sw if s.horizons.get(h, {}).get("possession_kept")),
            "dist": sum(
                1
                for s in sw
                if s.horizons.get(h, {}).get("ball_dist_improved")
                or s.horizons.get(h, {}).get("dist_to_goal_improved")
            ),
            "ft10": sum(
                1
                for s in sw
                if s.horizons.get(h, {}).get("final_third")
                or s.horizons.get(h, {}).get("p9_final_third_shoot")
            ),
            "p9k": sum(
                1
                for s in sw
                if s.horizons.get(h, {}).get("p9_kickable")
                or s.horizons.get(h, {}).get("p9_kickable_shoot")
            ),
            "trap": sum(1 for s in sw if s.horizons.get(h, {}).get("trap_confirmed")),
            "n": n,
        }

    return {
        **data,
        "skip_all": dict(skip_all),
        "skip_pass9": dict(skip_pass9),
        "pre_by_passer": dict(pre_by_passer),
        "trap_by_passer": dict(trap_by_passer),
        "switches": switches,
        "sw_fu": sw_fu,
    }


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def print_report(baseline: dict, experiment: dict, wide: dict | None) -> None:
    print("=== PassTo9TrapRiskPenalty Narrow Gate A/B ===\n")

    print("A. Build result")
    print("  sample_player built before run (see runner log)")

    print("\nB. Baseline vs experiment folders")
    print(f"  baseline:   {baseline['root']} valid={baseline['valid_matches']}")
    print(f"  experiment: {experiment['root']} valid={experiment['valid_matches']}")

    print("\nC. Runtime flag audit")
    print(f"  experiment sample: {experiment['runtime'].get('sample', {})}")

    print("\nD. Match validation")
    for arm in (baseline, experiment):
        v = arm["validation"]
        print(f"  {arm['label']}: valid={v['valid']} invalid={v['invalid']}")

    print("\nE. Penalty applied / switched / not_switched / skipped")
    for arm in (baseline, experiment):
        p = arm["penalty"]
        print(
            f"  {arm['label']:12s} raw={p['raw_events']:3d} applied={p['applied']:3d} "
            f"switched={p['switched']:3d} not_switched={p['applied_not_switched']:3d} "
            f"skipped={p['skipped']:3d}"
        )

    print("\nF. Skip reasons (all penalty events / pass9-related)")
    print("  all events:")
    for arm in (baseline, experiment):
        print(f"    {arm['label']}: {arm['skip_all']}")
    print("  experiment highlights:")
    exp_skip = experiment["skip_all"]
    print(f"    passer_not_allowed: {exp_skip.get('passer_not_allowed', 0)}")
    print(f"    trap_risk_too_low: {exp_skip.get('trap_risk_too_low', 0)}")
    print(f"    (legacy trap_risk_low: {exp_skip.get('trap_risk_low', 0)})")

    print("\nG. Categorias das trocas")
    for arm in (baseline, experiment):
        print(f"  {arm['label']}: {arm['penalty']['switched_categories']}")

    print("\nH. pass_to_9 wing audit")
    for arm in (baseline, experiment):
        pt = arm["pre_trap"]
        print(
            f"  {arm['label']:12s} total={pt['pass9_wing_audit']:3d} trap={pt['trap_confirmed']:3d} "
            f"lost+1={pt['lost'][1]:3d} lost+3={pt['lost'][3]:3d} "
            f"lost+5={pt['lost'][5]:3d} lost+10={pt['lost'][10]:3d}"
        )
        print(f"    by passer (audit): {arm['pre_by_passer']}")
        print(f"    trap by passer: {arm['trap_by_passer']}")

    print("\nI. Follow-up das trocas (enriched)")
    for arm in (experiment,):
        for h in (1, 3, 5, 10):
            fu = arm["sw_fu"].get(h, {})
            n = fu.get("n", 0)
            if not n:
                continue
            print(
                f"  +{h}: lost={fu.get('lost', 0)}/{n} ({pct(fu.get('lost', 0), n)}) "
                f"dist↑={fu.get('dist', 0)} ft={fu.get('ft10', 0)} "
                f"p9_kick={fu.get('p9k', 0)} trap={fu.get('trap', 0)}"
            )

    print("\nJ. Progressão (p9 shoot)")
    b_pr, e_pr = baseline["progression"], experiment["progression"]
    for arm in (baseline, experiment):
        pr = arm["progression"]
        print(
            f"  {arm['label']:12s} wing35-60={pr['p9_wing_35_60']:4d} wing17-35={pr['p9_wing_17_35']:3d} "
            f"final_third={pr['final_third_kickable']:4d} inside30={pr['inside30']:3d} "
            f"t25={pr['targets25']:3d} courses={pr['courses_pushed']:3d}"
        )
    ft_ratio = e_pr["final_third_kickable"] / max(1, b_pr["final_third_kickable"])
    print(f"  final_third ratio exp/base: {ft_ratio:.1%} (success threshold >= 70%)")

    print("\nK. Possession")
    for arm in (baseline, experiment):
        ps = arm["possession"]
        avg = ps["avg_net_x"]
        avg_s = f"{avg:.3f}" if avg is not None else "n/a"
        print(
            f"  {arm['label']:12s} poss={ps['possessions']:3d} avg_net_x={avg_s} "
            f"stagnant={ps['stagnant']:3d} ended_loss={ps['ended_with_loss']:3d}"
        )

    print("\nL. Goals / cards")
    for arm in (baseline, experiment):
        print(
            f"  {arm['label']:12s} GF/GA={arm['goals_for']}/{arm['goals_against']} "
            f"yellow={arm['yellow_cards']} red={arm['red_cards']}"
        )

    print("\nM. Side effects vs baseline")
    sw = experiment["penalty"]["switched"]
    lat = sum(
        experiment["penalty"]["switched_categories"].get(c, 0)
        for c in ("pass_5_8", "pass_10_11")
    )
    print(f"  switches: {baseline['penalty']['switched']} -> {sw}")
    if wide:
        print(f"  wide penalty=15 switches (ref): {wide['penalty']['switched']}")
    print(f"  lateral share: {pct(lat, sw)}")
    print(
        f"  final_third: {b_pr['final_third_kickable']} -> {e_pr['final_third_kickable']} "
        f"({ft_ratio:.0%})"
    )

    b_pt, e_pt = baseline["pre_trap"], experiment["pre_trap"]
    print("\nN. Diagnóstico")
    trap_ok = e_pt["trap_confirmed"] <= b_pt["trap_confirmed"]
    lost_ok = e_pt["lost"][1] <= b_pt["lost"][1]
    ft_ok = ft_ratio >= 0.70
    sw_ok = sw < (wide["penalty"]["switched"] if wide else 999)
    print(f"  trap↓: {trap_ok} ({b_pt['trap_confirmed']} -> {e_pt['trap_confirmed']})")
    print(f"  lost+1↓: {lost_ok} ({b_pt['lost'][1]} -> {e_pt['lost'][1]})")
    print(f"  final_third >= 70% baseline: {ft_ok} ({ft_ratio:.1%})")
    print(f"  switches << wide 15: {sw_ok} ({sw} vs {wide['penalty']['switched'] if wide else '?'})")
    print(f"  passer_not_allowed skips: {experiment['skip_all'].get('passer_not_allowed', 0)}")

    print("\nO. Recomendação")
    success = trap_ok and lost_ok and ft_ok and sw > 0
    if success and ft_ok:
        print("  - gate estreito atinge critérios preliminares; manter disabled até 2º lote 5×300s.")
        print("  - considerar enable só em PlayOn + u11→p9 wing trap>=3 após confirmação.")
    elif trap_ok and ft_ok and not lost_ok:
        print("  - trap/final_third ok mas lost+1 não melhorou; manter disabled, ajustar penalty 12 no gate.")
    elif trap_ok and not ft_ok:
        print("  - gate reduz switches mas final_third ainda baixo; estreitar mais ou penalty menor.")
    else:
        print("  - manter disabled; testar corridor_blocked no log ou abandonar linha.")
    print("  - UsePassTo9TrapRiskPenalty=false (JSON default).")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--wide-reference", default="")
    args = ap.parse_args()
    baseline = analyze_arm("baseline", os.path.join(args.root, "baseline"))
    experiment = analyze_arm("experiment", os.path.join(args.root, "experiment"))
    wide = None
    if args.wide_reference and os.path.isdir(args.wide_reference):
        wide = analyze_arm("wide_p15", args.wide_reference)
    print_report(baseline, experiment, wide)


if __name__ == "__main__":
    main()
