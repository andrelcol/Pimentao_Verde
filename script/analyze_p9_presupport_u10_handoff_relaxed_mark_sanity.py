#!/usr/bin/env python3
"""Analyze P9 pre-support u10 handoff + relaxed target_marked sanity batch."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

FOLLOWUP_H = (0, 1, 2, 3, 5)
PREV_BASELINE = "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_sanity_20260627_083527"

EVENT_TYPES = (
    "p9_presupport_u10_trigger",
    "p9_presupport_u10_assignment_created",
    "p9_presupport_u10_assignment_executed",
    "p9_presupport_u10_assignment_reached",
    "p9_presupport_u10_handoff_extended",
    "p9_presupport_u10_assignment_released",
    "p9_presupport_u10_assignment_expired",
    "p9_presupport_u10_chain_followup",
)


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


def load_events(root: str) -> list[dict]:
    events: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                t = r.get("type", "")
                if t in EVENT_TYPES or t == "runtime_settings":
                    r["_match"] = match
                    events.append(r)
    return events


def summarize(events: list[dict]) -> dict[str, Any]:
    tc = Counter(e.get("type") for e in events)
    created = tc.get("p9_presupport_u10_assignment_created", 0)
    followups = [e for e in events if e.get("type") == "p9_presupport_u10_chain_followup"]
    suppressed = [
        e for e in events if e.get("target_marked_release_suppressed")
    ]
    handoff_ext = [e for e in events if e.get("type") == "p9_presupport_u10_handoff_extended"]

    by_anchor: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for fu in followups:
        base = int(fu.get("followup_base_cycle", fu.get("anchor_cycle", 0)))
        by_anchor[(fu.get("_match", ""), base)].append(fu)

    gen_at_h: Counter = Counter()
    safe_at_h: Counter = Counter()
    sel_at_h: Counter = Counter()
    pocket_at_h: Counter = Counter()
    reject_ctr: Counter = Counter()
    sustained = 0
    for _k, rows in by_anchor.items():
        by_h = {int(r.get("horizon", -1)): r for r in rows}
        gen_h = [h for h in FOLLOWUP_H if by_h.get(h, {}).get("pass_generated")]
        if 1 in gen_h and 3 in gen_h:
            sustained += 1
        for h in FOLLOWUP_H:
            r = by_h.get(h)
            if not r:
                continue
            if r.get("pass_generated"):
                gen_at_h[h] += 1
            if r.get("pass_safe"):
                safe_at_h[h] += 1
            if r.get("pass_selected"):
                sel_at_h[h] += 1
            if r.get("u10_in_pocket"):
                pocket_at_h[h] += 1
            if not r.get("pass_generated") and r.get("reject_reason"):
                reject_ctr[r.get("reject_reason")] += 1

    # pocket@p9+3 from executed/handoff logs
    pocket_p3_logs = sum(
        1
        for e in events
        if e.get("u10_in_pocket_at_p9_plus_3") or e.get("u10_in_pocket_at_p9_carrier_plus_3")
    )
    pocket_p0 = sum(
        1 for e in events if e.get("u10_in_pocket_at_p9_plus_0") or e.get("u10_in_pocket_at_p9_carrier")
    )
    pocket_p1 = sum(
        1
        for e in events
        if e.get("u10_in_pocket_at_p9_plus_1") or e.get("u10_in_pocket_at_p9_carrier_plus_1")
    )

    release_reasons = Counter(
        e.get("release_reason", "")
        for e in events
        if e.get("type") == "p9_presupport_u10_assignment_released"
    )

    # risk: followups after suppressed releases in same assignment window
    suppressed_cycles = {int(e.get("cycle", 0)) for e in suppressed}
    risk_after_suppress = {
        "unsafe_gen": 0,
        "receiver_marked": 0,
        "opponent_intercept": 0,
        "possession_lost": 0,
    }
    for fu in followups:
        cyc = int(fu.get("cycle", 0))
        if not any(abs(cyc - s) <= 5 for s in suppressed_cycles):
            continue
        if fu.get("pass_generated") and not fu.get("pass_safe"):
            risk_after_suppress["unsafe_gen"] += 1
        rr = fu.get("reject_reason", "")
        if rr == "receiver_marked":
            risk_after_suppress["receiver_marked"] += 1
        if rr == "opponent_can_intercept":
            risk_after_suppress["opponent_intercept"] += 1
        if not fu.get("possession_kept"):
            risk_after_suppress["possession_lost"] += 1

    runtime = [e for e in events if e.get("type") == "runtime_settings"]

    return {
        "created": created,
        "triggers": tc.get("p9_presupport_u10_trigger", 0),
        "executed": tc.get("p9_presupport_u10_assignment_executed", 0),
        "reached": tc.get("p9_presupport_u10_assignment_reached", 0),
        "handoff_extended": tc.get("p9_presupport_u10_handoff_extended", 0),
        "released": tc.get("p9_presupport_u10_assignment_released", 0),
        "expired": tc.get("p9_presupport_u10_assignment_expired", 0),
        "suppressed": len(suppressed),
        "suppressed_unique_cycles": len(suppressed_cycles),
        "release_reasons": dict(release_reasons),
        "pocket_p0": pocket_p0,
        "pocket_p1": pocket_p1,
        "pocket_p3_logs": pocket_p3_logs,
        "pocket_at_h": dict(pocket_at_h),
        "gen_at_h": dict(gen_at_h),
        "safe_at_h": dict(safe_at_h),
        "sel_at_h": dict(sel_at_h),
        "sustained": sustained,
        "reject_ctr": dict(reject_ctr),
        "followups": len(followups),
        "anchors": len(by_anchor),
        "risk_after_suppress": risk_after_suppress,
        "runtime": runtime,
        "handoff_count": len(handoff_ext),
    }


def diagnose(cur: dict, base: dict) -> tuple[str, list[str], list[str]]:
    lines: list[str] = []
    rec: list[str] = []
    c = cur["created"]
    if c == 0:
        return "no_assignments", ["Sem assignments."], ["Verificar build/flags."]

    gen3 = cur["gen_at_h"].get(3, 0)
    pocket3 = cur["pocket_at_h"].get(3, 0)
    base_gen3 = base.get("gen_at_h", {}).get(3, 0)
    base_pocket3 = base.get("pocket_at_h", {}).get(3, 0)

    lines.append(
        f"Reached: {cur['reached']}/{c} vs baseline {base.get('reached',0)}/{base.get('created',0)}"
    )
    lines.append(
        f"Releases target_marked: {cur['release_reasons'].get('target_marked',0)} vs "
        f"{base.get('release_reasons',{}).get('target_marked',0)}; suppressed={cur['suppressed']}"
    )
    lines.append(
        f"pocket@+3 followup: {pocket3} vs {base_pocket3}; gen@+3: {gen3} vs {base_gen3}"
    )
    lines.append(f"sustained +1/+3: {cur['sustained']} vs {base.get('sustained',0)}")

    risk = cur["risk_after_suppress"]
    lines.append(f"Risco pós-suppress (±5 ciclos): {risk}")

    if (
        gen3 > base_gen3
        and cur["sustained"] >= 1
        and risk["unsafe_gen"] <= base.get("risk_after_suppress", {}).get("unsafe_gen", 99)
    ):
        root = "promising_for_ab_u10_only"
    elif gen3 > base_gen3 or cur["gen_at_h"].get(1, 0) > base.get("gen_at_h", {}).get(1, 0):
        root = "generated_improved_not_sustained"
    elif pocket3 > base_pocket3:
        root = "pocket_improved_generator_blocks"
    elif cur["suppressed"] > 0 and gen3 <= base_gen3:
        root = "suppress_helps_hold_not_generator"
    elif risk["unsafe_gen"] + risk["opponent_intercept"] > 3:
        root = "mark_risk_too_high"
    else:
        root = "inconclusive"

    if root == "promising_for_ab_u10_only":
        rec.append("Considerar A/B u10-only v2 com relax target_marked na janela handoff.")
    elif root in ("generated_improved_not_sustained", "pocket_improved_generator_blocks"):
        rec.append("Pass generator audit específico nos casos com gen>0.")
    elif root == "mark_risk_too_high":
        rec.append("Voltar release target_marked; pausar expansão do suporte.")
    else:
        rec.append("Handoff extension + relax mark mantém assignment; gerador ainda bloqueia maioria.")

    rec.append("Manter flags false até decisão explícita.")
    return root, lines, rec


def print_report(root: str, baseline_root: str, cur: dict, base: dict) -> None:
    print("=== P9 Pre-Support U10 Handoff Relaxed-Mark Sanity ===\n")
    print("A. Build result")
    bl = os.path.join(root, "build.log")
    print(f"  {'OK' if os.path.isfile(bl) else '(see runner)'} — {bl}\n")

    print("B. Sanity folders")
    print(f"  root: {root}")
    print(f"  baseline: {baseline_root}\n")

    print("C. Runtime flag audit")
    for rf in cur.get("runtime", []):
        print(
            f"  extend={rf.get('p9_presupport_extend_on_p9_carrier')} "
            f"relax_mark={rf.get('p9_presupport_relax_target_marked_during_handoff')} "
            f"heavy_dist={rf.get('p9_presupport_heavy_mark_dist')}"
        )
    if not cur.get("runtime"):
        print("  (runtime_settings ausente nos jsonl — flags via env no runner)")

    print("\nD. Match validation")
    n = len(glob.glob(os.path.join(root, "match_*")))
    print(f"  valid matches: {n}")

    print("\nE. Assignment stats")
    print(f"  triggers: {cur['triggers']}")
    print(f"  created: {cur['created']}")
    print(f"  executed: {cur['executed']}")
    print(f"  reached: {cur['reached']}")
    print(f"  handoff_extended: {cur['handoff_extended']}")
    print(f"  released: {cur['released']}")
    print(f"  expired: {cur['expired']}")
    print(f"  target_marked_release_suppressed: {cur['suppressed']} ({cur['suppressed_unique_cycles']} cycles)")

    print("\nF. Handoff")
    print(f"  handoff events: {cur['handoff_count']}")
    print(f"  pocket@p9+0/+1/+3 (logs): {cur['pocket_p0']}/{cur['pocket_p1']}/{cur['pocket_p3_logs']}")
    print(f"  pocket@+h followup: ", end="")
    print({h: cur["pocket_at_h"].get(h, 0) for h in FOLLOWUP_H})

    print("\nG. Comparação com sanity anterior")
    print(f"  reached: {cur['reached']}/{cur['created']} vs {base.get('reached',0)}/{base.get('created',0)}")
    print(
        f"  pocket@+3 followup: {cur['pocket_at_h'].get(3,0)} vs {base.get('pocket_at_h',{}).get(3,0)}"
    )
    print(
        f"  releases target_marked: {cur['release_reasons'].get('target_marked',0)} vs "
        f"{base.get('release_reasons',{}).get('target_marked',0)}"
    )
    print(f"  suppressed (novo): {cur['suppressed']}")
    print(
        f"  gen/safe/sel total: {sum(cur['gen_at_h'].values())}/"
        f"{sum(cur['safe_at_h'].values())}/{sum(cur['sel_at_h'].values())} vs "
        f"{sum(base.get('gen_at_h',{}).values())}/"
        f"{sum(base.get('safe_at_h',{}).values())}/"
        f"{sum(base.get('sel_at_h',{}).values())}"
    )

    print("\nH. Chain follow-up")
    print(f"  sustained +1/+3: {cur['sustained']} vs {base.get('sustained',0)}")
    for h in FOLLOWUP_H:
        print(
            f"  +{h}: pocket={cur['pocket_at_h'].get(h,0)} gen={cur['gen_at_h'].get(h,0)} "
            f"safe={cur['safe_at_h'].get(h,0)} sel={cur['sel_at_h'].get(h,0)}"
        )

    print("\nI. Rejection reasons")
    print(f"  current: {cur['reject_ctr']}")
    print(f"  baseline: {base.get('reject_ctr', {})}")

    print("\nJ. Risco de marcação")
    print(f"  current: {cur['risk_after_suppress']}")
    print(f"  baseline: {base.get('risk_after_suppress', {})}")

    print("\nK. Posse/side effects (proxy)")
    print(f"  followups: {cur['followups']}")

    root_cause, diag, rec = diagnose(cur, base)
    print("\nL. Diagnóstico")
    print(f"  root: {root_cause}")
    for line in diag:
        print(f"  - {line}")

    print("\nM. Próximo passo")
    for line in rec:
        print(f"  - {line}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--baseline", default=PREV_BASELINE)
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)
    cur_events = load_events(args.root)
    cur = summarize(cur_events)
    base = summarize(load_events(args.baseline)) if os.path.isdir(args.baseline) else {}
    print_report(args.root, args.baseline, cur, base)


if __name__ == "__main__":
    main()
