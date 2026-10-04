#!/usr/bin/env bash
# A/B: baseline vs courses-zero keep-alive experiment.
# Usage: ./script/run_chain_planned_second_step_shoot_ab.sh [inside17|helios|all]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-inside17}"
STAMP="$(date +%Y%m%d_%H%M%S)"
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/chain_planned_2nd_shoot_ab_${STAMP}"
mkdir -p "${ARCHIVE_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_GOAL_TERMINAL_RESCORE=true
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

run_inside17_arm() {
  local label="$1"
  local release_on_zero="$2"
  local keepalive_on_zero="$3"
  local max_zero_cycles="$4"
  local max_wait_cycles="$5"
  export PV_CHAIN_PLANNED_SECOND_STEP_SHOOT=true
  export PV_CHAIN_PLANNED_SHOOT_RELEASE_ON_ZERO="${release_on_zero}"
  export PV_CHAIN_PLANNED_SHOOT_KEEPALIVE_ON_ZERO="${keepalive_on_zero}"
  export PV_CHAIN_PLANNED_SHOOT_MAX_ZERO_CYCLES="${max_zero_cycles}"
  export PV_CHAIN_PLANNED_SHOOT_MAX_WAIT="${max_wait_cycles}"
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/inside17_${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== Inside17 ${label} (release_on_zero=${release_on_zero} keepalive=${keepalive_on_zero} max_zero=${max_zero_cycles} max_wait=${max_wait_cycles}) =========="
  "${ROOT}/script/run_inside17_chain_shoot_controlled.sh" goalie_only_16m match_like_blockers_16m 180
}

run_helios_arm() {
  local label="$1"
  local rescore="$2"
  local planned="$3"
  export PV_GOAL_TERMINAL_RESCORE="${rescore}"
  export PV_CHAIN_PLANNED_SECOND_STEP_SHOOT="${planned}"
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/helios_${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== HELIOS ${label} (rescore=${rescore} planned=${planned}) 3x300s =========="
  "${ROOT}/script/run_real_match_batch.sh" 3 300
}

case "${MODE}" in
  inside17)
    run_inside17_arm baseline true false 3 5
    run_inside17_arm experiment false true 3 8
    ;;
  helios)
    run_helios_arm baseline false false
    run_helios_arm experiment true true
    ;;
  all|*)
    run_inside17_arm baseline true false 3 5
    run_inside17_arm experiment false true 3 8
    run_helios_arm baseline false false
    run_helios_arm experiment true true
    ;;
esac

echo ""
echo "Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_chain_planned_second_step_shoot_ab.py" --root "${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_chain_shoot_plan_followup.py" \
  --batch baseline "${ARCHIVE_ROOT}/inside17_baseline" \
  --batch experiment "${ARCHIVE_ROOT}/inside17_experiment" 2>/dev/null || true
