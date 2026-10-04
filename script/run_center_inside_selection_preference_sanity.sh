#!/usr/bin/env bash
# Behavioral gated sanity for CenterInsideSelectionPreference (override ON).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/center_inside_selection_preference_sanity_${STAMP}"
BASELINE="/tmp/pv_debug/batch_runs/center_inside_selection_preference_probe_collect_20260702_234343"
OUTPUT="/tmp/pv_debug/center_inside_selection_preference_sanity.txt"
ANALYZER_RC=0
INITIAL_MATCHES="${PV_SANITY_TARGET_MATCHES:-30}"
EXTEND_BLOCK=30
DURATION=120
MAX_MATCHES="${PV_SANITY_MAX_MATCHES:-60}"
MIN_OVERRIDE_APPLIED=12
MIN_OVERRIDE_POSS=10
EARLY_CHECK_MATCHES=10
DISK_MIN_GB="${PV_SANITY_DISK_MIN_GB:-25}"
DISK_STOP_GB="${PV_SANITY_DISK_STOP_GB:-8}"

df_avail_gb() {
  df -h / | awk 'NR==2 {
    gsub(/[^0-9.]/, "", $4)
    if ($4 ~ /G/) gsub(/G/, "", $4)
    print int($4+0.5)
  }'
}

disk_guard() {
  local label="$1"
  local avail
  avail=$(df_avail_gb)
  echo "disk_guard [${label}]: ${avail}G free (min=${DISK_MIN_GB} stop=${DISK_STOP_GB})"
  if (( avail < DISK_STOP_GB )); then
    echo "ABORT: disk ${avail}G < ${DISK_STOP_GB}G"
    exit 1
  fi
  if (( avail < DISK_MIN_GB )); then
    echo "WARN: disk ${avail}G < ${DISK_MIN_GB}G — continuing with caution"
  fi
}

cleanup_parallel_temps() {
  rm -rf /tmp/pv_parallel_debug /tmp/pv_parallel_logs /tmp/pv_parallel_runtime /tmp/pv_parallel_opponent
}

# shellcheck source=/dev/null
source "${ROOT}/script/center_inside_selection_preference_probe_env.sh"
export PV_ARCHIVE_DIR="${SANITY_ROOT}"
export PV_CENTER_INSIDE_SELECTION_PREFERENCE=true
export PV_ENABLE_U10_SECOND_LINE_RUNNER_PROBE=false
export PV_BATCH_MAX_ATTEMPTS=300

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
    ga = data.setdefault("GameAnalysis", {})
    ga["EnableU10SecondLineRunnerProbe"] = False
    tmp = path + ".restore_tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    os.replace(tmp, path)
    print(f"restored {path}: UseCenterInsideSelectionPreference=false")
PY
}

cleanup_exit() {
  restore_json
}
trap cleanup_exit EXIT INT TERM

probe_stats() {
  python3 - <<'PY' "${SANITY_ROOT}" "${ROOT}/script"
import glob, json, os, sys
sys.path.insert(0, sys.argv[2])
from analyze_center_inside_selection_preference_probe import load_probes, poss_key
from analyze_attack_route_and_shape_selection_audit import (
    build_possessions, discover_matches, load_match_bundle, route_stats
)
root = sys.argv[1]
probes = load_probes(root)
applied = [p for p in probes if p.get("override_applied")]
would = [p for p in probes if p.get("would_override")]
poss_applied = {poss_key(p) for p in applied}
poss_would = {poss_key(p) for p in would}
valid = 0
lost = trap = stagnant = poss_n = 0
for md in discover_matches(root):
    b = load_match_bundle(md)
    if not b.get("kicks"):
        continue
    valid += 1
    poss = build_possessions(b, root)
    poss_n += len(poss)
    for p in poss:
        if p.outcome == "lost":
            lost += 1
        elif p.outcome == "trap":
            trap += 1
        elif p.outcome == "sterile":
            stagnant += 1
print(len(probes))
print(len(would))
print(len(applied))
print(len(poss_would))
print(len(poss_applied))
print(valid)
print(poss_n)
print(lost)
print(trap)
print(stagnant)
PY
}

early_trap_check() {
  python3 - <<'PY' "${SANITY_ROOT}" "${BASELINE}" "${ROOT}/script"
import os, sys
sys.path.insert(0, sys.argv[3])
from analyze_attack_route_and_shape_selection_audit import (
    build_possessions, discover_matches, load_match_bundle, pct_f
)
def metrics(root):
    lost = trap = sterile = n = 0
    for md in discover_matches(root):
        b = load_match_bundle(md)
        if not b.get("kicks"):
            continue
        for p in build_possessions(b, root):
            n += 1
            if p.outcome == "lost":
                lost += 1
            elif p.outcome == "trap":
                trap += 1
            elif p.outcome == "sterile":
                sterile += 1
    return n, lost, trap, sterile
cur_n, cur_l, cur_t, cur_s = metrics(sys.argv[1])
base_n, base_l, base_t, base_s = metrics(sys.argv[2])
if cur_n < 20:
    print("OK")
    sys.exit(0)
cur_lost_pct = 100.0 * cur_l / cur_n
base_lost_pct = 100.0 * base_l / base_n if base_n else 0
cur_trap_pct = 100.0 * (cur_t + cur_s) / cur_n
base_trap_pct = 100.0 * (base_t + base_s) / base_n if base_n else 0
if cur_lost_pct > base_lost_pct + 8.0 or cur_trap_pct > base_trap_pct + 12.0:
    print(f"FAIL lost={cur_lost_pct:.1f}% vs base {base_lost_pct:.1f}% trap+sterile={cur_trap_pct:.1f}% vs {base_trap_pct:.1f}%")
    sys.exit(1)
print("OK")
PY
}

mkdir -p "${SANITY_ROOT}"
DISK_BEFORE=$(df_avail_gb)
echo "Disk before sanity: ${DISK_BEFORE}G free"
cleanup_parallel_temps
disk_guard "preflight"

echo "Building sample_player..."
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${SANITY_ROOT}/build.log" 2>&1); then
  echo "Build FAILED"
  tail -40 "${SANITY_ROOT}/build.log"
  exit 1
fi
echo "Build OK"

cat >"${SANITY_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "center_inside_selection_preference_sanity",
  "opponent": "HELIOS2025",
  "duration_s": ${DURATION},
  "baseline": "${BASELINE}",
  "flags": {
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true,
    "UseCenterInsideSelectionPreference": true
  }
}
EOF

TARGET="${INITIAL_MATCHES}"
echo "Sanity: ${TARGET}×${DURATION}s (max=${MAX_MATCHES}) → ${SANITY_ROOT}"
cleanup_parallel_temps
disk_guard "before_batch"
"${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"

read -r PROBE_EVENTS WOULD_N APPLIED_N WOULD_POSS APPLIED_POSS VALID POSS_TOTAL LOST TRAP STAG < <(probe_stats)
echo "stats: probes=${PROBE_EVENTS} would=${WOULD_N} applied=${APPLIED_N} poss_applied=${APPLIED_POSS} valid=${VALID}"

if [[ "${VALID}" -ge "${EARLY_CHECK_MATCHES}" ]]; then
  EARLY="$(early_trap_check || true)"
  if [[ "${EARLY}" == FAIL* ]]; then
    echo "EARLY STOP: ${EARLY}"
    python3 "${ROOT}/script/analyze_center_inside_selection_preference_sanity.py" \
      --batch-root "${SANITY_ROOT}" \
      --baseline "${BASELINE}" \
      --output "${OUTPUT}" \
      --verdict FAIL \
      --early-stop "${EARLY}"
    echo "Report: ${OUTPUT}"
    exit 2
  fi
fi

while [[ "${TARGET}" -lt "${MAX_MATCHES}" ]]; do
  if [[ "${APPLIED_N}" -ge "${MIN_OVERRIDE_APPLIED}" && "${APPLIED_POSS}" -ge "${MIN_OVERRIDE_POSS}" ]]; then
    echo "Stop: applied=${APPLIED_N} poss_applied=${APPLIED_POSS}"
    break
  fi
  TARGET=$((TARGET + EXTEND_BLOCK))
  if [[ "${TARGET}" -gt "${MAX_MATCHES}" ]]; then
    TARGET="${MAX_MATCHES}"
  fi
  echo "Extending to ${TARGET} (applied=${APPLIED_N} poss=${APPLIED_POSS})"
  cleanup_parallel_temps
  disk_guard "before_extend"
  "${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"
  read -r PROBE_EVENTS WOULD_N APPLIED_N WOULD_POSS APPLIED_POSS VALID POSS_TOTAL LOST TRAP STAG < <(probe_stats)
  echo "stats: applied=${APPLIED_N} poss_applied=${APPLIED_POSS} valid=${VALID}"
  if [[ "${TARGET}" -ge "${MAX_MATCHES}" ]]; then
    break
  fi
done

python3 "${ROOT}/script/analyze_center_inside_selection_preference_sanity.py" \
  --batch-root "${SANITY_ROOT}" \
  --baseline "${BASELINE}" \
  --output "${OUTPUT}" || ANALYZER_RC=$?
ANALYZER_RC="${ANALYZER_RC:-0}"

echo ""
echo "Sanity complete."
echo "  batch: ${SANITY_ROOT}"
echo "  report: ${OUTPUT}"
echo "  override_applied=${APPLIED_N} poss_applied=${APPLIED_POSS} valid=${VALID}"
echo "  analyzer_exit=${ANALYZER_RC}"

restore_json

exit "${ANALYZER_RC:-0}"
