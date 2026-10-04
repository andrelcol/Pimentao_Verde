#!/usr/bin/env bash
# P9 pre-support u10 intermediate slot sanity — Arm A dx=+3/in=5, Arm B dx=+3/in=6.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_presupport_u10_intermediate_slot_sanity_${STAMP}"
PRIOR_DX4_IN3="/tmp/pv_debug/batch_runs/p9_presupport_u10_physical_slot_sanity_20260629_111206"
PRIOR_PHYSICAL_GATE="/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213"
PRIOR_ARM_A="/tmp/pv_debug/batch_runs/p9_presupport_u10_slot_escape_sanity_20260627_091600/arm_a_aligned_dx0_in8"
mkdir -p "${SANITY_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=40
export PV_PORT_BASE=10000
export PV_PORT_STEP=100

export_experiment_flags_off() {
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
  export PV_P9_U10_WING_ESCAPE_PREFERENCE=false
}

export_presupport_base() {
  export PV_P9_PRESUPPORT_U10=true
  export PV_P9_HALF_SPACE_SUPPORT=false
  export PV_P9_HALF_SPACE_SUPPORT_ENABLE_U10=true
  export PV_P9_HALF_SPACE_SUPPORT_ENABLE_U11=false
  export PV_P9_HALF_SPACE_SUPPORT_HOLD_CYCLES=8
  export PV_P9_HALF_SPACE_SUPPORT_MIN_DIST=35.0
  export PV_P9_HALF_SPACE_SUPPORT_MAX_DIST=60.0
  export PV_P9_HALF_SPACE_SUPPORT_MAX_ASSIGN_DIST=15.0
  export PV_P9_HALF_SPACE_SUPPORT_REQUIRE_CARRIER=false
  export PV_P9_PRESUPPORT_TRIGGER_BALL_WING=true
  export PV_P9_PRESUPPORT_RELEASE_P9_LEFT_WING=true
  export PV_P9_PRESUPPORT_RELEASE_POSSESSION_LOST=true
  export PV_P9_PRESUPPORT_RELEASE_TARGET_MARKED=true
  export PV_P9_PRESUPPORT_RELEASE_REACHED_SAFE_PASS=true
  export PV_P9_PRESUPPORT_EXTEND_ON_CARRIER=true
  export PV_P9_PRESUPPORT_EXTEND_CYCLES=3
  export PV_P9_PRESUPPORT_RELAX_LEFT_WING=true
  export PV_P9_PRESUPPORT_LEFT_WING_TOLERANCE=3
  export PV_P9_PRESUPPORT_RELAX_TARGET_MARKED=true
  export PV_P9_PRESUPPORT_HEAVY_MARK_DIST=3.0
}

TARGET_MATCHES=5
MAX_MATCHES=9
MIN_SAFE_EVENTS=5
DURATION=120

echo "Building sample_player..."
BUILD_LOG="${SANITY_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK"

count_arm_safe() {
  local arm_root="$1"
  python3 - <<PY "${arm_root}"
import glob, json, os, sys
root = sys.argv[1]
gen = safe = 0
for md in glob.glob(os.path.join(root, "match_*")):
    for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if r.get("type") != "p9_presupport_u10_chain_followup":
                    continue
                if r.get("pass_generated"):
                    gen += 1
                if r.get("pass_safe"):
                    safe += 1
print(gen)
print(safe)
PY
}

run_arm_batch() {
  local arm_root="$1"
  local label="$2"
  local n="$3"
  export PV_ARCHIVE_DIR="${arm_root}"
  echo ""
  echo "========== ${label}: ${n}×${DURATION}s vs HELIOS =========="
  "${ROOT}/script/run_real_match_batch.sh" "${n}" "${DURATION}"
}

run_arm() {
  local arm="$1"
  local dx="$2"
  local inward="$3"
  local arm_root="${SANITY_ROOT}/${arm}"
  mkdir -p "${arm_root}"

  export_experiment_flags_off
  export_presupport_base
  export PV_P9_U10_SLOT_DX="${dx}"
  export PV_P9_U10_SLOT_INWARD="${inward}"

  run_arm_batch "${arm_root}" "${arm} dx=${dx} inward=${inward}" "${TARGET_MATCHES}"

  STATS="$(count_arm_safe "${arm_root}")"
  GEN_COUNT="$(echo "${STATS}" | head -1)"
  SAFE_COUNT="$(echo "${STATS}" | tail -1)"
  VALID_MATCHES="$(ls -d "${arm_root}"/match_* 2>/dev/null | wc -l)"
  EXTENDED=false

  echo "After ${TARGET_MATCHES} matches [${arm}]: pass_generated=${GEN_COUNT} pass_safe=${SAFE_COUNT}"

  if [ "${SAFE_COUNT}" -lt "${MIN_SAFE_EVENTS}" ] && [ "${VALID_MATCHES}" -lt "${MAX_MATCHES}" ]; then
    NEED=$((MAX_MATCHES - VALID_MATCHES))
    echo "Extending ${arm}: ${NEED} more matches (need >=${MIN_SAFE_EVENTS} pass_safe)"
    run_arm_batch "${arm_root}" "${arm} extend" "${NEED}"
    STATS="$(count_arm_safe "${arm_root}")"
    GEN_COUNT="$(echo "${STATS}" | head -1)"
    SAFE_COUNT="$(echo "${STATS}" | tail -1)"
    EXTENDED=true
  fi

  VALID_MATCHES="$(ls -d "${arm_root}"/match_* 2>/dev/null | wc -l)"
  INCONCLUSIVE=false
  if [ "${SAFE_COUNT}" -lt "${MIN_SAFE_EVENTS}" ]; then
    INCONCLUSIVE=true
  fi

  python3 - <<PY "${arm_root}" "${arm}" "${dx}" "${inward}" "${TARGET_MATCHES}" "${MAX_MATCHES}" "${MIN_SAFE_EVENTS}" "${GEN_COUNT}" "${SAFE_COUNT}" "${VALID_MATCHES}" "${EXTENDED}" "${INCONCLUSIVE}"
import json, sys, os
arm_root, arm, dx, inward, t, mx, mf, gen, safe, vm, ext, inc = sys.argv[1:]
meta = {
    "arm": arm,
    "u10_slot_dx": float(dx),
    "u10_slot_inward": float(inward),
    "UseP9HalfSpaceSupportPreSupportU10": True,
    "UseP9HalfSpaceSupport": False,
    "P9HalfSpaceSupportExtendOnP9Carrier": True,
    "P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff": True,
    "UseP9U10WingEscapePreference": False,
    "matches_requested_initial": int(t),
    "matches_max": int(mx),
    "min_safe_events_required": int(mf),
    "pass_generated_count": int(gen),
    "pass_safe_count": int(safe),
    "valid_matches": int(vm),
    "extended": ext == "true",
    "inconclusive": inc == "true",
    "duration_s": 120,
}
with open(os.path.join(arm_root, "arm_meta.json"), "w", encoding="utf-8") as f:
    json.dump(meta, f, indent=2)
    f.write("\n")
PY

  echo "${arm} done: safe=${SAFE_COUNT} valid_matches=${VALID_MATCHES} inconclusive=${INCONCLUSIVE}"
}

export_experiment_flags_off
run_arm "arm_a_dx3_in5" "3" "5"
run_arm "arm_b_dx3_in6" "3" "6"

python3 - <<PY "${SANITY_ROOT}" "${PRIOR_DX4_IN3}" "${PRIOR_PHYSICAL_GATE}" "${PRIOR_ARM_A}"
import json, sys, os
root, prior4, prior_pg, prior_a = sys.argv[1:]
meta = {
    "experiment": "p9_presupport_u10_intermediate_slot",
    "prior_dx4_in3_batch": prior4,
    "prior_physical_gate_batch": prior_pg,
    "prior_arm_a_batch": prior_a,
}
with open(os.path.join(root, "experiment_meta.json"), "w", encoding="utf-8") as f:
    json.dump(meta, f, indent=2)
    f.write("\n")
PY

echo ""
echo "Archive root: ${SANITY_ROOT}"
python3 "${ROOT}/script/analyze_p9_presupport_u10_intermediate_slot_sanity.py" \
  --root "${SANITY_ROOT}" \
  --prior-dx4-in3 "${PRIOR_DX4_IN3}" \
  --prior-physical-gate "${PRIOR_PHYSICAL_GATE}" \
  --prior-arm-a "${PRIOR_ARM_A}"

echo ""
echo "Restoring JSON flags false..."
for jf in "${ROOT}/src/data/settings/pimentao_verde.json" "${ROOT}/src/data/settings/helios2025.json"; do
  python3 - <<PY "${jf}"
import json, sys
path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    data = json.load(f)
off = data.setdefault("OffensiveMove", data)
ga = data.setdefault("GameAnalysis", {})
off["UseP9HalfSpaceSupport"] = False
off["UseP9HalfSpaceSupportPreSupportU10"] = False
off["P9HalfSpaceSupportTriggerBallWingProgression"] = False
off["P9HalfSpaceSupportExtendOnP9Carrier"] = False
off["P9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier"] = False
off["P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff"] = False
off["UseP9U10WingEscapePreference"] = False
off["P9U10WingEscapePreferenceMaxBonus"] = 5.0
off["P9U10WingEscapePreferenceMaxGap"] = 5.0
off["P9HalfSpaceSupportU10SlotDx"] = 3.0
off["P9HalfSpaceSupportU10SlotInward"] = 11.0
off["P9U10WingEscapePreferenceBlockBackwardPass"] = False
off["P9U10WingEscapePreferenceMinForwardDx"] = 0.0
off["P9U10WingEscapePreferenceRequireBallTowardTarget"] = False
off["P9U10WingEscapePreferenceRequireSmartKickSuccess"] = False
off["P9U10WingEscapePreferenceMaxReceiverCycle"] = 6
off["P9U10WingEscapePreferenceMaxPassAngleAbs"] = 110.0
off["P9U10WingEscapePreferenceMinCarrierOpponentDist"] = 5.0
ga["P9U10PassExecutionAudit"] = False
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=4)
    f.write("\n")
print("  restored", path)
PY
done

echo "Done. Sanity root: ${SANITY_ROOT}"
