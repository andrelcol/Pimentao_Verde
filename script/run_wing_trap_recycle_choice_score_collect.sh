#!/usr/bin/env bash
# Collect valid HELIOS archives until >= TARGET wing_trap_recycle_choice_score_audit events.
# Usage: ./script/run_wing_trap_recycle_choice_score_collect.sh [target_traps] [max_matches] [duration_sec]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET_TRAPS="${1:-30}"
MAX_VALID_MATCHES="${2:-10}"
DURATION="${3:-300}"
PORT_BASE="${PV_PORT_BASE:-7000}"
PORT_STEP="${PV_PORT_STEP:-100}"

ARCHIVE_DIR="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/wing_trap_recycle_choice_score_$(date +%Y%m%d_%H%M%S)}"
mkdir -p "${ARCHIVE_DIR}"

HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
if [ ! -x "${HELIOS_DIR}/start.sh" ]; then
  echo "ERRO: HELIOS not found at ${HELIOS_DIR}" >&2
  exit 1
fi

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR}"
export PV_BLOCKED_WING_INSIDE_PREFERENCE=false
export PV_GOAL_TERMINAL_RESCORE=false
export PV_CHAIN_PLANNED_SECOND_STEP_SHOOT=false
export PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE=false
export PV_LINE_BREAK_PASS_PREFERENCE_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
export PV_USE_CENTRALIZING_CHAIN_DRIBBLE=false
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_SIDE_AWARE_SHOOT_GOAL=false
export PV_FINAL_APPROACH_CUTIN_DRIBBLE=false

export PV_ARCHIVE_DIR="${ARCHIVE_DIR}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=$((MAX_VALID_MATCHES * 4))
export PV_VALIDATE_MIN_P9_DECISION_LINES="${PV_VALIDATE_MIN_P9_DECISION_LINES:-50}"

echo "WingTrapRecycleChoiceScoreAudit collection"
echo "  Archive: ${ARCHIVE_DIR}"
echo "  Target wing_trap_recycle_choice_score_audit events: ${TARGET_TRAPS}"
echo "  Max valid matches: ${MAX_VALID_MATCHES}"
echo "  Duration: ${DURATION}s"
echo "  EnableGameAnalysisLog=true (via pimentao_verde.json)"
echo "  All experimental flags=false"

if [ ! -x "${ROOT}/build/src/sample_player" ]; then
  echo "Building sample_player..."
  (cd "${ROOT}/build" && cmake --build . -j"$(nproc)")
fi

valid_matches=0
total_trap_events=0
attempt=0

while [ "${valid_matches}" -lt "${MAX_VALID_MATCHES}" ]; do
  if [ "${total_trap_events}" -ge "${TARGET_TRAPS}" ]; then
    echo "Target trap events reached: ${total_trap_events} >= ${TARGET_TRAPS}"
    break
  fi

  attempt=$((attempt + 1))
  if [ "${attempt}" -gt "${PV_BATCH_MAX_ATTEMPTS}" ]; then
    echo "ERRO: max attempts ${PV_BATCH_MAX_ATTEMPTS} reached" 1>&2
    break
  fi

  port=$((PORT_BASE + (attempt - 1) % 20 * PORT_STEP))
  slot=$((valid_matches + 1))
  echo ""
  echo "========== Valid match slot ${slot}/${MAX_VALID_MATCHES} (attempt ${attempt}, port ${port}) =========="

  if ! "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${ARCHIVE_DIR}" "${slot}"; then
    echo "WARN: run failed" 1>&2
    continue
  fi

  MATCH_DIR="$(ls -td "${ARCHIVE_DIR}"/match_${slot}_* 2>/dev/null | head -1 || true)"
  if [ -z "${MATCH_DIR}" ]; then
    echo "WARN: missing match dir" 1>&2
    continue
  fi

  if ! python3 "${ROOT}/script/validate_match_archive.py" "${MATCH_DIR}" \
      --json-out "${MATCH_DIR}/archive_validation.json"; then
    echo "INVALID archive — removing ${MATCH_DIR}" 1>&2
    rm -rf "${MATCH_DIR}"
    continue
  fi

  trap_count="$(python3 - <<PY
import json, os
path = os.path.join("${MATCH_DIR}", "player_09_decision.jsonl")
n = 0
if os.path.isfile(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") == "wing_trap_recycle_choice_score_audit":
                n += 1
print(n)
PY
)"

  if [ "${trap_count}" -eq 0 ]; then
    echo "WARN: valid archive but 0 wing_trap_recycle_choice_score_audit — check binary build" 1>&2
  fi

  valid_matches=$((valid_matches + 1))
  total_trap_events=$((total_trap_events + trap_count))
  echo "  Valid match ${valid_matches}: +${trap_count} trap audit events (total=${total_trap_events})"
done

LOG="${ARCHIVE_DIR}/wing_trap_recycle_collect.log"
{
  echo "Collection finished: ${ARCHIVE_DIR}"
  echo "  valid_matches=${valid_matches}"
  echo "  total_trap_events=${total_trap_events}"
} | tee "${LOG}"

echo ""
echo "Running WingTrapRecycleChoiceScoreAudit analysis..."
python3 "${ROOT}/script/run_wing_trap_recycle_choice_score_report.py" --roots "${ARCHIVE_DIR}" 2>&1 | tee -a "${LOG}"

echo "Done. Archive: ${ARCHIVE_DIR}"
