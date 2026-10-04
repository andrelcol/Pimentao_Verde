#!/usr/bin/env bash
# P9U10MacroHalfSpaceSupport reach-stable V2 sanity — hold/grace/early-build only.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_${STAMP}"
PRIOR_V1="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_sanity_20260630_155036"
PRIOR_REACH_AUDIT="/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt"
PRIOR_DRYRUN="/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt"
mkdir -p "${SANITY_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=40
export PV_PORT_BASE=11250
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
}

export_experiment_on() {
  export PV_P9_U10_MACRO_HALF_SPACE=true
  export PV_P9_U10_MACRO_HALF_SPACE_REACH_STABLE=true
  export PV_USE_SMART_SHOOT=true
  export PV_ENABLE_GAME_ANALYSIS_LOG=true
}

TARGET_MATCHES=5
MAX_MATCHES=9
MIN_TRIGGERS=50
MIN_MACRO_NEAR_WING=20
DURATION=120

echo "Building sample_player..."
BUILD_LOG="${SANITY_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK"

count_stats() {
  python3 - <<PY "${SANITY_ROOT}"
import glob, json, os, sys
root = sys.argv[1]
triggers = macro_near_wing = 0
for md in glob.glob(os.path.join(root, "match_*")):
    p10 = os.path.join(md, "player_10_decision.jsonl")
    p9 = os.path.join(md, "player_09_decision.jsonl")
    seen = set()
    if os.path.isfile(p10):
        for line in open(p10, encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") != "p9_u10_macro_half_space_support_audit":
                continue
            c = r.get("cycle")
            if c in seen:
                continue
            seen.add(c)
            if r.get("trigger_matched"):
                triggers += 1
    if os.path.isfile(p9):
        for line in open(p9, encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") != "p9_u10_macro_half_space_support_overlap":
                continue
            if r.get("macro_active_last_10") or r.get("macro_active_last_8"):
                macro_near_wing += 1
print(triggers)
print(macro_near_wing)
PY
}

export_flags_off
export_experiment_on

cat >"${SANITY_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "p9_u10_macro_half_space_support_reach_stable_sanity",
  "prior_v1": "${PRIOR_V1}",
  "prior_reach_audit": "${PRIOR_REACH_AUDIT}",
  "prior_dryrun": "${PRIOR_DRYRUN}",
  "flags": {
    "UseP9U10MacroHalfSpaceSupport": true,
    "UseP9U10MacroHalfSpaceSupportReachStable": true,
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true
  }
}
EOF

echo ""
echo "========== Reach-stable V2 sanity: ${TARGET_MATCHES}×${DURATION}s vs HELIOS =========="
"${ROOT}/script/run_real_match_batch.sh" "${TARGET_MATCHES}" "${DURATION}"

read -r TRIG NEAR < <(count_stats)
echo "trigger_matched=${TRIG} macro_active_near_p9_wing=${NEAR}"

if [[ "${TARGET_MATCHES}" -lt "${MAX_MATCHES}" && ( "${TRIG}" -lt "${MIN_TRIGGERS}" || "${NEAR}" -lt "${MIN_MACRO_NEAR_WING}" ) ]]; then
  EXTRA=$((MAX_MATCHES - TARGET_MATCHES))
  echo "Extending +${EXTRA} matches (triggers=${TRIG} macro_near_wing=${NEAR})"
  "${ROOT}/script/run_real_match_batch.sh" "${EXTRA}" "${DURATION}"
  read -r TRIG NEAR < <(count_stats)
fi

python3 "${ROOT}/script/analyze_p9_u10_macro_half_space_support_reach_stable_sanity.py" \
  "${SANITY_ROOT}" \
  --prior-v1 "${PRIOR_V1}" \
  --prior-reach-audit "${PRIOR_REACH_AUDIT}" \
  --prior-dryrun "${PRIOR_DRYRUN}" \
  | tee "${SANITY_ROOT}/analysis_report.txt"

echo ""
echo "Sanity root: ${SANITY_ROOT}"
echo "Restoring UseP9U10MacroHalfSpaceSupport=false and ReachStable=false..."
python3 - <<'PY'
import json
for path in (
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json",
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/helios2025.json",
):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    om = data.setdefault("OffensiveMove", {})
    om["UseP9U10MacroHalfSpaceSupport"] = False
    om["UseP9U10MacroHalfSpaceSupportReachStable"] = False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    print("restored", path)
PY
