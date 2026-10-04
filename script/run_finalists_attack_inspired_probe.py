#!/usr/bin/env python3
"""Smoke A/B + 3–5 HELIOS matches for FinalistsAttackInspiredProbe (log-only)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
from finalists_attack_inspired_probe_lib import (  # noqa: E402
    EVT,
    classify_bottleneck,
    find_offline_central_feasible,
    load_probe_events,
    parity_check_event,
)

DOC = ROOT / "docs/game_analysis/finalists_attack_inspired_probe_v1"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SERVER = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
PROTOCOL_SHA = "2f26fc6bb3820d8e2ce2514fb8c884da46de880bac7eed47b13357ec1831b15b"
SMOKE_PORTS = [49460, 49480]
ACQ_PORTS = [49500, 49520, 49540, 49560, 49580]
MATCH_TIMEOUT_S = int(os.environ.get("PV_FAIP_MATCH_TIMEOUT", "1800"))
P90 = 0.12


def free_gib() -> float:
    return shutil.disk_usage("/").free / (1024**3)


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def required(remaining: int) -> float:
    return max(8.0, P90 * remaining * 2 * 1.5)


def port_in_use(port: int) -> bool:
    r = subprocess.run(["ss", "-ltn"], capture_output=True, text=True)
    return f":{port} " in r.stdout


def parse_lifecycle(md: Path) -> Dict[str, Any]:
    pf = md / "referee_preflight.json"
    helios = rinobot = None
    for p in md.rglob("*"):
        m = re.search(r"HELIOS\d*_(\d+)-vs-Rinobot-Team_(\d+)", p.name)
        if m:
            helios, rinobot = int(m.group(1)), int(m.group(2))
            break
        m2 = re.search(r"Rinobot-Team_(\d+)-vs-HELIOS\d*_(\d+)", p.name)
        if m2:
            rinobot, helios = int(m2.group(1)), int(m2.group(2))
            break
    if pf.is_file():
        o = json.loads(pf.read_text())
        valid = bool(o.get("valid_complete_match") or o.get("valid_for_behavioral_analysis"))
        if int(o.get("force_play_on_count") or 0) > 0:
            valid = False
        return {"lifecycle": "VALID" if valid else "INVALID", "helios": helios, "rinobot": rinobot}
    return {"lifecycle": "INVALID", "helios": helios, "rinobot": rinobot}


def disk_cleanup_if_needed(need: float) -> None:
    free = free_gib()
    if free >= need:
        return
    removed = []
    safe = [
        "/tmp/pv_parallel_opponent",
        "/tmp/pv_parallel_runtime",
        "/tmp/pv_parallel_logs",
        "/tmp/pv_debug/batch_runs",
    ]
    for p in safe:
        if Path(p).exists():
            try:
                shutil.rmtree(p)
                removed.append(p)
            except Exception:
                pass
    # prune inactive /tmp/pv_parallel_debug children except canonical keeps
    pd = Path("/tmp/pv_parallel_debug")
    if pd.exists():
        for child in list(pd.iterdir()):
            if child.name.startswith("match_") and "port_48000" in child.name:
                continue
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
        "kept_archives": str(Path.home() / "Desktop/pv_debug_archives"),
    }
    (DOC / "DISK_CLEANUP_AUDIT.json").write_text(json.dumps(audit, indent=2) + "\n")


def summarize_events(ev: List[Dict[str, Any]]) -> Dict[str, Any]:
    shapes = Counter((e.get("defense") or {}).get("shape_class", "UNCLASSIFIED") for e in ev)
    p9 = sum(1 for e in ev if int(e.get("carrier") or 0) == 9)
    return {"n_events": len(ev), "p9_events": p9, "shape_counts": dict(shapes)}


def run_match(
    index: int,
    port: int,
    slot: Path,
    archive: Path,
    label: str,
    log_probe: bool,
    remaining: int,
    half_time: int = 300,
) -> Dict[str, Any]:
    need = required(remaining + 1)
    disk_cleanup_if_needed(need)
    free = free_gib()
    print(
        f"MATCH_INDEX={index}\nCURRENT_PORT={port}\n"
        f"MONITOR_COMMAND=rcssmonitor -c --server-host=localhost --server-port={port}\n"
        f"FREE_DISK_GIB={free:.2f}\nREQUIRED_DISK_GIB={need:.2f}\n"
        f"PROTOCOL_SHA256={PROTOCOL_SHA}\nMATCH_STATUS=STARTING\nLABEL={label}\n"
        f"LOG_PROBE={log_probe}",
        flush=True,
    )
    if free < need:
        print("INSUFFICIENT_DISK_CAPACITY")
        return {"lifecycle": "INVALID", "reason": "INSUFFICIENT_DISK", "port": port, "label": label}
    if port_in_use(port):
        return {"lifecycle": "INVALID", "reason": "PORT_IN_USE", "port": port, "label": label}

    slot.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "PV_OPPONENT": "helios2025",
            "PV_SERVER_BIN": str(AUDITED),
            "PV_SERVER_HALF_TIME": str(half_time),
            "PV_SERVER_NR_EXTRA_HALFS": "0",
            "PV_ENABLE_GAME_ANALYSIS_LOG": "true",
            "PV_LOG_FINALISTS_ATTACK_INSPIRED_PROBE": "true" if log_probe else "false",
            "PV_USE_PREDICTION_DNN": "false",
            "PV_USE_NEXT_PASS_DNN_NECK_ACTUATION_SANITY": "false",
            "PV_LOG_NEXT_PASS_DNN_NECK_ACTUATION": "false",
            "PV_USE_NEXT_PASS_DNN_NECK_RANDOMIZED_PILOT": "false",
            "PV_LOG_NEXT_PASS_DNN_NECK_RANDOMIZED_PILOT": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT": "false",
            "PV_LOG_C3_HYBRID_SHADOW": "false",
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
        ev = load_probe_events(md) if md else []
        s = summarize_events(ev)
        print(
            f"MATCH_INDEX={index}\nCURRENT_PORT={port}\nCYCLE=?\nPLAYMODE=?\nSCORE=?-?\n"
            f"PROBE_EVENTS={s['n_events']}\nP9_EVENTS={s['p9_events']}\n"
            f"SHAPE_COUNTS={s['shape_counts']}\nFREE_DISK_GIB={free:.2f}",
            flush=True,
        )
        time.sleep(20)

    cands = sorted([c for c in slot.glob(f"match_{index}_*") if c.is_dir()])
    md = cands[-1] if cands else None
    life = parse_lifecycle(md) if md else {"lifecycle": "INVALID", "helios": None, "rinobot": None}
    ev = load_probe_events(md) if md else []
    s = summarize_events(ev)
    dest = None
    if md:
        dest = archive / f"{'valid' if life['lifecycle']=='VALID' else 'invalid'}_{label}"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(md, dest)
    print(
        f"MATCH_INDEX={index}\nCURRENT_PORT={port}\n"
        f"FINAL_SCORE={life.get('rinobot')}-{life.get('helios')}\n"
        f"LIFECYCLE={life['lifecycle']}\nPROBE_EVENTS={s['n_events']}\n"
        f"P9_EVENTS={s['p9_events']}\nSHAPE_COUNTS={s['shape_counts']}\n"
        f"DISK_MIN_GIB={disk_min:.2f}\nMATCH_STATUS=FINISHED",
        flush=True,
    )
    return {
        "index": index,
        "port": port,
        "label": label,
        "log_probe": log_probe,
        "lifecycle": life["lifecycle"],
        "rinobot": life.get("rinobot"),
        "helios": life.get("helios"),
        **s,
        "disk_min_gib": disk_min,
        "archive_dir": str(dest) if dest else None,
        "runner_rc": proc.returncode,
    }


def stopping_ok(acq: List[Dict[str, Any]], archive: Path) -> bool:
    valid = [r for r in acq if r.get("lifecycle") == "VALID"]
    if len(valid) < 3:
        return False
    all_ev = []
    for r in valid:
        d = Path(r["archive_dir"]) if r.get("archive_dir") else None
        if d and d.is_dir():
            all_ev.extend(load_probe_events(d))
    # classifiable = has shape not needing NOT_OBSERVABLE later; use advanced events count
    p9 = sum(1 for e in all_ev if int(e.get("carrier") or 0) == 9)
    shapes = Counter((e.get("defense") or {}).get("shape_class") for e in all_ev)
    n_shape_ge30 = sum(1 for k, v in shapes.items() if k and k != "UNCLASSIFIED" and v >= 30)
    return len(all_ev) >= 500 and p9 >= 60 and n_shape_ge30 >= 2


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    (DOC / "figures").mkdir(parents=True, exist_ok=True)

    # Fixtures
    fx = subprocess.run(
        [sys.executable, str(ROOT / "script/test_finalists_attack_inspired_probe_fixtures.py")],
        capture_output=True,
        text=True,
    )
    print(fx.stdout)
    if fx.returncode != 0 or "FIXTURES_OK" not in fx.stdout:
        print(fx.stderr)
        print("FIXTURES_FAILED")
        return 1

    if sha(AUDITED) != EXPECTED_SERVER:
        print("SERVER_SHA_MISMATCH")
        return 3
    proto = DOC / "PROBE_PROTOCOL.json"
    if sha(proto) != PROTOCOL_SHA:
        print("PROTOCOL_HASH_DRIFT", sha(proto), PROTOCOL_SHA)
        return 5
    for name, expected in json.loads((DOC / "HASHES.json").read_text())["frozen"].items():
        got = sha(DOC / name)
        if got != expected:
            print("FROZEN_HASH_DRIFT", name, got, expected)
            return 5

    alive = subprocess.run(["pgrep", "-a", "rcssserver"], capture_output=True, text=True)
    if alive.stdout.strip():
        print("OTHER_SERVERS")
        return 6

    disk0 = free_gib()
    run_id = datetime.now(timezone.utc).strftime("finalists_attack_inspired_probe_%Y%m%d_%H%M%S")
    archive = Path.home() / "Desktop/pv_debug_archives" / run_id
    runtime = Path(f"/tmp/pv_debug/batch_runs/{run_id}")
    archive.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)

    smoke = []
    # A: flag false
    smoke.append(
        run_match(1, SMOKE_PORTS[0], runtime / "smoke_A", archive, "smoke_A", False, 6, half_time=120)
    )
    # B: flag true
    smoke.append(
        run_match(2, SMOKE_PORTS[1], runtime / "smoke_B", archive, "smoke_B", True, 5, half_time=120)
    )
    a, b = smoke
    smoke_ok = (
        a.get("lifecycle") == "VALID"
        and a.get("n_events", -1) == 0
        and b.get("lifecycle") == "VALID"
        and b.get("n_events", 0) > 0
    )
    (DOC / "SMOKE_REPORT.md").write_text(
        f"""# SMOKE_REPORT

## A flag false
lifecycle={a.get('lifecycle')} events={a.get('n_events')}

## B flag true
lifecycle={b.get('lifecycle')} events={b.get('n_events')} p9={b.get('p9_events')} shapes={b.get('shape_counts')}

## Result
`{'SMOKE_OK' if smoke_ok else 'SMOKE_FAILED'}`
"""
    )
    if not smoke_ok:
        print("SMOKE_FAILED")
        (archive / "RUN_SUMMARY.json").write_text(json.dumps({"smoke": smoke}, indent=2) + "\n")
        return 8

    acq: List[Dict[str, Any]] = []
    for i, port in enumerate(ACQ_PORTS, 1):
        acq.append(
            run_match(i, port, runtime / f"acq_{i}", archive, f"acq_match_{i}", True, 6 - i)
        )
        if stopping_ok(acq, archive) and len([r for r in acq if r.get("lifecycle") == "VALID"]) >= 3:
            print("STOPPING_RULE_MET", flush=True)
            break

    summary = {
        "run_id": run_id,
        "archive": str(archive),
        "protocol_sha256": PROTOCOL_SHA,
        "disk_initial_gib": disk0,
        "disk_final_gib": free_gib(),
        "smoke": smoke,
        "acquisition": acq,
        "smoke_ok": smoke_ok,
        "stopping_ok": stopping_ok(acq, archive),
    }
    (archive / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    (DOC / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print("ARCHIVE", archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
