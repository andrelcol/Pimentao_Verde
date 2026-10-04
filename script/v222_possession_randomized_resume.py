#!/usr/bin/env python3
"""Fail-closed resume preflight / disk guards for V2.2.2 possession-randomized acquire.

Operational recovery only. Does not alter plan, outcomes, or stopping rule.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized"
PLAN_PATH = DOC / "RANDOMIZATION_PLAN.json"
MANIFEST_PATH = DOC / "PRE_EXPERIMENT_MANIFEST.json"
RECOVERY_PATH = DOC / "ENOSPC_RECOVERY_MANIFEST.json"

EXPECTED_RUN_ID = "v222_poss_rand_acquire_20260928_063627"
# ENOSPC recovery anchor (first resume after disk-full). Later continuations
# derive next trial/match from the live ledger + env; these remain the floor.
ENOSPC_NEXT_TRIAL = 19
ENOSPC_NEXT_ARM = "CONTROL_SHADOW"
ENOSPC_MATCHES_ATTEMPTED = 15
ENOSPC_NEXT_MATCH = 16
EXPECTED_PORT_BASE = 45300
EXPECTED_MAX_MATCHES = 60
# Back-compat aliases used by fixtures / older call sites.
EXPECTED_NEXT_TRIAL = ENOSPC_NEXT_TRIAL
EXPECTED_NEXT_ARM = ENOSPC_NEXT_ARM
EXPECTED_MATCHES_ATTEMPTED = ENOSPC_MATCHES_ATTEMPTED
EXPECTED_NEXT_MATCH = ENOSPC_NEXT_MATCH
P90_BYTES = 138665327
MAX_MATCH_BYTES = 150202081
COPIES = 2
MARGIN = 1.5
MIN_FREE_GIB = 17.434
# Emergency floor before starting one match: 2 copies of max observed + temp + margin.
EMERGENCY_TEMP_BYTES = 512 * 1024 * 1024
EMERGENCY_FLOOR_BYTES = int(COPIES * MAX_MATCH_BYTES * MARGIN) + EMERGENCY_TEMP_BYTES
PROTECTED_BLOCKS = {15}  # never overwrite ENOSPC evidence block

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v222_possession_trial_ledger import (  # noqa: E402
    MANIFEST_PLAN_SHA256,
    TrialLedger,
    load_plan,
    sha256_file,
)


class ResumeError(RuntimeError):
    """Fail-closed resume rejection (no auto-repair)."""


def sha256_path(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def free_bytes(path: str = "/") -> int:
    st = os.statvfs(path)
    return int(st.f_bavail * st.f_frsize)


def free_gib(path: str = "/") -> float:
    return free_bytes(path) / (1024**3)


def project_disk_need(*, matches_remaining: int, p90: int = P90_BYTES) -> Dict[str, Any]:
    need = int(matches_remaining * p90 * COPIES * MARGIN)
    return {
        "matches_remaining": matches_remaining,
        "p90_bytes": p90,
        "copies": COPIES,
        "margin": MARGIN,
        "projected_need_bytes": need,
        "projected_need_gib": need / (1024**3),
        "emergency_floor_bytes": EMERGENCY_FLOOR_BYTES,
        "emergency_floor_gib": EMERGENCY_FLOOR_BYTES / (1024**3),
        "max_match_bytes": MAX_MATCH_BYTES,
    }


def disk_guard_before_match(*, matches_remaining_including_this: int) -> Dict[str, Any]:
    """Fail-closed capacity check before starting a match.

    matches_remaining_including_this: how many absolute budget slots remain
    counting the match about to start (e.g. before match 16 of 60 => 45).
    """
    free_b = free_bytes("/")
    proj = project_disk_need(matches_remaining=matches_remaining_including_this)
    reasons: List[str] = []
    if free_b < int(MIN_FREE_GIB * (1024**3)) and matches_remaining_including_this >= (
        EXPECTED_MAX_MATCHES - EXPECTED_MATCHES_ATTEMPTED
    ):
        # Initial gate only enforced at resume start; per-match uses projection + emergency.
        pass
    if free_b < proj["projected_need_bytes"]:
        reasons.append("projected_need_exceeds_free")
    if free_b < EMERGENCY_FLOOR_BYTES:
        reasons.append("below_emergency_floor")
    ok = not reasons
    out = {
        "ok": ok,
        "free_bytes": free_b,
        "free_gib": free_b / (1024**3),
        "reasons": reasons,
        **proj,
    }
    if not ok:
        out["stop_reason"] = "DISK_CAPACITY_GUARD"
    return out


def port_in_use(port: int) -> bool:
    # Try bind; if fails, consider occupied.
    for host in ("127.0.0.1", "0.0.0.0"):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host, port))
        except OSError:
            s.close()
            return True
        finally:
            try:
                s.close()
            except Exception:
                pass
    # Also scan ss/ps for rcssserver on that port
    try:
        out = subprocess.check_output(["ps", "-eo", "cmd"], text=True)
        if f"server::port={port}" in out:
            return True
    except Exception:
        pass
    return False


def residual_acquire_processes(*, port_base: int = EXPECTED_PORT_BASE) -> List[str]:
    """Return residual process cmd lines that must block resume."""
    try:
        out = subprocess.check_output(["ps", "-eo", "pid,cmd"], text=True)
    except Exception:
        return []
    hits = []
    for line in out.splitlines():
        if "grep" in line:
            continue
        if "v222_poss_rand_acquire_" in line and "resume" not in line.lower():
            # allow this python helper itself
            if "v222_possession_randomized_resume" in line:
                continue
            if "run_v222_possession_randomized_acquire" in line:
                hits.append(line.strip())
                continue
        if f"server::port=" in line:
            # any server in the acquire port band
            for i in range(0, 70):
                p = port_base + i * 20
                if f"server::port={p}" in line:
                    hits.append(line.strip())
                    break
    return hits


@dataclass
class ResumeConfig:
    run_id: str
    tmp_batch: Path
    persist_root: Path  # PV_DEBUG_ARCHIVE_ROOT
    next_match_index: int
    matches_already_attempted: int
    port_base: int
    dry_run: bool = False
    skip_process_check: bool = False
    skip_port_check: bool = False
    skip_disk_check: bool = False
    skip_prior_match_deep: bool = False
    # Overrides for fixtures
    recovery_path: Path = RECOVERY_PATH
    plan_path: Path = PLAN_PATH
    manifest_path: Path = MANIFEST_PATH
    require_recovery_hash_match: bool = True
    free_bytes_override: Optional[int] = None

    @property
    def persist(self) -> Path:
        return self.persist_root / f"advanced_support_v222_possession_randomized_acquire_{self.run_id.replace('v222_poss_rand_acquire_', '')}"

    @property
    def acquire_tmp(self) -> Path:
        return self.tmp_batch / "acquire"

    @property
    def acquire_persist(self) -> Path:
        return self.persist / "acquire"

    @property
    def ledger_tmp(self) -> Path:
        return self.acquire_tmp / "trial_ledger"

    @property
    def ledger_persist(self) -> Path:
        return self.acquire_persist / "trial_ledger"

    @classmethod
    def from_env(cls, *, dry_run: bool = False) -> "ResumeConfig":
        def req(name: str) -> str:
            v = os.environ.get(name)
            if not v:
                raise ResumeError(f"missing required env {name}")
            return v

        if os.environ.get("PV_V222_RESUME") != "1":
            raise ResumeError("PV_V222_RESUME must be 1")
        return cls(
            run_id=req("PV_V222_RESUME_RUN_ID"),
            tmp_batch=Path(req("PV_V222_TRIAL_TMP")),
            persist_root=Path(req("PV_DEBUG_ARCHIVE_ROOT")),
            next_match_index=int(req("PV_V222_RESUME_NEXT_MATCH_INDEX")),
            matches_already_attempted=int(req("PV_V222_RESUME_MATCHES_ALREADY_ATTEMPTED")),
            port_base=int(os.environ.get("PV_PORT_BASE", str(EXPECTED_PORT_BASE))),
            dry_run=dry_run,
        )


@dataclass
class ResumePreflightResult:
    ok: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)

    def raise_if_failed(self) -> None:
        if not self.ok:
            raise ResumeError("; ".join(self.errors))


def _check_versioned_flags_false() -> List[str]:
    errs = []
    settings = ROOT / "src/data/settings/pimentao_verde.json"
    d = json.loads(settings.read_text())
    om, ga = d["OffensiveMove"], d["GameAnalysis"]
    if om.get("UseAdvancedOffensiveSupportV222RegionPocket") is not False:
        errs.append("flag UseAdvancedOffensiveSupportV222RegionPocket not false")
    if om.get("UseV222PossessionRandomizedTrial") is not False:
        errs.append("flag UseV222PossessionRandomizedTrial not false")
    if ga.get("LogV222PossessionTrial") is not False:
        errs.append("flag LogV222PossessionTrial not false")
    if ga.get("LogAdvancedSupportV222WorldModelShadow") is not False:
        errs.append("flag LogAdvancedSupportV222WorldModelShadow not false")
    return errs


def validate_resume(cfg: ResumeConfig) -> ResumePreflightResult:
    errors: List[str] = []
    warnings: List[str] = []
    details: Dict[str, Any] = {}

    recovery = json.loads(cfg.recovery_path.read_text())
    man = json.loads(cfg.manifest_path.read_text())
    max_matches = int(man["analysis"]["max_matches"])
    details["max_matches"] = max_matches

    # --- identity / paths ---
    if cfg.run_id != EXPECTED_RUN_ID and cfg.require_recovery_hash_match:
        # Allow fixture clones with same suffix pattern only when recovery overridden
        if recovery.get("experiment", {}).get("run_id") != cfg.run_id:
            errors.append(f"run_id diverge: {cfg.run_id}")
    if cfg.require_recovery_hash_match and cfg.run_id != recovery["experiment"]["run_id"]:
        errors.append("run_id != recovery manifest experiment.run_id")

    if not cfg.tmp_batch.is_dir():
        errors.append(f"tmp_batch missing: {cfg.tmp_batch}")
    if not cfg.persist.is_dir():
        errors.append(f"persist missing: {cfg.persist}")
    if not cfg.ledger_tmp.is_dir():
        errors.append(f"ledger tmp missing: {cfg.ledger_tmp}")
    if not cfg.ledger_persist.is_dir():
        errors.append(f"ledger persist missing: {cfg.ledger_persist}")

    # recovery path correspondence (always for this run_id archive)
    enospc_anchor = (
        cfg.matches_already_attempted == ENOSPC_MATCHES_ATTEMPTED
        and cfg.next_match_index == ENOSPC_NEXT_MATCH
    )
    details["enospc_anchor_resume"] = enospc_anchor
    if cfg.require_recovery_hash_match:
        if str(cfg.tmp_batch) != recovery["experiment"]["archive_tmp"]:
            errors.append("tmp_batch != recovery archive_tmp")
        if str(cfg.persist) != recovery["experiment"]["archive_persist"]:
            errors.append("persist != recovery archive_persist")
        if recovery["match_15"]["classification"] != "INVALID_ENOSPC_AFTER_ENROLLMENT":
            errors.append("recovery match_15 classification mismatch")
        # Anchor ledger next index at ENOSPC recovery must still be 19; later
        # continuations may have advanced past it after successful enrolls.
        if enospc_anchor and recovery["ledger_reconciliation"]["next_allowed_trial_index"] != ENOSPC_NEXT_TRIAL:
            errors.append("recovery next_allowed_trial_index mismatch")

    # budget / match indices — absolute max_matches=60; env must be internally consistent
    if cfg.matches_already_attempted < ENOSPC_MATCHES_ATTEMPTED:
        errors.append(
            f"matches_already_attempted={cfg.matches_already_attempted} < ENOSPC floor {ENOSPC_MATCHES_ATTEMPTED}"
        )
    if enospc_anchor:
        if cfg.matches_already_attempted != ENOSPC_MATCHES_ATTEMPTED:
            errors.append(
                f"matches_already_attempted={cfg.matches_already_attempted} != {ENOSPC_MATCHES_ATTEMPTED}"
            )
        if cfg.next_match_index != ENOSPC_NEXT_MATCH:
            errors.append(f"next_match_index={cfg.next_match_index} != {ENOSPC_NEXT_MATCH}")
    if cfg.next_match_index != cfg.matches_already_attempted + 1:
        errors.append("next_match_index must equal matches_already_attempted+1")
    if cfg.next_match_index in PROTECTED_BLOCKS:
        errors.append(f"REFUSE: next match must not be protected block {cfg.next_match_index}")
    if cfg.next_match_index > max_matches:
        errors.append(f"next_match_index {cfg.next_match_index} > max_matches {max_matches}")
    matches_remaining = max_matches - cfg.matches_already_attempted
    if enospc_anchor and matches_remaining != 45:
        errors.append(f"matches_remaining={matches_remaining} != 45")
    details["matches_remaining"] = matches_remaining
    details["matches_attempted"] = cfg.matches_already_attempted
    details["next_match"] = cfg.next_match_index

    # refuse overwrite of protected / destination blocks
    b15 = cfg.acquire_tmp / "acquire_block_15"
    if not b15.is_dir():
        errors.append("acquire_block_15 missing (ENOSPC evidence required)")
    dest_block = f"acquire_block_{cfg.next_match_index}"
    dest_tmp = cfg.acquire_tmp / dest_block
    dest_pers = cfg.acquire_persist / dest_block
    if dest_tmp.exists():
        errors.append(f"{dest_block} already exists in tmp")
    if dest_pers.exists():
        errors.append(f"{dest_block} already exists in persist")
    if cfg.next_match_index in PROTECTED_BLOCKS:
        errors.append("REFUSE write to acquire_block_15")
    details["dest_block"] = dest_block

    # port base
    if cfg.port_base != EXPECTED_PORT_BASE and cfg.require_recovery_hash_match:
        errors.append(f"port_base={cfg.port_base} != {EXPECTED_PORT_BASE}")
    next_port = cfg.port_base + cfg.next_match_index * 20
    details["next_port"] = next_port

    # plan / ledger
    try:
        plan = load_plan(cfg.plan_path)
    except Exception as e:
        errors.append(f"plan load failed: {e}")
        plan = None

    recovered = -1
    if plan is not None:
        if plan.plan_sha256 != MANIFEST_PLAN_SHA256:
            errors.append("plan sha diverge from manifest freeze")
        if cfg.require_recovery_hash_match:
            rec_hash = recovery["hashes"]["plan_file_sha256"]
            if plan.plan_sha256 != rec_hash:
                errors.append("plan sha != recovery hashes.plan_file_sha256")

        led = TrialLedger(cfg.ledger_tmp, plan, cfg.run_id)
        try:
            audit = led.audit_integrity()
        except Exception as e:
            errors.append(f"ledger audit failed: {e}")
            audit = {"ok": False, "n_enrolled": -1, "next_available_index": -1, "sequence_parity": False}

        recovered = led.recover_next_index()
        details["recover_next_index"] = recovered
        details["n_enrolled"] = audit.get("n_enrolled")
        details["sequence_parity"] = audit.get("sequence_parity")
        details["ledger_audit_ok"] = audit.get("ok")

        if recovered < ENOSPC_NEXT_TRIAL:
            errors.append(f"recover_next_index={recovered} < ENOSPC floor {ENOSPC_NEXT_TRIAL}")
        if enospc_anchor and recovered != ENOSPC_NEXT_TRIAL:
            errors.append(f"recover_next_index={recovered} != {ENOSPC_NEXT_TRIAL}")
        if not audit.get("sequence_parity"):
            errors.append("sequence parity failed for enrolled 0..N")
        if audit.get("n_enrolled") != recovered:
            errors.append(f"n_enrolled={audit.get('n_enrolled')} != recover_next_index={recovered}")
        if not audit.get("ok"):
            errors.append(f"ledger integrity violations: {audit.get('violations')}")

        if recovered < 0 or recovered >= len(plan.sequence):
            errors.append("plan exhausted before next trial")
        else:
            next_arm = plan.arm_at(recovered)
            details["next_arm"] = next_arm
            details["remaining_sequence_prefix"] = plan.sequence[recovered : recovered + 8]
            if enospc_anchor and next_arm != ENOSPC_NEXT_ARM:
                errors.append(f"plan[{recovered}]={next_arm} != {ENOSPC_NEXT_ARM}")

        enrolled = led.enrolled_events()
        by_idx = {int(e["trial_index"]): e for e in enrolled}
        if 18 not in by_idx:
            errors.append("trial 18 absent (must remain ENROLLED/consumed)")
        else:
            e18 = by_idx[18]
            if e18.get("state") != "ENROLLED":
                errors.append("trial 18 not ENROLLED")
            if e18.get("assigned_arm") != "TREATMENT_APPLY":
                errors.append("trial 18 arm mismatch")
            if e18.get("block_id") != "acquire_block_15":
                errors.append("trial 18 block_id mismatch")
            details["trial_18"] = {
                "state": e18.get("state"),
                "assigned_arm": e18.get("assigned_arm"),
                "actual_action": e18.get("actual_action"),
                "possession_id": e18.get("possession_id"),
                "itt_missing": True,
            }

        if recovered == 18:
            errors.append("REFUSE: would reuse trial_index 18")

        # ledger must be writable for resume (ENOSPC finalize had chmod a-w)
        for name in ("ledger_events.jsonl", "ledger_header.json"):
            a = cfg.ledger_tmp / name
            b = cfg.ledger_persist / name
            if not a.is_file() or not b.is_file():
                errors.append(f"missing ledger file {name}")
                continue
            sa, sb = sha256_path(a), sha256_path(b)
            details[f"sha_{name}_tmp"] = sa
            details[f"sha_{name}_persist"] = sb
            if sa != sb:
                errors.append(f"ledger tmp/persist diverge: {name}")
            # At ENOSPC anchor, hashes must still match recovery freeze.
            # After successful later enrolls, events diverge from recovery snapshot.
            if cfg.require_recovery_hash_match and enospc_anchor:
                key = "ledger_events_sha256" if "events" in name else "ledger_header_sha256"
                if sa != recovery["hashes"][key]:
                    errors.append(f"ledger {name} sha != recovery hashes.{key}")
            if not os.access(a, os.W_OK):
                errors.append(f"ledger not writable: {a} (enroll_fsync would fail-closed)")
            if not os.access(b, os.W_OK):
                errors.append(f"persist ledger not writable: {b}")

    # priors 1-14 existence (deep optional)
    for i in range(1, 15):
        if not (cfg.acquire_tmp / f"acquire_block_{i}").is_dir():
            errors.append(f"acquire_block_{i} missing")
    if not cfg.skip_prior_match_deep and plan is not None:
        for i in range(1, 15):
            b = cfg.acquire_tmp / f"acquire_block_{i}"
            mdirs = [p for p in b.glob("match_*") if p.is_dir()]
            if not mdirs:
                errors.append(f"acquire_block_{i} has no match dir")

    # processes / ports
    if not cfg.skip_process_check:
        hits = residual_acquire_processes(port_base=cfg.port_base)
        details["residual_processes"] = hits
        if hits:
            errors.append(f"residual acquire processes: {len(hits)}")
    if not cfg.skip_port_check:
        if port_in_use(next_port):
            errors.append(f"port {next_port} occupied")
        if port_in_use(next_port + 1):
            warnings.append(f"coach port {next_port+1} occupied")

    # disk — for mid-run continuation, require free >= projected remaining need
    # and never below emergency floor; ENOSPC first resume also requires MIN_FREE_GIB.
    free_b = cfg.free_bytes_override if cfg.free_bytes_override is not None else free_bytes("/")
    min_b = int(MIN_FREE_GIB * (1024**3))
    details["free_bytes"] = free_b
    details["free_gib"] = free_b / (1024**3)
    details["required_gib"] = MIN_FREE_GIB if enospc_anchor else project_disk_need(matches_remaining=matches_remaining)["projected_need_gib"]
    details["disk_projection"] = project_disk_need(matches_remaining=matches_remaining)
    if not cfg.skip_disk_check:
        if enospc_anchor and free_b < min_b:
            errors.append(
                f"free {free_b/(1024**3):.3f} GiB < required {MIN_FREE_GIB} GiB"
            )
        proj = details["disk_projection"]
        if free_b < proj["projected_need_bytes"]:
            errors.append(
                f"free {free_b/(1024**3):.3f} GiB < projected need {proj['projected_need_gib']:.3f} GiB"
            )
        if free_b < EMERGENCY_FLOOR_BYTES:
            errors.append("free below emergency floor")

    # flags
    errors.extend(_check_versioned_flags_false())

    # launch continuity
    launch_path = cfg.acquire_tmp / "ACQUIRE_LAUNCH.json"
    if launch_path.is_file():
        launch = json.loads(launch_path.read_text())
        details["started_unix"] = launch.get("started_unix")
        details["launch_run_id"] = launch.get("run_id")
        if launch.get("run_id") != cfg.run_id:
            errors.append("ACQUIRE_LAUNCH run_id mismatch")
        if int(launch.get("max_matches", -1)) != max_matches:
            errors.append("ACQUIRE_LAUNCH max_matches mismatch")
    else:
        errors.append("ACQUIRE_LAUNCH.json missing")

    ok = len(errors) == 0
    details["dry_run"] = cfg.dry_run
    details["trials_consumed"] = recovered if recovered >= 0 else None
    details["next_trial"] = recovered if recovered >= 0 else None
    return ResumePreflightResult(ok=ok, errors=errors, warnings=warnings, details=details)


def print_safe_to_resume(cfg: ResumeConfig, result: ResumePreflightResult) -> None:
    d = result.details
    print("SAFE_TO_RESUME")
    print(f"run_id={cfg.run_id}")
    print(f"archive_tmp={cfg.tmp_batch}")
    print(f"archive_persist={cfg.persist}")
    print(f"matches_attempted={d.get('matches_attempted')}")
    print(f"next_match={d.get('next_match')}")
    print(f"trials_consumed={d.get('trials_consumed')}")
    print(f"next_trial={d.get('next_trial')}")
    print(f"next_arm={d.get('next_arm')}")
    print(f"matches_remaining={d.get('matches_remaining')}")
    print(f"free_GiB={d.get('free_gib'):.3f}")
    print(f"required_GiB={d.get('required_gib')}")
    print("RESUME_CMD_EXACT=")
    print(
        "PV_V222_RESUME=1 "
        f"PV_V222_RESUME_RUN_ID={cfg.run_id} "
        f"PV_V222_TRIAL_TMP={cfg.tmp_batch} "
        f"PV_DEBUG_ARCHIVE_ROOT={cfg.persist_root} "
        f"PV_V222_RESUME_NEXT_MATCH_INDEX={cfg.next_match_index} "
        f"PV_V222_RESUME_MATCHES_ALREADY_ATTEMPTED={cfg.matches_already_attempted} "
        f"PV_PORT_BASE={cfg.port_base} "
        "bash script/run_v222_possession_randomized_acquire.sh --resume"
    )


def snapshot_hashes(acquire_tmp: Path) -> Dict[str, Any]:
    """Hashable snapshot of critical paths (for dry-run mutation checks)."""
    out: Dict[str, Any] = {"files": {}, "exists": {}, "sizes": {}}
    ledger = acquire_tmp / "trial_ledger"
    for name in ("ledger_events.jsonl", "ledger_header.json"):
        p = ledger / name
        out["exists"][str(p)] = p.exists()
        if p.exists():
            out["files"][str(p)] = sha256_path(p)
            out["sizes"][str(p)] = p.stat().st_size
    ck = acquire_tmp / "checkpoints" / "latest_checkpoint.json"
    out["exists"][str(ck)] = ck.exists()
    if ck.exists():
        out["files"][str(ck)] = sha256_path(ck)
        out["sizes"][str(ck)] = ck.stat().st_size
    for i in (15, 16):
        b = acquire_tmp / f"acquire_block_{i}"
        out["exists"][str(b)] = b.exists()
        if b.is_dir():
            # fingerprint: sorted relative paths + sizes
            entries = []
            for r, _, fs in os.walk(b):
                for f in fs:
                    fp = Path(r) / f
                    entries.append(f"{fp.relative_to(b)}:{fp.stat().st_size}:{sha256_path(fp)}")
            out["files"][str(b)] = hashlib.sha256("\n".join(sorted(entries)).encode()).hexdigest()
    out["block16_exists"] = (acquire_tmp / "acquire_block_16").exists()
    # count files under acquire
    n = 0
    total = 0
    for r, _, fs in os.walk(acquire_tmp):
        for f in fs:
            n += 1
            try:
                total += (Path(r) / f).stat().st_size
            except OSError:
                pass
    out["n_files"] = n
    out["total_bytes"] = total
    return out


def assert_snapshots_equal(before: Dict[str, Any], after: Dict[str, Any]) -> None:
    if before != after:
        raise ResumeError(f"dry-run mutated state: before!=after keys={set(before)^set(after)}")


def simulate_enroll_next(led: TrialLedger, *, match_id: str, block_id: str) -> Dict[str, Any]:
    """Used only on disposable clones."""
    idx = led.recover_next_index()
    arm = led.plan.arm_at(idx)
    ev = led.enroll(
        match_id=match_id,
        block_id=block_id,
        possession_id=f"sim-{idx:04d}",
        eligible_cycle=100 + idx,
        runner_unum=11,
        target={"x": 1.0, "y": 1.0},
        p9_state={"sim": True},
    )
    assert ev["trial_index"] == idx
    assert ev["assigned_arm"] == arm
    return ev


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: v222_possession_randomized_resume.py preflight|disk-guard|dry-run-report", file=sys.stderr)
        return 2
    cmd = argv[0]
    if cmd == "preflight":
        dry = "--dry-run" in argv
        cfg = ResumeConfig.from_env(dry_run=dry)
        result = validate_resume(cfg)
        print(json.dumps({"ok": result.ok, "errors": result.errors, "warnings": result.warnings, "details": result.details}, indent=2))
        return 0 if result.ok else 9
    if cmd == "disk-guard":
        rem = int(argv[1])
        out = disk_guard_before_match(matches_remaining_including_this=rem)
        print(json.dumps(out, indent=2))
        return 0 if out["ok"] else 9
    if cmd == "dry-run-report":
        cfg = ResumeConfig.from_env(dry_run=True)
        before = snapshot_hashes(cfg.acquire_tmp)
        result = validate_resume(cfg)
        after = snapshot_hashes(cfg.acquire_tmp)
        assert_snapshots_equal(before, after)
        if not result.ok:
            print("RESUME_PREFLIGHT_FAILED", file=sys.stderr)
            print(json.dumps(result.errors, indent=2), file=sys.stderr)
            return 9
        print_safe_to_resume(cfg, result)
        print("DRY_RUN_NO_MUTATION_OK")
        return 0
    print(f"unknown cmd {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
