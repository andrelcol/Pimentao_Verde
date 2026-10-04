#!/usr/bin/env python3
"""PassTo9TrapRiskPenalty penalty sweep analysis (baseline + 8/10/12/15)."""

from __future__ import annotations

import argparse
import glob
import os
import sys
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pass_to_9_trap_risk_penalty_ab as ab  # noqa: E402

ARMS = (
    ("arm_a_baseline", "baseline (off)", None),
    ("arm_b_penalty_8", "penalty=8", 8.0),
    ("arm_c_penalty_10", "penalty=10", 10.0),
    ("arm_d_penalty_12", "penalty=12", 12.0),
    ("arm_e_penalty_15", "penalty=15", 15.0),
)
CAT_ORDER = (
    "pass_5_8",
    "pass_10_11",
    "recycle",
    "central_half",
    "forward_non9",
    "switch",
)


def pct(n: float, d: float) -> str:
    if d <= 0:
        return "n/a"
    return f"{100.0 * n / d:.1f}%"


def switched_lost_rate(arm: dict, h: int) -> float | None:
    switched = arm["penalty"].get("switched_events", [])
    if not switched:
        return None
    lost = sum(1 for p in switched if ab.follow(p, h).get("lost_possession"))
    return lost / len(switched)


def followup_counts(arm: dict, h: int) -> dict[str, int]:
    switched = arm["penalty"].get("switched_events", [])
    out = {"lost": 0, "kept": 0, "dist_improved": 0, "left_wing": 0, "trap": 0}
    for p in switched:
        fu = ab.follow(p, h)
        if not fu:
            continue
        if fu.get("lost_possession"):
            out["lost"] += 1
        if fu.get("possession_kept"):
            out["kept"] += 1
        if fu.get("dist_to_goal_improved"):
            out["dist_improved"] += 1
        if fu.get("left_wing"):
            out["left_wing"] += 1
        if fu.get("trap_confirmed"):
            out["trap"] += 1
    return out


def lateral_share(arm: dict) -> float:
    cats = arm["penalty"]["switched_categories"]
    sw = arm["penalty"]["switched"]
    if sw <= 0:
        return 0.0
    lat = cats.get("pass_5_8", 0) + cats.get("pass_10_11", 0)
    return lat / sw


def score_tradeoff(baseline: dict, arm: dict) -> dict[str, Any]:
    """Higher is better. Compare penalty arm vs baseline."""
    b_pt = baseline["pre_trap"]
    a_pt = arm["pre_trap"]
    b_pr = baseline["progression"]
    a_pr = arm["progression"]
    b_ps = baseline["possession"]
    a_ps = arm["possession"]

    trap_delta = b_pt["trap_confirmed"] - a_pt["trap_confirmed"]
    lost1_delta = b_pt["lost"][1] - a_pt["lost"][1]
    pass9_delta = b_pt["pass9_wing_audit"] - a_pt["pass9_wing_audit"]

    sw = arm["penalty"]["switched"]
    s_lost1 = switched_lost_rate(arm, 1)
    b_lost1_rate = b_pt["lost_rates"].get(1, 0.0)

    ft_ok = a_pr["final_third_kickable"] >= max(1, int(b_pr["final_third_kickable"] * 0.5))
    poss_ok = a_ps["possessions"] >= int(b_ps["possessions"] * 0.7)

    score = 0.0
    if trap_delta > 0:
        score += trap_delta * 3.0
    if lost1_delta > 0:
        score += lost1_delta * 2.0
    if s_lost1 is not None and s_lost1 < b_lost1_rate:
        score += (b_lost1_rate - s_lost1) * 20.0
    if a_pr["final_third_kickable"] == 0 and b_pr["final_third_kickable"] > 0:
        score -= 15.0
    elif ft_ok:
        score += 5.0
    if not poss_ok:
        score -= 8.0
    if lateral_share(arm) >= 0.95 and sw > 0:
        score -= 3.0
    recycle_central = (
        arm["penalty"]["switched_categories"].get("recycle", 0)
        + arm["penalty"]["switched_categories"].get("central_half", 0)
    )
    if recycle_central > 0 and s_lost1 is not None and s_lost1 > 0.5:
        score -= 5.0

    return {
        "score": score,
        "trap_delta": trap_delta,
        "lost1_delta": lost1_delta,
        "pass9_delta": pass9_delta,
        "switched_lost1_rate": s_lost1,
        "baseline_lost1_rate": b_lost1_rate,
        "final_third_ok": ft_ok,
        "possessions_ok": poss_ok,
        "lateral_share": lateral_share(arm),
    }


def load_arms(root: str) -> list[dict[str, Any]]:
    arms = []
    for dirname, label, penalty in ARMS:
        path = os.path.join(root, dirname)
        if not os.path.isdir(path):
            alt = os.path.join(root, dirname.replace("arm_", ""))
            path = alt if os.path.isdir(alt) else path
        if not os.path.isdir(path):
            print(f"WARNING: missing arm dir {path}", file=sys.stderr)
            continue
        data = ab.analyze_arm(label, path)
        data["penalty_value"] = penalty
        data["dirname"] = dirname
        arms.append(data)
    return arms


def print_sections_a_through_i(arms: list[dict[str, Any]]) -> None:
    baseline = next((a for a in arms if a.get("penalty_value") is None), arms[0] if arms else None)

    print("A. Partidas válidas/inválidas")
    for arm in arms:
        v = arm["validation"]
        print(
            f"  {arm['label']:16s} valid={v['valid']} invalid={v['invalid']} "
            f"root={arm['root']}"
        )

    print("\nB. Penalty applied / switched / applied_not_switched / skipped")
    for arm in arms:
        p = arm["penalty"]
        print(
            f"  {arm['label']:16s} raw={p['raw_events']:3d} applied={p['applied']:3d} "
            f"switched={p['switched']:3d} not_switched={p['applied_not_switched']:3d} "
            f"skipped={p['skipped']:3d}"
        )
        if p["skip_reasons"]:
            print(f"    skip: {p['skip_reasons']}")

    print("\nC. Categorias das trocas")
    for arm in arms:
        cats = arm["penalty"]["switched_categories"]
        parts = [f"{c}={cats.get(c, 0)}" for c in CAT_ORDER if cats.get(c, 0)]
        extra = [f"{k}={v}" for k, v in sorted(cats.items()) if k not in CAT_ORDER]
        print(f"  {arm['label']:16s} switched={arm['penalty']['switched']}  {', '.join(parts + extra) or '—'}")

    print("\nD. pass_to_9 wing audit (pre_trap, deduped)")
    for arm in arms:
        pt = arm["pre_trap"]
        print(
            f"  {arm['label']:16s} total={pt['pass9_wing_audit']:3d} trap={pt['trap_confirmed']:3d} "
            f"lost+1={pt['lost'][1]:3d} lost+3={pt['lost'][3]:3d} "
            f"lost+5={pt['lost'][5]:3d} lost+10={pt['lost'][10]:3d}"
        )

    print("\nE. Follow-up das ações trocadas")
    for arm in arms:
        if arm["penalty"]["switched"] == 0:
            print(f"  {arm['label']:16s} (no switches)")
            continue
        print(f"  {arm['label']}:")
        for h in (1, 3, 5):
            fc = followup_counts(arm, h)
            lr = switched_lost_rate(arm, h)
            lr_s = pct(lr, 1.0) if lr is not None else "n/a"
            print(
                f"    +{h}: lost={fc['lost']} ({lr_s}) kept={fc['kept']} "
                f"dist↑={fc['dist_improved']} left_wing={fc['left_wing']} trap={fc['trap']}"
            )

    print("\nF. Progressão (p9 shoot)")
    for arm in arms:
        pr = arm["progression"]
        print(
            f"  {arm['label']:16s} wing35-60={pr['p9_wing_35_60']:4d} wing17-35={pr['p9_wing_17_35']:3d} "
            f"final_third={pr['final_third_kickable']:3d} inside30={pr['inside30']:3d} "
            f"t25={pr['targets25']:3d} courses={pr['courses_pushed']:3d} shoot={pr['do_shoot_success']:3d}"
        )

    print("\nG. Possession")
    for arm in arms:
        ps = arm["possession"]
        avg = ps["avg_net_x"]
        avg_s = f"{avg:.3f}" if avg is not None else "n/a"
        print(
            f"  {arm['label']:16s} poss={ps['possessions']:3d} avg_net_x={avg_s} "
            f"stagnant={ps['stagnant']:3d} ended_loss={ps['ended_with_loss']:3d}"
        )

    print("\nH. Goals / cards / sendoffs")
    for arm in arms:
        print(
            f"  {arm['label']:16s} GF/GA={arm['goals_for']}/{arm['goals_against']} "
            f"yellow={arm['yellow_cards']} red={arm['red_cards']}"
        )

    print("\nI. Side effects (vs baseline)")
    if baseline:
        b_pr = baseline["progression"]
        b_ps = baseline["possession"]
        for arm in arms:
            if arm is baseline:
                continue
            pr = arm["progression"]
            ps = arm["possession"]
            notes = []
            if pr["final_third_kickable"] < b_pr["final_third_kickable"]:
                notes.append(f"final_third {b_pr['final_third_kickable']}→{pr['final_third_kickable']}")
            if pr["p9_wing_35_60"] < b_pr["p9_wing_35_60"] * 0.6:
                notes.append(f"wing35-60 −{100*(1-pr['p9_wing_35_60']/max(1,b_pr['p9_wing_35_60'])):.0f}%")
            if ps["possessions"] < b_ps["possessions"] * 0.7:
                notes.append(f"possessions {b_ps['possessions']}→{ps['possessions']}")
            if lateral_share(arm) >= 0.9 and arm["penalty"]["switched"] > 0:
                notes.append(f"lateral {lateral_share(arm)*100:.0f}%")
            if ps["ended_with_loss"] > b_ps["ended_with_loss"]:
                notes.append(f"losses {b_ps['ended_with_loss']}→{ps['ended_with_loss']}")
            print(f"  {arm['label']:16s} {'; '.join(notes) or '—'}")


def print_report(arms: list[dict[str, Any]]) -> None:
    print("=== PassTo9TrapRiskPenalty Penalty Sweep ===\n")
    print_sections_a_through_i(arms)
    baseline = next((a for a in arms if a.get("penalty_value") is None), arms[0] if arms else None)

    print("\nJ. Melhor trade-off (score vs baseline)")
    ranked: list[tuple[str, dict]] = []
    if baseline:
        for arm in arms:
            if arm["penalty_value"] is None:
                continue
            tb = score_tradeoff(baseline, arm)
            ranked.append((arm["label"], tb))
        ranked.sort(key=lambda x: x[1]["score"], reverse=True)
        for label, tb in ranked:
            slr = tb["switched_lost1_rate"]
            slr_s = pct(slr, 1.0) if slr is not None else "n/a"
            print(
                f"  {label:16s} score={tb['score']:6.1f} trapΔ={tb['trap_delta']:+d} "
                f"lost1Δ={tb['lost1_delta']:+d} pass9Δ={tb['pass9_delta']:+d} "
                f"sw_lost1={slr_s} ft_ok={tb['final_third_ok']} poss_ok={tb['possessions_ok']}"
            )

    print("\nK. Recomendação")
    if not baseline or not ranked:
        print("  - dados insuficientes; manter disabled.")
        return

    best_label, best_tb = ranked[0]
    best_arm = next(a for a in arms if a["label"] == best_label)
    b_ft = baseline["progression"]["final_third_kickable"]
    a_ft = best_arm["progression"]["final_third_kickable"]

    if best_tb["score"] <= 0 or (best_tb["trap_delta"] <= 0 and best_tb["lost1_delta"] <= 0):
        print("  - abandonar ou estreitar gates: nenhum penalty melhorou trap/lost vs baseline.")
        print("  - manter UsePassTo9TrapRiskPenalty=false.")
    elif a_ft == 0 and b_ft > 0:
        print(f"  - {best_label} reduz trap mas zera p9 final_third ({b_ft}→0).")
        print("  - manter disabled; estreitar gates antes de novo sweep.")
        if any(a["label"] == "penalty=10" for a, _ in [(x, score_tradeoff(baseline, x)) for x in arms if x["penalty_value"]]):
            print("  - considerar lote maior só se gates forem mais restritos.")
    else:
        pv = best_arm["penalty_value"]
        print(f"  - melhor trade-off neste sweep: penalty={pv} ({best_label}).")
        print(f"    trapΔ={best_tb['trap_delta']:+d} lost1Δ={best_tb['lost1_delta']:+d} "
              f"final_third={a_ft} poss_ok={best_tb['possessions_ok']}")
        print("  - manter disabled globalmente; validar em lote 5×300s antes de enable.")
        if pv and pv > 10:
            print("  - penalty menor (8/10) pode preservar mais volume ofensivo — verificar na tabela F/G.")

    recycle_any = any(
        a["penalty"]["switched_categories"].get("recycle", 0)
        + a["penalty"]["switched_categories"].get("central_half", 0)
        > 0
        for a in arms
        if a["penalty_value"] is not None
    )
    if recycle_any:
        print("  - recycle/central apareceu em algum braço: verificar follow-up lost antes de usar.")

    print("  - UsePassTo9TrapRiskPenalty=false (restaurado em JSON após sweep).")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="sweep archive root")
    args = ap.parse_args()
    arms = load_arms(args.root)
    if not arms:
        print("No arms found.", file=sys.stderr)
        sys.exit(1)
    print_report(arms)


if __name__ == "__main__":
    main()
