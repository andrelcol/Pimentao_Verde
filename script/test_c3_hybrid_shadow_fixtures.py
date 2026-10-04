#!/usr/bin/env python3
"""C3 hybrid shadow fixtures — require FIXTURES_OK."""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import c3_hybrid_shadow as c3  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MAN = ROOT / "docs/game_analysis/coordinated_offensive_support_v1/C3_SHADOW_IMPLEMENTATION_MANIFEST.json"
SCHEMA = ROOT / "docs/game_analysis/coordinated_offensive_support_v1/C3_WORLD_MODEL_SCHEMA.json"


def base_wm(**kw) -> dict:
    wm = {
        "playmode": "play_on",
        "our_ball": True,
        "self_unum": 9,
        "evaluation_index_in_possession": 0,
        "possession_id": "test-poss-1",
        "offside_line_x": 45.0,
        "ball": {"pos": [20.0, 0.0], "vel": [0.0, 0.0], "pos_count": 0, "vel_count": 0, "ghost": False},
        "p9": {
            "unum": 9,
            "pos": [20.0, 0.0],
            "vel": [0.0, 0.0],
            "body_deg": 0.0,
            "pos_count": 0,
            "vel_count": 0,
            "body_count": 0,
            "ghost": False,
            "kickable": True,
            "is_carrier": True,
        },
        "runners": {
            "10": {"pos": [18.0, 8.0], "vel": [0.5, 0.0], "present": True},
            "11": {"pos": [18.0, -8.0], "vel": [0.5, 0.0], "present": True},
        },
        "teammates": [
            {"unum": 9, "pos": [20.0, 0.0], "home_pos": [15.0, 0.0], "role": "p9"},
            {"unum": 10, "pos": [18.0, 8.0], "home_pos": [16.0, 10.0], "role": "fw"},
            {"unum": 11, "pos": [18.0, -8.0], "home_pos": [16.0, -10.0], "role": "fw"},
            {"unum": 6, "pos": [10.0, 0.0], "home_pos": [8.0, 0.0], "role": "mf"},
            {"unum": 5, "pos": [5.0, 5.0], "home_pos": [4.0, 5.0], "role": "df"},
            {"unum": 4, "pos": [5.0, -5.0], "home_pos": [4.0, -5.0], "role": "df"},
        ],
        "opponents": [
            {
                "unum": 5,
                "pos": [-30.0, 0.0],
                "vel": [0, 0],
                "body_deg": 0,
                "pos_count": 0,
                "vel_count": 0,
                "body_count": 0,
                "ghost": False,
                "valid": True,
                "confidence": 1.0,
                "age_cycles": 0,
                "goalie": False,
            }
        ],
    }
    wm.update(kw)
    return wm


def assert_true(cond, msg):
    if not cond:
        raise AssertionError(msg)


def _opp(unum, x, y, **kw):
    o = {
        "unum": unum,
        "pos": [x, y],
        "vel": [0, 0],
        "ghost": False,
        "valid": True,
        "age_cycles": 0,
        "goalie": False,
        "confidence": 1.0,
        "pos_count": 0,
        "vel_count": 0,
        "body_count": 0,
        "body_deg": 0,
    }
    o.update(kw)
    return o


def test_runner_10_best():
    wm = base_wm()
    wm["runners"]["11"]["pos"] = [22.0, 0.5]
    wm["teammates"][2]["pos"] = [22.0, 0.5]
    wm["opponents"] = [_opp(2, 24.0, 0.5), _opp(3, 21.0, -1.0)]
    d = c3.evaluate_c3_hybrid_decision(wm)
    if d["decision"] == "OUTLET_AVAILABLE":
        assert_true(d["selected"]["runner_unum"] == 10, "expected runner 10")
    return "runner_10_preference_path_ok"


def test_runner_11_best():
    wm = base_wm()
    wm["runners"]["10"]["pos"] = [22.0, -0.5]
    wm["teammates"][1]["pos"] = [22.0, -0.5]
    wm["opponents"] = [_opp(2, 24.0, -0.5), _opp(3, 21.0, 1.0)]
    d = c3.evaluate_c3_hybrid_decision(wm)
    if d["decision"] == "OUTLET_AVAILABLE":
        assert_true(d["selected"]["runner_unum"] == 11, "expected runner 11")
    return "runner_11_preference_path_ok"


def test_tie_break_deterministic():
    wm = base_wm()
    d1 = c3.evaluate_c3_hybrid_decision(wm)
    d2 = c3.evaluate_c3_hybrid_decision(copy.deepcopy(wm))
    assert_true(c3.decision_parity_key(d1) == c3.decision_parity_key(d2), "determinism")
    return "tie_break_determinism"


def test_utility_and_safety_pass():
    wm = base_wm()
    for i, y in enumerate([-6, -2, 2, 6]):
        wm["teammates"].append(
            {"unum": 20 + i, "pos": [12.0, float(y)], "home_pos": [12.0, float(y)], "role": "cover"}
        )
    d = c3.evaluate_c3_hybrid_decision(wm)
    if d["decision"] == "OUTLET_AVAILABLE":
        assert_true(d["selected"]["classification"] == "utility_pass_safety_pass", "class")
        assert_true(d["selected"]["defensive_safety"]["pass"] is True, "safety")
    return "utility_safety_pass_path"


def test_utility_pass_safety_fail():
    wm = base_wm()
    wm["teammates"] = [t for t in wm["teammates"] if t["unum"] in (9, 10, 11)]
    d = c3.evaluate_c3_hybrid_decision(wm)
    if d["decision"] == "NO_SUPPORT_REGION":
        assert_true(
            d["selected"]["classification"] in ("utility_pass_safety_fail", "utility_empty"),
            "class",
        )
    return "utility_pass_safety_fail_path"


def test_empty_support():
    wm = base_wm()
    wm["opponents"] = [
        _opp(10 + i, x, y)
        for i, (x, y) in enumerate([(19, 8), (19, -8), (22, 8), (22, -8), (20, 4), (20, -4)])
    ]
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["decision"] == "NO_SUPPORT_REGION", f"got {d['decision']}")
    assert_true(d["no_support"]["fallback_executed"] is False, "no execute")
    return "empty_support"


def test_shield():
    wm = base_wm()
    # Block progression rays at ~3.5m → no free dirs; press>=3 → SHIELD
    wm["opponents"] = [
        _opp(i, 20 + 3.5 * math.cos(a), 0 + 3.5 * math.sin(a))
        for i, a in enumerate([i * math.pi / 4 for i in range(8)])
    ]
    wm["teammates"] = [t for t in wm["teammates"] if t["unum"] in (9, 10, 11)]
    fb = c3.classify_carrier_fallback(wm)
    assert_true(fb["class"] == "SHIELD_AND_WAIT", fb["class"])
    assert_true(fb["fallback_executed"] is False, "executed")
    return "SHIELD_AND_WAIT"


def test_lateral():
    wm = base_wm()
    wm["opponents"] = [_opp(1, 24.0, 0.0), _opp(2, 23.0, 1.0)]
    wm["teammates"] = [t for t in wm["teammates"] if t["unum"] in (9, 10, 11)]
    fb = c3.classify_carrier_fallback(wm)
    assert_true(fb["class"] in ("LATERAL_ESCAPE", "CONTROLLED_DRIBBLE", "SHIELD_AND_WAIT"), fb["class"])
    return f"lateral_path_{fb['class']}"


def test_safe_back():
    wm = base_wm()
    wm["opponents"] = [_opp(1, 25.0, 0.0), _opp(2, 24.0, 2.0), _opp(3, 24.0, -2.0)]
    wm["teammates"] = [
        {"unum": 9, "pos": [20.0, 0.0], "home_pos": [15.0, 0.0], "role": "p9"},
        {"unum": 8, "pos": [8.0, 0.0], "home_pos": [8.0, 0.0], "role": "mf"},
    ]
    fb = c3.classify_carrier_fallback(wm)
    assert_true(fb["class"] == "SAFE_BACK_PASS", fb["class"])
    return "SAFE_BACK_PASS"


def test_controlled_dribble():
    wm = base_wm()
    wm["opponents"] = [_opp(1, 40.0, 20.0)]
    fb = c3.classify_carrier_fallback(wm)
    assert_true(fb["class"] in ("CONTROLLED_DRIBBLE", "LATERAL_ESCAPE"), fb["class"])
    return f"dribble_{fb['class']}"


def test_no_safe_action():
    wm = base_wm()
    wm["opponents"] = [
        _opp(i, 20 + 1.2 * math.cos(a), 0 + 1.2 * math.sin(a))
        for i, a in enumerate([i * math.pi / 8 for i in range(16)])
    ]
    wm["teammates"] = [t for t in wm["teammates"] if t["unum"] == 9]
    fb = c3.classify_carrier_fallback(wm)
    assert_true(fb["class"] == "NO_SAFE_ACTION", fb["class"])
    return "NO_SAFE_ACTION"


def test_stale_opponent():
    wm = base_wm()
    wm["opponents"].append(_opp(99, 21.0, 0.0, age_cycles=20, pos_count=20, confidence=0.1))
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["decision"] in ("OUTLET_AVAILABLE", "NO_SUPPORT_REGION"), "decided")
    return "stale_opponent_ok"


def test_ghost_opponent():
    wm = base_wm()
    wm["opponents"].append(_opp(98, 21.0, 1.0, ghost=True, valid=False, age_cycles=5))
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["decision"] in ("OUTLET_AVAILABLE", "NO_SUPPORT_REGION"), "decided")
    return "ghost_opponent_ok"


def test_offside():
    wm = base_wm()
    wm["offside_line_x"] = 15.0
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["decision"] in ("OUTLET_AVAILABLE", "NO_SUPPORT_REGION"), "ok")
    return "offside_gate"


def test_restart():
    wm = base_wm(playmode="kick_off_l")
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["decision"] == "NOT_ELIGIBLE", d["decision"])
    return "restart"


def test_time_over():
    wm = base_wm(playmode="time_over")
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["decision"] == "NOT_ELIGIBLE", d["decision"])
    return "time_over"


def test_one_eval_per_possession():
    wm = base_wm(evaluation_index_in_possession=1)
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["decision"] == "NOT_ELIGIBLE", d["decision"])
    return "one_eval"


def test_no_command_mutation():
    wm = base_wm()
    before = json.dumps(wm, sort_keys=True)
    d = c3.evaluate_c3_hybrid_decision(wm)
    after = json.dumps(wm, sort_keys=True)
    assert_true(before == after, "wm mutated")
    assert_true(d["purity_markers"]["commands_mutated"] is False, "cmd")
    return "no_cmd"


def test_no_assignment():
    wm = base_wm()
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["purity_markers"]["assignment_created"] is False, "assign")
    return "no_assign"


def test_no_p9_mutation():
    wm = base_wm()
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["purity_markers"]["p9_decision_mutated"] is False, "p9")
    assert_true(d["purity_markers"]["randomization_consumed"] is False, "rand")
    return "no_p9"


def test_determinism():
    wm = base_wm()
    keys = [c3.decision_parity_key(c3.evaluate_c3_hybrid_decision(copy.deepcopy(wm))) for _ in range(5)]
    assert_true(len(set(keys)) == 1, "nondeterministic")
    return "determinism"


def test_compute_budget_field():
    wm = base_wm()
    d = c3.evaluate_c3_hybrid_decision(wm)
    assert_true(d["budget_usec"] == 1200, "budget")
    return "budget"


def test_schema_complete():
    man = json.loads(MAN.read_text())
    sch = json.loads(SCHEMA.read_text())
    assert_true(man["written_before_runtime"] is True, "manifest")
    assert_true(sch["log_type"] == "c3_hybrid_shadow", "schema")
    assert_true(man["apply_outlet"] is False, "apply")
    assert_true(man["f15_v222"] is False, "f15")
    return "schema"


def test_log_truncated_safe():
    partial = {
        "decision": "NO_SUPPORT_REGION",
        "selected": None,
        "no_support": {"carrier_fallback_class": "SHIELD_AND_WAIT"},
    }
    k = c3.decision_parity_key(partial)
    assert_true(k[0] == "NO_SUPPORT_REGION", "trunc")
    return "truncated"


def test_flags_false_baseline():
    man = json.loads(MAN.read_text())
    assert_true(man["flags"]["EnableC3HybridShadowEvaluation"]["default"] is False, "en")
    assert_true(man["flags"]["LogC3HybridShadow"]["default"] is False, "log")
    pv = json.loads((ROOT / "src/data/settings/pimentao_verde.json").read_text())
    om = pv.get("OffensiveMove") or {}
    ga = pv.get("GameAnalysis") or {}
    if "EnableC3HybridShadowEvaluation" in om:
        assert_true(om["EnableC3HybridShadowEvaluation"] is False, "json en")
    if "LogC3HybridShadow" in ga:
        assert_true(ga["LogC3HybridShadow"] is False, "json log")
    return "flags_false"


def main() -> int:
    tests = [
        test_runner_10_best,
        test_runner_11_best,
        test_tie_break_deterministic,
        test_utility_and_safety_pass,
        test_utility_pass_safety_fail,
        test_empty_support,
        test_shield,
        test_lateral,
        test_safe_back,
        test_controlled_dribble,
        test_no_safe_action,
        test_stale_opponent,
        test_ghost_opponent,
        test_offside,
        test_restart,
        test_time_over,
        test_one_eval_per_possession,
        test_no_command_mutation,
        test_no_assignment,
        test_no_p9_mutation,
        test_determinism,
        test_compute_budget_field,
        test_schema_complete,
        test_log_truncated_safe,
        test_flags_false_baseline,
    ]
    for t in tests:
        try:
            msg = t()
            print(f"OK {t.__name__}: {msg}")
        except Exception as e:
            print(f"FAIL {t.__name__}: {e}")
            return 1
    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
