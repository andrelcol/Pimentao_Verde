#!/usr/bin/env python3
"""K0 V2.1.2 mechanical actuation sanity runner (treatment vs HELIOS).

Uses frozen ACTUATION_PROTOCOL.json — does not modify it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_actuation"
PROTO_SHA = "25d9f5deb591571e1b7495cac3fd4e699f91f703162a8e599dcc393ff36f5baa"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SERVER = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
TMP_BATCH = Path("/tmp/pv_debug/batch_runs")
PORTS = [47000, 47020, 47040]
EST_MATCH_GIB = 0.55
RESERVE_GIB = 3.0


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def free_gib(path: Path = Path("/")) -> float:
    return shutil.disk_usage(str(path)).free / (1024**3)


def verify_protocol() -> None:
    got = hashlib.sha256((DOC / "ACTUATION_PROTOCOL.json").read_bytes()).hexdigest()
    assert got == PROTO_SHA, f"PROTOCOL_MUTATED {got}"


def server_pin() -> Dict[str, Any]:
    h = hashlib.sha256(AUDITED.read_bytes()).hexdigest()
    ok = h == EXPECTED_SERVER
    out = {
        "server_path": str(AUDITED),
        "expected_sha256": EXPECTED_SERVER,
        "observed_sha256": h,
        "pin_ok": ok,
    }
    (DOC / "SERVER_RUNTIME_PIN.json").write_text(json.dumps(out, indent=2) + "\n")
    return out


def port_in_use(port: int) -> bool:
    r = subprocess.run(["ss", "-ltn"], capture_output=True, text=True)
    return f":{port} " in r.stdout or f":{port}\n" in r.stdout


def count_applies(match_dir: Path) -> int:
    n = 0
    for f in match_dir.rglob("support_analysis.jsonl"):
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "k0_v212_actuation" and (
                o.get("actuation_status") == "K0_V212_APPLIED"
                or o.get("K0_V212_APPLIED") is True
            ):
                n += 1
    return n


def count_classes(match_dir: Path) -> Dict[str, int]:
    c = {"CONTROLLED_DRIBBLE": 0, "LATERAL_ESCAPE": 0}
    for f in match_dir.rglob("support_analysis.jsonl"):
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "k0_v212_actuation" and o.get("actuation_status") == "K0_V212_APPLIED":
                rc = o.get("v1_relief_class") or ""
                if rc in c:
                    c[rc] += 1
    return c


def parse_score_lifecycle(match_dir: Path) -> Dict[str, Any]:
    # Prefer RCG final score / playmode trail
    rcg = next(match_dir.rglob("*.rcg"), None)
    if rcg is None:
        rcg = next(match_dir.rglob("*.rcg.gz"), None)
    score = {"rinobot": None, "helios": None}
    time_over = False
    force_play_on = False
    starts = 0
    if rcg and rcg.suffix == ".gz":
        import gzip

        text = gzip.open(rcg, "rt", errors="replace").read()
    elif rcg:
        text = rcg.read_text(errors="replace")
    else:
        text = ""
    if text:
        force_play_on = "force_play_on" in text
        starts = len(re.findall(r"\(start\)", text))
        time_over = "time_over" in text
        # last team_score style: ((team_score l N)(team_score r M)) varies; also result lines
        m = re.findall(r"\(team_score\s+([lr])\s+(\d+)\)", text)
        if m:
            # last occurrence per side
            last = {}
            for side, n in m:
                last[side] = int(n)
            # Rinobot is usually right in our archives
            score["rinobot"] = last.get("r", last.get("l"))
            score["helios"] = last.get("l", last.get("r")) if "r" in last and "l" in last else None
            if "r" in last and "l" in last:
                # HELIOS left, Rinobot right for right-side kickoff campaigns
                score["helios"] = last["l"]
                score["rinobot"] = last["r"]
    # fallback from filename HELIOS_X-vs-Rinobot_Y
    if score["rinobot"] is None:
        for p in match_dir.rglob("*"):
            mm = re.search(r"HELIOS\d*_(\d+)-vs-Rinobot-Team_(\d+)", p.name)
            if mm:
                score["helios"] = int(mm.group(1))
                score["rinobot"] = int(mm.group(2))
                break
    lifecycle = "VALID" if (time_over and starts >= 2 and not force_play_on) else "INVALID"
    return {
        "score": score,
        "lifecycle": lifecycle,
        "time_over": time_over,
        "starts": starts,
        "force_play_on": force_play_on,
    }


def find_match_dir(slot: Path, match_i: int) -> Optional[Path]:
    cands = sorted(slot.glob(f"match_{match_i}_*"))
    cands = [c for c in cands if c.is_dir()]
    return cands[-1] if cands else None


def kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        proc.wait(timeout=15)
    except Exception:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass


def disk_guard_ok(runtime: Path) -> bool:
    need = EST_MATCH_GIB + RESERVE_GIB
    return free_gib(runtime) >= need


def main() -> int:
    verify_protocol()
    pin = server_pin()
    if not pin["pin_ok"]:
        print("K0_V2_1_2_SERVER_PIN_FAILED")
        return 2

    # fixtures
    fx = subprocess.run(
        [sys.executable, str(ROOT / "script/test_k0_v212_actuation_fixtures.py")],
        cwd=str(ROOT),
    )
    if fx.returncode != 0:
        print("K0_V2_1_2_ACTUATION_SEMANTICS_FAILED fixtures")
        return 3

    if free_gib() < 8.0:
        print("INSUFFICIENT_DISK_CAPACITY")
        return 4

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    runtime = TMP_BATCH / f"k0_v212_actuation_sanity_{ts}"
    persist = Path.home() / "Desktop/pv_debug_archives" / f"k0_v212_actuation_sanity_{ts}"
    runtime.mkdir(parents=True, exist_ok=True)
    persist.mkdir(parents=True, exist_ok=True)

    proto = json.loads((DOC / "ACTUATION_PROTOCOL.json").read_text())
    stop = proto["stopping_rule"]

    env_base = os.environ.copy()
    env_base.update(
        {
            "PV_OPPONENT": "helios2025",
            "PV_TRAINER_SCENARIO": "safe_kickoff",
            "PV_SAFE_KICKOFF": "1",
            "PV_SAFE_KICKOFF_REFEREE_PROBE": "1",
            "PV_FAIL_ON_INVALID_REFEREE": "1",
            "PV_ENABLE_GAME_ANALYSIS_LOG": "true",
            "PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION": "true",
            "PV_LOG_C3_HYBRID_SHADOW": "true",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21": "false",
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212": "true",
            "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_ACTUATION": "true",
            "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_SHADOW": "true",
            "PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE": "false",
            "PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE": "false",
            "PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE": "false",
            "PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET": "false",
            "PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH": "false",
            "PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET": "false",
            "PV_V222_POSSESSION_RANDOMIZED_TRIAL": "false",
            "PV_SERVER_HALF_TIME": "300",
            "PV_SERVER_NR_EXTRA_HALFS": "0",
            "PV_SERVER_PENALTY_SHOOT_OUTS": "false",
            "PV_DEBUG_ARCHIVE_ROOT": str(Path.home() / "Desktop/pv_debug_archives"),
            "PATH": f"{AUDITED.parent}:{env_base.get('PATH','')}",
        }
    )

    results = []
    total_applied = 0
    total_cd = 0
    total_le = 0
    min_free = free_gib()
    disk_trace = [{"phase": "start", "free_gib": min_free, "ts": now_iso()}]

    for i, port in enumerate(PORTS, start=1):
        verify_protocol()
        if i > stop["max_complete_matches"]:
            break
        if total_applied >= stop["min_observable_applies"] and len(
            [r for r in results if r.get("lifecycle") == "VALID"]
        ) >= stop["min_valid_matches"] and total_cd >= stop["min_CONTROLLED_DRIBBLE"] and total_le >= stop[
            "min_LATERAL_ESCAPE"
        ]:
            print("STOPPING_RULE_MET before next match", flush=True)
            break

        if not disk_guard_ok(runtime):
            print("DISK_GUARD_FAILED before match", free_gib(), flush=True)
            break
        if port_in_use(port):
            print(f"PORT_BUSY {port}", flush=True)
            return 5

        slot = runtime / f"match_slot_{i}"
        if slot.exists():
            shutil.rmtree(slot)
        slot.mkdir(parents=True)
        e = env_base.copy()
        e["PV_ARCHIVE_DIR"] = str(slot)
        e["PV_PORT_BASE"] = str(port)

        print("=" * 60, flush=True)
        print(f"[MATCH {i}/3] port={port} pid=pending free_gib={free_gib():.2f}", flush=True)
        print(f"rcssmonitor -c --server-host=localhost --server-port={port}", flush=True)
        print("=" * 60, flush=True)

        log_path = slot / "runner.log"
        proc = subprocess.Popen(
            [
                "bash",
                str(ROOT / "script/run_real_match_isolated.sh"),
                "750",
                str(port),
                str(slot),
                str(i),
            ],
            env=e,
            stdout=open(log_path, "w"),
            stderr=subprocess.STDOUT,
            preexec_fn=os.setsid,
        )
        print(f"[MATCH {i}/3] port={port} pid={proc.pid} free_gib={free_gib():.2f} playmode=? cycle=? k0_applied=0", flush=True)

        last_hb = time.time()
        abort = None
        while proc.poll() is None:
            time.sleep(3)
            fg = free_gib()
            min_free = min(min_free, fg)
            if time.time() - last_hb >= 60:
                last_hb = time.time()
                cycle = "?"
                mode = "?"
                applied = 0
                md = find_match_dir(slot, i)
                if md:
                    applied = count_applies(md)
                    for f in md.rglob("support_analysis.jsonl"):
                        try:
                            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
                            if lines:
                                o = json.loads(lines[-1])
                                cycle = o.get("cycle", cycle)
                                mode = o.get("playmode", mode)
                        except Exception:
                            pass
                        break
                print(
                    f"[MATCH {i}/3] port={port} pid={proc.pid} free_gib={fg:.2f} "
                    f"playmode={mode} cycle={cycle} k0_applied={applied}",
                    flush=True,
                )
                disk_trace.append({"phase": f"hb_m{i}", "free_gib": fg, "cycle": cycle, "ts": now_iso()})
                if fg < 2.0:
                    print("DISK_CATASTROPHIC during match — preserving data, stopping runner", flush=True)
                    kill_group(proc)
                    abort = "INSUFFICIENT_DISK_CAPACITY"
                    break

        md = find_match_dir(slot, i)
        applied = count_applies(md) if md else 0
        classes = count_classes(md) if md else {}
        life = parse_score_lifecycle(md) if md else {"lifecycle": "INVALID", "score": {}}
        if abort:
            life["lifecycle"] = "INVALID"
        row = {
            "index": i,
            "port": port,
            "pid": proc.pid,
            "match_dir": str(md) if md else None,
            "k0_applied": applied,
            "classes": classes,
            "lifecycle": life["lifecycle"],
            "score": life.get("score"),
            "lifecycle_detail": life,
            "runner_rc": proc.returncode,
            "abort": abort,
        }
        results.append(row)
        total_applied += applied
        total_cd += classes.get("CONTROLLED_DRIBBLE", 0)
        total_le += classes.get("LATERAL_ESCAPE", 0)
        print(
            f"MATCH_RESULT\nindex={i}\nport={port}\n"
            f"Rinobot={life.get('score',{}).get('rinobot')}\n"
            f"HELIOS={life.get('score',{}).get('helios')}\n"
            f"lifecycle={life['lifecycle']}\nk0_applied={applied}\nobservable=pending_analysis",
            flush=True,
        )
        disk_trace.append({"phase": f"after_m{i}", "free_gib": free_gib(), "ts": now_iso()})
        if abort:
            break
        # finish current match if stopping rule met mid-campaign
        if (
            total_applied >= stop["min_observable_applies"]
            and len([r for r in results if r.get("lifecycle") == "VALID"]) >= stop["min_valid_matches"]
            and total_cd >= stop["min_CONTROLLED_DRIBBLE"]
            and total_le >= stop["min_LATERAL_ESCAPE"]
        ):
            print("STOPPING_RULE_MET after match", i, flush=True)
            break

    # cleanup leftover processes from this run
    subprocess.run(["bash", "-lc", "pkill -f 'rcssserver.*470[024]0' 2>/dev/null || true"], check=False)
    time.sleep(1)

    # persist archive
    try:
        if persist.exists():
            shutil.rmtree(persist)
        shutil.copytree(runtime, persist, symlinks=True)
    except Exception as ex:
        print("ARCHIVE_COPY_WARN", ex, flush=True)

    summary = {
        "runtime": str(runtime),
        "persist": str(persist),
        "results": results,
        "total_applied": total_applied,
        "total_CONTROLLED_DRIBBLE": total_cd,
        "total_LATERAL_ESCAPE": total_le,
        "disk_trace": disk_trace,
        "min_free_gib": min_free,
        "final_free_gib": free_gib(),
        "protocol_sha256": PROTO_SHA,
    }
    (runtime / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    (DOC / "_RUN_SUMMARY_TMP.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({"runtime": str(runtime), "persist": str(persist), "total_applied": total_applied}, indent=2))
    # analyze
    rc = subprocess.call(
        [sys.executable, str(ROOT / "script/analyze_k0_v212_actuation_sanity.py"), str(runtime), str(persist)],
        cwd=str(ROOT),
    )
    return rc


if __name__ == "__main__":
    sys.exit(main())
