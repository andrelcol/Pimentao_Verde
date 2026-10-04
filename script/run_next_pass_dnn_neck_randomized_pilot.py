#!/usr/bin/env python3
"""Smoke + acquire for next_pass DNN neck randomized pilot."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/next_pass_dnn_neck_randomized_pilot_v1"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SERVER = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
MODEL = ROOT / "src/data/deep/pass_prediction_yushan_w_fw.txt"
MODEL_SHA = "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2"
PROTOCOL_SHA = "bd0c060e00a4caa5ddd22f647de5f9d0fba284049a6b898497584972a4c308cc"
PLAN_SHA = "aea2b1ff6e1d35b54d3d93964ac940709078934a90a7fff0041d14da92d1cf64"
ACQ_PORTS = [49300 + i * 20 for i in range(10)]
SMOKE_PORTS = [49260, 49270, 49280, 49290]
MATCH_TIMEOUT_S = int(os.environ.get("PV_PILOT_MATCH_TIMEOUT", "1800"))
P90 = 0.12
MAX_WALL_S = int(os.environ.get("PV_PILOT_MAX_WALL_S", str(3 * 3600)))
T_ARM = "DNN_CANDIDATE_ENABLED"
C_ARM = "NORMAL_NECK_CONTROL_SHADOW"
LOCK_PATH = Path("/tmp/pv_neck_dnn_randomized_pilot.lock")


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def free_gib() -> float:
    return shutil.disk_usage("/").free / (1024**3)


def required(remaining: int) -> float:
    return max(8.0, P90 * remaining * 2 * 1.5)


def port_in_use(port: int) -> bool:
    r = subprocess.run(["ss", "-ltn"], capture_output=True, text=True)
    return f":{port} " in r.stdout


def acquire_lock() -> Any:
    import fcntl
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fh = open(LOCK_PATH, "a+")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("SECOND_INSTANCE_LOCKED")
        sys.exit(9)
    fh.write(f"pid={os.getpid()} utc={datetime.now(timezone.utc).isoformat()}\n")
    fh.flush()
    return fh


def disk_cleanup_if_needed(need: float) -> None:
    free = free_gib()
    if free >= need:
        return
    removed = []
    for p in ["/tmp/pv_parallel_opponent", "/tmp/pv_parallel_runtime", "/tmp/pv_parallel_logs", "/tmp/pv_debug"]:
        # only remove inactive batch children with archives elsewhere — keep conservative
        pass
    pd = Path("/tmp/pv_parallel_debug")
    if pd.exists():
        for child in list(pd.iterdir()):
            if child.name == "match_1_port_48000":
                continue
            # skip active ports
            if any(f"port_{p}" in child.name for p in ACQ_PORTS + SMOKE_PORTS):
                continue
            try:
                shutil.rmtree(child)
                removed.append(str(child))
            except Exception:
                pass
    br = Path("/tmp/pv_debug/batch_runs")
    if br.exists():
        for child in list(br.iterdir()):
            if "neck_randomized_pilot" in child.name and child.is_dir():
                # only remove if archive exists
                arch = Path.home() / "Desktop/pv_debug_archives" / child.name
                if arch.is_dir():
                    try:
                        shutil.rmtree(child)
                        removed.append(str(child))
                    except Exception:
                        pass
    audit = {
        "document": "DISK_CLEANUP_AUDIT",
        "utc": datetime.now(timezone.utc).isoformat(),
        "free_before": free,
        "free_after": free_gib(),
        "removed": removed,
        "required": need,
    }
    (DOC / "DISK_CLEANUP_AUDIT.json").write_text(json.dumps(audit, indent=2) + "\n")


def init_ledger(ledger: Path, run_id: str, plan_path: Path) -> None:
    ledger.mkdir(parents=True, exist_ok=True)
    header = {
        "run_id": run_id,
        "plan_sha256": PLAN_SHA,
        "protocol_sha256": PROTOCOL_SHA,
        "plan_path": str(plan_path),
        "next_trial_index": 0,
        "created_utc": datetime.now(timezone.utc).isoformat(),
    }
    (ledger / "ledger_header.json").write_text(json.dumps(header, indent=2) + "\n")
    (ledger / "ledger_events.jsonl").write_text("")
    shutil.copy2(plan_path, ledger / "RANDOMIZATION_PLAN.json")


def parse_lifecycle(md: Path) -> Dict[str, Any]:
    helios = rinobot = None
    for p in md.rglob("*"):
        m = re.search(r"HELIOS\d*_(\d+)-vs-Rinobot-Team_(\d+)", p.name)
        if m:
            helios, rinobot = int(m.group(1)), int(m.group(2))
            break
    pf = md / "referee_preflight.json"
    if pf.is_file():
        o = json.loads(pf.read_text())
        valid = bool(o.get("valid_complete_match") or o.get("valid_for_behavioral_analysis"))
        if int(o.get("force_play_on_count") or 0) > 0:
            valid = False
        return {"lifecycle": "VALID" if valid else "INVALID", "helios": helios, "rinobot": rinobot}
    return {"lifecycle": "INVALID", "helios": helios, "rinobot": rinobot}


def load_ledger_counts(ledger: Path) -> Dict[str, int]:
    ev = ledger / "ledger_events.jsonl"
    t = c = 0
    if not ev.exists():
        return {"trials_t": 0, "trials_c": 0, "next": 0}
    for line in ev.open(errors="replace"):
        if "ENROLLED" not in line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("status") != "ENROLLED":
            continue
        if o.get("arm") == T_ARM:
            t += 1
        elif o.get("arm") == C_ARM:
            c += 1
    nxt = 0
    hdr = ledger / "ledger_header.json"
    if hdr.exists():
        nxt = int(json.loads(hdr.read_text()).get("next_trial_index") or 0)
    return {"trials_t": t, "trials_c": c, "next": nxt}


def load_primary_counts(md: Optional[Path], ledger: Path) -> Dict[str, int]:
    out = {"obs_t": 0, "obs_c": 0, "succ_t": 0, "succ_c": 0, "not_t": 0, "not_c": 0,
           "applied_t": 0, "contam_c": 0}
    # from support logs
    paths = []
    if md:
        paths.extend(md.rglob("support_analysis.jsonl"))
    for f in paths:
        for line in f.open(errors="replace"):
            if "next_pass_dnn_neck_pilot_primary_v1" in line:
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                arm = o.get("arm")
                prim = o.get("primary")
                if arm == T_ARM:
                    if prim == "NOT_OBSERVABLE":
                        out["not_t"] += 1
                    else:
                        out["obs_t"] += 1
                        if prim == "SUCCESS":
                            out["succ_t"] += 1
                elif arm == C_ARM:
                    if prim == "NOT_OBSERVABLE":
                        out["not_c"] += 1
                    else:
                        out["obs_c"] += 1
                        if prim == "SUCCESS":
                            out["succ_c"] += 1
            if "next_pass_dnn_neck_pilot_cycle_v1" in line:
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("arm") == T_ARM and o.get("applied"):
                    out["applied_t"] += 1
                if o.get("arm") == C_ARM and o.get("contamination"):
                    out["contam_c"] += 1
    return out


def run_match(index: int, port: int, slot: Path, archive: Path, label: str,
              run_id: str, ledger: Path, plan: Path, remaining: int,
              t0: float, half_time: int = 300) -> Dict[str, Any]:
    need = required(max(1, remaining))
    disk_cleanup_if_needed(need)
    free = free_gib()
    counts = load_ledger_counts(ledger)
    print(
        f"MATCH_INDEX={index}\nCURRENT_PORT={port}\n"
        f"MONITOR_COMMAND=rcssmonitor -c --server-host=localhost --server-port={port}\n"
        f"FREE_DISK_GIB={free:.2f}\nREQUIRED_DISK_GIB={need:.2f}\n"
        f"RUN_ID={run_id}\nNEXT_TRIAL_INDEX={counts['next']}\n"
        f"TRIALS_T={counts['trials_t']}\nTRIALS_C={counts['trials_c']}\n"
        f"OBS_T=?\nOBS_C=?\nMATCH_STATUS=STARTING",
        flush=True,
    )
    if free < need:
        print("INSUFFICIENT_DISK_CAPACITY")
        return {"lifecycle": "INVALID", "reason": "INSUFFICIENT_DISK", "port": port, "label": label}
    if port_in_use(port):
        return {"lifecycle": "INVALID", "reason": "PORT_IN_USE", "port": port, "label": label}
    if time.time() - t0 > MAX_WALL_S:
        return {"lifecycle": "INVALID", "reason": "MAX_WALL", "port": port, "label": label}

    slot.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "PV_OPPONENT": "helios2025",
        "PV_SERVER_BIN": str(AUDITED),
        "PV_SERVER_HALF_TIME": str(half_time),
        "PV_SERVER_NR_EXTRA_HALFS": "0",
        "PV_ENABLE_GAME_ANALYSIS_LOG": "true",
        "PV_USE_NEXT_PASS_DNN_NECK_RANDOMIZED_PILOT": "true",
        "PV_LOG_NEXT_PASS_DNN_NECK_RANDOMIZED_PILOT": "true",
        "PV_NECK_PILOT_PLAN_PATH": str(plan),
        "PV_NECK_PILOT_LEDGER_PATH": str(ledger),
        "PV_NECK_PILOT_RUN_ID": run_id,
        "PV_NECK_PILOT_MATCH_ID": f"{run_id}_match_{index}_port_{port}",
        "PV_USE_NEXT_PASS_DNN_NECK_ACTUATION_SANITY": "false",
        "PV_LOG_NEXT_PASS_DNN_NECK_ACTUATION": "false",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0": "false",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21": "false",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212": "false",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT": "false",
    })
    cmd = ["bash", str(ROOT / "script/run_real_match_isolated.sh"),
           str(MATCH_TIMEOUT_S), str(port), str(slot), str(index)]
    disk_min = free
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
    while proc.poll() is None:
        free = free_gib()
        disk_min = min(disk_min, free)
        cands = sorted([c for c in slot.glob(f"match_{index}_*") if c.is_dir()])
        md = cands[-1] if cands else None
        lc = load_ledger_counts(ledger)
        pc = load_primary_counts(md, ledger)
        print(
            f"MATCH_INDEX={index}\nCURRENT_PORT={port}\nCYCLE=?\nPLAYMODE=?\nSCORE=?-?\n"
            f"TRIALS_T={lc['trials_t']}\nTRIALS_C={lc['trials_c']}\n"
            f"APPLIED_T={pc['applied_t']}\nCONTAMINATION_C={pc['contam_c']}\n"
            f"FREE_DISK_GIB={free:.2f}",
            flush=True,
        )
        time.sleep(20)

    cands = sorted([c for c in slot.glob(f"match_{index}_*") if c.is_dir()])
    md = cands[-1] if cands else None
    life = parse_lifecycle(md) if md else {"lifecycle": "INVALID", "helios": None, "rinobot": None}
    lc = load_ledger_counts(ledger)
    pc = load_primary_counts(md, ledger)
    dest = None
    if md:
        dest = archive / f"{'valid' if life['lifecycle']=='VALID' else 'invalid'}_{label}"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(md, dest)
        # free runtime copy after canonical archive
        try:
            shutil.rmtree(md)
        except Exception:
            pass
    print(
        f"MATCH_INDEX={index}\nCURRENT_PORT={port}\n"
        f"FINAL_SCORE={life.get('rinobot')}-{life.get('helios')}\n"
        f"LIFECYCLE={life['lifecycle']}\n"
        f"TRIALS_T={lc['trials_t']}\nTRIALS_C={lc['trials_c']}\n"
        f"PRIMARY_SUCCESS_T={pc['succ_t']}\nPRIMARY_SUCCESS_C={pc['succ_c']}\n"
        f"PRIMARY_NOT_OBS_T={pc['not_t']}\nPRIMARY_NOT_OBS_C={pc['not_c']}\n"
        f"DISK_MIN_GIB={disk_min:.2f}\nMATCH_STATUS=FINISHED",
        flush=True,
    )
    return {
        "index": index, "port": port, "label": label,
        "lifecycle": life["lifecycle"], "rinobot": life.get("rinobot"), "helios": life.get("helios"),
        **lc, **pc, "disk_min_gib": disk_min,
        "archive_dir": str(dest) if dest else None, "runner_rc": proc.returncode,
        "match_id": env["PV_NECK_PILOT_MATCH_ID"],
    }


def stopping_met(archive: Path, ledger: Path, acq: List[Dict[str, Any]]) -> bool:
    n_valid = sum(1 for r in acq if r.get("lifecycle") == "VALID")
    lc = load_ledger_counts(ledger)
    # aggregate primary from all valid archives
    obs_t = obs_c = 0
    for r in acq:
        if r.get("lifecycle") != "VALID" or not r.get("archive_dir"):
            continue
        pc = load_primary_counts(Path(r["archive_dir"]), ledger)
        obs_t += pc["obs_t"]
        obs_c += pc["obs_c"]
    return (
        n_valid >= 6
        and lc["trials_t"] >= 60 and lc["trials_c"] >= 60
        and obs_t >= 55 and obs_c >= 55
    )


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    lock_fh = acquire_lock()
    t0 = time.time()
    if sha(AUDITED) != EXPECTED_SERVER:
        print("SERVER_SHA_MISMATCH"); return 3
    if sha(MODEL) != MODEL_SHA:
        print("MODEL_SHA_MISMATCH"); return 4
    if sha(DOC / "PILOT_PROTOCOL.json") != PROTOCOL_SHA:
        print("PROTOCOL_HASH_DRIFT"); return 5
    if sha(DOC / "RANDOMIZATION_PLAN.json") != PLAN_SHA:
        print("PLAN_HASH_DRIFT"); return 6

    # fixtures
    rj = ROOT / "build/vendor/rapidjson/src/rapidjson/include"
    fx = subprocess.run([
        "g++", "-O2", "-std=c++17",
        f"-I{rj}",
        "-o", "/tmp/next_pass_dnn_neck_randomized_pilot_fixtures",
        str(ROOT / "src/debug/next_pass_dnn_neck_randomized_pilot_fixtures_main.cpp"),
        "-pthread",
    ], capture_output=True, text=True)
    if fx.returncode != 0:
        print(fx.stderr)
        print("FIXTURES_COMPILE_FAILED"); return 1
    fr = subprocess.run(["/tmp/next_pass_dnn_neck_randomized_pilot_fixtures"], capture_output=True, text=True)
    print(fr.stdout)
    if "FIXTURES_OK" not in fr.stdout:
        print("FIXTURES_FAILED"); return 1

    alive = subprocess.run(["pgrep", "-a", "rcssserver"], capture_output=True, text=True)
    if alive.stdout.strip():
        print("OTHER_SERVERS"); return 7

    run_id = datetime.now(timezone.utc).strftime("next_pass_dnn_neck_randomized_pilot_%Y%m%d_%H%M%S")
    archive = Path.home() / "Desktop/pv_debug_archives" / run_id
    runtime = Path(f"/tmp/pv_debug/batch_runs/{run_id}")
    archive.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)

    plan = DOC / "RANDOMIZATION_PLAN.json"

    # --- Smoke with exclusive plan/ledger ---
    smoke_plan = archive / "SMOKE_RANDOMIZATION_PLAN.json"
    shutil.copy2(plan, smoke_plan)
    smoke_ledger = archive / "smoke_ledger"
    init_ledger(smoke_ledger, run_id + "_smoke", smoke_plan)
    smoke_rows = []
    for i, port in enumerate(SMOKE_PORTS, 1):
        smoke_rows.append(run_match(
            i, port, runtime / f"smoke_{i}", archive, f"smoke_{i}",
            run_id + "_smoke", smoke_ledger, smoke_plan, 4, t0, half_time=120))
        lc = load_ledger_counts(smoke_ledger)
        pc_sum = {"applied_t": 0, "contam_c": 0, "obs_t": 0, "obs_c": 0}
        for r in smoke_rows:
            if r.get("archive_dir"):
                p = load_primary_counts(Path(r["archive_dir"]), smoke_ledger)
                for k in pc_sum:
                    pc_sum[k] += p[k]
        if (lc["trials_t"] + lc["trials_c"] >= 8
                and lc["trials_t"] >= 1 and lc["trials_c"] >= 1
                and pc_sum["applied_t"] >= 2
                and pc_sum["obs_c"] >= 2
                and pc_sum["contam_c"] == 0):
            break

    # Evaluate smoke
    lc = load_ledger_counts(smoke_ledger)
    applied_t = contam = 0
    obs_t = obs_c = 0
    for r in smoke_rows:
        if r.get("archive_dir"):
            p = load_primary_counts(Path(r["archive_dir"]), smoke_ledger)
            applied_t += p["applied_t"]
            contam += p["contam_c"]
            obs_t += p["obs_t"]
            obs_c += p["obs_c"]
    seq_ok = True
    # verify enrolled arms match plan prefix
    plan_arms = json.loads(plan.read_text())["arms"]
    enrolled_arms = []
    for line in (smoke_ledger / "ledger_events.jsonl").open(errors="replace"):
        if "ENROLLED" not in line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("status") == "ENROLLED":
            enrolled_arms.append(o.get("arm"))
    for i, a in enumerate(enrolled_arms):
        if a != plan_arms[i]:
            seq_ok = False
    smoke_ok = (
        lc["trials_t"] + lc["trials_c"] >= 8
        and lc["trials_t"] >= 1 and lc["trials_c"] >= 1
        and applied_t >= 2
        and obs_c >= 2
        and contam == 0
        and seq_ok
        and all(r.get("lifecycle") == "VALID" for r in smoke_rows if r.get("lifecycle"))
    )
    (DOC / "SMOKE_REPORT.md").write_text(
        f"""# SMOKE_REPORT

trials_T={lc['trials_t']} trials_C={lc['trials_c']}
applied_T={applied_t} obs_C={obs_c} contamination_C={contam}
sequence_ok={seq_ok}
matches={len(smoke_rows)}

`{'SMOKE_OK' if smoke_ok else 'SMOKE_FAILED'}`
"""
    )
    if not smoke_ok:
        print("SMOKE_FAILED")
        (archive / "RUN_SUMMARY.json").write_text(json.dumps({
            "run_id": run_id, "smoke": smoke_rows, "smoke_ok": False,
        }, indent=2) + "\n")
        return 8

    # --- Main acquire: new ledger ---
    main_ledger = archive / "ledger"
    init_ledger(main_ledger, run_id, plan)
    acq: List[Dict[str, Any]] = []
    for i, port in enumerate(ACQ_PORTS, 1):
        if time.time() - t0 > MAX_WALL_S:
            print("MAX_WALL_TIME")
            break
        row = run_match(
            i, port, runtime / f"acq_{i}", archive, f"acq_match_{i}",
            run_id, main_ledger, plan, 10 - i + 1, t0)
        acq.append(row)
        if row.get("contam_c", 0) > 0:
            print("DNN_NECK_RANDOMIZED_PILOT_SAFETY_FAILED contamination")
            break
        if stopping_met(archive, main_ledger, acq):
            print("STOPPING_RULE_MET")
            break

    summary = {
        "run_id": run_id,
        "archive": str(archive),
        "protocol_sha256": PROTOCOL_SHA,
        "plan_sha256": PLAN_SHA,
        "smoke_ok": smoke_ok,
        "smoke": smoke_rows,
        "acquisition": acq,
        "ledger": str(main_ledger),
        "wall_s": time.time() - t0,
    }
    (archive / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    (DOC / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print("ARCHIVE", archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
