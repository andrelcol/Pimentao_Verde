#!/usr/bin/env bash
# Collect instrumented corpus for CenterInsideSelectionPreference probe validation.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
COLLECTION_ROOT="/tmp/pv_debug/batch_runs/center_inside_selection_preference_probe_collect_${STAMP}"
OUTPUT="/tmp/pv_debug/center_inside_selection_preference_probe.txt"
INITIAL_MATCHES=30
EXTEND_BLOCK=10
DURATION=120
MAX_MATCHES=60
MIN_OVERRIDE_POSS=15
MIN_PROBE_POSS=20

# shellcheck source=/dev/null
source "${ROOT}/script/center_inside_selection_preference_probe_env.sh"
export PV_ARCHIVE_DIR="${COLLECTION_ROOT}"

probe_stats() {
  python3 - <<PY "${COLLECTION_ROOT}" "${ROOT}/script"
import glob, json, os, sys
sys.path.insert(0, sys.argv[2])
from analyze_center_inside_selection_preference_probe import load_probes, poss_key
from analyze_attack_route_and_shape_selection_audit import (
    build_possessions, discover_matches, load_match_bundle
)
root = sys.argv[1]
probes = load_probes(root)
override = [p for p in probes if p.get("would_override")]
poss_all = len({poss_key(p) for p in probes})
poss_ov = len({poss_key(p) for p in override})
valid = 0
poss_total = 0
for md in discover_matches(root):
    b = load_match_bundle(md)
    if b.get("kicks"):
        valid += 1
        poss_total += len(build_possessions(b, root))
print(len(probes))
print(poss_all)
print(len(override))
print(poss_ov)
print(valid)
print(poss_total)
PY
}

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
  "experiment": "center_inside_selection_preference_probe_collect",
  "opponent": "HELIOS2025",
  "duration_s": ${DURATION},
  "flags": {
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true,
    "UseCenterInsideSelectionPreference": false
  }
}
EOF

TARGET="${INITIAL_MATCHES}"
echo "Collect: initial ${TARGET}×${DURATION}s → ${COLLECTION_ROOT}"
"${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"

read -r PROBE_EVENTS PROBE_POSS OVERRIDE_N OVERRIDE_POSS VALID POSS_TOTAL < <(probe_stats)
echo "stats: probe_events=${PROBE_EVENTS} probe_poss=${PROBE_POSS} override=${OVERRIDE_N} override_poss=${OVERRIDE_POSS} valid=${VALID} poss=${POSS_TOTAL}"

while [[ "${TARGET}" -lt "${MAX_MATCHES}" ]]; do
  if [[ "${OVERRIDE_POSS}" -ge "${MIN_OVERRIDE_POSS}" || "${PROBE_POSS}" -ge "${MIN_PROBE_POSS}" ]]; then
    echo "Stop: override_poss=${OVERRIDE_POSS} probe_poss=${PROBE_POSS}"
    break
  fi
  TARGET=$((TARGET + EXTEND_BLOCK))
  if [[ "${TARGET}" -gt "${MAX_MATCHES}" ]]; then
    TARGET="${MAX_MATCHES}"
  fi
  echo "Extending to ${TARGET} matches (override_poss=${OVERRIDE_POSS} < ${MIN_OVERRIDE_POSS})"
  "${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"
  read -r PROBE_EVENTS PROBE_POSS OVERRIDE_N OVERRIDE_POSS VALID POSS_TOTAL < <(probe_stats)
  echo "stats: probe_events=${PROBE_EVENTS} override_poss=${OVERRIDE_POSS} valid=${VALID}"
  if [[ "${TARGET}" -ge "${MAX_MATCHES}" ]]; then
    break
  fi
done

python3 "${ROOT}/script/analyze_center_inside_selection_preference_probe.py" \
  --batch-root "${COLLECTION_ROOT}" \
  --output "${OUTPUT}"

echo ""
echo "Collection complete."
echo "  batch: ${COLLECTION_ROOT}"
echo "  report: ${OUTPUT}"
echo "  probe_events=${PROBE_EVENTS} override_poss=${OVERRIDE_POSS} valid_matches=${VALID}"
