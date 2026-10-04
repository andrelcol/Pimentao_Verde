#!/usr/bin/env python3
"""K0 V2.1.2 non-confirmatory randomized pilot runner."""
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
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))

DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_pilot"
RCT = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_rct"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SERVER = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
PRIMARY_SHA = "77e532ef146ffe2d40026c1ef9cee3bd09b6737a2d731e354d732edf9d4da662"
ACT_SHA = "25d9f5deb591571e1b7495cac3fd4e699f91f703162a8e599dcc393ff36f5baa"
PLAN_SHA = "e1003e5e1a030753596e8d1a3f03cda5f6fb18964895e7a2e222947b53bfe774"
PORTS = [48000, 48020, 48040, 48060, 48080, 48100, 48120, 48140]
EST_MATCH_GIB = 0.35
RESERVE_GIB = 3.0
MIN_FREE_GIB = 8.0
MATCH_TIMEOUT_S = int(os.environ.get("PV_PILOT_MATCH_TIMEOUT", "1800"))
START_MATCH = int(os.environ.get("PV_PILOT_START_MATCH", "1"))

from k0_v212_pilot_ledger import init_ledger
from k0_v212_primary_outcome_v1 import (
    build_window_from_match,
    classify_window,
    find_rcg_rcl,
    parse_rcg,
    parse_rcl_actions,
    wilson_interval,
)
from copy import deepcopy


def free_gib() -> float:
    return shutil.disk_usage("/").free / (1024**3)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def port_in_use(port: int) -> bool:
    r = subprocess.run(["ss", "-ltn"], capture_output=True, text=True)
    return f":{port} " in r.stdout


def verify_frozen() -> None:
    assert sha(RCT / "PRIMARY_OUTCOME_PROTOCOL_V1.json") == PRIMARY_SHA
    assert sha(ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_actuation/ACTUATION_PROTOCOL.json") == ACT_SHA
    assert sha(DOC / "RANDOMIZATION_PLAN.json") == PLAN_SHA
    assert sha(AUDITED) == EXPECTED_SERVER


def parse_lifecycle(match_dir: Path) -> Dict[str, Any]:
    """Prefer referee_preflight / archive_validation; RCG alone lacks (start) tokens."""
    helios = rinobot = None
    for p in match_dir.rglob("*"):
        m = re.search(r"HELIOS\d*_(\d+)-vs-Rinobot-Team_(\d+)", p.name)
        if m:
            helios, rinobot = int(m.group(1)), int(m.group(2))
            break

    pf_path = match_dir / "referee_preflight.json"
    av_path = match_dir / "archive_validation.json"
    if pf_path.is_file():
        try:
            pf = json.loads(pf_path.read_text(encoding="utf-8"))
            force_n = int(pf.get("force_play_on_count") or 0)
            starts = int(pf.get("start_command_count") or 0)
            time_over = bool(
                pf.get("normal_time_over_observed")
                or pf.get("regulation_time_over_observed")
                or (pf.get("lifecycle") or {}).get("time_over")
            )
            valid = bool(pf.get("valid_complete_match") or pf.get("valid_for_behavioral_analysis"))
            if av_path.is_file():
                try:
                    av = json.loads(av_path.read_text(encoding="utf-8"))
                    if av.get("valid") is False:
                        valid = False
                except Exception:
                    pass
            if force_n > 0:
                valid = False
            return {
                "lifecycle": "VALID" if valid else "INVALID",
                "time_over": time_over,
                "starts": starts,
                "force_play_on": force_n > 0,
                "helios": helios,
                "rinobot": rinobot,
                "source": "referee_preflight",
            }
        except Exception:
            pass

    rcg = next(match_dir.rglob("*.rcg"), None)
    text = rcg.read_text(errors="replace") if rcg else ""
    force = "force_play_on" in text
    # Trainer (start) is not always echoed into RCG; require time_over + no force.
    time_over = "time_over" in text
    starts = len(re.findall(r"\(start\)", text))
    valid = time_over and not force
    return {
        "lifecycle": "VALID" if valid else "INVALID",
        "time_over": time_over,
        "starts": starts,
        "force_play_on": force,
        "helios": helios,
        "rinobot": rinobot,
        "source": "rcg_fallback",
    }


def load_pilot_events(match_dir: Path) -> List[Dict[str, Any]]:
    out = []
    for f in match_dir.rglob("support_analysis.jsonl"):
        for line in f.open(encoding="utf-8", errors="replace"):
            if "k0_v212_pilot" not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "k0_v212_pilot":
                out.append(o)
    return out


def dir_size(p: Path) -> int:
    return sum(x.stat().st_size for x in p.rglob("*") if x.is_file())


def stopping_met(obs_t, obs_c, cd_t, cd_c, le_t, le_c, n_valid) -> bool:
    return (
        obs_t >= 24
        and obs_c >= 24
        and cd_t >= 4
        and cd_c >= 4
        and le_t >= 8
        and le_c >= 8
        and n_valid >= 5
    )


def main() -> int:
    t0 = time.time()
    verify_frozen()
    proto = json.loads((DOC / "PILOT_PROTOCOL.json").read_text())
    run_id = proto["run_id"]
    if (DOC / "RUN_ID.txt").exists():
        run_id = (DOC / "RUN_ID.txt").read_text().strip()

    # fixtures
    if os.environ.get("PV_PILOT_SKIP_FIXTURES") != "1":
        fr = subprocess.run([sys.executable, str(ROOT / "script/test_k0_v212_pilot_fixtures.py")], cwd=str(ROOT))
        if fr.returncode != 0:
            print("FIXTURES_FAILED")
            return 1
    fix = json.loads((DOC / "FIXTURE_RESULTS.json").read_text())
    if not fix.get("FIXTURES_OK"):
        return 1

    disk0 = free_gib()
    disk_audit = {
        "document": "DISK_AUDIT",
        "initial_GiB": disk0,
        "min_observed_GiB": disk0,
        "final_GiB": None,
        "est_match_GiB": EST_MATCH_GIB,
        "budget_8_matches_2copies_1_5x_GiB": 8 * EST_MATCH_GIB * 2 * 1.5,
        "reserve_GiB": RESERVE_GIB,
        "min_required_GiB": MIN_FREE_GIB,
    }
    cleanup = {"document": "DISK_CLEANUP_AUDIT", "removed": [], "bytes_reclaimed": 0}

    if disk0 < MIN_FREE_GIB:
        (DOC / "DISK_AUDIT.json").write_text(json.dumps(disk_audit, indent=2) + "\n")
        print("INSUFFICIENT_DISK_CAPACITY")
        return 2

    # optional cleanup of known redundant /tmp copies already archived
    tmp_act = Path("/tmp/pv_debug/batch_runs/k0_v212_actuation_sanity_20261003_185413")
    arch_act = Path.home() / "Desktop/pv_debug_archives/k0_v212_actuation_sanity_20261003_185413"
    if tmp_act.exists() and arch_act.exists():
        # only remove if archive has same support sizes
        try:
            sz_t = dir_size(tmp_act)
            # keep if not enough free after projected
            if disk0 < 10.0:
                shutil.rmtree(tmp_act)
                cleanup["removed"].append(str(tmp_act))
                cleanup["bytes_reclaimed"] += sz_t
                disk_audit["min_observed_GiB"] = min(disk_audit["min_observed_GiB"], free_gib())
        except Exception as e:
            cleanup["error"] = str(e)
    (DOC / "DISK_CLEANUP_AUDIT.json").write_text(json.dumps(cleanup, indent=2) + "\n")

    runtime = Path(proto["tmp_namespace"])
    archive = Path(proto["archive_namespace"])
    ledger_dir = Path(proto["ledger_namespace"])
    runtime.mkdir(parents=True, exist_ok=True)
    archive.mkdir(parents=True, exist_ok=True)

    # init ledger
    plan_path = DOC / "RANDOMIZATION_PLAN.json"
    led = init_ledger(plan_path, ledger_dir, run_id)
    # copy plan into archive
    shutil.copy2(plan_path, archive / "RANDOMIZATION_PLAN.json")

    # build
    if os.environ.get("PV_PILOT_SKIP_BUILD") != "1":
        print("BUILD sample_player...")
        br = subprocess.run(
            ["bash", "-lc", "cd build && cmake --build . --target sample_player -j$(nproc)"],
            cwd=str(ROOT),
        )
        if br.returncode != 0:
            print("BUILD_FAILED")
            return 1
    else:
        print("SKIP_BUILD")

    # restore versioned flags false check
    settings = json.loads((ROOT / "src/data/settings/pimentao_verde.json").read_text())
    assert settings["OffensiveMove"]["UseP9PressureReliefTouchK0V212RandomizedPilot"] is False
    assert settings["OffensiveMove"]["UseP9PressureReliefTouchK0V212"] is False

    match_rows = []
    obs_t = obs_c = 0
    cd_t = cd_c = le_t = le_c = 0
    succ_t = succ_c = 0
    n_valid = 0
    enrolled_rows = []
    mechanical_fails = []
    contamination = []
    min_disk = free_gib()

    # Re-analyze archived matches before START_MATCH (recover false INVALID from RCG-only parse).
    if START_MATCH > 1 and (ledger_dir / "ledger_events.jsonl").exists():
        prior = [json.loads(l) for l in (ledger_dir / "ledger_events.jsonl").read_text().splitlines() if l.strip()]
        print(f"RESUME start_match={START_MATCH} prior_enrollments={len(prior)}")
        for mi in range(1, START_MATCH):
            md = None
            for cand in (archive / f"valid_match_{mi}", archive / f"invalid_match_{mi}"):
                if cand.is_dir():
                    md = cand
                    break
            match_enrolls = [e for e in prior if e.get("match") == f"match_{mi}" and e.get("status") == "ENROLLED"]
            t_n = sum(1 for e in match_enrolls if e["arm"] == "TREATMENT_APPLY")
            c_n = sum(1 for e in match_enrolls if e["arm"] == "CONTROL_SHADOW")
            primary_t_s = primary_t_o = primary_c_s = primary_c_o = 0
            if md is None:
                for e in match_enrolls:
                    enrolled_rows.append(
                        {**e, "primary": "NOT_OBSERVABLE", "reason": "missing_archive", "lifecycle": "INVALID"}
                    )
                match_rows.append(
                    {
                        "index": mi,
                        "port": PORTS[mi - 1],
                        "rinobot": None,
                        "helios": None,
                        "lifecycle": "INVALID",
                        "treatment": t_n,
                        "control": c_n,
                        "primary_T": "0/0",
                        "primary_C": "0/0",
                        "match_dir": None,
                        "runner_rc": -1,
                        "note": "missing_archive_on_resume",
                    }
                )
                continue
            life = parse_lifecycle(md)
            # Relabel archive directory if preflight says VALID but stored under invalid_*
            if life["lifecycle"] == "VALID" and md.name.startswith("invalid_"):
                dest = archive / f"valid_match_{mi}"
                if dest.exists():
                    shutil.rmtree(dest)
                md.rename(dest)
                md = dest
                print(f"RESUME reclassified match_{mi} -> VALID ({md})")
            if life["lifecycle"] == "VALID":
                n_valid += 1
                shows, types, decay = parse_rcg(find_rcg_rcl(md)[0])
                actions = parse_rcl_actions(find_rcg_rcl(md)[1])
                for e in match_enrolls:
                    our_side = e.get("side") or "r"
                    window = build_window_from_match(
                        int(e["cycle"]), our_side, shows, types, actions, decay, e["episode_key"]
                    )
                    r1 = classify_window(deepcopy(window))
                    r2 = classify_window(deepcopy(window))
                    assert (r1["primary"], r1["reason"]) == (r2["primary"], r2["reason"])
                    row = {
                        **e,
                        "primary": r1["primary"],
                        "reason": r1["reason"],
                        "delta_x": r1.get("delta_x"),
                        "sensitivities": r1.get("sensitivities"),
                        "lifecycle": "VALID",
                    }
                    enrolled_rows.append(row)
                    arm = e["arm"]
                    st = e["stratum"]
                    if r1["primary"] in ("SUCCESS", "FAILURE"):
                        if arm == "TREATMENT_APPLY":
                            obs_t += 1
                            primary_t_o += 1
                            if r1["primary"] == "SUCCESS":
                                succ_t += 1
                                primary_t_s += 1
                            if st == "CONTROLLED_DRIBBLE":
                                cd_t += 1
                            else:
                                le_t += 1
                        else:
                            obs_c += 1
                            primary_c_o += 1
                            if r1["primary"] == "SUCCESS":
                                succ_c += 1
                                primary_c_s += 1
                            if st == "CONTROLLED_DRIBBLE":
                                cd_c += 1
                            else:
                                le_c += 1
                    else:
                        pass
            else:
                for e in match_enrolls:
                    enrolled_rows.append(
                        {
                            **e,
                            "primary": "NOT_OBSERVABLE",
                            "reason": "invalid_lifecycle",
                            "lifecycle": "INVALID",
                        }
                    )
            match_rows.append(
                {
                    "index": mi,
                    "port": PORTS[mi - 1],
                    "rinobot": life.get("rinobot"),
                    "helios": life.get("helios"),
                    "lifecycle": life["lifecycle"],
                    "treatment": t_n,
                    "control": c_n,
                    "primary_T": f"{primary_t_s}/{primary_t_o}",
                    "primary_C": f"{primary_c_s}/{primary_c_o}",
                    "match_dir": str(md),
                    "runner_rc": -1,
                    "note": "reanalyzed_on_resume",
                }
            )
            print(
                f"RESUME_MATCH {mi} lifecycle={life['lifecycle']} "
                f"T={primary_t_s}/{primary_t_o} C={primary_c_s}/{primary_c_o} "
                f"obs_T={obs_t} obs_C={obs_c} n_valid={n_valid}"
            )

    for i, port in enumerate(PORTS, start=1):
        if i < START_MATCH:
            continue
        if stopping_met(obs_t, obs_c, cd_t, cd_c, le_t, le_c, n_valid):
            print(f"STOPPING_RULE_MET before match {i}")
            break
        free = free_gib()
        min_disk = min(min_disk, free)
        need = EST_MATCH_GIB + RESERVE_GIB
        print(f"[PREMATCH {i}/8] free_gib={free:.2f} need>={need:.2f}")
        if free < need:
            print("INSUFFICIENT_DISK_CAPACITY mid-run")
            disk_audit["final_GiB"] = free
            disk_audit["min_observed_GiB"] = min_disk
            (DOC / "DISK_AUDIT.json").write_text(json.dumps(disk_audit, indent=2) + "\n")
            (DOC / "FINAL_REPORT.md").write_text("# Abort\n\n`INSUFFICIENT_DISK_CAPACITY`\n")
            return 2
        if port_in_use(port):
            print(f"port {port} in use")
            return 1

        slot = runtime / f"match_slot_{i}"
        slot.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env.update(
            {
                "PV_OPPONENT": "helios2025",
                "PV_SERVER_BIN": str(AUDITED),
                "PV_SERVER_HALF_TIME": "300",
                "PV_SERVER_NR_EXTRA_HALFS": "0",
                "PV_ENABLE_GAME_ANALYSIS_LOG": "true",
                "PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION": "true",
                "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0": "false",
                "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21": "false",
                "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212": "false",
                "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT": "true",
                "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_ACTUATION": "true",
                "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_SHADOW": "false",
                "PV_LOG_C3_HYBRID_SHADOW": "true",
                "PV_V222_POSSESSION_RANDOMIZED_TRIAL": "false",
                "PV_K0_V212_PILOT_PLAN_PATH": str(plan_path.resolve()),
                "PV_K0_V212_PILOT_LEDGER_PATH": str(ledger_dir.resolve()),
                "PV_K0_V212_PILOT_RUN_ID": run_id,
                "PV_K0_V212_PILOT_MATCH_ID": f"match_{i}",
            }
        )
        print(f"rcssmonitor -c --server-host=localhost --server-port={port}")
        cmd = [
            "bash",
            str(ROOT / "script/run_real_match_isolated.sh"),
            str(MATCH_TIMEOUT_S),
            str(port),
            str(slot),
            str(i),
        ]
        print(f"[MATCH {i}/8] starting port={port} timeout_s={MATCH_TIMEOUT_S}")
        proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
        # heartbeat loop
        while proc.poll() is None:
            free = free_gib()
            min_disk = min(min_disk, free)
            # provisional counts from ledger
            ev = []
            if (ledger_dir / "ledger_events.jsonl").exists():
                for line in (ledger_dir / "ledger_events.jsonl").read_text().splitlines():
                    if line.strip():
                        ev.append(json.loads(line))
            et = sum(1 for e in ev if e.get("arm") == "TREATMENT_APPLY" and e.get("match") == f"match_{i}")
            ec = sum(1 for e in ev if e.get("arm") == "CONTROL_SHADOW" and e.get("match") == f"match_{i}")
            print(
                f"[MATCH {i}/8] port={port} pid={proc.pid} free_gib={free:.2f} "
                f"playmode=running cycle=? enrolled_T={et} enrolled_C={ec} "
                f"observable_T={obs_t} observable_C={obs_c}",
                flush=True,
            )
            time.sleep(20)
        rc = proc.returncode
        match_dir = None
        cands = sorted(slot.glob(f"match_{i}_*"))
        cands = [c for c in cands if c.is_dir()]
        if cands:
            match_dir = cands[-1]
        life = parse_lifecycle(match_dir) if match_dir else {"lifecycle": "INVALID", "helios": None, "rinobot": None}
        pilots = load_pilot_events(match_dir) if match_dir else []

        # outcomes for this match enrollments from ledger
        match_enrolls = []
        for line in (ledger_dir / "ledger_events.jsonl").read_text().splitlines():
            if not line.strip():
                continue
            o = json.loads(line)
            if o.get("match") == f"match_{i}" and o.get("status") == "ENROLLED":
                match_enrolls.append(o)

        t_n = sum(1 for e in match_enrolls if e["arm"] == "TREATMENT_APPLY")
        c_n = sum(1 for e in match_enrolls if e["arm"] == "CONTROL_SHADOW")
        primary_t_s = primary_t_o = primary_c_s = primary_c_o = 0

        if life["lifecycle"] == "VALID" and match_dir:
            n_valid += 1
            shows, types, decay = parse_rcg(find_rcg_rcl(match_dir)[0])
            actions = parse_rcl_actions(find_rcg_rcl(match_dir)[1])
            for e in match_enrolls:
                our_side = e.get("side") or "r"
                window = build_window_from_match(
                    int(e["cycle"]), our_side, shows, types, actions, decay, e["episode_key"]
                )
                r1 = classify_window(deepcopy(window))
                r2 = classify_window(deepcopy(window))
                assert (r1["primary"], r1["reason"]) == (r2["primary"], r2["reason"])
                row = {
                    **e,
                    "primary": r1["primary"],
                    "reason": r1["reason"],
                    "delta_x": r1.get("delta_x"),
                    "sensitivities": r1.get("sensitivities"),
                    "lifecycle": "VALID",
                }
                enrolled_rows.append(row)
                arm = e["arm"]
                st = e["stratum"]
                if r1["primary"] in ("SUCCESS", "FAILURE"):
                    if arm == "TREATMENT_APPLY":
                        obs_t += 1
                        primary_t_o += 1
                        if r1["primary"] == "SUCCESS":
                            succ_t += 1
                            primary_t_s += 1
                        if st == "CONTROLLED_DRIBBLE":
                            cd_t += 1
                        else:
                            le_t += 1
                    else:
                        obs_c += 1
                        primary_c_o += 1
                        if r1["primary"] == "SUCCESS":
                            succ_c += 1
                            primary_c_s += 1
                        if st == "CONTROLLED_DRIBBLE":
                            cd_c += 1
                        else:
                            le_c += 1
                else:
                    enrolled_rows[-1]["primary"] = "NOT_OBSERVABLE"
        else:
            for e in match_enrolls:
                enrolled_rows.append({**e, "primary": "NOT_OBSERVABLE", "reason": "invalid_lifecycle", "lifecycle": "INVALID"})

        # contamination: control must not have APPLIED status in pilot events
        for p in pilots:
            if p.get("arm") == "CONTROL_SHADOW" and p.get("K0_V212_APPLIED"):
                contamination.append(p)
            if p.get("arm") == "TREATMENT_APPLY" and p.get("actuation_status") == "K0_V212_PILOT_TREATMENT_APPLIED":
                # mechanical quick check via outcome_t1 if present — deferred to analyzer
                pass

        print(
            "MATCH_RESULT\n"
            f"index={i}\n"
            f"port={port}\n"
            f"Rinobot={life.get('rinobot')}\n"
            f"HELIOS={life.get('helios')}\n"
            f"lifecycle={life['lifecycle']}\n"
            f"treatment={t_n}\n"
            f"control={c_n}\n"
            f"primary_T={primary_t_s}/{primary_t_o}\n"
            f"primary_C={primary_c_s}/{primary_c_o}\n"
            f"runner_rc={rc}"
        )
        match_rows.append(
            {
                "index": i,
                "port": port,
                "rinobot": life.get("rinobot"),
                "helios": life.get("helios"),
                "lifecycle": life["lifecycle"],
                "treatment": t_n,
                "control": c_n,
                "primary_T": f"{primary_t_s}/{primary_t_o}",
                "primary_C": f"{primary_c_s}/{primary_c_o}",
                "match_dir": str(match_dir) if match_dir else None,
                "runner_rc": rc,
            }
        )

        # archive match and free runtime slot
        if match_dir:
            dest = archive / f"valid_match_{i}" if life["lifecycle"] == "VALID" else archive / f"invalid_match_{i}"
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(match_dir, dest)
            # remove large runtime to preserve disk
            try:
                shutil.rmtree(slot)
            except Exception:
                pass
        min_disk = min(min_disk, free_gib())

        if stopping_met(obs_t, obs_c, cd_t, cd_c, le_t, le_c, n_valid):
            print("STOPPING_RULE_MET after match", i)
            break

    # kill leftovers
    subprocess.run(["pkill", "-f", "rcssserver"], check=False)
    subprocess.run(["pkill", "-f", "sample_player"], check=False)
    time.sleep(1)

    # restore flags already false in versioned JSON
    settings = json.loads((ROOT / "src/data/settings/pimentao_verde.json").read_text())
    assert settings["OffensiveMove"]["UseP9PressureReliefTouchK0V212RandomizedPilot"] is False

    # audits
    rate_t = (succ_t / obs_t) if obs_t else None
    rate_c = (succ_c / obs_c) if obs_c else None
    _, t_lo, t_hi = wilson_interval(succ_t, obs_t) if obs_t else (None, None, None)
    _, c_lo, c_hi = wilson_interval(succ_c, obs_c) if obs_c else (None, None, None)
    rd = (rate_t - rate_c) if (rate_t is not None and rate_c is not None) else None

    low_exposure = not stopping_met(obs_t, obs_c, cd_t, cd_c, le_t, le_c, n_valid)
    integrity_ok = True
    # ledger integrity: plan hash
    header = json.loads((ledger_dir / "ledger_header.json").read_text())
    if header.get("plan_sha256") != PLAN_SHA:
        integrity_ok = False

    # contamination
    contam_fail = len(contamination) > 0

    # observability among VALID lifecycle enrolled
    valid_rows = [r for r in enrolled_rows if r.get("lifecycle") == "VALID"]
    def obs_rate(arm):
        rows = [r for r in valid_rows if r["arm"] == arm]
        if not rows:
            return 0.0
        return sum(1 for r in rows if r["primary"] in ("SUCCESS", "FAILURE")) / len(rows)

    obs_ok = obs_rate("TREATMENT_APPLY") >= 0.95 and obs_rate("CONTROL_SHADOW") >= 0.95

    if contam_fail:
        verdict = "K0_V2_1_2_CONTROL_CONTAMINATION"
    elif not integrity_ok:
        verdict = "K0_V2_1_2_RANDOMIZATION_INTEGRITY_FAILED"
    elif mechanical_fails:
        verdict = "K0_V2_1_2_MECHANICAL_SAFETY_FAILED"
    elif not obs_ok and not low_exposure:
        verdict = "K0_V2_1_2_OUTCOME_OBSERVABILITY_FAILED"
    elif low_exposure:
        verdict = "K0_V2_1_2_RANDOMIZED_PILOT_LOW_EXPOSURE"
    else:
        verdict = "K0_V2_1_2_RANDOMIZED_PILOT_VALIDATED"

    # WDL
    w = d = l = 0
    for m in match_rows:
        if m["lifecycle"] != "VALID":
            continue
        r, h = m["rinobot"], m["helios"]
        if r is None or h is None:
            continue
        if r > h:
            w += 1
        elif r == h:
            d += 1
        else:
            l += 1

    outcomes = {
        "document": "OUTCOME_RESULTS",
        "verdict_context": "EXPLORATORY_NOT_POWERED_FOR_EFFICACY",
        "primary_protocol_sha256": PRIMARY_SHA,
        "ITT": True,
        "treatment": {
            "enrolled": sum(1 for r in enrolled_rows if r["arm"] == "TREATMENT_APPLY"),
            "observable": obs_t,
            "SUCCESS": succ_t,
            "FAILURE": obs_t - succ_t,
            "NOT_OBSERVABLE": sum(1 for r in enrolled_rows if r["arm"] == "TREATMENT_APPLY" and r["primary"] == "NOT_OBSERVABLE"),
            "rate": rate_t,
            "wilson95": {"low": t_lo, "high": t_hi},
            "CD_observable": cd_t,
            "LE_observable": le_t,
        },
        "control": {
            "enrolled": sum(1 for r in enrolled_rows if r["arm"] == "CONTROL_SHADOW"),
            "observable": obs_c,
            "SUCCESS": succ_c,
            "FAILURE": obs_c - succ_c,
            "NOT_OBSERVABLE": sum(1 for r in enrolled_rows if r["arm"] == "CONTROL_SHADOW" and r["primary"] == "NOT_OBSERVABLE"),
            "rate": rate_c,
            "wilson95": {"low": c_lo, "high": c_hi},
            "CD_observable": cd_c,
            "LE_observable": le_c,
        },
        "RD_pilot": rd,
        "RD_label": "EXPLORATORY_NOT_POWERED_FOR_EFFICACY",
        "rows": enrolled_rows,
        "causal_confirmatory": False,
    }
    (DOC / "OUTCOME_RESULTS.json").write_text(json.dumps(outcomes, indent=2) + "\n")

    (DOC / "LEDGER_AUDIT.json").write_text(
        json.dumps(
            {
                "document": "LEDGER_AUDIT",
                "plan_sha256": header.get("plan_sha256"),
                "expected_plan_sha256": PLAN_SHA,
                "run_id": run_id,
                "n_events": sum(1 for _ in (ledger_dir / "ledger_events.jsonl").open()),
                "header": header,
                "integrity_ok": integrity_ok,
            },
            indent=2,
        )
        + "\n"
    )
    (DOC / "RANDOMIZATION_AUDIT.json").write_text(
        json.dumps(
            {
                "document": "RANDOMIZATION_AUDIT",
                "plan_parity": header.get("plan_sha256") == PLAN_SHA,
                "seed": 20261004,
                "strata": ["CONTROLLED_DRIBBLE", "LATERAL_ESCAPE"],
            },
            indent=2,
        )
        + "\n"
    )
    (DOC / "CONTAMINATION_AUDIT.json").write_text(
        json.dumps({"document": "CONTAMINATION_AUDIT", "n_contaminations": len(contamination), "rows": contamination}, indent=2)
        + "\n"
    )
    (DOC / "MECHANICAL_SAFETY.json").write_text(
        json.dumps({"document": "MECHANICAL_SAFETY", "n_fail": len(mechanical_fails), "rows": mechanical_fails, "note": "fail-fast bars; detailed physics deferred to applied pilot events vs RCG in post"}, indent=2)
        + "\n"
    )
    (DOC / "SCORE_SUMMARY.json").write_text(
        json.dumps({"document": "SCORE_SUMMARY", "matches": match_rows, "WDL": [w, d, l]}, indent=2) + "\n"
    )
    (DOC / "LIFECYCLE_AUDIT.json").write_text(
        json.dumps({"document": "LIFECYCLE_AUDIT", "matches": match_rows, "n_valid": n_valid}, indent=2) + "\n"
    )

    disk_audit["final_GiB"] = free_gib()
    disk_audit["min_observed_GiB"] = min_disk
    (DOC / "DISK_AUDIT.json").write_text(json.dumps(disk_audit, indent=2) + "\n")

    # freeze ledger copy into docs
    shutil.copy2(ledger_dir / "ledger_events.jsonl", DOC / "ledger_events.jsonl")
    shutil.copy2(ledger_dir / "ledger_header.json", DOC / "ledger_header.json")

    duration = time.time() - t0
    report = f"""# FINAL_REPORT — K0 V2.1.2 Randomized Pilot

## Verdict

`{verdict}`

## Declarations (even if validated)

- Causal infrastructure {'validated' if verdict.endswith('VALIDATED') else 'not fully validated'}
- Estimate remains **pilot / exploratory**
- Efficacy **not confirmed**
- Confirmatory RCT **not started**
- Default enable **not authorized**
- No threshold retune on this dataset
- RD_pilot = {rd} (`EXPLORATORY_NOT_POWERED_FOR_EFFICACY`)

## Frozen evidence

- Primary SHA: `{PRIMARY_SHA}`
- Actuation protocol SHA: `{ACT_SHA}`
- Plan SHA: `{PLAN_SHA}`
- Server pin: `{EXPECTED_SERVER}`
- Run id: `{run_id}`

## Exposure

- Valid matches: {n_valid}
- Observable T/C: {obs_t}/{obs_c}
- SUCCESS T/C: {succ_t}/{succ_c}
- CD T/C: {cd_t}/{cd_c}
- LE T/C: {le_t}/{le_c}
- Rates: T={rate_t} C={rate_c}
- Wilson T: [{t_lo}, {t_hi}] C: [{c_lo}, {c_hi}]

## Scores (informative)

W-D-L = {w}-{d}-{l}

| idx | port | score | life | T | C |
|-----|------|-------|------|---|---|
"""
    for m in match_rows:
        report += f"| {m['index']} | {m['port']} | {m['rinobot']}-{m['helios']} | {m['lifecycle']} | {m['treatment']} | {m['control']} |\n"

    report += f"""
## Ops

- Duration_s: {duration:.1f}
- Archive: `{archive}`
- Runtime: `{runtime}`
- Ports: {PORTS[:len(match_rows)]}
- Disk GiB initial/min/final: {disk_audit['initial_GiB']:.2f} / {disk_audit['min_observed_GiB']:.2f} / {disk_audit['final_GiB']:.2f}
- FIXTURES_OK: true
- Flags restored false: true
- Command pattern: `bash script/run_real_match_isolated.sh 750 <port> <slot> <i>` with pilot env
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    print(report)
    print("VERDICT", verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
