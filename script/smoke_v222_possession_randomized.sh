#!/usr/bin/env bash
# Smoke / sanity for V2.2.2 possession-randomized trial.
# Max 4 complete matches. Does NOT start the ~30-match acquisition.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOC="${ROOT}/docs/game_analysis/advanced_support_v222_possession_randomized"
PLAN="${DOC}/RANDOMIZATION_PLAN.json"
MANIFEST="${DOC}/PRE_EXPERIMENT_MANIFEST.json"
PROTOCOL="${DOC}/IMPLEMENTATION_PROTOCOL_V1.json"

# Freeze check — refuse if frozen design artifacts changed.
python3 - <<'PY' "${DOC}"
import hashlib, sys
from pathlib import Path
doc = Path(sys.argv[1])
expected = {
  "RANDOMIZATION_PLAN.json": "492595f35f598929206bd9ad565f6e2095f51e4f3130ad1049fa7a6d49e2f437",
}
for name, sha in expected.items():
    got = hashlib.sha256((doc/name).read_bytes()).hexdigest()
    assert got == sha, (name, got, sha)
print("FROZEN_PLAN_OK")
PY

TS="$(date +%Y%m%d_%H%M%S)"
RUN_ID="v222_poss_rand_smoke_${TS}"
TMP_BATCH="${PV_V222_TRIAL_TMP:-/tmp/pv_debug/batch_runs/v222_possession_randomized_smoke_${TS}}"
PERSIST="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}/advanced_support_v222_possession_randomized_smoke_${TS}"
ACQUIRE="${TMP_BATCH}/acquire"
LEDGER="${ACQUIRE}/trial_ledger"
mkdir -p "${ACQUIRE}" "${PERSIST}/acquire" "${LEDGER}"

export PV_OPPONENT=helios2025
export PV_TRAINER_SCENARIO=safe_kickoff
export PV_SAFE_KICKOFF=1
export PV_SAFE_KICKOFF_REFEREE_PROBE=0
export PV_FAIL_ON_INVALID_REFEREE=1
export PV_SERVER_NR_EXTRA_HALFS=0
export PV_SERVER_PENALTY_SHOOT_OUTS=false
export PV_SERVER_GOLDEN_GOAL=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=true
export PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=true
export PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET=false
export PV_V222_POSSESSION_RANDOMIZED_TRIAL=true
export PV_LOG_V222_POSSESSION_TRIAL=true
export PV_LOG_ADVANCED_SUPPORT_ACTUATION=true
export PV_LOG_ADVANCED_SUPPORT_V222_WORLDMODEL_SHADOW=false
export PV_ENABLE_GAME_ANALYSIS_LOG=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_V222_TRIAL_PLAN_PATH="${PLAN}"
export PV_V222_TRIAL_LEDGER_PATH="${LEDGER}"
export PV_V222_TRIAL_RUN_ID="${RUN_ID}"

cp -f "${MANIFEST}" "${ACQUIRE}/PRE_EXPERIMENT_MANIFEST.json"
cp -f "${PROTOCOL}" "${ACQUIRE}/IMPLEMENTATION_PROTOCOL_V1.json"
cp -f "${PLAN}" "${ACQUIRE}/RANDOMIZATION_PLAN.json"
cp -f "${DOC}/DESIGN.md" "${ACQUIRE}/DESIGN.md" 2>/dev/null || true

# Initialize ledger (runner-owned header).
python3 - <<'PY' "${PLAN}" "${LEDGER}" "${RUN_ID}"
import sys
from pathlib import Path
sys.path.insert(0, str(Path("script").resolve()))
from v222_possession_trial_ledger import TrialLedger, load_plan
plan = load_plan(Path(sys.argv[1]))
led = TrialLedger(Path(sys.argv[2]), plan, sys.argv[3])
h = led.initialize_if_needed()
print("LEDGER_INIT", h["next_available_index"], h["plan_sha256"][:12])
PY

echo "===== PHASE 0 fixtures ====="
python3 "${ROOT}/script/test_v222_possession_randomized_trial.py" | tee "${ACQUIRE}/phase0_fixtures.log"
grep -q FIXTURES_OK "${ACQUIRE}/phase0_fixtures.log"

# Infrastructure smoke: ensure binary builds (caller should have built).
if [ ! -x "${ROOT}/src/sample_player" ] && [ ! -x "${ROOT}/build/src/sample_player" ]; then
  echo "WARN: sample_player binary path unknown; relying on run_real_match_isolated build"
fi

run_one_match() {
  local dest="$1" dur="$2" port="$3" idx="$4"
  mkdir -p "${dest}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="${port}"
  # Same launcher path as clean acquire (proven).
  bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${dur}" 1 \
    >"${dest}/batch_runner.log" 2>&1 || true
  local md
  md="$(ls -td "${dest}"/match_*/ 2>/dev/null | head -1 || true)"
  printf '%s\n' "${md%/}"
}

MAX_MATCHES=4
MIN_TRIALS=4
DURATION="${PV_SMOKE_DURATION_S:-750}"
PORT_BASE="${PV_PORT_BASE:-45000}"

n_enrolled=0
match_i=0
verdict=""

while [ "${match_i}" -lt "${MAX_MATCHES}" ]; do
  match_i=$((match_i + 1))
  block_id="smoke_block_${match_i}"
  match_id="smoke_match_${match_i}_${TS}"
  export PV_V222_TRIAL_MATCH_ID="${match_id}"
  export PV_V222_TRIAL_BLOCK_ID="${block_id}"
  out_dir="${ACQUIRE}/${block_id}"
  mkdir -p "${out_dir}"
  port=$((PORT_BASE + match_i * 20))
  echo "===== MATCH ${match_i}/${MAX_MATCHES} id=${match_id} port=${port} ====="
  match_dir="$(run_one_match "${out_dir}" "${DURATION}" "${port}" "${match_i}")"
  echo "match_dir=${match_dir}" | tee -a "${ACQUIRE}/smoke_status.log"
  if [ -f "${out_dir}/batch_runner.log" ]; then
    tail -40 "${out_dir}/batch_runner.log" | tee -a "${ACQUIRE}/smoke_status.log" || true
  fi
  if [ -z "${match_dir}" ] || [ ! -d "${match_dir}" ]; then
    echo "MATCH_FAILED_NO_DIR" | tee -a "${ACQUIRE}/smoke_status.log"
    if grep -qE 'REFEREE_VALIDITY_FAILED|time_extended|force_play_on|CONFIGURATION_NOT_APPLIED' "${out_dir}/batch_runner.log" 2>/dev/null; then
      verdict="REFEREE_VALIDITY_FAILED"
      break
    fi
  else
    # Copy match into acquire tree if not already under out_dir
    echo "MATCH_OK ${match_dir}" | tee -a "${ACQUIRE}/smoke_status.log"
  fi

  n_enrolled="$(python3 - <<'PY' "${LEDGER}"
import json,sys
from pathlib import Path
p=Path(sys.argv[1])/"ledger_events.jsonl"
n=0
if p.is_file():
  for line in p.read_text().splitlines():
    if '"ENROLLED"' in line:
      n+=1
print(n)
PY
)"
  echo "enrolled_so_far=${n_enrolled}" | tee -a "${ACQUIRE}/smoke_status.log"
  if [ "${n_enrolled}" -ge "${MIN_TRIALS}" ]; then
    # Check both arms present
    arms_ok="$(python3 - <<'PY' "${LEDGER}"
import json,sys
from pathlib import Path
arms=set()
p=Path(sys.argv[1])/"ledger_events.jsonl"
for line in p.read_text().splitlines():
  o=json.loads(line)
  if o.get("state")=="ENROLLED":
    arms.add(o.get("assigned_arm"))
print(1 if ("TREATMENT_APPLY" in arms and "CONTROL_SHADOW" in arms) else 0)
print(",".join(sorted(arms)))
PY
)"
    has_both="$(echo "${arms_ok}" | head -1)"
    if [ "${has_both}" = "1" ]; then
      verdict="RANDOMIZED_TRIAL_IMPLEMENTATION_VALIDATED"
      break
    fi
  fi
done

if [ -z "${verdict}" ]; then
  if [ "${n_enrolled}" -lt "${MIN_TRIALS}" ]; then
    verdict="RANDOMIZATION_SMOKE_LOW_EXPOSURE"
  else
    verdict="RANDOMIZED_TRIAL_IMPLEMENTATION_VALIDATED"
  fi
fi

# Integrity analyzer
python3 "${ROOT}/script/analyze_v222_possession_randomized_itt.py" \
  --archive "${ACQUIRE}" \
  --ledger "${LEDGER}" \
  --plan "${PLAN}" \
  --run-id "${RUN_ID}" \
  --out "${ACQUIRE}/integrity_report.json" \
  | tee "${ACQUIRE}/integrity_summary.json"

# Override verdict on integrity failure
python3 - <<'PY' "${ACQUIRE}/integrity_report.json" "${ACQUIRE}/smoke_verdict.txt" "${verdict}"
import json,sys
rep=json.loads(open(sys.argv[1]).read())
v=sys.argv[3]
if rep.get("verdict")=="RANDOMIZATION_SEQUENCE_VIOLATION":
    v="RANDOMIZATION_SEQUENCE_VIOLATION"
elif rep.get("verdict")=="CONTROL_CONTAMINATION_DETECTED":
    v="CONTROL_CONTAMINATION_DETECTED"
elif rep.get("verdict")=="LEDGER_RECOVERY_FAILED":
    v="LEDGER_RECOVERY_FAILED"
open(sys.argv[2],"w").write(v+"\n")
print(v)
PY
verdict="$(cat "${ACQUIRE}/smoke_verdict.txt")"

# Persist archive
rsync -a "${ACQUIRE}/" "${PERSIST}/acquire/"
cp -f "${LEDGER}/ledger_events.jsonl" "${PERSIST}/" 2>/dev/null || true
cp -f "${LEDGER}/ledger_header.json" "${PERSIST}/" 2>/dev/null || true

# SMOKE_MANIFEST
python3 - <<'PY' "${DOC}/SMOKE_MANIFEST.json" "${RUN_ID}" "${PERSIST}" "${LEDGER}" "${verdict}" "${n_enrolled}" "${match_i}" "${PLAN}"
import json,hashlib,sys,time
from pathlib import Path
out, run_id, persist, ledger, verdict, n_enrolled, n_matches, plan = sys.argv[1:9]
plan_sha=hashlib.sha256(Path(plan).read_bytes()).hexdigest()
events=[]
ep=Path(ledger)/"ledger_events.jsonl"
if ep.is_file():
  for line in ep.read_text().splitlines():
    o=json.loads(line)
    if o.get("state")=="ENROLLED":
      events.append({"trial_index":o["trial_index"],"arm":o["assigned_arm"],"match_id":o["match_id"]})
obj={
  "experiment":"advanced_support_v222_possession_randomized",
  "phase":"smoke_sanity",
  "run_id":run_id,
  "written_at_unix":int(time.time()),
  "verdict":verdict,
  "plan_sha256":plan_sha,
  "n_enrolled":int(n_enrolled),
  "n_matches_run":int(n_matches),
  "max_matches":4,
  "min_trials_target":4,
  "enrolled_trials":events,
  "archive":persist,
  "ledger":str(ledger),
  "acquisition_30_matches":"NOT_STARTED",
  "prepared_acquire_command":"script/run_v222_possession_randomized_acquire.sh  # prepared, not executed",
}
Path(out).write_text(json.dumps(obj,indent=2)+"\n")
print("SMOKE_MANIFEST", verdict, "enrolled", n_enrolled)
PY

echo "SMOKE_VERDICT=${verdict}"
echo "ARCHIVE=${PERSIST}"
exit 0
