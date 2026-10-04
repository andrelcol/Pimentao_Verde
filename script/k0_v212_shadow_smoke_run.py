#!/usr/bin/env python3
"""Run K0 V2.1.2 shadow smoke arms A/B/C with audited rcssserver."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    audited = Path(os.environ.get(
        "PV_RCSSSERVER_BIN",
        str(ROOT / "tools/rcssserver-19-audited/bin/rcssserver"),
    )).resolve()
    wrap = out / "audited_bin_wrap"
    wrap.mkdir(exist_ok=True)
    link = wrap / "rcssserver"
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(audited)
    env = os.environ.copy()
    env["PATH"] = f"{wrap}:{env.get('PATH','')}"
    env["PV_RCSSSERVER_BIN"] = str(audited)
    env["PV_OPPONENT"] = "helios2025"
    env["PV_TRAINER_SCENARIO"] = "safe_kickoff"
    env["PV_SAFE_KICKOFF"] = "1"
    env["PV_SAFE_KICKOFF_REFEREE_PROBE"] = "1"
    env["PV_FAIL_ON_INVALID_REFEREE"] = "1"
    env["PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE"] = "false"
    env["PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE"] = "false"
    env["PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE"] = "false"
    env["PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET"] = "false"
    env["PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH"] = "false"
    env["PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET"] = "false"
    env["PV_ENABLE_GAME_ANALYSIS_LOG"] = "true"
    env["PV_CENTRALITY_REWARD_ENABLE"] = "false"
    env["PV_APPROACH_CENTRAL_REWARD_ENABLE"] = "false"
    env["PV_TIEBREAK_ENABLE"] = "false"
    env["PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0"] = "false"
    env["PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21"] = "false"
    env["PV_DEBUG_ARCHIVE_ROOT"] = env.get(
        "PV_DEBUG_ARCHIVE_ROOT", str(Path.home() / "Desktop/pv_debug_archives")
    )

    which = subprocess.check_output(["bash", "-lc", "which rcssserver"], env=env, text=True).strip()
    (out / "which_rcssserver.txt").write_text(which + "\n")
    if Path(which).resolve() != audited:
        print("SERVER_PIN_FAILED which=", which, "expected", audited)
        return 1

    port_base = int(env.get("PV_PORT_BASE", "47000"))
    dur = env.get("PV_K0_V212_SMOKE_DUR", "90")
    n_per_arm = int(env.get("PV_K0_V212_SMOKE_MATCHES", "2"))

    def run_arm(arm: str, c3: str, k0v1: str, k0v212: str, port_off: int):
        dest = out / f"arm_{arm}"
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        e = env.copy()
        e["PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION"] = c3
        e["PV_LOG_C3_HYBRID_SHADOW"] = c3
        e["PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_SHADOW"] = k0v1
        e["PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V21_SHADOW"] = "false"
        e["PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_SHADOW"] = k0v212
        e["PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0"] = "false"
        e["PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21"] = "false"
        e["PV_ARCHIVE_DIR"] = str(dest)
        e["PV_PORT_BASE"] = str(port_base + port_off)
        print(
            f"----- arm {arm} c3={c3} k0v1={k0v1} k0v212={k0v212} port={e['PV_PORT_BASE']} -----",
            flush=True,
        )
        with (dest / "batch_runner.log").open("w") as log:
            subprocess.run(
                [
                    "bash",
                    str(ROOT / "script/run_real_match_batch_parallel.sh"),
                    str(n_per_arm),
                    str(dur),
                    "1",
                ],
                env=e,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )

    # A: all off; B: C3 on, V212 off; C: C3 + V212 shadow
    run_arm("A", "false", "false", "false", 0)
    run_arm("B", "true", "true", "false", 40)
    run_arm("C", "true", "true", "true", 80)
    print("SMOKE_ARMS_DONE", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
