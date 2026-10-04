#!/usr/bin/env bash
# PassTo9TrapRiskPenalty penalty sweep: baseline + 8/10/12/15.
# Usage: ./script/run_pass_to_9_trap_risk_penalty_sweep.sh [MATCHES_PER_ARM]
# Default: 3 matches × 300s per arm.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MATCHES="${1:-3}"
STAMP="$(date +%Y%m%d_%H%M%S)"
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_sweep_${STAMP}"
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
  local penalty_value="${3:-12.0}"
  export PV_PASS_TO_9_TRAP_RISK_PENALTY="${flag}"
  export PV_PASS_TO_9_TRAP_PENALTY_VALUE="${penalty_value}"
  export PV_PASS_TO_9_TRAP_MIN_DIST=35.0
  export PV_PASS_TO_9_TRAP_MAX_DIST=60.0
  export PV_PASS_TO_9_TRAP_MIN_TRAP_SCORE=2.0
  export PV_PASS_TO_9_TRAP_MAX_PER_POSSESSION=1
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== ${label} (UsePassTo9TrapRiskPenalty=${flag} value=${penalty_value}) ${MATCHES}x300s =========="
  "${ROOT}/script/run_real_match_batch.sh" "${MATCHES}" 300
}

run_arm arm_a_baseline false 12.0
run_arm arm_b_penalty_8 true 8.0
run_arm arm_c_penalty_10 true 10.0
run_arm arm_d_penalty_12 true 12.0
run_arm arm_e_penalty_15 true 15.0

echo ""
echo "Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_pass_to_9_trap_risk_penalty_sweep.py" \
  --root "${ARCHIVE_ROOT}"
