#!/usr/bin/env python3
"""Resume acquire for an existing neck DNN randomized pilot run_id/ledger."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# Reuse helpers from main runner
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_next_pass_dnn_neck_randomized_pilot import (  # type: ignore
    ACQ_PORTS, DOC, MAX_WALL_S, PLAN_SHA, PROTOCOL_SHA, ROOT,
    acquire_lock, free_gib, init_ledger, load_ledger_counts, load_primary_counts,
    run_match, sha, stopping_met, disk_cleanup_if_needed, required,
)

ARCHIVE = Path(os.environ.get(
    "PV_PILOT_RESUME_ARCHIVE",
    str(Path.home() / "Desktop/pv_debug_archives/next_pass_dnn_neck_randomized_pilot_20261004_091339"),
))
START_MATCH = int(os.environ.get("PV_PILOT_START_MATCH", "5"))


def main() -> int:
    lock = acquire_lock()
    summary_path = ARCHIVE / "RUN_SUMMARY.json"
    summary = json.loads(summary_path.read_text())
    run_id = summary["run_id"]
    ledger = ARCHIVE / "ledger"
    plan = DOC / "RANDOMIZATION_PLAN.json"
    if sha(DOC / "PILOT_PROTOCOL.json") != PROTOCOL_SHA:
        print("PROTOCOL_HASH_DRIFT"); return 5
    if sha(plan) != PLAN_SHA:
        print("PLAN_HASH_DRIFT"); return 6
    if not (ledger / "ledger_header.json").exists():
        print("LEDGER_MISSING"); return 7

    runtime = Path(f"/tmp/pv_debug/batch_runs/{run_id}_resume")
    runtime.mkdir(parents=True, exist_ok=True)
    t0 = time.time() - float(summary.get("wall_s") or 0)
    acq = list(summary.get("acquisition") or [])
    # drop trailing insufficient rows for restart
    acq = [r for r in acq if r.get("lifecycle") == "VALID" or (r.get("index") or 0) < START_MATCH]

    for i in range(START_MATCH, 11):
        if stopping_met(ARCHIVE, ledger, [r for r in acq if r.get("lifecycle") == "VALID"]):
            print("STOPPING_RULE_MET"); break
        if time.time() - t0 > MAX_WALL_S:
            print("MAX_WALL_TIME"); break
        need = required(11 - i)
        disk_cleanup_if_needed(need)
        if free_gib() < need:
            print("INSUFFICIENT_DISK_CAPACITY")
            break
        port = ACQ_PORTS[i - 1]
        row = run_match(
            i, port, runtime / f"acq_{i}", ARCHIVE, f"acq_match_{i}",
            run_id, ledger, plan, 11 - i, t0, half_time=300)
        # replace any prior row with same index
        acq = [r for r in acq if r.get("index") != i]
        acq.append(row)
        if row.get("contam_c", 0) > 0:
            print("DNN_NECK_RANDOMIZED_PILOT_SAFETY_FAILED contamination")
            break
        if row.get("lifecycle") == "VALID" and stopping_met(
                ARCHIVE, ledger, [r for r in acq if r.get("lifecycle") == "VALID"]):
            print("STOPPING_RULE_MET"); break

    summary["acquisition"] = sorted(acq, key=lambda r: r.get("index") or 0)
    summary["wall_s"] = time.time() - t0
    summary["resumed"] = True
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    (DOC / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print("ARCHIVE", ARCHIVE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
