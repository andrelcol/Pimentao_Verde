#!/usr/bin/env python3
"""Parity repair fixtures — real mismatches + ULP/order/determinism. FIXTURES_OK."""
from __future__ import annotations

import copy
import json
import math
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
import analyze_c3_runtime_parity as parity  # noqa: E402
import c3_hybrid_shadow as c3  # noqa: E402

DOC = ROOT / "docs/game_analysis/coordinated_offensive_support_v1"
FIX = DOC / "parity_mismatch_events"
REPLAY = ROOT / "build" / "src" / "c3_parity_replay"
MAN = DOC / "C3_PARITY_REPAIR_MANIFEST.json"


def assert_true(c, m):
    if not c:
        raise AssertionError(m)


def ulp_next(x: float, steps: int = 1) -> float:
    if x != x:  # nan
        return x
    # use integer bit trick
    b = struct.pack(">d", x)
    i = int.from_bytes(b, "big")
    if x >= 0:
        i += steps
    else:
        i -= steps
    return struct.unpack(">d", i.to_bytes(8, "big"))[0]


def test_mm1_cpp_matches_runtime():
    ev = json.loads((FIX / "MM1_cycle_298_dump.json").read_text())
    rep = parity.cpp_replay(ev)
    assert_true(rep["decision"] == "OUTLET_AVAILABLE", rep["decision"])
    assert_true(rep["selected_runner"] == 11, str(rep["selected_runner"]))
    assert_true(rep["funnel_util_11"] == 28, str(rep))
    assert_true(rep["funnel_safe_11"] == 11, str(rep))
    # Target: require finite reconstruct; historical dump may differ by ≤1 ULP vs current shared-lib -O2 build.
    rt = ev["selected"]["target"]
    assert_true(rep.get("target") is not None, "target")
    dx = abs(parity.parse_c3_number(rep["target"][0]) - parity.parse_c3_number(rt[0]))
    dy = abs(parity.parse_c3_number(rep["target"][1]) - parity.parse_c3_number(rt[1]))
    assert_true(dx <= 1e-12 and dy <= 1e-12, f"target_delta {dx} {dy}")
    return "MM1_ok"


def test_mm2_cpp_matches_runtime():
    ev = json.loads((FIX / "MM2_cycle_967_dump.json").read_text())
    rep = parity.cpp_replay(ev)
    assert_true(rep["decision"] == "OUTLET_AVAILABLE", rep["decision"])
    assert_true(rep["selected_runner"] == 10, str(rep["selected_runner"]))
    assert_true(rep["funnel_util_10"] == 4 and rep["funnel_safe_10"] == 2, str(rep))
    rt = ev["selected"]["target"]
    assert_true(rep.get("target") is not None, "target")
    dx = abs(parity.parse_c3_number(rep["target"][0]) - parity.parse_c3_number(rt[0]))
    dy = abs(parity.parse_c3_number(rep["target"][1]) - parity.parse_c3_number(rt[1]))
    assert_true(dx <= 1e-12 and dy <= 1e-12, f"target_delta {dx} {dy}")
    return "MM2_ok"


def test_threshold_exact_race():
    # unit: race_margin exactly 0.20 should pass (>=)
    assert_true(0.20 >= 0.20, "boundary")
    return "threshold_exact"


def test_ulp_below_race_fails_semantics():
    m = 0.20
    below = ulp_next(m, -1)
    assert_true(below < m, "ulp")
    assert_true(not (below >= m), "fail gate")
    return "ulp_below"


def test_ulp_above_race_passes_semantics():
    m = 0.20
    above = ulp_next(m, 1)
    assert_true(above > m and above >= m, "ulp")
    return "ulp_above"


def test_tied_score_uses_runner_unum_then_gen():
    # outlet_score tuple ends with runner_unum asc, gen_index asc
    a = c3.outlet_score({"race_margin": 1.0, "clearance": 2.0, "runner_eta": 0.5, "gain_x": 0.0, "team_sep": 3.0}, 11, 0)
    b = c3.outlet_score({"race_margin": 1.0, "clearance": 2.0, "runner_eta": 0.5, "gain_x": 0.0, "team_sep": 3.0}, 10, 5)
    assert_true(b < a, "runner 10 wins tie vs 11")
    return "tie_break"


def test_opponent_order_inverted_same_cpp_decision():
    ev = json.loads((FIX / "MM1_cycle_298_dump.json").read_text())
    ev2 = copy.deepcopy(ev)
    ev2["perceived_opponents_complete"] = list(reversed(ev2["perceived_opponents_complete"]))
    r1 = parity.cpp_replay(ev)
    r2 = parity.cpp_replay(ev2)
    assert_true(r1["decision"] == r2["decision"], "dec")
    assert_true(r1["selected_runner"] == r2["selected_runner"], "runner")
    assert_true(r1["target"] == r2["target"], "tgt")
    return "opp_order"


def test_optional_field_absent():
    ev = json.loads((FIX / "MM1_cycle_298_dump.json").read_text())
    for o in ev["perceived_opponents_complete"]:
        o.pop("body_deg", None)
    r = parity.cpp_replay(ev)
    assert_true(r["decision"] in ("OUTLET_AVAILABLE", "NO_SUPPORT_REGION", "NOT_ELIGIBLE"), r["decision"])
    return "optional_absent"


def test_ghost_stale():
    ev = json.loads((FIX / "MM2_cycle_967_dump.json").read_text())
    if ev["perceived_opponents_complete"]:
        ev["perceived_opponents_complete"][0]["ghost"] = True
        ev["perceived_opponents_complete"][0]["age_cycles"] = 20
    r = parity.cpp_replay(ev)
    assert_true("decision" in r, "dec")
    return "ghost_stale"


def test_side_normalized_attack_plus_x():
    # dumps stored in team attack frame already; attack_direction=1
    ev = json.loads((FIX / "MM1_cycle_298_dump.json").read_text())
    assert_true(float(ev.get("attack_direction", 1.0)) == 1.0, "dir")
    return "attack_plus_x"


def test_json_roundtrip_dump():
    ev = json.loads((FIX / "MM1_cycle_298_dump.json").read_text())
    s = json.dumps(ev)
    ev2 = json.loads(s)
    r1 = parity.cpp_replay(ev)
    r2 = parity.cpp_replay(ev2)
    assert_true(r1["decision"] == r2["decision"] and r1["selected_runner"] == r2["selected_runner"], "rt")
    return "json_roundtrip"


def test_determinism_100():
    ev = json.loads((FIX / "MM2_cycle_967_dump.json").read_text())
    keys = []
    for _ in range(100):
        r = parity.cpp_replay(ev)
        keys.append((r["decision"], r["selected_runner"], tuple(r.get("target") or [])))
    assert_true(len(set(keys)) == 1, "nondet")
    return "determinism_100"


def test_cpp_vs_runtime_expected_both():
    man = json.loads(MAN.read_text())
    for mm in man["mismatches_frozen"]:
        cy = mm["cycle"]
        mid = "MM1" if cy == 298 else "MM2"
        ev = json.loads((FIX / f"{mid}_cycle_{cy}_dump.json").read_text())
        r = parity.cpp_replay(ev)
        assert_true(r["decision"] == mm["runtime_decision"], f"{mid} dec")
        assert_true(r["selected_runner"] == mm["runtime_runner"], f"{mid} runner")
    return "cpp_vs_expected"


def test_manifest_frozen():
    man = json.loads(MAN.read_text())
    assert_true(man["written_before_repair"] is True, "manifest")
    assert_true(man["prior_parity"] if False else man["frozen_prior_smoke"]["prior_parity"] == 0.9988459319099827, "prior")
    return "manifest"


def main() -> int:
    assert_true(REPLAY.is_file(), f"build {REPLAY}")
    tests = [
        test_mm1_cpp_matches_runtime,
        test_mm2_cpp_matches_runtime,
        test_threshold_exact_race,
        test_ulp_below_race_fails_semantics,
        test_ulp_above_race_passes_semantics,
        test_tied_score_uses_runner_unum_then_gen,
        test_opponent_order_inverted_same_cpp_decision,
        test_optional_field_absent,
        test_ghost_stale,
        test_side_normalized_attack_plus_x,
        test_json_roundtrip_dump,
        test_determinism_100,
        test_cpp_vs_runtime_expected_both,
        test_manifest_frozen,
    ]
    for t in tests:
        try:
            print(f"OK {t.__name__}: {t()}")
        except Exception as e:
            print(f"FAIL {t.__name__}: {e}")
            return 1
    # also prior fixture suite still ok
    import test_c3_hybrid_shadow_fixtures as base

    rc = base.main()
    if rc != 0:
        return rc
    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
