#!/usr/bin/env bash
# P9HalfSpaceSupport A/B — baseline vs u10/u11 wing advance support.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
ARCHIVE_ROOT="/tmp/pv_debug/batch_runs/p9_half_space_support_ab_${STAMP}"
SANITY_ROOT="/tmp/pv_debug/batch_runs/p9_half_space_support_sanity_${STAMP}"
mkdir -p "${ARCHIVE_ROOT}" "${SANITY_ROOT}"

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
}

export_p9_support() {
  local flag="$1"
  export PV_P9_HALF_SPACE_SUPPORT="${flag}"
  export PV_P9_HALF_SPACE_SUPPORT_ENABLE_U10=true
  export PV_P9_HALF_SPACE_SUPPORT_ENABLE_U11=true
  export PV_P9_HALF_SPACE_SUPPORT_HOLD_CYCLES=5
  export PV_P9_HALF_SPACE_SUPPORT_MIN_DIST=35.0
  export PV_P9_HALF_SPACE_SUPPORT_MAX_DIST=60.0
  export PV_P9_HALF_SPACE_SUPPORT_MAX_ASSIGN_DIST=15.0
}

echo "Building sample_player..."
(cd "${ROOT}/build" && cmake --build . --target sample_player -j"$(nproc)")

export_experiment_flags_off

echo ""
echo "========== SANITY: 1×120s UseP9HalfSpaceSupport=true =========="
export_p9_support true
export PV_ARCHIVE_DIR="${SANITY_ROOT}/sanity"
mkdir -p "${PV_ARCHIVE_DIR}"
"${ROOT}/script/run_real_match_batch.sh" 1 120

echo ""
echo "Sanity assignment check:"
python3 - <<PY "${SANITY_ROOT}"
import glob, json, os, sys
root = sys.argv[1]
created = executed = 0
for md in glob.glob(os.path.join(root, "**", "match_*"), recursive=True):
    p = os.path.join(md, "support_analysis.jsonl")
    if not os.path.isfile(p):
        continue
    for l in open(p, encoding="utf-8", errors="replace"):
        if not l.strip():
            continue
        try:
            r = json.loads(l)
        except json.JSONDecodeError:
            continue
        if r.get("type") != "p9_half_space_support":
            continue
        if r.get("assignment_created"):
            created += 1
        if r.get("assignment_executed"):
            executed += 1
print(f"  p9_half_space_support events: created={created} executed={executed}")
if created == 0 and executed == 0:
    print("  WARNING: no assignments logged in sanity run")
PY

run_arm() {
  local label="$1"
  local flag="$2"
  export_p9_support "${flag}"
  export PV_ARCHIVE_DIR="${ARCHIVE_ROOT}/${label}"
  mkdir -p "${PV_ARCHIVE_DIR}"
  echo ""
  echo "========== ${label} UseP9HalfSpaceSupport=${flag} =========="
  "${ROOT}/script/run_real_match_batch.sh" 5 300
}

run_arm baseline false
run_arm experiment true

echo ""
echo "Archive: ${ARCHIVE_ROOT}"
python3 "${ROOT}/script/analyze_p9_half_space_support_ab.py" --root "${ARCHIVE_ROOT}"

echo ""
echo "Restoring UseP9HalfSpaceSupport=false in JSON..."
for jf in "${ROOT}/src/data/settings/pimentao_verde.json" "${ROOT}/src/data/settings/helios2025.json"; do
  python3 - <<PY "${jf}"
import json, sys
path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    data = json.load(f)
off = data.setdefault("OffensiveMove", data)
off["UseP9HalfSpaceSupport"] = False
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=4)
    f.write("\n")
print("  restored", path)
PY
done

echo "Done. Archive: ${ARCHIVE_ROOT}"
