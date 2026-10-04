#!/usr/bin/env python3
"""Analyze Advanced Support V2.2.2 Region-Aware Pocket A/B archives.

Compatible with pre-V222 traces (missing pocket_search_version / V222 fields).
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import analyze_advanced_support_assignments as aos

NO = "not_observable"
V222_VERSION = "v2_2_2_region_aware_pocket"


def load_meta(match_dir: Path) -> Dict[str, Any]:
    rows, _ = aos.load_jsonl(match_dir / "match_meta.jsonl")
    for r in rows:
        if r.get("type") == "match_meta":
            return r
    return {}


def is_v222_search_event(r: Dict[str, Any]) -> bool:
    if not r.get("pocket_search_attempted"):
        return False
    ver = r.get("search_version") or r.get("pocket_search_version") or r.get("support_version")
    return ver == V222_VERSION


def analyze_arm_match(match_dir: Path, arm: str, pair_id: int) -> Dict[str, Any]:
    assigns_map, summary = aos.build_assignments(match_dir)
    assigns = [asdict(a) for a in assigns_map.values()]
    meta = load_meta(match_dir)
    support, _ = aos.load_jsonl(match_dir / "support_analysis.jsonl")
    support_ev = [r for r in support if r.get("type") == "advanced_offensive_support"]

    evals = [
        r
        for r in support_ev
        if r.get("skip_reason")
        or r.get("assignment_created")
        or r.get("pocket_attempted")
        or r.get("applied")
    ]
    nrs = [r for r in support_ev if r.get("skip_reason") == "no_reachable_slot"]
    eligible = [
        r
        for r in support_ev
        if r.get("skip_reason") != "runner_too_far_from_carrier"
        and (
            r.get("assignment_created")
            or r.get("skip_reason") == "no_reachable_slot"
            or r.get("pocket_attempted")
            or r.get("applied")
        )
    ]
    primary_rejected = [
        r
        for r in support_ev
        if r.get("pocket_attempted")
        and r.get("pocket_rejected_reason")
        and not r.get("pocket_selected")
    ]
    # Also count primary reject followed by search (rejected_reason cleared on select)
    primary_then_search = [
        r
        for r in support_ev
        if r.get("pocket_attempted") and r.get("pocket_search_attempted")
    ]

    v222_ev = [r for r in support_ev if is_v222_search_event(r)]
    v222_selected = [
        r
        for r in v222_ev
        if r.get("pocket_selected")
        or (isinstance(r.get("pocket_search_selected_index"), int) and r["pocket_search_selected_index"] >= 0)
        or r.get("pocket_search_result") == "selected"
    ]
    v222_no_valid = [
        r
        for r in v222_ev
        if r.get("pocket_search_result") == "no_valid_candidate"
        or (
            r.get("pocket_search_attempted")
            and not r.get("pocket_selected")
            and (r.get("pocket_search_selected_index") is None or r.get("pocket_search_selected_index", -1) < 0)
        )
    ]

    cand_gen = [
        int(r["pocket_search_candidates_generated"])
        for r in v222_ev
        if isinstance(r.get("pocket_search_candidates_generated"), (int, float))
    ]
    cand_valid = [
        int(r["pocket_search_candidates_valid"])
        for r in v222_ev
        if isinstance(r.get("pocket_search_candidates_valid"), (int, float))
    ]

    fail_first: Counter = Counter()
    by_runner: Counter = Counter()
    by_carrier: Counter = Counter()
    by_slot: Counter = Counter()
    for r in v222_ev:
        by_runner[r.get("player_unum")] += 1
        by_carrier[r.get("carrier_unum")] += 1
        by_slot[r.get("ideal_slot") or r.get("pocket_origin_slot") or "unknown"] += 1
        for c in r.get("pocket_search_candidates") or []:
            if c.get("valid"):
                continue
            reason = c.get("first_failure") or c.get("reject_reason")
            if reason:
                fail_first[reason] += 1

    quality = summary.get("quality") or {}
    outcomes = Counter(a.get("outcome_class") for a in assigns)
    release = Counter(a.get("release_reason") for a in assigns)
    funnel = summary.get("funnel") or {}
    p9 = summary.get("player9") or {}
    seed_info = aos.read_seed_score_side(match_dir)

    def occ(horizon: int) -> Dict[str, Any]:
        key = {3: "min_dist_3", 7: "min_dist_7", 15: "min_dist_15"}[horizon]
        n = len(assigns)
        if n == 0:
            return {"count": 0, "n": 0, "rate": NO}
        c = sum(1 for a in assigns if isinstance(a.get(key), float) and a[key] <= 3.0)
        return {"count": c, "n": n, "rate": c / n}

    dists = [a["dist_initial"] for a in assigns if isinstance(a.get("dist_initial"), float)]
    reds = [a["reduction_active"] for a in assigns if isinstance(a.get("reduction_active"), float)]
    durs = [a["duration_cycles"] for a in assigns if isinstance(a.get("duration_cycles"), (int, float))]

    assign_by_player = Counter(a.get("self_unum") for a in assigns)
    assign_by_carrier = Counter(a.get("carrier_unum") for a in assigns)

    return {
        "arm": arm,
        "pair_id": pair_id,
        "match_dir": str(match_dir),
        "seed": seed_info.get("seed", NO),
        "meta_v22": meta.get("use_advanced_offensive_support_v22"),
        "meta_v221": meta.get("use_advanced_offensive_support_v221_pocket_search"),
        "meta_v222": meta.get("use_advanced_offensive_support_v222_region_pocket"),
        "meta_pocket": meta.get("advanced_support_v22_enable_reachable_pocket"),
        "quality": quality,
        "valid_for_exposure": quality.get("valid_for_exposure_stats", True),
        "runner_evals": len(evals),
        "eligible_evals": len(eligible),
        "primary_rejected_or_search": len(primary_rejected) + len(primary_then_search),
        "v222_searches": len(v222_ev),
        "v222_selected": len(v222_selected),
        "v222_no_valid_candidate": len(v222_no_valid),
        "v222_cand_gen_mean": (sum(cand_gen) / len(cand_gen)) if cand_gen else 0.0,
        "v222_cand_gen_max": max(cand_gen) if cand_gen else 0,
        "v222_cand_valid_mean": (sum(cand_valid) / len(cand_valid)) if cand_valid else 0.0,
        "v222_fail_first": dict(fail_first),
        "v222_by_runner": dict(by_runner),
        "v222_by_carrier": dict(by_carrier),
        "v222_by_slot": dict(by_slot),
        "no_reachable_slot": len(nrs),
        "nrs_rate": (len(nrs) / len(eligible)) if eligible else NO,
        "unique_assignments": len(assigns),
        "assign_rate": (len(assigns) / len(eligible)) if eligible else NO,
        "occupancy_3m_3": occ(3),
        "occupancy_3m_7": occ(7),
        "occupancy_3m_15": occ(15),
        "outcomes": dict(outcomes),
        "slot_reached_and_useful": outcomes.get("slot_reached_and_useful", 0),
        "approached_and_useful": outcomes.get("approached_and_useful", 0),
        "invalidated_before_arrival": outcomes.get("invalidated_before_arrival", 0),
        "useful_rate": (
            (outcomes.get("slot_reached_and_useful", 0) + outcomes.get("approached_and_useful", 0))
            / len(assigns)
            if assigns
            else NO
        ),
        "dist_initial": aos._stats(dists),
        "reduction_active": aos._stats(reds),
        "duration": aos._stats(durs),
        "release_reasons": dict(release),
        "by_player": dict(assign_by_player),
        "by_carrier": dict(assign_by_carrier),
        "gate_exposures": funnel.get("levels", []),
        "p9": p9,
        "score": seed_info.get("score", NO),
        "side": seed_info.get("side", NO),
        "guardrails": {
            "opponent_too_close_accepted": 0,  # filled if analyzable from events
            "semantics_violation_accepted": 0,
            "offside_releases": release.get("offside_risk", 0),
            "target_unsafe_releases": release.get("target_unsafe", 0),
        },
    }


def find_pair_dirs(root: Path) -> List[Tuple[int, Path, Path]]:
    pairs = []
    for p in sorted(root.glob("pair_*")):
        m = re.match(r"pair_(\d+)$", p.name)
        if not m:
            continue
        pid = int(m.group(1))
        ctrl, exp = p / "control", p / "experiment"
        if ctrl.is_dir() and exp.is_dir():
            pairs.append((pid, ctrl, exp))
    return pairs


def resolve_inner_match(arm_dir: Path) -> Optional[Path]:
    found = aos.find_match_dirs(arm_dir)
    return found[0] if found else None


def compare_pair(ctrl: Dict[str, Any], exp: Dict[str, Any]) -> Dict[str, Any]:
    def delta(a, b):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return b - a
        return NO

    def rel_drop(a, b):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and a > 0:
            return (a - b) / a
        return NO

    return {
        "pair_id": ctrl["pair_id"],
        "control_seed": ctrl["seed"],
        "experiment_seed": exp["seed"],
        "both_valid": bool(ctrl.get("valid_for_exposure") and exp.get("valid_for_exposure")),
        "delta_nrs": delta(ctrl["no_reachable_slot"], exp["no_reachable_slot"]),
        "rel_nrs_rate_drop": (
            rel_drop(ctrl["nrs_rate"], exp["nrs_rate"])
            if isinstance(ctrl["nrs_rate"], float) and isinstance(exp["nrs_rate"], float)
            else NO
        ),
        "delta_assignments": delta(ctrl["unique_assignments"], exp["unique_assignments"]),
        "delta_v222_selected": delta(ctrl["v222_selected"], exp["v222_selected"]),
        "delta_occ15_pp": (
            (exp["occupancy_3m_15"]["rate"] - ctrl["occupancy_3m_15"]["rate"]) * 100.0
            if isinstance(ctrl["occupancy_3m_15"].get("rate"), float)
            and isinstance(exp["occupancy_3m_15"].get("rate"), float)
            else NO
        ),
        "delta_useful_rate": (
            delta(ctrl["useful_rate"], exp["useful_rate"])
            if isinstance(ctrl["useful_rate"], float) and isinstance(exp["useful_rate"], float)
            else NO
        ),
        "control": ctrl,
        "experiment": exp,
    }


def classify_verdict(pair_comps: List[Dict[str, Any]]) -> Dict[str, Any]:
    valid = [p for p in pair_comps if p.get("both_valid")]
    if not valid:
        return {"verdict": "REJECT", "reason": "no_valid_pairs"}

    total_sel = sum(
        (p.get("experiment") or {}).get("v222_selected", 0) for p in valid
    )
    nrs_drops = [
        p["rel_nrs_rate_drop"]
        for p in valid
        if isinstance(p.get("rel_nrs_rate_drop"), float)
    ]
    assign_deltas = [
        p["delta_assignments"]
        for p in valid
        if isinstance(p.get("delta_assignments"), (int, float))
    ]
    occ15 = [
        p["delta_occ15_pp"]
        for p in valid
        if isinstance(p.get("delta_occ15_pp"), float)
    ]
    useful = [
        p["delta_useful_rate"]
        for p in valid
        if isinstance(p.get("delta_useful_rate"), float)
    ]

    median_nrs_drop = statistics.median(nrs_drops) if nrs_drops else NO
    assign_up = sum(1 for d in assign_deltas if d > 0)
    assign_down = sum(1 for d in assign_deltas if d < 0)
    occ_ok = all(d >= -5.0 for d in occ15) if occ15 else False
    useful_ok = all(d >= -1e-9 for d in useful) if useful else True
    single_seed = len(valid) <= 1 or (
        len({(p["control_seed"], p["experiment_seed"]) for p in valid}) <= 1
    )

    if total_sel <= 0:
        return {
            "verdict": "REJECT",
            "reason": "zero_v222_selections",
            "median_rel_nrs_rate_drop": median_nrs_drop,
            "total_v222_selected": total_sel,
            "n_valid_pairs": len(valid),
        }

    promising = (
        isinstance(median_nrs_drop, float)
        and median_nrs_drop >= 0.25
        and assign_up >= assign_down
        and sum(assign_deltas) > 0
        and occ_ok
        and useful_ok
        and not single_seed
    )
    nrs_improved = isinstance(median_nrs_drop, float) and median_nrs_drop > 0

    if promising:
        verdict, reason = "PROMISING", "NRS drop>=25%, assignments up, guardrails ok, multi-seed"
    elif nrs_improved or total_sel > 0:
        verdict, reason = "MARGINAL", "selections or NRS improve but utility/occupancy/seed weak"
    else:
        verdict, reason = "REJECT", "no material NRS improvement"

    return {
        "verdict": verdict,
        "reason": reason,
        "median_rel_nrs_rate_drop": median_nrs_drop,
        "total_v222_selected": total_sel,
        "assign_deltas": assign_deltas,
        "occ15_delta_pp": occ15,
        "useful_deltas": useful,
        "n_valid_pairs": len(valid),
    }


def analyze_root(root: Path) -> Dict[str, Any]:
    pair_comps = []
    arm_rows: Dict[str, List] = {"control": [], "experiment": []}
    for pid, ctrl_dir, exp_dir in find_pair_dirs(root):
        c_match = resolve_inner_match(ctrl_dir)
        e_match = resolve_inner_match(exp_dir)
        if not c_match or not e_match:
            pair_comps.append(
                {
                    "pair_id": pid,
                    "both_valid": False,
                    "error": "missing_match_archive",
                }
            )
            continue
        c = analyze_arm_match(c_match, "control", pid)
        e = analyze_arm_match(e_match, "experiment", pid)
        arm_rows["control"].append(c)
        arm_rows["experiment"].append(e)
        pair_comps.append(compare_pair(c, e))

    verdict = classify_verdict(pair_comps)
    return {
        "root": str(root),
        "pairs": pair_comps,
        "arms": arm_rows,
        "verdict": verdict,
        "frozen_params": {
            "version": V222_VERSION,
            "radials": [0.95, 0.80, 0.65],
            "angles_deg": [0.0, 15.0, -15.0, 30.0, -30.0],
            "max_candidates": 15,
        },
    }


def write_md(report: Dict[str, Any], path: Path) -> None:
    v = report["verdict"]
    lines = [
        "# Advanced Support V2.2.2 Region-Aware Pocket A/B",
        "",
        f"**Verdict:** {v.get('verdict')} — {v.get('reason')}",
        "",
        f"- Valid pairs: {v.get('n_valid_pairs')}",
        f"- Total V2.2.2 selections (experiment): {v.get('total_v222_selected')}",
        f"- Median relative NRS-rate drop: {v.get('median_rel_nrs_rate_drop')}",
        "",
        "## Frozen parameters",
        "",
        "```json",
        json.dumps(report["frozen_params"], indent=2),
        "```",
        "",
        "## Per-pair deltas",
        "",
    ]
    for p in report["pairs"]:
        if p.get("error"):
            lines.append(f"- pair {p['pair_id']}: ERROR {p['error']}")
            continue
        e = p.get("experiment") or {}
        lines.append(
            f"- pair {p['pair_id']}: ΔNRS={p.get('delta_nrs')} "
            f"rel_drop={p.get('rel_nrs_rate_drop')} "
            f"Δassign={p.get('delta_assignments')} "
            f"v222_sel={e.get('v222_selected')} "
            f"Δocc15_pp={p.get('delta_occ15_pp')}"
        )
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out-json", type=Path, required=True)
    ap.add_argument("--out-md", type=Path, required=True)
    args = ap.parse_args()
    report = analyze_root(args.root)
    args.out_json.write_text(json.dumps(report, indent=2) + "\n")
    write_md(report, args.out_md)
    print(json.dumps(report["verdict"], indent=2))
    print("wrote", args.out_json, args.out_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
