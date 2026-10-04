#!/usr/bin/env python3
"""Smoke A/B/C + 3 HELIOS matches for next_pass DNN neck actuation sanity."""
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
DOC = ROOT / "docs/game_analysis/next_pass_dnn_neck_actuation_v1"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SERVER = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
MODEL = ROOT / "src/data/deep/pass_prediction_yushan_w_fw.txt"
MODEL_SHA = "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2"
PROTOCOL_SHA = "58007086b488c25acbf2ca0c711a9839c5b9f1e760376edb562d42dfeb428e1d"
SMOKE_PORTS = [49160, 49170, 49180]  # A, B, C
ACQ_PORTS = [49200, 49220, 49240]
MATCH_TIMEOUT_S = int(os.environ.get("PV_ACT_MATCH_TIMEOUT", "1800"))
P90 = 0.12
EVT = "next_pass_dnn_neck_actuation_v1"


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
    if pf.is_file():
        o = json.loads(pf.read_text())
        valid = bool(o.get("valid_complete_match") or o.get("valid_for_behavioral_analysis"))
        if int(o.get("force_play_on_count") or 0) > 0:
            valid = False
        return {"lifecycle": "VALID" if valid else "INVALID", "helios": helios, "rinobot": rinobot}
    return {"lifecycle": "INVALID", "helios": helios, "rinobot": rinobot}


def load_events(md: Optional[Path]) -> List[Dict[str, Any]]:
    out = []
    if not md:
        return out
    for f in md.rglob("support_analysis.jsonl"):
        for line in f.open(errors="replace"):
            if EVT not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == EVT:
                out.append(o)
    return out


def count_flags(ev: List[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "eligible": sum(1 for e in ev if e.get("eligible")),
        "offered": sum(1 for e in ev if e.get("offered")),
        "selected": sum(1 for e in ev if e.get("selected")),
        "applied": sum(1 for e in ev if e.get("applied")),
        "blocked": sum(1 for e in ev if e.get("blocked")),
    }


def disk_cleanup_if_needed(need: float) -> None:
    free = free_gib()
    if free >= need:
        return
    # safe removals previously audited
    safe = [
        "/tmp/pv_parallel_opponent",
        "/tmp/pv_parallel_runtime",
        "/tmp/pv_parallel_logs",
        "/tmp/pv_debug",
    ]
    removed = []
    for p in safe:
        if Path(p).exists():
            try:
                shutil.rmtree(p)
                removed.append(p)
            except Exception:
                pass
    pd = Path("/tmp/pv_parallel_debug")
    if pd.exists():
        for child in list(pd.iterdir()):
            if child.name == "match_1_port_48000":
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
        "kept": ["/tmp/pv_parallel_debug/match_1_port_48000"],
    }
    (DOC / "DISK_CLEANUP_AUDIT.json").write_text(json.dumps(audit, indent=2) + "\n")


def run_match(index: int, port: int, slot: Path, archive: Path, label: str,
              actuation: bool, log: bool, remaining: int, max_applied: Optional[int] = None) -> Dict[str, Any]:
    need = required(remaining + 1)
    disk_cleanup_if_needed(need)
    free = free_gib()
    print(
        f"MATCH_INDEX={index}\nCURRENT_PORT={port}\n"
        f"MONITOR_COMMAND=rcssmonitor -c --server-host=localhost --server-port={port}\n"
        f"FREE_DISK_GIB={free:.2f}\nREQUIRED_DISK_GIB={need:.2f}\n"
        f"PROTOCOL_SHA256={PROTOCOL_SHA}\nOFFERED=0\nSELECTED=0\nAPPLIED=0\n"
        f"MATCH_STATUS=STARTING\nLABEL={label}\nACTUATION={actuation}\nLOG={log}",
        flush=True,
    )
    if free < need:
        print("INSUFFICIENT_DISK_CAPACITY")
        return {"lifecycle": "INVALID", "reason": "INSUFFICIENT_DISK", "port": port, "label": label}
    if port_in_use(port):
        return {"lifecycle": "INVALID", "reason": "PORT_IN_USE", "port": port, "label": label}

    slot.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "PV_OPPONENT": "helios2025",
        "PV_SERVER_BIN": str(AUDITED),
        "PV_SERVER_HALF_TIME": "300",
        "PV_SERVER_NR_EXTRA_HALFS": "0",
        "PV_ENABLE_GAME_ANALYSIS_LOG": "true",
        "PV_USE_NEXT_PASS_DNN_NECK_ACTUATION_SANITY": "true" if actuation else "false",
        "PV_LOG_NEXT_PASS_DNN_NECK_ACTUATION": "true" if log else "false",
        "PV_LOG_NEXT_PASS_PREDICTION_DNN_SHADOW": "false",
        "PV_LOG_NEXT_PASS_DNN_NECK_MECHANISM": "false",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0": "false",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21": "false",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212": "false",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT": "false",
    })
    counter = Path(os.environ.get("PV_NECK_ACTUATION_APPLIED_COUNTER",
                                  "/tmp/pv_neck_actuation_applied.count"))
    env["PV_NECK_ACTUATION_APPLIED_COUNTER"] = str(counter)
    if max_applied is not None:
        env["PV_NECK_ACTUATION_MAX_APPLIED"] = str(max_applied)
        counter.write_text("0\n")
    elif counter.exists():
        # Acquisition: no cap — reset so stale smoke counts do not block.
        counter.write_text("0\n")

    cmd = ["bash", str(ROOT / "script/run_real_match_isolated.sh"),
           str(MATCH_TIMEOUT_S), str(port), str(slot), str(index)]
    disk_min = free
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
    while proc.poll() is None:
        free = free_gib()
        disk_min = min(disk_min, free)
        cands = sorted([c for c in slot.glob(f"match_{index}_*") if c.is_dir()])
        md = cands[-1] if cands else None
        ev = load_events(md) if md else []
        c = count_flags(ev)
        print(
            f"MATCH_INDEX={index}\nCURRENT_PORT={port}\nCYCLE=?\nPLAYMODE=?\nSCORE=?-?\n"
            f"ELIGIBLE={c['eligible']}\nOFFERED={c['offered']}\nSELECTED={c['selected']}\n"
            f"APPLIED={c['applied']}\nBLOCKED={c['blocked']}\nFREE_DISK_GIB={free:.2f}",
            flush=True,
        )
        time.sleep(20)

    cands = sorted([c for c in slot.glob(f"match_{index}_*") if c.is_dir()])
    md = cands[-1] if cands else None
    life = parse_lifecycle(md) if md else {"lifecycle": "INVALID", "helios": None, "rinobot": None}
    ev = load_events(md)
    c = count_flags(ev)
    dest = None
    if md:
        dest = archive / f"{'valid' if life['lifecycle']=='VALID' else 'invalid'}_{label}"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(md, dest)
    print(
        f"MATCH_INDEX={index}\nCURRENT_PORT={port}\n"
        f"FINAL_SCORE={life.get('rinobot')}-{life.get('helios')}\n"
        f"LIFECYCLE={life['lifecycle']}\nELIGIBLE={c['eligible']}\nOFFERED={c['offered']}\n"
        f"SELECTED={c['selected']}\nAPPLIED={c['applied']}\nDISK_MIN_GIB={disk_min:.2f}\n"
        f"MATCH_STATUS=FINISHED",
        flush=True,
    )
    return {
        "index": index, "port": port, "label": label, "actuation": actuation, "log": log,
        "lifecycle": life["lifecycle"], "rinobot": life.get("rinobot"), "helios": life.get("helios"),
        **c, "n_events": len(ev), "disk_min_gib": disk_min,
        "archive_dir": str(dest) if dest else None, "runner_rc": proc.returncode,
    }


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    if sha(AUDITED) != EXPECTED_SERVER:
        print("SERVER_SHA_MISMATCH"); return 3
    if sha(MODEL) != MODEL_SHA:
        print("MODEL_SHA_MISMATCH"); return 4
    proto = DOC / "ACTUATION_PROTOCOL.json"
    if sha(proto) != PROTOCOL_SHA:
        print("PROTOCOL_HASH_DRIFT"); return 5

    fx = subprocess.run(["g++", "-O2", "-o", "/tmp/next_pass_dnn_neck_actuation_fixtures",
                         str(ROOT / "src/debug/next_pass_dnn_neck_actuation_fixtures_main.cpp")])
    if fx.returncode != 0:
        print("FIXTURES_COMPILE_FAILED"); return 1
    fr = subprocess.run(["/tmp/next_pass_dnn_neck_actuation_fixtures"], capture_output=True, text=True)
    print(fr.stdout)
    if "FIXTURES_OK" not in fr.stdout:
        print("FIXTURES_FAILED"); return 1

    alive = subprocess.run(["pgrep", "-a", "rcssserver"], capture_output=True, text=True)
    if alive.stdout.strip():
        print("OTHER_SERVERS"); return 6

    run_id = datetime.now(timezone.utc).strftime("next_pass_dnn_neck_actuation_%Y%m%d_%H%M%S")
    archive = Path.home() / "Desktop/pv_debug_archives" / run_id
    runtime = Path(f"/tmp/pv_debug/batch_runs/{run_id}")
    archive.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)

    smoke = []
    skip_all_smoke = os.environ.get("PV_ACT_SKIP_SMOKE", "") in ("1", "true", "TRUE")
    skip_ab = skip_all_smoke or os.environ.get("PV_ACT_SKIP_SMOKE_AB", "") in ("1", "true", "TRUE")
    if skip_ab:
        # Reuse previously validated A/B from same-protocol prior archive.
        prior = Path(os.environ.get(
            "PV_ACT_PRIOR_ARCHIVE",
            str(Path.home() / "Desktop/pv_debug_archives/next_pass_dnn_neck_actuation_20261004_041903"),
        ))
        for label, port, actuation, log in (
            ("smoke_A", SMOKE_PORTS[0], False, False),
            ("smoke_B", SMOKE_PORTS[1], False, True),
        ):
            src = prior / f"valid_{label}"
            if not src.is_dir():
                print(f"SKIP_AB_MISSING_{label}"); return 9
            dest = archive / f"valid_{label}"
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(src, dest)
            ev = load_events(dest)
            smoke.append({
                "index": len(smoke) + 1, "port": port, "label": label,
                "actuation": actuation, "log": log, "lifecycle": "VALID",
                "rinobot": None, "helios": None, **count_flags(ev),
                "n_events": len(ev), "disk_min_gib": free_gib(),
                "archive_dir": str(dest), "runner_rc": 0, "reused": True,
            })
            print(f"REUSED_{label} events={len(ev)}", flush=True)
    else:
        # A: both false
        smoke.append(run_match(1, SMOKE_PORTS[0], runtime/"smoke_A", archive, "smoke_A", False, False, 5))
        # B: log only
        smoke.append(run_match(2, SMOKE_PORTS[1], runtime/"smoke_B", archive, "smoke_B", False, True, 4))
    if skip_all_smoke:
        # Reuse prior smoke_C that already passed global applied<=5.
        prior = Path(os.environ.get(
            "PV_ACT_PRIOR_ARCHIVE",
            str(Path.home() / "Desktop/pv_debug_archives/next_pass_dnn_neck_actuation_20261004_045426"),
        ))
        src = prior / "valid_smoke_C"
        if not src.is_dir():
            print("SKIP_SMOKE_MISSING_C"); return 9
        dest = archive / "valid_smoke_C"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        ev = load_events(dest)
        smoke.append({
            "index": 3, "port": SMOKE_PORTS[2], "label": "smoke_C",
            "actuation": True, "log": True, "lifecycle": "VALID",
            "rinobot": None, "helios": None, **count_flags(ev),
            "n_events": len(ev), "disk_min_gib": free_gib(),
            "archive_dir": str(dest), "runner_rc": 0, "reused": True,
        })
        print(f"REUSED_smoke_C events={len(ev)} applied={count_flags(ev)['applied']}", flush=True)
    else:
        # C: actuation + log, max 5 applied (team-global shared counter)
        smoke.append(run_match(3, SMOKE_PORTS[2], runtime/"smoke_C", archive, "smoke_C", True, True, 3, max_applied=5))

    a, b, c = smoke
    smoke_ok = (
        a["lifecycle"] == "VALID" and a["n_events"] == 0 and a["applied"] == 0
        and b["lifecycle"] == "VALID" and b["n_events"] > 0 and b["applied"] == 0 and b["offered"] == 0
        and c["lifecycle"] == "VALID" and c["n_events"] > 0
        and c["applied"] <= 5
    )
    # mechanical: body unchanged on all logged events
    body_ok = True
    for label in ("smoke_B", "smoke_C"):
        ad = archive / f"valid_{label}"
        if ad.exists():
            for e in load_events(ad):
                if e.get("body_unchanged") is False:
                    body_ok = False
    if not body_ok:
        (DOC / "SMOKE_REPORT.md").write_text("# SMOKE_REPORT\n\n`DNN_NECK_ACTUATION_MECHANICAL_FAILED` body mutation\n")
        print("DNN_NECK_ACTUATION_MECHANICAL_FAILED")
        return 7

    (DOC / "SMOKE_REPORT.md").write_text(
        f"""# SMOKE_REPORT

## A flags false
lifecycle={a['lifecycle']} events={a['n_events']} applied={a['applied']}

## B log only
lifecycle={b['lifecycle']} events={b['n_events']} offered={b['offered']} applied={b['applied']}

## C actuation sanity (max_applied=5)
lifecycle={c['lifecycle']} events={c['n_events']} offered={c['offered']} selected={c['selected']} applied={c['applied']}

## Result
`{'SMOKE_OK' if smoke_ok else 'SMOKE_FAILED'}`
"""
    )
    if not smoke_ok:
        print("SMOKE_FAILED")
        (archive / "RUN_SUMMARY.json").write_text(json.dumps({"smoke": smoke}, indent=2) + "\n")
        return 8

    acq = []
    for i, port in enumerate(ACQ_PORTS, 1):
        acq.append(run_match(i, port, runtime/f"acq_{i}", archive, f"acq_match_{i}", True, True, 3 - i))

    summary = {"run_id": run_id, "archive": str(archive), "protocol_sha256": PROTOCOL_SHA,
               "smoke": smoke, "acquisition": acq, "smoke_ok": smoke_ok}
    (archive / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    (DOC / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print("ARCHIVE", archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
