#!/usr/bin/env bash
# PassTo9TrapRiskPenalty narrow gate A/B: baseline vs passer=11 trap>=3 penalty=15.
# Usage: ./script/run_pass_to_9_trap_risk_penalty_narrow_ab.sh

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_narrow_ab_${STAMP}"
mkdir -p "${ARCHIVE_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1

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

echo "Building sample_player..."
(cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)")

run_arm() {
  local label="$1"
  local flag="$2"
  export PV_PASS_TO_9_TRAP_RISK_PENALTY="${flag}"
  export PV_PASS_TO_9_TRAP_PENALTY_VALUE=15.0
  export PV_PASS_TO_9_TRAP_MIN_DIST=35.0
  export PV_PASS_TO_9_TRAP_MAX_DIST=60.0
  export PV_PASS_TO_9_TRAP_MIN_TRAP_SCORE="${3:-2.0}"
  export PV_PASS_TO_9_TRAP_MAX_PER_POSSESSION=1
  export PV_PASS_TO_9_TRAP_REQUIRE_PASSER_UNUM="${4:-false}"
  export PV_PASS_TO_9_TRAP_PASSER_UNUM="${5:-11}"
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== ${label} penalty=${flag} value=15 trap_min=${PV_PASS_TO_9_TRAP_MIN_TRAP_SCORE} passer_gate=${PV_PASS_TO_9_TRAP_REQUIRE_PASSER_UNUM} =========="
  "${ROOT}/script/run_real_match_batch.sh" 5 300
}

run_arm baseline false 2.0 false 11
run_arm experiment true 3.0 true 11

echo ""
echo "Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_pass_to_9_trap_risk_penalty_narrow_ab.py" \
  --root "${ARCHIVE_ROOT}" \
  --wide-reference /tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_validation_20260529_190640/arm_c_penalty_15
