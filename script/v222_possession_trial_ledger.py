#!/usr/bin/env python3
"""Append-only ledger for V2.2.2 possession-randomized trials.

Canonical implementation of IMPLEMENTATION_PROTOCOL_V1.json index transport.
Does not alter the frozen randomization sequence or causal design.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

EXPECTED_SEED = 20260928
EXPECTED_SEQ_LEN = 128
ARMS = ("TREATMENT_APPLY", "CONTROL_SHADOW")
SCHEMA = "v222_trial_ledger_v1"

# Manifest-frozen expected plan file sha (bytes of RANDOMIZATION_PLAN.json).
# Recomputed at load and compared; must match PRE_EXPERIMENT_MANIFEST.
MANIFEST_PLAN_SHA256 = "492595f35f598929206bd9ad565f6e2095f51e4f3130ad1049fa7a6d49e2f437"
MANIFEST_SEQUENCE_SHA256 = "8292eb4fae3bc8bab9eec53bc23a653a2083821165a845e1368b1101236b88f8"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canonical_json(obj: Dict[str, Any]) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def event_checksum(event: Dict[str, Any]) -> str:
    payload = {k: v for k, v in event.items() if k != "event_sha256"}
    return sha256_bytes(canonical_json(payload).encode("utf-8"))


def sequence_checksum(seq: List[str]) -> str:
    return sha256_bytes(canonical_json({"global_sequence": seq}).encode("utf-8"))
    # NOTE: manifesto uses json.dumps(seq, separators=(',',':')) without wrapper.
    # Keep manifesto-compatible helper below.


def sequence_checksum_manifest(seq: List[str]) -> str:
    return sha256_bytes(json.dumps(seq, separators=(",", ":")).encode("utf-8"))


def possession_id(run_id: str, match_id: str, poss_start_cycle: int) -> str:
    raw = f"{run_id}|{match_id}|{poss_start_cycle}|carrier=9"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def trial_id(trial_index: int, poss_id: str) -> str:
    return f"TRIAL-{trial_index:04d}-{poss_id}"


@dataclass
class Plan:
    path: Path
    seed: int
    sequence: List[str]
    plan_sha256: str
    sequence_sha256: str

    def arm_at(self, index: int) -> str:
        if index < 0 or index >= len(self.sequence):
            raise IndexError(f"trial_index out of range: {index}")
        arm = self.sequence[index]
        if arm not in ARMS:
            raise ValueError(f"unknown arm: {arm}")
        return arm


def load_plan(path: Path, *, require_manifest_hash: bool = True) -> Plan:
    raw = path.read_bytes()
    plan_sha = sha256_bytes(raw)
    data = json.loads(raw.decode("utf-8"))
    seed = int(data["experiment_seed"])
    seq = list(data["global_sequence"])
    if seed != EXPECTED_SEED:
        raise RuntimeError(f"seed diverge: {seed} != {EXPECTED_SEED}")
    if len(seq) != EXPECTED_SEQ_LEN:
        raise RuntimeError(f"sequence length diverge: {len(seq)}")
    seq_sha = sequence_checksum_manifest(seq)
    if seq_sha != MANIFEST_SEQUENCE_SHA256:
        raise RuntimeError(f"sequence_sha diverge: {seq_sha}")
    if require_manifest_hash and plan_sha != MANIFEST_PLAN_SHA256:
        raise RuntimeError(
            f"plan file sha diverge: {plan_sha} != {MANIFEST_PLAN_SHA256}"
        )
    for a in seq:
        if a not in ARMS:
            raise RuntimeError(f"unknown arm in plan: {a}")
    return Plan(
        path=path.resolve(),
        seed=seed,
        sequence=seq,
        plan_sha256=plan_sha,
        sequence_sha256=seq_sha,
    )


class LedgerError(RuntimeError):
    pass


class TrialLedger:
    """Append-only flocked ledger directory."""

    def __init__(self, root: Path, plan: Plan, run_id: str):
        self.root = Path(root)
        self.plan = plan
        self.run_id = run_id
        self.header_path = self.root / "ledger_header.json"
        self.events_path = self.root / "ledger_events.jsonl"
        self.lock_path = self.root / "ledger.lock"
        self.runtime_path = self.root / "match_runtime.json"

    def _lock(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock_path.touch(exist_ok=True)
        fd = os.open(str(self.lock_path), os.O_RDWR)
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def _unlock(self, fd: int) -> None:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    def _fsync_file(self, path: Path) -> None:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _fsync_dir(self) -> None:
        fd = os.open(str(self.root), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def initialize_if_needed(self) -> Dict[str, Any]:
        fd = self._lock()
        try:
            if self.header_path.exists():
                header = json.loads(self.header_path.read_text())
                self._validate_header(header)
                return header
            header = {
                "schema_version": SCHEMA,
                "run_id": self.run_id,
                "plan_path": str(self.plan.path),
                "plan_sha256": self.plan.plan_sha256,
                "sequence_sha256": self.plan.sequence_sha256,
                "experiment_seed": self.plan.seed,
                "sequence_length": len(self.plan.sequence),
                "next_available_index": 0,
                "created_unix": int(time.time()),
            }
            header["header_sha256"] = sha256_bytes(
                canonical_json({k: v for k, v in header.items() if k != "header_sha256"}).encode()
            )
            self.events_path.touch()
            self._atomic_write_json(self.header_path, header)
            self._fsync_dir()
            return header
        finally:
            self._unlock(fd)

    def _atomic_write_json(self, path: Path, obj: Dict[str, Any]) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        data = json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
        tmp.write_text(data)
        fd = os.open(str(tmp), os.O_RDWR)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
        self._fsync_file(path)

    def _validate_header(self, header: Dict[str, Any]) -> None:
        if header.get("run_id") != self.run_id:
            raise LedgerError(f"run_id mismatch: {header.get('run_id')} vs {self.run_id}")
        if header.get("plan_sha256") != self.plan.plan_sha256:
            raise LedgerError("plan_sha256 mismatch in header")
        if header.get("experiment_seed") != EXPECTED_SEED:
            raise LedgerError("seed mismatch in header")
        if int(header.get("sequence_length", -1)) != EXPECTED_SEQ_LEN:
            raise LedgerError("sequence_length mismatch")

    def read_events(self) -> List[Dict[str, Any]]:
        if not self.events_path.exists():
            return []
        out = []
        for line in self.events_path.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            out.append(json.loads(line))
        return out

    def recover_next_index(self) -> int:
        events = self.read_events()
        enrolled = [e for e in events if e.get("state") == "ENROLLED"]
        if not enrolled:
            return 0
        return max(int(e["trial_index"]) for e in enrolled) + 1

    def _prev_event_sha(self, events: List[Dict[str, Any]]) -> str:
        if not events:
            return "GENESIS"
        return events[-1].get("event_sha256", "GENESIS")

    def enroll(
        self,
        *,
        match_id: str,
        block_id: str,
        possession_id: str,
        eligible_cycle: int,
        runner_unum: int,
        target: Dict[str, float],
        p9_state: Dict[str, Any],
    ) -> Dict[str, Any]:
        fd = self._lock()
        try:
            header = json.loads(self.header_path.read_text())
            self._validate_header(header)
            events = self.read_events()
            # Recover header if crash left it stale.
            recovered = self.recover_next_index()
            if int(header["next_available_index"]) != recovered:
                # Allow recovery only when header behind events or empty mismatch
                if recovered > int(header["next_available_index"]):
                    header["next_available_index"] = recovered

            # Duplicate possession?
            for e in events:
                if e.get("state") == "ENROLLED" and e.get("possession_id") == possession_id:
                    raise LedgerError(f"possession already enrolled: {possession_id}")

            # Duplicate index check
            used = {int(e["trial_index"]) for e in events if e.get("state") == "ENROLLED"}
            idx = int(header["next_available_index"])
            if idx in used:
                raise LedgerError(f"trial_index already used: {idx}")
            if idx != recovered:
                # unexplained skip
                if idx > recovered:
                    raise LedgerError(f"index skip detected: header={idx} recovered={recovered}")
            if idx >= len(self.plan.sequence):
                raise LedgerError("PLAN_EXHAUSTED")

            arm = self.plan.arm_at(idx)
            tid = trial_id(idx, possession_id)
            event = {
                "event_id": f"evt-{idx:04d}-{int(time.time()*1e6)}",
                "unix_ns": time.time_ns(),
                "state": "ENROLLED",
                "trial_index": idx,
                "assigned_arm": arm,
                "run_id": self.run_id,
                "match_id": match_id,
                "block_id": block_id,
                "possession_id": possession_id,
                "trial_id": tid,
                "eligible_cycle": eligible_cycle,
                "runner_unum": runner_unum,
                "target": target,
                "p9_state": p9_state,
                "plan_sha256": self.plan.plan_sha256,
                "prev_event_sha256": self._prev_event_sha(events),
                "actual_action": "PENDING",
                "compliance": "PENDING",
            }
            event["event_sha256"] = event_checksum(event)

            # Append + fsync BEFORE returning arm to caller (apply gate).
            with open(self.events_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())

            header["next_available_index"] = idx + 1
            header["header_sha256"] = sha256_bytes(
                canonical_json({k: v for k, v in header.items() if k != "header_sha256"}).encode()
            )
            self._atomic_write_json(self.header_path, header)
            self._fsync_dir()
            return event
        finally:
            self._unlock(fd)

    def complete(
        self,
        trial_index: int,
        *,
        actual_action: str,
        compliance: str,
        outcome_window: Dict[str, int],
        washout: Dict[str, int],
        noncompliance_reason: str = "",
    ) -> Dict[str, Any]:
        fd = self._lock()
        try:
            events = self.read_events()
            enrolled = next(
                (e for e in events if e.get("state") == "ENROLLED" and int(e["trial_index"]) == trial_index),
                None,
            )
            if enrolled is None:
                raise LedgerError(f"no ENROLLED for index {trial_index}")
            event = {
                "event_id": f"cmp-{trial_index:04d}-{int(time.time()*1e6)}",
                "unix_ns": time.time_ns(),
                "state": "COMPLETED",
                "trial_index": trial_index,
                "assigned_arm": enrolled["assigned_arm"],
                "run_id": enrolled["run_id"],
                "match_id": enrolled["match_id"],
                "block_id": enrolled["block_id"],
                "possession_id": enrolled["possession_id"],
                "trial_id": enrolled["trial_id"],
                "eligible_cycle": enrolled["eligible_cycle"],
                "runner_unum": enrolled["runner_unum"],
                "target": enrolled["target"],
                "plan_sha256": self.plan.plan_sha256,
                "prev_event_sha256": self._prev_event_sha(events),
                "actual_action": actual_action,
                "compliance": compliance,
                "noncompliance_reason": noncompliance_reason,
                "outcome_window": outcome_window,
                "washout": washout,
            }
            event["event_sha256"] = event_checksum(event)
            with open(self.events_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self._fsync_dir()
            return event
        finally:
            self._unlock(fd)

    def mark_invalid(self, trial_index: int, reason: str) -> Dict[str, Any]:
        fd = self._lock()
        try:
            events = self.read_events()
            event = {
                "event_id": f"inv-{trial_index:04d}-{int(time.time()*1e6)}",
                "unix_ns": time.time_ns(),
                "state": "INVALID",
                "trial_index": trial_index,
                "assigned_arm": None,
                "run_id": self.run_id,
                "match_id": "",
                "block_id": "",
                "possession_id": "",
                "trial_id": "",
                "eligible_cycle": -1,
                "runner_unum": -1,
                "target": {},
                "plan_sha256": self.plan.plan_sha256,
                "prev_event_sha256": self._prev_event_sha(events),
                "reason": reason,
            }
            event["event_sha256"] = event_checksum(event)
            with open(self.events_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            # INVALID does not advance next_available_index (protocol).
            self._fsync_dir()
            return event
        finally:
            self._unlock(fd)

    def set_runtime(self, runtime: Dict[str, Any]) -> None:
        fd = self._lock()
        try:
            self._atomic_write_json(self.runtime_path, runtime)
            self._fsync_dir()
        finally:
            self._unlock(fd)

    def get_runtime(self) -> Dict[str, Any]:
        if not self.runtime_path.exists():
            return {}
        return json.loads(self.runtime_path.read_text())

    def enrolled_events(self) -> List[Dict[str, Any]]:
        return [e for e in self.read_events() if e.get("state") == "ENROLLED"]

    def audit_integrity(self) -> Dict[str, Any]:
        header = json.loads(self.header_path.read_text()) if self.header_path.exists() else {}
        events = self.read_events()
        violations = []
        enrolled = [e for e in events if e.get("state") == "ENROLLED"]
        indices = [int(e["trial_index"]) for e in enrolled]
        if indices != sorted(indices):
            violations.append("non_monotonic_enrolled_order")
        if indices and indices != list(range(indices[0], indices[-1] + 1)):
            # Allow starting at 0 only; gaps are skips
            expected = list(range(0, max(indices) + 1))
            if indices != expected:
                violations.append({"skip_or_reuse": {"observed": indices, "expected_prefix": expected}})
        seen = set()
        for e in enrolled:
            i = int(e["trial_index"])
            if i in seen:
                violations.append({"reuse": i})
            seen.add(i)
            if e.get("assigned_arm") != self.plan.arm_at(i):
                violations.append({"arm_mismatch": {"index": i, "got": e.get("assigned_arm")}})
            if e.get("event_sha256") and event_checksum(e) != e.get("event_sha256"):
                violations.append({"checksum_fail": e.get("event_id")})
            if e.get("plan_sha256") != self.plan.plan_sha256:
                violations.append({"plan_hash_fail": e.get("event_id")})
        poss = [e.get("possession_id") for e in enrolled]
        if len(poss) != len(set(poss)):
            violations.append("duplicate_possession_id")
        recovered = self.recover_next_index()
        if header and int(header.get("next_available_index", -1)) != recovered:
            violations.append(
                {
                    "header_desync": {
                        "header": header.get("next_available_index"),
                        "recovered": recovered,
                    }
                }
            )
        return {
            "ok": len(violations) == 0,
            "violations": violations,
            "n_enrolled": len(enrolled),
            "next_available_index": recovered,
            "observed_arms": [e["assigned_arm"] for e in enrolled],
            "expected_arms": [self.plan.arm_at(i) for i in indices],
            "sequence_parity": [e["assigned_arm"] for e in enrolled]
            == [self.plan.arm_at(i) for i in indices],
        }
