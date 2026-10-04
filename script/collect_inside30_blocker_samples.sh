#!/usr/bin/env bash
# Collect HELIOS matches until >= TARGET detailed inside30 blocker events or MAX_MATCHES.
# Usage: ./script/collect_inside30_blocker_samples.sh [target_events] [max_matches] [duration_sec]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET_EVENTS="${1:-20}"
MAX_MATCHES="${2:-10}"
DURATION="${3:-300}"
PORT_BASE="${PV_PORT_BASE:-7000}"
PORT_STEP="${PV_PORT_STEP:-100}"

ARCHIVE_DIR="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/inside30_blocker_collect_$(date +%Y%m%d_%H%M%S)}"
mkdir -p "${ARCHIVE_DIR}"

HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
if [ ! -x "${HELIOS_DIR}/start.sh" ]; then
  echo "ERRO: HELIOS not found at ${HELIOS_DIR}" >&2
  exit 1
fi

echo "Collect inside30 blocker samples"
echo "  Archive: ${ARCHIVE_DIR}"
echo "  Target events (with target_block_details): ${TARGET_EVENTS}"
echo "  Max matches: ${MAX_MATCHES}"
echo "  Duration per match: ${DURATION}s"
echo "  HELIOS: ${HELIOS_DIR}"

if [ ! -x "${ROOT}/build/src/sample_player" ]; then
  echo "Building team (instrumentation must be current)..."
  "${ROOT}/script/build_all.sh"
fi

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR}"
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_LINE_BREAK_PASS_PREFERENCE_ENABLE=false
export PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE=false
export PV_SIDE_AWARE_SHOOT_GOAL=false

TOTAL_DETAILED=0

for (( i=1; i<=MAX_MATCHES; ++i )); do
  port=$((PORT_BASE + (i - 1) * PORT_STEP))
  echo ""
  echo "========== Match ${i}/${MAX_MATCHES} (port ${port}) =========="
  "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${ARCHIVE_DIR}" "${i}"

  stats="$("${ROOT}/script/count_inside30_blocker_events.py" "${ARCHIVE_DIR}" --json)"
  inside30="$(echo "${stats}" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['inside30_t25_zero_deduped'])")"
  detailed="$(echo "${stats}" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['with_target_block_details'])")"
  gate_none="$(echo "${stats}" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['gate_none'])")"

  echo "  Post-match: inside30_t25_zero=${inside30} with_target_block_details=${detailed} gate_none_inside30=${gate_none}"
  TOTAL_DETAILED="${detailed}"

  if [ "${TOTAL_DETAILED}" -ge "${TARGET_EVENTS}" ]; then
    echo ""
    echo "Target reached: ${TOTAL_DETAILED} >= ${TARGET_EVENTS}"
    break
  fi
done

echo ""
echo "Collection finished."
echo "  Archive: ${ARCHIVE_DIR}"
echo "  Total with_target_block_details: ${TOTAL_DETAILED}"
echo ""
"${ROOT}/script/count_inside30_blocker_events.py" "${ARCHIVE_DIR}"
