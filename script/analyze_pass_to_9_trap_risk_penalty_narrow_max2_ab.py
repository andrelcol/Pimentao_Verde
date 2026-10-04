#!/usr/bin/env python3
"""Narrow u11 PassTo9TrapRiskPenalty A/B with MaxPerPossession=2 vs narrow max_per=1 reference."""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from collections import Counter, defaultdict

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pass_to_9_narrow_failure_modes as failure  # noqa: E402
import analyze_pass_to_9_trap_risk_penalty_ab as ab  # noqa: E402
import analyze_pass_to_9_trap_risk_penalty_narrow_ab as narrow_ab  # noqa: E402
import analyze_pass_to_9_penalty_progression_impact as impact  # noqa: E402

H = (1, 3, 5, 10, 20)
DEFAULT_NARROW_MAX1 = (
    "/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_narrow_ab_20260529_205902"
)
SWITCH_CATS = (
    "pass_5_8",
    "pass_10_11",
    "forward_non9",
    "recycle",
    "central_half",
    "switch",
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


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def analyze_arm(label: str, root: str) -> dict:
    return narrow_ab.analyze_arm(label, root)


def penalty_keys(root: str) -> set[tuple[str, int, int]]:
    keys: set[tuple[str, int, int]] = set()
    for md in ab.list_valid_matches(root):
        match = os.path.basename(md)
        rows = []
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") == "pass_to_9_trap_risk_penalty":
                    r["_match"] = match
                    rows.append(r)
        for p in ab.dedupe_penalty_events(rows):
            if p.get("action_changed") or p.get("skip_reason") == "switched":
                keys.add((match, int(p.get("cycle", 0)), int(p.get("passer_unum", 0))))
    return keys


def max_per_second_attempt_keys(root: str) -> list[tuple[str, int, int]]:
    """Cycles where max_per skip is 2nd+ application in same possession (u11)."""
    out: list[tuple[str, int, int]] = []
    for md in ab.list_valid_matches(root):
        match = os.path.basename(md)
        windows = failure.load_possession_windows(md)
        pens = []
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") == "pass_to_9_trap_risk_penalty":
                    r["_match"] = match
                    pens.append(r)
        pens = ab.dedupe_penalty_events(pens)
        seen: dict[tuple[str, int, int], int] = defaultdict(int)
        for p in sorted(pens, key=lambda x: (x.get("passer_unum", 0), x.get("cycle", 0))):
            if int(p.get("passer_unum", 0)) != 11:
                continue
            cyc = int(p.get("cycle", 0))
            pos_i = failure.possession_index(windows, cyc)
            key = (match, 11, pos_i)
            seen[key] += 1
            if p.get("skip_reason") == "max_per_possession" and seen[key] >= 2:
                out.append((match, cyc, 11))
    return out


def compare_max_per_arms(
    narrow_max1_exp: dict,
    max2_exp: dict,
    max2_root: str,
) -> dict:
    ref_root = narrow_max1_exp["root"]
    m2_root = max2_exp["root"]
    ref_keys = penalty_keys(ref_root)
    m2_keys = penalty_keys(m2_root)
    added = m2_keys - ref_keys
    removed = ref_keys - m2_keys

    added_rows = []
    for md in ab.list_valid_matches(m2_root):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != "pass_to_9_trap_risk_penalty":
                    continue
                key = (match, int(r.get("cycle", 0)), int(r.get("passer_unum", 0)))
                if key not in added:
                    continue
                if not (r.get("action_changed") or r.get("skip_reason") == "switched"):
                    continue
                r["_match"] = match
                r["_match_dir"] = md
                added_rows.append(failure.switched_row_from_pen(r, md))

    ref_max2 = max_per_second_attempt_keys(ref_root)
    m2_max2 = max_per_second_attempt_keys(m2_root)

    return {
        "ref_switches": len(ref_keys),
        "m2_switches": len(m2_keys),
        "added_switches": len(added),
        "removed_switches": len(removed),
        "added_rows": added_rows,
        "ref_max_per_skips_2nd": len(ref_max2),
        "m2_max_per_skips_2nd": len(m2_max2),
        "ref_max_per_skip_total": narrow_max1_exp["skip_all"].get("max_per_possession", 0),
        "m2_max_per_skip_total": max2_exp["skip_all"].get("max_per_possession", 0),
    }


def print_report(
    baseline: dict,
    experiment: dict,
    narrow_ref: dict | None,
    cmp: dict | None,
) -> None:
    print("=== PassTo9TrapRiskPenalty Narrow MaxPerPossession=2 A/B ===\n")

    print("A. Build result")
    print("  sample_player built before run (see runner log)")

    print("\nB. Baseline vs experiment folders")
    print(f"  baseline:   {baseline['root']} valid={baseline['valid_matches']}")
    print(f"  experiment: {experiment['root']} valid={experiment['valid_matches']}")
    if narrow_ref:
        print(f"  narrow_max1 ref: {narrow_ref['root']} valid={narrow_ref['valid_matches']}")

    print("\nC. Runtime flag audit")
    rs = experiment["runtime"].get("sample", {})
    print(f"  experiment: {rs}")
    max_per = rs.get("PassTo9TrapRiskPenaltyMaxPerPossession")
    print(
        f"  expect: UsePassTo9TrapRiskPenalty=true, Value=15, PasserUnum=11, "
        f"RequirePasserUnum=true, MinTrapRiskScore=3, MaxPerPossession=2 "
        f"(got MaxPerPossession={max_per})"
    )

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
    if narrow_ref:
        print(
            f"  narrow_max1: switched={narrow_ref['penalty']['switched']} "
            f"max_per_skips={narrow_ref['skip_all'].get('max_per_possession', 0)}"
        )

    print("\nF. Skip reasons")
    for arm in (baseline, experiment):
        print(f"  {arm['label']}: {arm['skip_all']}")
    exp_skip = experiment["skip_all"]
    for k in (
        "max_per_possession",
        "no_safe_alternative",
        "penalty_insufficient_to_switch",
        "passer_not_allowed",
        "trap_risk_too_low",
        "trap_risk_low",
    ):
        print(f"    {k}: {exp_skip.get(k, 0)}")

    print("\nG. max_per_possession=1 (narrow ref) vs max_per=2 (this experiment)")
    if cmp and narrow_ref:
        print(
            f"  max_per skips: narrow_max1={cmp['ref_max_per_skip_total']} "
            f"-> max2={cmp['m2_max_per_skip_total']}"
        )
        print(
            f"  switches: narrow_max1={cmp['ref_switches']} -> max2={cmp['m2_switches']} "
            f"(+{cmp['added_switches']} -{cmp['removed_switches']})"
        )
        print(
            f"  2nd+ max_per skips in posse (u11): narrow={cmp['ref_max_per_skips_2nd']} "
            f"max2={cmp['m2_max_per_skips_2nd']}"
        )
        added = cmp["added_rows"]
        if added:
            lost = sum(1 for r in added if r.get("lost+1"))
            print(
                f"  switches adicionais vs narrow_max1: n={len(added)} lost+1={lost} "
                f"({pct(lost, len(added))})"
            )
            for i, r in enumerate(
                sorted(added, key=lambda x: -float(x.get("quality", 0)))[:10], 1
            ):
                print(
                    f"    {i}. c={r['cycle']} lost+1={r['lost+1']} "
                    f"gap={r.get('score_gap_before')}"
                )
        else:
            print("  switches adicionais vs narrow_max1: n=0")
    else:
        print("  (no narrow_max1 reference — pass --narrow-max1-reference)")

    print("\nH. Categorias das trocas")
    for arm in (baseline, experiment):
        cats = arm["penalty"]["switched_categories"]
        print(f"  {arm['label']}: {cats}")
        lat = sum(cats.get(c, 0) for c in ("pass_5_8", "pass_10_11"))
        print(f"    lateral (pass_5_8+pass_10_11): {lat}/{arm['penalty']['switched']} ({pct(lat, arm['penalty']['switched'])})")

    print("\nI. pass_to_9 wing audit")
    for arm in (baseline, experiment):
        pt = arm["pre_trap"]
        print(
            f"  {arm['label']:12s} total={pt['pass9_wing_audit']:3d} trap={pt['trap_confirmed']:3d} "
            f"lost+1={pt['lost'][1]:3d} lost+3={pt['lost'][3]:3d} "
            f"lost+5={pt['lost'][5]:3d} lost+10={pt['lost'][10]:3d}"
        )
    if narrow_ref:
        npt = narrow_ref["pre_trap"]
        print(
            f"  narrow_max1:  total={npt['pass9_wing_audit']:3d} trap={npt['trap_confirmed']:3d} "
            f"lost+1={npt['lost'][1]:3d}"
        )

    print("\nJ. Follow-up das trocas (experiment)")
    for h in (1, 3, 5, 10):
        fu = experiment["sw_fu"].get(h, {})
        n = fu.get("n", 0)
        if not n:
            continue
        print(
            f"  +{h}: lost={fu.get('lost', 0)}/{n} ({pct(fu.get('lost', 0), n)}) "
            f"dist↑={fu.get('dist', 0)} ft+10={fu.get('ft10', 0)} "
            f"p9_kick+10={fu.get('p9k', 0)} trap+5={experiment['sw_fu'].get(5, {}).get('trap', 0) if h == 1 else ''}"
        )
    fu5 = experiment["sw_fu"].get(5, {})
    if fu5.get("n"):
        print(f"  trap+5 on switches: {fu5.get('trap', 0)}/{fu5['n']}")

    print("\nK. Progressão (p9 shoot)")
    b_pr, e_pr = baseline["progression"], experiment["progression"]
    for arm in (baseline, experiment):
        pr = arm["progression"]
        print(
            f"  {arm['label']:12s} wing35-60={pr['p9_wing_35_60']:4d} wing17-35={pr['p9_wing_17_35']:3d} "
            f"final_third={pr['final_third_kickable']:4d} inside30={pr['inside30']:3d} "
            f"t25={pr['targets25']:3d} courses={pr['courses_pushed']:3d} "
            f"do_shoot={pr.get('do_shoot_success', 0)}"
        )
    ft_ratio = e_pr["final_third_kickable"] / max(1, b_pr["final_third_kickable"])
    print(f"  final_third ratio exp/base: {ft_ratio:.1%} (threshold >= 70%)")

    print("\nL. Possession")
    for arm in (baseline, experiment):
        ps = arm["possession"]
        avg = ps["avg_net_x"]
        avg_s = f"{avg:.3f}" if avg is not None else "n/a"
        print(
            f"  {arm['label']:12s} poss={ps['possessions']:3d} avg_net_x={avg_s} "
            f"stagnant={ps['stagnant']:3d} ended_loss={ps['ended_with_loss']:3d}"
        )

    print("\nM. Goals / cards / sendoffs")
    for arm in (baseline, experiment):
        print(
            f"  {arm['label']:12s} GF/GA={arm['goals_for']}/{arm['goals_against']} "
            f"yellow={arm['yellow_cards']} red={arm['red_cards']} sendoff={arm.get('sendoffs', 0)}"
        )

    b_pt, e_pt = baseline["pre_trap"], experiment["pre_trap"]
    sw = experiment["penalty"]["switched"]
    lat = sum(
        experiment["penalty"]["switched_categories"].get(c, 0)
        for c in ("pass_5_8", "pass_10_11")
    )
    added_bad = 0
    added_n = 0
    if cmp:
        added_n = len(cmp["added_rows"])
        added_bad = sum(1 for r in cmp["added_rows"] if r.get("lost+1"))

    print("\nN. Diagnóstico")
    trap_ok = e_pt["trap_confirmed"] <= b_pt["trap_confirmed"]
    lost_ok = e_pt["lost"][1] <= b_pt["lost"][1]
    ft_ok = ft_ratio >= 0.70
    max_per_down = False
    if cmp:
        max_per_down = cmp["m2_max_per_skip_total"] < cmp["ref_max_per_skip_total"]
    print(f"  MaxPerPossession=2 reduz lost+1? {lost_ok} ({b_pt['lost'][1]} -> {e_pt['lost'][1]})")
    print(f"  mantém final_third >= 70% baseline? {ft_ok} ({ft_ratio:.1%})")
    print(f"  max_per skips caem? {max_per_down} ({cmp['ref_max_per_skip_total'] if cmp else '?'} -> {cmp['m2_max_per_skip_total'] if cmp else '?'})")
    print(f"  switches adicionais ruins? {added_bad}/{added_n} lost+1" if added_n else "  switches adicionais: n=0")
    print(f"  penalty_insufficient ainda? {experiment['skip_all'].get('penalty_insufficient_to_switch', 0)}")
    print(f"  no_safe_alternative ainda? {experiment['skip_all'].get('no_safe_alternative', 0)}")
    print(f"  trap não piora? {trap_ok} ({b_pt['trap_confirmed']} -> {e_pt['trap_confirmed']})")
    print(f"  lateral switches: {lat}/{sw} ({pct(lat, sw)})")

    success = lost_ok and trap_ok and ft_ok
    if cmp and added_n:
        success = success and added_bad <= max(1, added_n // 2)

    print("\nO. Recomendação")
    if success:
        print("  - critérios preliminares ok; manter disabled até 2º lote confirmar.")
        print("  - manter max_per=2 para próximo teste (penalty adaptativo depois).")
    elif ft_ok and trap_ok and not lost_ok:
        print("  - final_third/trap ok mas lost+1 ainda alto; manter disabled.")
        print("  - manter max_per=2; testar penalty adaptativo u11 depois (não agora).")
    elif not ft_ok:
        print("  - final_third caiu demais; manter disabled; revisar switches laterais.")
    else:
        print("  - manter disabled; considerar pausar penalty e focar suporte/circulação.")
    if experiment["skip_all"].get("no_safe_alternative", 0) >= 8:
        print("  - no_safe_alternative continua alto → suporte/circulação, não mais penalty.")
    print("  - UsePassTo9TrapRiskPenalty=false (JSON default).")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--narrow-max1-reference", default=DEFAULT_NARROW_MAX1)
    args = ap.parse_args()

    baseline = analyze_arm("baseline", os.path.join(args.root, "baseline"))
    experiment = analyze_arm("experiment", os.path.join(args.root, "experiment"))

    narrow_ref = None
    cmp = None
    ref_path = args.narrow_max1_reference
    if ref_path and os.path.isdir(os.path.join(ref_path, "experiment")):
        narrow_ref = analyze_arm("narrow_max1", os.path.join(ref_path, "experiment"))
        cmp = compare_max_per_arms(narrow_ref, experiment, args.root)

    print_report(baseline, experiment, narrow_ref, cmp)


if __name__ == "__main__":
    main()
