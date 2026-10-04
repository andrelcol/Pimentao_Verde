#!/usr/bin/env python3
"""Fixtures for V2.2.1 reachable-pocket-search selection + analyzer funnel."""
from __future__ import annotations

import json
import math
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_assignments as aos  # noqa: E402
import analyze_advanced_support_v221_pocket_search as v221  # noqa: E402


def _write(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def test_semantics_helpers():
    assert v221.preserves_semantics("same_side_half_space_ahead", carrier_y=-8.0, pos_y=-12.0)
    assert not v221.preserves_semantics("same_side_half_space_ahead", carrier_y=-8.0, pos_y=12.0)
    assert not v221.preserves_semantics("same_side_half_space_ahead", carrier_y=-8.0, pos_y=-2.0)  # center
    assert v221.preserves_semantics("central_ahead", 5.0, 2.0)
    assert not v221.preserves_semantics("central_ahead", 5.0, 12.0)
    assert v221.preserves_semantics("opposite_half_space_ahead", -8.0, 12.0)
    assert not v221.preserves_semantics("opposite_half_space_ahead", -8.0, -12.0)
    print("OK semantics")


def test_generation_order_and_cap():
    offs = v221.generate_alt_offsets(15)
    assert len(offs) == 14  # 5*3 - 1 primary
    assert offs[0] == (0, 15.0, 1.0)
    assert offs[1] == (1, -15.0, 1.0)
    assert all(not (abs(a) < 1e-12 and abs(r - 1.0) < 1e-12) for _, a, r in offs)
    assert len(v221.generate_alt_offsets(5)) == 5
    print("OK generation_order")


def test_deterministic_tiebreak():
    cands = [
        {"index": 2, "valid": True, "dist_to_ideal": 4.0, "runner_target_dist": 5.0},
        {"index": 0, "valid": True, "dist_to_ideal": 4.0, "runner_target_dist": 5.0},
        {"index": 1, "valid": True, "dist_to_ideal": 3.0, "runner_target_dist": 9.0},
        {"index": 3, "valid": False, "dist_to_ideal": 1.0, "runner_target_dist": 1.0},
    ]
    best = v221.select_best_candidate(cands)
    assert best["index"] == 1  # lower dist_to_ideal
    cands2 = [
        {"index": 4, "valid": True, "dist_to_ideal": 4.0, "runner_target_dist": 3.0},
        {"index": 2, "valid": True, "dist_to_ideal": 4.0, "runner_target_dist": 3.0},
    ]
    assert v221.select_best_candidate(cands2)["index"] == 2  # same metrics → lower index
    print("OK tiebreak")


def test_rotate_scale_primary_skip_geometry():
    dx, dy = 2.0, -4.0
    x0, y0 = v221.rotate_scale(dx, dy, 0.0, 1.0)
    assert abs(x0 - 2.0) < 1e-9 and abs(y0 + 4.0) < 1e-9
    x, y = v221.rotate_scale(dx, dy, 90.0, 1.0)
    assert abs(x - 4.0) < 1e-9 and abs(y - 2.0) < 1e-9
    print("OK rotate")


def fixture_support_rows(kind: str):
    """Synthetic support events for funnel analyzer."""
    base_meta = {
        "type": "match_meta",
        "side": "right",
        "team": "Rinobot-Team",
        "opponent": "HELIOS2025",
        "use_advanced_offensive_support_v22": True,
        "advanced_support_v22_enable_reachable_pocket": True,
        "use_advanced_offensive_support_v221_pocket_search": kind != "flag_false" and kind != "legacy",
        "advanced_support_v221_pocket_search_max_candidates": 15,
        "advanced_support_v22_carrier_min_x": 18.0,
    }
    snaps = [
        {
            "type": "offensive_support_snapshot",
            "cycle": 100,
            "ball_carrier_unum": 9,
            "ball_carrier_pos": {"x": 22.0, "y": -8.0},
            "ball_pos": {"x": 22.0, "y": -8.0},
            "num_safe_forward_pass_options": 0,
            "num_teammates_ahead_central_half_space": 0,
            "average_x_gap_from_carrier_to_support_line": 7.0,
            "teammates": [
                {"unum": 10, "pos": {"x": 14.0, "y": -10.0}, "ahead_of_ball": False},
                {"unum": 11, "pos": {"x": 16.0, "y": -14.0}, "ahead_of_ball": False},
            ],
        }
    ]
    cycles = [{"type": "cycle_snapshot", "cycle": c, "play_mode": "play_on"} for c in range(0, 200, 50)]

    if kind == "primary_valid":
        support = [
            {
                "type": "advanced_offensive_support",
                "cycle": 100,
                "player_unum": 11,
                "carrier_unum": 9,
                "ideal_slot": "same_side_half_space_ahead",
                "selected_slot": "reachable_half_space_pocket",
                "pocket_attempted": True,
                "pocket_selected": True,
                "assignment_created": True,
                "assignment_active": True,
                "applied": True,
                "support_version": "v2_2_reachable_triangle",
                "assigned_target": {"x": 20.0, "y": -11.0},
                "distance_to_target_at_assignment": 5.0,
                "player_pos": {"x": 16.0, "y": -14.0},
                "carrier_pos": {"x": 22.0, "y": -8.0},
            }
        ]
    elif kind == "alt_valid":
        support = [
            {
                "type": "advanced_offensive_support",
                "cycle": 100,
                "player_unum": 11,
                "carrier_unum": 9,
                "ideal_slot": "same_side_half_space_ahead",
                "ideal_slot_rejected_reason": "target_too_far",
                "target_too_far": True,
                "pocket_attempted": True,
                "pocket_selected": True,
                "pocket_rejected_reason": None,
                "pocket_search_attempted": True,
                "pocket_search_candidates_generated": 14,
                "pocket_search_candidates_valid": 2,
                "pocket_search_selected_index": 3,
                "pocket_search_selected_angle_deg": 15.0,
                "pocket_search_selected_radial": 0.85,
                "pocket_search_dist_to_ideal": 4.2,
                "pocket_origin_slot": "same_side_half_space_ahead",
                "pocket_search_candidates": [
                    {
                        "index": 0,
                        "angle_deg": 15.0,
                        "radial": 1.0,
                        "valid": False,
                        "reject_reason": "opponent_too_close",
                        "dist_to_ideal": 5.0,
                        "runner_target_dist": 6.0,
                        "nearest_opp": 2.0,
                        "origin_slot": "same_side_half_space_ahead",
                    },
                    {
                        "index": 3,
                        "angle_deg": 15.0,
                        "radial": 0.85,
                        "valid": True,
                        "dist_to_ideal": 4.2,
                        "runner_target_dist": 5.1,
                        "nearest_opp": 3.5,
                        "origin_slot": "same_side_half_space_ahead",
                    },
                ],
                "selected_slot": "reachable_half_space_pocket",
                "assignment_created": True,
                "assignment_active": True,
                "applied": True,
                "support_version": "v2_2_1_reachable_pocket_search",
                "assigned_target": {"x": 19.0, "y": -12.0},
                "distance_to_target_at_assignment": 5.1,
                "player_pos": {"x": 16.0, "y": -14.0},
                "carrier_pos": {"x": 22.0, "y": -8.0},
            }
        ]
    elif kind == "all_blocked":
        support = [
            {
                "type": "advanced_offensive_support",
                "cycle": 100,
                "player_unum": 10,
                "carrier_unum": 9,
                "ideal_slot": "same_side_half_space_ahead",
                "ideal_slot_rejected_reason": "target_too_far",
                "target_too_far": True,
                "pocket_attempted": True,
                "pocket_selected": False,
                "pocket_rejected_reason": "opponent_too_close",
                "pocket_search_attempted": True,
                "pocket_search_candidates_generated": 14,
                "pocket_search_candidates_valid": 0,
                "pocket_search_selected_index": -1,
                "pocket_origin_slot": "same_side_half_space_ahead",
                "pocket_search_candidates": [
                    {
                        "index": i,
                        "angle_deg": a,
                        "radial": r,
                        "valid": False,
                        "reject_reason": "opponent_too_close",
                        "origin_slot": "same_side_half_space_ahead",
                    }
                    for i, (a, r) in enumerate([(15, 1.0), (-15, 1.0), (30, 1.0)])
                ],
                "skip_reason": "no_reachable_slot",
                "assignment_created": False,
                "support_version": "v2_2_reachable_triangle",
            }
        ]
    elif kind == "semantics_violation":
        # Candidate geometry would land central while ideal is same-side HS.
        assert not v221.preserves_semantics("same_side_half_space_ahead", -8.0, 0.0)
        support = [
            {
                "type": "advanced_offensive_support",
                "cycle": 100,
                "player_unum": 11,
                "carrier_unum": 9,
                "ideal_slot": "same_side_half_space_ahead",
                "ideal_slot_rejected_reason": "target_too_far",
                "pocket_attempted": True,
                "pocket_selected": False,
                "pocket_rejected_reason": "opponent_too_close",
                "pocket_search_attempted": True,
                "pocket_search_candidates_generated": 1,
                "pocket_search_candidates_valid": 0,
                "pocket_search_selected_index": -1,
                "pocket_search_candidates": [
                    {
                        "index": 0,
                        "angle_deg": 30.0,
                        "radial": 0.7,
                        "valid": False,
                        "reject_reason": "slot_semantics_violation",
                        "origin_slot": "same_side_half_space_ahead",
                    }
                ],
                "skip_reason": "no_reachable_slot",
                "assignment_created": False,
                "support_version": "v2_2_reachable_triangle",
            }
        ]
    elif kind == "flag_false":
        # Identical to legacy V2.2+pocket NRS — no pocket_search_* keys.
        support = [
            {
                "type": "advanced_offensive_support",
                "cycle": 100,
                "player_unum": 11,
                "carrier_unum": 9,
                "ideal_slot": "same_side_half_space_ahead",
                "ideal_slot_rejected_reason": "target_too_far",
                "target_too_far": True,
                "pocket_attempted": True,
                "pocket_selected": False,
                "pocket_rejected_reason": "opponent_too_close",
                "skip_reason": "no_reachable_slot",
                "assignment_created": False,
                "support_version": "v2_2_reachable_triangle",
            }
        ]
    elif kind == "legacy":
        support = [
            {
                "type": "advanced_offensive_support",
                "cycle": 110,
                "player_unum": 10,
                "carrier_unum": 9,
                "skip_reason": "no_reachable_slot",
                "ideal_slot_rejected_reason": "target_too_far",
                "pocket_rejected_reason": "opponent_too_close",
                "assignment_created": False,
                "support_version": "v2_2_reachable_triangle",
            }
        ]
    else:
        raise ValueError(kind)

    return base_meta, snaps, cycles, support


def write_fixture(tmp: Path, kind: str) -> Path:
    meta, snaps, cycles, support = fixture_support_rows(kind)
    m = tmp / f"match_{kind}" / "match_inner"
    _write(m / "match_meta.jsonl", [meta])
    _write(m / "cycle_snapshot.jsonl", cycles)
    _write(m / "support_analysis.jsonl", snaps + support)
    (m / "logs").mkdir(exist_ok=True)
    (m / "logs" / "rcssserver.log").write_text("Simulator Random Seed: 99\n")
    return tmp / f"match_{kind}"


def test_analyzer_funnels():
    tmp = Path(tempfile.mkdtemp(prefix="pv_v221_fix_"))
    try:
        # 1 primary valid
        root = write_fixture(tmp, "primary_valid")
        _, summary = aos.build_assignments(aos.find_match_dirs(root)[0])
        f = summary["funnel"]["v221_pocket_search_funnel"]
        assert f["primary_pocket_generated"] == 1
        assert f["alternative_candidates_generated_events"] == 0

        # 2 alt valid
        root = write_fixture(tmp, "alt_valid")
        _, summary = aos.build_assignments(aos.find_match_dirs(root)[0])
        f = summary["funnel"]["v221_pocket_search_funnel"]
        assert f["alternative_candidate_selected"] == 1
        assert f["alternative_reject_reasons"].get("opponent_too_close") == 1

        # 3 all blocked
        root = write_fixture(tmp, "all_blocked")
        _, summary = aos.build_assignments(aos.find_match_dirs(root)[0])
        f = summary["funnel"]["v221_pocket_search_funnel"]
        assert f["alternative_candidate_selected"] == 0
        assert summary["funnel"]["support_event_partition"]["skip"].get("no_reachable_slot") == 1

        # 4 semantics violation reason preserved
        root = write_fixture(tmp, "semantics_violation")
        _, summary = aos.build_assignments(aos.find_match_dirs(root)[0])
        f = summary["funnel"]["v221_pocket_search_funnel"]
        assert f["alternative_reject_reasons"].get("slot_semantics_violation") == 1

        # 5 flag false / 6 legacy: no search fields → zeros, no crash
        for kind in ("flag_false", "legacy"):
            root = write_fixture(tmp, kind)
            _, summary = aos.build_assignments(aos.find_match_dirs(root)[0])
            f = summary["funnel"]["v221_pocket_search_funnel"]
            assert f["alternative_candidates_generated_events"] == 0
            assert f["legacy_compatible"] is True
            assert summary["funnel"]["no_reachable_slot_decomposition"]["events"] == 1

        print("OK analyzer_funnels")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_flag_false_bit_compat_keys():
    """Flag-false fixture must not invent pocket_search keys (control schema)."""
    meta, _, _, support = fixture_support_rows("flag_false")
    assert meta["use_advanced_offensive_support_v221_pocket_search"] is False
    row = support[0]
    assert "pocket_search_attempted" not in row
    assert row["pocket_rejected_reason"] == "opponent_too_close"
    assert row["skip_reason"] == "no_reachable_slot"
    print("OK flag_false_schema")


def main() -> int:
    test_semantics_helpers()
    test_generation_order_and_cap()
    test_deterministic_tiebreak()
    test_rotate_scale_primary_skip_geometry()
    test_flag_false_bit_compat_keys()
    test_analyzer_funnels()
    print("FIXTURES_OK v221_pocket_search")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
