#!/usr/bin/env bash
# Controlled inside17 (~16m) chain/shoot diagnostics — logging only.
# Usage: ./script/run_inside17_chain_shoot_controlled.sh [case ...] [duration_sec]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DURATION="${PV_CONTROLLED_DURATION:-150}"
PORT="${PV_CONTROLLED_PORT:-8300}"

DEFAULT_CASES=(
  open_goal_no_blockers_16m
  goalie_only_16m
  match_like_blockers_16m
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

ARCHIVE_ROOT="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/inside17_controlled_$(date +%Y%m%d_%H%M%S)}"
export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}"
mkdir -p "${ARCHIVE_ROOT}"

if [ ! -x "${ROOT}/build/src/sample_player" ]; then
  echo "Building..."
  "${ROOT}/script/build_all.sh"
fi

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_TRAINER_SCENARIO=inside17_chain_shoot_center
export PV_TRAINER_CARRIER_DIST_TO_GOAL="${PV_TRAINER_CARRIER_DIST_TO_GOAL:-16}"
export PV_TRAINER_CARRIER_UNUM="${PV_TRAINER_CARRIER_UNUM:-10}"
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_LINE_BREAK_PASS_PREFERENCE_ENABLE=false
export PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE=false
export PV_SIDE_AWARE_SHOOT_GOAL=false

echo "Inside17 chain/shoot controlled study"
echo "  Archive: ${ARCHIVE_ROOT}"
echo "  Scenario: ${PV_TRAINER_SCENARIO}"
echo "  Carrier dist: ${PV_TRAINER_CARRIER_DIST_TO_GOAL}m"
echo "  Cases: ${CASES[*]}"
echo "  Duration/case: ${DURATION}s"

match_index=0
for case_name in "${CASES[@]}"; do
  match_index=$((match_index + 1))
  port=$((PORT + (match_index - 1) * 100))
  ARCHIVE_DIR="${ARCHIVE_ROOT}/${case_name}"
  mkdir -p "${ARCHIVE_DIR}"

  export PV_TRAINER_SHOOT_CASE="${case_name}"

  echo ""
  echo "========== ${case_name} (${DURATION}s, port ${port}) =========="
  PV_TRAINER_SCENARIO=inside17_chain_shoot_center \
  PV_TRAINER_SHOOT_CASE="${case_name}" \
  PV_TRAINER_CARRIER_DIST_TO_GOAL="${PV_TRAINER_CARRIER_DIST_TO_GOAL}" \
  "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${ARCHIVE_DIR}" 1 \
    2>&1 | tee "${ARCHIVE_DIR}/run.log"

  python3 "${ROOT}/script/analyze_inside17_chain_shoot.py" --batch "${case_name}" "${ARCHIVE_DIR}" || true
done

echo ""
echo "Done. Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_inside17_chain_shoot.py" \
  $(for c in "${CASES[@]}"; do echo --batch "$c" "${ARCHIVE_ROOT}/${c}"; done)
python3 "${ROOT}/script/analyze_chain_shoot_generation_trace.py" \
  $(for c in "${CASES[@]}"; do echo --batch "$c" "${ARCHIVE_ROOT}/${c}"; done)
python3 "${ROOT}/script/analyze_chain_shoot_plan_followup.py" \
  $(for c in "${CASES[@]}"; do echo --batch "$c" "${ARCHIVE_ROOT}/${c}"; done)
