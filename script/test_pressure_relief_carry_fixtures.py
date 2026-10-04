#!/usr/bin/env python3
"""Minimal fixtures for pressure-relief carry offline evaluator."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
import pressure_relief_carry_offline as prc  # noqa: E402

DOC = ROOT / "docs/game_analysis/p9_pressure_relief_carry_v1"


def assert_true(c, m):
    if not c:
        raise AssertionError(m)


def synthetic_event(**kw):
    # Minimal C3-like dump in attack frame
    base = {
        "type": "c3_hybrid_shadow",
        "schema_version": "c3_hybrid_shadow_v2",
        "cycle": 100,
        "playmode": "play_on",
        "decision": "NO_SUPPORT_REGION",
        "evaluation_index_in_possession": 0,
        "possession_id": "t",
        "p9": {
            "unum": 9,
            "pos": [0.0, 0.0],
            "vel": [0.0, 0.0],
            "body_deg": 0.0,
            "kickable": True,
            "is_carrier": True,
        },
        "ball": {"pos": [0.2, 0.0], "vel": [0.0, 0.0], "pos_count": 0, "vel_count": 0, "ghost": False},
        "perceived_opponents_complete": [
            {"unum": 5, "pos": [3.0, 0.5], "vel": [0, 0], "ghost": False, "valid": True, "age_cycles": 0},
            {"unum": 6, "pos": [4.0, -4.0], "vel": [0, 0], "ghost": False, "valid": True, "age_cycles": 0},
        ],
        "perceived_teammates_complete": [
            {"unum": 9, "pos": [0.0, 0.0], "vel": [0, 0], "ghost": False, "valid": True},
            {"unum": 8, "pos": [-12.0, 2.0], "vel": [0, 0], "ghost": False, "valid": True},
            {"unum": 10, "pos": [-5.0, 12.0], "vel": [0, 0], "ghost": False, "valid": True},
        ],
        "no_support": {"carrier_fallback_class": "LATERAL_ESCAPE", "fallback_executed": False},
        "selected": {"classification": "utility_empty"},
        "_match": "synth",
    }
    base.update(kw)
    return base


def test_manifest_before_replay():
    man = json.loads((DOC / "OFFLINE_DESIGN_MANIFEST.json").read_text())
    assert_true(man["written_before_replay"] is True, "manifest")
    return "manifest"


def test_safe_back_excluded():
    ev = synthetic_event()
    ev["no_support"]["carrier_fallback_class"] = "SAFE_BACK_PASS"
    r = prc.evaluate_event(ev, "D0_ONE_ACTION_CARRY")
    assert_true(not r["eligible"], "elig")
    assert_true("safe_back_pass_preferred" in r["exclusions"], "ex")
    return "safe_back"


def test_selects_safe_corridor():
    # Opp close in front → prefer lateral escape
    ev = synthetic_event()
    r = prc.evaluate_event(ev, "D0_ONE_ACTION_CARRY")
    assert_true(r["n_safe"] >= 1, "safe")
    assert_true(r["eligible"], "elig")
    assert_true(r["selected"]["metrics"]["sideline_margin"] >= 1.5, "side")
    return "select"


def test_hard_gate_sideline():
    ev = synthetic_event()
    ev["p9"]["pos"] = [0.0, 33.0]
    ev["ball"]["pos"] = [0.2, 33.0]
    r = prc.evaluate_event(ev, "D0_ONE_ACTION_CARRY")
    # many candidates fail sideline; may be dry
    assert_true(r["n_raw"] > 0, "raw")
    return "sideline"


def test_determinism():
    ev = synthetic_event()
    keys = []
    for _ in range(20):
        r = prc.evaluate_event(ev, "D0_ONE_ACTION_CARRY")
        sel = r["selected"]
        keys.append((r["eligible"], None if not sel else (sel["dir_deg"], sel["radius"])))
    assert_true(len(set(keys)) == 1, "det")
    return "determinism"


def test_offline_results_exist():
    r = json.loads((DOC / "OFFLINE_RESULTS.json").read_text())
    assert_true(r["verdict"] == "ONE_ACTION_CARRY_FEASIBLE", r["verdict"])
    assert_true(r["chosen_specification"] == "D0_ONE_ACTION_CARRY", "chosen")
    return "results"


def main():
    tests = [
        test_manifest_before_replay,
        test_safe_back_excluded,
        test_selects_safe_corridor,
        test_hard_gate_sideline,
        test_determinism,
        test_offline_results_exist,
    ]
    for t in tests:
        print(f"OK {t.__name__}: {t()}")
    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
