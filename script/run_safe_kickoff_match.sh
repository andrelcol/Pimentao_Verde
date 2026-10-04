#!/usr/bin/env bash
# Isolated match runner for the safe_kickoff helper.
# - server::coach + server::coach_w_referee (keeps referee FSM)
# - auto_mode=false; trainer sends official (start) [= monitor (dispstart)]
# - NEVER uses force_play_on / change_mode play_on
# - kills only PIDs captured by this script
#
# Usage:
#   ./script/run_safe_kickoff_match.sh <duration_seconds> <server_port> <archive_dir> [match_index]
#
# Env:
#   PV_SAFE_KICKOFF_REFEREE_PROBE=1  → trainer moves ball OOB to exercise kick_in/endline
#   PV_OPPONENT=helios2025
#   HELIOS_DIR=...

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEAM_SRC="${ROOT}/build/src"
HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"

DURATION="${1:?duration_seconds}"
PORT="${2:?server_port}"
ARCHIVE_DIR="${3:?archive_dir}"
MATCH_INDEX="${4:-1}"

RUN_ID="safe_kickoff_${MATCH_INDEX}_port_${PORT}"
RUNTIME_BASE="/tmp/pv_safe_kickoff_runtime"
DEBUG_ROOT="/tmp/pv_safe_kickoff_debug/${RUN_ID}"
LOG_ROOT="/tmp/pv_safe_kickoff_logs/${RUN_ID}"
RUNTIME_DIR="${RUNTIME_BASE}/${RUN_ID}"
OPPONENT_RUNTIME_DIR="${RUNTIME_BASE}/${RUN_ID}_helios"
PID_FILE="${LOG_ROOT}/captured_pids.txt"

declare -a CHILD_PIDS=()

record_pid() {
  local pid="$1"
  local tag="$2"
  if [ -n "${pid}" ]; then
    CHILD_PIDS+=("${pid}")
    echo "${pid} ${tag}" >> "${PID_FILE}"
  fi
}

collect_descendants() {
  local root_pid="$1"
  local tag="$2"
  local kids kid
  kids="$(ps -o pid= --ppid "${root_pid}" 2>/dev/null | tr -d ' ' || true)"
  for kid in ${kids}; do
    record_pid "${kid}" "${tag}_child"
    collect_descendants "${kid}" "${tag}"
  done
}

cleanup() {
  local pid
  for pid in "${CHILD_PIDS[@]:-}"; do
    if [ -n "${pid}" ] && kill -0 "${pid}" 2>/dev/null; then
      kill "${pid}" 2>/dev/null || true
    fi
  done
  sleep 1
  for pid in "${CHILD_PIDS[@]:-}"; do
    if [ -n "${pid}" ] && kill -0 "${pid}" 2>/dev/null; then
      kill -9 "${pid}" 2>/dev/null || true
    fi
  done
}

trap cleanup EXIT INT TERM

rm -rf "${RUNTIME_DIR}" "${DEBUG_ROOT}" "${LOG_ROOT}" "${OPPONENT_RUNTIME_DIR}"
mkdir -p "${ARCHIVE_DIR}" "${DEBUG_ROOT}" "${LOG_ROOT}" "${RUNTIME_BASE}"
: > "${PID_FILE}"

cp -a "${TEAM_SRC}" "${RUNTIME_DIR}"
rm -f "${RUNTIME_DIR}"/*.rcg "${RUNTIME_DIR}"/*.rcl \
      "${RUNTIME_DIR}"/*.rcg.gz "${RUNTIME_DIR}"/*.rcl.gz 2>/dev/null || true

# Runtime teams.conf remap (Rinobot + HELIOS)
python3 - "${RUNTIME_DIR}/data/settings/teams.conf" <<'PY'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
data = json.loads(path.read_text(encoding="utf-8"))
for team_name in ("Rinobot-Team", "Pimentao_Verde"):
    data[team_name] = "data/settings/pimentao_verde.json"
data["HELIOS2025"] = "data/settings/helios2025.json"
path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("Runtime teams.conf ready")
PY

if [ ! -x "${HELIOS_DIR}/start.sh" ] || [ ! -x "${HELIOS_DIR}/start" ]; then
  echo "ERRO: HELIOS start launcher not found: ${HELIOS_DIR}" 1>&2
  exit 1
fi
cp -a "${HELIOS_DIR}" "${OPPONENT_RUNTIME_DIR}"
python3 - "${OPPONENT_RUNTIME_DIR}/start" "${OPPONENT_RUNTIME_DIR}/player.conf" "${PORT}" <<'PY'
import pathlib, sys
start_path = pathlib.Path(sys.argv[1])
player_conf = pathlib.Path(sys.argv[2])
port = sys.argv[3]
start_text = start_path.read_text(encoding="utf-8").replace("port=6000", f"port={port}", 1)
start_path.write_text(start_text, encoding="utf-8")
conf_text = player_conf.read_text(encoding="utf-8").replace("port : 6000", f"port : {port}", 1)
player_conf.write_text(conf_text, encoding="utf-8")
print(f"HELIOS runtime patched port={port}")
PY

# Optional runtime-only server lifecycle knobs (never touch versioned configs).
# half_time is the raw server param (seconds); cycles ≈ half_time * 10 with default sim step.
# Defaults force regulation-only termination (rcssserver defaults are nr_extra_halfs=2,
# penalty_shoot_outs=true which emit time_extended on draws).
PV_SERVER_NR_EXTRA_HALFS="${PV_SERVER_NR_EXTRA_HALFS:-0}"
PV_SERVER_PENALTY_SHOOT_OUTS="${PV_SERVER_PENALTY_SHOOT_OUTS:-false}"
PV_SERVER_GOLDEN_GOAL="${PV_SERVER_GOLDEN_GOAL:-false}"
HALF_TIME_ARGS=(
  "server::nr_extra_halfs=${PV_SERVER_NR_EXTRA_HALFS}"
  "server::penalty_shoot_outs=${PV_SERVER_PENALTY_SHOOT_OUTS}"
  "server::golden_goal=${PV_SERVER_GOLDEN_GOAL}"
)
if [ -n "${PV_SERVER_HALF_TIME:-}" ]; then
  HALF_TIME_ARGS+=("server::half_time=${PV_SERVER_HALF_TIME}")
fi

echo "A iniciar rcssserver (coach=true, coach_w_referee=true, auto_mode=false, port=${PORT}, extra=${HALF_TIME_ARGS[*]})..."
{
  echo "rcssserver"
  echo "server::port=${PORT}"
  echo "server::coach_port=$((PORT + 1))"
  echo "server::olcoach_port=$((PORT + 2))"
  echo "server::coach=true"
  echo "server::coach_w_referee=true"
  echo "server::auto_mode=false"
  for a in "${HALF_TIME_ARGS[@]}"; do echo "${a}"; done
  echo "server::game_log_dir=${LOG_ROOT}"
  echo "server::text_log_dir=${LOG_ROOT}"
} > "${LOG_ROOT}/rcssserver_cmdline.txt"

python3 - <<'PY' "${LOG_ROOT}/referee_runtime.json" "${PORT}" "${PV_SERVER_NR_EXTRA_HALFS}" "${PV_SERVER_PENALTY_SHOOT_OUTS}" "${PV_SERVER_GOLDEN_GOAL}"
import json, sys, time
from pathlib import Path
out, port, extra, pens, gg = sys.argv[1:6]
row = {
    "type": "referee_runtime",
    "wall_unix": int(time.time()),
    "port": int(port),
    "coach": True,
    "coach_w_referee": True,
    "auto_mode": False,
    "trainer_scenario": "safe_kickoff",
    "requested_termination": {
        "nr_extra_halfs": int(extra),
        "penalty_shoot_outs": pens.lower() in ("1", "true", "on", "yes"),
        "golden_goal": gg.lower() in ("1", "true", "on", "yes"),
    },
}
Path(out).write_text(json.dumps(row, indent=2) + "\n", encoding="utf-8")
print(json.dumps(row, indent=2))
PY

rcssserver \
  server::port="${PORT}" \
  server::coach_port="$((PORT + 1))" \
  server::olcoach_port="$((PORT + 2))" \
  server::coach=true \
  server::coach_w_referee=true \
  server::auto_mode=false \
  "${HALF_TIME_ARGS[@]}" \
  server::game_log_dir="${LOG_ROOT}" \
  server::text_log_dir="${LOG_ROOT}" \
  > "${LOG_ROOT}/rcssserver.log" 2>&1 &
record_pid "$!" "rcssserver"
sleep 3

echo "A iniciar HELIOS2025 (LEFT)..."
(
  cd "${OPPONENT_RUNTIME_DIR}"
  ./start.sh > "${LOG_ROOT}/opponent.log" 2>&1
) &
OPP_LAUNCH_PID=$!
record_pid "${OPP_LAUNCH_PID}" "helios_launcher"
sleep 8
collect_descendants "${OPP_LAUNCH_PID}" "helios"

echo "A iniciar Rinobot-Team (RIGHT)..."
(
  cd "${RUNTIME_DIR}"
  ./start.sh -h localhost -p "${PORT}" > "${LOG_ROOT}/rinobot.log" 2>&1
) &
RINO_LAUNCH_PID=$!
record_pid "${RINO_LAUNCH_PID}" "rinobot_launcher"
sleep 10
collect_descendants "${RINO_LAUNCH_PID}" "rinobot"

echo "Verificando params efetivos de término (antes do kickoff)..."
python3 "${ROOT}/script/verify_server_termination_config.py" \
  "${LOG_ROOT}" \
  --timeout 60 \
  --expect-extra "${PV_SERVER_NR_EXTRA_HALFS}" \
  --out "${LOG_ROOT}/termination_config_verify.json" \
  || {
    echo "ERRO: CONFIGURATION_NOT_APPLIED — effective nr_extra_halfs/penalty_shoot_outs mismatch" 1>&2
    cat "${LOG_ROOT}/termination_config_verify.json" 1>&2 || true
    exit 2
  }
python3 - <<'PY' "${LOG_ROOT}/referee_runtime.json" "${LOG_ROOT}/termination_config_verify.json"
import json, sys
from pathlib import Path
rt_path, ver_path = map(Path, sys.argv[1:3])
rt = json.loads(rt_path.read_text(encoding="utf-8"))
ver = json.loads(ver_path.read_text(encoding="utf-8"))
rt["effective_termination"] = ver.get("effective")
rt["termination_verify_ok"] = bool(ver.get("ok"))
rt_path.write_text(json.dumps(rt, indent=2) + "\n", encoding="utf-8")
print("termination_verify_ok", rt["termination_verify_ok"], rt.get("effective_termination"))
PY

echo "A iniciar trainer safe_kickoff (official (start); no change_mode play_on)..."
export PV_TRAINER_SCENARIO=safe_kickoff
export PV_SAFE_KICKOFF_REFEREE_PROBE="${PV_SAFE_KICKOFF_REFEREE_PROBE:-1}"
export PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES="${PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES:-800}"
(
  cd "${ROOT}"
  ./build/src/sample_trainer -h localhost -p "$((PORT + 1))" \
    > "${LOG_ROOT}/trainer_safe_kickoff.log" 2>&1
) &
record_pid "$!" "sample_trainer"
sleep 2

# Harvest agent PIDs by binary name + exact port token (no broad pkill).
python3 - <<'PY' "${PORT}" "${PID_FILE}"
import sys
from pathlib import Path
port = sys.argv[1]
pid_file = Path(sys.argv[2])
want_bins = ("helios_player", "helios_coach", "sample_player", "sample_coach", "sample_trainer", "rcssserver")
port_tokens = (f"-p {port}", f"-p {int(port)+1}", f"-p {int(port)+2}", f"port={port}", f"port : {port}")
seen = set()
for line in pid_file.read_text(encoding="utf-8").splitlines():
    if line.strip():
        seen.add(line.split()[0])
new_lines = []
for proc in Path("/proc").iterdir():
    if not proc.name.isdigit():
        continue
    try:
        raw = (proc / "cmdline").read_bytes()
    except (OSError, PermissionError):
        continue
    cmd = raw.replace(b"\0", b" ").decode("utf-8", "replace")
    if not any(b in cmd for b in want_bins):
        continue
    if not any(t in cmd for t in port_tokens) and "rcssserver" not in cmd:
        continue
    if "rcssserver" in cmd and f"server::port={port}" not in cmd and f"port={port}" not in cmd:
        # rcssserver cmdline usually has server::port=
        if f"{port}" not in cmd:
            continue
    pid = proc.name
    if pid in seen:
        continue
    seen.add(pid)
    tag = next((b for b in want_bins if b in cmd), "agent")
    new_lines.append(f"{pid} {tag}_harvest")
if new_lines:
    with pid_file.open("a", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + "\n")
    print("harvested", len(new_lines), "pids")
else:
    print("harvested 0 extra pids")
PY
# Reload CHILD_PIDS from file for cleanup
CHILD_PIDS=()
while read -r pid tag; do
  [ -n "${pid:-}" ] || continue
  CHILD_PIDS+=("${pid}")
done < "${PID_FILE}"

echo "Match a correr ${DURATION}s (port=${PORT})..."
echo "rcssmonitor: rcssmonitor --server-host=localhost --server-port=${PORT}"
sleep "${DURATION}"

# Snapshot PIDs still alive before cleanup (for D criterion)
python3 - <<'PY' "${PID_FILE}" "${LOG_ROOT}/pids_before_cleanup.txt"
import sys
from pathlib import Path
src, dst = Path(sys.argv[1]), Path(sys.argv[2])
lines = []
for line in src.read_text(encoding="utf-8").splitlines():
    parts = line.split(maxsplit=1)
    if not parts:
        continue
    pid = parts[0]
    tag = parts[1] if len(parts) > 1 else ""
    alive = Path(f"/proc/{pid}").exists()
    lines.append(f"{pid} {tag} alive={int(alive)}")
dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY

cleanup
trap - EXIT INT TERM
sleep 2

# Verify only captured PIDs were targeted; none of them should remain
python3 - <<'PY' "${PID_FILE}" "${LOG_ROOT}/pids_after_cleanup.txt"
import sys
from pathlib import Path
src, dst = Path(sys.argv[1]), Path(sys.argv[2])
alive = []
for line in src.read_text(encoding="utf-8").splitlines():
    parts = line.split(maxsplit=1)
    if not parts:
        continue
    pid = parts[0]
    tag = parts[1] if len(parts) > 1 else ""
    is_alive = Path(f"/proc/{pid}").exists()
    alive.append((pid, tag, is_alive))
dst.write_text("\n".join(f"{p} {t} alive={int(a)}" for p, t, a in alive) + "\n", encoding="utf-8")
still = [p for p, _, a in alive if a]
print("captured_pids_still_alive", len(still))
PY

MATCH_STAMP="$(date +%Y%m%d_%H%M%S)"
DEST="${ARCHIVE_DIR}/match_${MATCH_INDEX}_${MATCH_STAMP}_safe_kickoff"
mkdir -p "${DEST}/logs"
cp -a "${LOG_ROOT}/." "${DEST}/logs/" 2>/dev/null || true
find "${RUNTIME_DIR}" -maxdepth 1 \( -name '*.rcg' -o -name '*.rcl' \) \
  -exec cp -a {} "${DEST}/logs/" \; 2>/dev/null || true

python3 - <<'PY' "${DEST}" "${PORT}" "${DURATION}"
import json, sys, time
from pathlib import Path
dest = Path(sys.argv[1])
meta = {
    "type": "safe_kickoff_match_meta",
    "port": int(sys.argv[2]),
    "duration_s": int(sys.argv[3]),
    "trainer_scenario": "safe_kickoff",
    "server": {"coach": True, "coach_w_referee": True, "auto_mode": False},
    "protocol": {
        "kickoff_command": "(start)",
        "monitor_equivalent": "(dispstart)",
        "source": "rcssmonitor MonitorClient::sendKickOff -> (dispstart); trainer TrainerKickOffCommand -> (start); both call Stadium::kickOff()",
        "forbidden": ["(change_mode play_on)", "force_play_on"],
    },
    "created_unix": int(time.time()),
}
(dest / "match_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
print("Saved", dest)
PY

echo "Saved: ${DEST}"
printf '%s\n' "${DEST}"
