#!/usr/bin/env bash
# Parallel confirmatory A/B: CenterInsideSelectionPreference (A=log-only, B=behavior).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
AB_ROOT="/tmp/pv_debug/batch_runs/center_inside_selection_preference_ab_confirm_${STAMP}"
ARM_A="${AB_ROOT}/arm_a"
ARM_B="${AB_ROOT}/arm_b"
OUTPUT="/tmp/pv_debug/center_inside_selection_preference_ab_confirm.txt"
ANALYZER_RC=0
DURATION="${PV_AB_DURATION:-120}"
DISK_MIN_GB="${PV_AB_DISK_MIN_GB:-20}"
DISK_STOP_GB="${PV_AB_DISK_STOP_GB:-8}"
DISK_HIGH_PARALLEL_GB="${PV_AB_DISK_HIGH_PARALLEL_GB:-40}"
TARGET_PER_ARM="${PV_AB_TARGET_PER_ARM:-60}"
LOW_SAMPLE=0
START_TS=$(date +%s)
FAIL_FAST_CONSEC="${PV_AB_FAIL_FAST_CONSEC:-3}"
ABORT_REASON=""

PRESERVE_BATCHES=(
  "center_inside_selection_preference_probe_collect_20260702_234343"
  "center_inside_selection_preference_sanity_20260703_094327"
)

# shellcheck source=/dev/null
source "${ROOT}/script/center_inside_selection_preference_probe_env.sh"

NPROC=$(nproc)
if [[ -z "${PV_PARALLEL_JOBS:-}" ]]; then
  PV_PARALLEL_JOBS=2
fi
PARALLEL_JOBS="${PV_PARALLEL_JOBS}"
PORT_BASE="${PV_AB_PORT_BASE:-17000}"
PORT_STEP="${PV_AB_PORT_STEP:-100}"
MAX_ATTEMPTS="${PV_AB_MAX_ATTEMPTS:-400}"
MATCH_TIMEOUT=$(( DURATION + 240 ))

declare -a CHILD_PIDS=()

restore_json() {
  python3 - <<'PY' "${ROOT}/src/data/settings/pimentao_verde.json" "${ROOT}/src/data/settings/helios2025.json"
import json, os, sys
for path in sys.argv[1:]:
    if not os.path.isfile(path) or os.path.getsize(path) < 2:
        print(f"ERRO: missing or empty JSON: {path}", file=sys.stderr)
        continue
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    ca = data.setdefault("ChainAction", {})
    ca["UseCenterInsideSelectionPreference"] = False
    tmp = path + ".restore_tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    os.replace(tmp, path)
PY
}

validate_repo_json() {
  python3 - <<'PY' "${ROOT}/src/data/settings/pimentao_verde.json" "${ROOT}/src/data/settings/helios2025.json"
import json, os, sys
for path in sys.argv[1:]:
    if not os.path.isfile(path) or os.path.getsize(path) < 2:
        print(f"ABORT: missing or empty JSON: {path}", file=sys.stderr)
        sys.exit(1)
    with open(path, encoding="utf-8") as f:
        json.load(f)
print("repo JSON OK")
PY
}

kill_orphans() {
  for pid in "${CHILD_PIDS[@]:-}"; do
    kill "${pid}" 2>/dev/null || true
  done
  pkill -f "rcssserver -p ${PORT_BASE}" 2>/dev/null || true
  for (( slot=1; slot<=512; ++slot )); do
    p=$(( PORT_BASE + slot * PORT_STEP ))
    pkill -f " -p ${p}" 2>/dev/null || true
    pkill -f " -p $((p + 1))" 2>/dev/null || true
  done
}

cleanup_parallel_temps() {
  rm -rf /tmp/pv_parallel_debug /tmp/pv_parallel_logs /tmp/pv_parallel_runtime /tmp/pv_parallel_opponent
}

cleanup_failed_ab_batches() {
  while IFS= read -r d; do
    base=$(basename "${d}")
    keep=0
    for p in "${PRESERVE_BATCHES[@]}"; do
      if [[ "${base}" == "${p}" ]]; then keep=1; break; fi
    done
    if (( keep == 0 )) && [[ "${base}" == center_inside_selection_preference_ab_confirm_* ]]; then
      rm -rf "${d}"
    fi
  done < <(find /tmp/pv_debug/batch_runs -mindepth 1 -maxdepth 1 -type d 2>/dev/null || true)
}

cleanup_job_temps() {
  local idx="$1"
  local port="$2"
  local run_id="match_${idx}_port_${port}"
  rm -rf \
    "/tmp/pv_parallel_debug/${run_id}" \
    "/tmp/pv_parallel_logs/${run_id}" \
    "/tmp/pv_parallel_runtime/${run_id}" \
    "/tmp/pv_parallel_opponent/${run_id}_helios"
}

cleanup_exit() {
  kill_orphans
  cleanup_parallel_temps
  restore_json
}
trap cleanup_exit EXIT INT TERM

df_avail_gb() {
  df -h / | awk 'NR==2 {
    gsub(/[^0-9.]/, "", $4)
    if ($4 ~ /G/) { gsub(/G/, "", $4) }
    print int($4+0.5)
  }'
}

disk_snapshot() {
  local label="$1"
  local out="${AB_ROOT}/disk_preflight.txt"
  mkdir -p "${AB_ROOT}"
  {
    echo "=== ${label} $(date -Iseconds) ==="
    df -h /
    echo ""
    echo "--- /tmp top ---"
    du -h --max-depth=1 /tmp 2>/dev/null | sort -h | tail -30 || true
    echo ""
    echo "--- batch_runs ---"
    du -h --max-depth=1 /tmp/pv_debug/batch_runs 2>/dev/null | sort -h | tail -30 || true
    echo ""
    echo "--- pv_parallel / pv_debug ---"
    du -h --max-depth=1 /tmp 2>/dev/null | grep -E "pv_parallel|pv_debug|pv_parallel_opponent" || true
    echo ""
  } >>"${out}"
  echo "Disk snapshot (${label}): $(df -h / | awk 'NR==2 {print $4" free, "$5" used"}')"
}

disk_preflight() {
  mkdir -p "${AB_ROOT}"
  disk_snapshot "preflight_before"
  local avail removed=""
  avail=$(df_avail_gb)
  if (( avail < DISK_MIN_GB )); then
    echo "Disk low (${avail}G < ${DISK_MIN_GB}G): cleaning parallel temps and failed AB batches..."
    cleanup_parallel_temps
    cleanup_failed_ab_batches
    removed="pv_parallel_* failed_ab_batches"
    avail=$(df_avail_gb)
  fi
  disk_snapshot "preflight_after_cleanup"
  if (( avail < DISK_MIN_GB )); then
    echo "ABORT: insufficient disk (${avail}G free, need ${DISK_MIN_GB}G). Not starting A/B." 1>&2
    ABORT_REASON="insufficient_disk_preflight"
    exit 1
  fi
  if (( avail < DISK_HIGH_PARALLEL_GB )) && (( PARALLEL_JOBS > 2 )); then
    echo "Disk ${avail}G < ${DISK_HIGH_PARALLEL_GB}G: capping parallel jobs ${PARALLEL_JOBS} -> 2"
    PARALLEL_JOBS=2
  fi
  if [[ -n "${PV_AB_LOW_SAMPLE:-}" && "${PV_AB_LOW_SAMPLE}" != "0" ]]; then
    TARGET_PER_ARM=30
    LOW_SAMPLE=1
  elif (( avail < DISK_MIN_GB + 5 )); then
    TARGET_PER_ARM=30
    LOW_SAMPLE=1
    echo "LOW_SAMPLE: ${avail}G free — target ${TARGET_PER_ARM}+${TARGET_PER_ARM} per arm"
  fi
  cat >"${AB_ROOT}/disk_guard.json" <<EOF
{
  "preflight_before_cleanup_gb": ${avail},
  "avail_gb_after": ${avail},
  "removed": "${removed}",
  "parallel_jobs": ${PARALLEL_JOBS},
  "nproc": ${NPROC},
  "target_per_arm": ${TARGET_PER_ARM},
  "low_sample": ${LOW_SAMPLE},
  "duration_s": ${DURATION},
  "disk_min_gb": ${DISK_MIN_GB},
  "disk_stop_gb": ${DISK_STOP_GB},
  "fail_fast_consec": ${FAIL_FAST_CONSEC}
}
EOF
  echo "Preflight OK: ${avail}G free | jobs=${PARALLEL_JOBS} | target=${TARGET_PER_ARM}/arm"
}

wave_disk_guard() {
  local avail
  avail=$(df_avail_gb)
  if (( avail >= DISK_STOP_GB )); then
    return 0
  fi
  echo "Disk critical (${avail}G < ${DISK_STOP_GB}G): cleaning parallel temps before abort..."
  cleanup_parallel_temps
  avail=$(df_avail_gb)
  disk_snapshot "wave_abort_${avail}g"
  if (( avail < DISK_STOP_GB )); then
    ABORT_REASON="disk_critical_during_run"
    echo "ABORT: disk ${avail}G free (< ${DISK_STOP_GB}G). Stopping batch." 1>&2
    return 1
  fi
  return 0
}

write_arm_summary() {
  local arm_dir="$1"
  python3 - <<PY "${arm_dir}" "${TARGET_PER_ARM}"
import glob, json, os, sys
arm = sys.argv[1]
target = int(sys.argv[2])
rows = []
for d in sorted(glob.glob(os.path.join(arm, "match_*"))):
    vpath = os.path.join(d, "archive_validation.json")
    if os.path.isfile(vpath):
        with open(vpath, encoding="utf-8") as f:
            rows.append(json.load(f))
out = {
    "archive": arm,
    "requested_matches": target,
    "valid_matches": sum(1 for r in rows if r.get("valid")),
    "invalid_matches": sum(1 for r in rows if not r.get("valid")),
    "matches": rows,
}
path = os.path.join(arm, "batch_validation_summary.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(f"Wrote {path} valid={out['valid_matches']}")
PY
}

run_one_match() {
  local arm="$1"
  local slot="$2"
  local port="$3"
  local archive="$4"
  local idx="$5"
  local pref=false
  if [[ "${arm}" == "b" ]]; then pref=true; fi
  export PV_CENTER_INSIDE_SELECTION_PREFERENCE="${pref}"
  export PV_ARCHIVE_DIR="${archive}"
  local log="${AB_ROOT}/jobs/${arm}_slot${slot}.log"
  mkdir -p "${AB_ROOT}/jobs"
  local rc=0
  if command -v timeout >/dev/null 2>&1; then
    timeout "${MATCH_TIMEOUT}" \
      "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${archive}" "${idx}" \
      >"${log}" 2>&1 || rc=$?
  else
    "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${archive}" "${idx}" \
      >"${log}" 2>&1 || rc=$?
  fi
  return "${rc}"
}

validate_last_match() {
  local archive="$1"
  local idx="$2"
  local match_dir
  match_dir=$(ls -td "${archive}"/match_${idx}_* 2>/dev/null | head -1 || true)
  if [[ -z "${match_dir}" ]]; then
    echo "missing_match_dir"
    return 1
  fi
  if python3 "${ROOT}/script/validate_match_archive.py" "${match_dir}" \
      --min-p9-decision-lines 50 \
      --json-out "${match_dir}/archive_validation.json" \
      --quiet; then
    echo "valid"
    return 0
  fi
  if [[ "${PV_BATCH_REMOVE_INVALID:-1}" == "1" ]]; then
    rm -rf "${match_dir}"
  fi
  echo "invalid"
  return 1
}

pick_arm() {
  if (( VALID_A >= TARGET_PER_ARM && VALID_B >= TARGET_PER_ARM )); then
    return 1
  fi
  if (( VALID_A >= TARGET_PER_ARM )); then echo b; return 0; fi
  if (( VALID_B >= TARGET_PER_ARM )); then echo a; return 0; fi
  if (( VALID_A * TARGET_PER_ARM <= VALID_B * TARGET_PER_ARM )); then
    if (( VALID_A == VALID_B && (ATTEMPT_A + ATTEMPT_B) % 2 == 1 )); then
      echo b
    else
      echo a
    fi
  else
    echo b
  fi
}

disk_preflight
validate_repo_json
mkdir -p "${ARM_A}" "${ARM_B}" "${AB_ROOT}/jobs"

echo "Building sample_player..."
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"${NPROC}" >"${AB_ROOT}/build.log" 2>&1); then
  echo "Build FAILED — see ${AB_ROOT}/build.log"
  tail -40 "${AB_ROOT}/build.log"
  exit 1
fi
echo "Build OK"

cat >"${AB_ROOT}/ab_meta.json" <<EOF
{
  "experiment": "center_inside_selection_preference_ab_confirm",
  "opponent": "HELIOS2025",
  "duration_s": ${DURATION},
  "target_per_arm": ${TARGET_PER_ARM},
  "low_sample": ${LOW_SAMPLE},
  "parallel_jobs": ${PARALLEL_JOBS},
  "fail_fast_consec": ${FAIL_FAST_CONSEC},
  "arm_a": {"UseCenterInsideSelectionPreference": false},
  "arm_b": {"UseCenterInsideSelectionPreference": true}
}
EOF

VALID_A=0
VALID_B=0
ATTEMPT_A=0
ATTEMPT_B=0
IDX_A=1
IDX_B=1
GLOBAL_SLOT=0
CONSEC_MISSING_A=0
CONSEC_MISSING_B=0

declare -A PID_ARM=()
declare -A PID_SLOT=()
declare -A PID_PORT=()
declare -A PID_ARCHIVE=()
declare -A PID_IDX=()
LAST_LAUNCHED_PID=""

launch_job() {
  local arm="$1"
  local archive idx attempt
  GLOBAL_SLOT=$((GLOBAL_SLOT + 1))
  local port=$((PORT_BASE + GLOBAL_SLOT * PORT_STEP))
  if [[ "${arm}" == "a" ]]; then
    archive="${ARM_A}"
    ATTEMPT_A=$((ATTEMPT_A + 1))
    attempt=${ATTEMPT_A}
    idx=${IDX_A}
    IDX_A=$((IDX_A + 1))
  else
    archive="${ARM_B}"
    ATTEMPT_B=$((ATTEMPT_B + 1))
    attempt=${ATTEMPT_B}
    idx=${IDX_B}
    IDX_B=$((IDX_B + 1))
  fi
  echo "Launch ${arm^^} slot=${GLOBAL_SLOT} idx=${idx} port=${port} attempt=${attempt}" >&2
  run_one_match "${arm}" "${GLOBAL_SLOT}" "${port}" "${archive}" "${idx}" &
  LAST_LAUNCHED_PID=$!
  CHILD_PIDS+=("${LAST_LAUNCHED_PID}")
  PID_ARM["${LAST_LAUNCHED_PID}"]="${arm}"
  PID_SLOT["${LAST_LAUNCHED_PID}"]="${GLOBAL_SLOT}"
  PID_PORT["${LAST_LAUNCHED_PID}"]="${port}"
  PID_ARCHIVE["${LAST_LAUNCHED_PID}"]="${archive}"
  PID_IDX["${LAST_LAUNCHED_PID}"]="${idx}"
}

reap_one() {
  local pid="$1"
  local arm="${PID_ARM[$pid]:-}"
  local archive="${PID_ARCHIVE[$pid]:-}"
  local idx="${PID_IDX[$pid]:-}"
  local port="${PID_PORT[$pid]:-}"
  unset "PID_ARM[$pid]" "PID_SLOT[$pid]" "PID_PORT[$pid]" "PID_ARCHIVE[$pid]" "PID_IDX[$pid]"
  if [[ -z "${arm}" || -z "${archive}" || -z "${idx}" ]]; then
    return 0
  fi
  local status
  status=$(validate_last_match "${archive}" "${idx}" || true)
  if [[ -n "${port}" ]]; then
    cleanup_job_temps "${idx}" "${port}"
  fi
  if [[ "${status}" == "valid" ]]; then
    if [[ "${arm}" == "a" ]]; then
      VALID_A=$((VALID_A + 1))
      CONSEC_MISSING_A=0
      echo "VALID A ${VALID_A}/${TARGET_PER_ARM}"
    else
      VALID_B=$((VALID_B + 1))
      CONSEC_MISSING_B=0
      echo "VALID B ${VALID_B}/${TARGET_PER_ARM}"
    fi
  else
    echo "INVALID ${arm^^} idx=${idx} (${status})"
    if [[ "${status}" == "missing_match_dir" ]]; then
      if [[ "${arm}" == "a" ]]; then
        CONSEC_MISSING_A=$((CONSEC_MISSING_A + 1))
        if (( CONSEC_MISSING_A >= FAIL_FAST_CONSEC )); then
          ABORT_REASON="fail_fast_missing_match_dir_arm_a"
          echo "ABORT: ${FAIL_FAST_CONSEC} consecutive missing_match_dir on arm A" 1>&2
          return 2
        fi
      else
        CONSEC_MISSING_B=$((CONSEC_MISSING_B + 1))
        if (( CONSEC_MISSING_B >= FAIL_FAST_CONSEC )); then
          ABORT_REASON="fail_fast_missing_match_dir_arm_b"
          echo "ABORT: ${FAIL_FAST_CONSEC} consecutive missing_match_dir on arm B" 1>&2
          return 2
        fi
      fi
    else
      if [[ "${arm}" == "a" ]]; then CONSEC_MISSING_A=0; else CONSEC_MISSING_B=0; fi
    fi
  fi
  return 0
}

while (( VALID_A < TARGET_PER_ARM || VALID_B < TARGET_PER_ARM )); do
  if [[ -n "${ABORT_REASON}" ]]; then
    break
  fi
  if (( ATTEMPT_A + ATTEMPT_B >= MAX_ATTEMPTS )); then
    ABORT_REASON="max_attempts"
    echo "ERRO: max attempts ${MAX_ATTEMPTS} (A=${VALID_A} B=${VALID_B})" 1>&2
    break
  fi
  if ! wave_disk_guard; then
    break
  fi
  wave_pids=()
  for (( j=0; j<PARALLEL_JOBS; ++j )); do
    if [[ -n "${ABORT_REASON}" ]]; then break; fi
    if ! arm=$(pick_arm); then break; fi
    launch_job "${arm}"
    wave_pids+=("${LAST_LAUNCHED_PID}")
  done
  if ((${#wave_pids[@]} == 0)); then break; fi
  for pid in "${wave_pids[@]}"; do
    wait "${pid}" || true
    if ! reap_one "${pid}"; then
      break 2
    fi
  done
done

kill_orphans
cleanup_parallel_temps

END_TS=$(date +%s)
ELAPSED=$((END_TS - START_TS))
write_arm_summary "${ARM_A}"
write_arm_summary "${ARM_B}"

disk_snapshot "after_run"
python3 - <<'PY' "${AB_ROOT}/disk_guard.json" "${ELAPSED}" "${ABORT_REASON:-}" "${VALID_A}" "${VALID_B}"
import json, subprocess, sys
path, elapsed = sys.argv[1], int(sys.argv[2])
abort = sys.argv[3]
valid_a, valid_b = int(sys.argv[4]), int(sys.argv[5])
with open(path, encoding="utf-8") as f:
    d = json.load(f)
d["elapsed_s"] = elapsed
d["abort_reason"] = abort
d["valid_a"] = valid_a
d["valid_b"] = valid_b
d["after_run"] = subprocess.check_output(["df", "-h", "/"], text=True).strip().split("\n")[-1]
d["avail_gb_after_run"] = int(subprocess.check_output(
    ["bash", "-c", "df -h / | awk 'NR==2 {gsub(/[^0-9.]/, \"\", $4); if ($4 ~ /G/) gsub(/G/, \"\", $4); print int($4+0.5)}'"],
    text=True,
).strip())
with open(path, "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
PY

if (( VALID_A >= 1 && VALID_B >= 1 )); then
  python3 "${ROOT}/script/analyze_center_inside_selection_preference_ab_confirm.py" \
    --ab-root "${AB_ROOT}" \
    --output "${OUTPUT}" || ANALYZER_RC=$?
  ANALYZER_RC="${ANALYZER_RC:-0}"
else
  echo "Skipping analyzer: insufficient valid matches (A=${VALID_A} B=${VALID_B})"
  ANALYZER_RC=2
fi

echo ""
echo "A/B confirm complete."
echo "  root: ${AB_ROOT}"
echo "  report: ${OUTPUT}"
echo "  valid: A=${VALID_A}/${TARGET_PER_ARM} B=${VALID_B}/${TARGET_PER_ARM}"
echo "  elapsed: ${ELAPSED}s parallel_jobs=${PARALLEL_JOBS}"
echo "  abort_reason=${ABORT_REASON:-none} low_sample=${LOW_SAMPLE} analyzer_exit=${ANALYZER_RC}"

restore_json
echo "JSON restored: UseCenterInsideSelectionPreference=false"

if [[ -n "${ABORT_REASON}" ]]; then
  exit 1
fi
if (( VALID_A < TARGET_PER_ARM || VALID_B < TARGET_PER_ARM )); then
  exit 1
fi
exit "${ANALYZER_RC}"
