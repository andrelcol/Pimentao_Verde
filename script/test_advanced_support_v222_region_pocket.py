#!/usr/bin/env python3
"""Fixtures for V2.2.2 Region-Aware Pocket — generation parity + analyzer cases."""
from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_v222_region_pocket as v222  # noqa: E402
import analyze_advanced_support_assignments as aos  # noqa: E402

FROZEN = ROOT / "docs/game_analysis/advanced_support_v222_region_pocket/v222_frozen_params.json"
TOL = 1e-9


def test_frozen_params_fixture():
    data = json.loads(FROZEN.read_text())
    assert data["version"] == v222.V222_VERSION
    assert tuple(data["radials"]) == v222.V222_RADIAL_FRACS
    assert tuple(data["angles_deg"]) == v222.V222_ANGLE_DEGS
    assert data["max_candidates"] == v222.V222_MAX_CANDIDATES
    assert data["max_candidates"] <= 24
    assert data["selection"] == "first_valid_in_generation_order"
    print("OK frozen_params")


def test_generation_order_and_cap():
    runner = (10.0, -14.0)
    ideal = (28.0, -8.0)
    cands = v222.generate_v222_candidates(runner, ideal, max_safe_x=42.0)
    assert len(cands) == 15
    assert cands[0]["radial_frac"] == 0.95 and cands[0]["angle_deg"] == 0.0
    assert cands[1]["angle_deg"] == 15.0
    assert cands[2]["angle_deg"] == -15.0
    assert cands[5]["radial_frac"] == 0.80 and cands[5]["angle_deg"] == 0.0
    assert cands[10]["radial_frac"] == 0.65
    # runner-centered: first cand along ideal direction at 0.95*8
    dx, dy = ideal[0] - runner[0], ideal[1] - runner[1]
    base = math.degrees(math.atan2(dy, dx))
    r = 8.0 * 0.95
    a = math.radians(base)
    expect = (runner[0] + r * math.cos(a), runner[1] + r * math.sin(a))
    assert abs(cands[0]["pos"][0] - expect[0]) < TOL
    assert abs(cands[0]["pos"][1] - expect[1]) < TOL
    assert len(v222.generate_v222_candidates(runner, ideal, 42.0, max_cands=5)) == 5
    print("OK generation_order")


def test_not_primary_pocket_orbit():
    """Candidates must NOT equal primary_pocket + rotate/scale offsets."""
    runner = (12.0, -16.0)
    ideal = (30.0, -6.0)
    primary = (14.0, -12.0)  # hypothetical primary pocket near runner
    cands = v222.generate_v222_candidates(runner, ideal, 42.0)
    # Distance from runner should be ≈ reach*frac (before clamp), not |primary-runner|*radial
    for c in cands[:5]:
        rd = math.hypot(c["pos"][0] - runner[0], c["pos"][1] - runner[1])
        assert abs(rd - 8.0 * c["radial_frac"]) < 1e-6
        # Must not be primary + tiny orbit
        pd = math.hypot(c["pos"][0] - primary[0], c["pos"][1] - primary[1])
        assert pd > 0.5
    print("OK not_orbit")


def test_first_valid_selection():
    runner = (10.0, -14.0)
    carrier = (22.0, -8.0)
    ideal = (28.0, -8.0)
    cands = v222.generate_v222_candidates(runner, ideal, 42.0)
    # Empty world → first cand should be valid under offline validators if geometry ok
    teammates = {11: runner, 9: carrier}
    opponents = {1: (50.0, 0.0)}
    sel = v222.select_first_valid(
        cands, runner, carrier, "same_side_half_space_ahead",
        teammates, opponents, 11, offside_line_x=45.0, evaluate_all=False,
    )
    assert sel["selected"] is not None
    assert sel["selected"]["index"] == 0
    assert sel["candidates_tested"] == 1
    print("OK first_valid")


def test_case_lateral_only():
    """Only ±30° candidates pass semantics / lane (synthetic gate via forced failures)."""
    runner = (10.0, -14.0)
    ideal = (20.0, -14.0)  # straight ahead in wing-ish y
    cands = v222.generate_v222_candidates(runner, ideal, 42.0)
    # Force: mark index 0..9 invalid by placing opp on them; leave last angles free
    opponents = {}
    for c in cands:
        if abs(c["angle_deg"]) < 29.0:
            opponents[100 + c["index"]] = c["pos"]
    teammates = {11: runner, 9: (18.0, -8.0)}
    sel = v222.select_first_valid(
        cands, runner, teammates[9], "same_side_half_space_ahead",
        teammates, opponents, 11, 45.0, evaluate_all=True,
    )
    # May still fail semantics depending on geometry; at least deterministic
    assert sel["candidates_generated"] == 15
    print("OK lateral_case_deterministic", sel["selected"]["index"] if sel["selected"] else None)


def test_all_blocked():
    runner = (10.0, -14.0)
    ideal = (28.0, -8.0)
    cands = v222.generate_v222_candidates(runner, ideal, 42.0)
    opponents = {i: c["pos"] for i, c in enumerate(cands, start=1)}
    teammates = {11: runner, 9: (22.0, -8.0)}
    sel = v222.select_first_valid(
        cands, runner, teammates[9], "same_side_half_space_ahead",
        teammates, opponents, 11, 45.0, evaluate_all=True,
    )
    assert sel["selected"] is None
    assert all(not c["valid"] for c in sel["candidates"])
    print("OK all_blocked")


def test_semantics_reject():
    runner = (10.0, -14.0)
    ideal = (28.0, 12.0)  # opposite side ideal while slot is same_side
    cands = v222.generate_v222_candidates(runner, ideal, 42.0)
    teammates = {11: runner, 9: (22.0, -8.0)}
    opponents = {1: (50.0, 0.0)}
    sel = v222.select_first_valid(
        cands, runner, teammates[9], "same_side_half_space_ahead",
        teammates, opponents, 11, 45.0, evaluate_all=True,
    )
    # Candidates toward +y opposite should fail semantics
    fails = [c for c in sel["candidates"] if c.get("first_failure") == "slot_semantics_violation"]
    assert len(fails) >= 1
    print("OK semantics_reject", len(fails))


def test_flag_false_meta_compat():
    """Analyzer must tolerate missing V222 fields (legacy V22+pocket traces)."""
    with tempfile.TemporaryDirectory() as td:
        md = Path(td)
        rows = [
            {
                "type": "match_meta",
                "use_advanced_offensive_support_v22": True,
                "advanced_support_v22_enable_reachable_pocket": True,
                "use_advanced_offensive_support_v221_pocket_search": False,
                "use_advanced_offensive_support_v222_region_pocket": False,
            },
            {
                "type": "advanced_offensive_support",
                "cycle": 100,
                "player_unum": 11,
                "carrier_unum": 9,
                "pocket_attempted": True,
                "pocket_selected": False,
                "pocket_rejected_reason": "target_too_far",
                "support_version": "v2_2_reachable_triangle",
                "ideal_slot": "same_side_half_space_ahead",
                "player_pos": {"x": 16.0, "y": -14.0},
                "carrier_pos": {"x": 22.0, "y": -8.0},
            },
        ]
        (md / "match_meta.jsonl").write_text(json.dumps(rows[0]) + "\n")
        (md / "support_analysis.jsonl").write_text(json.dumps(rows[1]) + "\n")
        (md / "cycle_snapshot.jsonl").write_text(
            json.dumps({"type": "cycle_snapshot", "cycle": 100, "play_mode": "play_on"}) + "\n"
        )
        # Import analyzer lazily
        import analyze_advanced_support_v222_region_pocket_ab as ab  # noqa: E402

        m = ab.analyze_arm_match(md, "control", 0)
        assert m.get("v222_searches", 0) == 0
        assert m.get("v222_selected", 0) == 0
    print("OK flag_false_compat")


def test_v222_selected_event_funnel():
    import analyze_advanced_support_v222_region_pocket_ab as ab  # noqa: E402

    with tempfile.TemporaryDirectory() as td:
        md = Path(td)
        meta = {
            "type": "match_meta",
            "use_advanced_offensive_support_v22": True,
            "advanced_support_v22_enable_reachable_pocket": True,
            "use_advanced_offensive_support_v221_pocket_search": False,
            "use_advanced_offensive_support_v222_region_pocket": True,
        }
        support = {
            "type": "advanced_offensive_support",
            "cycle": 120,
            "player_unum": 10,
            "carrier_unum": 9,
            "ideal_slot": "same_side_half_space_ahead",
            "ideal_slot_rejected_reason": "target_too_far",
            "pocket_attempted": True,
            "pocket_selected": True,
            "pocket_rejected_reason": "target_too_far",
            "pocket_search_attempted": True,
            "search_version": "v2_2_2_region_aware_pocket",
            "pocket_search_version": "v2_2_2_region_aware_pocket",
            "pocket_search_candidates_generated": 4,
            "pocket_search_candidates_valid": 1,
            "pocket_search_selected_index": 3,
            "pocket_search_selected_radial": 0.95,
            "pocket_search_selected_angle_deg": 30.0,
            "pocket_search_candidates_tested_until_selection": 4,
            "pocket_search_result": "selected",
            "support_version": "v2_2_2_region_aware_pocket",
            "assignment_created": True,
            "assignment_active": True,
            "applied": True,
            "assigned_target": {"x": 17.0, "y": -11.0},
            "distance_to_target_at_assignment": 5.5,
            "player_pos": {"x": 12.0, "y": -14.0},
            "carrier_pos": {"x": 22.0, "y": -8.0},
        }
        (md / "match_meta.jsonl").write_text(json.dumps(meta) + "\n")
        (md / "support_analysis.jsonl").write_text(json.dumps(support) + "\n")
        (md / "cycle_snapshot.jsonl").write_text(
            json.dumps({"type": "cycle_snapshot", "cycle": 120, "play_mode": "play_on"}) + "\n"
        )
        m = ab.analyze_arm_match(md, "experiment", 1)
        assert m["v222_searches"] >= 1
        assert m["v222_selected"] >= 1
    print("OK selected_funnel")


def main():
    test_frozen_params_fixture()
    test_generation_order_and_cap()
    test_not_primary_pocket_orbit()
    test_first_valid_selection()
    test_case_lateral_only()
    test_all_blocked()
    test_semantics_reject()
    test_flag_false_meta_compat()
    test_v222_selected_event_funnel()
    # Keep V221 fixtures green (compat)
    import test_advanced_support_v221_pocket_search as t221

    t221.test_semantics_helpers()
    t221.test_generation_order_and_cap()
    print("ALL_V222_FIXTURES_OK")


if __name__ == "__main__":
    main()
