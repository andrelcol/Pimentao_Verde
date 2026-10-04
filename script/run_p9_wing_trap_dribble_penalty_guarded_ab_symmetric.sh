#!/usr/bin/env bash
# P9WingTrapDribblePenalty guarded symmetric A/B: 9 valid matches per arm (extend to 12 if wing<70).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
AB_ROOT="/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_symmetric_${STAMP}"
PRIOR_AB="/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237"
GUARDED_SANITY="/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333"
mkdir -p "${AB_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=50
export PV_PORT_BASE=13050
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

TARGET=9
MAX=12
MIN_WING=70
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
  python3 "${ROOT}/script/analyze_p9_wing_trap_dribble_penalty_guarded_ab_symmetric.py" \
    --count-stats "${arm_root}"
}

count_valid_matches() {
  local arm_root="$1"
  find "${arm_root}" -maxdepth 1 -type d -name 'match_*' | while read -r md; do
    if [ -f "${md}/archive_validation.json" ] && python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('valid'))" "${md}/archive_validation.json" | grep -q True; then
      echo 1
    fi
  done | wc -l
}

run_arm_until_target() {
  local label="$1"
  local penalty_flag="$2"
  export_flags_off
  if [[ "${penalty_flag}" == "true" ]]; then
    export_penalty_on
  fi
  export PV_ARCHIVE_DIR="${AB_ROOT}/${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"

  local valid
  valid="$(count_valid_matches "${PV_ARCHIVE_DIR}")"
  local need=$((TARGET - valid))
  if [[ "${need}" -le 0 ]]; then
    echo "${label}: already has ${valid} valid matches"
    return 0
  fi
  echo ""
  echo "========== ${label} (UseP9WingTrapDribblePenalty=${penalty_flag}) need ${need} more → ${TARGET}×${DURATION}s =========="
  "${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"
}

extend_arm() {
  local label="$1"
  export_flags_off
  if [[ "${label}" == "experiment" ]]; then
    export_penalty_on
  fi
  export PV_ARCHIVE_DIR="${AB_ROOT}/${label}"
  local valid
  valid="$(count_valid_matches "${PV_ARCHIVE_DIR}")"
  if [[ "${valid}" -ge "${MAX}" ]]; then
    echo "${label}: already ${valid} valid (max ${MAX}), skip extend"
    return 0
  fi
  echo "Extending ${label}: ${valid}→${MAX} valid (wing events < ${MIN_WING})..."
  "${ROOT}/script/run_real_match_batch.sh" "${MAX}" "${DURATION}"
}

maybe_extend_wing() {
  local label="$1"
  read -r WING _ _ _ _ < <(count_arm_stats "${AB_ROOT}/${label}")
  local valid
  valid="$(count_valid_matches "${AB_ROOT}/${label}")"
  echo "${label}: valid=${valid} wing_events=${WING}"
  if [[ "${WING}" -lt "${MIN_WING}" && "${valid}" -lt "${MAX}" ]]; then
    extend_arm "${label}" $((MAX - valid))
    read -r WING _ _ _ _ < <(count_arm_stats "${AB_ROOT}/${label}")
    valid="$(count_valid_matches "${AB_ROOT}/${label}")"
    echo "${label} after extend: valid=${valid} wing_events=${WING}"
  fi
}

export_flags_off

cat >"${AB_ROOT}/ab_meta.json" <<EOF
{
  "experiment": "p9_wing_trap_dribble_penalty_guarded_ab_symmetric",
  "prior_ab": "${PRIOR_AB}",
  "guarded_sanity_ref": "${GUARDED_SANITY}",
  "target_valid_per_arm": ${TARGET},
  "max_valid_per_arm": ${MAX},
  "min_wing_events": ${MIN_WING},
  "baseline_flag": false,
  "experiment_flag": true,
  "penalty_value": 4.0,
  "penalty_max": 6.0
}
EOF

run_arm_until_target baseline false
maybe_extend_wing baseline

run_arm_until_target experiment true
maybe_extend_wing experiment

python3 "${ROOT}/script/analyze_p9_wing_trap_dribble_penalty_guarded_ab_symmetric.py" \
  --baseline "${AB_ROOT}/baseline" \
  --experiment "${AB_ROOT}/experiment" \
  --prior-ab "${PRIOR_AB}" \
  --guarded-sanity "${GUARDED_SANITY}" \
  --ab-root "${AB_ROOT}" \
  --max-slot "${TARGET}" \
  | tee "${AB_ROOT}/analysis_report.txt"

echo ""
echo "Symmetric A/B root: ${AB_ROOT}"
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
