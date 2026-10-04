#!/usr/bin/env python3
"""Isolated match runner for May20 vs Current screening. PID-local cleanup only."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/home/andrelcol/Desktop/pimentaoVerde")
WT_A = Path("/tmp/pv_may20_candidate_20261004_102943")
ARM_A_SRC = WT_A / "build_iso" / "src"
ARM_B_BUILD = Path("/tmp/pv_may20_current_20261004_102943/build/src")
HELIOS = Path("/home/andrelcol/Downloads/HELIOS2025")
TITAS = Path("/home/andrelcol/Downloads/TitasDaRobotica-20260422T011357Z-3-001/TitasDaRobotica")
KICKOFF = ROOT / "script/may20_screening_kickoff.py"
VERIFY = ROOT / "script/verify_server_termination_config.py"
TRAINER = Path("/tmp/pv_may20_current_20261004_102943/build/src/sample_trainer")
TRAINER_LIB = "/tmp/pv_may20_current_20261004_102943/lib_install/lib"


def free_gib() -> float:
    st = os.statvfs("/")
    return st.f_bavail * st.f_frsize / (1024**3)


def record(pid_file: Path, pid: int, tag: str) -> None:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    with pid_file.open("a", encoding="utf-8") as f:
        f.write(f"{pid} {tag}\n")


def harvest(port: int, pid_file: Path) -> None:
    want = ("helios_player", "helios_coach", "sample_player", "sample_coach",
            "sample_trainer", "rcssserver", "may20_screening_kickoff")
    tokens = (f"-p {port}", f"-p {port+1}", f"-p {port+2}",
              f"server::port={port}", f"port={port}", f"port : {port}")
    seen = set()
    if pid_file.is_file():
        for line in pid_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                seen.add(line.split()[0])
    new = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except (OSError, PermissionError):
            continue
        if not any(b in cmd for b in want):
            continue
        if "rcssserver" in cmd:
            if f"server::port={port}" not in cmd and f"port={port}" not in cmd:
                continue
        elif not any(t in cmd for t in tokens):
            continue
        if proc.name in seen:
            continue
        tag = next((b for b in want if b in cmd), "agent")
        new.append(f"{proc.name} {tag}_harvest")
        seen.add(proc.name)
    if new:
        with pid_file.open("a", encoding="utf-8") as f:
            f.write("\n".join(new) + "\n")


def kill_recorded(pid_file: Path) -> None:
    pids = []
    if pid_file.is_file():
        for line in pid_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                pids.append(int(line.split()[0]))
    for pid in pids:
        if Path(f"/proc/{pid}").exists():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    time.sleep(1)
    for pid in pids:
        if Path(f"/proc/{pid}").exists():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def patch_helios_port(dst: Path, port: int) -> None:
    start = dst / "start"
    conf = dst / "player.conf"
    start.write_text(start.read_text(encoding="utf-8").replace("port=6000", f"port={port}", 1), encoding="utf-8")
    conf.write_text(conf.read_text(encoding="utf-8").replace("port : 6000", f"port : {port}", 1), encoding="utf-8")


def wait_time_over(log_root: Path, timeout_s: float) -> tuple[bool, int, str, str]:
    deadline = time.time() + timeout_s
    last_cycle, last_mode, score = 0, "?", "0-0"
    while time.time() < deadline:
        rcl = list(log_root.glob("*.rcl"))
        if rcl:
            try:
                text = rcl[0].read_text(encoding="utf-8", errors="replace")[-200000:]
            except OSError:
                text = ""
            m = re.findall(r"^(\d+),.*?\(referee ([^)]+)\)", text, re.M)
            if m:
                last_cycle = int(m[-1][0])
                last_mode = m[-1][1]
            gl = len(re.findall(r"\(referee goal_l", text))
            gr = len(re.findall(r"\(referee goal_r", text))
            score = f"{gl}-{gr}"  # raw L-R; caller remaps
            if any("time_over" in x[1] for x in m):
                return True, last_cycle, last_mode, score
        time.sleep(2)
    return False, last_cycle, last_mode, score


def run_match(cfg: dict) -> dict:
    idx = cfg["index"]
    arm = cfg["arm"]
    opp = cfg["opponent"]
    port = cfg["port"]
    side = cfg["rinobot_side"]
    team_src = Path(cfg["team_src"])
    log_root = Path(cfg["log_root"])
    runtime = Path(cfg["runtime"])
    archive = Path(cfg["archive"])
    pid_file = log_root / "captured_pids.txt"
    shutil.rmtree(runtime, ignore_errors=True)
    shutil.rmtree(log_root, ignore_errors=True)
    log_root.mkdir(parents=True)
    runtime.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text("", encoding="utf-8")

    shutil.copytree(team_src, runtime, dirs_exist_ok=True)
    for p in runtime.glob("*.rcg*"):
        p.unlink()
    for p in runtime.glob("*.rcl*"):
        p.unlink()

    # runtime log dir redirect for Arm A GameAnalysis
    settings = runtime / "data/settings/pimentao_verde.json"
    if settings.exists():
        data = json.loads(settings.read_text(encoding="utf-8"))
        ga = data.setdefault("GameAnalysis", {})
        ga["GameAnalysisLogDir"] = str(log_root / "game_analysis")
        settings.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        (log_root / "game_analysis").mkdir(exist_ok=True)

    env = os.environ.copy()
    libdir = cfg.get("libdir")
    if libdir:
        env["LD_LIBRARY_PATH"] = libdir + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")

    print(f"MATCH_INDEX={idx}", flush=True)
    print(f"ARM={arm}", flush=True)
    print(f"OPPONENT={opp}", flush=True)
    print(f"CURRENT_PORT={port}", flush=True)
    print(f"MONITOR_COMMAND=rcssmonitor -c --server-host=localhost --server-port={port}", flush=True)
    print(f"RINOBOT_ELF_SHA256={cfg['elf_sha']}", flush=True)
    print(f"SETTINGS_SHA256={cfg['settings_sha']}", flush=True)
    print(f"FREE_DISK_GIB={free_gib():.3f}", flush=True)
    print(f"REQUIRED_DISK_GIB={cfg['required_gib']:.3f}", flush=True)
    print("MATCH_STATUS=STARTING", flush=True)

    if free_gib() < cfg["required_gib"]:
        return {"index": idx, "lifecycle": "INVALID", "error": "insufficient_disk"}

    cmd = [
        "rcssserver",
        f"server::port={port}",
        f"server::coach_port={port+1}",
        f"server::olcoach_port={port+2}",
        "server::coach=true",
        "server::coach_w_referee=true",
        "server::auto_mode=false",
        "server::nr_extra_halfs=0",
        "server::penalty_shoot_outs=false",
        "server::golden_goal=false",
        f"server::game_log_dir={log_root}",
        f"server::text_log_dir={log_root}",
    ]
    if cfg.get("half_time"):
        cmd.append(f"server::half_time={int(cfg['half_time'])}")
    srv = subprocess.Popen(cmd, stdout=(log_root / "rcssserver.log").open("w"), stderr=subprocess.STDOUT)
    record(pid_file, srv.pid, "rcssserver")
    time.sleep(3)

    opp_rt = Path(str(runtime) + "_opp")
    shutil.rmtree(opp_rt, ignore_errors=True)
    if opp == "HELIOS2025":
        shutil.copytree(HELIOS, opp_rt)
        patch_helios_port(opp_rt, port)
        opp_cmd = ["./start.sh"]
        opp_cwd = opp_rt
    else:
        shutil.copytree(TITAS, opp_rt)
        opp_cmd = ["./start.sh", "-h", "localhost", "-p", str(port)]
        opp_cwd = opp_rt

    rino_cmd = ["./start.sh", "-h", "localhost", "-p", str(port)]

    def start_opp():
        p = subprocess.Popen(opp_cmd, cwd=opp_cwd, stdout=(log_root / "opponent.log").open("w"),
                             stderr=subprocess.STDOUT, env=env)
        record(pid_file, p.pid, "opponent_launcher")
        return p

    def start_rino():
        p = subprocess.Popen(rino_cmd, cwd=runtime, stdout=(log_root / "rinobot.log").open("w"),
                             stderr=subprocess.STDOUT, env=env)
        record(pid_file, p.pid, "rinobot_launcher")
        return p

    # first connecting team is LEFT
    if side == "LEFT":
        start_rino()
        time.sleep(8)
        start_opp()
        time.sleep(10)
    else:
        start_opp()
        time.sleep(8)
        start_rino()
        time.sleep(10)

    harvest(port, pid_file)
    try:
        subprocess.check_call(
            [sys.executable, str(VERIFY), str(log_root), "--timeout", "60",
             "--expect-extra", "0", "--out", str(log_root / "termination_config_verify.json")],
            cwd=str(ROOT),
        )
    except subprocess.CalledProcessError:
        kill_recorded(pid_file)
        return {"index": idx, "lifecycle": "INVALID", "error": "termination_config"}

    kick_log = log_root / "trainer_safe_kickoff.log"
    tenv = env.copy()
    tenv["LD_LIBRARY_PATH"] = TRAINER_LIB + (":" + tenv["LD_LIBRARY_PATH"] if tenv.get("LD_LIBRARY_PATH") else "")
    tenv["PV_TRAINER_SCENARIO"] = "safe_kickoff"
    tenv["PV_SAFE_KICKOFF_REFEREE_PROBE"] = "0"
    tenv["PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES"] = "800"
    kick = subprocess.Popen(
        [str(TRAINER), "-h", "localhost", "-p", str(port + 1)],
        cwd=str(TRAINER.parent),
        stdout=kick_log.open("w"),
        stderr=subprocess.STDOUT,
        env=tenv,
    )
    record(pid_file, kick.pid, "sample_trainer_kickoff_infra")
    harvest(port, pid_file)

    ok, cycle, mode, raw_score = wait_time_over(log_root, float(cfg.get("timeout_s", 780)))
    print(f"MATCH_INDEX={idx}", flush=True)
    print(f"ARM={arm}", flush=True)
    print(f"OPPONENT={opp}", flush=True)
    print(f"CURRENT_PORT={port}", flush=True)
    print(f"CYCLE={cycle}", flush=True)
    print(f"PLAYMODE={mode}", flush=True)
    print(f"SCORE={raw_score}", flush=True)
    print(f"FREE_DISK_GIB={free_gib():.3f}", flush=True)

    harvest(port, pid_file)
    kill_recorded(pid_file)
    time.sleep(2)

    dest = archive / f"match_{idx}_{arm}_{opp}_{port}"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "logs").mkdir(exist_ok=True)
    for p in log_root.iterdir():
        if p.is_file():
            shutil.copy2(p, dest / "logs" / p.name)
        elif p.name.endswith((".rcg", ".rcl")):
            shutil.copy2(p, dest / "logs" / p.name)
    for p in list(log_root.glob("*.rcg")) + list(log_root.glob("*.rcl")):
        shutil.copy2(p, dest / "logs" / p.name)
    for p in list(runtime.glob("*.rcg")) + list(runtime.glob("*.rcl")):
        shutil.copy2(p, dest / "logs" / p.name)

    lifecycle = "VALID" if ok else "INVALID"
    print(f"MATCH_INDEX={idx}", flush=True)
    print(f"ARM={arm}", flush=True)
    print(f"OPPONENT={opp}", flush=True)
    print(f"CURRENT_PORT={port}", flush=True)
    print(f"FINAL_SCORE={raw_score}", flush=True)
    print(f"LIFECYCLE={lifecycle}", flush=True)
    print(f"DISK_MIN_GIB={free_gib():.3f}", flush=True)
    print("MATCH_STATUS=FINISHED", flush=True)
    meta = {
        "index": idx, "arm": arm, "opponent": opp, "port": port,
        "rinobot_side": side, "lifecycle": lifecycle, "last_cycle": cycle,
        "playmode": mode, "raw_lr_score": raw_score, "dest": str(dest),
    }
    (dest / "match_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


if __name__ == "__main__":
    cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = run_match(cfg)
    print(json.dumps(out), flush=True)
    sys.exit(0 if out.get("lifecycle") == "VALID" else 2)
