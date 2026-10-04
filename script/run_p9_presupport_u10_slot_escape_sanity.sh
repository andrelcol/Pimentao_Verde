#!/usr/bin/env bash
# P9 pre-support u10 slot escape sanity — Arm A (dx=0,in=8) + Arm B (dx=-1,in=10), 3×120s each.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_presupport_u10_slot_escape_sanity_${STAMP}"
mkdir -p "${SANITY_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1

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
}

export_presupport_handoff_base() {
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

echo "Building sample_player..."
BUILD_LOG="${SANITY_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK"

export_experiment_flags_off

run_arm() {
  local arm="$1"
  local dx="$2"
  local inward="$3"
  local arm_root="${SANITY_ROOT}/${arm}"
  mkdir -p "${arm_root}"

  export_presupport_handoff_base
  export PV_P9_U10_SLOT_DX="${dx}"
  export PV_P9_U10_SLOT_INWARD="${inward}"
  export PV_ARCHIVE_DIR="${arm_root}"

  echo ""
  echo "========== ${arm}: dx=${dx} inward=${inward} — 3×120s =========="
  "${ROOT}/script/run_real_match_batch.sh" 3 120

  python3 - <<PY "${arm_root}" "${arm}" "${dx}" "${inward}"
import json, sys, os
arm_root, arm, dx, inward = sys.argv[1:5]
meta = {
    "arm": arm,
    "u10_slot_dx": float(dx),
    "u10_slot_inward": float(inward),
    "support_slot": "u10_aligned_escape" if float(dx) <= 0 else "u10_more_inside",
}
with open(os.path.join(arm_root, "arm_meta.json"), "w", encoding="utf-8") as f:
    json.dump(meta, f, indent=2)
    f.write("\n")
print("Wrote", os.path.join(arm_root, "arm_meta.json"))
PY
}

run_arm "arm_a_aligned_dx0_in8" "0" "8"
run_arm "arm_b_slight_behind_dx-1_in10" "-1" "10"

echo ""
echo "Archive root: ${SANITY_ROOT}"
python3 "${ROOT}/script/analyze_p9_presupport_u10_slot_escape_sanity.py" \
  --root "${SANITY_ROOT}" \
  --baseline-relaxed "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_relaxed_mark_sanity_20260627_084744" \
  --baseline-handoff "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_sanity_20260627_083527"

echo ""
echo "Restoring JSON flags false..."
for jf in "${ROOT}/src/data/settings/pimentao_verde.json" "${ROOT}/src/data/settings/helios2025.json"; do
  python3 - <<PY "${jf}"
import json, sys
path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    data = json.load(f)
off = data.setdefault("OffensiveMove", data)
off["UseP9HalfSpaceSupport"] = False
off["UseP9HalfSpaceSupportPreSupportU10"] = False
off["P9HalfSpaceSupportTriggerBallWingProgression"] = False
off["P9HalfSpaceSupportExtendOnP9Carrier"] = False
off["P9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier"] = False
off["P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff"] = False
off["P9HalfSpaceSupportU10SlotDx"] = 3.0
off["P9HalfSpaceSupportU10SlotInward"] = 11.0
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=4)
    f.write("\n")
print("  restored", path)
PY
done

echo "Done. Sanity root: ${SANITY_ROOT}"
