#!/usr/bin/env bash
# Fresh HELIOS baseline shape corpus — clean flags, parallel waves, shape logs.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
COLLECTION_ROOT="/tmp/pv_debug/batch_runs/fresh_baseline_shape_collect_${STAMP}"
REPORT="/tmp/pv_debug/fresh_baseline_shape_collect_report.txt"
DRYRUN_OUT="/tmp/pv_debug/compact_front_triangle_dryrun.txt"
START_TS="${START_TS:-$(date +%s)}"
END_TS="${START_TS}"
ABORT_REASON=""

DURATION="${PV_SHAPE_DURATION:-120}"
DISK_MIN_GB="${PV_SHAPE_DISK_MIN_GB:-15}"
DISK_STOP_GB="${PV_SHAPE_DISK_STOP_GB:-8}"
DISK_HIGH_PARALLEL_GB="${PV_SHAPE_DISK_HIGH_PARALLEL_GB:-35}"
INITIAL_TARGET="${PV_SHAPE_INITIAL_TARGET:-90}"
MIN_POSSESSIONS="${PV_SHAPE_MIN_POSSESSIONS:-250}"
MAX_VALID="${PV_SHAPE_MAX_VALID:-110}"
EXTEND_BLOCK="${PV_SHAPE_EXTEND_BLOCK:-20}"
MAX_ATTEMPTS="${PV_SHAPE_MAX_ATTEMPTS:-500}"
FAIL_FAST_CONSEC="${PV_SHAPE_FAIL_FAST_CONSEC:-3}"
MATCH_TIMEOUT=$(( DURATION + 240 ))

# shellcheck source=/dev/null
source "${ROOT}/script/center_inside_selection_preference_probe_env.sh"

NPROC=$(nproc)
PARALLEL_JOBS="${PV_PARALLEL_JOBS:-2}"
PORT_BASE="${PV_SHAPE_PORT_BASE:-18000}"
PORT_STEP="${PV_PORT_STEP:-100}"

PRESERVE_BATCHES=(
  "center_inside_selection_preference_probe_collect_20260702_234343"
  "center_inside_selection_preference_sanity_20260703_094327"
  "center_inside_selection_preference_ab_confirm_20260703_205123"
  "fresh_baseline_shape_collect_${STAMP}"
)

declare -a CHILD_PIDS=()

restore_json() {
  python3 - <<'PY' "${ROOT}/src/data/settings/pimentao_verde.json" "${ROOT}/src/data/settings/helios2025.json"
import json, os, sys
for path in sys.argv[1:]:
    if not os.path.isfile(path) or os.path.getsize(path) < 2:
        continue
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    ca = data.setdefault("ChainAction", {})
    ca["UseCenterInsideSelectionPreference"] = False
    om = data.setdefault("OffensiveMove", {})
    for k in list(om.keys()):
        if k.startswith("Use") and isinstance(om[k], bool):
            if any(x in k for x in ("P9", "U10", "U11", "AdvancedOffensive", "HalfSpace", "Wing", "Support")):
                om[k] = False
    tmp = path + ".restore_tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    os.replace(tmp, path)
PY
}

validate_repo_json() {
  python3 - <<'PY' "${ROOT}/src/data/settings/pimentao_verde.json" "${ROOT}/src/data/settings/helios2025.json"
import json, sys
for path in sys.argv[1:]:
    with open(path, encoding="utf-8") as f:
        json.load(f)
print("repo JSON OK")
PY
}

df_avail_gb() {
  df -h / | awk 'NR==2 {
    gsub(/[^0-9.]/, "", $4)
    if ($4 ~ /G/) { gsub(/G/, "", $4) }
    print int($4+0.5)
  }'
}

disk_snapshot() {
  local label="$1"
  {
    echo "=== ${label} $(date -Iseconds) ==="
    df -h /
    echo ""
    du -h --max-depth=1 /tmp/pv_debug/batch_runs 2>/dev/null | sort -h | tail -30 || true
    echo ""
  } >>"${COLLECTION_ROOT}/disk_guard.log"
}

cleanup_parallel_temps() {
  rm -rf /tmp/pv_parallel_debug /tmp/pv_parallel_logs /tmp/pv_parallel_runtime /tmp/pv_parallel_opponent
}

cleanup_old_partial_batches() {
  local removed=()
  while IFS= read -r d; do
    base=$(basename "${d}")
    keep=0
    for p in "${PRESERVE_BATCHES[@]}"; do
      if [[ "${base}" == "${p}" || "${base}" == center_inside_selection_preference_ab_confirm_* ]]; then
        keep=1; break
      fi
    done
    if (( keep == 0 )) && [[ "${base}" == fresh_baseline_shape_collect_* ]]; then
      rm -rf "${d}"
      removed+=("${base}")
    fi
  done < <(find /tmp/pv_debug/batch_runs -mindepth 1 -maxdepth 1 -type d 2>/dev/null || true)
  echo "${removed[*]:-none}"
}

kill_orphans() {
  for pid in "${CHILD_PIDS[@]:-}"; do kill "${pid}" 2>/dev/null || true; done
  pkill -f "rcssserver -p ${PORT_BASE}" 2>/dev/null || true
}

cleanup_job_temps() {
  local idx="$1" port="$2"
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

disk_preflight() {
  mkdir -p "${COLLECTION_ROOT}"
  disk_snapshot "preflight_before"
  local avail removed
  avail=$(df_avail_gb)
  if (( avail < DISK_MIN_GB )); then
    echo "Disk low (${avail}G < ${DISK_MIN_GB}G): cleaning..."
    cleanup_parallel_temps
    removed=$(cleanup_old_partial_batches)
    avail=$(df_avail_gb)
  fi
  disk_snapshot "preflight_after_cleanup"
  if (( avail < DISK_MIN_GB )); then
    echo "ABORT: insufficient disk (${avail}G free, need ${DISK_MIN_GB}G)" 1>&2
    ABORT_REASON="insufficient_disk"
    exit 1
  fi
  if (( avail >= DISK_HIGH_PARALLEL_GB )) && (( PARALLEL_JOBS < 4 )); then
    PARALLEL_JOBS=4
    echo "Disk OK (${avail}G): using PARALLEL_JOBS=4"
  elif (( PARALLEL_JOBS > 2 )); then
    PARALLEL_JOBS=2
  fi
  cat >"${COLLECTION_ROOT}/disk_guard.json" <<EOF
{
  "preflight_avail_gb": ${avail},
  "disk_min_gb": ${DISK_MIN_GB},
  "disk_stop_gb": ${DISK_STOP_GB},
  "parallel_jobs": ${PARALLEL_JOBS},
  "nproc": ${NPROC},
  "removed_batches": "${removed:-}"
}
EOF
  echo "Preflight OK: ${avail}G free | jobs=${PARALLEL_JOBS}"
}

wave_disk_guard() {
  local avail
  avail=$(df_avail_gb)
  if (( avail >= DISK_STOP_GB )); then return 0; fi
  cleanup_parallel_temps
  avail=$(df_avail_gb)
  if (( avail < DISK_STOP_GB )); then
    ABORT_REASON="disk_critical"
    echo "ABORT: disk ${avail}G < ${DISK_STOP_GB}G" 1>&2
    return 1
  fi
  return 0
}

count_stats() {
  python3 - <<PY "${COLLECTION_ROOT}" "${ROOT}/script"
import glob, json, os, sys
sys.path.insert(0, sys.argv[2])
from analyze_attack_route_and_shape_selection_audit import (
    build_possessions, discover_matches, load_match_bundle
)
root = sys.argv[1]
valid = poss = 0
for md in discover_matches(root):
    b = load_match_bundle(md)
    if b.get("kicks"):
        valid += 1
        poss += len(build_possessions(b, root))
print(valid)
print(poss)
PY
}

run_one_match() {
  local idx="$1" port="$2"
  export PV_ARCHIVE_DIR="${COLLECTION_ROOT}"
  export PV_CENTER_INSIDE_SELECTION_PREFERENCE=false
  local log="${COLLECTION_ROOT}/jobs/match_${idx}.log"
  mkdir -p "${COLLECTION_ROOT}/jobs"
  local rc=0
  if command -v timeout >/dev/null 2>&1; then
    timeout "${MATCH_TIMEOUT}" \
      "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${COLLECTION_ROOT}" "${idx}" \
      >"${log}" 2>&1 || rc=$?
  else
    "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${COLLECTION_ROOT}" "${idx}" \
      >"${log}" 2>&1 || rc=$?
  fi
  return "${rc}"
}

validate_last_match() {
  local idx="$1"
  local match_dir
  match_dir=$(ls -td "${COLLECTION_ROOT}"/match_${idx}_* 2>/dev/null | head -1 || true)
  if [[ -z "${match_dir}" ]]; then echo "missing_match_dir"; return 1; fi
  if python3 "${ROOT}/script/validate_match_archive.py" "${match_dir}" \
      --min-p9-decision-lines 50 \
      --json-out "${match_dir}/archive_validation.json" \
      --quiet; then
    echo "valid"
    return 0
  fi
  rm -rf "${match_dir}"
  echo "invalid"
  return 1
}

write_batch_summary() {
  python3 - <<PY "${COLLECTION_ROOT}" "${TARGET_VALID:-110}"
import glob, json, os, sys
root, target = sys.argv[1], int(sys.argv[2])
rows = []
for d in sorted(glob.glob(os.path.join(root, "match_*"))):
    vpath = os.path.join(d, "archive_validation.json")
    if os.path.isfile(vpath):
        with open(vpath, encoding="utf-8") as f:
            rows.append(json.load(f))
out = {
    "archive": root,
    "requested_matches": target,
    "valid_matches": sum(1 for r in rows if r.get("valid")),
    "invalid_matches": sum(1 for r in rows if not r.get("valid")),
    "matches": rows,
}
path = os.path.join(root, "batch_validation_summary.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(out["valid_matches"])
PY
}

disk_preflight
validate_repo_json
mkdir -p "${COLLECTION_ROOT}/jobs"

echo "Building sample_player..."
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"${NPROC}" >"${COLLECTION_ROOT}/build.log" 2>&1); then
  echo "Build FAILED — see ${COLLECTION_ROOT}/build.log"
  tail -40 "${COLLECTION_ROOT}/build.log"
  exit 1
fi
echo "Build OK"

cat >"${COLLECTION_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "fresh_baseline_shape_collect",
  "opponent": "HELIOS2025",
  "duration_s": ${DURATION},
  "flags": {
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true,
    "UseCenterInsideSelectionPreference": false,
    "all_experimental": false
  }
}
EOF

TARGET_VALID="${INITIAL_TARGET}"
VALID=0
POSS=0
ATTEMPT=0
NEXT_IDX=1
GLOBAL_SLOT=0
CONSEC_MISSING=0

while true; do
  if [[ -n "${ABORT_REASON}" ]]; then break; fi
  if (( VALID >= MAX_VALID )); then break; fi
  if (( POSS >= MIN_POSSESSIONS && VALID >= INITIAL_TARGET )); then break; fi
  if (( ATTEMPT >= MAX_ATTEMPTS )); then
    ABORT_REASON="max_attempts"
    break
  fi
  if ! wave_disk_guard; then break; fi

  wave_pids=()
  for (( j=0; j<PARALLEL_JOBS; ++j )); do
    if (( VALID >= TARGET_VALID && POSS >= MIN_POSSESSIONS )); then break; fi
    if (( VALID >= MAX_VALID )); then break; fi
    GLOBAL_SLOT=$((GLOBAL_SLOT + 1))
    port=$((PORT_BASE + GLOBAL_SLOT * PORT_STEP))
    idx=${NEXT_IDX}
    NEXT_IDX=$((NEXT_IDX + 1))
    ATTEMPT=$((ATTEMPT + 1))
    echo "Launch idx=${idx} port=${port} attempt=${ATTEMPT} (valid=${VALID}/${TARGET_VALID} poss=${POSS})"
    run_one_match "${idx}" "${port}" &
    pid=$!
    CHILD_PIDS+=("${pid}")
    wave_pids+=("${pid}:${idx}:${port}")
  done

  if ((${#wave_pids[@]} == 0)); then break; fi

  for spec in "${wave_pids[@]}"; do
    pid="${spec%%:*}"
    rest="${spec#*:}"
    idx="${rest%%:*}"
    port="${rest##*:}"
    wait "${pid}" || true
    status=$(validate_last_match "${idx}" || true)
    cleanup_job_temps "${idx}" "${port}"
    if [[ "${status}" == "valid" ]]; then
      VALID=$((VALID + 1))
      CONSEC_MISSING=0
      read -r _ POSS < <(count_stats)
      echo "VALID ${VALID}/${TARGET_VALID} possessions=${POSS}"
    else
      echo "INVALID idx=${idx} (${status})"
      if [[ "${status}" == "missing_match_dir" ]]; then
        CONSEC_MISSING=$((CONSEC_MISSING + 1))
        if (( CONSEC_MISSING >= FAIL_FAST_CONSEC )); then
          ABORT_REASON="fail_fast_missing_match_dir"
          break 2
        fi
      else
        CONSEC_MISSING=0
      fi
    fi
  done

  if (( VALID >= TARGET_VALID && POSS < MIN_POSSESSIONS && TARGET_VALID < MAX_VALID )); then
    TARGET_VALID=$((TARGET_VALID + EXTEND_BLOCK))
    if (( TARGET_VALID > MAX_VALID )); then TARGET_VALID=${MAX_VALID}; fi
    echo "Extending target to ${TARGET_VALID} (poss=${POSS} < ${MIN_POSSESSIONS})"
  fi
done

kill_orphans
cleanup_parallel_temps
write_batch_summary >/dev/null || true
read -r VALID POSS < <(count_stats) || { VALID=0; POSS=0; }

END_TS=$(date +%s)
ELAPSED=$((END_TS - START_TS))
disk_snapshot "after_run"

python3 - <<PY "${COLLECTION_ROOT}/disk_guard.json" "${ELAPSED}" "${ABORT_REASON:-}" "${VALID}" "${POSS}" "${PARALLEL_JOBS}"
import json, subprocess, sys
path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    d = json.load(f)
d.update({
    "elapsed_s": int(sys.argv[2]),
    "abort_reason": sys.argv[3],
    "valid_matches": int(sys.argv[4]),
    "possessions": int(sys.argv[5]),
    "parallel_jobs_used": int(sys.argv[6]),
    "avail_gb_after": int(subprocess.check_output(
        ["bash", "-c", "df -h / | awk 'NR==2 {gsub(/[^0-9.]/, \"\", $4); if ($4 ~ /G/) gsub(/G/, \"\", $4); print int($4+0.5)}'"],
        text=True,
    ).strip()),
})
with open(path, "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
PY

echo ""
echo "========== Post-collection analysis =========="
ANALYSIS_RC=0
python3 "${ROOT}/script/analyze_fresh_baseline_shape_collect.py" \
  --batch-root "${COLLECTION_ROOT}" \
  --output "${REPORT}" || ANALYSIS_RC=$?

python3 "${ROOT}/script/analyze_compact_front_triangle_dryrun.py" \
  --batch-root "${COLLECTION_ROOT}" \
  --output "${DRYRUN_OUT}" || ANALYSIS_RC=$?

echo ""
echo "Collection complete."
echo "  batch: ${COLLECTION_ROOT}"
echo "  report: ${REPORT}"
echo "  dryrun: ${DRYRUN_OUT}"
echo "  valid=${VALID} possessions=${POSS} elapsed=${ELAPSED}s jobs=${PARALLEL_JOBS}"
echo "  abort=${ABORT_REASON:-none}"

restore_json
echo "JSON restored (UseCenterInsideSelectionPreference=false, experimental flags false)"
