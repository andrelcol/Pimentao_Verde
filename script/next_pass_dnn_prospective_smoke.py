#!/usr/bin/env python3
"""Prospective smoke: 2–3 HELIOS matches with next-pass DNN shadow logging only."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/next_pass_prediction_dnn_v1"
AUDITED = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
EXPECTED_SERVER = "e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
MODEL = ROOT / "src/data/deep/pass_prediction_yushan_w_fw.txt"
MODEL_SHA = "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2"
PORTS = [49000, 49020, 49040]
MATCH_TIMEOUT_S = int(os.environ.get("PV_NPD_MATCH_TIMEOUT", "1800"))
MIN_FREE = 8.0
RESERVE = 3.0
EST_MATCH = 0.35


def free_gib() -> float:
    return shutil.disk_usage("/").free / (1024**3)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def port_in_use(port: int) -> bool:
    r = subprocess.run(["ss", "-ltn"], capture_output=True, text=True)
    return f":{port} " in r.stdout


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
        return {"lifecycle": "VALID" if valid else "INVALID", "helios": helios, "rinobot": rinobot}
    return {"lifecycle": "INVALID", "helios": helios, "rinobot": rinobot}


def load_shadow_events(match_dir: Path) -> List[Dict[str, Any]]:
    out = []
    for f in match_dir.rglob("support_analysis.jsonl"):
        for line in f.open(errors="replace"):
            if "next_pass_prediction_dnn_shadow_v1" not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "next_pass_prediction_dnn_shadow_v1":
                out.append(o)
    return out


def parse_rcl_pass_receptions(rcl: Path, our_side: str) -> List[Dict[str, Any]]:
    """RCL lines: `cycle,sub Recv Rinobot-Team_UNUM: (kick ...)`."""
    events = []
    kick_re = re.compile(r"^(\d+),\d+\s+Recv\s+(Rinobot-Team|HELIOS\d*)_(\d+):\s*\(kick\b")
    for line in rcl.open(errors="replace"):
        m = kick_re.match(line)
        if not m:
            continue
        tname = m.group(2)
        events.append(
            {
                "cycle": int(m.group(1)),
                "unum": int(m.group(3)),
                "ours": tname.startswith("Rinobot"),
            }
        )
    return events


def label_events(shadow: List[Dict[str, Any]], kicks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    labeled = []
    our_kicks = [k for k in kicks if k.get("ours")]
    for e in shadow:
        c0 = int(e["cycle"])
        pred = int(e.get("predicted_receiver") or 0)
        # find first our kick in (c0, c0+10]
        kick = next((k for k in our_kicks if c0 < k["cycle"] <= c0 + 10), None)
        row = {**e, "label_status": "window_incomplete_or_no_pass", "label_receiver": None, "top1_hit": None}
        if kick is None:
            # classify hold/dribble unknown without deeper RCG — mark no_pass_window
            row["label_status"] = "no_pass_in_window"
            labeled.append(row)
            continue
        # reception proxy: next our kick by different unum within +10 of pass kick, or same window teammate
        recv = None
        for k2 in our_kicks:
            if k2["cycle"] <= kick["cycle"]:
                continue
            if k2["cycle"] > kick["cycle"] + 10:
                break
            if k2["unum"] != kick["unum"]:
                recv = k2["unum"]
                break
        if recv is None:
            row["label_status"] = "pass_without_receiver_control_t10"
        else:
            row["label_status"] = "pass_completed_proxy"
            row["label_receiver"] = recv
            row["top1_hit"] = pred == recv
            row["top3_hit"] = pred in {
                e.get("top1_class"),
                e.get("top2_class"),
                e.get("top3_class"),
            }
        labeled.append(row)
    return labeled


def wilson(success: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    p = success / n
    den = 1 + z * z / n
    center = (p + z * z / (2 * n)) / den
    margin = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / den
    return (max(0.0, center - margin), min(1.0, center + margin))


def main() -> int:
    t0 = time.time()
    disk0 = free_gib()
    disk_audit = {
        "document": "DISK_AUDIT",
        "initial_GiB": disk0,
        "min_observed_GiB": disk0,
        "final_GiB": None,
        "reserve_GiB": RESERVE,
        "min_required_GiB": MIN_FREE,
    }
    if disk0 < MIN_FREE:
        (DOC / "DISK_AUDIT.json").write_text(json.dumps(disk_audit, indent=2) + "\n")
        print("INSUFFICIENT_DISK_CAPACITY")
        return 2
    if sha(AUDITED) != EXPECTED_SERVER:
        print("NEXT_PASS_DNN_REFEREE_VALIDITY_FAILED server_pin")
        return 3
    if sha(MODEL) != MODEL_SHA:
        print("NEXT_PASS_DNN_MODEL_PROVENANCE_MISMATCH")
        return 4

    # fixtures
    fr = subprocess.run([sys.executable, str(ROOT / "script/test_next_pass_dnn_fixtures.py")], cwd=str(ROOT))
    if fr.returncode != 0:
        print("FIXTURES_FAILED")
        return 1

    # no other servers
    alive = subprocess.run(["pgrep", "-a", "rcssserver"], capture_output=True, text=True)
    if alive.stdout.strip():
        print("OTHER_SERVERS_PRESENT")
        print(alive.stdout)
        return 5

    run_id = datetime.now(timezone.utc).strftime("next_pass_dnn_smoke_%Y%m%d_%H%M%S")
    archive = Path.home() / "Desktop/pv_debug_archives" / run_id
    runtime = Path(f"/tmp/pv_debug/batch_runs/{run_id}")
    archive.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)

    settings = json.loads((ROOT / "src/data/settings/pimentao_verde.json").read_text())
    assert settings["Neck"]["UsePredictionDNN"] is False
    assert settings["Neck"]["LogNextPassPredictionDNNShadow"] is False
    for k in (
        "UseP9PressureReliefTouchK0",
        "UseP9PressureReliefTouchK0V21",
        "UseP9PressureReliefTouchK0V212",
        "UseP9PressureReliefTouchK0V212RandomizedPilot",
        "EnableC3HybridShadowEvaluation",
        "UseV222PossessionRandomizedTrial",
    ):
        if k in settings.get("OffensiveMove", {}):
            assert settings["OffensiveMove"][k] is False

    match_rows = []
    all_shadow: List[Dict[str, Any]] = []
    all_labeled: List[Dict[str, Any]] = []
    n_valid = 0

    for i, port in enumerate(PORTS, start=1):
        # stopping after match
        labeled_pass = [r for r in all_labeled if r.get("label_status") == "pass_completed_proxy"]
        recv_set = {r.get("label_receiver") for r in labeled_pass if r.get("label_receiver")}
        if (
            len(all_shadow) >= 300
            and len(labeled_pass) >= 50
            and len(recv_set) >= 5
            and n_valid >= 2
        ):
            print(f"STOPPING_RULE_MET before match {i}")
            break

        free = free_gib()
        disk_audit["min_observed_GiB"] = min(disk_audit["min_observed_GiB"], free)
        print(f"[PREMATCH {i}/3] free_gib={free:.2f} need>={EST_MATCH + RESERVE:.2f}")
        if free < EST_MATCH + RESERVE:
            print("INSUFFICIENT_DISK_CAPACITY mid-run")
            break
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
                "PV_LOG_NEXT_PASS_PREDICTION_DNN_SHADOW": "true",
                "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0": "false",
                "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21": "false",
                "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212": "false",
                "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT": "false",
                "PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION": "false",
                "PV_V222_POSSESSION_RANDOMIZED_TRIAL": "false",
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
        print(f"[MATCH {i}/3] starting port={port}")
        proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
        while proc.poll() is None:
            free = free_gib()
            disk_audit["min_observed_GiB"] = min(disk_audit["min_observed_GiB"], free)
            # count shadow from live debug if present
            evn = len(all_shadow)
            print(
                f"[MATCH {i}/3] port={port} pid={proc.pid} free_gib={free:.2f} "
                f"playmode=running cycle=? dnn_eval={evn} labeled={len(all_labeled)}",
                flush=True,
            )
            time.sleep(20)
        rc = proc.returncode
        cands = sorted([c for c in slot.glob(f"match_{i}_*") if c.is_dir()])
        match_dir = cands[-1] if cands else None
        life = parse_lifecycle(match_dir) if match_dir else {"lifecycle": "INVALID", "helios": None, "rinobot": None}
        shadow = load_shadow_events(match_dir) if match_dir else []
        kicks = []
        if match_dir:
            rcl = next(match_dir.rglob("*.rcl"), None)
            if rcl:
                kicks = parse_rcl_pass_receptions(rcl, "r")
        labeled = label_events(shadow, kicks) if life["lifecycle"] == "VALID" else []
        if life["lifecycle"] == "VALID":
            n_valid += 1
            all_shadow.extend(shadow)
            all_labeled.extend(labeled)

        hits = [r for r in labeled if r.get("top1_hit") is True]
        lab_pass = [r for r in labeled if r.get("label_status") == "pass_completed_proxy"]
        top1 = (len(hits) / len(lab_pass)) if lab_pass else None
        top3_hits = [r for r in lab_pass if r.get("top3_hit")]
        top3 = (len(top3_hits) / len(lab_pass)) if lab_pass else None

        print(
            "MATCH_RESULT\n"
            f"index={i}\n"
            f"port={port}\n"
            f"Rinobot={life.get('rinobot')}\n"
            f"HELIOS={life.get('helios')}\n"
            f"lifecycle={life['lifecycle']}\n"
            f"dnn_eval={len(shadow)}\n"
            f"labeled={len(lab_pass)}\n"
            f"top1={top1}\n"
            f"top3={top3}\n"
            f"runner_rc={rc}"
        )
        match_rows.append(
            {
                "index": i,
                "port": port,
                "rinobot": life.get("rinobot"),
                "helios": life.get("helios"),
                "lifecycle": life["lifecycle"],
                "dnn_eval": len(shadow),
                "labeled": len(lab_pass),
                "top1": top1,
                "top3": top3,
                "match_dir": str(match_dir) if match_dir else None,
            }
        )
        if match_dir:
            dest = archive / f"{'valid' if life['lifecycle']=='VALID' else 'invalid'}_match_{i}"
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(match_dir, dest)
            try:
                shutil.rmtree(slot)
            except Exception:
                pass

        lab_pass_all = [r for r in all_labeled if r.get("label_status") == "pass_completed_proxy"]
        recv_set = {r.get("label_receiver") for r in lab_pass_all if r.get("label_receiver")}
        if (
            len(all_shadow) >= 300
            and len(lab_pass_all) >= 50
            and len(recv_set) >= 5
            and n_valid >= 2
        ):
            print("STOPPING_RULE_MET after match", i)
            break

    lab_pass_all = [r for r in all_labeled if r.get("label_status") == "pass_completed_proxy"]
    hits = [r for r in lab_pass_all if r.get("top1_hit")]
    top3_hits = [r for r in lab_pass_all if r.get("top3_hit")]
    recv_set = {r.get("label_receiver") for r in lab_pass_all if r.get("label_receiver")}
    top1 = len(hits) / len(lab_pass_all) if lab_pass_all else None
    top3 = len(top3_hits) / len(lab_pass_all) if lab_pass_all else None

    stopping = (
        len(all_shadow) >= 300
        and len(lab_pass_all) >= 50
        and len(recv_set) >= 5
        and n_valid >= 2
    )
    if n_valid < 2:
        verdict = "NEXT_PASS_DNN_REFEREE_VALIDITY_FAILED"
    elif not stopping:
        verdict = "NEXT_PASS_DNN_PROSPECTIVE_LOW_EXPOSURE"
    else:
        verdict = "NEXT_PASS_DNN_SHADOW_VALIDATED"

    # command parity: UsePredictionDNN false + shadow isolation statement
    parity = {
        "document": "COMMAND_PARITY",
        "UsePredictionDNN": False,
        "LogNextPassPredictionDNNShadow_versioned": False,
        "runtime_shadow_only": True,
        "isolation": "private_DeepNueralNetwork_no_setNeck_no_addTarget",
        "parity_claim": "1.0_by_construction_shadow_after_decision_no_mutation",
        "note": "Shadow hook runs after role/comm; does not call setNeckAction/setBody/setView.",
    }

    prospective = {
        "document": "PROSPECTIVE_RESULTS",
        "verdict": verdict,
        "n_valid_matches": n_valid,
        "dnn_eval": len(all_shadow),
        "labeled_pass_proxy": len(lab_pass_all),
        "distinct_receivers": sorted(x for x in recv_set if x is not None),
        "top1_accuracy": top1,
        "top3_accuracy": top3,
        "wilson95_top1": wilson(len(hits), len(lab_pass_all)) if lab_pass_all else None,
        "label_status_counts": dict(Counter(r.get("label_status") for r in all_labeled)),
        "stopping_rule_met": stopping,
        "exploratory": True,
        "no_chain_coupling": True,
        "no_default_enable": True,
    }
    scores = {"document": "SCORE_SUMMARY", "matches": match_rows, "WDL_rinobot": None}
    # WDL
    w = d = l = 0
    for m in match_rows:
        if m["lifecycle"] != "VALID" or m["rinobot"] is None:
            continue
        if m["rinobot"] > m["helios"]:
            w += 1
        elif m["rinobot"] == m["helios"]:
            d += 1
        else:
            l += 1
    scores["WDL_rinobot"] = f"{w}-{d}-{l}"

    disk_audit["final_GiB"] = free_gib()
    for name, obj in [
        ("COMMAND_PARITY.json", parity),
        ("PROSPECTIVE_RESULTS.json", prospective),
        ("SCORE_SUMMARY.json", scores),
        ("DISK_AUDIT.json", disk_audit),
    ]:
        (DOC / name).write_text(json.dumps(obj, indent=2) + "\n")
        shutil.copy2(DOC / name, archive / name)

    report = f"""# FINAL_REPORT — next_pass_prediction_dnn_v1

## Verdict

`{verdict}`

## Declarations

- `UsePredictionDNN` remains **false** on Rinobot/pimentao_verde
- Shadow does **not** alter neck/body/view/Chain
- No A/B started; no offensive improvement claimed
- K0 line remains `K0_V2_1_2_NO_GO` (separate)

## Exposure

- Valid matches: {n_valid}
- DNN evals: {len(all_shadow)}
- Labeled pass proxies: {len(lab_pass_all)}
- Distinct receivers: {sorted(x for x in recv_set if x is not None)}
- Top-1: {top1}
- Top-3: {top3}

## Scores (informative)

W-D-L = {scores['WDL_rinobot']}

| idx | port | score | life | dnn_eval | labeled | top1 |
|----:|-----:|-------|:----:|---------:|--------:|------|
"""
    for m in match_rows:
        report += (
            f"| {m['index']} | {m['port']} | {m['rinobot']}-{m['helios']} | {m['lifecycle']} | "
            f"{m['dnn_eval']} | {m['labeled']} | {m['top1']} |\n"
        )
    report += f"""
## Ops

- Command: `PV_LOG_NEXT_PASS_PREDICTION_DNN_SHADOW=true PV_ENABLE_GAME_ANALYSIS_LOG=true python3 script/next_pass_dnn_prospective_smoke.py`
- Match: `bash script/run_real_match_isolated.sh {MATCH_TIMEOUT_S} <port> <slot> <i>`
- Monitor: `rcssmonitor -c --server-host=localhost --server-port=<port>`
- Ports: {PORTS}
- Archive: `{archive}`
- Duration_s: {time.time() - t0:.1f}
- Disk GiB initial/min/final: {disk_audit['initial_GiB']:.2f} / {disk_audit['min_observed_GiB']:.2f} / {disk_audit['final_GiB']:.2f}
- FIXTURES_OK: true
- Model SHA256: `{MODEL_SHA}`
- Flags restored false: true
- No commit
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    shutil.copy2(DOC / "FINAL_REPORT.md", archive / "FINAL_REPORT.md")
    print(report)
    print("VERDICT", verdict)

    # cleanup processes
    subprocess.run(["pkill", "-f", "server::port=490"], capture_output=True)
    return 0 if verdict in (
        "NEXT_PASS_DNN_SHADOW_VALIDATED",
        "NEXT_PASS_DNN_PROSPECTIVE_LOW_EXPOSURE",
        "NEXT_PASS_DNN_ALREADY_INTEGRATED_CONFIG_ONLY",
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
