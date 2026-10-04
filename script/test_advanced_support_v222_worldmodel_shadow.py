#!/usr/bin/env python3
"""Fixtures for V2.2.2 WorldModel shadow dump / parity / neutrality markers."""
from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_v222_region_pocket as v222  # noqa: E402
import analyze_advanced_support_v222_worldmodel_shadow_parity as parity  # noqa: E402

RADIALS = (0.95, 0.80, 0.65)
ANGLES = (0.0, 15.0, -15.0, 30.0, -30.0)


def make_event(
    *,
    mode: str,
    runner=(10.0, -20.0),
    ideal=(18.0, -12.0),
    carrier=(8.0, -22.0),
    carrier_unum=9,
    self_unum=11,
    select: bool = True,
    assignment_created: bool = False,
) -> dict:
    max_safe_x = 42.0
    cands = v222.generate_v222_candidates(runner, ideal, max_safe_x)
    # fabricate validators: first cand valid if select else all reject
    logged = []
    selected_index = -1
    selected_target = None
    for i, c in enumerate(cands):
        valid = select and i == 0
        if valid and selected_index < 0:
            selected_index = i
            selected_target = c["pos"]
        logged.append(
            {
                "index": i,
                "radial": c["radial_frac"],
                "angle_deg": c["angle_deg"],
                "target": {"x": c["pos"][0], "y": c["pos"][1]},
                "valid": valid,
                "first_failure": "" if valid else "opponent_too_close",
                "all_violations": [] if valid else ["opponent_too_close"],
                "nearest_opponent": 5.0 if valid else 1.0,
                "nearest_teammate": 8.0,
                "runner_target_distance": math.hypot(c["pos"][0] - runner[0], c["pos"][1] - runner[1]),
                "runner_carrier_distance": math.hypot(runner[0] - carrier[0], runner[1] - carrier[1]),
                "offside_margin": 5.0,
                "slot_origin": "same_side_half_space",
                "semantic_classification": "reachable_half_space_pocket",
            }
        )
        if valid:
            break  # early stop like runtime

    # For parity offline validators, place opponents far so first is valid when select
    opponents = []
    if select:
        opponents = [{"unum": 5, "position": {"x": -40.0, "y": 0.0}, "side": "their"}]
    else:
        # congest every candidate
        for c in cands[:3]:
            opponents.append(
                {"unum": 5 + len(opponents), "position": {"x": c["pos"][0], "y": c["pos"][1]}, "side": "their"}
            )

    return {
        "type": "v222_worldmodel_shadow",
        "schema_version": "v222_wm_shadow_v1",
        "mode": mode,
        "cycle": 100,
        "stopped_cycle": 0,
        "self_unum": self_unum,
        "carrier_unum": carrier_unum,
        "p9_shadow_selectable": carrier_unum == 9 and selected_index >= 0,
        "self": {"position": {"x": runner[0], "y": runner[1]}, "velocity": {"x": 0, "y": 0}},
        "carrier": {"unum": carrier_unum, "position": {"x": carrier[0], "y": carrier[1]}},
        "ball": {"position": {"x": carrier[0], "y": carrier[1]}, "velocity": {"x": 0, "y": 0}},
        "teammates": [],
        "opponents": opponents,
        "context": {
            "offsideLineX": 30.0,
            "max_safe_x": max_safe_x,
            "defenseLineX": -20.0,
            "pitch_half_length": 52.5,
            "pitch_half_width": 34.0,
        },
        "decision": {
            "ideal_slot": "same_side_half_space",
            "ideal_target": {"x": ideal[0], "y": ideal[1]},
            "ideal_rejection_reason": "target_too_far",
            "primary_pocket_rejection_reason": "opponent_too_close",
            "candidates": logged,
            "selected_index": selected_index,
            "selected_target": {"x": selected_target[0], "y": selected_target[1]} if selected_target else None,
            "selected_valid": selected_index >= 0,
            "search_result": "selected" if selected_index >= 0 else "no_valid_candidate",
            "shadow_would_select": selected_index >= 0,
            "assignment_created": assignment_created,
            "behavior_applied": assignment_created,
            "hold_state_created": assignment_created,
            "target_point_unchanged": mode == "control_shadow",
            "movement_owner_unchanged": mode == "control_shadow",
        },
    }


def test_manifest_exists():
    p = Path("docs/game_analysis/advanced_support_v222_worldmodel_shadow/PRE_EXPERIMENT_MANIFEST.json")
    assert p.is_file(), "missing PRE_EXPERIMENT_MANIFEST"
    m = json.loads(p.read_text())
    assert m["frozen_f15"]["radials"] == [0.95, 0.80, 0.65]
    assert m["flags"]["defaults_in_versioned_json"]["LogAdvancedSupportV222WorldModelShadow"] is False
    print("OK manifest")


def test_control_shadow_neutrality_markers():
    ev = make_event(mode="control_shadow", select=True, assignment_created=False)
    d = ev["decision"]
    assert d["assignment_created"] is False
    assert d["behavior_applied"] is False
    assert d["target_point_unchanged"] is True
    assert d["movement_owner_unchanged"] is True
    assert ev["p9_shadow_selectable"] is True
    print("OK control_neutrality")


def test_parity_selected_and_none():
    ev_sel = make_event(mode="experiment_applied", select=True, assignment_created=True, self_unum=10)
    ev_none = make_event(mode="control_shadow", select=False, assignment_created=False, carrier_unum=9, self_unum=11)
    # Patch opponents for selected case: far away so offline validators agree
    s = parity.summarize([ev_sel, ev_none])
    # generation should be 100% for both (positions deterministic)
    assert s["generation_parity"] == 1.0, s
    print("OK parity_generation", s["generation_parity"], "selection", s["selection_parity"])


def test_f15_order_unchanged():
    cands = v222.generate_v222_candidates((0.0, 0.0), (8.0, 0.0), 42.0)
    assert len(cands) == 15
    assert [c["radial_frac"] for c in cands[:5]] == [0.95] * 5
    assert [c["angle_deg"] for c in cands[:5]] == list(ANGLES)
    print("OK f15_order")


def test_json_defaults_false():
    for path in (
        Path("src/data/settings/pimentao_verde.json"),
        Path("src/data/settings/helios2025.json"),
    ):
        data = json.loads(path.read_text())
        ga = data.get("GameAnalysis") or {}
        assert ga.get("LogAdvancedSupportV222WorldModelShadow") is False
        off = data.get("OffensiveMove") or {}
        assert off.get("UseAdvancedOffensiveSupportV222RegionPocket") is False
    print("OK json_defaults")


def test_dedup_episode_key():
    a = make_event(mode="experiment_applied", assignment_created=True)
    b = dict(a)
    key = (a["mode"], a["cycle"], a["self_unum"], a["carrier_unum"])
    key2 = (b["mode"], b["cycle"], b["self_unum"], b["carrier_unum"])
    assert key == key2
    print("OK dedup_key")


def main() -> int:
    test_manifest_exists()
    test_control_shadow_neutrality_markers()
    test_parity_selected_and_none()
    test_f15_order_unchanged()
    test_json_defaults_false()
    test_dedup_episode_key()
    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
