#!/usr/bin/env bash
# Controlled inside30 shoot-blocker trainer scenarios (observability only).
# Usage: ./script/run_inside30_shoot_controlled.sh [case1 case2 ...] [duration_sec]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEAM_SRC="${ROOT}/build/src"
HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
DURATION="${PV_CONTROLLED_DURATION:-180}"
TARGET_EVENTS="${PV_CONTROLLED_TARGET_EVENTS:-20}"
PORT="${PV_CONTROLLED_PORT:-8000}"

DEFAULT_CASES=(
  open_goal_no_blockers
  goalie_only
  match_like_blockers
)

CASES=()
for arg in "$@"; do
  if [[ "$arg" =~ ^[0-9]+$ ]]; then
    DURATION="$arg"
  else
    CASES+=( "$arg" )
  fi
done
if [ "${#CASES[@]}" -eq 0 ]; then
  CASES=( "${DEFAULT_CASES[@]}" )
fi

ARCHIVE_ROOT="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/inside30_controlled_$(date +%Y%m%d_%H%M%S)}"
export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}"
mkdir -p "${ARCHIVE_ROOT}"

if [ ! -x "${ROOT}/build/src/sample_player" ]; then
  echo "Building..."
  "${ROOT}/script/build_all.sh"
fi

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR}"
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_LINE_BREAK_PASS_PREFERENCE_ENABLE=false
export PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE=false
export PV_SIDE_AWARE_SHOOT_GOAL=false
export PV_TRAINER_SCENARIO=inside30_shoot_blocker_center
export PV_TRAINER_CARRIER_UNUM="${PV_TRAINER_CARRIER_UNUM:-10}"

echo "Controlled inside30 shoot study"
echo "  Archive: ${ARCHIVE_ROOT}"
echo "  Cases: ${CASES[*]}"
echo "  Duration/case: ${DURATION}s"
echo "  Target inside30+t25 events/case: ${TARGET_EVENTS}"

match_index=0
for case_name in "${CASES[@]}"; do
  match_index=$((match_index + 1))
  port=$((PORT + (match_index - 1) * 100))
  RUN_ID="controlled_${case_name}_port_${port}"
  DEBUG_ROOT="/tmp/pv_parallel_debug/${RUN_ID}"
  LOG_ROOT="/tmp/pv_parallel_logs/${RUN_ID}"
  RUNTIME_DIR="/tmp/pv_parallel_runtime/${RUN_ID}"
  OPPONENT_RUNTIME_DIR="/tmp/pv_parallel_opponent/${RUN_ID}_helios"
  ARCHIVE_DIR="${ARCHIVE_ROOT}/${case_name}"
  mkdir -p "${ARCHIVE_DIR}"

  export PV_TRAINER_SHOOT_CASE="${case_name}"

  echo ""
  echo "========== Case ${case_name} (${DURATION}s, port ${port}) =========="

  PV_TRAINER_SCENARIO=inside30_shoot_blocker_center \
  PV_TRAINER_SHOOT_CASE="${case_name}" \
  "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${ARCHIVE_DIR}" 1 \
    2>&1 | tee "${ARCHIVE_DIR}/run.log"

  "${ROOT}/script/count_inside30_blocker_events.py" "${ARCHIVE_DIR}" || true
  python3 "${ROOT}/script/analyze_inside30_shoot_blockers.py" \
    --batch "${case_name}" "${ARCHIVE_DIR}" || true
done

echo ""
echo "All cases finished. Archive root: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_inside30_shoot_blockers.py" \
  $(for c in "${CASES[@]}"; do echo --batch "$c" "${ARCHIVE_ROOT}/${c}"; done)
