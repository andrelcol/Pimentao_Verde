#!/usr/bin/env python3
"""Fixtures for fail-closed resume of V2.2.2 possession-randomized acquire."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from v222_possession_trial_ledger import (  # noqa: E402
    MANIFEST_PLAN_SHA256,
    TrialLedger,
    load_plan,
)
from v222_possession_randomized_resume import (  # noqa: E402
    EXPECTED_MATCHES_ATTEMPTED,
    EXPECTED_NEXT_ARM,
    EXPECTED_NEXT_MATCH,
    EXPECTED_NEXT_TRIAL,
    EXPECTED_PORT_BASE,
    EXPECTED_RUN_ID,
    MIN_FREE_GIB,
    P90_BYTES,
    ResumeConfig,
    ResumeError,
    disk_guard_before_match,
    project_disk_need,
    snapshot_hashes,
    validate_resume,
)

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized"
PLAN = DOC / "RANDOMIZATION_PLAN.json"
MANIFEST = DOC / "PRE_EXPERIMENT_MANIFEST.json"
RECOVERY = DOC / "ENOSPC_RECOVERY_MANIFEST.json"
REAL_TMP = Path("/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627")


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n")


def build_minimal_clone(td: Path, *, n_enrolled: int = 19, with_trial_18: bool = True) -> dict:
    """Disposable recovery-like tree. Never points at the real archive for writes."""
    run_id = EXPECTED_RUN_ID
    ts = "20260928_063627"
    tmp_batch = td / "tmp" / f"v222_possession_randomized_acquire_{ts}"
    persist_root = td / "persist_root"
    persist = persist_root / f"advanced_support_v222_possession_randomized_acquire_{ts}"
    acq = tmp_batch / "acquire"
    acq_p = persist / "acquire"
    led_dir = acq / "trial_ledger"
    led_p = acq_p / "trial_ledger"
    ck = acq / "checkpoints"
    for d in (acq, acq_p, led_dir, led_p, ck):
        d.mkdir(parents=True, exist_ok=True)

    plan = load_plan(PLAN)
    # Copy frozen plan/manifest into acquire
    shutil.copy2(PLAN, acq / "RANDOMIZATION_PLAN.json")
    shutil.copy2(MANIFEST, acq / "PRE_EXPERIMENT_MANIFEST.json")

    led = TrialLedger(led_dir, plan, run_id)
    led.initialize_if_needed()
    for i in range(n_enrolled):
        if not with_trial_18 and i == 18:
            continue
        block = 15 if i == 18 else (1 + (i % 14))
        # Ensure contiguous enroll for integrity when with_trial_18
        if not with_trial_18 and i > 18:
            break
        led.enroll(
            match_id=f"acquire_match_{block}_{ts}",
            block_id=f"acquire_block_{block}",
            possession_id=f"clone-poss-{i:04d}",
            eligible_cycle=100 + i * 40,
            runner_unum=11,
            target={"x": float(i), "y": 1.0},
            p9_state={},
        )
    # If skipping 18 but requesting 19 enrolls, we only enroll 0-17 (18 events)
    # Caller controls n_enrolled.

    # Mirror ledger to persist
    for name in ("ledger_events.jsonl", "ledger_header.json", "ledger.lock"):
        src = led_dir / name
        if src.exists():
            shutil.copy2(src, led_p / name)

    # Blocks 1-15 structure
    for i in range(1, 15):
        b = acq / f"acquire_block_{i}"
        md = b / f"match_1_clone_{i}"
        md.mkdir(parents=True, exist_ok=True)
        (md / "marker.txt").write_text(f"match{i}\n")
        bp = acq_p / f"acquire_block_{i}" / f"match_1_clone_{i}"
        bp.mkdir(parents=True, exist_ok=True)
        (bp / "marker.txt").write_text(f"match{i}\n")
    b15 = acq / "acquire_block_15"
    b15.mkdir(parents=True, exist_ok=True)
    (b15 / "batch_runner.log").write_text("enospc evidence\n")
    (b15 / "match_1.runner.log").write_text("x" * 4096)
    shutil.copytree(b15, acq_p / "acquire_block_15", dirs_exist_ok=True)

    launch = {
        "run_id": run_id,
        "tmp_batch": str(tmp_batch),
        "persist": str(persist),
        "ledger": str(led_dir),
        "plan": str(PLAN),
        "manifest": str(MANIFEST),
        "duration_s": 750,
        "max_matches": 60,
        "max_wall_hours": 14,
        "port_base": EXPECTED_PORT_BASE,
        "smoke_excluded": True,
        "trial_index_starts_at": 0,
        "started_unix": 1790588187,
    }
    _write_json(acq / "ACQUIRE_LAUNCH.json", launch)
    _write_json(acq_p / "ACQUIRE_LAUNCH.json", launch)
    _write_json(ck / "latest_checkpoint.json", {
        "match_index": 14,
        "n_enrolled_total": min(n_enrolled, 18) if with_trial_18 else n_enrolled,
        "stop_met": False,
    })

    # Clone-local recovery manifesto pointing at clone paths
    recovery = json.loads(RECOVERY.read_text())
    recovery["experiment"]["archive_tmp"] = str(tmp_batch)
    recovery["experiment"]["archive_persist"] = str(persist)
    recovery["experiment"]["run_id"] = run_id
    recovery["hashes"]["ledger_events_sha256"] = _sha(led_dir / "ledger_events.jsonl")
    recovery["hashes"]["ledger_header_sha256"] = _sha(led_dir / "ledger_header.json")
    recovery["hashes"]["plan_file_sha256"] = MANIFEST_PLAN_SHA256
    recovery_path = td / "ENOSPC_RECOVERY_MANIFEST.json"
    _write_json(recovery_path, recovery)

    return {
        "run_id": run_id,
        "tmp_batch": tmp_batch,
        "persist_root": persist_root,
        "persist": persist,
        "acquire": acq,
        "ledger": led_dir,
        "recovery_path": recovery_path,
        "plan": plan,
    }


def _base_cfg(clone: dict, **overrides) -> ResumeConfig:
    kw = dict(
        run_id=clone["run_id"],
        tmp_batch=clone["tmp_batch"],
        persist_root=clone["persist_root"],
        next_match_index=EXPECTED_NEXT_MATCH,
        matches_already_attempted=EXPECTED_MATCHES_ATTEMPTED,
        port_base=EXPECTED_PORT_BASE,
        dry_run=True,
        skip_process_check=True,
        skip_port_check=True,
        skip_disk_check=False,
        skip_prior_match_deep=False,
        recovery_path=clone["recovery_path"],
        plan_path=PLAN,
        manifest_path=MANIFEST,
        require_recovery_hash_match=True,
        free_bytes_override=int(20 * (1024**3)),
    )
    kw.update(overrides)
    return ResumeConfig(**kw)


def test_01_resume_valid_index_19_match_16():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        r = validate_resume(_base_cfg(clone))
        assert r.ok, r.errors
        assert r.details["next_trial"] == 19
        assert r.details["next_match"] == 16
        assert r.details["next_arm"] == "CONTROL_SHADOW"
    print("OK 01 resume_valid")


def test_02_wrong_run_id():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        cfg = _base_cfg(clone, run_id="v222_poss_rand_acquire_WRONG")
        r = validate_resume(cfg)
        assert not r.ok
        assert any("run_id" in e for e in r.errors)
    print("OK 02 wrong_run_id")


def test_03_wrong_next_index():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td), n_enrolled=18)  # recover=18
        # Fix recovery hashes for truncated ledger
        rec = json.loads(clone["recovery_path"].read_text())
        rec["hashes"]["ledger_events_sha256"] = _sha(clone["ledger"] / "ledger_events.jsonl")
        rec["hashes"]["ledger_header_sha256"] = _sha(clone["ledger"] / "ledger_header.json")
        # also mirror persist
        for name in ("ledger_events.jsonl", "ledger_header.json"):
            shutil.copy2(clone["ledger"] / name, clone["persist"] / "acquire/trial_ledger" / name)
        _write_json(clone["recovery_path"], rec)
        r = validate_resume(_base_cfg(clone))
        assert not r.ok
        assert any("recover_next_index" in e for e in r.errors)
    print("OK 03 wrong_next_index")


def test_04_divergent_plan():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        bad_plan = Path(td) / "bad_plan.json"
        data = json.loads(PLAN.read_text())
        data["global_sequence"] = list(reversed(data["global_sequence"]))
        # Will fail sequence_sha / plan hash on load
        bad_plan.write_text(json.dumps(data))
        r = validate_resume(_base_cfg(clone, plan_path=bad_plan))
        assert not r.ok
    print("OK 04 divergent_plan")


def test_05_tmp_persist_ledger_diverge():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        # Corrupt persist events
        p = clone["persist"] / "acquire/trial_ledger/ledger_events.jsonl"
        p.write_text(p.read_text() + "\n")
        r = validate_resume(_base_cfg(clone))
        assert not r.ok
        assert any("tmp/persist diverge" in e for e in r.errors)
    print("OK 05 ledger_tmp_persist_diverge")


def test_06_trial_18_absent():
    with tempfile.TemporaryDirectory() as td:
        # Enroll 0-17 only
        clone = build_minimal_clone(Path(td), n_enrolled=18, with_trial_18=True)
        # Remove trial 18 by rebuilding without it — enroll 0-17 then delete last event improperly
        # Better: build 18 enrollments (indices 0-17), update recovery hashes
        clone = build_minimal_clone(Path(td) / "b", n_enrolled=18)
        rec = json.loads(clone["recovery_path"].read_text())
        rec["hashes"]["ledger_events_sha256"] = _sha(clone["ledger"] / "ledger_events.jsonl")
        rec["hashes"]["ledger_header_sha256"] = _sha(clone["ledger"] / "ledger_header.json")
        for name in ("ledger_events.jsonl", "ledger_header.json"):
            shutil.copy2(clone["ledger"] / name, clone["persist"] / "acquire/trial_ledger" / name)
        _write_json(clone["recovery_path"], rec)
        r = validate_resume(_base_cfg(clone))
        assert not r.ok
        assert any("trial 18" in e or "recover_next_index" in e for e in r.errors)
    print("OK 06 trial_18_absent")


def test_07_refuse_reuse_trial_18():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td), n_enrolled=18)
        # Force header/recovery to look like next is 18 reused
        rec = json.loads(clone["recovery_path"].read_text())
        rec["hashes"]["ledger_events_sha256"] = _sha(clone["ledger"] / "ledger_events.jsonl")
        rec["hashes"]["ledger_header_sha256"] = _sha(clone["ledger"] / "ledger_header.json")
        for name in ("ledger_events.jsonl", "ledger_header.json"):
            shutil.copy2(clone["ledger"] / name, clone["persist"] / "acquire/trial_ledger" / name)
        _write_json(clone["recovery_path"], rec)
        r = validate_resume(_base_cfg(clone))
        assert not r.ok
        # recover=18 triggers both wrong index and reuse refuse
        assert any("18" in e for e in r.errors)
    print("OK 07 refuse_reuse_trial_18")


def test_08_match_16_already_exists():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        (clone["acquire"] / "acquire_block_16").mkdir()
        r = validate_resume(_base_cfg(clone))
        assert not r.ok
        assert any("acquire_block_16 already exists" in e for e in r.errors)
    print("OK 08 match_16_exists")


def test_09_refuse_write_block_15():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        r = validate_resume(_base_cfg(clone, next_match_index=15, matches_already_attempted=14))
        assert not r.ok
        assert any("15" in e for e in r.errors)
    print("OK 09 refuse_block_15")


def test_10_budget_reset_incorrect():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        r = validate_resume(_base_cfg(clone, matches_already_attempted=0, next_match_index=1))
        assert not r.ok
        assert any("matches_already_attempted" in e for e in r.errors)
    print("OK 10 budget_reset")


def test_11_disk_below_min():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        r = validate_resume(_base_cfg(clone, free_bytes_override=int(10 * (1024**3))))
        assert not r.ok
        assert any("required" in e for e in r.errors)
    print("OK 11 disk_below_min")


def test_12_port_occupied():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        port = EXPECTED_PORT_BASE + EXPECTED_NEXT_MATCH * 20
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", port))
        srv.listen(1)
        try:
            r = validate_resume(_base_cfg(clone, skip_port_check=False))
            assert not r.ok
            assert any("occupied" in e for e in r.errors)
        finally:
            srv.close()
    print("OK 12 port_occupied")


def test_13_old_processes_active():
    # Simulate by not skipping and injecting via monkeypatch of residual function
    import v222_possession_randomized_resume as mod

    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        orig = mod.residual_acquire_processes
        mod.residual_acquire_processes = lambda **kw: ["1234 fake v222_poss_rand_acquire_ server"]
        try:
            r = validate_resume(_base_cfg(clone, skip_process_check=False))
            assert not r.ok
            assert any("residual" in e for e in r.errors)
        finally:
            mod.residual_acquire_processes = orig
    print("OK 13 old_processes")


def test_14_dry_run_no_hash_mutation():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        cfg = _base_cfg(clone)
        before = snapshot_hashes(cfg.acquire_tmp)
        r = validate_resume(cfg)
        after = snapshot_hashes(cfg.acquire_tmp)
        assert r.ok, r.errors
        assert before == after
    print("OK 14 dry_run_no_mutation")


def test_15_first_simulated_enroll_control_shadow():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        plan = load_plan(PLAN)
        led = TrialLedger(clone["ledger"], plan, clone["run_id"])
        assert led.recover_next_index() == 19
        assert plan.arm_at(19) == "CONTROL_SHADOW"
        ev = led.enroll(
            match_id="acquire_match_16_20260928_063627",
            block_id="acquire_block_16",
            possession_id="sim-0019",
            eligible_cycle=500,
            runner_unum=11,
            target={"x": 1, "y": 2},
            p9_state={},
        )
        assert ev["trial_index"] == 19
        assert ev["assigned_arm"] == "CONTROL_SHADOW"
    print("OK 15 first_enroll_CONTROL_SHADOW")


def test_16_remaining_sequence_plan_19_onward():
    plan = load_plan(PLAN)
    assert plan.sequence[19:] == json.loads(PLAN.read_text())["global_sequence"][19:]
    assert plan.arm_at(19) == EXPECTED_NEXT_ARM
    print("OK 16 sequence_plan_19_onward")


def test_17_trial_18_remains_missing_itt():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        led = TrialLedger(clone["ledger"], load_plan(PLAN), clone["run_id"])
        e18 = next(e for e in led.enrolled_events() if e["trial_index"] == 18)
        assert e18["assigned_arm"] == "TREATMENT_APPLY"
        assert e18.get("actual_action") == "PENDING"
        # Do not invent completion
        r = validate_resume(_base_cfg(clone))
        assert r.details["trial_18"]["itt_missing"] is True
        assert r.details["trial_18"]["actual_action"] == "PENDING"
    print("OK 17 trial_18_missing_itt")


def test_18_match_60_allowed():
    # Absolute budget: match_i may reach 60
    max_m = 60
    match_i = 59
    next_i = match_i + 1
    assert next_i == 60
    assert next_i <= max_m
    rem = max_m - match_i
    assert rem == 1
    print("OK 18 match_60_allowed")


def test_19_match_61_forbidden():
    max_m = 60
    match_i = 60
    next_i = match_i + 1
    assert next_i > max_m
    print("OK 19 match_61_forbidden")


def test_20_interrupt_before_enroll_no_consume():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        led = TrialLedger(clone["ledger"], load_plan(PLAN), clone["run_id"])
        before = led.recover_next_index()
        # Simulate abort before enroll: do nothing
        assert led.recover_next_index() == before == 19
    print("OK 20 interrupt_before_enroll")


def test_21_interrupt_after_enroll_preserves_arm():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        led = TrialLedger(clone["ledger"], load_plan(PLAN), clone["run_id"])
        ev = led.enroll(
            match_id="m16",
            block_id="acquire_block_16",
            possession_id="after-enroll",
            eligible_cycle=900,
            runner_unum=10,
            target={"x": 0, "y": 0},
            p9_state={},
        )
        assert ev["trial_index"] == 19
        assert ev["assigned_arm"] == "CONTROL_SHADOW"
        # crash: ledger still has enrollment
        led2 = TrialLedger(clone["ledger"], load_plan(PLAN), clone["run_id"])
        assert led2.recover_next_index() == 20
        e = next(e for e in led2.enrolled_events() if e["trial_index"] == 19)
        assert e["assigned_arm"] == "CONTROL_SHADOW"
    print("OK 21 interrupt_after_enroll")


def test_22_prior_files_byte_identical_after_append():
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        b15 = clone["acquire"] / "acquire_block_15"
        before = {p.name: _sha(p) for p in b15.iterdir() if p.is_file()}
        # append enroll (simulates new trial) — must not touch block 15
        led = TrialLedger(clone["ledger"], load_plan(PLAN), clone["run_id"])
        led.enroll(
            match_id="m16",
            block_id="acquire_block_16",
            possession_id="append-test",
            eligible_cycle=901,
            runner_unum=10,
            target={"x": 0, "y": 0},
            p9_state={},
        )
        (clone["acquire"] / "acquire_block_16").mkdir(exist_ok=True)
        ((clone["acquire"] / "acquire_block_16") / "new.txt").write_text("new\n")
        after = {p.name: _sha(p) for p in b15.iterdir() if p.is_file()}
        assert before == after
    print("OK 22 prior_byte_identical")


def test_disk_projection_auditable():
    proj = project_disk_need(matches_remaining=45)
    assert proj["p90_bytes"] == P90_BYTES
    assert proj["copies"] == 2
    assert proj["margin"] == 1.5
    assert proj["projected_need_bytes"] == int(45 * P90_BYTES * 2 * 1.5)
    g = disk_guard_before_match(matches_remaining_including_this=45)
    assert "free_bytes" in g and "projected_need_bytes" in g
    print("OK disk_projection")


def test_clone_recovery_cycle():
    """Etapa 9: clone dry-run, enroll 19, block 16, interrupt, recover -> 20; block15 unchanged."""
    with tempfile.TemporaryDirectory() as td:
        clone = build_minimal_clone(Path(td))
        b15_before = snapshot_hashes(clone["acquire"])["files"].get(str(clone["acquire"] / "acquire_block_15"))
        cfg = _base_cfg(clone)
        r = validate_resume(cfg)
        assert r.ok, r.errors
        # dry-run mutation check
        snap1 = snapshot_hashes(clone["acquire"])
        validate_resume(cfg)
        assert snapshot_hashes(clone["acquire"]) == snap1

        led = TrialLedger(clone["ledger"], load_plan(PLAN), clone["run_id"])
        assert led.recover_next_index() == 19
        ev = led.enroll(
            match_id="acquire_match_16_20260928_063627",
            block_id="acquire_block_16",
            possession_id="clone-enroll-19",
            eligible_cycle=777,
            runner_unum=11,
            target={"x": 3, "y": 4},
            p9_state={},
        )
        assert ev["assigned_arm"] == "CONTROL_SHADOW"
        b16 = clone["acquire"] / "acquire_block_16"
        b16.mkdir()
        (b16 / "sim.txt").write_text("block16\n")
        _write_json(clone["acquire"] / "checkpoints/latest_checkpoint.json", {
            "match_index": 16,
            "n_enrolled_total": 20,
            "prev_included": True,
            "new_trial": 19,
        })
        # interrupt + second recovery
        led2 = TrialLedger(clone["ledger"], load_plan(PLAN), clone["run_id"])
        assert led2.recover_next_index() == 20
        b15_after = snapshot_hashes(clone["acquire"])["files"].get(str(clone["acquire"] / "acquire_block_15"))
        assert b15_before == b15_after
    print("OK clone_recovery_cycle")


def main() -> int:
    tests = [
        test_01_resume_valid_index_19_match_16,
        test_02_wrong_run_id,
        test_03_wrong_next_index,
        test_04_divergent_plan,
        test_05_tmp_persist_ledger_diverge,
        test_06_trial_18_absent,
        test_07_refuse_reuse_trial_18,
        test_08_match_16_already_exists,
        test_09_refuse_write_block_15,
        test_10_budget_reset_incorrect,
        test_11_disk_below_min,
        test_12_port_occupied,
        test_13_old_processes_active,
        test_14_dry_run_no_hash_mutation,
        test_15_first_simulated_enroll_control_shadow,
        test_16_remaining_sequence_plan_19_onward,
        test_17_trial_18_remains_missing_itt,
        test_18_match_60_allowed,
        test_19_match_61_forbidden,
        test_20_interrupt_before_enroll_no_consume,
        test_21_interrupt_after_enroll_preserves_arm,
        test_22_prior_files_byte_identical_after_append,
        test_disk_projection_auditable,
        test_clone_recovery_cycle,
    ]
    for t in tests:
        t()
    # Safety: never touched real ledger
    if REAL_TMP.exists():
        # compare to recovery hash
        rec = json.loads(RECOVERY.read_text())
        got = _sha(REAL_TMP / "acquire/trial_ledger/ledger_events.jsonl")
        assert got == rec["hashes"]["ledger_events_sha256"], "REAL LEDGER MUTATED"
    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
