#!/usr/bin/env bash
# K0 actuation mechanical sanity — Phase A shadow preflight + Phase B limited apply.
# NOT an RCT. Stopping rule: 12 applies OR 8 matches OR safety stop.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOC="${ROOT}/docs/game_analysis/p9_pressure_relief_touch_v1"
TS="$(date +%Y%m%d_%H%M%S)"
OUT_BASE="${PV_K0_ACT_OUT:-/tmp/pv_debug/batch_runs/k0_touch_actuation_sanity_${TS}}"
PERSIST="${HOME}/Desktop/pv_debug_archives/k0_touch_actuation_sanity_${TS}"
PORT_BASE="${PV_PORT_BASE:-47000}"
DUR="${PV_K0_ACT_DUR:-120}"
MAX_MATCHES="${PV_K0_ACT_MAX_MATCHES:-8}"
MAX_APPLIES="${PV_K0_ACT_MAX_APPLIES:-12}"
DISK_GUARD_GB="${PV_K0_ACT_DISK_GUARD_GB:-4}"

mkdir -p "${OUT_BASE}" "${PERSIST}" "${DOC}/figures"
echo "===== K0 actuation sanity out=${OUT_BASE} ====="

# --- Preflight ---
python3 - <<'PY' | tee "${OUT_BASE}/preflight.log"
import hashlib, json, shutil, os, sys
from pathlib import Path
DOC = Path("docs/game_analysis/p9_pressure_relief_touch_v1")
frozen = json.loads((DOC/"ACTUATION_FROZEN_HASHES.json").read_text())
# eval.cpp must be identical
p = Path("src/debug/p9_pressure_relief_touch_k0_eval.cpp")
h = hashlib.sha256(p.read_bytes()).hexdigest()
assert h == frozen["sha256"]["p9_pressure_relief_touch_k0_eval.cpp"], "EVAL_HASH_DIVERGENCE"
for k in ["OFFLINE_RESULTS.json","OFFLINE_DESIGN_MANIFEST.json","DESIGN.md","PRIMITIVE_SEMANTICS.md","ACTUATION_PROTOCOL.md"]:
    got = hashlib.sha256((DOC/k).read_bytes()).hexdigest()
    assert got == frozen["sha256"][k], f"HASH_DIVERGENCE {k}"
settings = json.loads(Path("src/data/settings/pimentao_verde.json").read_text())
assert settings["OffensiveMove"]["UseP9PressureReliefTouchK0"] is False
assert settings["GameAnalysis"]["LogP9PressureReliefTouchK0Shadow"] is False
assert settings["GameAnalysis"]["LogP9PressureReliefTouchK0Actuation"] is False
assert settings["OffensiveMove"]["EnableC3HybridShadowEvaluation"] is False
du = shutil.disk_usage("/tmp")
free_gb = du.free / (1024**3)
print(f"free_gb={free_gb:.2f}")
assert free_gb >= float(os.environ.get("PV_K0_ACT_DISK_GUARD_GB","4")), "DISK_BELOW_GUARD"
# no concurrent runners
import subprocess
ps = subprocess.check_output(["bash","-lc","pgrep -af 'rcssserver|sample_player|run_real_match' || true"], text=True)
lines=[l for l in ps.splitlines() if "rcssserver" in l or "sample_player" in l]
# ignore self
lines=[l for l in lines if "pgrep" not in l]
print("runners", len(lines))
assert len(lines)==0, f"CONCURRENT_RUNNER {lines[:3]}"
print("PREFLIGHT_OK")
PY
grep -q PREFLIGHT_OK "${OUT_BASE}/preflight.log"

# Dry-run (no mutation): fixtures only
python3 "${ROOT}/script/test_k0_actuation_fixtures.py" | tee "${OUT_BASE}/fixtures.log"
grep -q FIXTURES_OK "${OUT_BASE}/fixtures.log"

export PV_OPPONENT=helios2025
export PV_TRAINER_SCENARIO=safe_kickoff
export PV_SAFE_KICKOFF=1
export PV_SAFE_KICKOFF_REFEREE_PROBE=1
export PV_FAIL_ON_INVALID_REFEREE=1
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=false
export PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET=false
export PV_V222_POSSESSION_RANDOMIZED_TRIAL=false
export PV_ENABLE_GAME_ANALYSIS_LOG=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_DEBUG_ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}"
export PV_K0_ACT_DISK_GUARD_GB="${DISK_GUARD_GB}"

count_applies() {
  local dir="$1"
  python3 - <<PY
from pathlib import Path
import json
n=0
for p in Path("${dir}").rglob("support_analysis.jsonl"):
  for line in p.open(encoding="utf-8", errors="replace"):
    try: o=json.loads(line)
    except: continue
    if o.get("type")=="k0_touch_actuation" and o.get("actuation_status")=="K0_APPLIED":
      n+=1
print(n)
PY
}

# ===== PHASE A: shadow preflight (1 match) =====
PHASE_A="${OUT_BASE}/phase_A_shadow"
mkdir -p "${PHASE_A}"
export PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION=true
export PV_LOG_C3_HYBRID_SHADOW=true
export PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_SHADOW=true
export PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_ACTUATION=false
export PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0=false
export PV_ARCHIVE_DIR="${PHASE_A}"
export PV_PORT_BASE="${PORT_BASE}"
echo "----- PHASE A shadow port=${PV_PORT_BASE} -----" >&2
bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${DUR}" 1 \
  >"${PHASE_A}/batch_runner.log" 2>&1 || true

# ===== PHASE B: limited actuation =====
PHASE_B="${OUT_BASE}/phase_B_actuation"
mkdir -p "${PHASE_B}"
export PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION=true
export PV_LOG_C3_HYBRID_SHADOW=true
export PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_SHADOW=false
export PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_ACTUATION=true
export PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0=true

APPLIES=0
for i in $(seq 1 "${MAX_MATCHES}"); do
  if [[ "${APPLIES}" -ge "${MAX_APPLIES}" ]]; then
    echo "STOP_MAX_APPLIES=${APPLIES}" >&2
    break
  fi
  MATCH_DIR="${PHASE_B}/match_block_${i}"
  mkdir -p "${MATCH_DIR}"
  export PV_ARCHIVE_DIR="${MATCH_DIR}"
  export PV_PORT_BASE="$((PORT_BASE + 40 + i * 20))"
  echo "----- PHASE B match ${i} port=${PV_PORT_BASE} applies_so_far=${APPLIES} -----" >&2
  bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${DUR}" 1 \
    >"${MATCH_DIR}/batch_runner.log" 2>&1 || true
  APPLIES="$(count_applies "${PHASE_B}")"
  echo "applies_total=${APPLIES}" >&2
done

# Restore flags in env (versioned JSON untouched / already false)
export PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0=false
export PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_ACTUATION=false
export PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_SHADOW=false
export PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION=false
export PV_LOG_C3_HYBRID_SHADOW=false

python3 "${ROOT}/script/analyze_k0_actuation_sanity.py" "${OUT_BASE}" "${PERSIST}"
echo "ACTUATION_SANITY_DONE out=${OUT_BASE}"
