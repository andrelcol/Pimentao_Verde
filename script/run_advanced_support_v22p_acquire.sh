#!/usr/bin/env bash
# Gameplay-neutral acquisition for Advanced Support V2.2+pocket actuation traces.
# Does NOT create V2.3 or change tactical thresholds.
#
# Modes:
#   smoke     — 1 short match; validates infra; zero assignments → SMOKE_VALID_BUT_NO_EXPOSURE
#   acquire   — sequential matches until ≥8 assignments OR 5 valid matches
#   fixtures  — unit-style control-flow tests (no real match)
#
# Smoke does NOT require assignments (trigger is rare).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EXPOSURE_PY="${ROOT}/script/analyze_advanced_support_exposure.py"
TS="$(date +%Y%m%d_%H%M%S)"
TMP_BATCH="${PV_ACQUIRE_TMP:-/tmp/pv_debug/batch_runs/advanced_support_v22p_acquire_${TS}}"
mkdir -p "${TMP_BATCH}"

ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-}"
if [ -z "${ARCHIVE_ROOT}" ]; then
  echo "ERROR: PV_DEBUG_ARCHIVE_ROOT must be set for an auditável batch."
  echo "  export PV_DEBUG_ARCHIVE_ROOT=${HOME}/Desktop/pv_debug_archives"
  exit 2
fi
mkdir -p "${ARCHIVE_ROOT}"
PERSIST_DEST="${ARCHIVE_ROOT}/advanced_support_v22p_acquire_${TS}"
mkdir -p "${PERSIST_DEST}"

export PV_OPPONENT=helios2025
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=true
export PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=true
export PV_LOG_ADVANCED_SUPPORT_ACTUATION=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
# Do not override CarrierMinX / HoldCycles / MaxAssignmentDistance / pocket geometry.

MODE="${1:-smoke}"  # smoke | acquire | fixtures
DURATION_SMOKE="${PV_SMOKE_DURATION:-120}"
DURATION_ACQUIRE="${PV_ACQUIRE_DURATION:-300}"
MAX_MATCHES="${PV_ACQUIRE_MAX_MATCHES:-5}"
TARGET_ASSIGNMENTS="${PV_ACQUIRE_TARGET_ASSIGNMENTS:-8}"
PORT_BASE="${PV_PORT_BASE:-27300}"

echo "=== Advanced Support V2.2+pocket acquisition ==="
echo "  mode=${MODE}"
echo "  tmp_batch=${TMP_BATCH}"
echo "  persist=${PERSIST_DEST}"
echo "  V22=true pocket=true LogActuation=true CarrierMinX=(JSON default 18)"

ACCUM_JSON="${TMP_BATCH}/accum.json"
python3 - <<'PY' > "${ACCUM_JSON}"
import json
print(json.dumps({
  "eligible_carrier_snapshots": 0,
  "carrier_x_ge_gate": 0,
  "assignments": 0,
  "unique_assignment_ids": 0,
  "active_assignment_cycles": 0,
  "valid_matches": 0,
  "failed_matches": 0,
  "exposure_classes": {},
  "matches": [],
}))
PY

update_accum_from_match() {
  local match_dir="$1"
  local label="$2"
  python3 - "${EXPOSURE_PY}" "${ACCUM_JSON}" "${match_dir}" "${label}" <<'PY'
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("exp", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
accum_path, match_dir, label = sys.argv[2:5]
with open(accum_path, encoding="utf-8") as f:
    accum = json.load(f)
rep = mod.analyze_match(match_dir)
ok, errs = mod.validate_match_infrastructure(match_dir)
entry = {
    "label": label,
    "match_dir": match_dir,
    "ok": ok,
    "errors": errs,
    "exposure_class": rep["exposure_class"],
    "assignments": rep["assignments_created"],
    "unique_assignment_ids": rep["unique_assignment_ids"],
    "active_cycles": rep["D_active_assignment_cycles"],
    "carriers": rep["C_carriers_detected"],
    "carrier_x_gt_min_x": rep["carrier_x_stats"]["gt_min_x"],
    "carrier_min_x": rep["carrier_min_x_effective"],
}
accum["matches"].append(entry)
if ok:
    accum["valid_matches"] += 1
    accum["eligible_carrier_snapshots"] += rep["C_carriers_detected"]
    accum["carrier_x_ge_gate"] += rep["carrier_x_stats"]["gt_min_x"]
    accum["assignments"] += rep["assignments_created"]
    accum["unique_assignment_ids"] += rep["unique_assignment_ids"]
    accum["active_assignment_cycles"] += rep["D_active_assignment_cycles"]
    cls = rep["exposure_class"]
    accum["exposure_classes"][cls] = accum["exposure_classes"].get(cls, 0) + 1
else:
    accum["failed_matches"] += 1
with open(accum_path, "w", encoding="utf-8") as f:
    json.dump(accum, f, indent=2)
    f.write("\n")
print(json.dumps(entry))
PY
}

persist_tree() {
  mkdir -p "${PERSIST_DEST}"
  cp -a "${TMP_BATCH}/." "${PERSIST_DEST}/"
  {
    echo "timestamp=${TS}"
    echo "mode=${MODE}"
    echo "command=$0 $*"
    echo "git_commit=$(git -C "${ROOT}" rev-parse HEAD 2>/dev/null || echo unknown)"
    echo "git_diff_stat_task_scripts<<"
    git -C "${ROOT}" diff --stat -- \
      script/run_advanced_support_v22p_acquire.sh \
      script/analyze_advanced_support_exposure.py \
      script/test_advanced_support_acquire_runner.py \
      script/run_advanced_support_v22p_actuation_sanity.sh \
      script/run_real_match_isolated.sh \
      2>/dev/null || true
    echo ">>"
  } > "${PERSIST_DEST}/run_meta.txt"
  ( cd "${PERSIST_DEST}" && find . -type f \( \
      -name 'support_analysis.jsonl' -o -name 'match_meta.jsonl' -o \
      -name '*.rcg' -o -name '*.rcl' -o -name 'rcssserver.log' -o \
      -name 'accum.json' -o -name 'exposure_report.txt' \) -print0 \
      | sort -z | xargs -0 sha256sum ) > "${PERSIST_DEST}/checksums.sha256" || true
  echo "Persisted: ${PERSIST_DEST}"
  echo "${PERSIST_DEST}" > "${TMP_BATCH}/PERSISTENT_PATH.txt"
}

run_one_match() {
  local idx="$1"
  local dur="$2"
  local label="$3"
  local dest="${TMP_BATCH}/${label}"
  mkdir -p "${dest}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE=$((PORT_BASE + (idx - 1) * 100))
  echo ""
  echo "========== Match ${idx} (${dur}s port ${PV_PORT_BASE}) -> ${dest} =========="
  if ! "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${dur}" 1; then
    echo "WARN: match runner returned non-zero (keeping prior archives)"
  fi
  local match_dir
  # Trailing slash avoids matching match_N.runner.log
  match_dir="$(ls -td "${dest}"/match_*/ 2>/dev/null | head -1 || true)"
  match_dir="${match_dir%/}"
  if [ -z "${match_dir}" ] || [ ! -d "${match_dir}" ]; then
    echo "FAIL: no match archive under ${dest}"
    return 1
  fi
  mkdir -p "${PERSIST_DEST}/${label}"
  cp -a "${match_dir}" "${PERSIST_DEST}/${label}/"
  cp -a "${dest}/match_"*.runner.log "${PERSIST_DEST}/${label}/" 2>/dev/null || true
  update_accum_from_match "${match_dir}" "${label}"
  cp -a "${ACCUM_JSON}" "${PERSIST_DEST}/accum.json"
  python3 "${EXPOSURE_PY}" "${PERSIST_DEST}" \
    | tee "${PERSIST_DEST}/exposure_report.txt" >/dev/null || true
  python3 "${ROOT}/script/analyze_offensive_support.py" --actuation "${PERSIST_DEST}" \
    | tee "${PERSIST_DEST}/actuation_report.txt" >/dev/null || true
  return 0
}

validate_smoke_match() {
  local match_dir="$1"
  python3 - "${EXPOSURE_PY}" "${match_dir}" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("exp", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
ok, errs = mod.validate_match_infrastructure(sys.argv[2])
rep = mod.analyze_match(sys.argv[2])
print("VALIDATE", "OK" if ok else "FAIL", errs)
print("EXPOSURE_CLASS", rep["exposure_class"])
print("ASSIGNMENTS", rep["assignments_created"])
print("CARRIERS", rep["C_carriers_detected"])
print("CARRIER_GT_MINX", rep["carrier_x_stats"]["gt_min_x"])
print("MINX", rep["carrier_min_x_effective"])
sys.exit(0 if ok else 1)
PY
}

accum_get() {
  local key="$1"
  python3 -c "import json; print(json.load(open('${ACCUM_JSON}'))['${key}'])"
}

case "${MODE}" in
  fixtures)
    python3 "${ROOT}/script/test_advanced_support_acquire_runner.py"
    exit $?
    ;;
  smoke)
    run_one_match 1 "${DURATION_SMOKE}" smoke || true
    SMOKE_MATCH="$(ls -td "${TMP_BATCH}"/smoke/match_* 2>/dev/null | head -1 || true)"
    if [ -z "${SMOKE_MATCH}" ]; then
      echo "SMOKE_INVALID: no match dir / logs"
      persist_tree
      exit 1
    fi
    if ! validate_smoke_match "${SMOKE_MATCH}"; then
      echo "SMOKE_INVALID: configuration/logs/parser"
      persist_tree
      exit 1
    fi
    ASSIGN_N="$(accum_get assignments)"
    GATE_N="$(accum_get carrier_x_ge_gate)"
    if [ "${ASSIGN_N}" -le 0 ]; then
      echo "SMOKE_VALID_BUT_NO_EXPOSURE assignments=${ASSIGN_N} carrier_x>gate=${GATE_N}"
      echo "  (zero assignments is NOT an implementation failure; trigger is rare)"
    else
      echo "SMOKE_OK assignments=${ASSIGN_N}"
    fi
    persist_tree
    exit 0
    ;;
  acquire)
    if [ "${PV_SKIP_PRE_SMOKE:-0}" != "1" ]; then
      run_one_match 1 "${DURATION_SMOKE}" smoke || true
      SMOKE_MATCH="$(ls -td "${TMP_BATCH}"/smoke/match_* 2>/dev/null | head -1 || true)"
      if [ -z "${SMOKE_MATCH}" ] || ! validate_smoke_match "${SMOKE_MATCH}"; then
        echo "SMOKE_INVALID — abort acquire"
        persist_tree
        exit 1
      fi
      ASSIGN_N="$(accum_get assignments)"
      if [ "${ASSIGN_N}" -le 0 ]; then
        echo "SMOKE_VALID_BUT_NO_EXPOSURE — continuing acquire batch (policy)"
      else
        echo "SMOKE_OK — continuing acquire batch"
      fi
      START_IDX=2
    else
      START_IDX=1
    fi

    for ((i=START_IDX; i<=MAX_MATCHES; i++)); do
      ASSIGN_N="$(accum_get unique_assignment_ids)"
      if [ "${ASSIGN_N}" -le 0 ]; then
        ASSIGN_N="$(accum_get assignments)"
      fi
      VALID_N="$(accum_get valid_matches)"
      if [ "${ASSIGN_N}" -ge "${TARGET_ASSIGNMENTS}" ]; then
        echo "STOP: reached ${ASSIGN_N} assignments (target ${TARGET_ASSIGNMENTS})"
        break
      fi
      if [ "${VALID_N}" -ge "${MAX_MATCHES}" ]; then
        echo "STOP: reached ${VALID_N} valid matches"
        break
      fi
      run_one_match "${i}" "${DURATION_ACQUIRE}" "match_${i}" || true
      ASSIGN_N="$(accum_get unique_assignment_ids)"
      if [ "${ASSIGN_N}" -le 0 ]; then
        ASSIGN_N="$(accum_get assignments)"
      fi
      VALID_N="$(accum_get valid_matches)"
      echo "ACCUM assignments~=${ASSIGN_N} valid_matches=${VALID_N}"
      if [ "${ASSIGN_N}" -ge "${TARGET_ASSIGNMENTS}" ]; then
        echo "STOP: reached assignment target"
        break
      fi
      if [ "${VALID_N}" -ge "${MAX_MATCHES}" ]; then
        echo "STOP: reached max valid matches"
        break
      fi
    done
    persist_tree
    echo "DONE persist=${PERSIST_DEST}"
    cat "${ACCUM_JSON}"
    ;;
  *)
    echo "Usage: $0 smoke|acquire|fixtures"
    exit 2
    ;;
esac
