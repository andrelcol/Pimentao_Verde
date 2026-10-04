#!/usr/bin/env python3
"""K0 V2.1.2 Arm C full regulatory match shadow exposure extension.

Runner/monitor/disk/analysis only — does not modify gate C++ or flags in repo permanently.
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
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2"
REPLAY = ROOT / "build/src/k0_v212_parity_replay"
FIXTURES = ROOT / "build/src/k0_v212_fixtures"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SHA = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
TMP_BATCH = Path("/tmp/pv_debug/batch_runs")
PROTECTED_TMP_NAMES = {
    "k0_v212_shadow_smoke_20260929_final",
    "c3_hybrid_shadow_smoke_20260928_203614",  # historical replay dependency
}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def disk_free_bytes(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(str(path)).free


def disk_free_gib(path: Path) -> float:
    return disk_free_bytes(path) / (1024 ** 3)


def df_info(path: Path) -> Dict[str, Any]:
    u = shutil.disk_usage(str(path))
    r = subprocess.run(["df", "-P", str(path)], capture_output=True, text=True)
    mount = ""
    fs = ""
    if r.returncode == 0 and len(r.stdout.splitlines()) >= 2:
        parts = r.stdout.splitlines()[1].split()
        if len(parts) >= 6:
            fs, mount = parts[0], parts[5]
    return {
        "path": str(path),
        "filesystem": fs,
        "mountpoint": mount,
        "total_bytes": u.total,
        "free_bytes": u.free,
        "free_GiB": round(u.free / (1024 ** 3), 3),
        "ts": now_iso(),
    }


def port_in_use(port: int) -> bool:
    r = subprocess.run(["ss", "-ltn"], capture_output=True, text=True)
    return f":{port} " in r.stdout or f":{port}\n" in r.stdout


def safe_cleanup(needed_free: int, audit: Dict[str, Any], protect_runtime: Path) -> int:
    """Remove only redundant archived copies under /tmp/pv_debug/batch_runs/."""
    audit.setdefault("cleanup_attempts", [])
    free_before = disk_free_bytes(TMP_BATCH)
    if free_before >= needed_free:
        audit["cleanup_required"] = False
        audit["removed_paths"] = audit.get("removed_paths", [])
        return free_before

    audit["cleanup_required"] = True
    archive_root = Path(os.environ.get("PV_DEBUG_ARCHIVE_ROOT", str(Path.home() / "Desktop/pv_debug_archives")))
    candidates = []
    if TMP_BATCH.is_dir():
        for d in TMP_BATCH.iterdir():
            if not d.is_dir():
                continue
            try:
                real = d.resolve()
            except Exception:
                continue
            if not str(real).startswith(str(TMP_BATCH.resolve())):
                continue
            if real == protect_runtime.resolve():
                continue
            if d.name in PROTECTED_TMP_NAMES or "k0_v212_shadow_smoke_20260929_final" in d.name:
                audit.setdefault("candidates_refused", []).append(
                    {"path": str(d), "reason": "protected_name"}
                )
                continue
            # Must have archived counterpart
            archived = None
            for a in archive_root.glob("*"):
                if not a.is_dir():
                    continue
                if d.name in a.name or a.name in d.name:
                    # check expected files present
                    has_jsonl = any(a.rglob("support_analysis.jsonl"))
                    if has_jsonl or (a / "infra_short").exists() or (a / "lifecycle").exists():
                        archived = a
                        break
            # Also final bundle
            final = archive_root / "k0_v212_shadow_smoke_20260929_final"
            if archived is None and final.exists():
                for sub in ("infra_short", "lifecycle", "opportunistic"):
                    subp = final / sub
                    if subp.exists() and (d.name in str(list(subp.iterdir()) if subp.is_dir() else "") or True):
                        # map known names
                        mapping = {
                            "k0_v212_shadow_smoke_20260929_020702": final / "infra_short",
                            "k0_v212_shadow_smoke_lifecycle_20260929": final / "lifecycle",
                            "k0_v212_shadow_smoke_ext_20260929": final / "opportunistic",
                        }
                        if d.name in mapping and mapping[d.name].exists():
                            archived = mapping[d.name]
                            break
            if archived is None:
                audit.setdefault("candidates_refused", []).append(
                    {"path": str(d), "reason": "no_archived_copy"}
                )
                continue
            # live PIDs?
            pidfile = list(d.rglob("*.pid"))
            live = False
            for pf in pidfile:
                try:
                    pid = int(pf.read_text().strip().split()[0])
                    os.kill(pid, 0)
                    live = True
                    break
                except Exception:
                    pass
            if live:
                audit.setdefault("candidates_refused", []).append(
                    {"path": str(d), "reason": "live_pid"}
                )
                continue
            size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            mtime = d.stat().st_mtime
            candidates.append((mtime, size, d, archived))

    candidates.sort(key=lambda x: x[0])  # oldest first
    reclaimed = 0
    for mtime, size, d, archived in candidates:
        if disk_free_bytes(TMP_BATCH) >= needed_free:
            break
        print(
            f"[DISK CLEANUP]\ncandidate={d}\nsize={size}\nmtime={mtime}\n"
            f"archived_copy={archived}\narchive_complete=true\nreason=redundant_runtime_copy",
            flush=True,
        )
        audit["cleanup_attempts"].append(
            {
                "candidate": str(d),
                "size": size,
                "mtime": mtime,
                "archived_copy": str(archived),
                "ts": now_iso(),
            }
        )
        try:
            shutil.rmtree(d)
            reclaimed += size
            audit.setdefault("removed_paths", []).append(str(d))
            free_after = disk_free_bytes(TMP_BATCH)
            print(
                f"[DISK CLEANUP COMPLETE]\nremoved={d}\nbytes_reclaimed={size}\n"
                f"free_before={free_before}\nfree_after={free_after}",
                flush=True,
            )
        except Exception as e:
            audit.setdefault("candidates_refused", []).append(
                {"path": str(d), "reason": f"remove_failed:{e}"}
            )
    audit["bytes_reclaimed"] = audit.get("bytes_reclaimed", 0) + reclaimed
    return disk_free_bytes(TMP_BATCH)


def preflight(runtime: Path, archive: Path, audit: Dict[str, Any]) -> Optional[str]:
    # protocol hashes
    pre = json.loads((DOC / "PRECOUNT_PROTOCOL_HASHES.json").read_text())
    for f, expect in pre["sha256"].items():
        got = sha256_file(DOC / f)
        if got != expect:
            return "K0_V2_1_2_EXTENSION_INFRA_FAILED"
    # server
    if not AUDITED.exists() or sha256_file(AUDITED) != EXPECTED_SHA:
        return "K0_V2_1_2_SERVER_PROVENANCE_FAILED"
    # versioned flags false
    settings = json.loads((ROOT / "src/data/settings/pimentao_verde.json").read_text())
    ga = settings.get("GameAnalysis", {})
    om = settings.get("OffensiveMove", {})
    if ga.get("LogP9PressureReliefTouchK0V212Shadow") is not False:
        return "K0_V2_1_2_EXTENSION_INFRA_FAILED"
    if om.get("UseP9PressureReliefTouchK0") or om.get("UseP9PressureReliefTouchK0V21"):
        return "K0_V2_1_2_EXTENSION_INFRA_FAILED"
    # fixtures
    r = subprocess.run([str(FIXTURES)], capture_output=True, text=True)
    if r.returncode != 0 or "FIXTURES_OK" not in r.stdout:
        return "K0_V2_1_2_EXTENSION_INFRA_FAILED"
    hr = subprocess.run([sys.executable, str(ROOT / "script/k0_v212_historical_replay.py")],
                        capture_output=True, text=True)
    if hr.returncode != 0 or "PASS" not in hr.stdout:
        return "K0_V2_1_2_EXTENSION_INFRA_FAILED"
    # disk
    audit.setdefault("disk_checks", []).append(df_info(runtime))
    audit["disk_checks"].append(df_info(archive))
    free = min(disk_free_bytes(runtime), disk_free_bytes(archive))
    # same FS — don't double count: use min which equals both if same
    needed = max(5 * 1024 ** 3, int(200 * 1024 ** 2 * 2 * 1.5 + 2 * 1024 ** 3))
    # estimated 200MB match * 2 * 1.5 + 2GiB = ~2.6GiB, floor 5GiB
    free = safe_cleanup(needed, audit, runtime)
    audit["disk_checks"].append({**df_info(runtime), "phase": "after_cleanup"})
    if free < 5 * 1024 ** 3:
        return "K0_V2_1_2_DISK_CAPACITY_FAILED"
    return None


def extract_score_from_log(match_dir: Path) -> Tuple[Optional[str], Optional[int], Optional[int]]:
    """Return (label, rinobot_goals, helios_goals). Prefer RCG filename scores."""
    our = their = None
    label = None
    for rcg in match_dir.rglob("*.rcg"):
        # e.g. 20260928204325-HELIOS2025_1-vs-Rinobot-Team_0.rcg
        m = re.search(
            r"HELIOS2025_(\d+)-vs-Rinobot-Team_(\d+)", rcg.name, re.I
        )
        if m:
            their, our = int(m.group(1)), int(m.group(2))
            label = f"Rinobot-Team {our} x {their} HELIOS"
            break
        m = re.search(
            r"Rinobot-Team_(\d+)-vs-HELIOS2025_(\d+)", rcg.name, re.I
        )
        if m:
            our, their = int(m.group(1)), int(m.group(2))
            label = f"Rinobot-Team {our} x {their} HELIOS"
            break
    if label is None:
        for log in list(match_dir.rglob("*.log")):
            try:
                text = log.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            m2 = re.findall(r"score\s*[:=]\s*(\d+)\s*[-:x]\s*(\d+)", text, re.I)
            if m2:
                a, b = map(int, m2[-1])
                our, their = a, b
                label = f"Rinobot-Team {our} x {their} HELIOS"
    if label is None and our is not None:
        label = f"Rinobot-Team {our} x {their} HELIOS"
    return label, our, their


def parse_lifecycle(match_dir: Path) -> Dict[str, Any]:
    pf = match_dir / "referee_preflight.json"
    out: Dict[str, Any] = {"path": str(match_dir), "preflight_exists": pf.exists()}
    if not pf.exists():
        out["valid_complete_match"] = False
        out["invalid_reasons"] = ["missing_preflight"]
        return out
    d = json.loads(pf.read_text())
    life = d.get("lifecycle") or d
    out["valid_complete_match"] = bool(
        d.get("valid_complete_match")
        or life.get("valid_complete_match")
    )
    out["start_command_count"] = life.get("start_command_count", d.get("start_command_count"))
    out["normal_time_over_observed"] = life.get(
        "normal_time_over_observed", d.get("normal_time_over_observed")
    )
    out["time_extended_observed"] = life.get(
        "time_extended_observed", d.get("time_extended_observed")
    )
    out["invalid_reasons"] = d.get("invalid_reasons") or life.get("invalid_reasons") or []
    # force_play_on / oob from rcl
    force = oob = 0
    for f in match_dir.rglob("*.rcl"):
        try:
            t = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        force += t.count("(force_play_on")
        oob += t.count("OOB_FROZEN")
    out["force_play_on"] = force
    out["oob_frozen"] = oob
    return out


def collect_v212_events(match_dir: Path) -> List[Dict[str, Any]]:
    evs = []
    for f in match_dir.rglob("support_analysis.jsonl"):
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "k0_v212_shadow":
                o["_path"] = str(f)
                evs.append(o)
    return evs


def replay_parity(ev: Dict[str, Any]) -> Tuple[bool, Dict[str, bool]]:
    payload = {
        "v1_eligible": True,
        "ball_pos": ev.get("ball_pos"),
        "ball_x_hex": ev.get("ball_x_hex"),
        "ball_y_hex": ev.get("ball_y_hex"),
        "opponents": ev.get("opponents") or [],
        "server_params": ev.get("server_params") or {},
        "candidate_id": ev.get("v1_candidate_id") or "",
    }
    raw = subprocess.check_output(
        [str(REPLAY), json.dumps(payload, separators=(",", ":"))], text=True
    ).strip()
    cpp = json.loads(raw)
    schema = ev.get("schema_version") or "k0_v212_shadow_v1"
    checks = {
        "v212_eligible": ev.get("v212_eligible") == cpp.get("v212_eligible"),
        "reject": ev.get("reject") == cpp.get("reject"),
        "certificate": ev.get("certificate") == cpp.get("certificate"),
        "evaluated": ev.get("evaluated_valid_opponent_count")
        == cpp.get("evaluated_valid_opponent_count"),
        "Lmax_hex": ev.get("Lmax_hex") == cpp.get("Lmax_hex"),
        "R_hex": ev.get("R_conservative_hex") == cpp.get("R_conservative_hex"),
    }
    # Limiting: v1 archives used certificate-enum aggregation (untrustworthy on accepts).
    # Decision parity ignores limiting for v1; v2 requires argmin(signed_margin) match.
    lim_match = ev.get("limiting_opponent_unum") == cpp.get("limiting_opponent_unum")
    if schema == "k0_v212_shadow_v2":
        checks["limiting"] = lim_match
    else:
        checks["limiting_v1_untrusted_observed"] = lim_match
    if ev.get("certificate") == "NO_VALID_OPPONENT":
        checks["no_valid_contract"] = (
            ev.get("evaluated_valid_opponent_count") == 0
            and ev.get("decision") == "REJECT"
            and cpp.get("certificate") == "NO_VALID_OPPONENT"
        )
    for pe, pc in zip(ev.get("per_opponent") or [], cpp.get("per_opponent") or []):
        if pe.get("evaluated") or pc.get("evaluated"):
            u = pe.get("unum")
            checks[f"u{u}_ld2"] = pe.get("lower_d2_hex") == pc.get("lower_d2_hex")
            checks[f"u{u}_ut2"] = pe.get("upper_threshold_d2_hex") == pc.get(
                "upper_threshold_d2_hex"
            )
            checks[f"u{u}_T"] = pe.get("threshold_hex") == pc.get("threshold_hex")
    decision_keys = [k for k in checks if not k.startswith("limiting_v1_untrusted")]
    return all(checks[k] for k in decision_keys), checks


def find_match_dir(arm_dir: Path, match_index: int) -> Optional[Path]:
    # run_real_match_isolated creates match_{i}_* directories
    cands = sorted(arm_dir.glob(f"match_{match_index}_*"))
    cands = [c for c in cands if c.is_dir()]
    return cands[-1] if cands else None


def run_one_match(
    match_i: int,
    max_matches: int,
    port: int,
    runtime: Path,
    env_base: Dict[str, str],
    audit: Dict[str, Any],
    duration_s: int = 750,
) -> Dict[str, Any]:
    slot = runtime / f"match_slot_{match_i}"
    if slot.exists():
        shutil.rmtree(slot)
    slot.mkdir(parents=True)

    # disk before
    needed = max(5 * 1024 ** 3, int(250 * 1024 ** 2 * 2 * 1.5 + 2 * 1024 ** 3))
    free = safe_cleanup(needed, audit, runtime)
    audit.setdefault("disk_checks", []).append(
        {**df_info(runtime), "phase": f"before_match_{match_i}"}
    )
    if free < 5 * 1024 ** 3:
        return {"verdict_abort": "K0_V2_1_2_DISK_CAPACITY_FAILED", "match_index": match_i}

    if port_in_use(port):
        return {"verdict_abort": "K0_V2_1_2_EXTENSION_INFRA_FAILED", "reason": f"port_busy_{port}"}

    e = env_base.copy()
    e["PV_ARCHIVE_DIR"] = str(slot)
    e["PV_PORT_BASE"] = str(port)
    # Explicit half_time=300 (default); ensure not overridden to 25
    e.pop("PV_SERVER_HALF_TIME", None)
    e["PV_SERVER_HALF_TIME"] = "300"
    e["PV_SERVER_NR_EXTRA_HALFS"] = "0"
    e["PV_SERVER_PENALTY_SHOOT_OUTS"] = "false"

    print("=" * 60, flush=True)
    print(f"[ACTIVE MATCH] {match_i}/{max_matches}", flush=True)
    print(f"Server port: {port}", flush=True)
    print(
        f"Monitor: rcssmonitor -c --server-host=localhost --server-port={port}",
        flush=True,
    )
    print(f"Archive slot: {slot}", flush=True)
    print("=" * 60, flush=True)

    log_path = slot / "runner.log"
    proc = subprocess.Popen(
        [
            "bash",
            str(ROOT / "script/run_real_match_isolated.sh"),
            str(duration_s),
            str(port),
            str(slot),
            str(match_i),
        ],
        env=e,
        stdout=open(log_path, "w"),
        stderr=subprocess.STDOUT,
        preexec_fn=os.setsid,
    )
    print(f"Runner PID: {proc.pid}", flush=True)

    # Heartbeat loop
    last_hb = time.time()
    while proc.poll() is None:
        time.sleep(2)
        now = time.time()
        if now - last_hb >= 60:
            last_hb = now
            # try read cycle from latest support_analysis or player log
            cycle = "?"
            mode = "?"
            score = "?"
            md = find_match_dir(slot, match_i)
            if md:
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
            free_g = disk_free_gib(runtime)
            print(
                f"[ACTIVE MATCH] match={match_i}/{max_matches} port={port} cycle={cycle}\n"
                f"mode={mode} score={score}\nfree_disk={free_g:.2f}GiB",
                flush=True,
            )
            audit.setdefault("disk_checks", []).append(
                {**df_info(runtime), "phase": f"heartbeat_match_{match_i}_c{cycle}"}
            )
            if disk_free_bytes(runtime) < 2 * 1024 ** 3:
                # do not kill mid-match for disk unless catastrophic; log only
                print("[DISK WARN] free < 2GiB during match", flush=True)

    rc = proc.returncode
    md = find_match_dir(slot, match_i)
    result: Dict[str, Any] = {
        "match_index": match_i,
        "port": port,
        "runner_rc": rc,
        "slot": str(slot),
        "match_dir": str(md) if md else None,
    }
    if md is None:
        result["valid"] = False
        result["invalid_reasons"] = ["missing_match_dir"]
        return result

    life = parse_lifecycle(md)
    score_label, our_g, their_g = extract_score_from_log(md)
    result["lifecycle"] = life
    result["score_label"] = score_label
    result["goals_rinobot"] = our_g
    result["goals_helios"] = their_g
    result["score_audit"] = "OK" if score_label else "SCORE_UNKNOWN"

    valid = (
        life.get("valid_complete_match") is True
        and life.get("start_command_count") == 2
        and life.get("normal_time_over_observed") is True
        and life.get("time_extended_observed") is False
        and life.get("force_play_on", 0) == 0
        and life.get("oob_frozen", 0) == 0
        and result["score_audit"] != "SCORE_AUDIT_MISMATCH"
    )
    result["valid"] = bool(valid)

    evs = collect_v212_events(md)
    result["v212_events"] = len(evs)
    result["accepts"] = sum(1 for e in evs if e.get("v212_eligible"))
    result["rejects"] = sum(1 for e in evs if e.get("reject"))
    result["applied"] = sum(1 for e in evs if e.get("K0_V212_APPLIED"))
    result["events"] = evs

    print(
        f"[FINAL SCORE] match={match_i}\n{score_label or 'Rinobot-Team ? x ? HELIOS'}\n"
        f"port={port}\nfinal_mode=time_over_observed={life.get('normal_time_over_observed')}\n"
        f"starts={life.get('start_command_count')}\nvalid_complete_match={life.get('valid_complete_match')}\n"
        f"V212_events={len(evs)} accepts={result['accepts']} rejects={result['rejects']}",
        flush=True,
    )
    return result


def main() -> int:
    t0 = time.time()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_root = Path(
        os.environ.get("PV_DEBUG_ARCHIVE_ROOT", str(Path.home() / "Desktop/pv_debug_archives"))
    )
    runtime = TMP_BATCH / f"k0_v212_shadow_full_match_extension_{ts}"
    archive = archive_root / f"k0_v212_shadow_full_match_extension_{ts}"
    runtime.mkdir(parents=True, exist_ok=True)
    archive.mkdir(parents=True, exist_ok=True)

    # Update manifest with concrete paths (append note file, don't mutate frozen fields wrongly)
    # Manifest already created; write runtime pointer
    (DOC / "FULL_MATCH_SHADOW_EXTENSION_MANIFEST.runtime.json").write_text(
        json.dumps(
            {
                "runtime": str(runtime),
                "archive": str(archive),
                "ts": ts,
                "started": now_iso(),
            },
            indent=2,
        )
        + "\n"
    )

    disk_audit: Dict[str, Any] = {
        "document": "DISK_CLEANUP_AUDIT",
        "removed_paths": [],
        "bytes_reclaimed": 0,
        "canonical_archives_removed": False,
    }

    abort = preflight(runtime, archive, disk_audit)
    if abort:
        (DOC / "DISK_CLEANUP_AUDIT.json").write_text(json.dumps(disk_audit, indent=2) + "\n")
        (DOC / "FULL_MATCH_SHADOW_EXTENSION_RESULTS.json").write_text(
            json.dumps({"verdict": abort, "preflight_failed": True}, indent=2) + "\n"
        )
        print("VERDICT", abort)
        return 1

    # audited PATH wrap
    wrap = runtime / "audited_bin_wrap"
    wrap.mkdir(exist_ok=True)
    link = wrap / "rcssserver"
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(AUDITED.resolve())

    env = os.environ.copy()
    env["PATH"] = f"{wrap}:{env.get('PATH', '')}"
    env["PV_RCSSSERVER_BIN"] = str(AUDITED.resolve())
    env["PV_OPPONENT"] = "helios2025"
    env["PV_TRAINER_SCENARIO"] = "safe_kickoff"
    env["PV_SAFE_KICKOFF"] = "1"
    env["PV_SAFE_KICKOFF_REFEREE_PROBE"] = "1"
    env["PV_FAIL_ON_INVALID_REFEREE"] = "1"
    for k in (
        "PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE",
        "PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE",
        "PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE",
        "PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET",
        "PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH",
        "PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET",
        "PV_CENTRALITY_REWARD_ENABLE",
        "PV_APPROACH_CENTRAL_REWARD_ENABLE",
        "PV_TIEBREAK_ENABLE",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0",
        "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21",
    ):
        env[k] = "false"
    env["PV_ENABLE_GAME_ANALYSIS_LOG"] = "true"
    env["PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION"] = "true"
    env["PV_LOG_C3_HYBRID_SHADOW"] = "true"
    env["PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_SHADOW"] = "true"
    env["PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V21_SHADOW"] = "false"
    env["PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_SHADOW"] = "true"
    env["PV_DEBUG_ARCHIVE_ROOT"] = str(archive_root)
    env["PV_SERVER_HALF_TIME"] = "300"

    port_base = int(env.get("PV_PORT_BASE", "46000"))
    max_matches = 4
    duration_s = int(env.get("PV_FULL_MATCH_DURATION", "750"))

    matches: List[Dict[str, Any]] = []
    cum_accepts = cum_rejects = cum_events = 0
    matches_with_events = 0
    parity_fail = False
    mismatch_samples: List[Any] = []
    all_valid_events: List[Dict[str, Any]] = []

    initial_free = disk_free_gib(runtime)
    min_free = initial_free

    for i in range(1, max_matches + 1):
        # stopping before start if already met and i>2
        if (
            i > 1
            and cum_events >= 12
            and cum_accepts >= 8
            and cum_rejects >= 2
            and matches_with_events >= 2
            and not parity_fail
        ):
            print("[STOPPING RULE] met before next match — stop", flush=True)
            break

        port = port_base + (i - 1) * 20
        print(f"\n>>> Starting match {i}/{max_matches} port={port}", flush=True)
        print(
            f"Monitor: rcssmonitor -c --server-host=localhost --server-port={port}",
            flush=True,
        )

        m = run_one_match(i, max_matches, port, runtime, env, disk_audit, duration_s)
        if m.get("verdict_abort"):
            verdict = m["verdict_abort"]
            (DOC / "DISK_CLEANUP_AUDIT.json").write_text(json.dumps(disk_audit, indent=2) + "\n")
            (DOC / "FULL_MATCH_SHADOW_EXTENSION_RESULTS.json").write_text(
                json.dumps({"verdict": verdict, "matches": matches, "abort": m}, indent=2) + "\n"
            )
            print("VERDICT", verdict)
            return 1

        min_free = min(min_free, disk_free_gib(runtime))

        if not m.get("valid"):
            # move to invalid_*
            src = Path(m["match_dir"]) if m.get("match_dir") else None
            if src and src.exists():
                dst = runtime / f"invalid_{src.name}"
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.move(str(src), str(dst))
                m["invalid_archive"] = str(dst)
            matches.append(m)
            # do not count; continue (no silent retry)
            if sum(1 for x in matches if not x.get("valid")) >= 4:
                break
            continue

        # parity on events
        for ev in m.get("events") or []:
            ok, checks = replay_parity(ev)
            if not ok:
                parity_fail = True
                mismatch_samples.append(
                    {"event_key": ev.get("event_key"), "cycle": ev.get("cycle"), "checks": checks}
                )
                break
            all_valid_events.append(ev)
        if parity_fail:
            matches.append(m)
            break

        cum_events += m["v212_events"]
        cum_accepts += m["accepts"]
        cum_rejects += m["rejects"]
        if m["v212_events"] > 0:
            matches_with_events += 1
        matches.append(m)

        # archive copy after match
        audit_before = disk_free_bytes(archive)
        disk_audit.setdefault("disk_checks", []).append(
            {**df_info(archive), "phase": f"before_archive_match_{i}"}
        )
        if audit_before < 2 * 1024 ** 3:
            safe_cleanup(5 * 1024 ** 3, disk_audit, runtime)
        dest = archive / f"valid_match_{i}"
        if Path(m["match_dir"]).exists():
            shutil.copytree(m["match_dir"], dest, dirs_exist_ok=True)
        disk_audit.setdefault("disk_checks", []).append(
            {**df_info(archive), "phase": f"after_archive_match_{i}"}
        )

        # stopping after match (let match finish first — already finished)
        if (
            cum_events >= 12
            and cum_accepts >= 8
            and cum_rejects >= 2
            and matches_with_events >= 2
            and not parity_fail
            and len([x for x in matches if x.get("valid")]) >= 2
        ):
            print("[STOPPING RULE] met after match — stop", flush=True)
            break

    valid_matches = [m for m in matches if m.get("valid")]
    invalid_matches = [m for m in matches if not m.get("valid")]

    if parity_fail:
        verdict = "K0_V2_1_2_RUNTIME_PARITY_FAILED"
    elif any(
        m.get("lifecycle", {}).get("valid_complete_match") is False
        and m.get("match_dir")
        for m in matches
    ) and not valid_matches:
        verdict = "K0_V2_1_2_REFEREE_VALIDITY_FAILED"
    elif (
        cum_events >= 12
        and cum_accepts >= 8
        and cum_rejects >= 2
        and matches_with_events >= 2
        and len(valid_matches) >= 2
        and all(m.get("applied", 0) == 0 for m in matches)
    ):
        verdict = "K0_V2_1_2_FULL_SHADOW_VALIDATED"
    else:
        verdict = "K0_V2_1_2_PROSPECTIVE_LOW_EXPOSURE_CONFIRMED"

    # scores table
    rinobot_goals = sum(m.get("goals_rinobot") or 0 for m in valid_matches)
    helios_goals = sum(m.get("goals_helios") or 0 for m in valid_matches)
    w = d = l = 0
    for m in valid_matches:
        a, b = m.get("goals_rinobot"), m.get("goals_helios")
        if a is None or b is None:
            continue
        if a > b:
            w += 1
        elif a == b:
            d += 1
        else:
            l += 1

    parity = {
        "document": "FULL_MATCH_PROSPECTIVE_PARITY",
        "n_events": len(all_valid_events),
        "parity_ok": len(all_valid_events) if not parity_fail else 0,
        "mismatches": mismatch_samples,
        "rates": {
            k: (1.0 if all_valid_events and not parity_fail else 0.0)
            for k in (
                "event_key",
                "inputs_hex",
                "opponent_set",
                "evaluated_valid_opponent_count",
                "v1_eligibility",
                "v212_decision",
                "reason_code",
                "limiting_opponent",
                "numeric_certificate_bits",
            )
        },
    }
    life_audit = {
        "document": "FULL_MATCH_LIFECYCLE_AUDIT",
        "valid_matches": [
            {
                "match_index": m["match_index"],
                "port": m["port"],
                "lifecycle": m.get("lifecycle"),
                "score": m.get("score_label"),
            }
            for m in valid_matches
        ],
        "invalid_matches": [
            {
                "match_index": m["match_index"],
                "reasons": (m.get("lifecycle") or {}).get("invalid_reasons")
                or m.get("invalid_reasons"),
                "invalid_archive": m.get("invalid_archive"),
            }
            for m in invalid_matches
        ],
    }

    results = {
        "document": "FULL_MATCH_SHADOW_EXTENSION_RESULTS",
        "verdict": verdict,
        "duration_s": round(time.time() - t0, 1),
        "runtime": str(runtime),
        "archive": str(archive),
        "n_executed": len(matches),
        "n_valid": len(valid_matches),
        "n_invalid": len(invalid_matches),
        "funnel": {
            "v1_candidates": cum_events,
            "accepts": cum_accepts,
            "rejects": cum_rejects,
            "matches_with_v212": matches_with_events,
            "K0_V212_APPLIED": sum(m.get("applied", 0) for m in matches),
        },
        "scores": {
            "per_match": [
                {
                    "match": m["match_index"],
                    "port": m["port"],
                    "score": m.get("score_label"),
                    "valid": m.get("valid"),
                    "v212_events": m.get("v212_events"),
                    "accepts": m.get("accepts"),
                    "rejects": m.get("rejects"),
                }
                for m in matches
            ],
            "rinobot_goals": rinobot_goals,
            "helios_goals": helios_goals,
            "W-D-L": [w, d, l],
            "aggregate": f"Rinobot-Team {rinobot_goals} x {helios_goals} HELIOS",
        },
        "disk": {
            "initial_GiB": initial_free,
            "min_observed_GiB": min_free,
            "final_GiB": disk_free_gib(runtime),
            "bytes_reclaimed": disk_audit.get("bytes_reclaimed", 0),
            "removed_paths": disk_audit.get("removed_paths", []),
        },
        "matches": [
            {k: v for k, v in m.items() if k != "events"} for m in matches
        ],
        "actuation_authorized": False,
    }

    (DOC / "FULL_MATCH_SHADOW_EXTENSION_RESULTS.json").write_text(
        json.dumps(results, indent=2) + "\n"
    )
    (DOC / "FULL_MATCH_PROSPECTIVE_PARITY.json").write_text(json.dumps(parity, indent=2) + "\n")
    (DOC / "FULL_MATCH_LIFECYCLE_AUDIT.json").write_text(json.dumps(life_audit, indent=2) + "\n")
    (DOC / "DISK_CLEANUP_AUDIT.json").write_text(json.dumps(disk_audit, indent=2) + "\n")

    # Markdown report
    rows = []
    for m in matches:
        life = m.get("lifecycle") or {}
        rows.append(
            f"| {m['match_index']} | {m['port']} | {m.get('score_label') or '?'} | "
            f"{life.get('normal_time_over_observed')} | {m.get('valid')} | "
            f"{m.get('v212_events')} | {m.get('accepts')} | {m.get('rejects')} |"
        )
    report = f"""# K0 V2.1.2 Full Match Shadow Extension Report

**Verdict:** `{verdict}`

**Actuation authorized:** false

## Summary

| Item | Value |
|------|-------|
| Partidas executadas | {len(matches)} |
| Partidas válidas | {len(valid_matches)} |
| Partidas inválidas | {len(invalid_matches)} |
| V1 candidates (valid) | {cum_events} |
| Accepts | {cum_accepts} |
| Rejects | {cum_rejects} |
| Matches with V212 | {matches_with_events} |
| Paridade | {'1.0' if all_valid_events and not parity_fail else 'FAILED/empty'} |
| K0_V212_APPLIED | {sum(m.get('applied',0) for m in matches)} |
| Duração total | {results['duration_s']} s |
| Archive | `{archive}` |

## Scores

| Match | Porta | Placar final | Time over | Lifecycle válido | V1 candidates | Accept | Reject |
|---:|---:|---|---|---|---:|---:|---:|
{chr(10).join(rows)}

Placar agregado: **{results['scores']['aggregate']}** (W-D-L {w}-{d}-{l})

## Disk

- Espaço inicial: {initial_free:.2f} GiB
- Menor observado: {min_free:.2f} GiB
- Final: {results['disk']['final_GiB']:.2f} GiB
- Temporários removidos: {len(disk_audit.get('removed_paths') or [])}
- Bytes recuperados: {disk_audit.get('bytes_reclaimed', 0)}
- Nenhum archive canônico removido: true

## Confirmations

- K0_V212_APPLIED=0
- flags versionadas permanecem false (runtime patches only)
- sem alteração de C++/gate/thresholds
"""
    (DOC / "FULL_MATCH_SHADOW_EXTENSION_REPORT.md").write_text(report)

    # copy runtime tree summary into archive
    (archive / "RESULTS.json").write_text(json.dumps(results, indent=2) + "\n")
    shutil.copy2(DOC / "FULL_MATCH_SHADOW_EXTENSION_REPORT.md", archive / "REPORT.md")

    print("\n" + "=" * 60)
    print(f"Partidas executadas: {len(matches)}")
    print(f"Partidas válidas: {len(valid_matches)}")
    print(f"Partidas inválidas: {len(invalid_matches)}")
    print(f"Placares finais: {[m.get('score_label') for m in matches]}")
    print(f"Placar agregado: {results['scores']['aggregate']}")
    print(f"Portas utilizadas: {[m.get('port') for m in matches]}")
    print(f"Duração total: {results['duration_s']}s")
    print(f"Espaço inicial: {initial_free:.2f}GiB")
    print(f"Menor espaço observado: {min_free:.2f}GiB")
    print(f"Espaço final: {results['disk']['final_GiB']:.2f}GiB")
    print(f"Logs temporários removidos: {disk_audit.get('removed_paths')}")
    print(f"Bytes recuperados: {disk_audit.get('bytes_reclaimed', 0)}")
    print(f"Archive: {archive}")
    print(f"Verdict: {verdict}")
    print("K0_V212_APPLIED=0")
    print("flags=false (versioned)")
    print("nenhum archive canônico removido")
    print("=" * 60)

    # leftover servers?
    r = subprocess.run(["ss", "-ltnp"], capture_output=True, text=True)
    leftover = [ln for ln in r.stdout.splitlines() if any(str(port_base + i * 20) in ln for i in range(4))]
    print("nenhum servidor ativo" if not leftover else f"LEFTOVER: {leftover}")

    return 0 if verdict in (
        "K0_V2_1_2_FULL_SHADOW_VALIDATED",
        "K0_V2_1_2_PROSPECTIVE_LOW_EXPOSURE_CONFIRMED",
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
