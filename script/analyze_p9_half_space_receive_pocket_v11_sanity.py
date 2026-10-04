#!/usr/bin/env python3
"""Analyze P9HalfSpaceReceivePocket V1.1 parametric sanity (sections A–L)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    build_possessions,
    discover_matches,
    load_match_bundle,
)

AUDIT_TYPE = "p9_half_space_receive_pocket_audit"

ROUTE_BASELINE = {
    "p9_central_half_space": (21, 488),
    "p9_wing_carrier": (126, 488),
    "pass_to_p9_wing": (19, 488),
    "center_circulation": (227, 488),
}

V1_SKIP_BASELINE = {
    "no_possession": 96,
    "p9_x_out_of_range": 60,
    "move_from_home_too_far": 6,
    "ball_x_out_of_range": 0,
    "p9_not_wide_enough": 0,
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


def skip_counter(audits: list[dict]) -> Counter:
    return Counter(r.get("skip_reason") or "(none)" for r in audits if not r.get("trigger_matched"))


def runtime_flags(root: str) -> dict[str, Any]:
    meta = os.path.join(root, "arm_meta.json")
    if os.path.isfile(meta):
        with open(meta, encoding="utf-8") as f:
            return json.load(f)
    for md in discover_matches(root):
        rs = os.path.join(md, "runtime_settings.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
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
            rows.append(
                {
                    "match": os.path.basename(md),
                    "valid": bool(glob.glob(os.path.join(md, "player_*_decision.jsonl"))),
                }
            )
    return rows


def possession_stats(root: str) -> dict[str, Any]:
    all_poss = []
    shoots = 0
    for md in discover_matches(root):
        bundle = load_match_bundle(md)
        if bundle["kicks"]:
            all_poss.extend(build_possessions(bundle, root))
        shoots += sum(1 for r in load_jsonl(os.path.join(md, "player_09_shoot.jsonl")) if r)
    routes = Counter(p.route_label for p in all_poss)
    outcomes = Counter(p.outcome for p in all_poss)
    n = len(all_poss) or 1
    productive = sum(1 for p in all_poss if p.outcome in ("dangerous", "productive"))
    return {
        "n": len(all_poss),
        "routes": dict(routes),
        "outcomes": dict(outcomes),
        "danger_rate": 100.0 * outcomes.get("dangerous", 0) / n,
        "productive_rate": 100.0 * productive / n,
        "sterile_rate": 100.0 * outcomes.get("sterile", 0) / n,
        "trap_poss": sum(1 for p in all_poss if p.trap),
        "stagnant": sum(1 for p in all_poss if getattr(p, "stagnant", False)),
        "inside30": sum(1 for p in all_poss if p.inside30),
        "courses": sum(1 for p in all_poss if p.courses_pushed),
        "shoots": shoots,
    }


def load_v1_baseline_skips(baseline_root: str) -> Counter:
    if not baseline_root or not os.path.isdir(baseline_root):
        return Counter(V1_SKIP_BASELINE)
    audits = audit_rows(baseline_root)
    if not audits:
        return Counter(V1_SKIP_BASELINE)
    c = skip_counter(audits)
    v1_triggers = sum(1 for r in audits if r.get("trigger_matched"))
    c["_trigger_matched"] = v1_triggers
    c["_reached_pocket"] = sum(1 for r in audits if r.get("reached_pocket"))
    return c


def verdict(audits: list[dict], poss: dict[str, Any]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    hs_recv = sum(
        1
        for r in audits
        if r.get("p9_receives_half_space") or r.get("p9_carrier_after_receive")
    )
    hs_carrier = sum(
        1
        for r in audits
        if r.get("p9_carrier_after_receive")
        or (r.get("trigger_matched") and r.get("target_lane") == "half_space" and r.get("p9_off_ball") is False)
    )
    reached = sum(1 for r in audits if r.get("reached_pocket"))
    triggers = sum(1 for r in audits if r.get("trigger_matched"))

    hs_route = poss["routes"].get("p9_central_half_space", 0)
    receive_or_carrier_hs = max(hs_recv, hs_carrier)

    side_effect = (
        poss["sterile_rate"] > 80
        or poss["trap_poss"] > poss["n"] * 0.35
        or poss["outcomes"].get("bad", 0) > poss["n"] * 0.25
    )

    if (
        triggers >= 30
        and reached >= 5
        and receive_or_carrier_hs >= 5
        and not side_effect
    ):
        return "PASS", ["gates open + pocket reached + half-space receive/carrier volume"]

    if triggers >= 15 and (reached >= 3 or sum(1 for r in audits if r.get("p9_narrowed")) >= 10):
        if receive_or_carrier_hs < 5:
            return "MARGINAL", ["trigger/narrow ok but pass/receive half-space still low"]
        return "MARGINAL", ["partial activation; chain may not use half-space passes"]

    if triggers < 5 or reached == 0:
        reasons.append("trigger/reached still near zero after V1.1 relax")
    if receive_or_carrier_hs < 5:
        reasons.append("pass/receive half-space rare")
    if side_effect:
        reasons.append("side effects on sterile/trap/lost")
    return "FAIL", reasons or ["insufficient activation after param relax"]


def format_report(root: str, baseline_root: str) -> str:
    lines: list[str] = []
    w = lines.append
    audits = audit_rows(root)
    poss = possession_stats(root)
    val = match_validation(root)
    flags = runtime_flags(root)
    v1 = load_v1_baseline_skips(baseline_root)
    skips = skip_counter(audits)
    triggers = [r for r in audits if r.get("trigger_matched")]

    w("=" * 72)
    w("P9HalfSpaceReceivePocket V1.1 Parametric Sanity Report")
    w("=" * 72)
    w("")

    w("## A. Build result")
    bl = os.path.join(root, "build.log")
    w(f"  build_log: {bl}")
    w(f"  exists: {os.path.isfile(bl)}")
    if os.path.isfile(bl):
        with open(bl, encoding="utf-8", errors="replace") as f:
            tail = f.readlines()[-3:]
        w(f"  tail: {''.join(t.strip() + ' ' for t in tail).strip()}")
    w("")

    w("## B. Sanity folders")
    w(f"  root: {root}")
    w(f"  matches: {len(discover_matches(root))}")
    w(f"  v1_baseline: {baseline_root}")
    w("")

    w("## C. Runtime flag audit")
    w(f"  meta: {json.dumps(flags, indent=2)}")
    w("")

    w("## D. Match validation")
    for v in val:
        w(f"  {v.get('match', '?')[:50]} valid={v.get('valid', v.get('ok', '?'))}")
    w("")

    w("## E. Gate comparison (V1 vs V1.1)")
    w(f"  trigger_matched V1: {v1.get('_trigger_matched', 0)} -> V1.1: {len(triggers)}")
    w(f"  reached_pocket V1: {v1.get('_reached_pocket', 0)} -> V1.1: {sum(1 for r in audits if r.get('reached_pocket'))}")
    w("  skip reasons (non-trigger audits):")
    all_keys = set(skips) | set(k for k in v1 if not k.startswith("_"))
    for key in sorted(all_keys, key=lambda k: -(skips.get(k, 0))):
        if key.startswith("_"):
            continue
        v1_n = v1.get(key, V1_SKIP_BASELINE.get(key, 0))
        v11_n = skips.get(key, 0)
        delta = v11_n - v1_n
        w(f"    {key:28s} V1={v1_n:4d}  V1.1={v11_n:4d}  delta={delta:+d}")
    w(f"  possession_grace_active cycles: {sum(1 for r in audits if r.get('possession_grace_active'))}")
    w(f"  probable_possession cycles: {sum(1 for r in audits if r.get('probable_possession'))}")
    w(f"  recent_possession (age logged): {sum(1 for r in audits if isinstance(r.get('recent_possession_age'), int) and r['recent_possession_age'] >= 0)}")
    w("")

    w("## F. Trigger/positioning")
    w(f"  trigger_matched: {len(triggers)}")
    w(f"  trigger_matched_after_relax: {sum(1 for r in audits if r.get('trigger_matched_after_relax'))}")
    w(f"  target_lane half_space: {sum(1 for r in triggers if r.get('target_lane') == 'half_space')}")
    w(f"  p9_was_wide: {sum(1 for r in triggers if r.get('p9_was_wide'))}")
    w(f"  p9_narrowed: {sum(1 for r in triggers if r.get('p9_narrowed'))}")
    w(f"  reached_pocket: {sum(1 for r in audits if r.get('reached_pocket'))}")
    w(f"  target_clamped_by_move_cap: {sum(1 for r in audits if r.get('target_clamped_by_move_cap'))}")
    w(f"  skip_reason_original move_from_home_too_far (saved by clamp): "
      f"{sum(1 for r in audits if r.get('skip_reason_original') == 'move_from_home_too_far' and r.get('trigger_matched'))}")
    move_d = [
        float(r["move_dist_from_home"])
        for r in triggers
        if isinstance(r.get("move_dist_from_home"), (int, float)) and r["move_dist_from_home"] >= 0
    ]
    if move_d:
        w(f"  move_dist_from_home avg: {statistics.mean(move_d):.1f}m med: {statistics.median(move_d):.1f}m max: {max(move_d):.1f}m")
    mark_d = [
        float(r["pocket_mark_dist"])
        for r in triggers
        if isinstance(r.get("pocket_mark_dist"), (int, float)) and r["pocket_mark_dist"] >= 0
    ]
    if mark_d:
        w(f"  pocket_mark_dist avg: {statistics.mean(mark_d):.1f}m")
    w("")

    w("## G. Route impact")
    w(f"  possessions: {poss['n']}")
    for route in ("p9_central_half_space", "p9_wing_carrier", "pass_to_p9_wing", "center_circulation", "other_unknown"):
        cnt = poss["routes"].get(route, 0)
        base_n, base_total = ROUTE_BASELINE.get(route, (0, 488))
        base_pct = 100.0 * base_n / base_total if base_total else 0
        cur_pct = 100.0 * cnt / poss["n"] if poss["n"] else 0
        w(f"  {route:28s} n={cnt:3d} ({cur_pct:.1f}%) baseline={base_n}/{base_total} ({base_pct:.1f}%)")
    w("")

    w("## H. Pass/receive")
    w(f"  pass_to_p9 generated: {sum(1 for r in audits if r.get('pass_to_p9_generated'))}")
    w(f"  pass_to_p9 safe: {sum(1 for r in audits if r.get('pass_to_p9_safe'))}")
    w(f"  pass_to_p9 selected: {sum(1 for r in audits if r.get('pass_to_p9_selected'))}")
    w(f"  p9 receives half-space: {sum(1 for r in audits if r.get('p9_receives_half_space'))}")
    w(f"  p9 receives wing: {sum(1 for r in audits if r.get('p9_receives_wing'))}")
    w(f"  p9 carrier after receive: {sum(1 for r in audits if r.get('p9_carrier_after_receive'))}")
    w("")

    w("## I. Danger/produtividade")
    w(f"  outcomes: {poss['outcomes']}")
    w(f"  dangerous rate: {poss['danger_rate']:.1f}%")
    w(f"  productive rate: {poss['productive_rate']:.1f}%")
    w(f"  sterile rate: {poss['sterile_rate']:.1f}%")
    w(f"  trap possessions: {poss['trap_poss']}")
    w(f"  stagnant: {poss['stagnant']}")
    w(f"  inside30: {poss['inside30']}")
    w(f"  shoots (p9 log): {poss['shoots']}")
    w(f"  courses_pushed: {poss['courses']}")
    w("")

    w("## J. Side effects")
    w(f"  lost/bad outcomes: {poss['outcomes'].get('bad', 0)}")
    w(f"  wing carrier still present: {poss['routes'].get('p9_wing_carrier', 0)}")
    w(f"  center_circulation: {poss['routes'].get('center_circulation', 0)}")
    w("")

    w("## K. Critérios")
    v, reasons = verdict(audits, poss)
    w(f"  VERDICT: {v}")
    for r in reasons:
        w(f"    - {r}")
    w("")

    w("## L. Próximo passo")
    if v == "PASS":
        w("  Rodar sanity maior ou auditar pass generation/score p9 half-space")
    elif v == "MARGINAL":
        w("  Diagnóstico pass_to_p9 half-space generation/score (Chain não usa pocket)")
    elif "gate" in " ".join(reasons).lower() or len(triggers) < 5:
        w("  Pausar feature — gates ainda estreitos mesmo após V1.1")
    else:
        w("  Pausar half-space pocket — side effects ou isolamento do p9")
    w("")
    w("Ref: /tmp/pv_debug/half_space_attack_route_design_dryrun.txt")
    w("Ref: /tmp/pv_debug/attack_route_and_shape_selection_audit.txt")
    w(f"Ref: {baseline_root}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="Sanity batch root")
    ap.add_argument(
        "--baseline",
        default="/tmp/pv_debug/batch_runs/p9_half_space_receive_pocket_sanity_20260701_201734",
        help="V1 sanity batch for gate comparison",
    )
    args = ap.parse_args()
    print(format_report(args.root, args.baseline))


if __name__ == "__main__":
    main()
