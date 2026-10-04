#!/usr/bin/env bash
# HELIOS baseline corpus extension for WingToHalfSpaceProgressionAudit.
# Clean flags, no experimental features. Does NOT modify behavior code.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
ORIGINAL_ROOT="${PV_ORIGINAL_CORPUS:-/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327}"
EXT_ROOT="/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_${STAMP}"
REPORT="${EXT_ROOT}/wing_progression_ext_report.txt"

INITIAL_MATCHES=60
EXTEND_BLOCK=20
DURATION=120
MIN_COMBINED_POSSESSIONS=300
MIN_ROUTE_N=20
MAX_COMBINED_MATCHES=140

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=400
export PV_PORT_BASE=15000
export PV_PORT_STEP=100
export PV_ARCHIVE_DIR="${EXT_ROOT}"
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

count_combined() {
  python3 - <<PY "${ORIGINAL_ROOT}" "${EXT_ROOT}" "${ROOT}/script"
import glob, os, sys
from collections import Counter
sys.path.insert(0, sys.argv[3])
from analyze_attack_route_and_shape_selection_audit import (
    build_possessions, discover_matches, load_match_bundle
)

def scan(root):
    if not os.path.isdir(root):
        return 0, 0, Counter()
    poss = []
    valid = 0
    for md in discover_matches(root):
        b = load_match_bundle(md)
        if b["kicks"]:
            poss.extend(build_possessions(b, root))
            valid += 1
    routes = Counter(p.route_label for p in poss)
    return len(poss), valid, routes

op, ov, oroutes = scan(sys.argv[1])
ep, ev, eroutes = scan(sys.argv[2])
routes = oroutes + eroutes
print(op + ep)
print(ov + ev)
print(ev)
print(routes.get("u11_u7_wing_progression", 0))
print(op)
print(ov)
print(ep)
print(routes.get("p9_wing_carrier", 0))
print(routes.get("p9_central_half_space", 0))
print(routes.get("u10_central_half_space", 0))
print(routes.get("center_circulation", 0))
PY
}

estimate_disk_need() {
  local target_matches="$1"
  # ~45MB/match observed on prior baseline archives (conservative 60MB)
  echo $((target_matches * 60))
}

mkdir -p "${EXT_ROOT}"

avail_mb=$(df -BM /tmp | awk 'NR==2 {gsub(/M/,"",$4); print $4}')
need_mb=$(estimate_disk_need 80)
echo "Disk check: ${avail_mb}MB free, estimated need ~${need_mb}MB for extension"
if [ "${avail_mb}" -lt "${need_mb}" ]; then
  echo "ERRO: insufficient disk space (need ~${need_mb}MB, have ${avail_mb}MB)" 1>&2
  exit 1
fi

if [ ! -d "${ORIGINAL_ROOT}" ] || [ -z "$(ls -A "${ORIGINAL_ROOT}"/match_* 2>/dev/null || true)" ]; then
  echo "WARN: original corpus missing or empty: ${ORIGINAL_ROOT}"
  ORIGINAL_VALID=0
  MAX_EXT_MATCHES=140
else
  ORIGINAL_VALID=$(find "${ORIGINAL_ROOT}" -maxdepth 1 -name 'match_*' -type d | wc -l)
  MAX_EXT_MATCHES=$((MAX_COMBINED_MATCHES - ORIGINAL_VALID))
  if [ "${MAX_EXT_MATCHES}" -lt 20 ]; then
    MAX_EXT_MATCHES=80
  fi
fi

echo "Building sample_player..."
BUILD_LOG="${EXT_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK (~3–5 min)"

export_flags_off

cat >"${EXT_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "helios_baseline_corpus_wing_progression_ext",
  "kind": "baseline_clean_extension",
  "original_corpus": "${ORIGINAL_ROOT}",
  "opponent": "HELIOS2025",
  "duration_s": ${DURATION},
  "flags": {
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true,
    "all_experimental": false
  }
}
EOF

START_TS=$(date +%s)
echo ""
echo "========== Extension: initial ${INITIAL_MATCHES}×${DURATION}s =========="
echo "Extension archive: ${EXT_ROOT}"
echo "Original corpus: ${ORIGINAL_ROOT}"
echo "Estimated time: ~$((INITIAL_MATCHES * 150 / 60)) min for initial block (+~2.5 min/match for extensions)"
"${ROOT}/script/run_real_match_batch.sh" "${INITIAL_MATCHES}" "${DURATION}"

read -r COMB_POSS COMB_VALID EXT_VALID ROUTE_N ORIG_POSS ORIG_VALID EXT_POSS <<<$(count_combined | tr '\n' ' ')
TARGET="${INITIAL_MATCHES}"

while true; do
  read -r COMB_POSS COMB_VALID EXT_VALID ROUTE_N ORIG_POSS ORIG_VALID EXT_POSS <<<$(count_combined | tr '\n' ' ')
  echo "combined: poss=${COMB_POSS} valid=${COMB_VALID} u11_u7_route=${ROUTE_N} ext_valid=${EXT_VALID}/${MAX_EXT_MATCHES}"

  poss_ok=0
  route_ok=0
  cap_ok=0
  [ "${COMB_POSS}" -ge "${MIN_COMBINED_POSSESSIONS}" ] && poss_ok=1
  [ "${ROUTE_N}" -ge "${MIN_ROUTE_N}" ] && route_ok=1
  [ "${COMB_VALID}" -ge "${MAX_COMBINED_MATCHES}" ] && cap_ok=1

  if { [ "${poss_ok}" -eq 1 ] && [ "${route_ok}" -eq 1 ]; } || [ "${cap_ok}" -eq 1 ] || [ "${EXT_VALID}" -ge "${MAX_EXT_MATCHES}" ]; then
    break
  fi

  if [ "${EXT_VALID}" -ge "${MAX_EXT_MATCHES}" ]; then
    break
  fi

  TARGET=$((TARGET + EXTEND_BLOCK))
  if [ "${TARGET}" -gt "${MAX_EXT_MATCHES}" ]; then
    TARGET="${MAX_EXT_MATCHES}"
  fi
  echo ""
  echo "========== Extending to ${TARGET} valid extension matches =========="
  echo "  poss=${COMB_POSS}/${MIN_COMBINED_POSSESSIONS} route_n=${ROUTE_N}/${MIN_ROUTE_N}"
  "${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"
done

END_TS=$(date +%s)
ELAPSED=$((END_TS - START_TS))

read -r COMB_POSS COMB_VALID EXT_VALID ROUTE_N ORIG_POSS ORIG_VALID EXT_POSS P9W P9HS U10HS CC <<<$(count_combined | tr '\n' ' ')

python3 "${ROOT}/script/analyze_wing_to_half_space_progression_audit.py" \
  --original "${ORIGINAL_ROOT}" \
  --extension "${EXT_ROOT}" \
  --output /tmp/pv_debug/wing_to_half_space_progression_audit.txt \
  | tee "${EXT_ROOT}/wing_progression_audit_preview.txt" || true

{
  echo "========================================================================"
  echo "HELIOS Baseline Wing Progression Extension Report"
  echo "========================================================================"
  echo ""
  echo "## A. Build/coleta"
  echo "  original batch: ${ORIGINAL_ROOT}"
  echo "  extension batch: ${EXT_ROOT}"
  echo "  original valid matches: ${ORIG_VALID:-0}"
  echo "  extension valid matches: ${EXT_VALID}"
  echo "  combined valid matches: ${COMB_VALID} (cap ${MAX_COMBINED_MATCHES})"
  echo "  elapsed_s: ${ELAPSED} (~$((ELAPSED / 60)) min)"
  echo ""
  echo "## B. Possessions"
  echo "  original possessions: ${ORIG_POSS:-0}"
  echo "  extension possessions: ${EXT_POSS}"
  echo "  combined possessions: ${COMB_POSS} (target >= ${MIN_COMBINED_POSSESSIONS})"
  echo ""
  echo "## C. Route u11_u7_wing_progression"
  echo "  n=${ROUTE_N} (target >= ${MIN_ROUTE_N})"
  echo ""
  echo "## D. Other routes (combined)"
  echo "  p9_wing_carrier: ${P9W:-0}"
  echo "  p9_central_half_space: ${P9HS:-0}"
  echo "  u10_central_half_space: ${U10HS:-0}"
  echo "  center_circulation: ${CC:-0}"
  echo ""
  echo "## E. Flags"
  echo "  UseSmartShoot=true EnableGameAnalysisLog=true all_experimental=false"
  echo ""
  echo "## F. Validation"
  echo "  batch_validation_summary: ${EXT_ROOT}/batch_validation_summary.json"
  echo ""
  echo "## G. Stop criteria"
  echo "  poss_ok=$([ "${COMB_POSS:-0}" -ge "${MIN_COMBINED_POSSESSIONS}" ] && echo YES || echo NO)"
  echo "  route_ok=$([ "${ROUTE_N:-0}" -ge "${MIN_ROUTE_N}" ] && echo YES || echo NO)"
  echo "  cap_reached=$([ "${COMB_VALID:-0}" -ge "${MAX_COMBINED_MATCHES}" ] && echo YES || echo NO)"
  echo ""
  echo "Audit output: /tmp/pv_debug/wing_to_half_space_progression_audit.txt"
} >"${REPORT}"

echo ""
echo "Extension complete."
echo "  Report: ${REPORT}"
echo "  Extension: ${EXT_ROOT}"
echo "  Combined possessions: ${COMB_POSS}  u11_u7 route: ${ROUTE_N}"
echo "  Elapsed: $((ELAPSED / 60)) min"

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
        "UseBlockedWingInsideDribblePreference", "UseFinalApproachCutInDribble",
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
