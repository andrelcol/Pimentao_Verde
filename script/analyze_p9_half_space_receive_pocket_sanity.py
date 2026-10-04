#!/usr/bin/env python3
"""Analyze P9HalfSpaceReceivePocket sanity (sections A–L)."""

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

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
)

AUDIT_TYPE = "p9_half_space_receive_pocket_audit"
FOLLOWUP_TYPE = "p9_half_space_receive_pocket_followup"

ROUTE_BASELINE = {
    "p9_central_half_space": (21, 488),
    "p9_wing_carrier": (126, 488),
    "pass_to_p9_wing": (19, 488),
    "center_circulation": (227, 488),
}

ANCHOR_DANGER = {
    "p9_central_half_space": 19.0,
    "p9_wing_carrier": 8.7,
    "pass_to_p9_wing": 5.3,
}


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


def audit_rows(root: str) -> list[dict]:
    out: list[dict] = []
    for md in discover_matches(root):
        out.extend(
            r
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
            if r.get("type") == AUDIT_TYPE
        )
    return out


def runtime_flags(root: str) -> dict[str, Any]:
    for md in discover_matches(root):
        for name in ("runtime_settings.json", "arm_meta.json"):
            p = os.path.join(root if name == "arm_meta.json" else md, name)
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    return json.load(f)
    meta = os.path.join(root, "arm_meta.json")
    if os.path.isfile(meta):
        with open(meta, encoding="utf-8") as f:
            return json.load(f)
    return {}


def match_validation(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in discover_matches(root):
        vf = os.path.join(md, "archive_validation.json")
        if os.path.isfile(vf):
            with open(vf, encoding="utf-8") as f:
                rows.append({"match": os.path.basename(md), **json.load(f)})
        else:
            rows.append({"match": os.path.basename(md), "valid": bool(glob.glob(os.path.join(md, "player_*_decision.jsonl")))})
    return rows


def possession_stats(root: str) -> dict[str, Any]:
    all_poss = []
    for md in discover_matches(root):
        bundle = load_match_bundle(md)
        if bundle["kicks"]:
            all_poss.extend(build_possessions(bundle, root))
    routes = Counter(p.route_label for p in all_poss)
    outcomes = Counter(p.outcome for p in all_poss)
    n = len(all_poss) or 1
    return {
        "n": len(all_poss),
        "routes": dict(routes),
        "outcomes": dict(outcomes),
        "danger_rate": pct_f(outcomes.get("dangerous", 0), len(all_poss)),
        "sterile_rate": pct_f(outcomes.get("sterile", 0), len(all_poss)),
        "trap_poss": sum(1 for p in all_poss if p.trap),
        "inside30": sum(1 for p in all_poss if p.inside30),
        "courses": sum(1 for p in all_poss if p.courses_pushed),
    }


def verdict(stats: dict[str, Any], audits: list[dict], poss: dict[str, Any]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    hs_n = poss["routes"].get("p9_central_half_space", 0)
    hs_recv = sum(1 for r in audits if r.get("p9_receives_half_space") or r.get("p9_carrier_after_receive"))
    reached = sum(1 for r in audits if r.get("reached_pocket"))
    triggers = sum(1 for r in audits if r.get("trigger_matched"))

    if reached >= 10 and hs_recv >= 10 and hs_n >= 3:
        if poss["danger_rate"] >= ANCHOR_DANGER["p9_wing_carrier"] - 2:
            return "PASS", ["hs volume + receive events + danger not worse"]
    if triggers >= 50 and reached >= 5:
        return "MARGINAL", ["triggers ok but hs route volume or receive still low"]
    if triggers < 20 or reached == 0:
        reasons.append("p9 not reaching half-space pocket")
    if hs_recv < 5:
        reasons.append("pass/receive half-space rare")
    if poss["sterile_rate"] > 75:
        reasons.append("sterile high")
    return "FAIL", reasons or ["insufficient half-space route increase"]


def format_report(root: str) -> str:
    lines: list[str] = []
    w = lines.append
    audits = audit_rows(root)
    poss = possession_stats(root)
    val = match_validation(root)
    flags = runtime_flags(root)

    w("=" * 72)
    w("P9HalfSpaceReceivePocket Sanity Report")
    w("=" * 72)
    w("")
    w("## A. Build result")
    bl = os.path.join(root, "build.log")
    w(f"  build_log: {bl}")
    w(f"  exists: {os.path.isfile(bl)}")
    w("")
    w("## B. Sanity folders")
    w(f"  root: {root}")
    w(f"  matches: {len(discover_matches(root))}")
    w("")
    w("## C. Runtime flag audit")
    w(f"  meta: {flags}")
    w("")
    w("## D. Match validation")
    for v in val:
        w(f"  {v.get('match', '?')[:50]} valid={v.get('valid', v.get('ok', '?'))}")
    w("")
    w("## E. Trigger/positioning")
    triggers = [r for r in audits if r.get("trigger_matched")]
    w(f"  trigger_matched: {len(triggers)}")
    w(f"  skip_reasons: {dict(Counter(r.get('skip_reason', '') for r in audits).most_common(8))}")
    w(f"  target_lane half_space: {sum(1 for r in triggers if r.get('target_lane') == 'half_space')}")
    move_d = [float(r["move_dist_from_home"]) for r in triggers if isinstance(r.get("move_dist_from_home"), (int, float)) and r["move_dist_from_home"] >= 0]
    if move_d:
        w(f"  move_dist_from_home avg: {statistics.mean(move_d):.1f}m med: {statistics.median(move_d):.1f}m")
    w(f"  p9_was_wide: {sum(1 for r in triggers if r.get('p9_was_wide'))}")
    w(f"  p9_narrowed: {sum(1 for r in triggers if r.get('p9_narrowed'))}")
    w(f"  reached_pocket: {sum(1 for r in audits if r.get('reached_pocket'))}")
    mark_d = [float(r["pocket_mark_dist"]) for r in triggers if isinstance(r.get("pocket_mark_dist"), (int, float)) and r["pocket_mark_dist"] >= 0]
    if mark_d:
        w(f"  pocket_mark_dist avg: {statistics.mean(mark_d):.1f}m")
    w("")
    w("## F. Route impact")
    w(f"  possessions: {poss['n']}")
    for route in ("p9_central_half_space", "p9_wing_carrier", "pass_to_p9_wing", "center_circulation", "other_unknown"):
        cnt = poss["routes"].get(route, 0)
        base_n, base_total = ROUTE_BASELINE.get(route, (0, 488))
        base_pct = 100.0 * base_n / base_total if base_total else 0
        cur_pct = 100.0 * cnt / poss["n"] if poss["n"] else 0
        w(f"  {route:28s} n={cnt:3d} ({cur_pct:.1f}%) baseline={base_n}/{base_total} ({base_pct:.1f}%)")
    w("")
    w("## G. Pass/receive")
    w(f"  pass_to_p9 generated: {sum(1 for r in audits if r.get('pass_to_p9_generated'))}")
    w(f"  pass_to_p9 safe: {sum(1 for r in audits if r.get('pass_to_p9_safe'))}")
    w(f"  pass_to_p9 selected: {sum(1 for r in audits if r.get('pass_to_p9_selected'))}")
    w(f"  p9 receives half-space: {sum(1 for r in audits if r.get('p9_receives_half_space'))}")
    w(f"  p9 receives wing: {sum(1 for r in audits if r.get('p9_receives_wing'))}")
    w(f"  p9 carrier after receive: {sum(1 for r in audits if r.get('p9_carrier_after_receive'))}")
    w("")
    w("## H. Danger/produtividade")
    w(f"  outcomes: {poss['outcomes']}")
    w(f"  dangerous rate: {poss['danger_rate']:.1f}%")
    w(f"  sterile rate: {poss['sterile_rate']:.1f}%")
    w(f"  trap possessions: {poss['trap_poss']}")
    w(f"  inside30: {poss['inside30']}")
    w(f"  courses_pushed: {poss['courses']}")
    w("")
    w("## I. Shape (proxy)")
    w("  u10/u8/u7 shape audit deferred — check route possession logs if batch archives present")
    w("")
    w("## J. Side effects")
    w(f"  lost/bad outcomes: {poss['outcomes'].get('bad', 0)}")
    w(f"  wing carrier still present: {poss['routes'].get('p9_wing_carrier', 0)}")
    w("")
    w("## K. Critérios")
    v, reasons = verdict({}, audits, poss)
    w(f"  VERDICT: {v}")
    for r in reasons:
        w(f"    - {r}")
    w("")
    w("## L. Próximo passo")
    if v == "PASS":
        w("  Small A/B or separate u10 connector sanity")
    elif v == "MARGINAL":
        w("  Tune pocket params / extend sample; audit pass generation for p9 half-space")
    else:
        w("  Do not insist on p9 half-space pocket; try next route in ranking")
    w("")
    w("Ref: /tmp/pv_debug/half_space_attack_route_design_dryrun.txt")
    w("Ref: docs/game_analysis/attack_route_and_shape_selection_audit.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="Sanity batch root")
    args = ap.parse_args()
    print(format_report(args.root))


if __name__ == "__main__":
    main()
