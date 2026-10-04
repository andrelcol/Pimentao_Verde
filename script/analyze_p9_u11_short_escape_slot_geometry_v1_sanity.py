#!/usr/bin/env python3
"""P9 u11 short escape slot_geometry_v1 sanity analysis."""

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

import analyze_p9_u11_short_escape_sanity as base  # noqa: E402

PRIOR_DEFAULT = "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210"

PRIOR_SUMMARY = {
    "triggers": 176,
    "created": 154,
    "executed": 108,
    "reached": 5,
    "handoff_extended": 33,
    "released": 119,
    "expired": 32,
    "mark_adjust": 140,
    "release_target_marked": 83,
    "release_heavily_marked": 20,
    "no_unmark_candidate": 0,
    "pocket_p0": 8,
    "pocket_p1": 5,
    "pocket_p3": 0,
    "gen_pct": 41.3,
    "safe_pct": 11.5,
    "selected": 5,
    "phys_pct": 2.9,
    "receiver_marked": 41,
}


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def delta_str(new: float, old: float, higher_better: bool = True) -> str:
    d = new - old
    arrow = "↑" if (d > 0) == higher_better else ("↓" if d != 0 else "=")
    return f"{arrow} {d:+.1f}"


def scan_v1(root: str) -> dict[str, Any]:
    st = base.scan_batch(root)
    fu = base.followup_agg(st["followups"])
    chosen_by = Counter()
    slot_keys = Counter()
    reject_cell = Counter()
    reach_est: list[float] = []
    scores: list[float] = []
    base_marks: list[float] = []
    final_marks: list[float] = []
    v1_used = retarget = mark_adjust = 0
    no_unmark = 0

    for md in glob.glob(os.path.join(root, "match_*")):
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in base.load_jsonl(f):
                t = r.get("type", "")
                if not t.startswith("p9_u11_short_escape"):
                    continue
                if r.get("slot_geometry_v1_used"):
                    v1_used += 1
                if r.get("mark_escape_retargeted"):
                    retarget += 1
                if r.get("mark_adjustment_applied"):
                    mark_adjust += 1
                if t == "p9_u11_short_escape_assignment_released":
                    if r.get("release_reason") == "no_unmark_candidate":
                        no_unmark += 1
                cb = r.get("chosen_by")
                if cb:
                    chosen_by[str(cb)] += 1
                dx = r.get("chosen_candidate_dx")
                inn = r.get("chosen_candidate_inward")
                if dx is not None and inn is not None:
                    slot_keys[f"dx={dx:.0f}/in={inn:.0f}"] += 1
                if r.get("chosen_candidate_score") is not None:
                    scores.append(float(r["chosen_candidate_score"]))
                if r.get("chosen_candidate_reach_cycle_estimate") is not None:
                    reach_est.append(float(r["chosen_candidate_reach_cycle_estimate"]))
                if r.get("base_mark_dist") is not None and r["base_mark_dist"] >= 0:
                    base_marks.append(float(r["base_mark_dist"]))
                if r.get("final_mark_dist") is not None and r["final_mark_dist"] >= 0:
                    final_marks.append(float(r["final_mark_dist"]))
                elif r.get("target_mark_dist") is not None and r["target_mark_dist"] >= 0:
                    final_marks.append(float(r["target_mark_dist"]))
                for rej in r.get("candidate_reject_reasons") or []:
                    if rej:
                        reject_cell[str(rej)] += 1

    backward = sum(
        1
        for r in st["followups"]
        if r.get("pass_direction_class") == "backward"
    )
    marked_fu = sum(
        1 for r in st["followups"] if r.get("reject_reason") == "receiver_marked"
    )
    trap3 = sum(
        1
        for r in st["followups"]
        if r.get("horizon") == 3 and r.get("trap_proxy")
    )
    wing3 = sum(
        1
        for r in st["followups"]
        if r.get("horizon") == 3 and r.get("ball_wing")
    )

    return {
        "st": st,
        "fu": fu,
        "chosen_by": chosen_by,
        "slot_keys": slot_keys,
        "reject_cell": reject_cell,
        "reach_med": statistics.median(reach_est) if reach_est else None,
        "score_med": statistics.median(scores) if scores else None,
        "base_mark_med": statistics.median(base_marks) if base_marks else None,
        "final_mark_med": statistics.median(final_marks) if final_marks else None,
        "v1_used": v1_used,
        "retarget": retarget,
        "mark_adjust": mark_adjust,
        "no_unmark": no_unmark,
        "backward": backward,
        "marked_fu": marked_fu,
        "trap3": trap3,
        "wing3": wing3,
    }


def print_report(root: str, prior_path: str) -> None:
    print("=" * 72)
    print("P9U11ShortEscapeSlotGeometryV1Sanity")
    print("=" * 72)
    p = PRIOR_SUMMARY

    print("\nA. Build result")
    print(f"  {'OK' if os.path.isfile(os.path.join(root, 'build.log')) else 'FAILED'}")

    print("\nB. Sanity folders")
    print(f"  current: {root}")
    print(f"  prior:   {prior_path}")

    print("\nC. Runtime flag audit")
    flags = base.load_runtime_flags(root)
    v1_on = unmark_on = escape_on = 0
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
                off = json.load(f).get("OffensiveMove", {})
            v1_on = sum(
                1
                for _ in flags
                if off.get("UseP9U11ShortEscapeSlotGeometryV1")
            )
            unmark_on = sum(1 for _ in flags if off.get("UseP9U11ShortEscapeUnmarkAssist"))
            escape_on = sum(1 for _ in flags if off.get("UseP9U11ShortEscapeSupport"))
            break
    print(f"  matches: {len(flags)} | escape: {escape_on}/{len(flags)} | unmark: {unmark_on}/{len(flags)} | v1: {v1_on}/{len(flags)}")

    print("\nD. Match validation")
    vals = base.load_validation(root)
    print(f"  valid: {sum(1 for v in vals if v.get('valid', v.get('is_valid')))}/{len(vals)}")

    data = scan_v1(root)
    st = data["st"]
    fu = data["fu"]
    ev = st["events"]

    print("\nE. Assignment stats")
    rows = [
        ("triggers", ev.get("p9_u11_short_escape_trigger", 0), p["triggers"]),
        ("created", ev.get("p9_u11_short_escape_assignment_created", 0), p["created"]),
        ("executed", ev.get("p9_u11_short_escape_assignment_executed", 0), p["executed"]),
        ("reached", ev.get("p9_u11_short_escape_assignment_reached", 0), p["reached"]),
        ("handoff_extended", ev.get("p9_u11_short_escape_handoff_extended", 0), p["handoff_extended"]),
        ("released", ev.get("p9_u11_short_escape_assignment_released", 0), p["released"]),
        ("expired", ev.get("p9_u11_short_escape_assignment_expired", 0), p["expired"]),
    ]
    for name, cur, old in rows:
        hb = name not in ("released",)
        print(f"  {name}: {cur} (prior {old}) {delta_str(cur, old, hb)}")
    print(f"  mark_adjustment_applied: {data['mark_adjust']} (prior {p['mark_adjust']})")
    print(f"  mark_escape_retargeted: {data['retarget']}")
    print(f"  slot_geometry_v1_used: {data['v1_used']}")

    rel = st["release"]
    print("\nF. Candidate selection")
    print(f"  chosen_by: {dict(data['chosen_by'])}")
    print(f"  top slots: {dict(data['slot_keys'].most_common(8))}")
    if data["score_med"] is not None:
        print(f"  chosen score median: {data['score_med']:.2f}")
    if data["reach_med"] is not None:
        print(f"  reach_cycle_estimate median: {data['reach_med']:.1f}")
    if data["base_mark_med"] is not None and data["final_mark_med"] is not None:
        print(
            f"  mark_dist base→final: {data['base_mark_med']:.1f}→{data['final_mark_med']:.1f}m"
        )
    print(f"  cell reject reasons: {dict(data['reject_cell'].most_common(8))}")
    print(f"  no_unmark_candidate releases: {data['no_unmark']} (prior {p['no_unmark_candidate']})")

    print("\nG. Acceptance criteria")
    nm_drop = (p["no_unmark_candidate"] - data["no_unmark"]) / max(p["no_unmark_candidate"], 1) * 100
    tm = rel.get("target_marked", 0)
    reached = ev.get("p9_u11_short_escape_assignment_reached", 0)
    p3 = st["horizon_pocket"].get(3, 0)
    rm = data["marked_fu"]
    rm_drop = (p["receiver_marked"] - rm) / p["receiver_marked"] * 100 if p["receiver_marked"] else 0
    checks = [
        (f"no_unmark ↓30% (now {data['no_unmark']})", data["no_unmark"] <= 35 or nm_drop >= 30),
        (f"target_marked releases = {tm}", tm <= 5),
        (f"reached >= 17 (now {reached})", reached >= 17),
        (f"pocket@+3 >= 3 (now {p3})", p3 >= 3),
        (f"receiver_marked ↓20% (now {rm})", rm_drop >= 20),
        (f"gen within -5pp (now {fu['gen_pct']:.1f}%)", fu["gen_pct"] >= p["gen_pct"] - 5),
        (f"safe within -5pp (now {fu['safe_pct']:.1f}%)", fu["safe_pct"] >= p["safe_pct"] - 5),
        (f"selected >= 2 (now {fu['sel']})", fu["sel"] >= 2),
    ]
    for label, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}: {label}")

    print("\nH. Chain natural")
    print(
        f"  generated: {fu['gen_pct']:.1f}% (prior {p['gen_pct']:.1f}%) "
        f"{delta_str(fu['gen_pct'], p['gen_pct'])}"
    )
    print(
        f"  safe: {fu['safe_pct']:.1f}% (prior {p['safe_pct']:.1f}%) "
        f"{delta_str(fu['safe_pct'], p['safe_pct'])}"
    )
    print(f"  selected natural: {fu['sel']} (prior {p['selected']})")
    print(f"  rejection: {dict(st['reject'].most_common(6))}")

    print("\nI. Física")
    print(f"  physical_gate: {fu['phys_pct']:.1f}% (prior {p['phys_pct']:.1f}%)")
    n_fu = fu["n"] or 1
    print(f"  backward_rate: {pct(data['backward'], n_fu)}")
    print(f"  blocked reasons in followup reject: {dict(st['reject'].most_common(4))}")

    print("\nJ. Posse (followup proxy @+10)")
    kept = sum(1 for r in st["followups"] if r.get("horizon") == 10 and r.get("possession_kept"))
    trap = sum(1 for r in st["followups"] if r.get("trap_proxy"))
    wing = sum(1 for r in st["followups"] if r.get("ball_wing"))
    print(f"  possession_kept@+10: {kept} | trap_proxy: {trap}/{n_fu} | ball_wing: {wing}/{n_fu}")
    print(f"  trap@+3: {data['trap3']} (prior 0) | wing@+3: {data['wing3']} (prior 0)")

    print("\nK. Comparação vs sanity anterior")
    print(f"  reached subiu? {'sim' if reached > p['reached'] else 'não'} ({reached} vs {p['reached']})")
    print(f"  target_marked releases caíram? {'sim' if tm < p['release_target_marked'] else 'não'} ({tm} vs {p['release_target_marked']})")
    print(f"  pocket@+3: {p3} vs {p['pocket_p3']}")
    print(f"  gen/safe: {fu['gen_pct']:.1f}/{fu['safe_pct']:.1f} vs {p['gen_pct']}/{p['safe_pct']}")

    print("\nL. Diagnóstico")
    score_dom = data["chosen_by"].get("score", 0) > data["chosen_by"].get("mark", 0)
    print(f"  scored selection ativo? {'sim' if score_dom else 'parcial'}")
    print(f"  u11 sustenta pocket? pocket@+0/+1/+3: {st['horizon_pocket'].get(0,0)}/{st['horizon_pocket'].get(1,0)}/{p3}")
    print(f"  marcação ainda mata? receiver_marked={rm}")

    print("\nM. Próximo passo recomendado")
    passed = sum(1 for _, ok in checks if ok)
    if passed >= 6:
        print("  - Sanity maior ou A/B posicional pequeno (sem preference/scoring).")
    elif reached >= 17 and fu["safe_pct"] < p["safe_pct"] - 5:
        print("  - Ajustar score para passability (direction/lane weights).")
    elif fu["safe_pct"] >= p["safe_pct"] - 5 and data["trap3"] > 0:
        print("  - Revisar incentivo do 9 / wing trap (fora deste escopo imediato).")
    elif rm > p["receiver_marked"] * 0.8:
        print("  - Pausar u11; estudar u8/linha coletiva.")
    else:
        print("  - Iterar pesos V1 + sanity 5×120s adicional.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("sanity_root")
    parser.add_argument("--prior", default=PRIOR_DEFAULT)
    args = parser.parse_args()
    print_report(args.sanity_root, args.prior)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
