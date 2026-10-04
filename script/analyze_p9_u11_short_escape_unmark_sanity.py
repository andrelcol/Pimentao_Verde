#!/usr/bin/env python3
"""P9 u11 short escape unmark assist sanity — compare vs prior positional sanity."""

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
    "pocket_p0": 8,
    "pocket_p1": 5,
    "pocket_p3": 0,
    "gen_pct": 41.3,
    "safe_pct": 11.5,
    "selected": 5,
    "phys_pct": 2.9,
}


def scan_extended(root: str) -> dict[str, Any]:
    st = base.scan_batch(root)
    retarget = suppressed = 0
    base_marks: list[float] = []
    final_marks: list[float] = []
    for md in glob.glob(os.path.join(root, "match_*")):
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in base.load_jsonl(f):
                t = r.get("type", "")
                if r.get("mark_escape_retargeted"):
                    retarget += 1
                if r.get("release_suppressed_target_marked"):
                    suppressed += 1
                if t.startswith("p9_u11_short_escape") and r.get("base_mark_dist") is not None:
                    base_marks.append(float(r["base_mark_dist"]))
                if t.startswith("p9_u11_short_escape") and r.get("target_mark_dist") is not None:
                    final_marks.append(float(r["target_mark_dist"]))
    st["mark_escape_retargeted"] = retarget
    st["release_suppressed"] = suppressed
    st["base_mark_median"] = statistics.median(base_marks) if base_marks else None
    st["final_mark_median"] = statistics.median(final_marks) if final_marks else None
    return st


def delta_str(new: float, old: float, higher_better: bool = True) -> str:
    d = new - old
    arrow = "↑" if (d > 0) == higher_better else ("↓" if d != 0 else "=")
    return f"{arrow} {d:+.1f}"


def print_report(root: str, prior_path: str) -> None:
    print("=" * 72)
    print("P9U11ShortEscapeUnmarkSanity")
    print("=" * 72)

    build_ok = os.path.isfile(os.path.join(root, "build.log"))
    print("\nA. Build result")
    print(f"  {'OK' if build_ok else 'FAILED'}")

    print("\nB. Sanity folders")
    print(f"  current: {root}")
    print(f"  prior:   {prior_path}")

    print("\nC. Runtime flag audit")
    flags = base.load_runtime_flags(root)
    if flags:
        for md in sorted(glob.glob(os.path.join(root, "match_*"))):
            rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
            if os.path.isfile(rs):
                with open(rs, encoding="utf-8") as f:
                    off = json.load(f).get("OffensiveMove", {})
                for item in flags:
                    item["u11_unmark"] = off.get("UseP9U11ShortEscapeUnmarkAssist")
                break
        unmark_on = sum(1 for f in flags if f.get("u11_unmark") is True)
        print(f"  matches: {len(flags)} | u11_escape: {sum(1 for f in flags if f.get('u11_escape'))}/{len(flags)}")
        print(f"  unmark: {unmark_on}/{len(flags)}")
        print(f"  preference/presupport_u10: {sum(1 for f in flags if f.get('preference') or f.get('presupport_u10'))}")

    print("\nD. Match validation")
    vals = base.load_validation(root)
    print(f"  valid: {sum(1 for v in vals if v.get('valid', v.get('is_valid')))}/{len(vals)}")

    st = scan_extended(root)
    fu = base.followup_agg(st["followups"])
    p = PRIOR_SUMMARY
    mark_adjust = sum(
        1
        for md in glob.glob(os.path.join(root, "match_*"))
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True)
        for r in base.load_jsonl(f)
        if r.get("type") == "p9_u11_short_escape_assignment_created"
        and r.get("mark_adjustment_applied")
    )

    print("\nE. Assignment stats")
    ev = st["events"]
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
        hb = name != "released"
        print(f"  {name}: {cur} (prior {old}) {delta_str(cur, old, hb)}")

    print(f"  mark_adjustment_applied: {mark_adjust} (prior {p['mark_adjust']})")
    print(f"  mark_escape_retargeted: {st['mark_escape_retargeted']}")
    print(f"  release_suppressed_target_marked: {st['release_suppressed']}")

    rel = st["release"]
    print("\nF. Marcação")
    tm = rel.get("target_marked", 0)
    th = rel.get("target_heavily_marked", 0)
    print(f"  releases target_marked: {tm} (prior {p['release_target_marked']}) {delta_str(p['release_target_marked'], tm)}")
    print(f"  releases heavily_marked: {th} (prior {p['release_heavily_marked']}) {delta_str(p['release_heavily_marked'], th)}")
    if st["base_mark_median"] is not None and st["final_mark_median"] is not None:
        print(
            f"  mark_dist median base→final: {st['base_mark_median']:.1f}→{st['final_mark_median']:.1f}m"
        )
    for h in (0, 1, 3):
        marks = st["horizon_mark"].get(h, [])
        print(
            f"  pocket@+{h}: {st['horizon_pocket'].get(h, 0)} (prior {p.get(f'pocket_p{h}', 0)}) "
            f"{delta_str(st['horizon_pocket'].get(h, 0), p.get(f'pocket_p{h}', 0))}"
            + (f" | med_mark={statistics.median(marks):.1f}m" if marks else "")
        )

    print("\nG. Chain natural")
    print(
        f"  generated: {fu['gen_pct']:.1f}% (prior {p['gen_pct']:.1f}%) "
        f"{delta_str(fu['gen_pct'], p['gen_pct'])}"
    )
    print(
        f"  safe: {fu['safe_pct']:.1f}% (prior {p['safe_pct']:.1f}%) "
        f"{delta_str(fu['safe_pct'], p['safe_pct'])}"
    )
    print(f"  selected natural: {fu['sel']} (prior {p['selected']}) {delta_str(fu['sel'], p['selected'])}")
    if st["reject"]:
        print(f"  rejection: {dict(st['reject'].most_common(6))}")

    print("\nH. Física")
    print(
        f"  physical_gate: {fu['phys_pct']:.1f}% (prior {p['phys_pct']:.1f}%) "
        f"{delta_str(fu['phys_pct'], p['phys_pct'])}"
    )
    if fu["gen"]:
        print(f"  backward (of gen): {100.0*fu['backward']/fu['gen']:.1f}%")

    print("\nI. Posse (follow-up proxy)")
    if st["followups"]:
        poss = sum(1 for r in st["followups"] if r.get("possession_kept"))
        trap = sum(1 for r in st["followups"] if r.get("trap_proxy"))
        wing = sum(1 for r in st["followups"] if r.get("ball_wing"))
        print(f"  possession_kept: {base.pct(poss, len(st['followups']))}")
        print(f"  trap_proxy@horizon: {base.pct(trap, len(st['followups']))}")
        print(f"  ball_wing: {base.pct(wing, len(st['followups']))}")

    print("\nJ. Comparação vs sanity anterior")
    reached_up = ev.get("p9_u11_short_escape_assignment_reached", 0) > p["reached"]
    rel_down = ev.get("p9_u11_short_escape_assignment_released", 0) < p["released"]
    pocket3 = st["horizon_pocket"].get(3, 0) > p["pocket_p3"]
    print(f"  reached subiu? {'sim' if reached_up else 'não'}")
    print(f"  releases marcação caíram? {'sim' if rel_down else 'não'}")
    print(f"  pocket@+3 apareceu? {'sim' if pocket3 else 'não'} ({st['horizon_pocket'].get(3, 0)} vs {p['pocket_p3']})")
    print(f"  gen/safe: {delta_str(fu['gen_pct'], p['gen_pct'])} / {delta_str(fu['safe_pct'], p['safe_pct'])}")

    print("\nK. Diagnóstico")
    if rel_down and (reached_up or pocket3):
        print("  unmark assist melhorou sustentação/marcação parcialmente.")
    elif fu["safe_pct"] >= p["safe_pct"]:
        print("  Chain mantém/melhora safe; foco em reached/pocket.")
    else:
        print("  unmark assist insuficiente — marcação ainda domina.")
    if fu["sel"] > 0:
        print("  Chain usa u11 naturalmente — sem scoring.")

    print("\nL. Próximo passo recomendado")
    if fu["safe_pct"] >= 15 and reached_up:
        print("  - Sanity maior ou A/B posicional pequeno (sem preferência).")
    elif reached_up and fu["safe_pct"] < p["safe_pct"]:
        print("  - Revisar geometria do slot (reached↑ safe↓).")
    elif rel_down:
        print("  - Iterar unmark/scape; ampliar batch.")
    else:
        print("  - Pausar u11 slot; olhar u8/linha coletiva ou drible lateral p9.")
    print("  - Não ativar preferência/scoring.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("sanity_root")
    parser.add_argument("--prior", default=PRIOR_DEFAULT)
    args = parser.parse_args()
    print_report(args.sanity_root, args.prior)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
