#!/usr/bin/env bash
# P9HalfSpaceReceivePocket V1.1 parametric sanity vs HELIOS (experiment only, no A/B).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_half_space_receive_pocket_v11_sanity_${STAMP}"
mkdir -p "${SANITY_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=40
export PV_PORT_BASE=12750
export PV_PORT_STEP=100
export PV_ARCHIVE_DIR="${SANITY_ROOT}"

export_flags_off() {
  export PV_PASS_TO_9_TRAP_RISK_PENALTY=false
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
  export PV_P9_HALF_SPACE_SUPPORT=false
  export PV_P9_PRESUPPORT_U10=false
  export PV_P9_U10_WING_ESCAPE_PREFERENCE=false
  export PV_P9_U11_SHORT_ESCAPE=false
  export PV_P9_U11_SHORT_ESCAPE_UNMARK=false
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V1=false
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V2=false
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V3=false
  export PV_P9_WING_TRAP_DRIBBLE_PENALTY=false
  export PV_P9_EXPLICIT_WING_CUT_IN=false
  export PV_P9_U10_MACRO_HALF_SPACE=false
  export PV_P9_U10_MACRO_HALF_SPACE_REACH_STABLE=false
  export PV_P9_U10_MACRO_HALF_SPACE_LEAD_POCKET=false
  export PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC=false
  export PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK=false
}

export_experiment_on() {
  export PV_P9_HALF_SPACE_RECEIVE_POCKET=true
  export PV_USE_SMART_SHOOT=true
  export PV_ENABLE_GAME_ANALYSIS_LOG=true

  # V1.1 relaxed params
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_MIN_BALL_X=20.0
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_MAX_BALL_X=62.0
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_MIN_P9_X=22.0
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_MAX_P9_X=62.0
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_TARGET_ABS_Y=14.0
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_MAX_MOVE_FROM_HOME=18.0
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_MIN_HOLD_CYCLES=8
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_MAX_HOLD_CYCLES=18
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_POSSESSION_GRACE_CYCLES=3
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_ALLOW_PROBABLE_POSSESSION=true
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_ALLOW_RECENT_POSSESSION=true
  export PV_P9_HALF_SPACE_RECEIVE_POCKET_RECENT_POSSESSION_CYCLES=3
}

TARGET_MATCHES=5
MAX_MATCHES=9
MIN_TRIGGERS=30
MIN_REACHED=5
MIN_HS_EVENTS=5
DURATION=120
V1_BASELINE="/tmp/pv_debug/batch_runs/p9_half_space_receive_pocket_sanity_20260701_201734"

echo "Building sample_player..."
BUILD_LOG="${SANITY_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK"

count_stats() {
  python3 - <<'PY' "${SANITY_ROOT}"
import glob, json, os, sys
root = sys.argv[1]
triggers = reached = hs_recv = 0
for md in glob.glob(os.path.join(root, "match_*")):
    p9 = os.path.join(md, "player_09_decision.jsonl")
    if not os.path.isfile(p9):
        continue
    for line in open(p9, encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("type") != "p9_half_space_receive_pocket_audit":
            continue
        if r.get("trigger_matched"):
            triggers += 1
        if r.get("reached_pocket"):
            reached += 1
        if r.get("p9_receives_half_space") or r.get("p9_carrier_after_receive"):
            hs_recv += 1
print(triggers)
print(reached)
print(hs_recv)
PY
}

export_flags_off
export_experiment_on

cat >"${SANITY_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "p9_half_space_receive_pocket_v11_sanity",
  "version": "1.1",
  "v1_baseline": "${V1_BASELINE}",
  "flags": {
    "UseP9HalfSpaceReceivePocket": true,
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true
  },
  "params_v11": {
    "P9HalfSpaceReceivePocketMinBallX": 20.0,
    "P9HalfSpaceReceivePocketMaxBallX": 62.0,
    "P9HalfSpaceReceivePocketMinP9X": 22.0,
    "P9HalfSpaceReceivePocketMaxP9X": 62.0,
    "P9HalfSpaceReceivePocketTargetAbsY": 14.0,
    "P9HalfSpaceReceivePocketMaxMoveFromHome": 18.0,
    "P9HalfSpaceReceivePocketMinHoldCycles": 8,
    "P9HalfSpaceReceivePocketMaxHoldCycles": 18,
    "P9HalfSpaceReceivePocketPossessionGraceCycles": 3,
    "P9HalfSpaceReceivePocketAllowProbablePossession": true,
    "P9HalfSpaceReceivePocketAllowRecentPossession": true,
    "P9HalfSpaceReceivePocketRecentPossessionCycles": 3
  }
}
EOF

echo ""
echo "========== P9HalfSpaceReceivePocket V1.1 sanity: ${TARGET_MATCHES}×${DURATION}s vs HELIOS =========="
"${ROOT}/script/run_real_match_batch.sh" "${TARGET_MATCHES}" "${DURATION}"

read -r TRIG REACHED HS_RECV < <(count_stats)
echo "triggers=${TRIG} reached=${REACHED} hs_receive_events=${HS_RECV}"

should_extend=0
if [[ "${TRIG}" -lt "${MIN_TRIGGERS}" ]]; then
  should_extend=1
  echo "extend reason: triggers=${TRIG} < ${MIN_TRIGGERS}"
fi
if [[ "${REACHED}" -lt "${MIN_REACHED}" ]]; then
  should_extend=1
  echo "extend reason: reached=${REACHED} < ${MIN_REACHED}"
fi
if [[ "${HS_RECV}" -lt "${MIN_HS_EVENTS}" ]]; then
  should_extend=1
  echo "extend reason: hs_receive_events=${HS_RECV} < ${MIN_HS_EVENTS}"
fi

if [[ "${TARGET_MATCHES}" -lt "${MAX_MATCHES}" && "${should_extend}" -eq 1 ]]; then
  echo "Extending batch to ${MAX_MATCHES} valid matches"
  "${ROOT}/script/run_real_match_batch.sh" "${MAX_MATCHES}" "${DURATION}"
  read -r TRIG REACHED HS_RECV < <(count_stats)
fi

python3 "${ROOT}/script/analyze_p9_half_space_receive_pocket_v11_sanity.py" \
  "${SANITY_ROOT}" \
  --baseline "${V1_BASELINE}" \
  | tee "${SANITY_ROOT}/analysis_report.txt"

echo ""
echo "Sanity root: ${SANITY_ROOT}"
echo "Restoring flags false..."
python3 - <<'PY'
import json
for path in (
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json",
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/helios2025.json",
):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    om = data.setdefault("OffensiveMove", {})
    om["UseP9HalfSpaceReceivePocket"] = False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    print("restored", path)
PY
