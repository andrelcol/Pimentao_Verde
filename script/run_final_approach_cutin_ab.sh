#!/usr/bin/env bash
# FinalApproachCutInDribble mini A/B against HELIOS (3x300 each arm).

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/final_approach_cutin_ab_${STAMP}"
mkdir -p "${ARCHIVE_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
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

if [ ! -x "${ROOT}/build/src/sample_player" ]; then
  "${ROOT}/script/build_all.sh"
fi

run_arm() {
  local label="$1"
  local cutin="$2"
  export PV_FINAL_APPROACH_CUTIN_DRIBBLE="${cutin}"
  export PV_FINAL_APPROACH_CUTIN_ONLY_UNUM9=true
  export PV_FINAL_APPROACH_CUTIN_MIN_DIST=17
  export PV_FINAL_APPROACH_CUTIN_MAX_DIST=30
  export PV_FINAL_APPROACH_CUTIN_MIN_ABS_Y=15
  export PV_FINAL_APPROACH_CUTIN_MAX_ABS_Y=34
  export PV_FINAL_APPROACH_CUTIN_CENTER_STEP=3
  export PV_FINAL_APPROACH_CUTIN_GOAL_STEP=2
  export PV_FINAL_APPROACH_CUTIN_REQUIRE_NO_COURSES=true
  export PV_FINAL_APPROACH_CUTIN_REQUIRE_FINAL_THIRD=true
  export PV_FINAL_APPROACH_CUTIN_MAX_NEAREST_OPP=1.2
  export PV_FINAL_APPROACH_CUTIN_MAX_CYCLES_POSSESSION=1
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== ${label} (UseFinalApproachCutInDribble=${cutin}) =========="
  "${ROOT}/script/run_real_match_batch.sh" 3 300
}

run_arm baseline false
run_arm experiment true

echo ""
echo "Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_final_approach_cutin_ab.py" --root "${ARCHIVE_ROOT}"
