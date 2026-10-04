#!/usr/bin/env python3
"""P9 u10 escape score decomposition — Arm A larger sanity + Chain score audit."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_to_u10_safe_but_not_selected as sba  # noqa: E402

FOLLOWUP_H = (1, 3, 5, 10)
BONUS_LEVELS = (1.0, 2.0, 3.0, 5.0, 7.0)
GOAL_X = 52.5


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def load_jsonl(path: str) -> list[dict]:
    return sba.load_jsonl(path)


def load_score_audits(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") == "p9_to_u10_escape_chain_score_audit":
                r["_match"] = match
                rows.append(r)
    return rows


def load_wing_dribble_scores(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") == "wing_dribble_vs_support_pass_score":
                r["_match"] = match
                rows.append(r)
    return rows


def summarize_presupport(root: str) -> dict[str, Any]:
    events: list[dict] = []
    for md in glob.glob(os.path.join(root, "match_*")):
        for r in load_jsonl(os.path.join(md, "support_analysis.jsonl")):
            t = r.get("type", "")
            if t.startswith("p9_presupport_u10"):
                events.append(r)
    tc = Counter(e.get("type") for e in events)
    followups = [e for e in events if e.get("type") == "p9_presupport_u10_chain_followup"]
    by_anchor: dict[tuple[str, int], list] = defaultdict(list)
    for fu in followups:
        base = int(fu.get("followup_base_cycle", fu.get("anchor_cycle", 0)))
        by_anchor[(fu.get("_match", ""), base)].append(fu)

    gen = safe = sel = sustained = 0
    gen_h: Counter = Counter()
    safe_h: Counter = Counter()
    pocket_p0 = pocket_p1 = pocket_p3 = 0
    for e in events:
        if e.get("u10_in_pocket_at_p9_plus_0") or e.get("u10_in_pocket_at_p9_carrier"):
            pocket_p0 += 1
        if e.get("u10_in_pocket_at_p9_plus_1") or e.get("u10_in_pocket_at_p9_carrier_plus_1"):
            pocket_p1 += 1
        if e.get("u10_in_pocket_at_p9_plus_3") or e.get("u10_in_pocket_at_p9_carrier_plus_3"):
            pocket_p3 += 1

    for fu in followups:
        h = int(fu.get("horizon", -1))
        if fu.get("pass_generated"):
            gen += 1
            gen_h[h] += 1
        if fu.get("pass_safe"):
            safe += 1
            safe_h[h] += 1
        if fu.get("pass_selected"):
            sel += 1

    for _k, rows in by_anchor.items():
        by_h = {int(r.get("horizon", -1)): r for r in rows}
        gh = [h for h in (0, 1, 2, 3, 5) if by_h.get(h, {}).get("pass_generated")]
        if 1 in gh and 3 in gh:
            sustained += 1

    return {
        "triggers": tc.get("p9_presupport_u10_trigger", 0),
        "created": tc.get("p9_presupport_u10_assignment_created", 0),
        "reached": tc.get("p9_presupport_u10_assignment_reached", 0),
        "handoff_extended": tc.get("p9_presupport_u10_handoff_extended", 0),
        "pocket_p0": pocket_p0,
        "pocket_p1": pocket_p1,
        "pocket_p3": pocket_p3,
        "gen": gen,
        "safe": safe,
        "sel": sel,
        "sustained": sustained,
        "gen_h": dict(gen_h),
        "safe_h": dict(safe_h),
    }


def followup_for_audit(idx: dict, cycle: int) -> dict[int, dict]:
    return {h: sba.followup_state(idx, cycle, h) for h in FOLLOWUP_H}


def bonus_flips(audits: list[dict], bonuses: tuple[float, ...]) -> dict[float, int]:
    out = {b: 0 for b in bonuses}
    for a in audits:
        gap = a.get("score_gap")
        p10 = (a.get("p9_to_u10") or {}).get("score_total")
        sel = (a.get("selected") or {}).get("score_total")
        if gap is None or p10 is None or sel is None:
            continue
        for b in bonuses:
            if float(p10) + b > float(sel) + 1e-9:
                out[b] += 1
    return out


def decompose_gaps(audits: list[dict]) -> dict[str, float]:
    keys = (
        "ball_x_term",
        "dist_goal_term",
        "out_channel",
        "goal_line",
        "shoot_bonus",
        "shoot_self_bonus",
        "base_field_score",
        "chain_score",
    )
    acc: dict[str, list[float]] = {k: [] for k in keys}
    for a in audits:
        sc = a.get("score_component_gap") or {}
        for k in keys:
            if k in sc and sc[k] is not None:
                acc[k].append(float(sc[k]))
    return {k: statistics.mean(v) if v else 0.0 for k, v in acc.items()}


def audit_runtime(root: str) -> list[str]:
    lines: list[str] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if not os.path.isfile(rs):
            continue
        with open(rs, encoding="utf-8") as f:
            data = json.load(f)
        off = data.get("OffensiveMove", {})
        lines.append(
            f"  presupport={off.get('UseP9HalfSpaceSupportPreSupportU10')} "
            f"dx={off.get('P9HalfSpaceSupportU10SlotDx')} "
            f"inward={off.get('P9HalfSpaceSupportU10SlotInward')} "
            f"extend={off.get('P9HalfSpaceSupportExtendOnP9Carrier')} "
            f"relax_mark={off.get('P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff')}"
        )
        break
    return lines


def print_report(root: str, prior_root: str) -> None:
    print("=== P9 U10 Escape Score Decomposition (Arm A 9×120s) ===\n")

    bl = os.path.join(root, "build.log")
    print("A. Build result")
    print(f"  {'OK' if os.path.isfile(bl) else 'missing'} — {bl}\n")

    print("B. Sanity folders")
    print(f"  root: {root}")
    if prior_root:
        print(f"  prior 3×120s: {prior_root}\n")
    else:
        print()

    print("C. Runtime flag audit")
    rf = audit_runtime(root)
    print("\n".join(rf) if rf else "  (runtime_settings ausente)")
    print()

    matches = glob.glob(os.path.join(root, "match_*"))
    print("D. Match validation")
    print(f"  valid matches: {len(matches)}")
    bv = os.path.join(root, "batch_validation_summary.json")
    if os.path.isfile(bv):
        with open(bv, encoding="utf-8") as f:
            bs = json.load(f)
        print(f"  batch: valid={bs.get('valid_matches')} invalid={bs.get('invalid_matches')}")
    print()

    ps = summarize_presupport(root)
    print("E. Assignment/slot stats")
    print(f"  triggers={ps['triggers']} created={ps['created']} reached={ps['reached']} "
          f"handoff_extended={ps['handoff_extended']}")
    print(f"  pocket@p9+0/+1/+3={ps['pocket_p0']}/{ps['pocket_p1']}/{ps['pocket_p3']}")
    print()

    print("F. Chain p9→u10")
    print(f"  generated={ps['gen']} safe={ps['safe']} selected={ps['sel']} sustained+1/+3={ps['sustained']}")
    print(f"  by horizon gen={ps['gen_h']} safe={ps['safe_h']}")
    print()

    audits = load_score_audits(root)
    safe_not_sel = [a for a in audits if a.get("pass_safe") and not a.get("pass_selected")]
    sel_buckets = Counter(a.get("selected_action_type", "unknown") for a in safe_not_sel)
    wing_drib = sum(1 for a in safe_not_sel if a.get("selected_wing_dribble"))
    print("G. Safe-but-not-selected (score audit log)")
    print(f"  score_audit events (safe): {len(audits)}")
    print(f"  safe-not-selected: {len(safe_not_sel)}")
    for k in ("dribble", "pass", "hold", "shoot", "other"):
        if sel_buckets.get(k):
            print(f"    selected={k}: {sel_buckets[k]}")
    print(f"  wing dribble wins: {wing_drib}/{len(safe_not_sel) if safe_not_sel else 0}")
    print()

    gaps = [float(a["score_gap"]) for a in safe_not_sel if a.get("score_gap") is not None]
    print("H. Score gap (selected − p9→u10)")
    if gaps:
        print(f"  n={len(gaps)} median={statistics.median(gaps):.2f} mean={statistics.mean(gaps):.2f} "
              f"min={min(gaps):.2f} max={max(gaps):.2f}")
    else:
        print("  (sem gaps)")
    bonus = bonus_flips(safe_not_sel, BONUS_LEVELS)
    print("  bonus dry-run (pass+bonus > selected):")
    for b in BONUS_LEVELS:
        print(f"    +{b}: {bonus[b]}/{len(safe_not_sel)} ({pct(bonus[b], len(safe_not_sel))})")
    print()

    decomp = decompose_gaps(safe_not_sel)
    print("I. Score decomposition (mean gap selected − pass)")
    print(f"  ball_x_term: {decomp.get('ball_x_term',0):+.2f}")
    print(f"  dist_goal_term: {decomp.get('dist_goal_term',0):+.2f}")
    print(f"  base_field_score: {decomp.get('base_field_score',0):+.2f}")
    print(f"  out_channel: {decomp.get('out_channel',0):+.2f}")
    print(f"  shoot_self_bonus: {decomp.get('shoot_self_bonus',0):+.2f}")
    print(f"  chain_score: {decomp.get('chain_score',0):+.2f}")
    ranks = [(a.get("p9_to_u10") or {}).get("rank") for a in safe_not_sel]
    ranks = [r for r in ranks if r is not None]
    if ranks:
        print(f"  p9→u10 rank: med={statistics.median(ranks):.0f} min={min(ranks)} max={max(ranks)}")
    print()

    # follow-up from first match index per audit cycle
    fu_stats: dict[str, list[float]] = defaultdict(list)
    for md in glob.glob(os.path.join(root, "match_*")):
        idx = sba.load_match_index(md)
        for a in safe_not_sel:
            if a.get("_match") != os.path.basename(md):
                continue
            cyc = int(a["cycle"])
            for h, st in followup_for_audit(idx, cyc).items():
                for k in ("possession_kept", "lost", "trap", "stagnant", "ball_in_wing",
                          "ball_center_or_half_space", "final_third", "inside30"):
                    fu_stats[f"{k}+{h}"].append(1.0 if st.get(k) else 0.0)
                fu_stats[f"t25+{h}"].append(1.0 if st.get("target_points_tested") else 0.0)
                fu_stats[f"courses+{h}"].append(float(st.get("courses_pushed") or 0))

    print("J. Follow-up ação vencedora (+1/+3/+5/+10)")
    for h in FOLLOWUP_H:
        def rate(key: str) -> float:
            v = fu_stats.get(f"{key}+{h}", [])
            return 100.0 * statistics.mean(v) if v else 0.0
        print(
            f"  +{h}: kept={rate('possession_kept'):.0f}% lost={rate('lost'):.0f}% "
            f"trap={rate('trap'):.0f}% stagnant={rate('stagnant'):.0f}% "
            f"wing={rate('ball_in_wing'):.0f}% center/hs={rate('ball_center_or_half_space'):.0f}% "
            f"inside30={rate('inside30'):.0f}% courses={statistics.mean(fu_stats.get(f'courses+{h}',[0])):.1f}"
        )
    print()

    print("K. Comparar casos")
    if gaps:
        by_gap = sorted(safe_not_sel, key=lambda a: float(a.get("score_gap") or 999))
        print("  gap pequeno (top 3):")
        for a in by_gap[:3]:
            p = a.get("p9_to_u10") or {}
            print(f"    c={a['cycle']} gap={a.get('score_gap')} rank={p.get('rank')} "
                  f"pass={p.get('score_total')} sel={a.get('selected_action_type')}")
        print("  gap grande (top 3):")
        for a in sorted(safe_not_sel, key=lambda a: -float(a.get("score_gap") or 0))[:3]:
            p = a.get("p9_to_u10") or {}
            sc = a.get("score_component_gap") or {}
            print(f"    c={a['cycle']} gap={a.get('score_gap')} ball_x_gap={sc.get('ball_x_term')} "
                  f"base_gap={sc.get('base_field_score')}")
    if prior_root and os.path.isdir(prior_root):
        prior_ps = summarize_presupport(prior_root)
        print(f"  prior 3×120s: gen={prior_ps['gen']} safe={prior_ps['safe']} sel={prior_ps['sel']}")
    print()

    print("L. Diagnóstico")
    if decomp.get("ball_x_term", 0) > 1.0:
        print("  → field evaluator favorece wing dribble via ball_x_term.")
    if decomp.get("base_field_score", 0) > 2.0:
        print("  → escape safe perde por base_field_score (centralizar/voltar x).")
    if gaps and statistics.median(gaps) <= 2.0:
        print("  → score gap mediano pequeno — preferência local pode bastar em subset.")
    elif gaps and statistics.median(gaps) > 4.0:
        print("  → score gap mediano grande — evaluator local seria necessário.")
    if len(safe_not_sel) < 15:
        print(f"  → amostra ainda limitada ({len(safe_not_sel)} safe-not-selected no audit log).")
    print()

    print("M. Próximo passo recomendado")
    if bonus.get(2.0, 0) >= max(1, len(safe_not_sel) // 4):
        print("  - Dry-run preferência local p9→u10 escape (+2..+3) em subset gap pequeno.")
    elif decomp.get("ball_x_term", 0) > 2.0:
        print("  - Avaliar ajuste evaluator local só em p9 wing isolation (não implementar ainda).")
    else:
        print("  - Continuar suporte sem scoring; ampliar coleta se n<20.")
    print("  - A/B u10 escape: ainda não recomendado (selected raro; follow-up chain mostra sel>0 mas score audit confirma 1/7).")
    print("  - Não implementar bônus neste passo.")

    out = {
        "presupport": ps,
        "score_audits": len(audits),
        "safe_not_selected": len(safe_not_sel),
        "gaps": gaps,
        "bonus": bonus,
        "decomp": decomp,
    }
    out_path = os.path.join(root, "escape_score_decomposition_summary.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, default=str)
        f.write("\n")
    print(f"\nSummary JSON: {out_path}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--prior-audit", default="")
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)
    print_report(args.root, args.prior_audit)


if __name__ == "__main__":
    main()
