#!/usr/bin/env python3
"""Analyze P9 pre-support u10 handoff-extension sanity batch."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

REACH_M = 3.0
FOLLOWUP_H = (0, 1, 2, 3, 5)
BASELINE_ROOTS = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_sanity_20260627_080814",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_sanity_followup_fix",
)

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


def load_match_events(match_dir: str) -> list[dict]:
    events: list[dict] = []
    match_name = os.path.basename(match_dir)
    for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type", "")
            if t in EVENT_TYPES or t == "runtime_settings":
                r["_match"] = match_name
                events.append(r)
    return events


def cluster_assignments(events: list[dict]) -> list[dict]:
    created = sorted(
        [e for e in events if e.get("type") == "p9_presupport_u10_assignment_created"],
        key=lambda e: (e.get("_match", ""), int(e.get("cycle", 0))),
    )
    rows: list[dict] = []
    for c in created:
        aid = int(c.get("assignment_id", c.get("created_cycle", c.get("cycle", 0))))
        match = c.get("_match", "")
        anchor = int(c.get("created_cycle", c.get("cycle", 0)))
        related = [
            e
            for e in events
            if e.get("_match") == match
            and int(e.get("assignment_id", e.get("created_cycle", e.get("anchor_cycle", -1)))) == aid
        ]
        handoff = next(
            (e for e in related if e.get("type") == "p9_presupport_u10_handoff_extended"),
            None,
        )
        reached = next(
            (e for e in related if e.get("type") == "p9_presupport_u10_assignment_reached"),
            None,
        )
        released = next(
            (e for e in related if e.get("type") == "p9_presupport_u10_assignment_released"),
            None,
        )
        expired = next(
            (e for e in related if e.get("type") == "p9_presupport_u10_assignment_expired"),
            None,
        )
        p9_carrier = int(
            (handoff or c).get("p9_carrier_cycle", -1)
        )
        rows.append(
            {
                "match": match,
                "assignment_id": aid,
                "anchor": anchor,
                "p9_carrier_cycle": p9_carrier,
                "handoff_extended": bool(handoff or c.get("handoff_extended")),
                "reached": bool(reached or c.get("reached_target")),
                "cycles_to_reach": int(
                    (reached or c).get("cycles_to_reach", -1)
                ),
                "release_reason": (released or {}).get("release_reason", ""),
                "released_before_carrier": bool(
                    released and p9_carrier >= 0 and int(released.get("cycle", 0)) < p9_carrier
                ),
                "expired_before_carrier": bool(
                    expired and (p9_carrier < 0 or int(expired.get("cycle", 0)) < p9_carrier)
                ),
                "survived_to_carrier": p9_carrier >= 0
                and not (
                    (released and p9_carrier >= 0 and int(released.get("cycle", 0)) < p9_carrier)
                    or (expired and p9_carrier >= 0 and int(expired.get("cycle", 0)) < p9_carrier)
                ),
                "pocket_at_carrier": bool(c.get("u10_in_pocket_at_p9_carrier")),
                "pocket_at_carrier_p1": bool(c.get("u10_in_pocket_at_p9_carrier_plus_1")),
                "pocket_at_carrier_p3": bool(c.get("u10_in_pocket_at_p9_carrier_plus_3")),
            }
        )
    return rows


def analyze_root(root: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(root, "match_*")))
    all_events: list[dict] = []
    for md in match_dirs:
        all_events.extend(load_match_events(md))

    type_ctr = Counter(e.get("type") for e in all_events)
    created_n = type_ctr.get("p9_presupport_u10_assignment_created", 0)
    assignments = cluster_assignments(all_events)

    followups = [e for e in all_events if e.get("type") == "p9_presupport_u10_chain_followup"]
    carrier_followups = [
        e for e in followups if e.get("horizon_from_p9_carrier") or e.get("handoff_extended")
    ]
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

    delays = [
        a["p9_carrier_cycle"] - a["anchor"]
        for a in assignments
        if a["p9_carrier_cycle"] >= 0
    ]
    runtime_flags = [e for e in all_events if e.get("type") == "runtime_settings"]

    return {
        "root": root,
        "matches": len(match_dirs),
        "match_dirs": match_dirs,
        "type_ctr": dict(type_ctr),
        "created": created_n,
        "executed": type_ctr.get("p9_presupport_u10_assignment_executed", 0),
        "reached": type_ctr.get("p9_presupport_u10_assignment_reached", 0),
        "handoff_extended": type_ctr.get("p9_presupport_u10_handoff_extended", 0),
        "released": type_ctr.get("p9_presupport_u10_assignment_released", 0),
        "expired": type_ctr.get("p9_presupport_u10_assignment_expired", 0),
        "triggers": type_ctr.get("p9_presupport_u10_trigger", 0),
        "assignments": assignments,
        "followups": len(followups),
        "carrier_followups": len(carrier_followups),
        "anchors": len(by_anchor),
        "sustained": sustained,
        "gen_at_h": dict(gen_at_h),
        "safe_at_h": dict(safe_at_h),
        "sel_at_h": dict(sel_at_h),
        "pocket_at_h": dict(pocket_at_h),
        "reject_ctr": dict(reject_ctr),
        "delays": delays,
        "runtime_flags": runtime_flags,
        "release_reasons": Counter(
            e.get("release_reason", "")
            for e in all_events
            if e.get("type") == "p9_presupport_u10_assignment_released"
        ),
    }


def summarize_baseline() -> dict[str, Any]:
    totals = Counter()
    assignments: list[dict] = []
    for root in BASELINE_ROOTS:
        if not os.path.isdir(root):
            continue
        rep = analyze_root(root)
        totals["created"] += rep["created"]
        totals["reached"] += rep["reached"]
        totals["handoff_extended"] += rep["handoff_extended"]
        totals["released_before"] += sum(
            1 for a in rep["assignments"] if a.get("released_before_carrier")
        )
        totals["expired_before"] += sum(
            1 for a in rep["assignments"] if a.get("expired_before_carrier")
        )
        totals["survived_to_carrier"] += sum(
            1 for a in rep["assignments"] if a.get("survived_to_carrier")
        )
        totals["pocket_p3"] += sum(1 for a in rep["assignments"] if a.get("pocket_at_carrier_p3"))
        totals["gen_p3"] += rep["gen_at_h"].get(3, 0)
        assignments.extend(rep["assignments"])
    return dict(totals)


def diagnose(rep: dict, baseline: dict) -> tuple[str, list[str], list[str]]:
    lines: list[str] = []
    rec: list[str] = []
    c = rep["created"]
    if c == 0:
        return "no_assignments", ["Sem assignments."], ["Verificar build/flags."]

    survived = sum(1 for a in rep["assignments"] if a["survived_to_carrier"])
    pocket_p3 = sum(1 for a in rep["assignments"] if a["pocket_at_carrier_p3"])
    gen_p3 = rep["gen_at_h"].get(3, 0)
    gen_any = sum(rep["gen_at_h"].get(h, 0) for h in FOLLOWUP_H)

    lines.append(
        f"Survive até p9 carrier: {survived}/{c} (baseline {baseline.get('survived_to_carrier',0)}/"
        f"{baseline.get('created',0)})"
    )
    lines.append(
        f"pocket@p9+3: {pocket_p3}/{c} (baseline {baseline.get('pocket_p3',0)}/"
        f"{baseline.get('created',0)})"
    )
    lines.append(f"p9→u10 generated total: {gen_any}; @+3: {gen_p3}")

    if gen_p3 >= 1 and rep["sustained"] >= 1:
        root = "promising_for_ab_u10_only"
    elif gen_any >= 1:
        root = "generated_but_not_sustained"
    elif pocket_p3 > baseline.get("pocket_p3", 0):
        root = "pocket_improved_generator_blocks"
    elif survived > baseline.get("survived_to_carrier", 0):
        root = "handoff_helps_survive_not_pocket"
    else:
        root = "handoff_insufficient"

    if root == "promising_for_ab_u10_only":
        rec.append("Considerar A/B u10-only v2 com handoff extension.")
    elif root == "pocket_improved_generator_blocks":
        rec.append("Handoff extension alinha pocket; próximo passo: pass generator audit específico.")
    elif root == "handoff_helps_survive_not_pocket":
        rec.append("Extension mantém assignment vivo; ajustar target/reach ou timing u10.")
    else:
        rec.append("Handoff extension não melhora o suficiente; revisar tolerância/release ou trigger.")

    rec.append("Manter flags false até decisão explícita.")
    return root, lines, rec


def print_report(rep: dict, baseline: dict) -> None:
    print("=== P9 Pre-Support U10 Handoff-Extension Sanity ===\n")
    print("A. Build result")
    build_log = os.path.join(rep["root"], "build.log")
    if os.path.isfile(build_log):
        print(f"  OK (see {build_log})")
    else:
        print("  (see runner output)\n")

    print("B. Sanity folders")
    print(f"  root: {rep['root']}")
    print(f"  matches: {rep['matches']}")
    for md in rep["match_dirs"]:
        print(f"    {md}")

    print("\nC. Runtime flag audit")
    for rf in rep["runtime_flags"]:
        print(
            f"  presupport={rf.get('use_p9_presupport_u10')} "
            f"extend_on_carrier={rf.get('p9_presupport_extend_on_p9_carrier')} "
            f"extend_cycles={rf.get('p9_presupport_extend_cycles_after_p9_carrier')} "
            f"relax_left_wing={rf.get('p9_presupport_relax_p9_left_wing_before_carrier')} "
            f"tolerance={rf.get('p9_presupport_p9_left_wing_tolerance_cycles')} "
            f"hold={rf.get('p9_half_space_support_hold_cycles')}"
        )
    if not rep["runtime_flags"]:
        print("  (no runtime_settings)")

    print("\nD. Match validation")
    print(f"  valid matches: {rep['matches']}")

    tc = rep["type_ctr"]
    print("\nE. Assignment stats")
    print(f"  triggers: {tc.get('p9_presupport_u10_trigger', 0)}")
    print(f"  created: {rep['created']}")
    print(f"  executed: {rep['executed']}")
    print(f"  reached: {rep['reached']}")
    print(f"  handoff_extended: {rep['handoff_extended']}")
    print(f"  released: {rep['released']}")
    print(f"  expired: {rep['expired']}")

    print("\nF. Handoff")
    with_carrier = sum(1 for a in rep["assignments"] if a["p9_carrier_cycle"] >= 0)
    survived = sum(1 for a in rep["assignments"] if a["survived_to_carrier"])
    print(f"  p9 carrier após trigger: {with_carrier}/{rep['created']}")
    if rep["delays"]:
        print(
            f"  delay trigger→p9 carrier: med={statistics.median(rep['delays']):.0f} "
            f"mean={statistics.mean(rep['delays']):.1f}"
        )
    print(f"  assignments vivos até p9 carrier: {survived}/{rep['created']}")
    rb = sum(1 for a in rep["assignments"] if a.get("reached") and a["p9_carrier_cycle"] >= 0)
    print(f"  reached (any): {rep['reached']}/{rep['created']} ({pct(rep['reached'], rep['created'])})")
    print(
        f"  pocket@p9+0/+1/+3: "
        f"{sum(1 for a in rep['assignments'] if a['pocket_at_carrier'])}/"
        f"{sum(1 for a in rep['assignments'] if a['pocket_at_carrier_p1'])}/"
        f"{sum(1 for a in rep['assignments'] if a['pocket_at_carrier_p3'])}"
    )

    print("\nG. Comparação com sanity anterior (sem handoff)")
    print(
        f"  survive até carrier: {survived}/{rep['created']} vs "
        f"{baseline.get('survived_to_carrier',0)}/{baseline.get('created',0)}"
    )
    print(
        f"  reached: {rep['reached']}/{rep['created']} vs "
        f"{baseline.get('reached',0)}/{baseline.get('created',0)}"
    )
    p3 = sum(1 for a in rep["assignments"] if a["pocket_at_carrier_p3"])
    print(
        f"  pocket@p9+3: {p3}/{rep['created']} vs "
        f"{baseline.get('pocket_p3',0)}/{baseline.get('created',0)}"
    )
    rel_b = baseline.get("released_before", 0)
    exp_b = baseline.get("expired_before", 0)
    rel_n = sum(1 for a in rep["assignments"] if a.get("released_before_carrier"))
    exp_n = sum(1 for a in rep["assignments"] if a.get("expired_before_carrier"))
    print(f"  release antes janela: {rel_n} vs {rel_b}")
    print(f"  expire antes janela: {exp_n} vs {exp_b}")

    print("\nH. Chain follow-up")
    print(f"  followups: {rep['followups']} (carrier-anchored: {rep['carrier_followups']})")
    print(f"  sustained gen +1/+3: {rep['sustained']}")
    for h in FOLLOWUP_H:
        print(
            f"  +{h}: pocket={rep['pocket_at_h'].get(h,0)} "
            f"gen={rep['gen_at_h'].get(h,0)} safe={rep['safe_at_h'].get(h,0)} "
            f"sel={rep['sel_at_h'].get(h,0)}"
        )

    print("\nI. Rejection reasons")
    print(f"  {rep['reject_ctr']}")

    print("\nJ. Posse/side effects (proxy)")
    trap = sum(1 for e in rep.get("_events", []) if e.get("p9_trap_proxy"))
    print(f"  followup rows: {rep['followups']}; trap_proxy logged in followup")

    root, diag, rec = diagnose(rep, baseline)
    print("\nK. Diagnóstico")
    print(f"  root: {root}")
    for line in diag:
        print(f"  - {line}")
    print("\nL. Próximo passo")
    for line in rec:
        print(f"  - {line}")

    print("\nCritério avançar:")
    print(f"  survive↑: {survived} vs baseline {baseline.get('survived_to_carrier',0)}")
    print(f"  pocket@+3↑: {p3} vs baseline {baseline.get('pocket_p3',0)}")
    print(f"  gen@+1/+3: {rep['gen_at_h'].get(1,0)}/{rep['gen_at_h'].get(3,0)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)
    rep = analyze_root(args.root)
    baseline = summarize_baseline()
    print_report(rep, baseline)


if __name__ == "__main__":
    main()
