#!/usr/bin/env bash
# K0 touch shadow prospective smoke — 3 infrastructure arms; no apply / RCT.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOC="${ROOT}/docs/game_analysis/p9_pressure_relief_touch_v1"
TS="$(date +%Y%m%d_%H%M%S)"
OUT_BASE="${PV_K0_SMOKE_OUT:-/tmp/pv_debug/batch_runs/k0_touch_shadow_smoke_${TS}}"
PERSIST="${HOME}/Desktop/pv_debug_archives/k0_touch_shadow_smoke_${TS}"
PORT_BASE="${PV_PORT_BASE:-45000}"
DUR="${PV_K0_SMOKE_DUR:-90}"
NMAX="${PV_K0_SMOKE_MATCHES:-2}"

mkdir -p "${OUT_BASE}" "${PERSIST}"
echo "===== K0 shadow smoke dur=${DUR}s matches<=${NMAX} out=${OUT_BASE} ====="

python3 "${ROOT}/script/test_k0_touch_fixtures.py" | tee "${OUT_BASE}/fixtures.log"
grep -q FIXTURES_OK "${OUT_BASE}/fixtures.log"
PYTHONPATH="${ROOT}/script" python3 "${ROOT}/script/k0_historical_parity.py" | tee "${OUT_BASE}/historical_parity.log"
grep -q HISTORICAL_PARITY_OK "${OUT_BASE}/historical_parity.log" || grep -q '"verdict": "HISTORICAL_PARITY_OK"' "${DOC}/HISTORICAL_PARITY.json"

export PV_OPPONENT=helios2025
export PV_TRAINER_SCENARIO=safe_kickoff
export PV_SAFE_KICKOFF=1
export PV_SAFE_KICKOFF_REFEREE_PROBE=1
export PV_FAIL_ON_INVALID_REFEREE=1
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
export PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET=false
export PV_ENABLE_GAME_ANALYSIS_LOG=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0=false
export PV_DEBUG_ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}"

run_arm() {
  local arm="$1"
  local c3="$2"
  local k0="$3"
  local port_off="$4"
  local dest="${OUT_BASE}/arm_${arm}"
  rm -rf "${dest}"
  mkdir -p "${dest}"
  export PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION="${c3}"
  export PV_LOG_C3_HYBRID_SHADOW="${c3}"
  export PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_SHADOW="${k0}"
  export PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0=false
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="$((PORT_BASE + port_off))"
  echo "----- arm ${arm} c3=${c3} k0=${k0} port=${PV_PORT_BASE} -----" >&2
  bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${DUR}" 1 \
    >"${dest}/batch_runner.log" 2>&1 || true
}

# A: both false
run_arm A false false 0
# B: C3 only
run_arm B true false 40
# C: C3 + K0 shadow
run_arm C true true 80

python3 "${ROOT}/script/analyze_k0_shadow_smoke.py" "${OUT_BASE}" "${PERSIST}"
echo "SMOKE_DONE out=${OUT_BASE}"
