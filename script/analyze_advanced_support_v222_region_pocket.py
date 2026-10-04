#!/usr/bin/env python3
"""V2.2.2 Region-Aware Pocket — frozen runner-centered generator + offline eval.

Parameters frozen from TREINO (acquire, 66 viable states) only.
Holdout validation must not re-tune these values.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_feasible_region as fr  # noqa: E402

# ---------------------------------------------------------------------------
# FROZEN PARAMETERS (chosen on TREINO only — do not edit after A/B)
# ---------------------------------------------------------------------------
V222_VERSION = "v2_2_2_region_aware_pocket"
V222_RADIAL_FRACS: Tuple[float, ...] = (0.95, 0.80, 0.65)
V222_ANGLE_DEGS: Tuple[float, ...] = (0.0, 15.0, -15.0, 30.0, -30.0)
V222_MAX_CANDIDATES = 15  # len(radials)*len(angles) == 15 <= 24
V222_REACH = fr.POCKET_MAX_ASSIGN_DIST  # 8.0

# Design rationale (train percentiles of best_to_ideal vs runner→ideal):
# - radial_frac median≈0.97 → lead with 0.95 then 0.80/0.65 (cover nearer lobe)
# - |ang_vs_ideal| median≈7.5°, p90≈23° → 0/±15/±30 covers observed spread
# - direction base = runner→ideal (NOT primary-pocket orbit)

Vec = Tuple[float, float]


def generate_v222_candidates(
    runner: Vec,
    ideal: Vec,
    max_safe_x: float,
    *,
    radials: Sequence[float] = V222_RADIAL_FRACS,
    angles: Sequence[float] = V222_ANGLE_DEGS,
    max_cands: int = V222_MAX_CANDIDATES,
    reach: float = V222_REACH,
) -> List[Dict[str, Any]]:
    """Deterministic runner-centered polar samples toward ideal."""
    ix, iy = ideal[0] - runner[0], ideal[1] - runner[1]
    base = math.hypot(ix, iy)
    base_ang = 0.0 if base < 1e-9 else math.degrees(math.atan2(iy, ix))
    out: List[Dict[str, Any]] = []
    for rf in radials:
        for ang in angles:
            if len(out) >= max_cands:
                return out
            a = math.radians(base_ang + ang)
            r = reach * float(rf)
            x = runner[0] + r * math.cos(a)
            y = runner[1] + r * math.sin(a)
            x = fr.clamp(x, -fr.PITCH_HALF_LENGTH, max_safe_x)
            y = fr.clamp(y, -fr.PITCH_HALF_WIDTH, fr.PITCH_HALF_WIDTH)
            out.append(
                {
                    "index": len(out),
                    "radial_frac": float(rf),
                    "angle_deg": float(ang),
                    "base_angle_deg": base_ang,
                    "pos": (x, y),
                }
            )
    return out


def select_first_valid(
    cands: List[Dict[str, Any]],
    runner: Vec,
    carrier: Vec,
    ideal_slot: str,
    teammates: Dict[int, Vec],
    opponents: Dict[int, Vec],
    self_unum: int,
    offside_line_x: float,
    *,
    evaluate_all: bool = False,
) -> Dict[str, Any]:
    tested = 0
    details = []
    selected = None
    for c in cands:
        tested += 1
        first, all_v, opp = fr.validate_v221_alt(
            c["pos"],
            runner,
            carrier,
            ideal_slot,
            teammates,
            opponents,
            self_unum,
            offside_line_x,
        )
        tm_near = min(
            (fr.dist(c["pos"], p) for u, p in teammates.items() if u != self_unum),
            default=1e9,
        )
        row = {
            **c,
            "first_failure": first,
            "all_violations": all_v,
            "nearest_opp": opp,
            "nearest_teammate": tm_near,
            "runner_dist": fr.dist(runner, c["pos"]),
            "semantic_ok": fr.preserves_semantics(ideal_slot, carrier[1], c["pos"]),
            "lane": fr.attack_lane(c["pos"][1]),
            "valid": first is None,
        }
        details.append(row)
        if first is None and selected is None:
            selected = row
            if not evaluate_all:
                break
    return {
        "selected": selected,
        "candidates": details if evaluate_all else details,
        "candidates_tested": tested,
        "candidates_generated": len(cands),
    }


def evaluate_offline(
    states: List[fr.CanonicalState],
    source_filter: set,
    rcg_cache: Dict[str, fr.RcgIndex],
    *,
    evaluate_all: bool = True,
) -> Dict[str, Any]:
    viable = hit = 0
    first_idx: List[int] = []
    n_cands: List[int] = []
    fail = Counter()
    by_runner = Counter()
    by_runner_hit = Counter()
    by_slot = Counter()
    by_slot_hit = Counter()
    mesh_dist: List[float] = []
    ideal_dist: List[float] = []
    runner_dist: List[float] = []
    util = Counter()

    for st in states:
        if st.source not in source_filter:
            continue
        # cheap world rebuild
        rcg_path = next(Path(st.match_dir).rglob("*.rcg"), None)
        if not rcg_path:
            continue
        key = str(rcg_path)
        if key not in rcg_cache:
            rcg_cache[key] = fr.RcgIndex(rcg_path)
        wc = rcg_cache[key].get(st.cycle)
        if not wc:
            continue
        frame = wc.team_frame(st.side)
        teammates = dict(frame["teammates"])
        teammates[st.self_unum] = st.runner
        if st.carrier_unum:
            teammates[st.carrier_unum] = st.carrier
        opponents = frame["opponents"]
        offside = frame["offside_line_x"]
        max_safe = frame["max_safe_x"]
        ideal = fr.compute_ideal_target(st.carrier, st.ideal_slot, max_safe)

        # geometric viability via existing mesh (reuse results if present in JSON optional)
        # Quick probe: any grid point — call compact grid
        grid = fr.grid_search(
            st.runner,
            st.carrier,
            st.ideal_slot,
            ideal,
            teammates,
            opponents,
            st.self_unum,
            offside,
            max_safe,
            0.5,
        )
        if grid["n_valid"] <= 0:
            continue
        viable += 1
        by_runner[st.self_unum] += 1
        by_slot[st.ideal_slot] += 1

        cands = generate_v222_candidates(st.runner, ideal, max_safe)
        n_cands.append(len(cands))
        sel = select_first_valid(
            cands,
            st.runner,
            st.carrier,
            st.ideal_slot,
            teammates,
            opponents,
            st.self_unum,
            offside,
            evaluate_all=evaluate_all,
        )
        for c in sel["candidates"]:
            if not c["valid"] and c.get("first_failure"):
                fail[c["first_failure"]] += 1
        if sel["selected"]:
            hit += 1
            by_runner_hit[st.self_unum] += 1
            by_slot_hit[st.ideal_slot] += 1
            first_idx.append(sel["selected"]["index"])
            best = grid.get("best_to_ideal")
            if best:
                mesh_dist.append(fr.dist(sel["selected"]["pos"], tuple(best["pos"])))
            ideal_dist.append(fr.dist(sel["selected"]["pos"], ideal))
            runner_dist.append(sel["selected"]["runner_dist"])
            util[
                fr.classify_utility(
                    {
                        "pos": sel["selected"]["pos"],
                        "dist_carrier": fr.dist(sel["selected"]["pos"], st.carrier),
                    },
                    st.carrier,
                    opponents,
                )
            ] += 1
        else:
            fail["NO_HIT"] += 1

    def med(xs):
        return sorted(xs)[len(xs) // 2] if xs else None

    return {
        "viable": viable,
        "hit": hit,
        "recall": (hit / viable) if viable else None,
        "mean_candidates": (sum(n_cands) / len(n_cands)) if n_cands else None,
        "max_candidates": max(n_cands) if n_cands else 0,
        "mean_first_valid_index": (sum(first_idx) / len(first_idx)) if first_idx else None,
        "mesh_dist_median": med(mesh_dist),
        "ideal_dist_median": med(ideal_dist),
        "runner_dist_median": med(runner_dist),
        "by_runner_viable": dict(by_runner),
        "by_runner_hit": dict(by_runner_hit),
        "by_slot_viable": dict(by_slot),
        "by_slot_hit": dict(by_slot_hit),
        "fail_first": dict(fail),
        "utility": dict(util),
        "params": {
            "version": V222_VERSION,
            "radials": list(V222_RADIAL_FRACS),
            "angles_deg": list(V222_ANGLE_DEGS),
            "max_candidates": V222_MAX_CANDIDATES,
            "reach": V222_REACH,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--acquire",
        type=Path,
        default=Path(
            "/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_acquire_20260926_223748"
        ),
    )
    ap.add_argument(
        "--ab",
        type=Path,
        default=Path(
            "/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v221_pocket_search_ab_20260926_235229"
        ),
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=Path(
            "/home/andrelcol/Desktop/pimentaoVerde/docs/game_analysis/advanced_support_v222_region_pocket"
        ),
    )
    args = ap.parse_args()
    states = fr.extract_states(args.acquire, "acquire") + fr.extract_states(args.ab, "ab")
    rcg: Dict[str, fr.RcgIndex] = {}
    train = evaluate_offline(states, {"acquire"}, rcg)
    val = evaluate_offline(states, {"ab_control", "ab_experiment"}, rcg)
    total = evaluate_offline(states, {"acquire", "ab_control", "ab_experiment"}, rcg)

    ok = (
        (train.get("recall") or 0) >= 0.75
        and (val.get("recall") or 0) >= 0.70
        and train["params"]["max_candidates"] <= 24
    )
    report = {
        "frozen_params": train["params"],
        "design_choice": "F15_runner_centered_polar",
        "train": train,
        "validation": val,
        "total": total,
        "offline_gate_pass": ok,
        "verdict": "OFFLINE_PASS" if ok else "OFFLINE_REJECT",
    }
    args.out.mkdir(parents=True, exist_ok=True)
    out_json = args.out / "v222_offline_generator_eval.json"
    out_json.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("verdict", "offline_gate_pass", "frozen_params")}, indent=2))
    print("train_recall", train["recall"], "val_recall", val["recall"], "total_recall", total["recall"])
    print("wrote", out_json)
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
