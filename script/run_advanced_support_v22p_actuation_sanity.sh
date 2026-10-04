#!/usr/bin/env bash
# Gameplay-neutral sanity: V2.2+pocket + LogAdvancedSupportActuation vs HELIOS.
# Does NOT create V2.3 or change tactical thresholds.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TS="$(date +%Y%m%d_%H%M%S)"
TMP_BATCH="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/advanced_support_v22p_actuation_${TS}}"
mkdir -p "${TMP_BATCH}"

ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-}"
if [ -z "${ARCHIVE_ROOT}" ]; then
  echo "WARN: PV_DEBUG_ARCHIVE_ROOT not set."
  echo "  Batch will run under: ${TMP_BATCH}"
  echo "  For an auditável copy, re-run with e.g.:"
  echo "    export PV_DEBUG_ARCHIVE_ROOT=${HOME}/Desktop/pv_debug_archives"
  echo "  Continuing with /tmp only for this smoke/sanity."
fi

export PV_OPPONENT=helios2025
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
# Exact V2.2+pocket variant (defaults already in JSON; enable only the feature flag)
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=true
export PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=true
# Do not override HoldCycles / MaxAssignmentDistance / MaxRunnerCarrierDistance / pocket geometry.
export PV_LOG_ADVANCED_SUPPORT_ACTUATION=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false

MODE="${1:-smoke}"  # smoke | full
DURATION_SMOKE="${PV_SMOKE_DURATION:-90}"
DURATION_FULL="${PV_FULL_DURATION:-300}"
N_FULL="${PV_FULL_MATCHES:-3}"

echo "=== Advanced Support V2.2+pocket actuation sanity ==="
echo "  mode=${MODE}"
echo "  tmp_batch=${TMP_BATCH}"
echo "  archive_root=${ARCHIVE_ROOT:-"(none)"}"
echo "  V22=true pocket=true LogActuation=true"

run_batch() {
  local n="$1"
  local dur="$2"
  local label="$3"
  local dest="${TMP_BATCH}/${label}"
  mkdir -p "${dest}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="${PV_PORT_BASE:-27000}"
  echo "Running ${n} x ${dur}s -> ${dest}"
  "${ROOT}/script/run_real_match_batch_parallel.sh" "${n}" "${dur}" 1
}

persist_archive() {
  local src="$1"
  if [ -z "${ARCHIVE_ROOT}" ]; then
    echo "No PV_DEBUG_ARCHIVE_ROOT; leaving results in ${src}"
    return 0
  fi
  mkdir -p "${ARCHIVE_ROOT}"
  local dest="${ARCHIVE_ROOT}/advanced_support_v22p_actuation_${TS}"
  mkdir -p "${dest}"
  cp -a "${src}/." "${dest}/"
  {
    echo "timestamp=${TS}"
    echo "command=$0 $*"
    echo "git_commit=$(git -C "${ROOT}" rev-parse HEAD 2>/dev/null || echo unknown)"
    echo "git_diff_stat<<"
    git -C "${ROOT}" diff --stat || true
    echo ">>"
  } > "${dest}/run_meta.txt"
  ( cd "${dest}" && find . -type f \( -name 'support_analysis.jsonl' -o -name '*.rcg' -o -name '*.rcl' -o -name 'match_meta.jsonl' -o -name 'rcssserver.log' \) -print0 \
      | sort -z | xargs -0 sha256sum ) > "${dest}/checksums.sha256" || true
  echo "Persisted archive: ${dest}"
  echo "${dest}" > "${TMP_BATCH}/PERSISTENT_PATH.txt"
}

analyze() {
  local dest="$1"
  python3 "${ROOT}/script/analyze_offensive_support.py" --actuation "${dest}" \
    | tee "${dest}/actuation_report.txt"
}

# Smoke: 1 short match
run_batch 1 "${DURATION_SMOKE}" smoke
SMOKE_DIR="$(ls -td "${TMP_BATCH}"/smoke/match_* 2>/dev/null | head -1 || true)"
if [ -z "${SMOKE_DIR}" ]; then
  # batch parallel may nest differently
  SMOKE_ROOT="${TMP_BATCH}/smoke"
else
  SMOKE_ROOT="${TMP_BATCH}/smoke"
fi

analyze "${SMOKE_ROOT}" || true

ASSIGN_N=$(python3 - <<PY
import glob, json, os
root="${SMOKE_ROOT}"
n=0
for path in glob.glob(os.path.join(root, "**", "support_analysis.jsonl"), recursive=True):
    with open(path) as f:
        for line in f:
            try:
                o=json.loads(line)
            except Exception:
                continue
            if o.get("type")=="advanced_support_actuation" and o.get("assignment_created"):
                n+=1
            if o.get("type")=="advanced_offensive_support" and o.get("assignment_created"):
                n+=1
print(n)
PY
)

echo "Smoke assignment_created events (approx): ${ASSIGN_N}"
echo "NOTE: prefer script/run_advanced_support_v22p_acquire.sh for acquisition policy."
echo "  Zero assignments in smoke is SMOKE_VALID_BUT_NO_EXPOSURE (not an impl failure)."
if [ "${ASSIGN_N}" -le 0 ]; then
  echo "SMOKE_VALID_BUT_NO_EXPOSURE"
else
  echo "SMOKE_OK"
fi
if [ "${MODE}" = "smoke" ]; then
  persist_archive "${TMP_BATCH}"
  exit 0
fi

# full mode: do not abort solely due to zero smoke assignments
run_batch "${N_FULL}" "${DURATION_FULL}" full
analyze "${TMP_BATCH}/full" || true
persist_archive "${TMP_BATCH}"
echo "DONE tmp=${TMP_BATCH}"
