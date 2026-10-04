#!/usr/bin/env python3
"""Fixtures for assignment outcome analyzer (no real matches)."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_assignments as aos  # noqa: E402


def _write(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def fixture_triple_create(tmp: Path) -> Path:
    """One unique assignment logged three ways + actuation hold/release."""
    m = tmp / "match_1" / "match_fixture_right"
    _write(
        m / "match_meta.jsonl",
        [
            {
                "type": "match_meta",
                "side": "right",
                "team": "Rinobot-Team",
                "opponent": "HELIOS2025",
                "use_advanced_offensive_support_v22": True,
                "advanced_support_v22_carrier_min_x": 18.0,
            }
        ],
    )
    _write(
        m / "cycle_snapshot.jsonl",
        [{"type": "cycle_snapshot", "cycle": c, "play_mode": "play_on"} for c in range(0, 200, 50)],
    )
    rows = [
        {
            "type": "offensive_support_snapshot",
            "cycle": 100,
            "ball_carrier_unum": 9,
            "ball_carrier_pos": {"x": 20.0, "y": -10.0},
            "ball_pos": {"x": 20.0, "y": -10.0},
            "num_safe_forward_pass_options": 0,
            "num_teammates_ahead_central_half_space": 0,
            "average_x_gap_from_carrier_to_support_line": 8.0,
            "teammates": [
                {"unum": 10, "pos": {"x": 12.0, "y": 0.0}, "ahead_of_ball": False},
                {"unum": 11, "pos": {"x": 18.0, "y": -8.0}, "ahead_of_ball": False},
            ],
        },
        {
            "type": "advanced_offensive_support",
            "cycle": 100,
            "player_unum": 11,
            "carrier_unum": 9,
            "carrier_pos": {"x": 20.0, "y": -10.0},
            "player_pos": {"x": 15.0, "y": -12.0},
            "selected_slot": "reachable_half_space_pocket",
            "assigned_target": {"x": 22.0, "y": -6.0},
            "distance_to_target_at_assignment": 6.0,
            "assignment_created": True,
            "assignment_active": True,
            "assignment_released": False,
            "applied": True,
            "support_version": "v2_2_reachable_triangle",
        },
        {
            "type": "advanced_support_actuation",
            "cycle": 100,
            "self_unum": 11,
            "carrier_unum": 9,
            "assignment_id": "11_100",
            "assignment_created_cycle": 100,
            "assignment_age_cycles": 0,
            "assignment_created": True,
            "held_assignment": False,
            "slot_type": "reachable_half_space_pocket",
            "self_x": 15.0,
            "self_y": -12.0,
            "carrier_x": 20.0,
            "carrier_y": -10.0,
            "target_x": 22.0,
            "target_y": -6.0,
            "distance_to_target_before": 6.0,
            "dist_thr": 1.0,
            "off_gotopoint_called": True,
            "off_gotopoint_result": True,
            "fallback_turn_called": False,
            "selected_movement_module": "v2_2_reachable_triangle",
            "support_version": "v2_2_reachable_triangle",
        },
        {
            "type": "advanced_offensive_support_persistence",
            "cycle": 100,
            "carrier_unum": 9,
            "support_slot": "reachable_half_space_pocket",
            "assignment_created": True,
            "assignment_active": True,
            "assignment_released": False,
            "hold_cycles": 8,
            "support_version": "v2_2_reachable_triangle",
        },
        {
            "type": "advanced_support_actuation",
            "cycle": 103,
            "self_unum": 11,
            "carrier_unum": 9,
            "assignment_id": "11_100",
            "assignment_created_cycle": 100,
            "assignment_age_cycles": 3,
            "assignment_created": False,
            "held_assignment": True,
            "slot_type": "reachable_half_space_pocket",
            "self_x": 18.0,
            "self_y": -9.0,
            "target_x": 22.0,
            "target_y": -6.0,
            "distance_to_target_before": 4.0,
            "dist_thr": 1.0,
            "off_gotopoint_result": True,
            "fallback_turn_called": False,
            "selected_movement_module": "v2_2_reachable_triangle",
        },
        {
            "type": "advanced_support_actuation",
            "cycle": 108,
            "self_unum": 11,
            "carrier_unum": 9,
            "assignment_id": "11_100",
            "assignment_created_cycle": 100,
            "assignment_age_cycles": 8,
            "assignment_created": False,
            "selected_movement_module": "release_before_next_module",
            "release_reason": "expired",
            "slot_type": "reachable_half_space_pocket",
            "self_x": 20.0,
            "self_y": -7.0,
            "target_x": 22.0,
            "target_y": -6.0,
            "distance_to_target_before": 2.2,
        },
        {
            "type": "advanced_offensive_support",
            "cycle": 108,
            "player_unum": 11,
            "carrier_unum": 9,
            "selected_slot": "reachable_half_space_pocket",
            "assignment_created": False,
            "assignment_released": True,
            "release_reason": "expired",
            "support_version": "v2_2_reachable_triangle",
        },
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
        },
    ]
    _write(m / "support_analysis.jsonl", rows)
    (m / "logs").mkdir(exist_ok=True)
    (m / "logs" / "rcssserver.log").write_text("Simulator Random Seed: 42\n")
    return tmp


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="pv_assign_fix_"))
    try:
        root = fixture_triple_create(tmp)
        report = aos.analyze_root(root)
        dedup = {r["metric"]: r for r in report["dedup_table"]}
        assert dedup["assignment_created"]["raw"] == 3, dedup["assignment_created"]
        assert dedup["assignment_created"]["unique"] == 1, dedup["assignment_created"]
        assert dedup["assignments_complete_with_release"]["unique"] == 1
        assert len(report["assignments"]) == 1
        a = report["assignments"][0]
        assert a["self_unum"] == 11
        assert a["assignment_created_cycle"] == 100
        assert a["release_reason"] == "expired"
        assert a["active_cycles"] == 2
        assert a["dist_initial"] == 6.0
        # funnel NRS
        msum = report["match_summaries"][0]
        assert msum["funnel"]["support_event_partition"]["skip"].get("no_reachable_slot") == 1
        print("FIXTURES_OK")
        print("  triple_create_raw=3 unique=1")
        print("  release_unique=1")
        print("  nrs_skip=1")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
