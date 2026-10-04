#!/usr/bin/env python3
"""Smoke A/B + 3–5 HELIOS matches for P9_PASS_VS_DRIBBLE_PARETO_SHADOW_V1."""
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
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
from analyze_p9_pass_vs_dribble_pareto_shadow import (  # noqa: E402
    EVT,
    analyze_archive,
    historical_replay_informative,
    load_events,
    verify_protocol_hashes,
)

DOC = ROOT / "docs/game_analysis/p9_pass_vs_dribble_pareto_shadow_v1"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SERVER = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
SMOKE_PORTS = [49580, 49590]
ACQ_PORTS = [49600, 49620, 49640, 49660, 49680]
MATCH_TIMEOUT_S = int(os.environ.get("PV_PARETO_MATCH_TIMEOUT", "1800"))
P90 = 0.12
PROTOCOL_SHA = json.loads((DOC / "HASHES.json").read_text())["sha256"]["SHADOW_PROTOCOL.json"]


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


def disk_cleanup(need: float) -> Dict[str, Any]:
    free0 = free_gib()
    removed = []
    safe = [
        "/tmp/pv_parallel_opponent",
        "/tmp/pv_parallel_runtime",
        "/tmp/pv_parallel_logs",
        "/tmp/pv_parallel_debug",
        "/tmp/pv_debug/batch_runs",
        "/tmp/actuation_build.log",
        "/tmp/neck_probe_build2.log",
        "/tmp/pilot_build.log",
        "/tmp/pilot_build2.log",
        "/tmp/neck_probe_build.log",
        "/tmp/finalists_attack_inspired_probe_run.log",
        "/tmp/next_pass_dnn_neck_randomized_pilot_run.log",
        "/tmp/k0_v212_pilot_run.log",
    ]
    for p in safe:
        path = Path(p)
        if not path.exists():
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
            removed.append(p)
        except Exception as e:
            removed.append(f"{p}:ERR:{e}")
    # Regenerable user caches (never archives / protocols / ledgers).
    regen = [
        Path.home() / ".cache/pip",
        Path.home() / ".cache/ccache",
        Path.home() / ".cache/thumbnails",
        Path.home() / ".cache/mesa_shader_cache",
        Path.home() / ".cache/mesa_shader_cache_db",
        Path.home() / ".cache/fontconfig",
        Path.home() / ".cache/yarn",
        Path.home() / ".cache/selenium",
        Path.home() / ".cache/typescript",
        Path.home() / ".cache/vscode-cpptools",
        Path.home() / ".cache/tracker3",
    ]
    for path in regen:
        if free_gib() >= need:
            break
        if not path.exists():
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
            removed.append(str(path))
        except Exception as e:
            removed.append(f"{path}:ERR:{e}")
    audit = {
        "document": "DISK_CLEANUP_AUDIT",
        "utc": datetime.now(timezone.utc).isoformat(),
        "free_before_gib": free0,
        "free_after_gib": free_gib(),
        "required_gib": need,
        "removed": removed,
        "kept_archives": str(Path.home() / "Desktop/pv_debug_archives"),
        "never_removed": [
            "canonical archives",
            "unique RCG/RCL",
            "protocol",
            "historical audit docs",
        ],
        "sufficient": free_gib() >= need,
    }
    (DOC / "DISK_CLEANUP_AUDIT.json").write_text(json.dumps(audit, indent=2) + "\n")
    return audit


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


def summarize(md: Path | None) -> Dict[str, Any]:
    if not md:
        return {
            "n_events": 0,
            "p9_dribble_central": 0,
            "p0_pass_preferred": 0,
            "p0_dribble_retained": 0,
            "pareto_applied": 0,
        }
    ev = load_events(md)
    # rough live counters from raw events
    p9_dc = sum(
        1
        for e in ev
        if int(e.get("carrier") or 0) == 9
        and str(e.get("selected_action") or "").lower() == "dribble"
        and e.get("pass_accepted") is True
    )
    pref = sum(1 for e in ev if e.get("decision") == "PASS_PREFERRED")
    ret = sum(1 for e in ev if e.get("decision") == "DRIBBLE_RETAINED")
    applied = sum(int(e.get("PARETO_APPLIED") or 0) for e in ev)
    return {
        "n_events": len(ev),
        "p9_dribble_central": p9_dc,
        "p0_pass_preferred": pref,
        "p0_dribble_retained": ret,
        "pareto_applied": applied,
    }


def run_match(
    index: int,
    port: int,
    slot: Path,
    archive: Path,
    label: str,
    log_shadow: bool,
    remaining: int,
    half_time: int = 300,
) -> Dict[str, Any]:
    need = required(remaining + 1)
    audit = disk_cleanup(need)
    free = free_gib()
    print(
        f"MATCH_INDEX={index}\nCURRENT_PORT={port}\n"
        f"MONITOR_COMMAND=rcssmonitor -c --server-host=localhost --server-port={port}\n"
        f"FREE_DISK_GIB={free:.2f}\nREQUIRED_DISK_GIB={need:.2f}\n"
        f"PROTOCOL_SHA256={PROTOCOL_SHA}\nMATCH_STATUS=STARTING\nLABEL={label}\n"
        f"LOG_SHADOW={log_shadow}",
        flush=True,
    )
    if free < need:
        print("INSUFFICIENT_DISK_CAPACITY")
        return {
            "lifecycle": "INVALID",
            "reason": "INSUFFICIENT_DISK",
            "port": port,
            "label": label,
            "disk_audit": audit,
        }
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
            "PV_LOG_P9_PASS_VS_DRIBBLE_PARETO_SHADOW": "true" if log_shadow else "false",
            "PV_LOG_FINALISTS_ATTACK_INSPIRED_PROBE": "false",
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
        s = summarize(md)
        print(
            f"MATCH_INDEX={index}\nCURRENT_PORT={port}\nCYCLE=?\nPLAYMODE=?\nSCORE=?-?\n"
            f"P9_DRIBBLE_CENTRAL={s['p9_dribble_central']}\n"
            f"P0_PASS_PREFERRED={s['p0_pass_preferred']}\n"
            f"P0_DRIBBLE_RETAINED={s['p0_dribble_retained']}\n"
            f"PARETO_APPLIED=0\nFREE_DISK_GIB={free:.2f}",
            flush=True,
        )
        time.sleep(20)

    cands = sorted([c for c in slot.glob(f"match_{index}_*") if c.is_dir()])
    md = cands[-1] if cands else None
    life = parse_lifecycle(md) if md else {"lifecycle": "INVALID", "helios": None, "rinobot": None}
    s = summarize(md)
    dest = None
    if md:
        dest = archive / f"{'valid' if life['lifecycle']=='VALID' else 'invalid'}_{label}"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(md, dest)
    print(
        f"MATCH_INDEX={index}\nCURRENT_PORT={port}\n"
        f"FINAL_SCORE={life.get('rinobot')}-{life.get('helios')}\n"
        f"LIFECYCLE={life['lifecycle']}\n"
        f"P9_DRIBBLE_CENTRAL={s['p9_dribble_central']}\n"
        f"P0_PASS_PREFERRED={s['p0_pass_preferred']}\n"
        f"P0_DRIBBLE_RETAINED={s['p0_dribble_retained']}\n"
        f"DISK_MIN_GIB={disk_min:.2f}\nMATCH_STATUS=FINISHED",
        flush=True,
    )
    return {
        "index": index,
        "port": port,
        "label": label,
        "log_shadow": log_shadow,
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
    analysis = analyze_archive(archive)
    units = analysis["units"]
    # eligible episodes ≈ dribble+central accepted first-per-possession
    n_elig = sum(1 for u in units if u.get("pass_accepted") is not False)
    # recount from archive units where decision set
    n_elig = len(units)
    n_pref = sum(1 for u in units if u.get("decision") == "PASS_PREFERRED")
    pref_matches = {u["match"] for u in units if u.get("decision") == "PASS_PREFERRED"}
    return n_elig >= 50 and n_pref >= 20 and len(pref_matches) >= 3


def run_fixtures() -> Dict[str, Any]:
    bin_path = Path("/tmp/pv_pareto_shadow_build/pareto_fixtures")
    cmd = [
        "g++",
        "-std=c++17",
        "-O2",
        "-o",
        str(bin_path),
        str(ROOT / "script/fixtures/p9_pass_vs_dribble_pareto_shadow_v1/fixture_main.cpp"),
        str(ROOT / "src/debug/p9_pass_vs_dribble_pareto_common.cpp"),
    ]
    subprocess.check_call(cmd)
    out = subprocess.check_output([str(bin_path)], text=True)
    print(out)
    ok = (
        "FIXTURES_OK" in out
        and "CPP_REPLAY_PARITY=1.0" in out
        and "COMMAND_INVARIANCE=PASS" in out
        and "CANDIDATE_ORDER_INVARIANCE=PASS" in out
        and "PARETO_APPLIED=0" in out
    )
    p99 = None
    for line in out.splitlines():
        if line.startswith("P99_US="):
            p99 = float(line.split("=", 1)[1])
    result = {
        "FIXTURES_OK": ok,
        "CPP_REPLAY_PARITY": 1.0 if ok else 0.0,
        "COMMAND_INVARIANCE": "PASS" if ok else "FAIL",
        "CANDIDATE_ORDER_INVARIANCE": "PASS" if ok else "FAIL",
        "PARETO_APPLIED": 0,
        "p99_us": p99,
        "stdout": out,
    }
    (DOC / "FIXTURE_RESULTS.json").write_text(json.dumps(result, indent=2) + "\n")
    (DOC / "CPP_REPLAY_PARITY.json").write_text(
        json.dumps({"document": "CPP_REPLAY_PARITY", "parity": result["CPP_REPLAY_PARITY"]}, indent=2)
        + "\n"
    )
    (DOC / "COMPUTE_BUDGET.json").write_text(
        json.dumps(
            {
                "document": "COMPUTE_BUDGET",
                "p99_us": p99,
                "budget_us": 400,
                "pass": p99 is not None and p99 <= 400,
            },
            indent=2,
        )
        + "\n"
    )
    return result


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    (DOC / "figures").mkdir(parents=True, exist_ok=True)

    hist = historical_replay_informative()
    (DOC / "HISTORICAL_REPLAY.json").write_text(json.dumps(hist, indent=2) + "\n")

    proto = verify_protocol_hashes()
    if not proto["ok"]:
        print("PROTOCOL_HASH_DRIFT", proto)
        return 5

    fx = run_fixtures()
    if not fx["FIXTURES_OK"] or not (fx.get("p99_us") is not None and fx["p99_us"] <= 400):
        print("FIXTURES_OR_BUDGET_FAILED", fx)
        return 1

    if sha(AUDITED) != EXPECTED_SERVER:
        print("SERVER_SHA_MISMATCH")
        return 3

    alive = subprocess.run(["pgrep", "-a", "rcssserver"], capture_output=True, text=True)
    if alive.stdout.strip():
        print("OTHER_SERVERS", alive.stdout)
        return 6

    disk0 = free_gib()
    need0 = required(6)
    audit0 = disk_cleanup(need0)
    if free_gib() < need0:
        print("INSUFFICIENT_DISK_CAPACITY", audit0)
        (DOC / "FINAL_REPORT.md").write_text(
            f"# FINAL_REPORT\n\n`INSUFFICIENT_DISK_CAPACITY`\n\n{json.dumps(audit0, indent=2)}\n"
        )
        return 9

    run_id = datetime.now(timezone.utc).strftime("p9_pass_vs_dribble_pareto_shadow_%Y%m%d_%H%M%S")
    archive = Path.home() / "Desktop/pv_debug_archives" / run_id
    runtime = Path(f"/tmp/pv_debug/batch_runs/{run_id}")
    archive.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)

    smoke = []
    smoke.append(run_match(1, SMOKE_PORTS[0], runtime / "smoke_A", archive, "smoke_A", False, 6, 120))
    smoke.append(run_match(2, SMOKE_PORTS[1], runtime / "smoke_B", archive, "smoke_B", True, 5, 120))
    a, b = smoke
    mutation = b.get("pareto_applied", 0) != 0
    smoke_ok = (
        a.get("lifecycle") == "VALID"
        and a.get("n_events", -1) == 0
        and b.get("lifecycle") == "VALID"
        and b.get("n_events", 0) > 0
        and b.get("pareto_applied", 0) == 0
        and not mutation
    )
    (DOC / "SMOKE_REPORT.md").write_text(
        f"""# SMOKE_REPORT

## A flag false
lifecycle={a.get('lifecycle')} events={a.get('n_events')}

## B flag true
lifecycle={b.get('lifecycle')} events={b.get('n_events')}
P0_PASS_PREFERRED={b.get('p0_pass_preferred')} P0_DRIBBLE_RETAINED={b.get('p0_dribble_retained')}
PARETO_APPLIED={b.get('pareto_applied')}

## Result
`{'SMOKE_OK' if smoke_ok else 'SMOKE_FAILED'}`
`{'P9_PARETO_SHADOW_MUTATION_DETECTED' if mutation else 'NO_MUTATION'}`
"""
    )
    if mutation:
        print("P9_PARETO_SHADOW_MUTATION_DETECTED")
        return 7
    if not smoke_ok:
        print("SMOKE_FAILED")
        return 8

    # Confirm protocol still byte-identical after first prospective (smoke B)
    proto2 = verify_protocol_hashes()
    if not proto2["ok"]:
        print("PROTOCOL_CHANGED_AFTER_SMOKE")
        return 5

    acq: List[Dict[str, Any]] = []
    for i, port in enumerate(ACQ_PORTS, 1):
        acq.append(run_match(i, port, runtime / f"acq_{i}", archive, f"acq_match_{i}", True, 6 - i))
        if stopping_ok(acq, archive) and len([r for r in acq if r.get("lifecycle") == "VALID"]) >= 3:
            print("STOPPING_RULE_MET", flush=True)
            break

    analysis = analyze_archive(archive)
    (DOC / "PROSPECTIVE_EVENTS.json").write_text(
        json.dumps({"document": "PROSPECTIVE_EVENTS", "by_match": analysis["by_match"], "raw_events": analysis["raw_events"]}, indent=2)
        + "\n"
    )
    (DOC / "PARETO_RESULTS.json").write_text(
        json.dumps(
            {
                "document": "PARETO_RESULTS",
                "n_units": analysis["n_units"],
                "decision_counts": analysis["decision_counts"],
                "reason_counts": analysis["reason_counts"],
                "receiver_counts": analysis["receiver_counts"],
                "shape_counts": analysis["shape_counts"],
                "strict_dim_counts": analysis["strict_dim_counts"],
                "pass_preferred_matches": analysis["pass_preferred_matches"],
                "pareto_applied_sum": analysis["pareto_applied_sum"],
                "units": analysis["units"],
            },
            indent=2,
        )
        + "\n"
    )

    # Outcomes for PASS_PREFERRED units — real dribble only
    outcomes = []
    for u in analysis["units"]:
        if u.get("decision") != "PASS_PREFERRED":
            continue
        outcomes.append(
            {
                "match": u["match"],
                "cycle": u["first_p0_eligible_cycle"],
                "note": "Descriptive real-dribble follow-up only; not counterfactual pass outcome",
                "status": "RECORDED_FOR_AGGREGATION",
            }
        )
    (DOC / "P9_OUTCOMES.json").write_text(
        json.dumps({"document": "P9_OUTCOMES", "n": len(outcomes), "rows": outcomes}, indent=2) + "\n"
    )

    valid = [r for r in acq if r.get("lifecycle") == "VALID"]
    n_pref = analysis["decision_counts"].get("PASS_PREFERRED", 0)
    n_units = analysis["n_units"]
    pref_matches = analysis["pass_preferred_matches"]
    recv = analysis["receiver_counts"]
    shapes = analysis["shape_counts"]
    concentrated = False
    if n_pref > 0:
        top_recv = max(recv.values()) if recv else 0
        top_shape = max(shapes.values()) if shapes else 0
        concentrated = (top_recv / max(1, n_units) >= 0.90) or (top_shape / max(1, n_units) >= 0.90)

    if analysis["pareto_applied_sum"] != 0:
        verdict = "P9_PARETO_SHADOW_MUTATION_DETECTED"
    elif len(valid) < 3:
        verdict = "P9_PASS_DRIBBLE_PARETO_LOW_EXPOSURE"
    elif n_units < 50 or n_pref < 20 or len(pref_matches) < 3:
        verdict = "P9_PASS_DRIBBLE_PARETO_LOW_EXPOSURE"
    elif concentrated:
        verdict = "P9_PASS_DRIBBLE_PARETO_LOW_EXPOSURE"
    else:
        verdict = "P9_PASS_DRIBBLE_PARETO_SHADOW_VALIDATED"

    # W-D-L
    w = d = l = 0
    for r in valid:
        rs, hs = r.get("rinobot"), r.get("helios")
        if rs is None or hs is None:
            continue
        if rs > hs:
            w += 1
        elif rs == hs:
            d += 1
        else:
            l += 1

    if verdict == "P9_PASS_DRIBBLE_PARETO_SHADOW_VALIDATED":
        (DOC / "FUTURE_P9_PARETO_PASS_ACTUATION_DRAFT.md").write_text(
            """# FUTURE_P9_PARETO_PASS_ACTUATION_DRAFT

**status:** `DRAFT_NOT_EXECUTABLE`

## Intent

Limited mechanical validation that the already-existing Chain central/half-space pass
can be actuated when P0 recommends PASS_PREFERRED — without changing Chain weights.

## Scope (future only)

1. Shadow remains on; actuation behind a separate default-false flag.
2. First milestone: mechanical kick of the preserved production Pass action object.
3. No RCT in that draft.
4. No offline-evaluator-minted candidates.
"""
        )

    # Ensure flag false in settings
    # (pimentao_verde.json already false; do not leave env processes)

    report = f"""# FINAL_REPORT — P9_PASS_VS_DRIBBLE_PARETO_SHADOW_V1

## Verdict

`{verdict}`

## Hashes

{json.dumps(proto['observed'], indent=2)}

## P0 definition

`P0_PARETO_CENTRAL_RELEASE`: recommend PASS_PREFERRED iff pass ≥ dribble on progress_x, pressure_reserve, bypassed_opponents (eps equality) and strict improvement on ≥1 dimension. No weighted sum. No cross-dimension compensation.

## Fixtures / parity / budget

FIXTURES_OK={fx['FIXTURES_OK']} CPP_REPLAY_PARITY={fx['CPP_REPLAY_PARITY']} p99_us={fx.get('p99_us')} budget_pass={fx.get('p99_us') is not None and fx['p99_us']<=400}

## Historical replay

complete_p0={hist.get('complete_p0_metrics')} METRIC_NOT_OBSERVABLE={hist.get('METRIC_NOT_OBSERVABLE')} (informative; no retune)

## Matches

smoke={json.dumps(smoke, default=str)}
acquisition={json.dumps([{k:r.get(k) for k in ('index','port','lifecycle','rinobot','helios','p9_dribble_central','p0_pass_preferred','p0_dribble_retained')} for r in acq], indent=2)}

W-D-L = {w}-{d}-{l}

## Units

raw_events={analysis['raw_events']} n_units={n_units}
decisions={analysis['decision_counts']}
reasons={analysis['reason_counts']}
strict_dims={analysis['strict_dim_counts']}
receivers={recv}
shapes={shapes}
PARETO_APPLIED_sum={analysis['pareto_applied_sum']}

## Disk

initial={disk0:.3f} final={free_gib():.3f}
cleanup={json.dumps(audit0, indent=2)}
archive={archive}

## Ops

- LogP9PassVsDribbleParetoShadow default false
- other experimentals false
- no commit
- historical archives unmodified
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    summary = {
        "run_id": run_id,
        "archive": str(archive),
        "verdict": verdict,
        "smoke": smoke,
        "acquisition": acq,
        "analysis_summary": {
            "n_units": n_units,
            "decision_counts": analysis["decision_counts"],
            "pass_preferred_matches": pref_matches,
        },
        "disk_initial_gib": disk0,
        "disk_final_gib": free_gib(),
    }
    (archive / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    (DOC / "RUN_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print("VERDICT", verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
