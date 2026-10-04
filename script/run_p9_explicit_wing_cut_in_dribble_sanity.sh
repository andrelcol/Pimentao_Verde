#!/usr/bin/env bash
# P9ExplicitWingCutInDribbleCandidates sanity — explicit cut-in pool injection only.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_explicit_wing_cut_in_dribble_sanity_${STAMP}"
PRIOR_AUDIT="/tmp/pv_debug/p9_wing_dribble_generator_tiebreak_audit.txt"
mkdir -p "${SANITY_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=40
export PV_PORT_BASE=11050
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
  export PV_P9_HALF_SPACE_SUPPORT=false
  export PV_P9_PRESUPPORT_U10=false
  export PV_P9_U10_WING_ESCAPE_PREFERENCE=false
  export PV_P9_U11_SHORT_ESCAPE=false
  export PV_P9_WING_TRAP_DRIBBLE_PENALTY=false
}

export_experiment_on() {
  export PV_P9_EXPLICIT_WING_CUT_IN=true
  export PV_P9_EXPLICIT_WING_CUT_IN_MIN_X=35.0
  export PV_P9_EXPLICIT_WING_CUT_IN_MAX_X=60.0
  export PV_P9_EXPLICIT_WING_CUT_IN_MIN_ABS_Y=18.0
  export PV_P9_EXPLICIT_WING_CUT_IN_MAX_CANDIDATES=6
  export PV_P9_EXPLICIT_WING_CUT_IN_MAX_RISK_OPP_DIST=4.0
  export PV_USE_SMART_SHOOT=true
  export PV_ENABLE_GAME_ANALYSIS_LOG=true
}

TARGET_MATCHES=5
MAX_MATCHES=9
MIN_ACCEPTED=20
MIN_SELECTED=3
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
trigger = accepted = selected = 0
for md in glob.glob(os.path.join(root, "match_*")):
    p = os.path.join(md, "player_09_decision.jsonl")
    if not os.path.isfile(p):
        continue
    seen = set()
    for line in open(p, encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("type") != "p9_explicit_wing_cut_in_candidate_audit":
            continue
        if r.get("followup_complete"):
            continue
        c = r.get("cycle")
        if c in seen:
            continue
        seen.add(c)
        if r.get("trigger_matched"):
            trigger += 1
        accepted += int(r.get("explicit_candidates_accepted") or 0)
        if r.get("selected_is_explicit_cut_in"):
            selected += 1
print(trigger)
print(accepted)
print(selected)
PY
}

export_flags_off
export_experiment_on

cat >"${SANITY_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "p9_explicit_wing_cut_in_dribble_sanity",
  "prior_audit": "${PRIOR_AUDIT}",
  "flags": {
    "UseP9ExplicitWingCutInDribbleCandidates": true,
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true
  }
}
EOF

echo ""
echo "========== Explicit cut-in sanity: ${TARGET_MATCHES}×${DURATION}s vs HELIOS =========="
"${ROOT}/script/run_real_match_batch.sh" "${TARGET_MATCHES}" "${DURATION}"

read -r TRIG ACCEPT SEL < <(count_stats)
echo "trigger_matched=${TRIG} explicit_accepted_total=${ACCEPT} explicit_selected=${SEL}"

if [[ "${TARGET_MATCHES}" -lt "${MAX_MATCHES}" && ( "${ACCEPT}" -lt "${MIN_ACCEPTED}" || "${SEL}" -lt "${MIN_SELECTED}" ) ]]; then
  EXTRA=$((MAX_MATCHES - TARGET_MATCHES))
  echo "Extending +${EXTRA} matches (accepted=${ACCEPT} selected=${SEL})"
  "${ROOT}/script/run_real_match_batch.sh" "${EXTRA}" "${DURATION}"
  read -r TRIG ACCEPT SEL < <(count_stats)
fi

python3 "${ROOT}/script/analyze_p9_explicit_wing_cut_in_dribble_sanity.py" \
  "${SANITY_ROOT}" \
  --prior-audit "${PRIOR_AUDIT}" \
  | tee "${SANITY_ROOT}/analysis_report.txt"

echo ""
echo "Sanity root: ${SANITY_ROOT}"
echo "Restoring UseP9ExplicitWingCutInDribbleCandidates=false..."
python3 - <<'PY'
import json
for path in (
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json",
    "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/helios2025.json",
):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("ChainAction", {})["UseP9ExplicitWingCutInDribbleCandidates"] = False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    print("restored", path)
PY
