#!/usr/bin/env bash
# Run N isolated real matches in parallel waves and archive each match folder.
# Usage: ./script/run_real_match_batch_parallel.sh [count] [duration_seconds] [parallel_jobs]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COUNT="${1:-5}"
DURATION="${2:-300}"
PARALLEL_JOBS="${3:-2}"
PORT_BASE="${PV_PORT_BASE:-7000}"
PORT_STEP="${PV_PORT_STEP:-100}"
ARCHIVE_DIR="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/$(date +%Y%m%d_%H%M%S)}"
mkdir -p "${ARCHIVE_DIR}"

echo "Parallel batch run: ${COUNT} matches, ${DURATION}s each, jobs=${PARALLEL_JOBS}"
echo "Archive: ${ARCHIVE_DIR}"
echo "Port base: ${PORT_BASE} step: ${PORT_STEP}"

declare -a PIDS=()

run_wave() {
  local start_index="$1"
  local end_index="$2"
  PIDS=()

  for (( i=start_index; i<=end_index; ++i )); do
    local port=$((PORT_BASE + (i - 1) * PORT_STEP))
    echo ""
    echo "========== Parallel Match ${i}/${COUNT} (port ${port}) =========="
    "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${ARCHIVE_DIR}" "${i}" \
      > "${ARCHIVE_DIR}/match_${i}.runner.log" 2>&1 &
    PIDS+=("$!")
  done

  for pid in "${PIDS[@]}"; do
    wait "${pid}"
  done
}

i=1
while [ "${i}" -le "${COUNT}" ]; do
  wave_end=$((i + PARALLEL_JOBS - 1))
  if [ "${wave_end}" -gt "${COUNT}" ]; then
    wave_end="${COUNT}"
  fi
  run_wave "${i}" "${wave_end}"
  i=$((wave_end + 1))
done

echo ""
echo "Batch complete. Archive: ${ARCHIVE_DIR}"
