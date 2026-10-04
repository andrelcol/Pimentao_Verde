#!/usr/bin/env bash
# P9WingTrapDribblePenalty guarded A/B: baseline (off) vs experiment (penalty on).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
AB_ROOT="/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_${STAMP}"
GUARDED_SANITY="/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333"
mkdir -p "${AB_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=40
export PV_PORT_BASE=11550
export PV_PORT_STEP=100

export_flags_off() {
  export PV_PASS_TO_9_TRAP_RISK_PENALTY=false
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
  export PV_P9_HALF_SPACE_SUPPORT=false
  export PV_P9_PRESUPPORT_U10=false
  export PV_P9_U10_WING_ESCAPE_PREFERENCE=false
  export PV_P9_U11_SHORT_ESCAPE=false
  export PV_P9_WING_TRAP_DRIBBLE_PENALTY=false
}

export_penalty_on() {
  export PV_P9_WING_TRAP_DRIBBLE_PENALTY=true
  export PV_P9_WING_TRAP_PENALTY_VALUE=4.0
  export PV_P9_WING_TRAP_PENALTY_MAX=6.0
  export PV_P9_WING_TRAP_PENALTY_MIN_X=35.0
  export PV_P9_WING_TRAP_PENALTY_MAX_X=60.0
  export PV_P9_WING_TRAP_PENALTY_MIN_ABS_Y=18.0
  export PV_P9_WING_TRAP_PENALTY_REPEATED_BONUS=1.5
  export PV_P9_WING_TRAP_PENALTY_PRESSURE_BONUS=1.0
}

TARGET=5
MAX=9
MIN_WING_BASELINE=100
MIN_PENALTY_EXP=30
DURATION=120

echo "Building sample_player..."
BUILD_LOG="${AB_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK"

count_arm_stats() {
  local arm_root="$1"
  python3 "${ROOT}/script/analyze_p9_wing_trap_dribble_penalty_guarded_ab.py" \
    --count-stats "${arm_root}"
}

run_arm() {
  local label="$1"
  local penalty_flag="$2"
  export_flags_off
  if [[ "${penalty_flag}" == "true" ]]; then
    export_penalty_on
  fi
  export PV_ARCHIVE_DIR="${AB_ROOT}/${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== ${label} (UseP9WingTrapDribblePenalty=${penalty_flag}) ${TARGET}×${DURATION}s =========="
  "${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"
}

extend_arm() {
  local label="$1"
  local extra="$2"
  export PV_ARCHIVE_DIR="${AB_ROOT}/${label}"
  echo "Extending ${label} by ${extra} matches..."
  "${ROOT}/script/run_real_match_batch.sh" "${extra}" "${DURATION}"
}

export_flags_off

cat >"${AB_ROOT}/ab_meta.json" <<EOF
{
  "experiment": "p9_wing_trap_dribble_penalty_guarded_ab",
  "guarded_sanity_ref": "${GUARDED_SANITY}",
  "baseline_flag": false,
  "experiment_flag": true,
  "penalty_value": 4.0,
  "penalty_max": 6.0
}
EOF

run_arm baseline false
read -r WING_B ELIG_B APPL_B FLIP_B PF_B < <(count_arm_stats "${AB_ROOT}/baseline")
echo "baseline wing_events=${WING_B} penalty_applied=${APPL_B}"

if [[ "${WING_B}" -lt "${MIN_WING_BASELINE}" ]]; then
  EXTRA_B=$((MAX - TARGET))
  extend_arm baseline "${EXTRA_B}"
  read -r WING_B ELIG_B APPL_B FLIP_B PF_B < <(count_arm_stats "${AB_ROOT}/baseline")
fi

run_arm experiment true
read -r WING_E ELIG_E APPL_E FLIP_E PF_E < <(count_arm_stats "${AB_ROOT}/experiment")
echo "experiment wing_events=${WING_E} penalty_applied=${APPL_E} flipped=${FLIP_E}"

if [[ "${APPL_E}" -lt "${MIN_PENALTY_EXP}" ]]; then
  EXTRA_E=$((MAX - TARGET))
  extend_arm experiment "${EXTRA_E}"
  read -r WING_E ELIG_E APPL_E FLIP_E PF_E < <(count_arm_stats "${AB_ROOT}/experiment")
fi

python3 "${ROOT}/script/analyze_p9_wing_trap_dribble_penalty_guarded_ab.py" \
  --baseline "${AB_ROOT}/baseline" \
  --experiment "${AB_ROOT}/experiment" \
  --guarded-sanity "${GUARDED_SANITY}" \
  | tee "${AB_ROOT}/analysis_report.txt"

echo ""
echo "A/B root: ${AB_ROOT}"
echo "Restoring UseP9WingTrapDribblePenalty=false..."
python3 - <<'PY'
import json
for path in (
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json",
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/helios2025.json",
):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("ChainAction", {})["UseP9WingTrapDribblePenalty"] = False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    print("restored", path)
PY
