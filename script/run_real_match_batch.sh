#!/usr/bin/env bash
# Run N real matches and preserve each match folder for aggregate analysis.
# Usage: ./script/run_real_match_batch.sh [count] [duration_seconds_per_match]
#
# Optional env:
#   PV_BATCH_REQUIRE_VALID=1     — retry until COUNT valid matches (or PV_BATCH_MAX_ATTEMPTS)
#   PV_BATCH_MAX_ATTEMPTS=30   — max total runs when REQUIRE_VALID
#   PV_VALIDATE_MIN_P9_DECISION_LINES=50
#   PV_FAIL_ON_INVALID_ARCHIVE=0

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COUNT="${1:-3}"
DURATION="${2:-300}"
PORT_BASE="${PV_PORT_BASE:-7000}"
PORT_STEP="${PV_PORT_STEP:-100}"
ARCHIVE_DIR="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/$(date +%Y%m%d_%H%M%S)}"
REQUIRE_VALID="${PV_BATCH_REQUIRE_VALID:-0}"
MAX_ATTEMPTS="${PV_BATCH_MAX_ATTEMPTS:-30}"
MIN_P9_LINES="${PV_VALIDATE_MIN_P9_DECISION_LINES:-50}"

mkdir -p "${ARCHIVE_DIR}"
SUMMARY_JSON="${ARCHIVE_DIR}/batch_validation_summary.json"

echo "Batch run: ${COUNT} matches, ${DURATION}s each"
echo "Archive: ${ARCHIVE_DIR}"
echo "Port base: ${PORT_BASE} step: ${PORT_STEP}"
echo "Require valid archives: ${REQUIRE_VALID}"

valid_count=0
for _existing in "${ARCHIVE_DIR}"/match_*; do
  if [ -d "${_existing}" ] && [ -f "${_existing}/archive_validation.json" ]; then
    if python3 -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get('valid') else 1)" "${_existing}/archive_validation.json" 2>/dev/null; then
      valid_count=$((valid_count + 1))
    fi
  fi
done
if [ "${valid_count}" -gt 0 ]; then
  echo "Resuming batch: ${valid_count} valid match(es) already in archive"
fi
attempt=0
match_index=1

while true; do
  if [ "${REQUIRE_VALID}" = "1" ]; then
    if [ "${valid_count}" -ge "${COUNT}" ]; then
      break
    fi
    if [ "${attempt}" -ge "${MAX_ATTEMPTS}" ]; then
      echo "ERRO: only ${valid_count}/${COUNT} valid matches after ${attempt} attempts" 1>&2
      exit 1
    fi
  else
    if [ "${match_index}" -gt "${COUNT}" ]; then
      break
    fi
  fi

  attempt=$((attempt + 1))
  port=$((PORT_BASE + (attempt - 1) % 20 * PORT_STEP))
  label_index="${match_index}"
  if [ "${REQUIRE_VALID}" = "1" ]; then
    label_index=$((valid_count + 1))
  fi

  echo ""
  echo "========== Run ${attempt} → match slot ${label_index}/${COUNT} (port ${port}) =========="
  if ! "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${ARCHIVE_DIR}" "${label_index}"; then
    echo "WARN: run failed (attempt ${attempt})" 1>&2
    continue
  fi

  # Find latest match dir for this index
  MATCH_DIR="$(ls -td "${ARCHIVE_DIR}"/match_${label_index}_* 2>/dev/null | head -1 || true)"
  if [ -z "${MATCH_DIR}" ]; then
    echo "WARN: no match dir for index ${label_index}" 1>&2
    continue
  fi

  if python3 "${ROOT}/script/validate_match_archive.py" "${MATCH_DIR}" \
      --min-p9-decision-lines "${MIN_P9_LINES}" \
      --json-out "${MATCH_DIR}/archive_validation.json"; then
    valid_count=$((valid_count + 1))
    echo "Match marked VALID (${valid_count}/${COUNT})"
    match_index=$((match_index + 1))
  else
    echo "Match marked INVALID — removing from archive: ${MATCH_DIR}" 1>&2
    cat "${MATCH_DIR}/archive_validation.json" 2>/dev/null || true
    if [ "${PV_BATCH_REMOVE_INVALID:-1}" = "1" ]; then
      rm -rf "${MATCH_DIR}"
    else
      touch "${MATCH_DIR}/.invalid"
    fi
    if [ "${REQUIRE_VALID}" != "1" ]; then
      match_index=$((match_index + 1))
    fi
  fi

  if [ "${REQUIRE_VALID}" != "1" ]; then
  :
  fi
done

export ARCHIVE_DIR
python3 - <<PY
import glob, json, os
archive = os.environ["ARCHIVE_DIR"]
rows = []
for d in sorted(glob.glob(os.path.join(archive, "match_*"))):
    vpath = os.path.join(d, "archive_validation.json")
    if os.path.isfile(vpath):
        with open(vpath, encoding="utf-8") as f:
            rows.append(json.load(f))
    else:
        rows.append({"match_dir": d, "valid": False, "missing": ["archive_validation.json"]})
out = {
    "archive": archive,
    "requested_matches": int("${COUNT}"),
    "valid_matches": sum(1 for r in rows if r.get("valid")),
    "invalid_matches": sum(1 for r in rows if not r.get("valid")),
    "matches": rows,
}
with open("${SUMMARY_JSON}", "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(f"Wrote {archive}/batch_validation_summary.json")
print(f"  valid={out['valid_matches']} invalid={out['invalid_matches']}")
PY

echo ""
echo "Batch complete. Archive: ${ARCHIVE_DIR}"
echo "Validation summary: ${SUMMARY_JSON}"
