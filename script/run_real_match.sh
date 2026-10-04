#!/bin/sh
# Real match vs opponent: server + HELIOS2025 (default, LEFT) + Rinobot (RIGHT) + trainer kickoff helper.
# Usage: ./script/run_real_match.sh [duration_seconds]
#   duration_seconds defaults to 300

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEAM_DIR="${ROOT}/build/src"
TITAS_DIR="${TITAS_DIR:-/home/andrelcol/Downloads/TitasDaRobotica-20260422T011357Z-3-001/TitasDaRobotica}"
HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
OPPONENT="${PV_OPPONENT:-helios2025}"
PORT="${RCSS_PORT:-6000}"
DURATION="${1:-300}"
HELIOS_RUNTIME_DIR=""
OPPONENT_LOG="/tmp/opponent_match.log"
OPPONENT_START_CMD=""

if [ ! -x "${TEAM_DIR}/sample_player" ]; then
  echo "ERRO: compile primeiro: cd ${ROOT} && ./script/build_all.sh" 1>&2
  exit 1
fi

case "${OPPONENT}" in
  helios|helios2025|HELIOS2025)
    if [ ! -x "${HELIOS_DIR}/start.sh" ] || [ ! -x "${HELIOS_DIR}/start" ]; then
      echo "ERRO: HELIOS start launcher not found: ${HELIOS_DIR}" 1>&2
      exit 1
    fi
    HELIOS_RUNTIME_DIR="/tmp/helios2025_runtime_${PORT}"
    rm -rf "${HELIOS_RUNTIME_DIR}"
    cp -a "${HELIOS_DIR}" "${HELIOS_RUNTIME_DIR}"
    python3 - "${HELIOS_RUNTIME_DIR}/start" "${HELIOS_RUNTIME_DIR}/player.conf" "${PORT}" <<'PY'
import pathlib
import sys

start_path = pathlib.Path(sys.argv[1])
player_conf = pathlib.Path(sys.argv[2])
port = sys.argv[3]

start_text = start_path.read_text(encoding="utf-8")
start_text = start_text.replace("port=6000", f"port={port}", 1)
start_path.write_text(start_text, encoding="utf-8")

conf_text = player_conf.read_text(encoding="utf-8")
conf_text = conf_text.replace("port : 6000", f"port : {port}", 1)
player_conf.write_text(conf_text, encoding="utf-8")
PY
    OPPONENT_START_CMD="cd \"${HELIOS_RUNTIME_DIR}\" && ./start.sh"
    ;;
  titas|titasdarobotica|TitasDaRobotica)
    if [ ! -x "${TITAS_DIR}/start.sh" ]; then
      echo "ERRO: Titas start.sh não encontrado: ${TITAS_DIR}" 1>&2
      exit 1
    fi
    OPPONENT_START_CMD="cd \"${TITAS_DIR}\" && ./start.sh -h localhost -p \"${PORT}\""
    ;;
  *)
    echo "ERRO: unsupported PV_OPPONENT='${OPPONENT}'" 1>&2
    exit 1
    ;;
esac

pkill rcssserver 2>/dev/null || true
pkill -f sample_player 2>/dev/null || true
pkill -f sample_coach 2>/dev/null || true
pkill -f sample_trainer 2>/dev/null || true
sleep 2
rm -rf /tmp/pv_debug/match_*

echo "A iniciar rcssserver (coach=true, coach_w_referee=true, auto_mode=false)..."
rcssserver \
  server::coach=true \
  server::coach_w_referee=true \
  server::auto_mode=false \
  > /tmp/rcssserver_match.log 2>&1 &
SERVER_PID=$!
sleep 4

echo "Opponent start command: ${OPPONENT_START_CMD}"
case "${OPPONENT}" in
  helios|helios2025|HELIOS2025)
    echo "A iniciar HELIOS2025 (LEFT)..."
    (
      cd "${HELIOS_RUNTIME_DIR}"
      ./start.sh > "${OPPONENT_LOG}" 2>&1
    ) &
    sleep 8
    if ! pgrep -f "helios_player.*-p ${PORT}" >/dev/null 2>&1 \
      && ! pgrep -f "helios_coach.*-p $((PORT + 2))" >/dev/null 2>&1; then
      echo "ERRO: HELIOS2025 failed to start reliably." 1>&2
      echo "Command: ${OPPONENT_START_CMD}" 1>&2
      echo "Log: ${OPPONENT_LOG}" 1>&2
      sed -n '1,120p' "${OPPONENT_LOG}" 1>&2 || true
      exit 1
    fi
    ;;
  titas|titasdarobotica|TitasDaRobotica)
    echo "A iniciar TitasDaRobotica (LEFT)..."
    cd "${TITAS_DIR}"
    ./start.sh -h localhost -p "${PORT}" > "${OPPONENT_LOG}" 2>&1 &
    sleep 15
    ;;
esac

echo "A iniciar Rinobot-Team (RIGHT)..."
cd "${TEAM_DIR}"
./start.sh -h localhost -p "${PORT}" > /tmp/rinobot_match.log 2>&1 &
sleep 10

echo "A iniciar trainer safe_kickoff (port 6001; kickoff=(start))..."
cd "${ROOT}"
PV_TRAINER_SCENARIO=safe_kickoff \
PV_SAFE_KICKOFF_REFEREE_PROBE=0 \
  ./build/src/sample_trainer -h localhost -p 6001 \
  > /tmp/trainer_safe_kickoff.log 2>&1 &
sleep 3

echo "Match a correr ${DURATION}s (logs em /tmp/pv_debug)..."
sleep "${DURATION}"

echo "Pronto. Analise: ./script/analyze_shoot_match.py"
