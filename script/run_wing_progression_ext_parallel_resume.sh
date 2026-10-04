#!/usr/bin/env bash
# Resume wing progression extension with parallel waves (2h budget).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EXT_ROOT="${1:-/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129}"
TARGET="${2:-48}"
DURATION="${3:-120}"
PARALLEL="${4:-4}"
DEADLINE_EPOCH="${5:-0}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_ENABLE_GAME_ANALYSIS_LOG=true
export PV_USE_SMART_SHOOT=true
export PV_ARCHIVE_DIR="${EXT_ROOT}"
export PV_PORT_BASE=17000
export PV_PORT_STEP=100

mkdir -p "${EXT_ROOT}"

count_valid() {
  local n=0
  for d in "${EXT_ROOT}"/match_*; do
    [ -d "$d" ] || continue
    if [ -f "$d/archive_validation.json" ] && python3 -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get('valid') else 1)" "$d/archive_validation.json" 2>/dev/null; then
      n=$((n + 1))
    fi
  done
  echo "$n"
}

next_slot() {
  local max=0
  for d in "${EXT_ROOT}"/match_*; do
    [ -d "$d" ] || continue
    local idx
    idx=$(basename "$d" | sed -n 's/match_\([0-9]*\)_.*/\1/p')
    if [ -n "$idx" ] && [ "$idx" -gt "$max" ]; then max=$idx; fi
  done
  echo $((max + 1))
}

run_one() {
  local slot="$1"
  local port="$2"
  local log="${EXT_ROOT}/match_${slot}.runner.log"
  if ! "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${EXT_ROOT}" "${slot}" >"${log}" 2>&1; then
    echo "WARN: match slot ${slot} failed" >&2
    return 1
  fi
  local md
  md=$(ls -td "${EXT_ROOT}/match_${slot}_"* 2>/dev/null | head -1 || true)
  if [ -z "$md" ]; then
    echo "WARN: no dir for slot ${slot}" >&2
    return 1
  fi
  if python3 "${ROOT}/script/validate_match_archive.py" "${md}" \
      --min-p9-decision-lines 50 \
      --json-out "${md}/archive_validation.json"; then
    echo "VALID slot ${slot}: $(basename "$md")"
    return 0
  fi
  echo "INVALID slot ${slot} — removing" >&2
  rm -rf "${md}"
  return 1
}

echo "Parallel resume: target=${TARGET} duration=${DURATION}s jobs=${PARALLEL}"
echo "Archive: ${EXT_ROOT}"

attempt=0
while true; do
  valid=$(count_valid)
  if [ "${valid}" -ge "${TARGET}" ]; then
    echo "Target reached: ${valid}/${TARGET}"
    break
  fi
  if [ "${DEADLINE_EPOCH}" -gt 0 ] && [ "$(date +%s)" -ge "${DEADLINE_EPOCH}" ]; then
    echo "Deadline reached with ${valid}/${TARGET} valid — stopping"
    break
  fi
  if [ "${attempt}" -ge 200 ]; then
    echo "Max attempts reached"
    break
  fi

  wave_pids=()
  base_slot=$(next_slot)
  for ((j=0; j<PARALLEL; j++)); do
    valid=$(count_valid)
    [ "${valid}" -ge "${TARGET}" ] && break
    slot=$((base_slot + j))
    port=$((PV_PORT_BASE + (slot - 1) * PV_PORT_STEP))
    run_one "${slot}" "${port}" &
    wave_pids+=("$!")
    attempt=$((attempt + 1))
  done

  for pid in "${wave_pids[@]}"; do
    wait "${pid}" || true
  done

  valid=$(count_valid)
  echo "Progress: ${valid}/${TARGET} valid (attempt ${attempt})"
done

valid=$(count_valid)
python3 - <<PY "${EXT_ROOT}" "${TARGET}" "${valid}"
import json, os, sys
archive, target, valid = sys.argv[1:4]
rows = []
import glob
for d in sorted(glob.glob(os.path.join(archive, "match_*"))):
    vp = os.path.join(d, "archive_validation.json")
    if os.path.isfile(vp):
        with open(vp, encoding="utf-8") as f:
            rows.append(json.load(f))
out = {
    "archive": archive,
    "requested_matches": int(target),
    "valid_matches": int(valid),
    "invalid_matches": sum(1 for r in rows if not r.get("valid")),
    "matches": rows,
    "mode": "parallel_resume_2h",
}
with open(os.path.join(archive, "batch_validation_summary.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(f"Wrote batch_validation_summary.json valid={valid}")
PY

echo "Done: ${valid}/${TARGET} valid in ${EXT_ROOT}"
