#!/usr/bin/env bash
# BlockedWingInsideDribblePreference A/B vs HELIOS — gates calibrated by offline sweep (5x300 each arm).
# Sweep best: MinAbsYReduction=0.75, MaxScoreGap=1.5, MinNearestOpponentDist=1.0 (~3 applies / 3x300).

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/blocked_wing_inside_preference_ab_calibrated_${STAMP}"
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
export PV_FINAL_APPROACH_CUTIN_DRIBBLE=false

# Calibrated gate params (experiment arm only; baseline ignores preference flag)
export PV_BLOCKED_WING_INSIDE_MAX_SCORE_GAP=1.5
export PV_BLOCKED_WING_INSIDE_MIN_ABS_Y_REDUCTION=0.75
export PV_BLOCKED_WING_INSIDE_MIN_NEAREST_OPPONENT_DIST=1.0
export PV_BLOCKED_WING_INSIDE_MAX_PER_POSSESSION=1

BUILD_LOG="${ARCHIVE_ROOT}/build.log"
echo "Building..." | tee "${BUILD_LOG}"
if (cd "${ROOT}/build" && cmake --build . -j"$(nproc)" >>"${BUILD_LOG}" 2>&1); then
  echo "BUILD_OK" >>"${BUILD_LOG}"
  BUILD_OK=1
else
  echo "BUILD_FAILED" >>"${BUILD_LOG}"
  BUILD_OK=0
fi

run_arm() {
  local label="$1"
  local pref="$2"
  export PV_BLOCKED_WING_INSIDE_PREFERENCE="${pref}"
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== ${label} (UseBlockedWingInsideDribblePreference=${pref}) =========="
  echo "  gates: MinAbsYReduction=0.75 MaxScoreGap=1.5 MinNearestOpponentDist=1.0 MaxPerPossession=1"
  "${ROOT}/script/run_real_match_batch.sh" 5 300
}

if [[ "${BUILD_OK}" -eq 1 ]]; then
  run_arm baseline false
  run_arm experiment true
else
  echo "Skipping matches — build failed. See ${BUILD_LOG}"
fi

echo ""
echo "Archive: ${ARCHIVE_ROOT}"

python3 "${ROOT}/script/analyze_blocked_wing_inside_preference_ab.py" \
  --root "${ARCHIVE_ROOT}" \
  --build-ok=$([[ "${BUILD_OK}" -eq 1 ]] && echo true || echo false) \
  --prev-ab /tmp/pv_debug/batch_runs/blocked_wing_inside_preference_ab_20260528_204035 \
  --sweep-expected-applies 5 \
  --matches-per-arm 5

# Restore default in repo JSON
python3 - <<'PY'
import json
for path in [
    "src/data/settings/pimentao_verde.json",
    "src/data/settings/helios2025.json",
]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("ChainAction", {})["UseBlockedWingInsideDribblePreference"] = False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
print("Restored UseBlockedWingInsideDribblePreference=false in JSON")
PY
