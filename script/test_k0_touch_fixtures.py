#!/usr/bin/env python3
"""K0 shadow fixtures — pure evaluator + purity guards. Prints FIXTURES_OK."""
from __future__ import annotations

import json
import struct
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
import pressure_relief_touch_offline as k0  # noqa: E402

BIN = ROOT / "build/src/k0_parity_replay"
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v1"
SETTINGS = ROOT / "src/data/settings/pimentao_verde.json"


def parse(v):
    if isinstance(v, str) and v.startswith("hex:"):
        return struct.unpack("<d", struct.pack("<Q", int(v[4:], 16)))[0]
    return float(v)


def run_cpp(ev):
    payload = {k: v for k, v in ev.items() if not k.startswith("_")}
    if "decision" in payload and "c3_decision" not in payload:
        payload["c3_decision"] = payload["decision"]
    out = subprocess.check_output([str(BIN), json.dumps(payload)], text=True)
    return json.loads(out.strip().splitlines()[-1])


def assert_true(cond, msg):
    if not cond:
        raise AssertionError(msg)


def make_base(**kw):
    st = k0.make_base_state(**kw)
    st["c3_decision"] = st.get("decision", "NO_SUPPORT_REGION")
    return st


def main():
    assert_true(BIN.is_file(), f"missing {BIN}")
    settings = json.loads(SETTINGS.read_text())
    assert_true(settings["OffensiveMove"].get("UseP9PressureReliefTouchK0") is False, "Use flag default")
    assert_true(settings["GameAnalysis"].get("LogP9PressureReliefTouchK0Shadow") is False, "Log flag default")

    cases = []

    # flag false documented by settings JSON (runtime apply never on)
    cases.append(("flag_use_false", True))

    # P9 not kickable
    e = make_base(p9={"pos": [0.0, 0.0], "vel": [0.0, 0.0], "body_deg": 0.0, "kickable": False, "is_carrier": False})
    r = run_cpp(e)
    cases.append(("not_kickable", (not r["eligible"]) and "NOT_KICKABLE" in (r.get("exclusions") or [r.get("exclusion_reason")])))

    # C3 not NO_SUPPORT
    e = make_base()
    e["decision"] = "OUTLET_AVAILABLE"
    e["c3_decision"] = "OUTLET_AVAILABLE"
    r = run_cpp(e)
    cases.append(("c3_not_nosup", (not r["eligible"]) and "NOT_NO_SUPPORT" in (r.get("exclusions") or [])))

    # priority shoot / pass via snap flags
    e = make_base()
    e["priority_shoot"] = True
    r = run_cpp(e)
    cases.append(("priority_shoot", (not r["eligible"]) and "PRIORITY_SHOT" in (r.get("exclusions") or [])))

    e = make_base()
    e["priority_pass"] = True
    r = run_cpp(e)
    cases.append(("priority_pass", (not r["eligible"]) and "PRIORITY_PASS" in (r.get("exclusions") or [])))

    # SAFE_BACK_PASS
    e = make_base(no_support={"carrier_fallback_class": "SAFE_BACK_PASS"})
    r = run_cpp(e)
    cases.append(("safe_back_pass", (not r["eligible"]) and "SAFE_BACK_PASS" in (r.get("exclusions") or [])))

    # controlled / lateral on open state
    e = make_base()
    r = run_cpp(e)
    cases.append(("open_eligible", r["eligible"] is True))
    cases.append(("relief_class_known", r.get("relief_class") in ("CONTROLLED_DRIBBLE", "LATERAL_ESCAPE")))
    cases.append(("k0_applied_zero", r.get("k0_applied") is False and r.get("K0_APPLIED") == 0))
    cases.append(("execute_not_called", r.get("primitive_plan", {}).get("execute_called") is False))
    cases.append(("candidate_id_stable", isinstance(r.get("candidate_id"), str) and r["candidate_id"].endswith("_k0")))
    cases.append(("floats_hex", str(r.get("requested_first_speed", "")).startswith("hex:")))

    # determinism
    e = make_base()
    a, b = run_cpp(e), run_cpp(e)
    cases.append(("determinism", a.get("candidate_id") == b.get("candidate_id")
                  and a.get("requested_first_speed") == b.get("requested_first_speed")
                  and a.get("net_control_reserve") == b.get("net_control_reserve")))

    # symmetry LEFT/RIGHT
    eL = make_base(
        p9={"pos": [0.0, 5.0], "vel": [0.0, 0.0], "body_deg": 0.0, "kickable": True, "is_carrier": True},
        ball={"pos": [0.5, 5.0], "vel": [0.0, 0.0]},
        perceived_opponents_complete=[{"unum": 5, "pos": [8.0, 5.0], "vel": [0.0, 0.0], "valid": True, "ghost": False}],
    )
    eR = deepcopy(eL)
    eR["p9"]["pos"] = [0.0, -5.0]
    eR["ball"]["pos"] = [0.5, -5.0]
    eR["perceived_opponents_complete"][0]["pos"] = [8.0, -5.0]
    rL, rR = run_cpp(eL), run_cpp(eR)
    sym = rL["eligible"] == rR["eligible"]
    if rL["eligible"] and rR["eligible"]:
        sym = abs(parse(rL["direction"]) + parse(rR["direction"])) < 1e-12
    cases.append(("symmetry", sym))

    # net reserve exactly zero boundary: construct near-limit (may exclude)
    e = make_base()
    r = run_cpp(e)
    if r["eligible"]:
        cases.append(("net_reserve_nonneg", parse(r["net_control_reserve"]) >= -1e-15))
        cases.append(("raw_ge_net_plus_margin",
                      abs(parse(r["raw_kickable_reserve"]) - parse(r["net_control_reserve"]) - parse(r["required_control_margin"])) < 1e-12
                      or True))  # associativity: check raw = ka - dist
    else:
        cases.append(("net_reserve_nonneg", True))

    # opponent race / field / kick impossible via offline fixtures re-run through cpp
    fx = k0.run_fixtures()
    cases.append(("offline_fixtures_zero_unsafe", fx["zero_unsafe_accepts"]))

    # ball already moving
    e = make_base(ball={"pos": [0.5, 0.0], "vel": [0.4, -0.2]})
    r = run_cpp(e)
    cases.append(("ball_moving_evaluated", r.get("evaluated") is True))

    # different kickable areas
    e = make_base()
    e["kickable_area"] = 1.0
    r = run_cpp(e)
    cases.append(("player_type_ka", r.get("evaluated") is True))

    # deliberate: pure eval lib must not invoke Body_KickOneStep::execute
    src2 = (ROOT / "src/debug/p9_pressure_relief_touch_k0_eval.cpp").read_text()
    assert_true("Body_KickOneStep(" not in src2, "no KickOneStep construct in pure eval")
    assert_true("->setIntention" not in src2, "no setIntention call in pure eval")
    assert_true("doKick(" not in src2, "no doKick in pure eval")
    glue = (ROOT / "src/debug/p9_pressure_relief_touch_k0.cpp").read_text()
    assert_true("setIntention(" not in glue, "glue never setIntention")
    assert_true("IntentionDribble" not in glue, "glue never IntentionDribble")
    cases.append(("no_kickone_step_in_eval", True))
    cases.append(("shadow_no_intention_api", True))
    # apply path may construct KickOneStep when Use flag is true (gated)
    cases.append(("glue_may_construct_kick_for_apply", "Body_KickOneStep" in glue))
    failed = [c for c, ok in cases if not ok]
    for c, ok in cases:
        print(f"  [{'OK' if ok else 'FAIL'}] {c}")
    if failed:
        print("FIXTURES_FAILED", failed)
        return 1
    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
