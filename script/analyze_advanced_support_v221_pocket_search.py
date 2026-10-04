#!/usr/bin/env python3
"""Analyze Advanced Support V2.2.1 reachable-pocket-search A/B archives.

Compatible with pre-V221 traces (missing pocket_search_* fields → treated as zero /
legacy control path).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import analyze_advanced_support_assignments as aos

NO = "not_observable"

V221_ANGLES = [0.0, 15.0, -15.0, 30.0, -30.0]
V221_RADIALS = [1.0, 0.85, 0.70]


def attack_lane(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def preserves_semantics(ideal_slot: str, carrier_y: float, pos_y: float) -> bool:
    lane = attack_lane(pos_y)
    sgn = 1.0 if carrier_y >= 0.0 else -1.0
    if ideal_slot == "central_ahead":
        return lane == "center"
    if ideal_slot == "opposite_half_space_ahead":
        return lane == "half_space" and pos_y * sgn < -1e-6
    return lane == "half_space" and pos_y * sgn > 1e-6


def rotate_scale(dx: float, dy: float, angle_deg: float, radial: float) -> Tuple[float, float]:
    rad = angle_deg * math.pi / 180.0
    c, s = math.cos(rad), math.sin(rad)
    return (dx * c - dy * s) * radial, (dx * s + dy * c) * radial


def generate_alt_offsets(max_cands: int = 15) -> List[Tuple[int, float, float]]:
    """Deterministic generation order matching C++ (skip exact primary 0°/1.0)."""
    out: List[Tuple[int, float, float]] = []
    idx = 0
    for radial in V221_RADIALS:
        for angle in V221_ANGLES:
            if abs(radial - 1.0) < 1e-12 and abs(angle) < 1e-12:
                continue
            if len(out) >= max_cands:
                return out
            out.append((idx, angle, radial))
            idx += 1
    return out


def select_best_candidate(
    cands: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Tie-break: min dist_to_ideal, then min runner_target_dist, then index."""
    valid = [c for c in cands if c.get("valid")]
    if not valid:
        return None
    valid.sort(
        key=lambda c: (
            float(c["dist_to_ideal"]),
            float(c["runner_target_dist"]),
            int(c["index"]),
        )
    )
    return valid[0]


def load_meta(match_dir: Path) -> Dict[str, Any]:
    rows, _ = aos.load_jsonl(match_dir / "match_meta.jsonl")
    for r in rows:
        if r.get("type") == "match_meta":
            return r
    return {}


def match_seed(match_dir: Path) -> Any:
    info = aos.read_seed_score_side(match_dir)
    return info.get("seed", NO)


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
    funnel = summary.get("funnel") or {}
    v221 = funnel.get("v221_pocket_search_funnel") or {}
    quality = summary.get("quality") or {}

    by_player = Counter()
    by_carrier = Counter()
    by_origin = Counter()
    for a in assigns:
        by_player[a.get("self_unum")] += 1
        by_carrier[a.get("carrier_unum")] += 1
        by_origin[a.get("slot_type") or "unknown"] += 1

    release = Counter(a.get("release_reason") for a in assigns)
    outcomes = Counter(a.get("outcome_class") for a in assigns)

    def occ(horizon: int) -> Dict[str, Any]:
        key = {3: "min_dist_3", 7: "min_dist_7", 15: "min_dist_15"}[horizon]
        n = len(assigns)
        if n == 0:
            return {"count": 0, "n": 0, "rate": NO}
        c = sum(
            1
            for a in assigns
            if isinstance(a.get(key), float) and a[key] <= 3.0
        )
        return {"count": c, "n": n, "rate": c / n}

    dists = [a["dist_initial"] for a in assigns if isinstance(a.get("dist_initial"), float)]
    reds = [a["reduction_active"] for a in assigns if isinstance(a.get("reduction_active"), float)]
    durs = [a["duration_cycles"] for a in assigns if isinstance(a.get("duration_cycles"), (int, float))]

    p9 = summary.get("player9") or {}
    seed_info = aos.read_seed_score_side(match_dir)

    return {
        "arm": arm,
        "pair_id": pair_id,
        "match_dir": str(match_dir),
        "seed": seed_info.get("seed", NO),
        "meta_v22": meta.get("use_advanced_offensive_support_v22"),
        "meta_v221": meta.get("use_advanced_offensive_support_v221_pocket_search"),
        "meta_pocket": meta.get("advanced_support_v22_enable_reachable_pocket"),
        "quality": quality,
        "valid_for_exposure": quality.get("valid_for_exposure_stats", True),
        "gate_exposures": funnel.get("levels", []),
        "runner_evals": len(evals),
        "eligible_evals": len(eligible),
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
        "by_player": dict(by_player),
        "by_carrier": dict(by_carrier),
        "by_origin_slot": dict(by_origin),
        "v221_funnel": v221,
        "p9": p9,
        "score": seed_info.get("score", NO),
        "side": seed_info.get("side", NO),
    }


def find_pair_dirs(root: Path) -> List[Tuple[int, Path, Path]]:
    pairs = []
    for p in sorted(root.glob("pair_*")):
        m = re.match(r"pair_(\d+)$", p.name)
        if not m:
            continue
        pid = int(m.group(1))
        ctrl = p / "control"
        exp = p / "experiment"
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
        "rel_nrs_rate_drop": rel_drop(ctrl["nrs_rate"], exp["nrs_rate"])
        if isinstance(ctrl["nrs_rate"], float) and isinstance(exp["nrs_rate"], float)
        else NO,
        "delta_assignments": delta(ctrl["unique_assignments"], exp["unique_assignments"]),
        "delta_occ15_pp": (
            (exp["occupancy_3m_15"]["rate"] - ctrl["occupancy_3m_15"]["rate"]) * 100.0
            if isinstance(ctrl["occupancy_3m_15"].get("rate"), float)
            and isinstance(exp["occupancy_3m_15"].get("rate"), float)
            else NO
        ),
        "delta_useful_rate": delta(ctrl["useful_rate"], exp["useful_rate"])
        if isinstance(ctrl["useful_rate"], float) and isinstance(exp["useful_rate"], float)
        else NO,
        "control": ctrl,
        "experiment": exp,
    }


def classify_verdict(pair_comps: List[Dict[str, Any]]) -> Dict[str, Any]:
    valid = [p for p in pair_comps if p.get("both_valid")]
    if not valid:
        return {"verdict": "REJECT", "reason": "no_valid_pairs"}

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

    promising = (
        isinstance(median_nrs_drop, float)
        and median_nrs_drop >= 0.25
        and assign_up >= assign_down
        and sum(assign_deltas) > 0
        and occ_ok
        and useful_ok
    )
    nrs_improved = isinstance(median_nrs_drop, float) and median_nrs_drop > 0
    single_seed = len(valid) <= 1 or (
        len({(p["control_seed"], p["experiment_seed"]) for p in valid}) <= 1
    )

    if promising:
        verdict = "PROMISING"
        reason = "median_nrs_rate_drop>=25% with assignments up and occupancy/utility guardrails ok"
    elif nrs_improved and (not occ_ok or not useful_ok or assign_up == 0 or single_seed):
        verdict = "MARGINAL"
        reason = "nrs improved but utility/occupancy/assignment gain weak or seed-concentrated"
    elif not nrs_improved:
        verdict = "REJECT"
        reason = "no_reachable_slot rate did not improve"
    else:
        verdict = "MARGINAL"
        reason = "mixed pair outcomes"

    return {
        "verdict": verdict,
        "reason": reason,
        "median_rel_nrs_rate_drop": median_nrs_drop,
        "assign_deltas": assign_deltas,
        "occ15_delta_pp": occ15,
        "useful_deltas": useful,
        "n_valid_pairs": len(valid),
    }


def analyze_root(root: Path) -> Dict[str, Any]:
    pair_comps = []
    arm_rows = {"control": [], "experiment": []}
    for pid, ctrl_dir, exp_dir in find_pair_dirs(root):
        c_match = resolve_inner_match(ctrl_dir)
        e_match = resolve_inner_match(exp_dir)
        if not c_match or not e_match:
            pair_comps.append(
                {
                    "pair_id": pid,
                    "both_valid": False,
                    "error": "missing_match_archive",
                    "control_dir": str(ctrl_dir),
                    "experiment_dir": str(exp_dir),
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
    }


def render_markdown(report: Dict[str, Any]) -> str:
    v = report["verdict"]
    lines = [
        "# Advanced Support V2.2.1 Pocket Search A/B",
        "",
        f"**Archive:** `{report['root']}`",
        f"**Verdict:** `{v.get('verdict')}` — {v.get('reason')}",
        "",
        "## Paired deltas",
        "",
        "| pair | ctrl seed | exp seed | Δ NRS | rel NRS-rate drop | Δ assigns | Δ occ≤3m@15 (pp) | valid |",
        "|---:|---|---|---:|---:|---:|---:|:---:|",
    ]
    for p in report["pairs"]:
        if "error" in p:
            lines.append(
                f"| {p['pair_id']} | — | — | — | — | — | — | no ({p['error']}) |"
            )
            continue
        lines.append(
            f"| {p['pair_id']} | {p['control_seed']} | {p['experiment_seed']} | "
            f"{p['delta_nrs']} | {p['rel_nrs_rate_drop']} | {p['delta_assignments']} | "
            f"{p['delta_occ15_pp']} | {'yes' if p['both_valid'] else 'no'} |"
        )
    lines += [
        "",
        f"- median relative NRS-rate drop: `{v.get('median_rel_nrs_rate_drop')}`",
        f"- assignment deltas: `{v.get('assign_deltas')}`",
        f"- occupancy@15 Δpp: `{v.get('occ15_delta_pp')}`",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--out-json", type=Path, default=None)
    ap.add_argument("--out-md", type=Path, default=None)
    args = ap.parse_args()
    report = analyze_root(args.root)
    text = render_markdown(report)
    print(text)
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(report, indent=2, default=str) + "\n")
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
