#!/usr/bin/env bash
# Manual penalty shootout smoke for UsePenaltyKickQuickWin validation.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEAM="${ROOT}/build/src"
HELIOS_SRC="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
PORT="${PV_PORT:-6030}"
COACH=$((PORT + 1))
OLCOACH=$((PORT + 2))
RUN_ID="penalty_qw_${PORT}_$(date +%Y%m%d_%H%M%S)"
LOGDIR="/tmp/pv_debug/${RUN_ID}"
AGENT_LOG="${LOGDIR}/agent_logs"
OPP_RUNTIME="/tmp/pv_penalty_qw_helios_${PORT}"
mkdir -p "${LOGDIR}" "${AGENT_LOG}"

cleanup() {
  pkill -9 -f "rcssserver.*port=${PORT}" 2>/dev/null || true
  pkill -9 sample_player 2>/dev/null || true
  pkill -9 sample_coach 2>/dev/null || true
  pkill -9 sample_trainer 2>/dev/null || true
  pkill -9 helios_player 2>/dev/null || true
  pkill -9 helios_coach 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "penAllowMultKicks=false (server::pen_allow_mult_kicks=false)" | tee "${LOGDIR}/config.txt"
echo "port=${PORT} coach=${COACH} logdir=${LOGDIR}" | tee -a "${LOGDIR}/config.txt"

rcssserver \
  "server::port=${PORT}" \
  "server::coach_port=${COACH}" \
  "server::olcoach_port=${OLCOACH}" \
  "server::coach=on" \
  "server::auto_mode=on" \
  "server::pen_allow_mult_kicks=false" \
  > "${LOGDIR}/rcss.log" 2>&1 &
sleep 5

if ! pgrep -f "rcssserver.*port=${PORT}" >/dev/null; then
  echo "ERRO: rcssserver nao subiu" | tee "${LOGDIR}/summary.txt"
  tail -30 "${LOGDIR}/rcss.log" | tee -a "${LOGDIR}/summary.txt"
  exit 1
fi

rm -rf "${OPP_RUNTIME}"
cp -a "${HELIOS_SRC}" "${OPP_RUNTIME}"
python3 - "${OPP_RUNTIME}/start" "${OPP_RUNTIME}/player.conf" "${PORT}" <<'PY'
import pathlib, sys
start = pathlib.Path(sys.argv[1])
player = pathlib.Path(sys.argv[2])
port = int(sys.argv[3])
text = start.read_text(encoding="utf-8")
text = text.replace("port=6000", f"port={port}", 1)
start.write_text(text, encoding="utf-8")
text = player.read_text(encoding="utf-8")
text = text.replace("port : 6000", f"port : {port}", 1)
player.write_text(text, encoding="utf-8")
PY

# LEFT = HELIOS (goalie), RIGHT = Rinobot (kicker) — matches PM_Penalty*_Right
( cd "${OPP_RUNTIME}" && ./start.sh > "${LOGDIR}/helios.log" 2>&1 ) &
sleep 14
if ! pgrep -f "helios_player.*-p ${PORT}" >/dev/null 2>&1; then
  echo "WARN: HELIOS may not be on port ${PORT}" | tee -a "${LOGDIR}/config.txt"
  grep -E "player options|error" "${LOGDIR}/helios.log" | tail -5 | tee -a "${LOGDIR}/config.txt" || true
fi

( cd "${TEAM}" && ./start.sh -h localhost -p "${PORT}" \
    --debug --offline-logging --log-dir "${AGENT_LOG}" \
    > "${LOGDIR}/rinobot.log" 2>&1 ) &
sleep 14

( cd "${ROOT}" && PV_TRAINER_SCENARIO=penalty_quick_win ./build/src/sample_trainer -h localhost -p "${COACH}" > "${LOGDIR}/trainer.log" 2>&1 ) &
sleep 120

{
  echo "=== TRAINER (setup/ready/taken) ==="
  grep -E "penalty_quick_win|setup|ready|taken|finished" "${LOGDIR}/trainer.log" || tail -30 "${LOGDIR}/trainer.log"
  echo ""
  echo "=== RCSS connections ==="
  grep -E "connected" "${LOGDIR}/rcss.log" | tail -25 || true
  echo ""
  echo "=== HELIOS port check ==="
  grep "player options" "${LOGDIR}/helios.log" | tail -1 || true
  echo ""
  echo "=== penalty_quick_win dlog ==="
  grep -rh "penalty_quick_win cycle=" "${AGENT_LOG}" "${LOGDIR}" 2>/dev/null | tail -30 || echo "NONE"
  echo ""
  echo "=== player 11 debug log tail ==="
  tail -30 "${AGENT_LOG}/Rinobot-Team-11.log" 2>/dev/null | grep -i "penalty\|quick_win\|shoot" || echo "no p11.log or no matches"
} | tee "${LOGDIR}/summary.txt"

echo "DONE ${LOGDIR}"
