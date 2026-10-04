#!/usr/bin/env bash
# Collect: 30×120s vs HELIOS — U10SecondLineRunnerProbe corpus (max 2 parallel jobs).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
COLLECTION_ROOT="/tmp/pv_debug/batch_runs/u10_second_line_runner_probe_collect_${STAMP}"
OUTPUT="/tmp/pv_debug/u10_second_line_runner_probe.txt"
TARGET_VALID=30
DURATION=120
DISK_STOP_GB=8

# shellcheck source=/dev/null
source "${ROOT}/script/u10_second_line_runner_probe_env.sh"
export PV_ARCHIVE_DIR="${COLLECTION_ROOT}"
export PV_PARALLEL_JOBS="${PV_PARALLEL_JOBS:-2}"

df_avail_gb() {
  df -h / | awk 'NR==2 {gsub(/[^0-9.]/, "", $4); if ($4 ~ /G/) gsub(/G/, "", $4); print int($4+0.5)}'
}

AVAIL=$(df_avail_gb)
echo "Disk before: ${AVAIL}G free"
if (( AVAIL < DISK_STOP_GB )); then
  echo "ABORT: disk ${AVAIL}G < ${DISK_STOP_GB}G"
  exit 1
fi

mkdir -p "${COLLECTION_ROOT}"

echo "Building sample_player..."
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${COLLECTION_ROOT}/build.log" 2>&1); then
  echo "Build FAILED"
  tail -30 "${COLLECTION_ROOT}/build.log"
  exit 1
fi
echo "Build OK"

cat >"${COLLECTION_ROOT}/disk_guard.json" <<EOF
{"preflight_avail_gb": ${AVAIL}, "parallel_jobs": ${PV_PARALLEL_JOBS}}
EOF

cat >"${COLLECTION_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "u10_second_line_runner_probe_collect",
  "opponent": "HELIOS2025",
  "duration_s": ${DURATION},
  "target_valid": ${TARGET_VALID},
  "parallel_jobs": ${PV_PARALLEL_JOBS},
  "flags": {
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true,
    "EnableU10SecondLineRunnerProbe": true,
    "UseCenterInsideSelectionPreference": false
  }
}
EOF

echo "Collect: ${TARGET_VALID}×${DURATION}s jobs=${PV_PARALLEL_JOBS} → ${COLLECTION_ROOT}"
"${ROOT}/script/run_real_match_batch_parallel.sh" "${TARGET_VALID}" "${DURATION}" "${PV_PARALLEL_JOBS}"

AVAIL_AFTER=$(df_avail_gb)
python3 - <<PY "${COLLECTION_ROOT}/disk_guard.json" "${AVAIL_AFTER}"
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    d = json.load(f)
d["avail_gb_after"] = int(sys.argv[2])
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
PY

python3 "${ROOT}/script/analyze_u10_second_line_runner_probe.py" \
  --batch-root "${COLLECTION_ROOT}" \
  --output "${OUTPUT}"

echo ""
echo "Collect complete."
echo "  batch: ${COLLECTION_ROOT}"
echo "  report: ${OUTPUT}"
echo "  disk after: ${AVAIL_AFTER}G"
