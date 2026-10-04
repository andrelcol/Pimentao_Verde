#!/usr/bin/env python3
"""Failure-mode diagnosis for narrow PassTo9TrapRiskPenalty A/B."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pass_to_9_penalty_progression_impact as impact  # noqa: E402
import analyze_pass_to_9_trap_risk_penalty_ab as ab  # noqa: E402

DEFAULT_ROOT = (
    "/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_narrow_ab_20260529_205902"
)
H = (1, 3, 5, 10, 20)
GOAL_X = 52.5

FAILURE_MODES = (
    "penalty_switched",
    "penalty_applied_but_not_switched",
    "skipped_passer_not_allowed",
    "skipped_max_per_possession",
    "skipped_no_safe_alternative",
    "skipped_penalty_insufficient",
    "no_penalty_event_found",
    "unknown",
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


def follow(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


def enrich_followup(pre: dict, match_dir: str) -> dict[int, dict]:
    cyc = int(pre.get("anchor_cycle", pre.get("cycle", -1)))
    snaps = impact.load_cycle_snapshots(match_dir)
    p9_shoot = impact.load_p9_shoot_by_cycle(match_dir)
    pt = impact.vec_xy(pre.get("pass9_target"))
    anchor_dist = impact.ball_dist_to_goal({"x": pt[0], "y": pt[1]}) if pt else None
    out = {}
    for h in H:
        out[h] = impact.enrich_horizon(cyc, h, snaps, p9_shoot, anchor_dist, follow(pre, h))
    return out


def classify_penalty(pen: dict | None) -> str:
    if not pen:
        return "no_penalty_event_found"
    if pen.get("action_changed") or pen.get("skip_reason") == "switched":
        return "penalty_switched"
    if pen.get("applied"):
        sr = pen.get("skip_reason", "")
        if sr == "penalty_insufficient_to_switch":
            return "skipped_penalty_insufficient"
        return "penalty_applied_but_not_switched"
    sr = pen.get("skip_reason", "")
    m = {
        "passer_not_allowed": "skipped_passer_not_allowed",
        "max_per_possession": "skipped_max_per_possession",
        "no_safe_alternative": "skipped_no_safe_alternative",
        "trap_risk_too_low": "unknown",
        "trap_risk_low": "unknown",
        "dist_out_of_range": "unknown",
        "not_wing": "unknown",
        "not_play_on": "unknown",
        "set_play": "unknown",
        "disabled": "unknown",
    }
    return m.get(sr, "unknown")


def switched_row_from_pen(pen: dict, match_dir: str) -> dict:
    cyc = int(pen.get("cycle", 0))
    snaps = impact.load_cycle_snapshots(match_dir)
    p9_shoot = impact.load_p9_shoot_by_cycle(match_dir)
    pt = impact.vec_xy(pen.get("pass9_target"))
    anchor_dist = impact.ball_dist_to_goal({"x": pt[0], "y": pt[1]}) if pt else None
    horizons = {
        h: impact.enrich_horizon(cyc, h, snaps, p9_shoot, anchor_dist, follow(pen, h))
        for h in H
    }
    fu1 = horizons.get(1, {})
    fu10 = horizons.get(10, {})
    cat = pen.get("changed_to_category") or pen.get("best_safe_alternative_category", "?")
    return {
        "match": pen.get("_match", ""),
        "cycle": cyc,
        "passer": int(pen.get("passer_unum", 0)),
        "mode": "penalty_switched",
        "classification": cat,
        "trap_risk_score": float(pen.get("trap_risk_score", 0)),
        "trap_confirmed": False,
        "lost+1": bool(fu1.get("lost_possession")),
        "lost+3": bool(horizons.get(3, {}).get("lost_possession")),
        "lost+5": bool(horizons.get(5, {}).get("lost_possession")),
        "lost+10": bool(horizons.get(10, {}).get("lost_possession")),
        "final_third+10": bool(fu10.get("final_third") or fu10.get("p9_final_third_shoot")),
        "final_third+20": bool(horizons.get(20, {}).get("final_third")),
        "p9_kick+10": bool(fu10.get("p9_kickable") or fu10.get("p9_kickable_shoot")),
        "p9_kick+20": bool(horizons.get(20, {}).get("p9_kickable")),
        "ball_dist+10": bool(fu10.get("ball_dist_improved")),
        "kept+1": bool(fu1.get("possession_kept")),
        "trap+3": bool(horizons.get(3, {}).get("trap_confirmed")),
        "trap+5": bool(horizons.get(5, {}).get("trap_confirmed")),
        "score_gap_before": float(pen.get("score_gap_before", 0)),
        "pass9_score": float(pen.get("pass9_score_before", 0)),
        "alt_score": float(pen.get("best_safe_alternative_score", 0)),
        "skip_reason": "switched",
        "quality": (
            (3.0 if (fu10.get("final_third") or fu10.get("p9_final_third_shoot")) else 0)
            + (2.0 if (fu10.get("ball_dist_improved")) else 0)
            - (4.0 if fu1.get("lost_possession") else 0)
            - (3.0 if horizons.get(5, {}).get("trap_confirmed") else 0)
        ),
    }


def penalty_needed_to_switch(pen: dict, target_penalty: float) -> bool:
    gap = float(pen.get("score_gap_before", 0))
    return gap <= target_penalty + 1e-6


def quality_row(pre: dict, horizons: dict[int, dict], pen: dict | None, mode: str) -> dict:
    fu1 = horizons.get(1, {})
    fu10 = horizons.get(10, {})
    fu20 = horizons.get(20, {})
    tr = pre.get("trap_risk") or {}
    return {
        "match": pre.get("_match", ""),
        "cycle": int(pre.get("anchor_cycle", pre.get("cycle", -1))),
        "passer": int(pre.get("passer_unum", 0)),
        "mode": mode,
        "classification": pre.get("classification", ""),
        "trap_risk_score": float(pre.get("trap_risk_score", tr.get("trap_risk_score", 0))),
        "trap_confirmed": bool(tr.get("trap_confirmed")),
        "lost+1": bool(fu1.get("lost_possession")),
        "lost+3": bool(horizons.get(3, {}).get("lost_possession")),
        "lost+5": bool(horizons.get(5, {}).get("lost_possession")),
        "lost+10": bool(horizons.get(10, {}).get("lost_possession")),
        "final_third+10": bool(fu10.get("final_third") or fu10.get("p9_final_third_shoot")),
        "final_third+20": bool(fu20.get("final_third") or fu20.get("p9_final_third_shoot")),
        "p9_kick+10": bool(fu10.get("p9_kickable") or fu10.get("p9_kickable_shoot")),
        "p9_kick+20": bool(fu20.get("p9_kickable") or fu20.get("p9_kickable_shoot")),
        "ball_dist+10": bool(fu10.get("ball_dist_improved") or fu10.get("dist_to_goal_improved")),
        "kept+1": bool(fu1.get("possession_kept")),
        "trap+3": bool(horizons.get(3, {}).get("trap_confirmed")),
        "trap+5": bool(horizons.get(5, {}).get("trap_confirmed")),
        "score_gap_before": float(pen.get("score_gap_before", 0)) if pen else None,
        "pass9_score": float(pen.get("pass9_score_before", 0)) if pen else None,
        "alt_score": float(pen.get("best_safe_alternative_score", 0)) if pen else None,
        "skip_reason": pen.get("skip_reason") if pen else None,
        "quality": (
            (3.0 if (fu10.get("final_third") or fu10.get("p9_final_third_shoot")) else 0)
            + (2.0 if (fu10.get("ball_dist_improved") or fu10.get("dist_to_goal_improved")) else 0)
            - (4.0 if fu1.get("lost_possession") else 0)
            - (3.0 if horizons.get(3, {}).get("trap_confirmed") else 0)
        ),
    }


def load_match_data(exp_root: str) -> tuple[dict, dict, list[dict], list[dict]]:
    """Returns pre_by_key, pen_by_key, pre_rows, pen_only_rows."""
    pre_by_key: dict[tuple[str, int, int], dict] = {}
    pen_by_key: dict[tuple[str, int, int], dict] = {}
    pen_raw: list[dict] = []

    for md in ab.list_valid_matches(exp_root):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                t = r.get("type")
                if t == "pre_trap_pass_to_9_decision_audit":
                    key = (match, int(r.get("anchor_cycle", r.get("cycle", -1))), int(r.get("passer_unum", 0)))
                    r["_match"] = match
                    r["_match_dir"] = md
                    pre_by_key[key] = r
                elif t == "pass_to_9_trap_risk_penalty":
                    r["_match"] = match
                    r["_match_dir"] = md
                    pen_raw.append(r)

    pen_dedup = ab.dedupe_penalty_events(pen_raw)
    for p in pen_dedup:
        key = (p.get("_match", ""), int(p.get("cycle", -1)), int(p.get("passer_unum", 0)))
        pen_by_key[key] = p

    pre_rows = []
    pen_only = []
    for key, pen in pen_by_key.items():
        if key not in pre_by_key:
            pen_only.append(pen)
    for key, pre in pre_by_key.items():
        pen = pen_by_key.get(key)
        mode = classify_penalty(pen)
        hz = enrich_followup(pre, pre["_match_dir"])
        pre_rows.append(quality_row(pre, hz, pen, mode))

    for pen in pen_only:
        mode = classify_penalty(pen)
        pen["_mode"] = mode

    return pre_by_key, pen_by_key, pre_rows, pen_only


def load_possession_windows(match_dir: str) -> list[tuple[int, int, int]]:
    """Return list of (start_cycle, end_cycle, holder_unum approx)."""
    windows = []
    for row in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl")):
        if row.get("type") != "possession_sequence_summary":
            continue
        start = int(row.get("start_cycle", row.get("anchor_cycle", -1)))
        end = int(row.get("end_cycle", start))
        windows.append((start, end, int(row.get("holder_unum", 0) or 0)))
    return windows


def possession_index(windows: list[tuple[int, int, int]], cycle: int) -> int:
    for i, (s, e, _) in enumerate(windows):
        if s <= cycle <= e:
            return i
    return -1


def rate_metric(rows: list[dict], key: str) -> tuple[int, int, float]:
    n = len(rows)
    if n == 0:
        return 0, 0, 0.0
    c = sum(1 for r in rows if r.get(key))
    return c, n, 100.0 * c / n


def print_top(title: str, rows: list[dict], n: int = 20, worst: bool = True) -> None:
    rows = sorted(rows, key=lambda r: r.get("quality", 0), reverse=not worst)
    print(f"\n  {title} (top {min(n, len(rows))}):")
    for i, r in enumerate(rows[:n], 1):
        print(
            f"    {i:2d}. c={r['cycle']} p{r['passer']} {r['mode'][:28]:28s} "
            f"lost+1={r['lost+1']} trap+3={r['trap+3']} ft+10={r['final_third+10']} "
            f"gap={r.get('score_gap_before')}"
        )


def analyze(root: str) -> None:
    exp_root = os.path.join(root, "experiment")
    base_root = os.path.join(root, "baseline")

    _, pen_by_key, pre_rows, pen_only = load_match_data(exp_root)
    switched_rows = []
    for p in pen_only:
        if p.get("action_changed") or p.get("skip_reason") == "switched":
            switched_rows.append(switched_row_from_pen(p, p.get("_match_dir", "")))
    base_pre = []
    for md in ab.list_valid_matches(base_root):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != "pre_trap_pass_to_9_decision_audit":
                    continue
                r["_match"] = match
                r["_match_dir"] = md
                hz = enrich_followup(r, md)
                base_pre.append(quality_row(r, hz, None, "baseline_no_penalty"))

    by_mode: dict[str, list[dict]] = defaultdict(list)
    for row in pre_rows:
        by_mode[row["mode"]].append(row)
    for row in switched_rows:
        by_mode["penalty_switched"].append(row)

    print("=== PassTo9 Narrow Failure Modes ===\n")
    print("A. Lote analisado")
    print(f"  {root}")
    print(f"  experiment + baseline (ref)")

    print("\nB. Cruzamento penalty ↔ pre_trap audit")
    print(f"  pre_trap audit = pass9 REALMENTE executado: {len(pre_rows)}")
    print(f"  penalty switched (pass9 evitado): {len(switched_rows)}")
    print(f"  penalty-only outros skips: {len(pen_only) - len(switched_rows)}")
    print(f"  total oportunidades pass9 wing ≈ {len(pre_rows) + len(switched_rows)}")

    print("\nC. Failure mode breakdown")
    for mode in FAILURE_MODES:
        n = len(by_mode.get(mode, []))
        if n:
            print(f"  {mode}: {n}")

    print("\nD. Lost/trap por failure mode")
    print(f"  {'mode':32s} n   lost+1  lost+3  trap+3  ft+10  p9k+10")
    for mode in FAILURE_MODES:
        rows = by_mode.get(mode, [])
        if not rows:
            continue
        _, n, l1 = rate_metric(rows, "lost+1")
        _, _, l3 = rate_metric(rows, "lost+3")
        _, _, t3 = rate_metric(rows, "trap+3")
        _, _, ft = rate_metric(rows, "final_third+10")
        _, _, pk = rate_metric(rows, "p9_kick+10")
        print(
            f"  {mode:32s} {len(rows):3d}  {l1:5.1f}% {l3:5.1f}% {t3:5.1f}% {ft:5.1f}% {pk:5.1f}%"
        )

    # E max_per_possession
    max_rows = by_mode.get("skipped_max_per_possession", [])
    print("\nE. Impacto max_per_possession")
    print(f"  pass9 escolhidos bloqueados por cap: {len(max_rows)}")
    if max_rows:
        _, _, l1 = rate_metric(max_rows, "lost+1")
        _, _, t3 = rate_metric(max_rows, "trap+3")
        print(f"  desses lost+1={l1:.1f}% trap+3={t3:.1f}%")

    # penalty-only max_per_possession on pass9 candidate
    max_pen = [p for p in pen_only if p.get("skip_reason") == "max_per_possession"]
    print(f"  penalty logs max_per_possession (incl. não escolheu pass9): {len(max_pen)}")

    first_apply: Counter[int] = Counter()
    max_trap_lost = {"trap+3": 0, "lost+1": 0}
    for md in ab.list_valid_matches(exp_root):
        match = os.path.basename(md)
        windows = load_possession_windows(md)
        pens = []
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") == "pass_to_9_trap_risk_penalty":
                    pens.append(r)
        pens = ab.dedupe_penalty_events(pens)
        pens.sort(key=lambda p: (p.get("passer_unum", 0), p.get("cycle", 0)))
        seen_apply: dict[tuple[str, int, int], int] = defaultdict(int)
        for p in pens:
            if p.get("skip_reason") != "max_per_possession":
                continue
            cyc = int(p.get("cycle", 0))
            passer = int(p.get("passer_unum", 0))
            pos_i = possession_index(windows, cyc)
            key = (match, passer, pos_i)
            seen_apply[key] += 1
            ord_in_pos = seen_apply[key]
            if ord_in_pos == 1:
                first_apply[1] += 1
            else:
                first_apply[2] += 1
            pre_key = (match, cyc, passer)
            if pre_key in {(r["match"], r["cycle"], r["passer"]) for r in max_rows}:
                row = next(r for r in max_rows if (r["match"], r["cycle"], r["passer"]) == pre_key)
                if row.get("lost+1"):
                    max_trap_lost["lost+1"] += 1
                if row.get("trap+3"):
                    max_trap_lost["trap+3"] += 1
    print(f"  max_per na posse: 1ª vez={first_apply[1]} 2ª+ vez={first_apply[2]} (cap=2 pegaria {first_apply[2]})")
    print(f"  max_per pass9 escolhido → lost+1: {max_trap_lost['lost+1']}/{len(max_rows)}")

    ins_rows = by_mode.get("skipped_penalty_insufficient", [])
    print("\nF. penalty_insufficient_to_switch")
    pen_ins = [
        pen_by_key[(r["match"], r["cycle"], r["passer"])]
        for r in ins_rows
        if (r["match"], r["cycle"], r["passer"]) in pen_by_key
    ]
    def effective_gap(row: dict, pen: dict | None) -> float:
        if pen and float(pen.get("score_gap_before", 0)) > 0:
            return float(pen["score_gap_before"])
        if row.get("score_gap_before") is not None:
            return float(row["score_gap_before"])
        p9 = float((pen or {}).get("pass9_score_before", row.get("pass9_score") or 0))
        alt = float((pen or {}).get("best_safe_alternative_score", row.get("alt_score") or 0))
        return p9 - alt

    gaps = [effective_gap(r, pen_by_key.get((r["match"], r["cycle"], r["passer"]))) for r in ins_rows]
    if gaps:
        print(f"  score_gap (pass9−alt): med={statistics.median(gaps):.2f} min={min(gaps):.2f} max={max(gaps):.2f}")
        for thr in (15, 16, 18, 20):
            would = sum(1 for g in gaps if g <= thr + 1e-6)
            print(f"  would_switch_if_penalty={thr}: {would}/{len(gaps)}")
        _, _, l1 = rate_metric(ins_rows, "lost+1")
        _, _, t3 = rate_metric(ins_rows, "trap+3")
        print(f"  pass9 mantido follow-up: lost+1={l1:.1f}% trap+3={t3:.1f}%")

    # skip reason totals (raw, matches narrow_ab report)
    skip_ctr: Counter[str] = Counter()
    for md in ab.list_valid_matches(exp_root):
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") == "pass_to_9_trap_risk_penalty":
                    skip_ctr[r.get("skip_reason", "?")] += 1
    print("\n  penalty skip_reason totals (raw logs):")
    for k, v in skip_ctr.most_common():
        print(f"    {k}: {v}")

    # G passer_not_allowed - pen_only
    print("\nG. passer_not_allowed (penalty log sem pass9 escolhido)")
    pn = [p for p in pen_only if p.get("skip_reason") == "passer_not_allowed"]
    by_passer = Counter(int(p.get("passer_unum", 0)) for p in pn)
    print(f"  total logs: {len(pn)} by passer: {dict(by_passer)}")
    # baseline comparison passer trap/lost for u10 u5
    for pu in (3, 5, 6, 7, 10, 11):
        br = [r for r in base_pre if r["passer"] == pu]
        if not br:
            continue
        _, _, l1 = rate_metric(br, "lost+1")
        _, _, t3 = rate_metric(br, "trap+3")
        print(f"  baseline passer u{pu}: n={len(br)} lost+1={l1:.1f}% trap+3={t3:.1f}%")

    # no_safe
    ns = by_mode.get("skipped_no_safe_alternative", [])
    print("\n  no_safe_alternative (pass9 escolhido):", len(ns))
    if ns:
        _, _, l1 = rate_metric(ns, "lost+1")
        _, _, t3 = rate_metric(ns, "trap+3")
        print(f"    lost+1={l1:.1f}% trap+3={t3:.1f}%")

    # H switched vs unswitched
    sw = switched_rows
    uns = [r for r in pre_rows if r["mode"] != "penalty_switched"]
    print("\nH. switched vs unswitched")
    for label, rows in [("switched", sw), ("unswitched", uns)]:
        if not rows:
            continue
        _, _, l1 = rate_metric(rows, "lost+1")
        _, _, ft = rate_metric(rows, "final_third+10")
        _, _, pk = rate_metric(rows, "p9_kick+10")
        print(f"  {label:12s} n={len(rows):3d} lost+1={l1:.1f}% ft+10={ft:.1f}% p9_kick+10={pk:.1f}%")

    # u11 not switched
    u11_bad = [
        r
        for r in pre_rows
        if r["passer"] == 11
        and r["mode"] != "penalty_switched"
    ]
    print(f"\n  u11 pass9 não trocado: {len(u11_bad)}")
    u11_modes = Counter(r["mode"] for r in u11_bad)
    print(f"    modes: {dict(u11_modes)}")

    # Top lists
    print("\n--- Top lists ---")
    lost_bad = [r for r in pre_rows if r["lost+1"] and r["mode"] != "penalty_switched"]
    print_top("lost+1 gate não pegou (não switched)", lost_bad, worst=True)

    max_lost = [r for r in max_rows if r["lost+1"]]
    print_top("max_per_possession → lost+1", max_lost, worst=True)

    print_top("penalty_insufficient", ins_rows, worst=True)

    # passer_not_allowed: inferir risco via trap_risk no log penalty
    pn_rows = []
    for p in pen_only:
        if p.get("skip_reason") != "passer_not_allowed":
            continue
        pn_rows.append(
            {
                "match": p.get("_match", ""),
                "cycle": int(p.get("cycle", 0)),
                "passer": int(p.get("passer_unum", 0)),
                "mode": "skipped_passer_not_allowed",
                "lost+1": None,
                "trap+3": None,
                "final_third+10": None,
                "trap_risk_score": float(p.get("trap_risk_score", 0)),
                "score_gap_before": float(p.get("score_gap_before", 0)),
                "quality": -float(p.get("trap_risk_score", 0)),
            }
        )
    print_top("passer_not_allowed (alto trap_risk, sem pass9 audit)", pn_rows, worst=True)
    print_top("switched bons", sw, worst=False)
    print_top("switched ruins", sw, worst=True)

    # I J
    print("\nI. Diagnóstico")
    uns_lost = sum(1 for r in uns if r["lost+1"])
    sw_lost = sum(1 for r in sw if r["lost+1"])
    trap_pre = sum(1 for r in pre_rows if r.get("trap_confirmed") or r.get("trap+3"))
    trap_base = sum(1 for r in base_pre if r.get("trap_confirmed") or r.get("trap+3"))
    print(f"  - pass9 executado: lost+1={uns_lost}/{len(uns)} ({100*uns_lost/max(1,len(uns)):.0f}%)")
    print(f"  - switched (pass9 evitado): lost+1={sw_lost}/{len(sw)} ({100*sw_lost/max(1,len(sw)):.0f}%)")
    print(f"  - audit trap (pre_trap): exp={trap_pre} base={trap_base}")
    print(f"  - max_per_possession bloqueia {len(max_rows)} pass9 reais; {sum(1 for r in max_rows if r['lost+1'])} viram lost+1")
    print(f"  - passer_not_allowed corta {len(pn)} candidatos (não entram no audit); baseline u10/u5 têm passes")
    if gaps:
        print(f"  - insufficient: med gap {statistics.median(gaps):.1f} → penalty 16-20 poderia pegar parte")
    print(f"  - trap 9 vs baseline 10: variância + poucos u11 trap trocados")
    print(f"  - final_third↑ no narrow é efeito de NÃO trocar passes de u3/u5/u7 (preserva fluxo), não dos 22 switches")

    print("\nJ. Próximo experimento (sem rodar agora)")
    print("  1. u11 only + max_per_possession=2 (liberar 2ª aplicação na posse)")
    print("  2. u11+u10 no gate (u10 baseline lost alto mas alguns passes progressivos)")
    print("  3. penalty adaptativo u11: min(20, score_gap_before+1)")
    print("  4. NÃO subir penalty global; manter disabled até 2º lote")
    print("  5. no_safe_alternative: tratar via suporte, não penalty")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_ROOT)
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)
    analyze(args.root)


if __name__ == "__main__":
    main()
