#!/usr/bin/env bash
# BlockedWingInsideDribblePreference mini A/B vs HELIOS (3x300 each arm).

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/blocked_wing_inside_preference_ab_${STAMP}"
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

cd "${ROOT}/build" && cmake --build . -j"$(nproc)"

run_arm() {
  local label="$1"
  local pref="$2"
  export PV_BLOCKED_WING_INSIDE_PREFERENCE="${pref}"
  export PV_BLOCKED_WING_INSIDE_MAX_SCORE_GAP=0.5
  export PV_BLOCKED_WING_INSIDE_MIN_ABS_Y_REDUCTION=2.0
  export PV_BLOCKED_WING_INSIDE_MAX_PER_POSSESSION=1
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== ${label} (UseBlockedWingInsideDribblePreference=${pref}) =========="
  "${ROOT}/script/run_real_match_batch.sh" 3 300
}

run_arm baseline false
run_arm experiment true

echo ""
echo "Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_blocked_wing_inside_preference_ab.py" --root "${ARCHIVE_ROOT}"

# Restore default in repo JSON (already false; explicit touch for audit)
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
