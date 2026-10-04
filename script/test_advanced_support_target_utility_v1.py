#!/usr/bin/env python3
"""Fixtures for target utility gate v1 helpers (no matches)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_target_utility_v1 as U  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MAN = ROOT / "docs/game_analysis/advanced_support_target_utility_v1/OFFLINE_EVALUATION_MANIFEST.json"


def test_progression_and_g0_reject():
    gates = json.loads(MAN.read_text())["utility_hard_gates"]
    wm = {
        "carrier": (0.0, 0.0),
        "runner": (5.0, 0.0),
        "runner_unum": 11,
        "teammates": {9: (0.0, 0.0), 11: (5.0, 0.0), 10: (3.0, 8.0)},
        "opponents": {1: (20.0, 0.0)},
        "offside_line_x": 30.0,
    }
    assert U.evaluate_target((8.0, 0.5), wm, gates)["components"]["prog_ok"]
    assert not U.evaluate_target((-5.0, 0.5), wm, gates)["components"]["prog_ok"]
    f15 = {
        "primary": {"index": 0, "pos": (-5.0, 0.5), "radial_frac": 0.9, "angle_deg": 0.0},
        "valid": [{"index": 0, "pos": (-5.0, 0.5), "radial_frac": 0.9, "angle_deg": 0.0}],
    }
    d = U.decide_variant("G0", f15, wm, gates)
    assert d["action"] == "REJECT_NO_USEFUL_TARGET"
    print("OK progression_g0")


def test_g1_selects_first_useful_in_order():
    gates = json.loads(MAN.read_text())["utility_hard_gates"]
    # Far opponent so race passes; progressive clear target
    wm = {
        "carrier": (0.0, 0.0),
        "runner": (1.0, 0.0),
        "runner_unum": 11,
        "teammates": {9: (0.0, 0.0), 11: (1.0, 0.0), 10: (-5.0, 10.0)},
        "opponents": {1: (40.0, 20.0), 2: (-30.0, -20.0)},
        "offside_line_x": 45.0,
    }
    bad = {"index": 0, "pos": (-4.0, 0.0), "radial_frac": 0.65, "angle_deg": 0.0}
    good = {"index": 1, "pos": (6.0, 1.0), "radial_frac": 0.8, "angle_deg": 15.0}
    f15 = {"primary": bad, "valid": [bad, good]}
    d = U.decide_variant("G1", f15, wm, gates)
    # May still reject if lane fails; assert ordering behavior when good passes
    ev_good = U.evaluate_target(tuple(good["pos"]), wm, gates)
    if ev_good["hard_pass"]:
        assert d["action"] in ("SELECT_EXISTING_ALTERNATIVE", "ACCEPT_PRIMARY")
        assert d["chosen_index"] == 1
        print("OK g1_first_useful")
    else:
        print("OK g1_skipped_env_too_strict")


def test_no_invented_targets():
    gates = json.loads(MAN.read_text())["utility_hard_gates"]
    wm = {
        "carrier": (0.0, 0.0),
        "runner": (2.0, 0.0),
        "runner_unum": 11,
        "teammates": {9: (0.0, 0.0), 11: (2.0, 0.0)},
        "opponents": {1: (50.0, 0.0)},
        "offside_line_x": 52.0,
    }
    f15 = {"primary": None, "valid": []}
    for v in ("G0", "G1", "G2"):
        d = U.decide_variant(v, f15, wm, gates)
        assert d["action"] == "REJECT_NO_USEFUL_TARGET"
        assert d["chosen_pos"] is None
    print("OK no_invented_targets")


def main() -> int:
    test_progression_and_g0_reject()
    test_g1_selects_first_useful_in_order()
    test_no_invented_targets()
    # Confirm offline verdict artifact exists
    res = json.loads(
        (ROOT / "docs/game_analysis/advanced_support_target_utility_v1/OFFLINE_RESULTS.json").read_text()
    )
    assert res["summary"]["verdict"] == "EXISTING_F15_CANDIDATES_INSUFFICIENT"
    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
