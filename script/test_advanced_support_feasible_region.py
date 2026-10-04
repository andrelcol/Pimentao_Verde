#!/usr/bin/env python3
"""Fixtures for offline feasible-region analyzer."""
from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_feasible_region as fr  # noqa: E402


def test_validators_reach_semantics_opponent_occupancy():
    runner = (10.0, -20.0)
    carrier = (18.0, -12.0)
    teammates = {10: runner, 9: carrier, 8: (12.0, -12.0)}
    opponents = {5: (14.0, -12.1)}  # near same-side HS
    offside = 40.0

    # reach fail
    far = (10.0 + 9.0, -12.0)
    first, all_v, _ = fr.validate_v221_alt(
        far, runner, carrier, "same_side_half_space_ahead", teammates, opponents, 10, offside
    )
    assert first == "runner_target_too_far"
    assert "runner_target_too_far" in all_v

    # semantics fail: center while same-side HS required (reachable)
    runner2 = (18.0, -6.0)
    center = (18.0 + 1.0, 0.0)  # still center lane, dist≈6.08
    first, all_v, _ = fr.validate_v221_alt(
        center, runner2, carrier, "same_side_half_space_ahead", {10: runner2, 9: carrier}, {}, 10, offside
    )
    assert first == "slot_semantics_violation", (first, all_v, fr.dist(runner2, center))

    # opponent: point in HS same side near opp
    runner3 = (14.0, -15.0)
    pt = (14.0, -12.0)
    teammates3 = {10: runner3, 9: carrier, 8: (0.0, 0.0)}
    assert fr.dist(runner3, pt) <= 8.0 + 1e-6
    first, all_v, opp = fr.validate_v221_alt(
        pt, runner3, carrier, "same_side_half_space_ahead", teammates3, opponents, 10, offside
    )
    assert "opponent_too_close" in all_v
    assert opp < 3.0

    # occupancy
    runner4 = (12.0, -15.0)
    occ_pt = (12.0, -12.0)  # teammate 8
    teammates4 = {10: runner4, 9: carrier, 8: (12.0, -12.0)}
    first, all_v, _ = fr.validate_v221_alt(
        occ_pt, runner4, carrier, "same_side_half_space_ahead", teammates4, {}, 10, offside
    )
    assert "teammate_congestion" in all_v
    print("OK validators")


def test_multiple_violations_all_vs_first():
    runner = (0.0, -25.0)  # wing
    carrier = (10.0, -12.0)
    # point far + wrong semantics (center) + near opp
    pt = (10.0, 0.0)
    opponents = {1: (10.0, 0.2)}
    teammates = {11: runner, 9: carrier}
    first, all_v, _ = fr.validate_v221_alt(
        pt, runner, carrier, "same_side_half_space_ahead", teammates, opponents, 11, 40.0
    )
    assert first == "runner_target_too_far"  # first in order
    assert "runner_target_too_far" in all_v
    assert "slot_semantics_violation" in all_v
    assert "opponent_too_close" in all_v
    print("OK multi_violations")


def test_deterministic_tie_and_primary_geom():
    runner = (16.0, -20.0)
    carrier = (20.0, -10.0)
    max_safe = 42.0
    p1 = fr.compute_primary_pocket(runner, carrier, "same_side_half_space_ahead", max_safe)
    p2 = fr.compute_primary_pocket(runner, carrier, "same_side_half_space_ahead", max_safe)
    assert p1 == p2
    cands = fr.gen_v221_candidates(runner, p1, max_safe)
    assert len(cands) == 14
    assert cands[0]["angle_deg"] == 15.0 and cands[0]["radial"] == 1.0
    print("OK deterministic_geom")


def test_empty_by_reach_grid():
    # runner deep wing, carrier far → HS same-side within reach may be empty for semantics+reach
    runner = (0.0, -30.0)
    carrier = (25.0, -12.0)
    teammates = {11: runner, 9: carrier}
    opponents = {}
    ideal = fr.compute_ideal_target(carrier, "same_side_half_space_ahead", 42.0)
    g = fr.grid_search(runner, carrier, "same_side_half_space_ahead", ideal, teammates, opponents, 11, 40.0, 42.0, 0.5)
    # typically empty by reach to HS band near carrier
    assert g["n_tested"] > 0
    print("OK empty_reach_or_nonempty", g["n_valid"], g["first_failure"])


def test_region_valid_fixture():
    runner = (18.0, -16.0)  # already half-space
    carrier = (20.0, -12.0)
    teammates = {11: runner, 9: carrier}
    opponents = {5: (30.0, 0.0)}  # far
    ideal = fr.compute_ideal_target(carrier, "same_side_half_space_ahead", 42.0)
    g = fr.grid_search(runner, carrier, "same_side_half_space_ahead", ideal, teammates, opponents, 11, 40.0, 42.0, 0.5)
    assert g["n_valid"] > 0, g
    print("OK region_valid", g["n_valid"])


def test_dedup_keys():
    tmp = Path(tempfile.mkdtemp())
    md = tmp / "match_1" / "match_inner"
    md.mkdir(parents=True)
    rows = []
    for logger_extra in range(3):
        rows.append(
            {
                "type": "advanced_offensive_support",
                "cycle": 100,
                "player_unum": 11,
                "carrier_unum": 9,
                "ideal_slot": "same_side_half_space_ahead",
                "ideal_slot_rejected_reason": "target_too_far",
                "pocket_attempted": True,
                "pocket_rejected_reason": "opponent_too_close",
                "skip_reason": "no_reachable_slot",
                "player_pos": {"x": 10.0, "y": -20.0},
                "carrier_pos": {"x": 20.0, "y": -10.0},
                "pocket_target": {"x": 12.0, "y": -15.0},
            }
        )
    (md / "support_analysis.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    (md / "match_meta.jsonl").write_text(json.dumps({"type": "match_meta", "side": "right"}) + "\n")
    states = fr.extract_states(tmp, "acquire")
    assert len(states) == 1, states
    print("OK dedup")


def test_incomplete_trace():
    st = fr.CanonicalState(
        key="x",
        source="acquire",
        match_id="m",
        match_dir="/tmp/does_not_exist_fr",
        side="right",
        cycle=1,
        self_unum=11,
        carrier_unum=9,
        ideal_slot="same_side_half_space_ahead",
        runner=(0.0, 0.0),
        carrier=(10.0, 0.0),
        pocket_target=None,
        pocket_rejected_reason=None,
        pocket_search_attempted=False,
    )
    out = fr.analyze_state(st, {})
    assert out.get("reconstructable") is False
    assert "no_rcg" in (out.get("missing") or [])
    print("OK incomplete")


def test_primary_reject_order():
    runner = (10.0, -12.0)
    pt = (10.0, -12.0)  # zero move — may fail lane improvement
    teammates = {10: runner}
    opponents = {}
    first, all_v = fr.validate_primary(pt, runner, teammates, opponents, 10, 40.0)
    # distance ok, not wing, central/hs ok, not occupied, opp ok, onside; may fail no_lane_improvement
    assert first in (None, "no_lane_improvement")
    print("OK primary_order", first)


def main() -> int:
    test_validators_reach_semantics_opponent_occupancy()
    test_multiple_violations_all_vs_first()
    test_deterministic_tie_and_primary_geom()
    test_empty_by_reach_grid()
    test_region_valid_fixture()
    test_dedup_keys()
    test_incomplete_trace()
    test_primary_reject_order()
    print("FIXTURES_OK feasible_region")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
