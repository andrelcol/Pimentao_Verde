#!/usr/bin/env bash
# P9→u10 pass execution audit sanity — 5×120s vs HELIOS (extend to 9 if <2 flips).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_u10_pass_execution_audit_sanity_${STAMP}"
mkdir -p "${SANITY_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_ARCHIVE_DIR="${SANITY_ROOT}"
export PV_BATCH_MAX_ATTEMPTS=40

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

export PV_P9_PRESUPPORT_U10=true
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
export PV_P9_U10_SLOT_DX=0
export PV_P9_U10_SLOT_INWARD=8

export PV_P9_U10_WING_ESCAPE_PREFERENCE=true
export PV_P9_U10_WING_ESCAPE_MAX_BONUS=6.0
export PV_P9_U10_WING_ESCAPE_MAX_GAP=6.0
export PV_P9_U10_WING_ESCAPE_MIN_U10_MARK=5.0
export PV_P9_U10_WING_ESCAPE_REQUIRE_SAFE=true
export PV_P9_U10_WING_ESCAPE_REQUIRE_WING_DRIBBLE=true
export PV_P9_U10_WING_ESCAPE_REQUIRE_PRESUPPORT_OR_ISO=true
export PV_P9_U10_WING_ESCAPE_REQUIRE_TARGET_HS_CENTER=true

export PV_P9_U10_PASS_EXECUTION_AUDIT=true

TARGET_MATCHES=5
MAX_MATCHES=9
MIN_FLIPS=2
DURATION=120

echo "Building sample_player..."
BUILD_LOG="${SANITY_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK"

count_flips() {
  python3 - <<PY "${SANITY_ROOT}"
import glob, json, os, sys
root = sys.argv[1]
flips = []
for md in sorted(glob.glob(os.path.join(root, "match_*"))):
    match = os.path.basename(md)
    path = os.path.join(md, "player_09_decision.jsonl")
    if not os.path.isfile(path):
        continue
    kick_by_cycle = {}
    pref_rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            c = int(r.get("cycle", -1))
            if r.get("type") == "kick_decision":
                kick_by_cycle[c] = r
            if r.get("type") == "p9_u10_wing_escape_preference_audit" and r.get("flipped_to_p9_u10"):
                pref_rows.append(r)
    for r in pref_rows:
        c = int(r["cycle"])
        kd = kick_by_cycle.get(c)
        if not kd or kd.get("selected_action") != "pass" or int(kd.get("receiver_unum") or 0) != 10:
            continue
        dup = False
        for other in pref_rows:
            oc = int(other["cycle"])
            if oc == c - 10 and other.get("bonus_applied_value") == r.get("bonus_applied_value"):
                dup = True
                break
        if dup:
            continue
        flips.append((match, c))
print(len(flips))
for m, c in flips:
    print(f"{m}\t{c}")
PY
}

run_batch() {
  local n="$1"
  echo ""
  echo "========== Pass execution audit sanity: ${n}×${DURATION}s vs HELIOS =========="
  "${ROOT}/script/run_real_match_batch.sh" "${n}" "${DURATION}"
}

run_batch "${TARGET_MATCHES}"

FLIP_INFO="$(count_flips)"
FLIP_COUNT="$(echo "${FLIP_INFO}" | head -1)"
echo ""
echo "Flips after ${TARGET_MATCHES} matches: ${FLIP_COUNT}"

VALID_MATCHES="$(ls -d "${SANITY_ROOT}"/match_* 2>/dev/null | wc -l)"
EXTENDED=false
if [ "${FLIP_COUNT}" -lt "${MIN_FLIPS}" ] && [ "${VALID_MATCHES}" -lt "${MAX_MATCHES}" ]; then
  NEED=$((MAX_MATCHES - VALID_MATCHES))
  echo "Extending: ${NEED} more matches (target up to ${MAX_MATCHES}, need >=${MIN_FLIPS} flips)"
  run_batch "${NEED}"
  FLIP_INFO="$(count_flips)"
  FLIP_COUNT="$(echo "${FLIP_INFO}" | head -1)"
  EXTENDED=true
fi

VALID_MATCHES="$(ls -d "${SANITY_ROOT}"/match_* 2>/dev/null | wc -l)"
INCONCLUSIVE=false
if [ "${FLIP_COUNT}" -lt "${MIN_FLIPS}" ]; then
  INCONCLUSIVE=true
fi

python3 - <<PY "${SANITY_ROOT}" "${TARGET_MATCHES}" "${MAX_MATCHES}" "${MIN_FLIPS}" "${FLIP_COUNT}" "${VALID_MATCHES}" "${EXTENDED}" "${INCONCLUSIVE}"
import json, sys
root, t, mx, mf, fc, vm, ext, inc = sys.argv[1:]
meta = {
    "experiment": "p9_u10_pass_execution_audit_sanity",
    "u10_slot_dx": 0.0,
    "u10_slot_inward": 8.0,
    "UseP9HalfSpaceSupportPreSupportU10": True,
    "UseP9U10WingEscapePreference": True,
    "P9U10WingEscapePreferenceMaxBonus": 6.0,
    "P9U10WingEscapePreferenceMaxGap": 6.0,
    "P9U10PassExecutionAudit": True,
    "matches_requested_initial": int(t),
    "matches_max": int(mx),
    "min_flips_required": int(mf),
    "flip_count": int(fc),
    "valid_matches": int(vm),
    "extended": ext == "true",
    "inconclusive": inc == "true",
    "duration_s": 120,
}
with open(f"{root}/arm_meta.json", "w", encoding="utf-8") as f:
    json.dump(meta, f, indent=2)
    f.write("\n")
PY

echo ""
echo "Archive: ${SANITY_ROOT}"
python3 "${ROOT}/script/analyze_p9_u10_pass_execution_audit.py" --batch "${SANITY_ROOT}"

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
ga["P9U10PassExecutionAudit"] = False
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=4)
    f.write("\n")
print("  restored", path)
PY
done

echo "Done. Sanity root: ${SANITY_ROOT}"
if [ "${INCONCLUSIVE}" = true ]; then
  echo "INCONCLUSIVE: fewer than ${MIN_FLIPS} p9→u10 flips after ${VALID_MATCHES} matches."
  exit 0
fi
