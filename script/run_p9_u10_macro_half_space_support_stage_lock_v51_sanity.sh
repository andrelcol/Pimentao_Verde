#!/usr/bin/env bash
# P9U10MacroHalfSpaceSupport V5.1 parametric stage-lock sanity.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_stage_lock_v51_sanity_${STAMP}"
PRIOR_V5="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_stage_lock_sanity_20260630_232901"
PRIOR_V4="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_timing_sync_sanity_20260630_224007"
PRIOR_V3="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_lead_pocket_sanity_20260630_215228"
PRIOR_V2="/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301"
mkdir -p "${SANITY_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=40
export PV_PORT_BASE=12550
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
  export PV_P9_U10_MACRO_HALF_SPACE_LEAD_POCKET=true
  export PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC=true
  export PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK=true
  export PV_USE_SMART_SHOOT=true
  export PV_ENABLE_GAME_ANALYSIS_LOG=true

  # V5.1 parametric overrides
  export PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MIN_BALL_REF_CYCLES=8
  export PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_REACH_DIST=6.5
  export PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_BODY_POCKET_TARGET_DIST=17.0
  export PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MAX_LEAD_DX_BEFORE_REACH=1.0
  export PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MAX_LEAD_DX_AFTER_REACH=2.0
  export PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_HOLD_MIN=14
  export PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_MAX_HOLD=24
  export PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_FREEZE=15
}

TARGET_MATCHES=5
MAX_MATCHES=9
MIN_TRIGGERS=80
MIN_MACRO_T10_PCT=25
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
  python3 - <<'PY' "${SANITY_ROOT}"
import glob, json, os, sys
root = sys.argv[1]
triggers = macro_t10 = overlaps = body_strict = 0
for md in glob.glob(os.path.join(root, "match_*")):
    active = set()
    p10 = os.path.join(md, "player_10_decision.jsonl")
    if os.path.isfile(p10):
        for line in open(p10, encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") != "p9_u10_macro_half_space_support_audit":
                continue
            if r.get("trigger_matched"):
                triggers += 1
                active.add(int(r["cycle"]))
    p9 = os.path.join(md, "player_09_decision.jsonl")
    if os.path.isfile(p9):
        for line in open(p9, encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") != "p9_u10_macro_half_space_support_overlap":
                continue
            overlaps += 1
            c = int(r["cycle"])
            if any(c - w <= 10 for w in active if w <= c):
                macro_t10 += 1
            if r.get("body_pocket_good") or (
                float(r.get("u10_dist_to_p9", 99)) <= 15
                and r.get("u10_forward_aligned") in ("forward", "aligned")
                and r.get("u10_lane") == "half_space"
            ):
                body_strict += 1
t10_pct = 100.0 * macro_t10 / overlaps if overlaps else 0.0
print(triggers)
print(macro_t10)
print(overlaps)
print(t10_pct)
print(body_strict)
PY
}

export_flags_off
export_experiment_on

cat >"${SANITY_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "p9_u10_macro_half_space_support_stage_lock_v51_sanity",
  "prior_v5": "${PRIOR_V5}",
  "prior_v4": "${PRIOR_V4}",
  "params_v51": {
    "P9U10MacroHalfSpaceStageLockMinBallRefCycles": 8,
    "P9U10MacroHalfSpaceStageLockReachDist": 6.5,
    "P9U10MacroHalfSpaceStageLockBodyPocketTargetDist": 17.0,
    "P9U10MacroHalfSpaceStageLockMaxLeadDxBeforeReach": 1.0,
    "P9U10MacroHalfSpaceStageLockMaxLeadDxAfterReach": 2.0,
    "P9U10MacroHalfSpaceTimingSyncHoldMinCycles": 14,
    "P9U10MacroHalfSpaceTimingSyncMaxHoldCycles": 24,
    "P9U10MacroHalfSpaceTimingSyncFreezeCycles": 15
  },
  "flags": {
    "UseP9U10MacroHalfSpaceSupport": true,
    "UseP9U10MacroHalfSpaceSupportReachStable": true,
    "UseP9U10MacroHalfSpaceSupportLeadPocket": true,
    "UseP9U10MacroHalfSpaceSupportTimingSync": true,
    "UseP9U10MacroHalfSpaceSupportStageLock": true
  }
}
EOF

echo ""
echo "========== V5.1 stage-lock parametric sanity: ${TARGET_MATCHES}×${DURATION}s vs HELIOS =========="
"${ROOT}/script/run_real_match_batch.sh" "${TARGET_MATCHES}" "${DURATION}"

read -r TRIG T10 OVERLAPS T10_PCT BODY < <(count_stats)
echo "triggers=${TRIG} macro_t10=${T10}/${OVERLAPS} (${T10_PCT}%) body_strict=${BODY}"

should_extend=0
if [[ "${TRIG}" -lt "${MIN_TRIGGERS}" ]]; then
  should_extend=1
  echo "extend reason: triggers=${TRIG} < ${MIN_TRIGGERS}"
fi
if python3 - <<PY
import sys
sys.exit(0 if float("${T10_PCT}") < ${MIN_MACRO_T10_PCT} else 1)
PY
then
  should_extend=1
  echo "extend reason: macro_T10=${T10_PCT}% < ${MIN_MACRO_T10_PCT}%"
fi
if [[ "${TRIG}" -ge 150 && "${BODY}" -lt 10 ]]; then
  echo "no extend: body_pocket=${BODY} < 10 but triggers=${TRIG} >= 150"
  should_extend=0
fi

if [[ "${TARGET_MATCHES}" -lt "${MAX_MATCHES}" && "${should_extend}" -eq 1 ]]; then
  EXTRA=$((MAX_MATCHES - TARGET_MATCHES))
  echo "Extending +${EXTRA} matches"
  "${ROOT}/script/run_real_match_batch.sh" "${EXTRA}" "${DURATION}"
  read -r TRIG T10 OVERLAPS T10_PCT BODY < <(count_stats)
fi

python3 "${ROOT}/script/analyze_p9_u10_macro_half_space_support_stage_lock_v51_sanity.py" \
  "${SANITY_ROOT}" \
  --prior-v5 "${PRIOR_V5}" \
  --prior-v4 "${PRIOR_V4}" \
  --prior-v3 "${PRIOR_V3}" \
  --prior-v2 "${PRIOR_V2}" \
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
    om["UseP9U10MacroHalfSpaceSupport"] = False
    om["UseP9U10MacroHalfSpaceSupportReachStable"] = False
    om["UseP9U10MacroHalfSpaceSupportLeadPocket"] = False
    om["UseP9U10MacroHalfSpaceSupportTimingSync"] = False
    om["UseP9U10MacroHalfSpaceSupportStageLock"] = False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    print("restored", path)
PY
