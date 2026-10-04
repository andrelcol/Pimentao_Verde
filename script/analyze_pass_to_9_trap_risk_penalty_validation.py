#!/usr/bin/env python3
"""PassTo9TrapRiskPenalty validation: baseline vs penalty=10 vs penalty=15."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pass_to_9_trap_risk_penalty_sweep as sweep  # noqa: E402

ARMS = (
    ("arm_a_baseline", "baseline (off)", None),
    ("arm_b_penalty_10", "penalty=10", 10.0),
    ("arm_c_penalty_15", "penalty=15", 15.0),
)


def load_arms(root: str) -> list[dict[str, Any]]:
    arms = []
    for dirname, label, penalty in ARMS:
        path = os.path.join(root, dirname)
        if not os.path.isdir(path):
            print(f"WARNING: missing arm dir {path}", file=sys.stderr)
            continue
        data = sweep.ab.analyze_arm(label, path)
        data["penalty_value"] = penalty
        data["dirname"] = dirname
        arms.append(data)
    return arms


def arm_by_value(arms: list[dict], value: float | None) -> dict | None:
    for a in arms:
        if a.get("penalty_value") == value:
            return a
    return None


def delta_line(label: str, a: dict, b: dict, keys: list[tuple[str, str, str]]) -> None:
    """Print comparison rows: (section_key, field, display_name)."""
    print(f"  {label}:")
    for sec, field, name in keys:
        va = a.get(sec, {})
        vb = b.get(sec, {})
        if isinstance(va, dict) and field in va:
            fa, fb = va[field], vb.get(field)
        elif sec == "goals":
            fa, fb = a.get(field), b.get(field)
        else:
            fa = a.get(sec, {}).get(field) if isinstance(a.get(sec), dict) else None
            fb = b.get(sec, {}).get(field) if isinstance(b.get(sec), dict) else None
        if fa is None or fb is None:
            continue
        if isinstance(fa, (int, float)) and isinstance(fb, (int, float)):
            d = fa - fb
            sign = "+" if d > 0 else ""
            print(f"    {name}: {fb} → {fa} ({sign}{d})")


def compare_pair(left: dict, right: dict, title: str) -> dict[str, Any]:
    """Summarize left vs right for decision matrix."""
    l_pt, r_pt = left["pre_trap"], right["pre_trap"]
    l_pr, r_pr = left["progression"], right["progression"]
    l_ps, r_ps = left["possession"], right["possession"]
    l_pen, r_pen = left["penalty"], right["penalty"]

    trap_d = l_pt["trap_confirmed"] - r_pt["trap_confirmed"]
    lost1_d = l_pt["lost"][1] - r_pt["lost"][1]
    pass9_d = l_pt["pass9_wing_audit"] - r_pt["pass9_wing_audit"]
    ft_d = l_pr["final_third_kickable"] - r_pr["final_third_kickable"]
    poss_d = l_ps["possessions"] - r_ps["possessions"]
    wing_d = l_pr["p9_wing_35_60"] - r_pr["p9_wing_35_60"]

    sl_l = sweep.switched_lost_rate(left, 1)
    sl_r = sweep.switched_lost_rate(right, 1)

    return {
        "title": title,
        "trap_delta": trap_d,
        "lost1_delta": lost1_d,
        "pass9_delta": pass9_d,
        "final_third_delta": ft_d,
        "possessions_delta": poss_d,
        "wing3560_delta": wing_d,
        "switched_left": l_pen["switched"],
        "switched_right": r_pen["switched"],
        "sw_lost1_left": sl_l,
        "sw_lost1_right": sl_r,
    }


def print_comparison_section(arms: list[dict]) -> None:
    baseline = arm_by_value(arms, None)
    p10 = arm_by_value(arms, 10.0)
    p15 = arm_by_value(arms, 15.0)
    if not baseline:
        print("  (baseline missing)")
        return

    print("\nJ. Comparação direta")

    pairs = []
    if p10:
        pairs.append(compare_pair(p10, baseline, "penalty=10 vs baseline"))
    if p15:
        pairs.append(compare_pair(p15, baseline, "penalty=15 vs baseline"))
    if p10 and p15:
        pairs.append(compare_pair(p10, p15, "penalty=10 vs penalty=15"))

    metric_keys = [
        ("pre_trap", "trap_confirmed", "trap_confirmed"),
        ("pre_trap", "pass9_wing_audit", "pass9_audit"),
        ("progression", "final_third_kickable", "p9_final_third"),
        ("progression", "p9_wing_35_60", "p9_wing_35_60"),
        ("possession", "possessions", "possessions"),
    ]

    for left, right, title in [
        (p10, baseline, "baseline → penalty=10"),
        (p15, baseline, "baseline → penalty=15"),
        (p10, p15, "penalty=15 → penalty=10"),
    ]:
        if left and right:
            delta_line(title, left, right, metric_keys)

    print("\n  Resumo numérico:")
    for c in pairs:
        sl_l = sweep.pct(c["sw_lost1_left"], 1.0) if c["sw_lost1_left"] is not None else "n/a"
        sl_r = sweep.pct(c["sw_lost1_right"], 1.0) if c["sw_lost1_right"] is not None else "n/a"
        print(
            f"    {c['title']:28s} trapΔ={c['trap_delta']:+d} lost1Δ={c['lost1_delta']:+d} "
            f"pass9Δ={c['pass9_delta']:+d} ftΔ={c['final_third_delta']:+d} "
            f"possΔ={c['possessions_delta']:+d} sw={c['switched_left']}/{c['switched_right']} "
            f"sw_lost1={sl_l}/{sl_r}"
        )


def recommend(arms: list[dict]) -> None:
    baseline = arm_by_value(arms, None)
    p10 = arm_by_value(arms, 10.0)
    p15 = arm_by_value(arms, 15.0)
    print("\nK. Recomendação")

    if not baseline or not p10 or not p15:
        print("  - dados incompletos; manter disabled.")
        return

    c10 = compare_pair(p10, baseline, "")
    c15 = compare_pair(p15, baseline, "")
    c10v15 = compare_pair(p10, p15, "")

    b_pt = baseline["pre_trap"]
    b_pr = baseline["progression"]
    b_ps = baseline["possession"]

    # Score each penalty arm vs baseline
    def arm_score(c: dict, arm: dict) -> float:
        s = 0.0
        if c["trap_delta"] < 0:
            s += abs(c["trap_delta"]) * 4.0
        if c["lost1_delta"] < 0:
            s += abs(c["lost1_delta"]) * 3.0
        if c["trap_delta"] > 0:
            s -= c["trap_delta"] * 5.0
        if c["lost1_delta"] > 0:
            s -= c["lost1_delta"] * 3.0
        if c["final_third_delta"] < 0 and b_pr["final_third_kickable"] > 0:
            s -= 10.0
        elif c["final_third_delta"] >= 0:
            s += 2.0
        if c["possessions_delta"] < -0.15 * max(1, b_ps["possessions"]):
            s -= 6.0
        sl = sweep.switched_lost_rate(arm, 1)
        if sl is not None and arm["penalty"]["switched"] >= 5:
            b_rate = b_pt["lost_rates"].get(1, 0.0)
            if sl < b_rate:
                s += (b_rate - sl) * 15.0
        if arm["penalty"]["switched"] < 5:
            s -= 3.0  # too few switches to trust
        return s

    s10 = arm_score(c10, p10)
    s15 = arm_score(c15, p15)

    both_worse_progression = (
        c10["final_third_delta"] < 0 and c15["final_third_delta"] < 0
        and c10["possessions_delta"] < 0 and c15["possessions_delta"] < 0
    )
    both_trap_worse = c10["trap_delta"] > 0 and c15["trap_delta"] > 0

    if both_worse_progression or both_trap_worse:
        print("  - manter disabled: ambos pioram trap ou progressão vs baseline neste lote.")
        if both_trap_worse:
            print("    trap subiu em penalty=10 e penalty=15.")
        if both_worse_progression:
            print("    final_third/posses caíram em ambos.")
        print("  - considerar estreitar gates ou abandonar linha.")
        return

    print(f"  Scores vs baseline: penalty=10={s10:.1f}  penalty=15={s15:.1f}")

    # Decision logic per user criteria
    p10_ok = (
        c10["trap_delta"] <= 0
        and c10["final_third_delta"] >= 0
        and c10["possessions_delta"] >= -0.15 * max(1, b_ps["possessions"])
    )
    p15_ok = (
        c15["trap_delta"] <= 0
        and c15["final_third_delta"] >= -0.3 * max(1, b_pr["final_third_kickable"])
        and c15["possessions_delta"] >= -0.25 * max(1, b_ps["possessions"])
    )

    p10_lost_ok = c10["lost1_delta"] <= 0
    p15_lost_better = c15["lost1_delta"] < c10["lost1_delta"]

    if p10_ok and (p10_lost_ok or s10 >= s15):
        print("  - candidato preferido: penalty=10")
        print(f"    trapΔ={c10['trap_delta']:+d} lost1Δ={c10['lost1_delta']:+d} "
              f"final_thirdΔ={c10['final_third_delta']:+d} possΔ={c10['possessions_delta']:+d} "
              f"switches={p10['penalty']['switched']}")
        print("  - manter disabled globalmente; confirmar em mais um lote antes de enable.")
    elif p15_ok and p15_lost_better and not p10_lost_ok:
        print("  - candidato preferido: penalty=15")
        print(f"    trapΔ={c15['trap_delta']:+d} lost1Δ={c15['lost1_delta']:+d} "
              f"final_thirdΔ={c15['final_third_delta']:+d} possΔ={c15['possessions_delta']:+d} "
              f"switches={p15['penalty']['switched']}")
        sl15 = sweep.switched_lost_rate(p15, 1)
        if sl15 is not None:
            print(f"    switched lost+1={sweep.pct(sl15, 1.0)}")
        print("  - manter disabled globalmente; confirmar volume ofensivo em lote extra.")
    elif s10 > s15 and s10 > 0:
        print("  - leve preferência penalty=10 no score composto; manter disabled.")
    elif s15 > s10 and s15 > 0:
        print("  - leve preferência penalty=15 no score composto; manter disabled.")
    else:
        print("  - manter disabled; sinal inconclusivo entre 10 e 15.")
        print("  - estreitar gates (corridor_blocked) antes de novo teste.")

    if c10v15["switched_left"] < c10v15["switched_right"]:
        print(f"  - penalty=10 gera menos switches ({p10['penalty']['switched']} vs {p15['penalty']['switched']}).")
    recycle = (
        p10["penalty"]["switched_categories"].get("recycle", 0)
        + p15["penalty"]["switched_categories"].get("recycle", 0)
    )
    if recycle:
        print(f"  - recycle apareceu ({recycle}×): monitorar antes de enable.")

    print("  - UsePassTo9TrapRiskPenalty=false (restaurado em JSON).")


def print_report(arms: list[dict[str, Any]]) -> None:
    print("=== PassTo9TrapRiskPenalty Validation (10 vs 15) ===\n")
    sweep.print_sections_a_through_i(arms)
    print_comparison_section(arms)
    recommend(arms)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    arms = load_arms(args.root)
    if not arms:
        print("No arms found.", file=sys.stderr)
        sys.exit(1)
    print_report(arms)


if __name__ == "__main__":
    main()
