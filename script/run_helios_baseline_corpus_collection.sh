#!/usr/bin/env bash
# HELIOS baseline corpus collection — clean flags, no experimental features.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
COLLECTION_ROOT="/tmp/pv_debug/batch_runs/helios_baseline_corpus_${STAMP}"
REPORT="${COLLECTION_ROOT}/baseline_collection_report.txt"
MIN_POSSESSIONS=150
INITIAL_MATCHES=60
EXTEND_BLOCK=20
DURATION=120
MAX_TOTAL_MATCHES=200

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=300
export PV_PORT_BASE=14000
export PV_PORT_STEP=100
export PV_ARCHIVE_DIR="${COLLECTION_ROOT}"
export PV_ENABLE_GAME_ANALYSIS_LOG=true
export PV_USE_SMART_SHOOT=true

export_flags_off() {
  export PV_P9_HALF_SPACE_RECEIVE_POCKET=false
  export PV_P9_WING_TRAP_DRIBBLE_PENALTY=false
  export PV_P9_EXPLICIT_WING_CUT_IN=false
  export PV_P9_U10_MACRO_HALF_SPACE=false
  export PV_P9_U10_MACRO_HALF_SPACE_REACH_STABLE=false
  export PV_P9_U10_MACRO_HALF_SPACE_LEAD_POCKET=false
  export PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC=false
  export PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK=false
  export PV_P9_U10_WING_ESCAPE_PREFERENCE=false
  export PV_P9_U11_SHORT_ESCAPE=false
  export PV_P9_U11_SHORT_ESCAPE_UNMARK=false
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V1=false
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V2=false
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V3=false
  export PV_P9_PRESUPPORT_U10=false
  export PV_P9_HALF_SPACE_SUPPORT=false
  export PV_PASS_TO_9_TRAP_RISK_PENALTY=false
  export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
  export PV_BLOCKED_WING_INSIDE_PREFERENCE=false
  export PV_GOAL_TERMINAL_RESCORE=false
  export PV_CHAIN_PLANNED_SECOND_STEP_SHOOT=false
  export PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE=false
  export PV_LINE_BREAK_PASS_PREFERENCE_ENABLE=false
  export PV_USE_CENTRALIZING_CHAIN_DRIBBLE=false
  export PV_CENTRALITY_REWARD_ENABLE=false
  export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
  export PV_TIEBREAK_ENABLE=false
  export PV_SIDE_AWARE_SHOOT_GOAL=false
  export PV_FINAL_APPROACH_CUTIN_DRIBBLE=false
}

count_possessions() {
  python3 - <<PY "${COLLECTION_ROOT}" "${ROOT}/script"
import glob, os, sys
sys.path.insert(0, sys.argv[2])
from analyze_attack_route_and_shape_selection_audit import (
    build_possessions, discover_matches, load_match_bundle
)
root = sys.argv[1]
n = valid = 0
for md in discover_matches(root):
    b = load_match_bundle(md)
    if b["kicks"]:
        n += len(build_possessions(b, root))
        valid += 1
print(n)
print(valid)
PY
}

mkdir -p "${COLLECTION_ROOT}"

echo "Building sample_player..."
BUILD_LOG="${COLLECTION_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK"

export_flags_off

cat >"${COLLECTION_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "helios_baseline_corpus",
  "kind": "baseline_clean",
  "opponent": "HELIOS2025",
  "duration_s": ${DURATION},
  "flags": {
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true,
    "all_experimental": false
  }
}
EOF

echo ""
echo "========== HELIOS baseline corpus: initial ${INITIAL_MATCHES}×${DURATION}s =========="
echo "Archive: ${COLLECTION_ROOT}"
"${ROOT}/script/run_real_match_batch.sh" "${INITIAL_MATCHES}" "${DURATION}"

read -r POSS VALID < <(count_possessions)
echo "possessions=${POSS} valid_matches=${VALID}"

TARGET="${INITIAL_MATCHES}"
while [[ "${POSS}" -lt "${MIN_POSSESSIONS}" && "${TARGET}" -lt "${MAX_TOTAL_MATCHES}" ]]; do
  TARGET=$((TARGET + EXTEND_BLOCK))
  echo ""
  echo "========== Extending to ${TARGET} valid matches (poss=${POSS} < ${MIN_POSSESSIONS}) =========="
  "${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"
  read -r POSS VALID < <(count_possessions)
  echo "possessions=${POSS} valid_matches=${VALID}"
done

echo ""
echo "========== Post-collection analysis =========="
python3 "${ROOT}/script/find_helios_baseline_archives.py" \
  --roots /tmp/pv_debug/batch_runs \
  --json-out "${COLLECTION_ROOT}/helios_baseline_archives_scan.json" \
  --report-out "${COLLECTION_ROOT}/corpus_recovery_post_collect.txt"

python3 "${ROOT}/script/analyze_attack_route_and_shape_selection_audit.py" \
  --batch-root /tmp/pv_debug/batch_runs \
  --output /tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt \
  | tee "${COLLECTION_ROOT}/attack_route_audit_rerun.txt"

python3 "${ROOT}/script/analyze_u10_half_space_connector_route_dryrun.py" \
  --batch-root /tmp/pv_debug/batch_runs \
  --output /tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt \
  | tee "${COLLECTION_ROOT}/u10_connector_dryrun_rerun.txt"

python3 "${ROOT}/script/analyze_baseline_collection_report.py" \
  "${COLLECTION_ROOT}" \
  --min-possessions "${MIN_POSSESSIONS}" \
  --output "${REPORT}"

echo ""
echo "Collection root: ${COLLECTION_ROOT}"
echo "Report: ${REPORT}"

echo "Confirming JSON experimental flags false..."
python3 - <<'PY'
import json
for path in (
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json",
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/helios2025.json",
):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    om = data.setdefault("OffensiveMove", {})
    chain = data.setdefault("ChainAction", {})
    exp_keys = [
        "UseP9HalfSpaceReceivePocket", "UseP9WingTrapDribblePenalty",
        "UseP9ExplicitWingCutInDribbleCandidates", "UseP9U10MacroHalfSpaceSupport",
        "UseP9HalfSpaceSupport", "UsePassTo9TrapRiskPenalty",
        "UseAdvancedOffensiveSupport", "UseGoalTerminalRescore",
        "UseChainPlannedSecondStepShoot", "UseProgressivePassTierBonus",
        "UseLineBreakPassPreference", "UseCentralizingChainDribble",
        "UseCentralityRewardEvaluator", "UseApproachCentralLaneReward",
        "UseCentralLaneRawBestTieBreak", "UseSideAwareShootGoal",
        "UseBlockedWingInsideDribblePreference",
    ]
    for k in exp_keys:
        if k in om:
            om[k] = False
        if k in chain:
            chain[k] = False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    print("restored", path)
PY
