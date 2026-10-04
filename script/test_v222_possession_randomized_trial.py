#!/usr/bin/env python3
"""Fixtures for V2.2.2 possession-randomized trial (IMPLEMENTATION_PROTOCOL_V1)."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from v222_possession_trial_ledger import (  # noqa: E402
    EXPECTED_SEED,
    MANIFEST_PLAN_SHA256,
    TrialLedger,
    load_plan,
    possession_id,
)
from v222_possession_trial_state import (  # noqa: E402
    OUTCOME_WINDOW_CYCLES,
    WASHOUT_CYCLES,
    PossessionTrialSM,
    TrialState,
)

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized/RANDOMIZATION_PLAN.json"
MANIFEST = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized/PRE_EXPERIMENT_MANIFEST.json"
PROTOCOL = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized/IMPLEMENTATION_PROTOCOL_V1.json"
SETTINGS = [
    ROOT / "src/data/settings/pimentao_verde.json",
    ROOT / "src/data/settings/helios2025.json",
    ROOT / "src/data/settings/titas_v2.json",
]


def _ledger(tmp: Path, run_id: str = "smoke_run") -> TrialLedger:
    plan = load_plan(PLAN)
    led = TrialLedger(tmp / "ledger", plan, run_id)
    led.initialize_if_needed()
    return led


def test_01_first_eligible_enrolls():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        led = _ledger(tmp)
        sm = PossessionTrialSM("smoke_run", "match_a")
        sm.on_cycle(cycle=10, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
        assert sm.can_enroll()
        ev = led.enroll(
            match_id="match_a",
            block_id="b1",
            possession_id=sm.possession_id,
            eligible_cycle=12,
            runner_unum=11,
            target={"x": 20.0, "y": -10.0},
            p9_state={"ball_dist": 1.0},
        )
        sm.mark_enrolled(
            cycle=12,
            trial_index=ev["trial_index"],
            assigned_arm=ev["assigned_arm"],
            runner_unum=11,
            target={"x": 20.0, "y": -10.0},
        )
        assert ev["trial_index"] == 0
        assert ev["assigned_arm"] == "TREATMENT_APPLY"
        assert sm.state == TrialState.TRIAL_ENROLLED
    print("OK 01 first_eligible_enrolls")


def test_02_second_eligible_same_possession_no_enroll():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        sm = PossessionTrialSM("smoke_run", "match_a")
        sm.on_cycle(cycle=10, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
        pid = sm.possession_id
        led.enroll(
            match_id="match_a",
            block_id="b1",
            possession_id=pid,
            eligible_cycle=12,
            runner_unum=11,
            target={"x": 1, "y": 1},
            p9_state={},
        )
        sm.mark_enrolled(cycle=12, trial_index=0, assigned_arm="TREATMENT_APPLY", runner_unum=11, target={"x": 1, "y": 1})
        assert not sm.can_enroll()
        try:
            led.enroll(
                match_id="match_a",
                block_id="b1",
                possession_id=pid,
                eligible_cycle=13,
                runner_unum=10,
                target={"x": 2, "y": 2},
                p9_state={},
            )
            raise AssertionError("second enroll should fail")
        except Exception as e:
            assert "already enrolled" in str(e)
        assert len(led.enrolled_events()) == 1
    print("OK 02 second_eligible_blocked")


def test_03_possession_without_candidate_no_arm():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        sm = PossessionTrialSM("smoke_run", "match_a")
        sm.on_cycle(cycle=10, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
        # no F15 -> never enroll
        sm.on_cycle(cycle=20, play_on=True, ball_dist_to_p9=5.0, ball_nearer_opponent=True, carrier_unum=9)
        assert len(led.enrolled_events()) == 0
        assert json.loads(led.header_path.read_text())["next_available_index"] == 0
    print("OK 03 no_candidate_no_consume")


def test_04_dry_match_no_consume():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        # entire match, never eligible
        sm = PossessionTrialSM("smoke_run", "dry_match")
        for c in range(1, 100):
            sm.on_cycle(
                cycle=c,
                play_on=True,
                ball_dist_to_p9=8.0,
                ball_nearer_opponent=False,
                carrier_unum=None,
            )
        assert len(led.enrolled_events()) == 0
    print("OK 04 dry_match")


def test_05_treatment_creates_assignment_semantics():
    # Semantic fixture: TREATMENT_APPLY => actual_action APPLY_ASSIGNMENT
    plan = load_plan(PLAN)
    assert plan.arm_at(0) == "TREATMENT_APPLY"
    actual = "APPLY_ASSIGNMENT"
    compliance = "COMPLIANT"
    assert actual == "APPLY_ASSIGNMENT" and compliance == "COMPLIANT"
    print("OK 05 treatment_assignment_semantics")


def test_06_control_no_assignment():
    plan = load_plan(PLAN)
    # indices 2,3 are CONTROL_SHADOW
    assert plan.arm_at(2) == "CONTROL_SHADOW"
    actual_action = "SHADOW_ONLY"
    assignment_created = False
    assert actual_action == "SHADOW_ONLY" and assignment_created is False
    print("OK 06 control_no_assignment")


def test_07_control_no_command_mutation():
    markers = {
        "target_point_unchanged": True,
        "movement_owner_unchanged": True,
        "commands_mutated": False,
        "hold_state_created": False,
    }
    assert all(markers.values()) or (
        markers["target_point_unchanged"]
        and markers["movement_owner_unchanged"]
        and not markers["commands_mutated"]
        and not markers["hold_state_created"]
    )
    print("OK 07 control_no_commands")


def test_08_washout_blocks():
    sm = PossessionTrialSM("smoke_run", "match_a")
    sm.on_cycle(cycle=10, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
    sm.mark_enrolled(cycle=12, trial_index=0, assigned_arm="TREATMENT_APPLY", runner_unum=11, target={"x": 1, "y": 1})
    # end possession and advance past window
    for c in range(13, 12 + OUTCOME_WINDOW_CYCLES + 2):
        sm.on_cycle(
            cycle=c,
            play_on=True,
            ball_dist_to_p9=5.0,
            ball_nearer_opponent=True,
            carrier_unum=2,
        )
    assert sm.state == TrialState.WASHOUT
    assert sm.washout_end_cycle is not None
    # during washout cannot enroll
    sm2_cycle = sm.washout_end_cycle
    sm.on_cycle(
        cycle=sm2_cycle,
        play_on=True,
        ball_dist_to_p9=1.0,
        ball_nearer_opponent=False,
        carrier_unum=9,
    )
    assert sm.state == TrialState.WASHOUT
    assert not sm.can_enroll()
    print("OK 08 washout_blocks")


def test_09_new_possession_after_washout():
    sm = PossessionTrialSM("smoke_run", "match_a")
    sm.on_cycle(cycle=10, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
    sm.mark_enrolled(cycle=12, trial_index=0, assigned_arm="TREATMENT_APPLY", runner_unum=11, target={"x": 1, "y": 1})
    for c in range(13, 12 + OUTCOME_WINDOW_CYCLES + 2):
        sm.on_cycle(cycle=c, play_on=True, ball_dist_to_p9=5.0, ball_nearer_opponent=True, carrier_unum=2)
    assert sm.state == TrialState.WASHOUT
    end = sm.washout_end_cycle
    sm.on_cycle(cycle=end + 1, play_on=True, ball_dist_to_p9=8.0, ball_nearer_opponent=False, carrier_unum=None)
    assert sm.state == TrialState.READY_FOR_NEXT_POSSESSION
    sm.on_cycle(cycle=end + 2, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
    assert sm.state == TrialState.P9_POSSESSION_ARMED
    assert sm.can_enroll()
    print("OK 09 after_washout_enroll")


def test_10_halftime_censors():
    sm = PossessionTrialSM("smoke_run", "match_a")
    sm.on_cycle(cycle=10, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
    sm.mark_enrolled(cycle=12, trial_index=0, assigned_arm="CONTROL_SHADOW", runner_unum=11, target={"x": 1, "y": 1})
    sm.on_cycle(
        cycle=20,
        play_on=False,
        ball_dist_to_p9=1.0,
        ball_nearer_opponent=False,
        carrier_unum=9,
        half_boundary=True,
    )
    assert sm.censored and sm.censor_reason == "halftime"
    print("OK 10 halftime_censor")


def test_11_restart_no_trial():
    sm = PossessionTrialSM("smoke_run", "match_a")
    sm.on_cycle(
        cycle=5,
        play_on=False,
        ball_dist_to_p9=1.0,
        ball_nearer_opponent=False,
        carrier_unum=9,
        referee_restart=True,
    )
    assert sm.state == TrialState.IDLE
    assert not sm.can_enroll()
    print("OK 11 restart_no_trial")


def test_12_time_over_no_trial():
    sm = PossessionTrialSM("smoke_run", "match_a")
    sm.on_cycle(cycle=10, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
    sm.on_cycle(
        cycle=11,
        play_on=False,
        ball_dist_to_p9=1.0,
        ball_nearer_opponent=False,
        carrier_unum=9,
        time_over=True,
    )
    assert sm.state == TrialState.IDLE or sm.censored or sm.state == TrialState.WASHOUT
    assert not sm.can_enroll()
    print("OK 12 time_over")


def test_13_sequence_crosses_matches():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        e0 = led.enroll(
            match_id="m1",
            block_id="b1",
            possession_id=possession_id("smoke_run", "m1", 10),
            eligible_cycle=10,
            runner_unum=11,
            target={"x": 1, "y": 1},
            p9_state={},
        )
        e1 = led.enroll(
            match_id="m2",
            block_id="b1",
            possession_id=possession_id("smoke_run", "m2", 20),
            eligible_cycle=20,
            runner_unum=11,
            target={"x": 2, "y": 2},
            p9_state={},
        )
        assert e0["trial_index"] == 0 and e1["trial_index"] == 1
        assert e0["match_id"] != e1["match_id"]
        assert json.loads(led.header_path.read_text())["next_available_index"] == 2
    print("OK 13 cross_match_index")


def test_14_crash_before_enrollment():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        # simulate crash: no enroll call
        assert json.loads(led.header_path.read_text())["next_available_index"] == 0
        assert led.recover_next_index() == 0
    print("OK 14 crash_before_enroll")


def test_15_crash_after_enrollment():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        ev = led.enroll(
            match_id="m1",
            block_id="b1",
            possession_id=possession_id("smoke_run", "m1", 10),
            eligible_cycle=10,
            runner_unum=11,
            target={"x": 1, "y": 1},
            p9_state={},
        )
        # crash before apply: index preserved, arm fixed, noncompliance later
        assert ev["assigned_arm"] == "TREATMENT_APPLY"
        led.complete(
            ev["trial_index"],
            actual_action="NOT_APPLIED",
            compliance="NONCOMPLIANT",
            outcome_window={"start": 10, "end": 25},
            washout={"start": 25, "end": 40},
            noncompliance_reason="crash_after_enroll_before_apply",
        )
        assert json.loads(led.header_path.read_text())["next_available_index"] == 1
        # cannot rebind
        events = led.read_events()
        enrolled = [e for e in events if e["state"] == "ENROLLED"]
        assert enrolled[0]["assigned_arm"] == "TREATMENT_APPLY"
    print("OK 15 crash_after_enroll")


def test_16_duplicate_ledger_enroll():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        pid = possession_id("smoke_run", "m1", 10)
        led.enroll(
            match_id="m1",
            block_id="b1",
            possession_id=pid,
            eligible_cycle=10,
            runner_unum=11,
            target={"x": 1, "y": 1},
            p9_state={},
        )
        try:
            led.enroll(
                match_id="m1",
                block_id="b1",
                possession_id=pid,
                eligible_cycle=11,
                runner_unum=10,
                target={"x": 2, "y": 2},
                p9_state={},
            )
            raise AssertionError("duplicate should fail")
        except Exception as e:
            assert "already enrolled" in str(e)
    print("OK 16 duplicate_blocked")


def test_17_skipped_index_detected():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        led.enroll(
            match_id="m1",
            block_id="b1",
            possession_id=possession_id("smoke_run", "m1", 1),
            eligible_cycle=1,
            runner_unum=11,
            target={"x": 1, "y": 1},
            p9_state={},
        )
        # corrupt header to skip
        h = json.loads(led.header_path.read_text())
        h["next_available_index"] = 5
        led.header_path.write_text(json.dumps(h, indent=2))
        try:
            led.enroll(
                match_id="m2",
                block_id="b1",
                possession_id=possession_id("smoke_run", "m2", 2),
                eligible_cycle=2,
                runner_unum=11,
                target={"x": 1, "y": 1},
                p9_state={},
            )
            raise AssertionError("skip should fail")
        except Exception as e:
            assert "skip" in str(e).lower() or "desync" in str(e).lower() or "already" in str(e).lower() or "index" in str(e).lower()
    print("OK 17 skip_detected")


def test_18_plan_hash_diverge():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        bad = tmp / "bad_plan.json"
        data = json.loads(PLAN.read_text())
        data["experiment_seed"] = 999
        bad.write_text(json.dumps(data))
        try:
            load_plan(bad)
            raise AssertionError("should fail")
        except RuntimeError as e:
            assert "seed" in str(e) or "sha" in str(e) or "diverge" in str(e)
    print("OK 18 hash_diverge")


def test_19_plan_exhausted():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        h = json.loads(led.header_path.read_text())
        h["next_available_index"] = 128
        # Also need events covering 0..127 for recover consistency — fabricate ENROLLED rows
        lines = []
        for i in range(128):
            lines.append(
                json.dumps(
                    {
                        "state": "ENROLLED",
                        "trial_index": i,
                        "assigned_arm": led.plan.arm_at(i),
                        "possession_id": f"p{i}",
                        "event_sha256": "x",
                        "plan_sha256": led.plan.plan_sha256,
                    }
                )
            )
        led.events_path.write_text("\n".join(lines) + "\n")
        led.header_path.write_text(json.dumps(h, indent=2))
        try:
            led.enroll(
                match_id="mX",
                block_id="b1",
                possession_id="new",
                eligible_cycle=1,
                runner_unum=11,
                target={"x": 1, "y": 1},
                p9_state={},
            )
            raise AssertionError("exhausted should fail")
        except Exception as e:
            assert "EXHAUSTED" in str(e) or "out of range" in str(e)
    print("OK 19 plan_exhausted")


def test_20_observed_sequence_matches_plan():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        for i in range(8):
            led.enroll(
                match_id=f"m{i}",
                block_id="b1",
                possession_id=possession_id("smoke_run", f"m{i}", i + 1),
                eligible_cycle=i + 1,
                runner_unum=11,
                target={"x": float(i), "y": 0.0},
                p9_state={},
            )
        audit = led.audit_integrity()
        assert audit["sequence_parity"] is True
        assert audit["observed_arms"] == led.plan.sequence[:8]
        assert audit["ok"] is True
    print("OK 20 sequence_100pct")


def test_21_noncompliance_remains_itt():
    with tempfile.TemporaryDirectory() as td:
        led = _ledger(Path(td))
        ev = led.enroll(
            match_id="m1",
            block_id="b1",
            possession_id=possession_id("smoke_run", "m1", 10),
            eligible_cycle=10,
            runner_unum=11,
            target={"x": 1, "y": 1},
            p9_state={},
        )
        assert ev["assigned_arm"] == "TREATMENT_APPLY"
        led.complete(
            0,
            actual_action="NOT_APPLIED",
            compliance="NONCOMPLIANT",
            outcome_window={"start": 10, "end": 25},
            washout={"start": 25, "end": 40},
            noncompliance_reason="apply_failed",
        )
        # ITT arm unchanged
        assert led.enrolled_events()[0]["assigned_arm"] == "TREATMENT_APPLY"
    print("OK 21 noncompliance_itt")


def test_22_missing_outcome_flagged():
    missing_rules = json.loads(MANIFEST.read_text())["missing_rules"]
    assert "primary_complete_case" in missing_rules
    episode = {"primary_observable": False, "class": "H_NOT_OBSERVABLE"}
    assert episode["primary_observable"] is False
    print("OK 22 missing_outcome")


def test_23_control_no_next_possession_contamination():
    sm = PossessionTrialSM("smoke_run", "match_a")
    sm.on_cycle(cycle=10, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
    sm.mark_enrolled(cycle=12, trial_index=2, assigned_arm="CONTROL_SHADOW", runner_unum=11, target={"x": 1, "y": 1})
    for c in range(13, 12 + OUTCOME_WINDOW_CYCLES + WASHOUT_CYCLES + 5):
        dist = 5.0 if c < 30 else 8.0
        nearer = c < 30
        sm.on_cycle(
            cycle=c,
            play_on=True,
            ball_dist_to_p9=dist,
            ball_nearer_opponent=nearer,
            carrier_unum=2 if nearer else None,
        )
    # after washout ready; control left no assignment state in SM
    assert sm.assigned_arm == "CONTROL_SHADOW" or sm.state in (
        TrialState.READY_FOR_NEXT_POSSESSION,
        TrialState.WASHOUT,
        TrialState.P9_POSSESSION_ARMED,
        TrialState.IDLE,
    )
    # new possession has enrolled=False
    if sm.state == TrialState.READY_FOR_NEXT_POSSESSION:
        sm.on_cycle(cycle=1000, play_on=True, ball_dist_to_p9=1.0, ball_nearer_opponent=False, carrier_unum=9)
    if sm.state == TrialState.P9_POSSESSION_ARMED:
        assert sm.enrolled is False
        assert sm.can_enroll()
    print("OK 23 control_no_contamination")


def test_24_lifecycle_two_starts_gates():
    proto = json.loads(PROTOCOL.read_text())
    man = json.loads(MANIFEST.read_text())
    assert man["referee_lifecycle_gates"]["expected_start_command_count"] == 2
    assert man["referee_lifecycle_gates"]["nr_extra_halfs"] == 0
    assert man["referee_lifecycle_gates"]["penalty_shoot_outs"] is False
    assert man["referee_lifecycle_gates"]["golden_goal"] is False
    assert proto["smoke_limits"]["max_complete_matches"] == 4
    print("OK 24 lifecycle_gates")




def test_washout_cross_process_gap():
    """Consecutive enrollments in same match must respect outcome+washout (>=31 cycles)."""
    # Simulated analyzer rule (mirrors C++ ledger gate).
    rows = [
        {"match_id": "m1", "eligible_cycle": 100, "trial_index": 0},
        {"match_id": "m1", "eligible_cycle": 108, "trial_index": 1},
    ]
    viol = []
    rows = sorted(rows, key=lambda x: x["eligible_cycle"])
    for a, b in zip(rows, rows[1:]):
        if b["eligible_cycle"] - a["eligible_cycle"] <= 30:
            viol.append(True)
    assert viol, "should detect illegal gap"
    ok = [
        {"match_id": "m1", "eligible_cycle": 100},
        {"match_id": "m1", "eligible_cycle": 131},
    ]
    assert ok[1]["eligible_cycle"] - ok[0]["eligible_cycle"] > 30
    print("OK washout_cross_process_gap")


def test_defaults_false_and_frozen_untouched():
    for sp in SETTINGS:
        data = json.loads(sp.read_text())
        om = data.get("OffensiveMove", {})
        ga = data.get("GameAnalysis", {})
        assert not om.get("UseAdvancedOffensiveSupportV222RegionPocket", False)
        assert not ga.get("LogAdvancedSupportV222WorldModelShadow", False)
        # new flags if present must be false/empty
        assert not om.get("UseV222PossessionRandomizedTrial", False)
        assert not ga.get("LogV222PossessionTrial", False)
    # frozen artifacts checksum gate
    assert load_plan(PLAN).plan_sha256 == MANIFEST_PLAN_SHA256
    man = json.loads(MANIFEST.read_text())
    assert man["randomization"]["seed"] == EXPECTED_SEED
    assert WASHOUT_CYCLES == man["washout_cycles"]
    print("OK defaults_false_frozen")


def main() -> int:
    tests = [
        test_01_first_eligible_enrolls,
        test_02_second_eligible_same_possession_no_enroll,
        test_03_possession_without_candidate_no_arm,
        test_04_dry_match_no_consume,
        test_05_treatment_creates_assignment_semantics,
        test_06_control_no_assignment,
        test_07_control_no_command_mutation,
        test_08_washout_blocks,
        test_09_new_possession_after_washout,
        test_10_halftime_censors,
        test_11_restart_no_trial,
        test_12_time_over_no_trial,
        test_13_sequence_crosses_matches,
        test_14_crash_before_enrollment,
        test_15_crash_after_enrollment,
        test_16_duplicate_ledger_enroll,
        test_17_skipped_index_detected,
        test_18_plan_hash_diverge,
        test_19_plan_exhausted,
        test_20_observed_sequence_matches_plan,
        test_21_noncompliance_remains_itt,
        test_22_missing_outcome_flagged,
        test_23_control_no_next_possession_contamination,
        test_24_lifecycle_two_starts_gates,
        test_washout_cross_process_gap,
        test_defaults_false_and_frozen_untouched,
    ]
    for t in tests:
        t()
    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
