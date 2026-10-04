#!/usr/bin/env python3
"""Smoke A/C + up to 3 HELIOS matches for next_pass DNN neck FOV counterfactual probe."""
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
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/next_pass_prediction_dnn_neck_probe_v1"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SERVER = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
MODEL = ROOT / "src/data/deep/pass_prediction_yushan_w_fw.txt"
MODEL_SHA = "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2"
PROTOCOL_SHA = "68951eaf17b568ac2fbaafa784f9efcba14fda585aeaadfc87f5453cd3511697"
SMOKE_PORTS = [49080, 49090]  # A=false, C=true
ACQ_PORTS = [49100, 49120, 49140]
MATCH_TIMEOUT_S = int(os.environ.get("PV_NECK_PROBE_MATCH_TIMEOUT", "1800"))
P90_MATCH_GIB = 0.12
PROBE_TYPE = "next_pass_dnn_neck_mechanism_probe_v1"


def free_gib() -> float:
    return shutil.disk_usage("/").free / (1024**3)


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def port_in_use(port: int) -> bool:
    r = subprocess.run(["ss", "-ltn"], capture_output=True, text=True)
    return f":{port} " in r.stdout


def required_gib(remaining: int) -> float:
    return max(8.0, P90_MATCH_GIB * remaining * 2 * 1.5)


def parse_lifecycle(match_dir: Path) -> Dict[str, Any]:
    pf = match_dir / "referee_preflight.json"
    helios = rinobot = None
    for p in match_dir.rglob("*"):
        m = re.search(r"HELIOS\d*_(\d+)-vs-Rinobot-Team_(\d+)", p.name)
        if m:
            helios, rinobot = int(m.group(1)), int(m.group(2))
            break
    if pf.is_file():
        o = json.loads(pf.read_text())
        valid = bool(o.get("valid_complete_match") or o.get("valid_for_behavioral_analysis"))
        if int(o.get("force_play_on_count") or 0) > 0:
            valid = False
        return {"lifecycle": "VALID" if valid else "INVALID", "helios": helios, "rinobot": rinobot, "preflight": o}
    return {"lifecycle": "INVALID", "helios": helios, "rinobot": rinobot}


def load_probe_events(match_dir: Optional[Path]) -> List[Dict[str, Any]]:
    out = []
    if not match_dir:
        return out
    for f in match_dir.rglob("support_analysis.jsonl"):
        for line in f.open(errors="replace"):
            if PROBE_TYPE not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == PROBE_TYPE:
                out.append(o)
    return out


def live_cycle_score(match_dir: Path) -> Tuple[Optional[int], str, str]:
    """Best-effort cycle/playmode/score from newest rcg if present."""
    rcgs = sorted(match_dir.rglob("*.rcg"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not rcgs:
        return None, "?", "?-?"
    try:
        # read last 200KB
        data = rcgs[0].read_bytes()[-200000:].decode("latin1", "replace")
        cycles = [int(m.group(1)) for m in re.finditer(r"\(show (\d+)", data)]
        modes = re.findall(r"\(playmode (\w+)\)", data)
        score_m = re.findall(r"HELIOS\d*_(\d+)-vs-Rinobot-Team_(\d+)", rcgs[0].name)
        cyc = cycles[-1] if cycles else None
        pm = modes[-1] if modes else "?"
        if score_m:
            sc = f"{score_m[-1][1]}-{score_m[-1][0]}"
        else:
            sc = "?-?"
        return cyc, pm, sc
    except Exception:
        return None, "?", "?-?"


def run_match(
    index: int,
    port: int,
    slot: Path,
    archive_parent: Path,
    probe_on: bool,
    label: str,
    remaining_after: int,
) -> Dict[str, Any]:
    free = free_gib()
    need = required_gib(remaining_after + 1)
    print(
        f"MATCH_INDEX={index}\n"
        f"CURRENT_PORT={port}\n"
        f"MONITOR_COMMAND=rcssmonitor -c --server-host=localhost --server-port={port}\n"
        f"FREE_DISK_GIB={free:.2f}\n"
        f"ESTIMATED_REQUIRED_GIB={need:.2f}\n"
        f"PROTOCOL_SHA256={PROTOCOL_SHA}\n"
        f"MATCH_STATUS=STARTING\n"
        f"PROBE_FLAG={'true' if probe_on else 'false'}\n"
        f"LABEL={label}",
        flush=True,
    )
    if free < need:
        print("INSUFFICIENT_DISK_CAPACITY")
        return {"lifecycle": "INVALID", "reason": "INSUFFICIENT_DISK_CAPACITY", "port": port}
    if port_in_use(port):
        print(f"PORT_IN_USE {port}")
        return {"lifecycle": "INVALID", "reason": "PORT_IN_USE", "port": port}

    slot.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "PV_OPPONENT": "helios2025",
            "PV_SERVER_BIN": str(AUDITED),
            "PV_SERVER_HALF_TIME": "300",
            "PV_SERVER_NR_EXTRA_HALFS": "0",
            "PV_ENABLE_GAME_ANALYSIS_LOG": "true",
            "PV_LOG_NEXT_PASS_DNN_NECK_MECHANISM": "true" if probe_on else "false",
            "PV_LOG_NEXT_PASS_PREDICTION_DNN_SHADOW": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT": "false",
            "PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION": "false",
            "PV_V222_POSSESSION_RANDOMIZED_TRIAL": "false",
        }
    )
    cmd = [
        "bash",
        str(ROOT / "script/run_real_match_isolated.sh"),
        str(MATCH_TIMEOUT_S),
        str(port),
        str(slot),
        str(index),
    ]
    disk_min = free
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
    while proc.poll() is None:
        free = free_gib()
        disk_min = min(disk_min, free)
        cands = sorted([c for c in slot.glob(f"match_{index}_*") if c.is_dir()])
        md = cands[-1] if cands else None
        cyc, pm, sc = (None, "?", "?-?")
        pev = 0
        if md:
            cyc, pm, sc = live_cycle_score(md)
            pev = len(load_probe_events(md))
        print(
            f"MATCH_INDEX={index}\n"
            f"CURRENT_PORT={port}\n"
            f"MATCH_CYCLE={cyc if cyc is not None else '?'}\n"
            f"PLAYMODE={pm}\n"
            f"SCORE={sc}\n"
            f"PROBE_EVENTS={pev}\n"
            f"FREE_DISK_GIB={free:.2f}",
            flush=True,
        )
        time.sleep(20)

    cands = sorted([c for c in slot.glob(f"match_{index}_*") if c.is_dir()])
    match_dir = cands[-1] if cands else None
    life = parse_lifecycle(match_dir) if match_dir else {"lifecycle": "INVALID", "helios": None, "rinobot": None}
    events = load_probe_events(match_dir)
    dest = None
    if match_dir:
        dest = archive_parent / f"{'valid' if life['lifecycle']=='VALID' else 'invalid'}_{label}"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(match_dir, dest, dirs_exist_ok=True)

    print(
        f"MATCH_INDEX={index}\n"
        f"CURRENT_PORT={port}\n"
        f"FINAL_SCORE={life.get('rinobot')}-{life.get('helios')}\n"
        f"LIFECYCLE={life['lifecycle']}\n"
        f"PROBE_EVENTS={len(events)}\n"
        f"DISK_MIN_GIB={disk_min:.2f}\n"
        f"MATCH_STATUS=FINISHED",
        flush=True,
    )
    return {
        "index": index,
        "port": port,
        "label": label,
        "probe_on": probe_on,
        "lifecycle": life["lifecycle"],
        "rinobot": life.get("rinobot"),
        "helios": life.get("helios"),
        "probe_events": len(events),
        "disk_min_gib": disk_min,
        "match_dir": str(match_dir) if match_dir else None,
        "archive_dir": str(dest) if dest else None,
        "runner_rc": proc.returncode,
    }


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    if sha(AUDITED) != EXPECTED_SERVER:
        print("SERVER_SHA_MISMATCH")
        return 3
    if sha(MODEL) != MODEL_SHA:
        print("MODEL_SHA_MISMATCH")
        return 4
    # fixtures
    fx = subprocess.run(
        ["g++", "-O2", "-o", "/tmp/next_pass_dnn_neck_probe_fixtures",
         str(ROOT / "src/debug/next_pass_dnn_neck_probe_fixtures_main.cpp")],
        capture_output=True, text=True,
    )
    if fx.returncode != 0:
        print(fx.stderr)
        print("FIXTURES_COMPILE_FAILED")
        return 1
    fr = subprocess.run(["/tmp/next_pass_dnn_neck_probe_fixtures"], capture_output=True, text=True)
    print(fr.stdout)
    if "FIXTURES_OK" not in fr.stdout:
        print("FIXTURES_FAILED")
        return 1

    alive = subprocess.run(["pgrep", "-a", "rcssserver"], capture_output=True, text=True)
    if alive.stdout.strip():
        print("OTHER_SERVERS_PRESENT")
        print(alive.stdout)
        return 5

    run_id = datetime.now(timezone.utc).strftime("next_pass_dnn_neck_probe_%Y%m%d_%H%M%S")
    archive = Path.home() / "Desktop/pv_debug_archives" / run_id
    runtime = Path(f"/tmp/pv_debug/batch_runs/{run_id}")
    archive.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)

    smoke_rows = []
    # Smoke A
    smoke_rows.append(
        run_match(1, SMOKE_PORTS[0], runtime / "smoke_A", archive, False, "smoke_A", remaining_after=4)
    )
    # Smoke C
    smoke_rows.append(
        run_match(2, SMOKE_PORTS[1], runtime / "smoke_C", archive, True, "smoke_C", remaining_after=3)
    )

    a_ev = smoke_rows[0]["probe_events"]
    c_ev = smoke_rows[1]["probe_events"]
    smoke_ok = (
        smoke_rows[0]["lifecycle"] == "VALID"
        and smoke_rows[1]["lifecycle"] == "VALID"
        and a_ev == 0
        and c_ev > 0
    )
    (DOC / "SMOKE_REPORT.md").write_text(
        f"""# SMOKE_REPORT

## A (flag false)
- lifecycle: {smoke_rows[0]['lifecycle']}
- port: {smoke_rows[0]['port']}
- probe_events: {a_ev} (must be 0)

## C (flag true, logger only)
- lifecycle: {smoke_rows[1]['lifecycle']}
- port: {smoke_rows[1]['port']}
- probe_events: {c_ev} (must be >0)

## Result
`{'SMOKE_OK' if smoke_ok else 'SMOKE_FAILED'}`
"""
    )
    if not smoke_ok:
        print("SMOKE_FAILED")
        (archive / "SMOKE_SUMMARY.json").write_text(json.dumps(smoke_rows, indent=2) + "\n")
        return 6

    acq_rows = []
    for i, port in enumerate(ACQ_PORTS, start=1):
        rem = 3 - i
        acq_rows.append(
            run_match(i, port, runtime / f"acq_{i}", archive, True, f"acq_match_{i}", remaining_after=rem)
        )

    summary = {
        "run_id": run_id,
        "archive": str(archive),
        "protocol_sha256": PROTOCOL_SHA,
        "smoke": smoke_rows,
        "acquisition": acq_rows,
        "smoke_ok": smoke_ok,
    }
    (archive / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    (DOC / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print("ARCHIVE", archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
