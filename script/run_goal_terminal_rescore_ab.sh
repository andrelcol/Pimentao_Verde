#!/usr/bin/env bash
# Goal terminal rescore A/B: baseline (flag off) vs experiment (variant F).
# Usage: ./script/run_goal_terminal_rescore_ab.sh [inside17|helios|all]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-all}"
STAMP="$(date +%Y%m%d_%H%M%S)"
unset PV_ARCHIVE_DIR
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/goal_terminal_rescore_ab_${STAMP}"
mkdir -p "${ARCHIVE_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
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
export PV_GOAL_TERMINAL_BASE_SCORE=1500000
export PV_GOAL_TERMINAL_OPEN_ANGLE_MULT=1000
export PV_GOAL_TERMINAL_MIN_BALL_X=52.35
export PV_GOAL_TERMINAL_MAX_ABS_Y=9
export PV_GOAL_TERMINAL_RAW_BELOW=800000

if [ ! -x "${ROOT}/build/src/sample_player" ]; then
  "${ROOT}/script/build_all.sh"
fi

run_inside17_arm() {
  local label="$1"
  local flag="$2"
  export PV_GOAL_TERMINAL_RESCORE="${flag}"
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/inside17_${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== Inside17 ${label} (UseGoalTerminalRescore=${flag}) =========="
  "${ROOT}/script/run_inside17_chain_shoot_controlled.sh" 120
}

run_helios_arm() {
  local label="$1"
  local flag="$2"
  export PV_GOAL_TERMINAL_RESCORE="${flag}"
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/helios_${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== HELIOS ${label} 5x300s (UseGoalTerminalRescore=${flag}) =========="
  "${ROOT}/script/run_real_match_batch.sh" 5 300
}

case "${MODE}" in
  inside17)
    run_inside17_arm baseline false
    run_inside17_arm experiment true
    ;;
  helios)
    run_helios_arm baseline false
    run_helios_arm experiment true
    ;;
  all|*)
    run_inside17_arm baseline false
    run_inside17_arm experiment true
    run_helios_arm baseline false
    run_helios_arm experiment true
    ;;
esac

echo ""
echo "Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_goal_terminal_rescore_ab.py" --root "${ARCHIVE_ROOT}"
