#!/usr/bin/env bash
# Parameter sweep for planned second-step shoot keep-alive behavior.
# Usage: ./script/run_chain_planned_second_step_shoot_param_sweep.sh [with-e]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
INCLUDE_E="${1:-}"
STAMP="$(date +%Y%m%d_%H%M%S)"
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/chain_planned_2nd_shoot_sweep_${STAMP}"
mkdir -p "${ARCHIVE_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_GOAL_TERMINAL_RESCORE=true
export PV_CHAIN_PLANNED_SECOND_STEP_SHOOT=true
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_LINE_BREAK_PASS_PREFERENCE_ENABLE=false
export PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE=false
export PV_USE_CENTRALIZING_CHAIN_DRIBBLE=false
export PV_SIDE_AWARE_SHOOT_GOAL=false

if [ ! -x "${ROOT}/build/src/sample_player" ]; then
  "${ROOT}/script/build_all.sh"
fi

run_arm() {
  local arm="$1"
  local release_on_zero="$2"
  local keepalive_on_zero="$3"
  local max_zero_cycles="$4"
  local max_wait_cycles="$5"

  export PV_CHAIN_PLANNED_SHOOT_RELEASE_ON_ZERO="${release_on_zero}"
  export PV_CHAIN_PLANNED_SHOOT_KEEPALIVE_ON_ZERO="${keepalive_on_zero}"
  export PV_CHAIN_PLANNED_SHOOT_MAX_ZERO_CYCLES="${max_zero_cycles}"
  export PV_CHAIN_PLANNED_SHOOT_MAX_WAIT="${max_wait_cycles}"
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/${arm}"
  mkdir -p "${PV_ARCHIVE_DIR}"

  echo ""
  echo "========== Arm ${arm} (release_on_zero=${release_on_zero} keepalive=${keepalive_on_zero} max_zero=${max_zero_cycles} max_wait=${max_wait_cycles}) =========="
  "${ROOT}/script/run_inside17_chain_shoot_controlled.sh" goalie_only_16m match_like_blockers_16m 180
}

run_arm arm_a_release_immediate true false 3 8
run_arm arm_b_keepalive_zero1 false true 1 8
run_arm arm_c_keepalive_zero2 false true 2 8
run_arm arm_d_keepalive_zero3 false true 3 8

if [ "${INCLUDE_E}" = "with-e" ]; then
  run_arm arm_e_keepalive_zero2_wait5 false true 2 5
fi

echo ""
echo "Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_chain_planned_second_step_shoot_param_sweep.py" --root "${ARCHIVE_ROOT}"
