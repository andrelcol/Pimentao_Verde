#!/usr/bin/env bash
# Extend existing CenterInsideSelectionPreference A/B until B override_applied >= target.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE_BATCH="${1:-${PV_AB_EXTEND_BASE:-}}"
if [[ -z "${BASE_BATCH}" || ! -d "${BASE_BATCH}" ]]; then
  echo "Usage: $0 <existing_ab_batch_root>" 1>&2
  echo "  or PV_AB_EXTEND_BASE=/path/to/batch $0" 1>&2
  exit 1
fi

AB_ROOT="${BASE_BATCH}"
ARM_A="${AB_ROOT}/arm_a"
ARM_B="${AB_ROOT}/arm_b"
EXT_LOG="${AB_ROOT}/extend_until_volume.log"
OUTPUT="/tmp/pv_debug/center_inside_selection_preference_ab_confirm.txt"
ANALYZER_RC=0
DURATION="${PV_AB_DURATION:-120}"
DISK_MIN_GB="${PV_AB_EXTEND_DISK_MIN_GB:-10}"
DISK_STOP_GB="${PV_AB_EXTEND_DISK_STOP_GB:-6}"
DISK_HIGH_PARALLEL_GB="${PV_AB_DISK_HIGH_PARALLEL_GB:-40}"
BLOCK_SIZE="${PV_AB_EXTEND_BLOCK:-10}"
MAX_EXTRA_PER_ARM="${PV_AB_EXTEND_MAX_EXTRA:-40}"
TARGET_OVERRIDE="${PV_AB_EXTEND_TARGET_OVERRIDE:-20}"
FAIL_FAST_CONSEC="${PV_AB_FAIL_FAST_CONSEC:-3}"
START_TS=$(date +%s)
ABORT_REASON=""

# shellcheck source=/dev/null
source "${ROOT}/script/center_inside_selection_preference_probe_env.sh"

NPROC=$(nproc)
if [[ -z "${PV_PARALLEL_JOBS:-}" ]]; then
  PV_PARALLEL_JOBS=2
fi
PARALLEL_JOBS="${PV_PARALLEL_JOBS}"
PORT_BASE="${PV_AB_PORT_BASE:-23000}"
PORT_STEP="${PV_AB_PORT_STEP:-100}"
MAX_ATTEMPTS="${PV_AB_EXTEND_MAX_ATTEMPTS:-200}"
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
  for (( slot=1; slot<=512; ++slot )); do
    p=$(( PORT_BASE + slot * PORT_STEP ))
    pkill -f " -p ${p}" 2>/dev/null || true
    pkill -f " -p $((p + 1))" 2>/dev/null || true
  done
}

cleanup_parallel_temps() {
  rm -rf /tmp/pv_parallel_debug /tmp/pv_parallel_logs /tmp/pv_parallel_runtime /tmp/pv_parallel_opponent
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

disk_preflight() {
  {
    echo "=== extend preflight $(date -Iseconds) ==="
    df -h /
    echo ""
    du -h --max-depth=1 /tmp/pv_debug/batch_runs 2>/dev/null | sort -h | tail -30 || true
  } | tee -a "${EXT_LOG}"
  local avail
  avail=$(df_avail_gb)
  if (( avail < DISK_MIN_GB )); then
    echo "ABORT: ${avail}G free (< ${DISK_MIN_GB}G). Clean disk before extension." 1>&2 | tee -a "${EXT_LOG}"
    exit 1
  fi
  if (( avail < DISK_HIGH_PARALLEL_GB )) && (( PARALLEL_JOBS > 2 )); then
    echo "Capping parallel jobs ${PARALLEL_JOBS} -> 2 (disk ${avail}G)" | tee -a "${EXT_LOG}"
    PARALLEL_JOBS=2
  fi
  echo "Extend preflight OK: ${avail}G free | jobs=${PARALLEL_JOBS}" | tee -a "${EXT_LOG}"
}

wave_disk_guard() {
  local avail
  avail=$(df_avail_gb)
  if (( avail >= DISK_STOP_GB )); then
    return 0
  fi
  cleanup_parallel_temps
  avail=$(df_avail_gb)
  if (( avail < DISK_STOP_GB )); then
    ABORT_REASON="disk_critical_during_extend"
    echo "ABORT: disk ${avail}G (< ${DISK_STOP_GB}G)" 1>&2 | tee -a "${EXT_LOG}"
    return 1
  fi
  return 0
}

count_valid() {
  local arm_dir="$1"
  find "${arm_dir}" -mindepth 1 -maxdepth 1 -type d -name 'match_*' 2>/dev/null | wc -l | tr -d ' '
}

next_match_idx() {
  local arm_dir="$1"
  python3 - <<PY "${arm_dir}"
import glob, os, re, sys
arm = sys.argv[1]
mx = 0
for d in glob.glob(os.path.join(arm, "match_*")):
    base = os.path.basename(d)
    m = re.match(r"match_(\d+)_", base)
    if m:
        mx = max(mx, int(m.group(1)))
print(mx + 1)
PY
}

override_applied_b() {
  python3 - <<PY "${ROOT}/script" "${ARM_B}"
import os, sys
sys.path.insert(0, sys.argv[1])
from analyze_center_inside_selection_preference_probe import load_probes
probes = load_probes(sys.argv[2])
print(sum(1 for p in probes if p.get("override_applied")))
PY
}

write_arm_summary() {
  local arm_dir="$1"
  python3 - <<PY "${arm_dir}"
import glob, json, os, sys
arm = sys.argv[1]
rows = []
for d in sorted(glob.glob(os.path.join(arm, "match_*"))):
    vpath = os.path.join(d, "archive_validation.json")
    if os.path.isfile(vpath):
        with open(vpath, encoding="utf-8") as f:
            rows.append(json.load(f))
out = {
    "archive": arm,
    "valid_matches": sum(1 for r in rows if r.get("valid")),
    "invalid_matches": sum(1 for r in rows if not r.get("valid")),
    "matches": rows,
}
path = os.path.join(arm, "batch_validation_summary.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(out["valid_matches"])
PY
}

run_one_match() {
  local arm="$1" slot="$2" port="$3" archive="$4" idx="$5"
  local pref=false
  [[ "${arm}" == "b" ]] && pref=true
  export PV_CENTER_INSIDE_SELECTION_PREFERENCE="${pref}"
  export PV_ARCHIVE_DIR="${archive}"
  local log="${AB_ROOT}/jobs/extend_${arm}_slot${slot}.log"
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
  local archive="$1" idx="$2"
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
  [[ "${PV_BATCH_REMOVE_INVALID:-1}" == "1" ]] && rm -rf "${match_dir}"
  echo "invalid"
  return 1
}

pick_arm() {
  if (( VALID_A >= BLOCK_TARGET_A && VALID_B >= BLOCK_TARGET_B )); then
    return 1
  fi
  if (( VALID_A >= BLOCK_TARGET_A )); then echo b; return 0; fi
  if (( VALID_B >= BLOCK_TARGET_B )); then echo a; return 0; fi
  if (( VALID_A == VALID_B && (ATTEMPT_A + ATTEMPT_B) % 2 == 1 )); then
    echo b
  elif (( VALID_A <= VALID_B )); then
    echo a
  else
    echo b
  fi
}

launch_job() {
  local arm="$1"
  GLOBAL_SLOT=$((GLOBAL_SLOT + 1))
  local port=$((PORT_BASE + GLOBAL_SLOT * PORT_STEP))
  local archive idx attempt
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
  echo "Extend launch ${arm^^} slot=${GLOBAL_SLOT} idx=${idx} port=${port} attempt=${attempt}" | tee -a "${EXT_LOG}"
  run_one_match "${arm}" "${GLOBAL_SLOT}" "${port}" "${archive}" "${idx}" &
  LAST_LAUNCHED_PID=$!
  CHILD_PIDS+=("${LAST_LAUNCHED_PID}")
  PID_ARM["${LAST_LAUNCHED_PID}"]="${arm}"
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
  unset "PID_ARM[$pid]" "PID_PORT[$pid]" "PID_ARCHIVE[$pid]" "PID_IDX[$pid]"
  [[ -z "${arm}" || -z "${archive}" || -z "${idx}" ]] && return 0
  local status
  status=$(validate_last_match "${archive}" "${idx}" || true)
  [[ -n "${port}" ]] && cleanup_job_temps "${idx}" "${port}"
  if [[ "${status}" == "valid" ]]; then
    if [[ "${arm}" == "a" ]]; then
      VALID_A=$((VALID_A + 1))
      CONSEC_MISSING_A=0
      echo "VALID A block ${VALID_A}/${BLOCK_TARGET_A} total $(count_valid "${ARM_A}")" | tee -a "${EXT_LOG}"
    else
      VALID_B=$((VALID_B + 1))
      CONSEC_MISSING_B=0
      echo "VALID B block ${VALID_B}/${BLOCK_TARGET_B} total $(count_valid "${ARM_B}")" | tee -a "${EXT_LOG}"
    fi
  else
    echo "INVALID ${arm^^} idx=${idx} (${status})" | tee -a "${EXT_LOG}"
    if [[ "${status}" == "missing_match_dir" ]]; then
      if [[ "${arm}" == "a" ]]; then
        CONSEC_MISSING_A=$((CONSEC_MISSING_A + 1))
        (( CONSEC_MISSING_A >= FAIL_FAST_CONSEC )) && { ABORT_REASON="fail_fast_arm_a"; return 2; }
      else
        CONSEC_MISSING_B=$((CONSEC_MISSING_B + 1))
        (( CONSEC_MISSING_B >= FAIL_FAST_CONSEC )) && { ABORT_REASON="fail_fast_arm_b"; return 2; }
      fi
    else
      [[ "${arm}" == "a" ]] && CONSEC_MISSING_A=0 || CONSEC_MISSING_B=0
    fi
  fi
  return 0
}

run_block() {
  VALID_A=0
  VALID_B=0
  ATTEMPT_A=0
  ATTEMPT_B=0
  BLOCK_TARGET_A="${BLOCK_SIZE}"
  BLOCK_TARGET_B="${BLOCK_SIZE}"
  CONSEC_MISSING_A=0
  CONSEC_MISSING_B=0
  while (( VALID_A < BLOCK_TARGET_A || VALID_B < BLOCK_TARGET_B )); do
    [[ -n "${ABORT_REASON}" ]] && break
    (( ATTEMPT_A + ATTEMPT_B >= MAX_ATTEMPTS )) && { ABORT_REASON="max_attempts_block"; break; }
    validate_repo_json
    wave_disk_guard || break
    wave_pids=()
    for (( j=0; j<PARALLEL_JOBS; ++j )); do
      [[ -n "${ABORT_REASON}" ]] && break
      arm=$(pick_arm) || break
      launch_job "${arm}"
      wave_pids+=("${LAST_LAUNCHED_PID}")
    done
    ((${#wave_pids[@]} == 0)) && break
    for pid in "${wave_pids[@]}"; do
      wait "${pid}" || true
      reap_one "${pid}" || return 1
    done
  done
  kill_orphans
  cleanup_parallel_temps
  write_arm_summary "${ARM_A}" >/dev/null
  write_arm_summary "${ARM_B}" >/dev/null
}

# --- main ---
mkdir -p "${ARM_A}" "${ARM_B}" "${AB_ROOT}/jobs"
disk_preflight
validate_repo_json

BASELINE_A=$(count_valid "${ARM_A}")
BASELINE_B=$(count_valid "${ARM_B}")
IDX_A=$(next_match_idx "${ARM_A}")
IDX_B=$(next_match_idx "${ARM_B}")
GLOBAL_SLOT=0
EXTRA_A=0
EXTRA_B=0
APPLIED_B=$(override_applied_b)

declare -A PID_ARM=() PID_PORT=() PID_ARCHIVE=() PID_IDX=()
LAST_LAUNCHED_PID=""

echo "Extend base=${AB_ROOT} baseline A=${BASELINE_A} B=${BASELINE_B} applied_B=${APPLIED_B}" | tee "${EXT_LOG}"

while (( APPLIED_B < TARGET_OVERRIDE && EXTRA_A < MAX_EXTRA_PER_ARM && EXTRA_B < MAX_EXTRA_PER_ARM )); do
  [[ -n "${ABORT_REASON}" ]] && break
  echo "--- block +${BLOCK_SIZE} (applied_B=${APPLIED_B}/${TARGET_OVERRIDE}) ---" | tee -a "${EXT_LOG}"
  run_block || true
  EXTRA_A=$((EXTRA_A + VALID_A))
  EXTRA_B=$((EXTRA_B + VALID_B))
  APPLIED_B=$(override_applied_b)
  ANALYZER_RC=0
  python3 "${ROOT}/script/analyze_center_inside_selection_preference_ab_confirm.py" \
    --batch-root "${AB_ROOT}" \
    --output "${OUTPUT}" || ANALYZER_RC=$?
  echo "Post-block: valid A=$(count_valid "${ARM_A}") B=$(count_valid "${ARM_B}") applied_B=${APPLIED_B} analyzer_rc=${ANALYZER_RC:-0}" | tee -a "${EXT_LOG}"
  (( APPLIED_B >= TARGET_OVERRIDE )) && break
  (( EXTRA_A >= MAX_EXTRA_PER_ARM || EXTRA_B >= MAX_EXTRA_PER_ARM )) && break
done

END_TS=$(date +%s)
ELAPSED=$((END_TS - START_TS))
APPLIED_B=$(override_applied_b)

python3 - <<'PY' "${AB_ROOT}/extend_meta.json" "${BASE_BATCH}" "${BASELINE_A}" "${BASELINE_B}" "${EXTRA_A}" "${EXTRA_B}" "${APPLIED_B}" "${TARGET_OVERRIDE}" "${ELAPSED}" "${ABORT_REASON:-}"
import json, sys
path = sys.argv[1]
data = {
    "base_batch": sys.argv[2],
    "baseline_valid_a": int(sys.argv[3]),
    "baseline_valid_b": int(sys.argv[4]),
    "extra_valid_a": int(sys.argv[5]),
    "extra_valid_b": int(sys.argv[6]),
    "override_applied_b": int(sys.argv[7]),
    "target_override": int(sys.argv[8]),
    "elapsed_s": int(sys.argv[9]),
    "abort_reason": sys.argv[10],
}
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
PY

echo "" | tee -a "${EXT_LOG}"
echo "Extension complete." | tee -a "${EXT_LOG}"
echo "  batch: ${AB_ROOT}" | tee -a "${EXT_LOG}"
echo "  baseline: A=${BASELINE_A} B=${BASELINE_B}" | tee -a "${EXT_LOG}"
echo "  extra: A=${EXTRA_A} B=${EXTRA_B}" | tee -a "${EXT_LOG}"
echo "  total: A=$(count_valid "${ARM_A}") B=$(count_valid "${ARM_B}")" | tee -a "${EXT_LOG}"
echo "  override_applied_B=${APPLIED_B} (target ${TARGET_OVERRIDE})" | tee -a "${EXT_LOG}"
echo "  elapsed: ${ELAPSED}s abort=${ABORT_REASON:-none}" | tee -a "${EXT_LOG}"

restore_json
echo "JSON restored: UseCenterInsideSelectionPreference=false"

if [[ -n "${ABORT_REASON}" ]]; then
  exit 1
fi
exit "${ANALYZER_RC:-0}"
