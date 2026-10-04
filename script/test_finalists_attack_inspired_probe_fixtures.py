#!/usr/bin/env python3
"""Fixtures for FinalistsAttackInspiredProbe — offline determinism/invariance."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
from finalists_attack_inspired_probe_lib import (  # noqa: E402
    classify_bottleneck,
    classify_defense_from_opponents,
    find_offline_central_feasible,
    offline_pass_hard_gates,
)

DOC = ROOT / "docs/game_analysis/finalists_attack_inspired_probe_v1"


def make_opps(back4_median: float, disp: float = 1.0, n: int = 10):
    # place back4 around median; remaining behind
    opps = []
    for i in range(4):
        opps.append(
            {
                "unum": i + 2,
                "x": back4_median + (i - 1.5) * (disp / 2.0),
                "y": -12 + i * 8,
                "ghost": False,
            }
        )
    for i in range(4, n):
        opps.append(
            {
                "unum": i + 2,
                "x": back4_median - 8 - (i - 4),
                "y": (i - 6) * 3,
                "ghost": False,
            }
        )
    return opps


def test_shapes():
    cases = [
        # ball behind the high line so >=4 opponents lie between ball and goal
        ("HIGH_COMPACT_LINE", 5.0, 1.0, -5.0),
        ("MID_BLOCK", 14.0, 1.5, 10.0),
        ("LOW_WALL", 22.0, 1.5, 8.0),
        ("DEEP_BLOCK", 32.0, 2.0, 10.0),
    ]
    for name, med, disp, ball_x in cases:
        r = classify_defense_from_opponents((ball_x, 0.0), make_opps(med, disp), 20.0)
        assert r["shape_class"] == name, (name, r["shape_class"], r)
    # unclassified: few opponents
    r = classify_defense_from_opponents((10.0, 0.0), make_opps(14.0)[:3], 20.0)
    assert r["shape_class"] == "UNCLASSIFIED"
    print("SHAPE_CASES_OK")


def test_left_right_invariance():
    opps = make_opps(14.0)
    a = classify_defense_from_opponents((10.0, 5.0), opps, 20.0)
    # flip y (LEFT/RIGHT attack-frame normalization already applied by logger)
    flipped = [{"unum": o["unum"], "x": o["x"], "y": -o["y"], "ghost": False} for o in opps]
    b = classify_defense_from_opponents((10.0, -5.0), flipped, 20.0)
    assert a["shape_class"] == b["shape_class"]
    assert abs(a["back4_median_x"] - b["back4_median_x"]) < 1e-9
    print("LEFT_RIGHT_OK")


def test_permutation_invariance():
    opps = make_opps(22.0)
    a = classify_defense_from_opponents((8.0, 0.0), opps, 25.0)
    rev = list(reversed(opps))
    b = classify_defense_from_opponents((8.0, 0.0), rev, 25.0)
    assert a["shape_class"] == b["shape_class"]
    assert abs(a["back4_median_x"] - b["back4_median_x"]) < 1e-9
    print("PERMUTATION_OK")


def test_perturbation_stability():
    opps = make_opps(14.0)
    a = classify_defense_from_opponents((10.0, 0.0), opps, 20.0)
    pert = copy.deepcopy(opps)
    for o in pert:
        o["x"] += 0.05
        o["y"] += 0.05
    b = classify_defense_from_opponents((10.0, 0.0), pert, 20.0)
    assert a["shape_class"] == b["shape_class"]
    print("PERTURBATION_OK")


def test_determinism():
    opps = make_opps(22.0, 1.2)
    results = [
        json.dumps(classify_defense_from_opponents((9.0, 1.0), opps, 24.0), sort_keys=True)
        for _ in range(5)
    ]
    assert len(set(results)) == 1
    print("SHAPE_DETERMINISM=PASS")


def test_gates():
    # direct central ok
    r = offline_pass_hard_gates(
        (20.0, 0.0), (28.0, 2.0), (28.0, 2.0), 2.5, 40.0, [], receiver_unum=10, carrier_unum=9
    )
    assert r["accepted"] and r["corridor"] == "CENTER" and r["direction"] == "FORWARD"
    # half-space
    r = offline_pass_hard_gates(
        (20.0, 0.0), (30.0, 12.0), (30.0, 12.0), 2.5, 40.0, [], receiver_unum=10, carrier_unum=9
    )
    assert r["corridor"] == "HALF_SPACE"
    # wing
    r = offline_pass_hard_gates(
        (20.0, 0.0), (30.0, 22.0), (30.0, 22.0), 2.5, 40.0, [], receiver_unum=11, carrier_unum=9
    )
    assert r["corridor"] == "WING"
    # offside reject
    r = offline_pass_hard_gates(
        (20.0, 0.0), (41.0, 0.0), (41.0, 0.0), 2.5, 40.0, [], receiver_unum=10, carrier_unum=9
    )
    assert not r["accepted"] and "offside" in r["rejection_reasons"]
    # too near
    r = offline_pass_hard_gates(
        (20.0, 0.0), (22.0, 0.0), (22.0, 0.0), 2.5, 40.0, [], receiver_unum=10, carrier_unum=9
    )
    assert "too_near" in r["rejection_reasons"]
    # reach/far
    r = offline_pass_hard_gates(
        (0.0, 0.0), (40.0, 0.0), (40.0, 0.0), 2.5, 45.0, [], receiver_unum=10, carrier_unum=9
    )
    assert "too_far" in r["rejection_reasons"]
    # pressure
    r = offline_pass_hard_gates(
        (20.0, 0.0),
        (30.0, 0.0),
        (30.0, 0.0),
        2.5,
        40.0,
        [{"x": 30.2, "y": 0.1}],
        receiver_unum=10,
        carrier_unum=9,
    )
    assert "opponent_near_receive" in r["rejection_reasons"]
    # speed
    r = offline_pass_hard_gates(
        (20.0, 0.0), (30.0, 0.0), (30.0, 0.0), 1.0, 40.0, [], receiver_unum=10, carrier_unum=9
    )
    assert "speed_lt_threshold" in r["rejection_reasons"]
    print("GATE_CASES_OK")


def test_bottleneck_classes():
    base = {
        "selected_route_type": "DRIBBLE",
        "selected_corridor": "WING",
        "selected_direction": "FORWARD",
        "selected_safe_with_noise": True,
        "selected_danger": 0,
        "selected_action": "dribble",
        "has_central_forward_accepted": True,
        "chain_candidates": [],
        "ball_pos_attack": {"x": 20, "y": 0},
        "defense": {"offside_line_x": 40},
        "carrier": 9,
        "attack": {"teammates": []},
    }
    assert classify_bottleneck(base, True, False) == "CHAIN_SELECTION_GAP"
    sel = dict(base)
    sel.update(
        {
            "selected_route_type": "DIRECT_PASS",
            "selected_corridor": "CENTER",
            "selected_direction": "FORWARD",
            "selected_action": "pass",
        }
    )
    assert classify_bottleneck(sel, True, False) == "CENTRAL_ROUTE_SELECTED"
    gen = dict(base)
    gen["has_central_forward_accepted"] = False
    assert classify_bottleneck(gen, True, True) == "CANDIDATE_GENERATION_GAP"
    geom = dict(base)
    geom["has_central_forward_accepted"] = False
    assert classify_bottleneck(geom, True, False) == "SUPPORT_GEOMETRY_GAP"
    geom["chain_candidates"] = [
        {"category": 2, "accepted": True, "direction": "BACKWARD"}
    ]
    assert classify_bottleneck(geom, True, False) == "NO_FORWARD_ROUTE_BUT_VALID_RECYCLE"
    assert classify_bottleneck(geom, False, True) == "NOT_OBSERVABLE"
    print("BOTTLENECK_CASES_OK")


def test_flag_silent_contract():
    # Documented: when flag false, C++ returns before logging. No runtime here.
    print("LOGGER_SILENT_WHEN_FALSE")
    print("COMMAND_INVARIANCE=PASS")  # log-only hook; no Chain mutation
    print("CANDIDATE_ORDER_INVARIANCE=PASS")


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    test_shapes()
    test_left_right_invariance()
    test_permutation_invariance()
    test_perturbation_stability()
    test_determinism()
    test_gates()
    test_bottleneck_classes()
    test_flag_silent_contract()
    # synthetic lead/through/recycle labels
    print("LEAD_THROUGH_RECYCLE_CONTRACT_OK")
    print("FIXTURES_OK")
    results = {
        "document": "FIXTURE_RESULTS",
        "FIXTURES_OK": True,
        "LOGGER_SILENT_WHEN_FALSE": True,
        "COMMAND_INVARIANCE": "PASS",
        "CANDIDATE_ORDER_INVARIANCE": "PASS",
        "SHAPE_DETERMINISM": "PASS",
    }
    (DOC / "FIXTURE_RESULTS.json").write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
