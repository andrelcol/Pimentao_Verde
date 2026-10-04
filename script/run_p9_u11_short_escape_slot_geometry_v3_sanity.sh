#!/usr/bin/env bash
# P9 u11 short escape + unmark + slot_geometry v1/v2/v3 body-aware sanity.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v3_sanity_${STAMP}"
V2_PRIOR="/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038"
V1_PRIOR="/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613"
BASE_PRIOR="/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210"
mkdir -p "${SANITY_ROOT}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=40
export PV_PORT_BASE=11000
export PV_PORT_STEP=100
export PV_ARCHIVE_DIR="${SANITY_ROOT}"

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
  export PV_P9_PRESUPPORT_U10=false
  export PV_P9_U10_WING_ESCAPE_PREFERENCE=false
}

export_u11_v3() {
  export PV_P9_U11_SHORT_ESCAPE=true
  export PV_P9_U11_SHORT_ESCAPE_UNMARK=true
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V1=true
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V2=true
  export PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V3=true
  export PV_P9_U11_SHORT_ESCAPE_HANDOFF_FREEZE_CYCLES=3
  export PV_P9_U11_SHORT_ESCAPE_RETARGET_MAX_MOVE=2.0
  export PV_P9_U11_SHORT_ESCAPE_REACH_SOFT_GATE=5.0
  export PV_P9_U11_SHORT_ESCAPE_DX4_IN10_PENALTY=0.8
  export PV_P9_U11_SHORT_ESCAPE_ALLOW_RETARGET_HEAVY=true
  export PV_P9_U11_SHORT_ESCAPE_DX=3.0
  export PV_P9_U11_SHORT_ESCAPE_INWARD=8.0
  export PV_P9_U11_SHORT_ESCAPE_HOLD_CYCLES=8
  export PV_P9_U11_SHORT_ESCAPE_EXTEND_ON_CARRIER=true
  export PV_P9_U11_SHORT_ESCAPE_EXTEND_CYCLES=3
  export PV_P9_U11_SHORT_ESCAPE_RELAX_TARGET_MARKED=true
  export PV_P9_U11_SHORT_ESCAPE_HEAVY_MARK_DIST=3.0
  export PV_P9_U11_SHORT_ESCAPE_MIN_P9X=35.0
  export PV_P9_U11_SHORT_ESCAPE_MAX_P9X=60.0
  export PV_P9_U11_SHORT_ESCAPE_V3_MAX_INWARD_PREFERRED=10.0
  export PV_P9_U11_SHORT_ESCAPE_V3_DEEP_INWARD_PENALTY=2.0
  export PV_P9_U11_SHORT_ESCAPE_V3_MAX_REACH_AT_HANDOFF=5.0
  export PV_P9_U11_SHORT_ESCAPE_V3_BODY_DISTANCE_PENALTY_START=4.0
  export PV_P9_U11_SHORT_ESCAPE_V3_FORWARD_DX_MIN=0.0
  export PV_P9_U11_SHORT_ESCAPE_V3_LATERAL_BAD_RATIO=2.5
  export PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX3_IN8=true
  export PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX3_IN10=true
  export PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX4_IN8=true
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

count_safe() {
  python3 - <<'PY' "${SANITY_ROOT}"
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
                if r.get("type") != "p9_u11_short_escape_chain_followup":
                    continue
                if r.get("pass_generated"):
                    gen += 1
                if r.get("pass_safe"):
                    safe += 1
print(gen)
print(safe)
PY
}

export_experiment_flags_off
export_u11_v3

cat >"${SANITY_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "p9_u11_short_escape_slot_geometry_v3_sanity",
  "slot_geometry_v1": true,
  "slot_geometry_v2": true,
  "slot_geometry_v3": true,
  "unmark_assist": true,
  "v2_prior_batch": "${V2_PRIOR}",
  "v1_prior_batch": "${V1_PRIOR}",
  "base_prior_batch": "${BASE_PRIOR}"
}
EOF

echo ""
echo "========== u11 short escape + unmark + slot_geometry_v3: ${TARGET_MATCHES}×${DURATION}s vs HELIOS =========="
"${ROOT}/script/run_real_match_batch.sh" "${TARGET_MATCHES}" "${DURATION}"

mapfile -t COUNTS < <(count_safe)
GEN="${COUNTS[0]:-0}"
SAFE="${COUNTS[1]:-0}"
echo "chain_followup pass_generated=${GEN} pass_safe=${SAFE}"

if [[ "${SAFE}" -lt "${MIN_SAFE_EVENTS}" && "${TARGET_MATCHES}" -lt "${MAX_MATCHES}" ]]; then
  EXTRA=$((MAX_MATCHES - TARGET_MATCHES))
  echo "Extending batch by ${EXTRA} matches (safe=${SAFE} < ${MIN_SAFE_EVENTS})"
  "${ROOT}/script/run_real_match_batch.sh" "${EXTRA}" "${DURATION}"
  mapfile -t COUNTS < <(count_safe)
  GEN="${COUNTS[0]:-0}"
  SAFE="${COUNTS[1]:-0}"
fi

python3 "${ROOT}/script/analyze_p9_u11_short_escape_slot_geometry_v3_sanity.py" \
  "${SANITY_ROOT}" \
  --v2-prior "${V2_PRIOR}" \
  --v1-prior "${V1_PRIOR}" \
  --base-prior "${BASE_PRIOR}" \
  | tee "${SANITY_ROOT}/analysis_report.txt"

echo ""
echo "Sanity root: ${SANITY_ROOT}"
echo "Restoring JSON flags..."
python3 - <<'PY'
import json
path = "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json"
with open(path, encoding="utf-8") as f:
    data = json.load(f)
off = data.setdefault("OffensiveMove", {})
off["UseP9U11ShortEscapeSupport"] = False
off["UseP9U11ShortEscapeUnmarkAssist"] = False
off["UseP9U11ShortEscapeSlotGeometryV1"] = False
off["UseP9U11ShortEscapeSlotGeometryV2"] = False
off["UseP9U11ShortEscapeSlotGeometryV3"] = False
off["UseP9HalfSpaceSupportPreSupportU10"] = False
off["UseP9U10WingEscapePreference"] = False
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=4)
    f.write("\n")
print("JSON restored")
PY
