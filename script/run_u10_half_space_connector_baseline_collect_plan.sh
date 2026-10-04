#!/usr/bin/env bash
# U10HalfSpaceConnector clean baseline corpus collection vs HELIOS (no feature, no A/B).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
COLLECT_ROOT="/tmp/pv_debug/batch_runs/u10_half_space_connector_baseline_collect_${STAMP}"
DURATION="${PV_COLLECT_DURATION:-300}"
INITIAL_TARGET="${PV_COLLECT_INITIAL:-30}"
EXTEND_TARGET="${PV_COLLECT_EXTEND:-40}"
EXTEND_STEP="${PV_COLLECT_EXTEND_STEP:-10}"
MIN_POSSESSIONS="${PV_COLLECT_MIN_POSSESSIONS:-150}"
MAX_MATCHES="${PV_COLLECT_MAX_MATCHES:-80}"
MIN_P9_LINES="${PV_VALIDATE_MIN_P9_DECISION_LINES:-50}"

export PV_OPPONENT=helios2025
export HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
export PV_ARCHIVE_DIR="${COLLECT_ROOT}"
export PV_BATCH_REQUIRE_VALID=1
export PV_BATCH_REMOVE_INVALID=1
export PV_BATCH_MAX_ATTEMPTS=120
export PV_PORT_BASE="${PV_PORT_BASE:-14100}"
export PV_PORT_STEP=100
export PV_VALIDATE_MIN_P9_DECISION_LINES="${MIN_P9_LINES}"

export_flags_off() {
  export PV_P9_HALF_SPACE_RECEIVE_POCKET=false
  export PV_P9_HALF_SPACE_SUPPORT=false
  export PV_P9_PRESUPPORT_U10=false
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
  export PV_P9_WING_TRAP_DRIBBLE_PENALTY=false
  export PV_P9_EXPLICIT_WING_CUT_IN=false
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
}

export_collection_on() {
  export PV_USE_SMART_SHOOT=true
  export PV_ENABLE_GAME_ANALYSIS_LOG=true
}

count_possessions() {
  ROOT="${ROOT}" python3 - <<'PY' "${COLLECT_ROOT}"
import glob, json, os, sys
root = sys.argv[1]
script = os.path.join(os.environ["ROOT"], "script")
sys.path.insert(0, script)
from analyze_attack_route_and_shape_selection_audit import build_possessions, load_match_bundle

valid = poss = 0
for md in sorted(glob.glob(os.path.join(root, "match_*"))):
    vf = os.path.join(md, "archive_validation.json")
    if not os.path.isfile(vf):
        continue
    with open(vf, encoding="utf-8") as f:
        if not json.load(f).get("valid"):
            continue
    valid += 1
    bundle = load_match_bundle(md)
    poss += len(build_possessions(bundle, root))
print(valid)
print(poss)
PY
}

mkdir -p "${COLLECT_ROOT}"
export ROOT
export_flags_off
export_collection_on

cat >"${COLLECT_ROOT}/arm_meta.json" <<EOF
{
  "experiment": "u10_half_space_connector_baseline_collect",
  "opponent": "HELIOS2025",
  "duration_sec": ${DURATION},
  "flags_on": {
    "UseSmartShoot": true,
    "EnableGameAnalysisLog": true
  },
  "flags_off": "all experimental offensive/chain flags"
}
EOF

echo "Building sample_player..."
BUILD_LOG="${COLLECT_ROOT}/build.log"
if ! (cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)" >"${BUILD_LOG}" 2>&1); then
  echo "Build FAILED — see ${BUILD_LOG}"
  tail -40 "${BUILD_LOG}"
  exit 1
fi
echo "Build OK"

TARGET="${INITIAL_TARGET}"
echo ""
echo "========== U10HalfSpaceConnector baseline collect: target ${TARGET}×${DURATION}s vs HELIOS =========="
echo "Archive: ${COLLECT_ROOT}"
"${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"

read -r VALID_MATCHES POSSESSIONS < <(count_possessions)
echo "after block: valid_matches=${VALID_MATCHES} possessions=${POSSESSIONS}"

if [[ "${POSSESSIONS}" -lt "${MIN_POSSESSIONS}" && "${TARGET}" -lt "${EXTEND_TARGET}" ]]; then
  TARGET="${EXTEND_TARGET}"
  echo "Extending to ${TARGET} valid matches (possessions=${POSSESSIONS} < ${MIN_POSSESSIONS})"
  "${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"
  read -r VALID_MATCHES POSSESSIONS < <(count_possessions)
fi

while [[ "${POSSESSIONS}" -lt "${MIN_POSSESSIONS}" && "${TARGET}" -lt "${MAX_MATCHES}" ]]; do
  TARGET=$((TARGET + EXTEND_STEP))
  echo "Extending to ${TARGET} valid matches (possessions=${POSSESSIONS} < ${MIN_POSSESSIONS})"
  "${ROOT}/script/run_real_match_batch.sh" "${TARGET}" "${DURATION}"
  read -r VALID_MATCHES POSSESSIONS < <(count_possessions)
done

REPORT="${COLLECT_ROOT}/baseline_collection_report.txt"
python3 - <<PY
import glob, json, os, sys
from collections import Counter

root = "${COLLECT_ROOT}"
script_dir = "${ROOT}/script"
sys.path.insert(0, script_dir)
from analyze_attack_route_and_shape_selection_audit import build_possessions, load_match_bundle

matches = []
possessions = []
for md in sorted(glob.glob(os.path.join(root, "match_*"))):
    vf = os.path.join(md, "archive_validation.json")
    if not os.path.isfile(vf):
        continue
    with open(vf, encoding="utf-8") as f:
        val = json.load(f)
    if not val.get("valid"):
        continue
    matches.append(val)
    bundle = load_match_bundle(md)
    possessions.extend(build_possessions(bundle, root))

routes = Counter(p.route_label for p in possessions)
outcomes = Counter(p.outcome for p in possessions)
lines = []
w = lines.append
w("=" * 72)
w("U10HalfSpaceConnector Baseline Collection Report")
w("=" * 72)
w(f"root: {root}")
w(f"valid_matches: {len(matches)}")
w(f"possessions: {len(possessions)}")
w(f"min_target: ${MIN_POSSESSIONS}")
w(f"reached_min: {'YES' if len(possessions) >= ${MIN_POSSESSIONS} else 'NO'}")
w("")
w("## Match validation")
for m in matches:
    w(f"  {os.path.basename(m['match_dir'])} valid={m.get('valid')}")
w("")
w("## Route distribution")
for route, cnt in routes.most_common():
    w(f"  {route}: {cnt}")
w("")
w("## Outcomes")
w(f"  {dict(outcomes)}")
with open(root + "/baseline_collection_report.txt", "w", encoding="utf-8") as f:
    f.write("\\n".join(lines) + "\\n")
print("\\n".join(lines))
PY

echo ""
echo "Running post-collect analyses..."

python3 "${ROOT}/script/find_helios_baseline_archives.py" \
  --roots "${COLLECT_ROOT}" \
  --rerun-dryrun \
  --output "/tmp/pv_debug/u10_half_space_connector_corpus_recovery_post_collect.txt" \
  --json-out "/tmp/pv_debug/u10_half_space_connector_corpus_recovery_post_collect.json" \
  || true

python3 "${ROOT}/script/analyze_u10_half_space_connector_route_dryrun.py" \
  --batch-root "${COLLECT_ROOT}" \
  --output "/tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt"

python3 "${ROOT}/script/analyze_attack_route_and_shape_selection_audit.py" \
  --batch-root "${COLLECT_ROOT}" \
  --output "/tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt"

python3 "${ROOT}/script/analyze_u10_half_space_connector_route_dryrun.py" \
  --batch-root /tmp/pv_debug/batch_runs \
  --output "/tmp/pv_debug/u10_half_space_connector_route_dryrun_all_batches.txt" \
  || true

echo ""
echo "Collection root: ${COLLECT_ROOT}"
echo "Report: ${REPORT}"
echo "Valid matches: ${VALID_MATCHES}"
echo "Possessions: ${POSSESSIONS}"
echo ""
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
    exp = [
        "UseP9HalfSpaceReceivePocket", "UseP9WingTrapDribblePenalty",
        "UseP9U10MacroHalfSpaceSupport", "UseP9HalfSpaceSupport",
        "UsePassTo9TrapRiskPenalty", "UseAdvancedOffensiveSupport",
    ]
    bad = [k for k in exp if om.get(k) is True]
    print(path.split("/")[-1], "bad_flags=", bad or "none")
PY

if [[ "${POSSESSIONS}" -lt "${MIN_POSSESSIONS}" ]]; then
  echo "WARN: only ${POSSESSIONS} possessions (target ${MIN_POSSESSIONS})" >&2
  exit 1
fi
