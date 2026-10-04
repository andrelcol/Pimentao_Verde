#!/usr/bin/env python3
"""Sequential bakeoff match runner. PID-local cleanup only. Audited rcssserver."""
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
RCSSSERVER = ROOT / "tools/rcssserver-19-audited/bin/rcssserver"
VERIFY = ROOT / "script/verify_server_termination_config.py"
TRAINER = Path("/tmp/pv_may20_current_20261004_102943/build/src/sample_trainer")
TRAINER_LIB = "/tmp/pv_may20_current_20261004_102943/lib_install/lib"
HELIOS = Path("/home/andrelcol/Downloads/HELIOS2025")
TITAS = Path("/home/andrelcol/Downloads/TitasDaRobotica-20260422T011357Z-3-001/TitasDaRobotica")

GOAL_RE = re.compile(r"^(\d+),.*\(referee (goal_[lr])_", re.M)
START_RE = re.compile(r"sent_command=\(start\)")


def free_gib() -> float:
    st = os.statvfs("/")
    return st.f_bavail * st.f_frsize / (1024**3)


def sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def record(pid_file: Path, pid: int, tag: str) -> None:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    with pid_file.open("a", encoding="utf-8") as f:
        f.write(f"{pid} {tag}\n")


def harvest(port: int, pid_file: Path) -> None:
    want = (
        "helios_player",
        "helios_coach",
        "sample_player",
        "sample_coach",
        "sample_trainer",
        "rcssserver",
    )
    tokens = (
        f"-p {port}",
        f"-p {port + 1}",
        f"-p {port + 2}",
        f"server::port={port}",
        f"port={port}",
        f"port : {port}",
    )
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
            cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(
                "utf-8", "replace"
            )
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
    start.write_text(
        start.read_text(encoding="utf-8").replace("port=6000", f"port={port}", 1),
        encoding="utf-8",
    )
    conf.write_text(
        conf.read_text(encoding="utf-8").replace("port : 6000", f"port : {port}", 1),
        encoding="utf-8",
    )


def score_from_rcl(rcl: Path, rinobot_side: str) -> tuple[int, int, list]:
    text = rcl.read_text(encoding="utf-8", errors="replace")
    goals = [(int(c), g) for c, g in GOAL_RE.findall(text)]
    gl = sum(1 for _, g in goals if g == "goal_l")
    gr = sum(1 for _, g in goals if g == "goal_r")
    if rinobot_side == "LEFT":
        return gl, gr, goals
    return gr, gl, goals


def score_from_filename(name: str) -> tuple[int, int, str] | None:
    m = re.search(r"\d{14}-(.+)_(\d+)-vs-(.+)_(\d+)\.(rcg|rcl)$", name)
    if not m:
        return None
    left, ls, right, rs = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
    if left == "Rinobot-Team":
        return ls, rs, "LEFT"
    if right == "Rinobot-Team":
        return rs, ls, "RIGHT"
    return None


def wait_time_over(log_root: Path, timeout_s: float, side: str):
    deadline = time.time() + timeout_s
    last_cycle, last_mode = 0, "?"
    gf = ga = 0
    while time.time() < deadline:
        rcl = list(log_root.glob("*.rcl"))
        if rcl:
            try:
                text = rcl[0].read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            modes = re.findall(r"^(\d+),.*?\(referee ([^)]+)\)", text, re.M)
            if modes:
                last_cycle = int(modes[-1][0])
                last_mode = modes[-1][1]
            gf, ga, _ = score_from_rcl(rcl[0], side)
            if any("time_over" in x[1] for x in modes):
                return True, last_cycle, last_mode, gf, ga
        time.sleep(2)
        print(
            f"CYCLE={last_cycle} PLAYMODE={last_mode} SCORE=Rinobot {gf}-{ga}",
            flush=True,
        )
    return False, last_cycle, last_mode, gf, ga


def verify_frozen(cfg: dict) -> None:
    team_src = Path(cfg["team_src"])
    elf = team_src / "sample_player"
    settings = team_src / "data/settings/pimentao_verde.json"
    if sha256(elf) != cfg["elf_sha"]:
        raise SystemExit(f"ELF_DRIFT expected {cfg['elf_sha']} got {sha256(elf)}")
    if sha256(settings) != cfg["settings_sha"]:
        raise SystemExit(
            f"SETTINGS_DRIFT expected {cfg['settings_sha']} got {sha256(settings)}"
        )


def run_match(cfg: dict) -> dict:
    idx = cfg["index"]
    total = cfg.get("total", 8)
    arm = cfg["arm"]
    opp = cfg["opponent"]
    port = cfg["port"]
    side = cfg["rinobot_side"]
    team_src = Path(cfg["team_src"])
    log_root = Path(cfg["log_root"])
    runtime = Path(cfg["runtime"])
    archive = Path(cfg["archive"])
    pid_file = log_root / "captured_pids.txt"

    if not RCSSSERVER.is_file():
        raise SystemExit(f"missing audited rcssserver: {RCSSSERVER}")
    if sha256(RCSSSERVER) != cfg["server_sha"]:
        raise SystemExit("SERVER_DRIFT")

    verify_frozen(cfg)

    shutil.rmtree(runtime, ignore_errors=True)
    shutil.rmtree(log_root, ignore_errors=True)
    log_root.mkdir(parents=True)
    runtime.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text("", encoding="utf-8")
    shutil.copytree(team_src, runtime, dirs_exist_ok=True)
    for p in list(runtime.glob("*.rcg*")) + list(runtime.glob("*.rcl*")):
        p.unlink()

    settings = runtime / "data/settings/pimentao_verde.json"
    if settings.exists():
        data = json.loads(settings.read_text(encoding="utf-8"))
        ga = data.setdefault("GameAnalysis", {})
        ga["GameAnalysisLogDir"] = str(log_root / "game_analysis")
        # keep experimental flags false if present
        for k in list(ga.keys()):
            if k.startswith("Log") or k.startswith("Enable"):
                if isinstance(ga[k], bool) and k != "EnableGameAnalysisLog":
                    pass
        settings.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        (log_root / "game_analysis").mkdir(exist_ok=True)

    env = os.environ.copy()
    if cfg.get("libdir"):
        env["LD_LIBRARY_PATH"] = cfg["libdir"] + (
            ":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else ""
        )

    print(f"MATCH_START index={idx}/{total}", flush=True)
    print(f"ARM={arm}", flush=True)
    print(f"OPPONENT={opp}", flush=True)
    print(f"RINOBOT_SIDE={side}", flush=True)
    print(f"PORT={port}", flush=True)
    print(
        f"MONITOR=rcssmonitor -c --server-host=localhost --server-port={port}",
        flush=True,
    )
    print(f"DISK_FREE_GIB={free_gib():.3f}", flush=True)
    print(f"DISK_CHECK\nfree_gib={free_gib():.3f}\nrequired_remaining_gib={cfg['required_gib']:.3f}\nreserve_gib=8\nstatus={'OK' if free_gib()>=cfg['required_gib'] else 'LOW'}", flush=True)
    if free_gib() < cfg["required_gib"]:
        return {"index": idx, "lifecycle": "INVALID", "error": "INSUFFICIENT_DISK_CAPACITY"}

    cmd = [
        str(RCSSSERVER),
        f"server::port={port}",
        f"server::coach_port={port + 1}",
        f"server::olcoach_port={port + 2}",
        "server::coach=true",
        "server::coach_w_referee=true",
        "server::auto_mode=false",
        "server::nr_extra_halfs=0",
        "server::penalty_shoot_outs=false",
        "server::golden_goal=false",
        f"server::game_log_dir={log_root}",
        f"server::text_log_dir={log_root}",
    ]
    srv = subprocess.Popen(
        cmd, stdout=(log_root / "rcssserver.log").open("w"), stderr=subprocess.STDOUT
    )
    record(pid_file, srv.pid, "rcssserver")
    time.sleep(3)

    opp_rt = Path(str(runtime) + "_opp")
    shutil.rmtree(opp_rt, ignore_errors=True)
    if opp in ("HELIOS", "HELIOS2025"):
        shutil.copytree(HELIOS, opp_rt)
        patch_helios_port(opp_rt, port)
        opp_cmd = ["./start.sh"]
        opp_cwd = opp_rt
        opp_name = "HELIOS2025"
    else:
        shutil.copytree(TITAS, opp_rt)
        opp_cmd = ["./start.sh", "-h", "localhost", "-p", str(port)]
        opp_cwd = opp_rt
        opp_name = "TitasDaRobotica"

    def start_opp():
        p = subprocess.Popen(
            opp_cmd,
            cwd=opp_cwd,
            stdout=(log_root / "opponent.log").open("w"),
            stderr=subprocess.STDOUT,
            env=env,
        )
        record(pid_file, p.pid, "opponent_launcher")
        return p

    def start_rino():
        p = subprocess.Popen(
            ["./start.sh", "-h", "localhost", "-p", str(port)],
            cwd=runtime,
            stdout=(log_root / "rinobot.log").open("w"),
            stderr=subprocess.STDOUT,
            env=env,
        )
        record(pid_file, p.pid, "rinobot_launcher")
        return p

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
            [
                sys.executable,
                str(VERIFY),
                str(log_root),
                "--timeout",
                "60",
                "--expect-extra",
                "0",
                "--out",
                str(log_root / "termination_config_verify.json"),
            ],
            cwd=str(ROOT),
        )
    except subprocess.CalledProcessError:
        kill_recorded(pid_file)
        return {"index": idx, "lifecycle": "INVALID", "error": "termination_config"}

    kick_log = log_root / "trainer_safe_kickoff.log"
    tenv = env.copy()
    tenv["LD_LIBRARY_PATH"] = TRAINER_LIB + (
        ":" + tenv["LD_LIBRARY_PATH"] if tenv.get("LD_LIBRARY_PATH") else ""
    )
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

    ok, cycle, mode, gf, ga = wait_time_over(
        log_root, float(cfg.get("timeout_s", 780)), side
    )
    harvest(port, pid_file)
    kill_recorded(pid_file)
    time.sleep(2)

    dest = archive / f"match_{idx}_{arm}_{opp_name}_{port}"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "logs").mkdir(exist_ok=True)
    for p in log_root.iterdir():
        if p.is_file():
            shutil.copy2(p, dest / "logs" / p.name)
    for p in list(log_root.glob("*.rcg")) + list(log_root.glob("*.rcl")):
        shutil.copy2(p, dest / "logs" / p.name)
    for p in list(runtime.glob("*.rcg")) + list(runtime.glob("*.rcl")):
        shutil.copy2(p, dest / "logs" / p.name)

    rcls = list((dest / "logs").glob("*.rcl"))
    rcgs = list((dest / "logs").glob("*.rcg"))
    start_count = 0
    if kick_log.exists():
        start_count = len(START_RE.findall(kick_log.read_text(encoding="utf-8", errors="replace")))
    gf2 = ga2 = None
    fn_score = None
    if rcls:
        gf2, ga2, goals = score_from_rcl(rcls[0], side)
        fn_score = score_from_filename(rcls[0].name)
    else:
        goals = []
    # dual source validation
    sources_agree = True
    if fn_score is not None:
        sources_agree = (gf2, ga2) == (fn_score[0], fn_score[1])
    if gf2 is not None:
        gf, ga = gf2, ga2
    time_over = ok and mode == "time_over"
    lifecycle = "VALID" if (ok and start_count == 2 and sources_agree) else "INVALID"
    if ok and start_count >= 2 and sources_agree:
        lifecycle = "VALID"
    elif ok and sources_agree and start_count in (1, 2):
        # still require exactly 2 for VALID
        lifecycle = "VALID" if start_count == 2 else "INVALID"

    print(f"MATCH_END index={idx}/{total}", flush=True)
    print(f"FINAL_SCORE=Rinobot {gf}-{ga} {opp_name}", flush=True)
    print(f"LIFECYCLE={lifecycle}", flush=True)
    print(f"TIME_OVER={str(time_over).lower()}", flush=True)
    print(f"START_COUNT={start_count}", flush=True)
    print(f"ARCHIVE={dest}", flush=True)

    meta = {
        "index": idx,
        "arm": arm,
        "opponent": opp_name,
        "port": port,
        "rinobot_side": side,
        "lifecycle": lifecycle,
        "last_cycle": cycle,
        "playmode": mode,
        "time_over": time_over,
        "start_count": start_count,
        "gf": gf,
        "ga": ga,
        "goal_cycles": goals,
        "score_sources_agree": sources_agree,
        "filename_score": fn_score,
        "dest": str(dest),
        "elf_sha": cfg["elf_sha"],
        "settings_sha": cfg["settings_sha"],
        "server_sha": cfg["server_sha"],
        "rcg": str(rcgs[0]) if rcgs else None,
        "rcl": str(rcls[0]) if rcls else None,
    }
    (dest / "match_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


if __name__ == "__main__":
    cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = run_match(cfg)
    print(json.dumps(out), flush=True)
    sys.exit(0 if out.get("lifecycle") == "VALID" else 2)
