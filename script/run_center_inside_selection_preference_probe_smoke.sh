#!/usr/bin/env bash
# Smoke test: 5×120s vs HELIOS — validate center_inside_selection_preference_probe emission.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
COLLECTION_ROOT="/tmp/pv_debug/batch_runs/center_inside_selection_preference_probe_smoke_${STAMP}"
OUTPUT="/tmp/pv_debug/center_inside_selection_preference_probe_smoke.txt"
SMOKE_MATCHES=5
DURATION=120

# shellcheck source=/dev/null
source "${ROOT}/script/center_inside_selection_preference_probe_env.sh"
export PV_ARCHIVE_DIR="${COLLECTION_ROOT}"

mkdir -p "${COLLECTION_ROOT}"

echo "Building sample_player..."
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${COLLECTION_ROOT}/build.log" 2>&1); then
  echo "Build FAILED"
  tail -30 "${COLLECTION_ROOT}/build.log"
  exit 1
fi
echo "Build OK"

cat >"${COLLECTION_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "center_inside_selection_preference_probe_smoke",
  "opponent": "HELIOS2025",
  "duration_s": ${DURATION},
  "matches": ${SMOKE_MATCHES},
  "flags": {
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true,
    "UseCenterInsideSelectionPreference": false
  }
}
EOF

echo "Smoke batch: ${SMOKE_MATCHES}×${DURATION}s → ${COLLECTION_ROOT}"
"${ROOT}/script/run_real_match_batch.sh" "${SMOKE_MATCHES}" "${DURATION}"

python3 "${ROOT}/script/analyze_center_inside_selection_preference_probe.py" \
  --batch-root "${COLLECTION_ROOT}" \
  --output "${OUTPUT}"

echo ""
echo "Smoke complete."
echo "  batch: ${COLLECTION_ROOT}"
echo "  report: ${OUTPUT}"
