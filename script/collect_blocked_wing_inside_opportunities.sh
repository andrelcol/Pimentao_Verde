#!/usr/bin/env bash
# Collect HELIOS match archives for blocked-wing inside opportunity analysis.
# Stops when >= TARGET_P9_WING_CYCLES valid p9 wing 35-60 kick cycles OR MAX_VALID_MATCHES valid matches.
#
# Usage: ./script/collect_blocked_wing_inside_opportunities.sh [target_cycles] [max_matches] [duration_sec]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET_CYCLES="${1:-30}"
MAX_VALID_MATCHES="${2:-10}"
DURATION="${3:-300}"
PORT_BASE="${PV_PORT_BASE:-7000}"
PORT_STEP="${PV_PORT_STEP:-100}"

ARCHIVE_DIR="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/blocked_wing_inside_opportunity_$(date +%Y%m%d_%H%M%S)}"
mkdir -p "${ARCHIVE_DIR}"

HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
if [ ! -x "${HELIOS_DIR}/start.sh" ]; then
  echo "ERRO: HELIOS not found at ${HELIOS_DIR}" >&2
  exit 1
fi

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR}"
export PV_BLOCKED_WING_INSIDE_PREFERENCE=false
export PV_GOAL_TERMINAL_RESCORE=false
export PV_CHAIN_PLANNED_SECOND_STEP_SHOOT=false
export PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE=false
export PV_LINE_BREAK_PASS_PREFERENCE_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
export PV_USE_CENTRALIZING_CHAIN_DRIBBLE=false
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_SIDE_AWARE_SHOOT_GOAL=false
export PV_FINAL_APPROACH_CUTIN_DRIBBLE=false

export PV_ARCHIVE_DIR="${ARCHIVE_DIR}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_MAX_ATTEMPTS=$((MAX_VALID_MATCHES * 3))
export PV_VALIDATE_MIN_P9_DECISION_LINES="${PV_VALIDATE_MIN_P9_DECISION_LINES:-50}"
export PV_BATCH_REMOVE_INVALID=1

echo "Collect blocked-wing inside opportunity pool"
echo "  Archive: ${ARCHIVE_DIR}"
echo "  Target p9 wing 35-60 cycles (valid matches only): ${TARGET_CYCLES}"
echo "  Max valid matches: ${MAX_VALID_MATCHES}"
echo "  Duration: ${DURATION}s"
echo "  UseBlockedWingInsideDribblePreference=false"

if [ ! -x "${ROOT}/build/src/sample_player" ]; then
  echo "Building team (diagnostics must be current)..."
  (cd "${ROOT}/build" && cmake --build . -j"$(nproc)")
fi

valid_matches=0
total_wing_cycles=0
attempt=0

while [ "${valid_matches}" -lt "${MAX_VALID_MATCHES}" ]; do
  if [ "${total_wing_cycles}" -ge "${TARGET_CYCLES}" ]; then
    echo "Target wing cycles reached: ${total_wing_cycles} >= ${TARGET_CYCLES}"
    break
  fi

  attempt=$((attempt + 1))
  if [ "${attempt}" -gt "${PV_BATCH_MAX_ATTEMPTS}" ]; then
    echo "ERRO: max attempts ${PV_BATCH_MAX_ATTEMPTS} reached" 1>&2
    break
  fi

  port=$((PORT_BASE + (attempt - 1) % 20 * PORT_STEP))
  slot=$((valid_matches + 1))
  echo ""
  echo "========== Valid match slot ${slot}/${MAX_VALID_MATCHES} (attempt ${attempt}, port ${port}) =========="

  if ! "${ROOT}/script/run_real_match_isolated.sh" "${DURATION}" "${port}" "${ARCHIVE_DIR}" "${slot}"; then
    echo "WARN: run failed" 1>&2
    continue
  fi

  MATCH_DIR="$(ls -td "${ARCHIVE_DIR}"/match_${slot}_* 2>/dev/null | head -1 || true)"
  if [ -z "${MATCH_DIR}" ]; then
    echo "WARN: missing match dir" 1>&2
    continue
  fi

  if ! python3 "${ROOT}/script/validate_match_archive.py" "${MATCH_DIR}" \
      --json-out "${MATCH_DIR}/archive_validation.json"; then
    echo "INVALID archive — removing ${MATCH_DIR}" 1>&2
    rm -rf "${MATCH_DIR}"
    continue
  fi

  valid_matches=$((valid_matches + 1))
  wing_cycles="$(python3 - <<PY
import json, os
match_dir = "${MATCH_DIR}"
path = os.path.join(match_dir, "player_09_decision.jsonl")
n = 0
seen = set()
with open(path, encoding="utf-8", errors="replace") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("type") != "kick_decision":
            continue
        dist = r.get("self_dist_to_goal") or r.get("dist_to_goal")
        lane = r.get("self_lane") or r.get("lane")
        c = r.get("cycle")
        if dist is None or c is None:
            continue
        if not (35 < float(dist) <= 60 and lane == "wing"):
            continue
        key = int(c)
        if key in seen:
            continue
        seen.add(key)
        n += 1
print(n)
PY
)"
  total_wing_cycles=$((total_wing_cycles + wing_cycles))
  echo "  Valid match ${valid_matches}: +${wing_cycles} wing cycles (total=${total_wing_cycles})"
done

export ARCHIVE_DIR
python3 "${ROOT}/script/analyze_blocked_wing_inside_opportunity_pool.py" --root "${ARCHIVE_DIR}"

echo ""
echo "Collection finished: ${ARCHIVE_DIR}"
echo "  valid_matches=${valid_matches} total_p9_wing_35_60_cycles=${total_wing_cycles}"
