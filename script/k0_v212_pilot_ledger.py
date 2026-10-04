#!/usr/bin/env python3
"""Append-only stratified ledger for K0 V2.1.2 randomized pilot (not V222)."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ARMS = ("TREATMENT_APPLY", "CONTROL_SHADOW")
STRATA = ("CONTROLLED_DRIBBLE", "LATERAL_ESCAPE")
SCHEMA = "k0_v212_pilot_ledger_v1"
EXPECTED_SEED = 20261004
EXPECTED_N = 256


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def seq_sha(seq: List[str]) -> str:
    return sha256_bytes(json.dumps(seq, separators=(",", ":")).encode())


class PilotPlan:
    def __init__(self, path: Path):
        raw = path.read_bytes()
        self.path = path.resolve()
        self.plan_sha256 = sha256_bytes(raw)
        data = json.loads(raw.decode())
        if int(data["experiment_seed"]) != EXPECTED_SEED:
            raise RuntimeError("seed mismatch")
        self.seed = EXPECTED_SEED
        self.sequences = {s: list(data["sequences"][s]) for s in STRATA}
        for s in STRATA:
            if len(self.sequences[s]) != EXPECTED_N:
                raise RuntimeError(f"len {s}")
            if seq_sha(self.sequences[s]) != data["sequence_sha256"][s]:
                raise RuntimeError(f"seq sha {s}")
            for i in range(0, EXPECTED_N, 4):
                b = self.sequences[s][i : i + 4]
                if b.count("TREATMENT_APPLY") != 2 or b.count("CONTROL_SHADOW") != 2:
                    raise RuntimeError(f"block imbalance {s}@{i}")

    def arm(self, stratum: str, idx: int) -> str:
        return self.sequences[stratum][idx]


class PilotLedger:
    def __init__(self, root: Path, plan: PilotPlan, run_id: str):
        self.root = Path(root)
        self.plan = plan
        self.run_id = run_id
        self.header_path = self.root / "ledger_header.json"
        self.events_path = self.root / "ledger_events.jsonl"
        self.lock_path = self.root / "ledger.lock"

    def _lock(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock_path.touch(exist_ok=True)
        fd = os.open(str(self.lock_path), os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def _unlock(self, fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    def _fsync_path(self, path: Path) -> None:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _atomic_json(self, path: Path, obj: Dict[str, Any]) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
        fd = os.open(str(tmp), os.O_RDWR)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
        self._fsync_path(path)

    def initialize_if_needed(self) -> Dict[str, Any]:
        fd = self._lock()
        try:
            if self.header_path.exists():
                return json.loads(self.header_path.read_text())
            header = {
                "schema_version": SCHEMA,
                "run_id": self.run_id,
                "plan_path": str(self.plan.path),
                "plan_sha256": self.plan.plan_sha256,
                "experiment_seed": self.plan.seed,
                "next_index_by_stratum": {s: 0 for s in STRATA},
                "next_global_trial_id": 0,
                "created_unix": int(time.time()),
            }
            self.events_path.touch()
            self._atomic_json(self.header_path, header)
            os.fsync(os.open(str(self.root), os.O_RDONLY))
            return header
        finally:
            self._unlock(fd)

    def recover_indices(self) -> Tuple[Dict[str, int], int]:
        nxt = {s: 0 for s in STRATA}
        g = 0
        if not self.events_path.exists():
            return nxt, g
        for line in self.events_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            o = json.loads(line)
            if o.get("status") != "ENROLLED":
                continue
            s = o["stratum"]
            nxt[s] = max(nxt[s], int(o["stratum_trial_index"]) + 1)
            g = max(g, int(o["global_trial_id"]) + 1)
        return nxt, g

    def enroll(
        self,
        *,
        stratum: str,
        match_id: str,
        cycle: int,
        episode_key: str,
        candidate_id: str,
        side: str,
    ) -> Dict[str, Any]:
        if stratum not in STRATA:
            raise ValueError(stratum)
        fd = self._lock()
        try:
            header = json.loads(self.header_path.read_text())
            if header.get("plan_sha256") != self.plan.plan_sha256:
                raise RuntimeError("plan hash mismatch")
            if header.get("run_id") != self.run_id:
                raise RuntimeError("run_id mismatch")
            # duplicate episode?
            for line in self.events_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                o = json.loads(line)
                if o.get("episode_key") == episode_key and o.get("status") == "ENROLLED":
                    return {**o, "already_enrolled": True}
            recovered, g_rec = self.recover_indices()
            for s in STRATA:
                h = int(header["next_index_by_stratum"][s])
                if h < recovered[s]:
                    header["next_index_by_stratum"][s] = recovered[s]
                elif h > recovered[s]:
                    raise RuntimeError(f"index_skip_{s}")
            g = max(int(header["next_global_trial_id"]), g_rec)
            idx = int(header["next_index_by_stratum"][stratum])
            if idx >= EXPECTED_N:
                raise RuntimeError("PLAN_EXHAUSTED")
            arm = self.plan.arm(stratum, idx)
            event = {
                "status": "ENROLLED",
                "global_trial_id": g,
                "stratum_trial_index": idx,
                "stratum": stratum,
                "arm": arm,
                "match": match_id,
                "cycle": cycle,
                "episode_key": episode_key,
                "candidate_id": candidate_id,
                "side": side,
                "plan_sha256": self.plan.plan_sha256,
                "timestamp_unix": int(time.time()),
                "apply_result": "PENDING",
                "outcome_status": "PENDING",
                "run_id": self.run_id,
            }
            with open(self.events_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event, separators=(",", ":"), ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            header["next_index_by_stratum"][stratum] = idx + 1
            header["next_global_trial_id"] = g + 1
            self._atomic_json(self.header_path, header)
            return {**event, "already_enrolled": False}
        finally:
            self._unlock(fd)


def init_ledger(plan_path: Path, ledger_dir: Path, run_id: str) -> PilotLedger:
    plan = PilotPlan(plan_path)
    led = PilotLedger(ledger_dir, plan, run_id)
    led.initialize_if_needed()
    return led
