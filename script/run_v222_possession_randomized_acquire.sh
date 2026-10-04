#!/usr/bin/env bash
# Main prospective acquisition for V2.2.2 possession-randomized trial.
# Stopping rule (manifest): both arms >=30 observable primaries AND
# >=10 matches with both arms, OR max_matches=60, OR referee abort.
# Smoke trials do NOT count.
#
# Modes:
#   (default)           fresh acquire — new run_id, empty ledger, match_i from 1
#   --resume            continue existing acquire fail-closed (same run_id/ledger)
#   --resume-dry-run    validate resume only; zero mutations; no server/teams
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOC="${ROOT}/docs/game_analysis/advanced_support_v222_possession_randomized"
PLAN="${DOC}/RANDOMIZATION_PLAN.json"
MANIFEST="${DOC}/PRE_EXPERIMENT_MANIFEST.json"
PROTOCOL="${DOC}/IMPLEMENTATION_PROTOCOL_V1.json"
RESUME_PY="${ROOT}/script/v222_possession_randomized_resume.py"

MODE="fresh"
if [[ "${1:-}" == "--resume" ]]; then
  MODE="resume"
  shift || true
elif [[ "${1:-}" == "--resume-dry-run" ]]; then
  MODE="resume-dry-run"
  shift || true
elif [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "Usage: $0 [--resume|--resume-dry-run]"
  exit 0
fi

cd "${ROOT}"

common_frozen_hash_preflight() {
  echo "===== PREFLIGHT: frozen hashes ====="
  python3 - <<'PY' "${DOC}" "${MANIFEST}"
import hashlib, json, sys
from pathlib import Path
doc, man_path = Path(sys.argv[1]), Path(sys.argv[2])
m = json.loads(man_path.read_text())
checks = {
    "RANDOMIZATION_PLAN.json": m["randomization"]["plan_sha256"],
    "OFFLINE_FEASIBILITY.json": m["hashes"]["feasibility_sha256"],
}
for name, exp in checks.items():
    got = hashlib.sha256((doc / name).read_bytes()).hexdigest()
    assert got == exp, (name, got, exp)
    print("OK", name)
v222 = Path("docs/game_analysis/advanced_support_v222_region_pocket/v222_frozen_params.json")
got = hashlib.sha256(v222.read_bytes()).hexdigest()
assert got == m["hashes"]["v222_frozen_params_sha256"], got
print("OK v222_frozen_params")
p9 = Path("docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json")
got = hashlib.sha256(p9.read_bytes()).hexdigest()
assert got == m["hashes"]["p9_analysis_manifest_sha256"], got
print("OK p9_analysis_manifest")
assert m["randomization"]["seed"] == 20260928
assert m["washout_cycles"] == 15
print("HASHES_OK")
print("STOPPING_RULE:", m["analysis"]["stopping_rule"])
print("MAX_MATCHES:", m["analysis"]["max_matches"], "MAX_WALL_H:", m["analysis"]["max_wall_hours"])
print("MIN_OBS_PER_ARM:", m["analysis"]["min_episodes_per_arm"], "MIN_BOTH_MATCHES:", m["analysis"]["min_matches_with_both_arms"])
PY
}

common_flags_preflight() {
  echo "===== PREFLIGHT: versioned flags false ====="
  python3 - <<'PY'
import json
from pathlib import Path
d=json.loads(Path("src/data/settings/pimentao_verde.json").read_text())
om,ga=d["OffensiveMove"],d["GameAnalysis"]
assert om.get("UseAdvancedOffensiveSupportV222RegionPocket") is False
assert om.get("UseV222PossessionRandomizedTrial") is False
assert ga.get("LogV222PossessionTrial") is False
assert ga.get("LogAdvancedSupportV222WorldModelShadow") is False
print("FLAGS_DEFAULT_FALSE_OK")
PY
}

export_runtime_env() {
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
}

run_one_match() {
  local dest="$1" dur="$2" port="$3"
  mkdir -p "${dest}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="${port}"
  bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${dur}" 1 \
    >"${dest}/batch_runner.log" 2>&1 || true
  local md
  md="$(ls -td "${dest}"/match_*/ 2>/dev/null | head -1 || true)"
  printf '%s\n' "${md%/}"
}

persist_sync_incremental() {
  # Operational: incremental append-only sync. NEVER use --delete.
  # Preserves historical bytes; only copies new/updated files.
  rsync -a "${ACQUIRE}/" "${PERSIST}/acquire/"
}

# ---------------------------------------------------------------------------
# RESUME DRY-RUN
# ---------------------------------------------------------------------------
if [[ "${MODE}" == "resume-dry-run" ]]; then
  common_frozen_hash_preflight
  echo "===== PREFLIGHT: resume fixtures ====="
  python3 "${ROOT}/script/test_v222_possession_randomized_resume.py" | tee /tmp/pv_v222_resume_fixtures.log
  grep -q FIXTURES_OK /tmp/pv_v222_resume_fixtures.log
  common_flags_preflight
  echo "===== RESUME DRY-RUN (no server, no ledger write, no block_16) ====="
  export PV_V222_RESUME="${PV_V222_RESUME:-1}"
  python3 "${RESUME_PY}" dry-run-report
  exit 0
fi

# ---------------------------------------------------------------------------
# RESUME (live)
# ---------------------------------------------------------------------------
if [[ "${MODE}" == "resume" ]]; then
  common_frozen_hash_preflight
  echo "===== PREFLIGHT: resume fixtures ====="
  python3 "${ROOT}/script/test_v222_possession_randomized_resume.py" | tee /tmp/pv_v222_resume_fixtures.log
  grep -q FIXTURES_OK /tmp/pv_v222_resume_fixtures.log
  common_flags_preflight

  export PV_V222_RESUME="${PV_V222_RESUME:-1}"
  : "${PV_V222_RESUME_RUN_ID:?}"
  : "${PV_V222_TRIAL_TMP:?}"
  : "${PV_DEBUG_ARCHIVE_ROOT:?}"
  : "${PV_V222_RESUME_NEXT_MATCH_INDEX:?}"
  : "${PV_V222_RESUME_MATCHES_ALREADY_ATTEMPTED:?}"
  export PV_PORT_BASE="${PV_PORT_BASE:-45300}"

  echo "===== RESUME PREFLIGHT (fail-closed) ====="
  python3 "${RESUME_PY}" preflight

  RUN_ID="${PV_V222_RESUME_RUN_ID}"
  TMP_BATCH="${PV_V222_TRIAL_TMP}"
  # Persist path must match recovery: .../advanced_support_v222_possession_randomized_acquire_<TS>
  TS="${RUN_ID#v222_poss_rand_acquire_}"
  PERSIST="${PV_DEBUG_ARCHIVE_ROOT}/advanced_support_v222_possession_randomized_acquire_${TS}"
  ACQUIRE="${TMP_BATCH}/acquire"
  LEDGER="${ACQUIRE}/trial_ledger"
  CHECKPOINTS="${ACQUIRE}/checkpoints"

  case "${PERSIST}" in
    *smoke*) echo "ERROR: persist path looks like smoke" >&2; exit 9 ;;
  esac
  case "${RUN_ID}" in
    *smoke*) echo "ERROR: run_id looks like smoke" >&2; exit 9 ;;
  esac

  export_runtime_env

  DURATION="$(python3 -c 'import json;print(json.load(open("docs/game_analysis/advanced_support_v222_possession_randomized/PRE_EXPERIMENT_MANIFEST.json"))["budget"]["duration_s_per_match"])')"
  MAX_MATCHES="$(python3 -c 'import json;print(json.load(open("docs/game_analysis/advanced_support_v222_possession_randomized/PRE_EXPERIMENT_MANIFEST.json"))["analysis"]["max_matches"])')"
  MAX_WALL_H="$(python3 -c 'import json;print(json.load(open("docs/game_analysis/advanced_support_v222_possession_randomized/PRE_EXPERIMENT_MANIFEST.json"))["analysis"]["max_wall_hours"])')"
  PORT_BASE="${PV_PORT_BASE}"
  # Preserve original wall-clock start from launch record (same experiment).
  START_UNIX="$(python3 -c 'import json;print(json.load(open("'"${ACQUIRE}/ACQUIRE_LAUNCH.json"'"))["started_unix"])')"
  MATCHES_ALREADY="${PV_V222_RESUME_MATCHES_ALREADY_ATTEMPTED}"
  NEXT_MATCH="${PV_V222_RESUME_NEXT_MATCH_INDEX}"

  if [[ "${NEXT_MATCH}" -eq 15 ]]; then
    echo "ERROR: refuse acquire_block_15 destination" >&2
    exit 9
  fi
  if [[ "${NEXT_MATCH}" -ne $((MATCHES_ALREADY + 1)) ]]; then
    echo "ERROR: next_match (${NEXT_MATCH}) != matches_already+1 (${MATCHES_ALREADY})" >&2
    exit 9
  fi
  if [[ -d "${ACQUIRE}/acquire_block_${NEXT_MATCH}" ]]; then
    echo "ERROR: acquire_block_${NEXT_MATCH} already exists" >&2
    exit 9
  fi
  # Ledger must remain appendable (prior finalize chmod a-w caused enroll_fsync_failed).
  if [[ ! -w "${LEDGER}/ledger_events.jsonl" || ! -w "${LEDGER}/ledger_header.json" ]]; then
    echo "ERROR: ledger not writable — refuse resume (would fail-closed on enroll)" >&2
    ls -la "${LEDGER}" >&2 || true
    exit 9
  fi

  # Annotate launch (append-only resume marker; do not rewrite identity fields)
  python3 - <<'PY' "${ACQUIRE}/ACQUIRE_LAUNCH.json" "${MATCHES_ALREADY}" "${NEXT_MATCH}"
import json, sys, time
from pathlib import Path
p = Path(sys.argv[1])
obj = json.loads(p.read_text())
obj["resume"] = {
  "resumed_unix": int(time.time()),
  "matches_already_attempted": int(sys.argv[2]),
  "next_match_index": int(sys.argv[3]),
  "mode": "fail_closed_resume",
}
# atomic-ish write of launch annotation only
tmp = p.with_suffix(".json.resume_tmp")
tmp.write_text(json.dumps(obj, indent=2) + "\n")
tmp.replace(p)
print("RESUME_LAUNCH_ANNOTATED")
PY

  echo "===== RESUME CONFIG ====="
  echo "RUN_ID=${RUN_ID}"
  echo "TMP_BATCH=${TMP_BATCH}"
  echo "PERSIST=${PERSIST}"
  echo "LEDGER=${LEDGER}"
  echo "MATCHES_ALREADY=${MATCHES_ALREADY} NEXT_MATCH=${NEXT_MATCH} MAX_MATCHES=${MAX_MATCHES}"
  echo "START_UNIX=${START_UNIX} (original)"

  match_i="${MATCHES_ALREADY}"
  final_reason=""
  hard_fail=""

  while true; do
    now="$(date +%s)"
    elapsed_h="$(python3 -c "print( (${now}-${START_UNIX})/3600.0 )")"
    if python3 -c "import sys; sys.exit(0 if float('${elapsed_h}') >= float('${MAX_WALL_H}') else 1)"; then
      final_reason="max_wall_hours"
      echo "STOP: max_wall_hours ${elapsed_h} >= ${MAX_WALL_H}"
      break
    fi
    if [ "${match_i}" -ge "${MAX_MATCHES}" ]; then
      final_reason="max_matches"
      break
    fi

    next_i=$((match_i + 1))
    if [ "${next_i}" -gt "${MAX_MATCHES}" ]; then
      final_reason="max_matches"
      echo "STOP: refuse match ${next_i} > ${MAX_MATCHES}"
      break
    fi
    if [ "${next_i}" -eq 15 ]; then
      echo "ERROR: refuse writing acquire_block_15" >&2
      hard_fail="ARCHIVE_CONTINUITY_FAILED"
      final_reason="hard_fail"
      break
    fi

    # Disk capacity guard BEFORE creating any directory / consuming trial
    rem=$((MAX_MATCHES - match_i))
    echo "===== DISK GUARD before match ${next_i} remaining_slots=${rem} ====="
    if ! python3 "${RESUME_PY}" disk-guard "${rem}"; then
      hard_fail="DISK_CAPACITY_GUARD"
      final_reason="DISK_CAPACITY_GUARD"
      echo "STOP: DISK_CAPACITY_GUARD (no trial consumed, no partial dir)"
      break
    fi

    match_i="${next_i}"
    block_id="acquire_block_${match_i}"
    match_id="acquire_match_${match_i}_${TS}"
    export PV_V222_TRIAL_MATCH_ID="${match_id}"
    export PV_V222_TRIAL_BLOCK_ID="${block_id}"
    out_dir="${ACQUIRE}/${block_id}"
    if [ -e "${out_dir}" ]; then
      echo "ERROR: refuse overwrite existing ${out_dir}" >&2
      hard_fail="ARCHIVE_CONTINUITY_FAILED"
      final_reason="hard_fail"
      break
    fi
    mkdir -p "${out_dir}"
    port=$((PORT_BASE + match_i * 20))

    echo ""
    echo "===== MATCH ${match_i}/${MAX_MATCHES} id=${match_id} port=${port} ====="
    echo "rcssmonitor: localhost:${port}"
    echo "EXACT_MATCH_CMD: PV_ARCHIVE_DIR=${out_dir} PV_PORT_BASE=${port} bash ${ROOT}/script/run_real_match_batch_parallel.sh 1 ${DURATION} 1"

    match_dir="$(run_one_match "${out_dir}" "${DURATION}" "${port}")"
    echo "match_dir=${match_dir}" | tee -a "${ACQUIRE}/acquire_status.log"

    if [ -z "${match_dir}" ] || [ ! -d "${match_dir}" ]; then
      echo "MATCH_FAILED_NO_DIR" | tee -a "${ACQUIRE}/acquire_status.log"
      hard_fail="REFEREE_VALIDITY_FAILED"
      final_reason="match_failed"
      # Invalid match still counts toward absolute budget (match_i already advanced).
      persist_sync_incremental || true
      break
    fi

    echo "${match_id}" > "${CHECKPOINTS}/current_match_id.txt"

    set +e
    python3 "${ROOT}/script/checkpoint_v222_possession_randomized.py" \
      --acquire-root "${ACQUIRE}" \
      --ledger "${LEDGER}" \
      --plan "${PLAN}" \
      --manifest "${MANIFEST}" \
      --run-id "${RUN_ID}" \
      --match-index "${match_i}" \
      --match-dir "${match_dir}" \
      --port "${port}" \
      --out-dir "${CHECKPOINTS}" \
      --match-id "${match_id}" \
      | tee "${CHECKPOINTS}/checkpoint_match_${match_i}_summary.json"
    ck_rc=${PIPESTATUS[0]}
    set -e

    persist_sync_incremental >/dev/null 2>&1 || true

    python3 - <<'PY' "${CHECKPOINTS}/latest_checkpoint.json" "${ACQUIRE}/acquire_status.log" "${match_i}" "${MAX_MATCHES}" "${port}"
import json,sys
from pathlib import Path
ck=json.loads(Path(sys.argv[1]).read_text())
log=Path(sys.argv[2])
mi,mx,port=sys.argv[3],sys.argv[4],sys.argv[5]
lines=[
  f"match={mi}/{mx} port={port}",
  f"score={ck.get('referee',{}).get('score')}",
  f"lifecycle_valid={ck.get('referee',{}).get('valid_complete_match')}",
  f"new_trials={ck.get('new_trials_this_match')}",
  f"cum_enrolled={ck.get('n_enrolled_total')} T={ck.get('n_treatment_enrolled')} C={ck.get('n_control_enrolled')}",
  f"obs_primary T={ck.get('n_treatment_observable_primary')} C={ck.get('n_control_observable_primary')}",
  f"primary_success T={ck.get('primary_success_t')} C={ck.get('primary_success_c')} RD={ck.get('primary_rd')}",
  f"both_arm_matches={ck.get('matches_with_both_arms')}",
  f"seq_ok={ck.get('sequence_parity_100')} violations={len(ck.get('violations') or [])}",
  f"stop_met={ck.get('stop_met')} reason={ck.get('stop_reason')} hard_fail={ck.get('hard_fail')}",
  f"checkpoint={sys.argv[1]}",
]
print("\n".join(lines))
log.write_text(log.read_text()+ "\n" + "\n".join(lines) + "\n")
PY

    if [ "${ck_rc}" -eq 2 ]; then
      hard_fail="$(python3 -c 'import json;print(json.load(open("'"${CHECKPOINTS}/latest_checkpoint.json"'")).get("hard_fail") or "RANDOMIZATION_INTEGRITY_FAILED")')"
      final_reason="hard_fail"
      echo "HARD_STOP ${hard_fail}"
      break
    fi

    stop_met="$(python3 -c 'import json;print(json.load(open("'"${CHECKPOINTS}/latest_checkpoint.json"'")).get("stop_met"))')"
    if [ "${stop_met}" = "True" ]; then
      final_reason="$(python3 -c 'import json;print(json.load(open("'"${CHECKPOINTS}/latest_checkpoint.json"'")).get("stop_reason") or "targets_met")')"
      echo "STOPPING_RULE_MET ${final_reason}"
      break
    fi
  done

  echo "===== FINAL ITT ANALYSIS ====="
  python3 "${ROOT}/script/finalize_v222_possession_randomized_acquire.py" \
    --acquire-root "${ACQUIRE}" \
    --ledger "${LEDGER}" \
    --plan "${PLAN}" \
    --manifest "${MANIFEST}" \
    --run-id "${RUN_ID}" \
    --persist "${PERSIST}" \
    --checkpoints "${CHECKPOINTS}" \
    --final-reason "${final_reason}" \
    --hard-fail "${hard_fail}" \
    --matches-run "${match_i}" \
    --doc-dir "${DOC}" \
    | tee "${ACQUIRE}/finalize_summary.json"

  persist_sync_incremental
  chmod a-w "${LEDGER}/ledger_events.jsonl" "${LEDGER}/ledger_header.json" 2>/dev/null || true
  cp -a "${LEDGER}" "${PERSIST}/trial_ledger_readonly" 2>/dev/null || true

  echo "ACQUIRE_COMPLETE reason=${final_reason} hard_fail=${hard_fail}"
  echo "ARCHIVE=${PERSIST}"
  echo "RUN_ID=${RUN_ID}"
  echo "MATCHES_RUN=${match_i}"
  exit 0
fi

# ---------------------------------------------------------------------------
# FRESH ACQUIRE (original path)
# ---------------------------------------------------------------------------
common_frozen_hash_preflight

echo "===== PREFLIGHT: fixtures ====="
python3 "${ROOT}/script/test_v222_possession_randomized_trial.py" | tee /tmp/pv_v222_acquire_fixtures.log
grep -q FIXTURES_OK /tmp/pv_v222_acquire_fixtures.log

common_flags_preflight

echo "===== PREFLIGHT: residual processes ====="
# Refuse if prior smoke/acquire still holding trial ports in 46000-47000
if ps -eo cmd | grep -E 'server::port=46[0-9]{3}|v222_poss_rand_acquire_' | grep -v grep >/dev/null; then
  echo "ERROR: residual acquire/server processes detected" >&2
  ps -eo pid,cmd | grep -E 'server::port=46|v222_poss_rand_acquire' | grep -v grep || true
  exit 9
fi
echo "PORTS_CLEAR_OK"

TS="$(date +%Y%m%d_%H%M%S)"
RUN_ID="v222_poss_rand_acquire_${TS}"
TMP_BATCH="${PV_V222_TRIAL_TMP:-/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_${TS}}"
PERSIST="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}/advanced_support_v222_possession_randomized_acquire_${TS}"
ACQUIRE="${TMP_BATCH}/acquire"
LEDGER="${ACQUIRE}/trial_ledger"
CHECKPOINTS="${ACQUIRE}/checkpoints"
mkdir -p "${ACQUIRE}" "${PERSIST}/acquire" "${LEDGER}" "${CHECKPOINTS}"

case "${PERSIST}" in
  *smoke*) echo "ERROR: persist path looks like smoke" >&2; exit 9 ;;
esac
case "${RUN_ID}" in
  *smoke*) echo "ERROR: run_id looks like smoke" >&2; exit 9 ;;
esac

export_runtime_env

cp -f "${MANIFEST}" "${ACQUIRE}/PRE_EXPERIMENT_MANIFEST.json"
cp -f "${PROTOCOL}" "${ACQUIRE}/IMPLEMENTATION_PROTOCOL_V1.json"
cp -f "${PLAN}" "${ACQUIRE}/RANDOMIZATION_PLAN.json"
cp -f "${DOC}/DESIGN.md" "${ACQUIRE}/DESIGN.md" 2>/dev/null || true
cp -f "${DOC}/SMOKE_MANIFEST.json" "${ACQUIRE}/SMOKE_MANIFEST_REFERENCE_ONLY.json" 2>/dev/null || true

echo "===== LEDGER INIT (exclusive, empty, index=0) ====="
python3 - <<'PY' "${PLAN}" "${LEDGER}" "${RUN_ID}"
import json, sys, os, fcntl, time
from pathlib import Path
sys.path.insert(0, "script")
from v222_possession_trial_ledger import TrialLedger, load_plan
plan = load_plan(Path(sys.argv[1]))
led = TrialLedger(Path(sys.argv[2]), plan, sys.argv[3])
# must not exist yet with events
assert not led.events_path.exists() or led.events_path.read_text().strip() == ""
h = led.initialize_if_needed()
assert h["next_available_index"] == 0
assert h["run_id"] == sys.argv[3]
assert "smoke" not in h["run_id"]
assert h["plan_sha256"] == plan.plan_sha256
assert led.enrolled_events() == []
# flock functional
fd = os.open(str(led.lock_path), os.O_RDWR | os.O_CREAT, 0o644)
fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
fcntl.flock(fd, fcntl.LOCK_UN)
os.close(fd)
# recovery: empty -> 0
assert led.recover_next_index() == 0
print("LEDGER_PROOF_OK", json.dumps({
  "run_id": h["run_id"],
  "next_available_index": h["next_available_index"],
  "plan_sha256": h["plan_sha256"],
  "n_enrolled": 0,
  "smoke_trials_present": False,
}))
PY

DURATION="$(python3 -c 'import json;print(json.load(open("docs/game_analysis/advanced_support_v222_possession_randomized/PRE_EXPERIMENT_MANIFEST.json"))["budget"]["duration_s_per_match"])')"
MAX_MATCHES="$(python3 -c 'import json;print(json.load(open("docs/game_analysis/advanced_support_v222_possession_randomized/PRE_EXPERIMENT_MANIFEST.json"))["analysis"]["max_matches"])')"
MAX_WALL_H="$(python3 -c 'import json;print(json.load(open("docs/game_analysis/advanced_support_v222_possession_randomized/PRE_EXPERIMENT_MANIFEST.json"))["analysis"]["max_wall_hours"])')"
PORT_BASE="${PV_PORT_BASE:-46000}"
START_UNIX="$(date +%s)"

cat > "${ACQUIRE}/ACQUIRE_LAUNCH.json" <<EOF
{
  "run_id": "${RUN_ID}",
  "tmp_batch": "${TMP_BATCH}",
  "persist": "${PERSIST}",
  "ledger": "${LEDGER}",
  "plan": "${PLAN}",
  "manifest": "${MANIFEST}",
  "duration_s": ${DURATION},
  "max_matches": ${MAX_MATCHES},
  "max_wall_hours": ${MAX_WALL_H},
  "port_base": ${PORT_BASE},
  "smoke_excluded": true,
  "trial_index_starts_at": 0,
  "started_unix": ${START_UNIX}
}
EOF

echo "===== ACQUIRE CONFIG ====="
cat "${ACQUIRE}/ACQUIRE_LAUNCH.json"
echo "PERSIST=${PERSIST}"
echo "LEDGER=${LEDGER}"
echo "RUN_ID=${RUN_ID}"

match_i=0
final_reason=""
hard_fail=""

while true; do
  now="$(date +%s)"
  elapsed_h="$(python3 -c "print( (${now}-${START_UNIX})/3600.0 )")"
  if python3 -c "import sys; sys.exit(0 if float('${elapsed_h}') >= float('${MAX_WALL_H}') else 1)"; then
    final_reason="max_wall_hours"
    echo "STOP: max_wall_hours ${elapsed_h} >= ${MAX_WALL_H}"
    break
  fi
  if [ "${match_i}" -ge "${MAX_MATCHES}" ]; then
    final_reason="max_matches"
    break
  fi

  match_i=$((match_i + 1))
  block_id="acquire_block_${match_i}"
  match_id="acquire_match_${match_i}_${TS}"
  export PV_V222_TRIAL_MATCH_ID="${match_id}"
  export PV_V222_TRIAL_BLOCK_ID="${block_id}"
  out_dir="${ACQUIRE}/${block_id}"
  mkdir -p "${out_dir}"
  port=$((PORT_BASE + match_i * 20))

  echo ""
  echo "===== MATCH ${match_i}/${MAX_MATCHES} id=${match_id} port=${port} ====="
  echo "rcssmonitor: localhost:${port}"
  echo "EXACT_MATCH_CMD: PV_ARCHIVE_DIR=${out_dir} PV_PORT_BASE=${port} bash ${ROOT}/script/run_real_match_batch_parallel.sh 1 ${DURATION} 1"

  match_dir="$(run_one_match "${out_dir}" "${DURATION}" "${port}")"
  echo "match_dir=${match_dir}" | tee -a "${ACQUIRE}/acquire_status.log"

  if [ -z "${match_dir}" ] || [ ! -d "${match_dir}" ]; then
    echo "MATCH_FAILED_NO_DIR" | tee -a "${ACQUIRE}/acquire_status.log"
    hard_fail="REFEREE_VALIDITY_FAILED"
    final_reason="match_failed"
    break
  fi

  echo "${match_id}" > "${CHECKPOINTS}/current_match_id.txt"

  set +e
  python3 "${ROOT}/script/checkpoint_v222_possession_randomized.py" \
    --acquire-root "${ACQUIRE}" \
    --ledger "${LEDGER}" \
    --plan "${PLAN}" \
    --manifest "${MANIFEST}" \
    --run-id "${RUN_ID}" \
    --match-index "${match_i}" \
    --match-dir "${match_dir}" \
    --port "${port}" \
    --out-dir "${CHECKPOINTS}" \
    --match-id "${match_id}" \
    | tee "${CHECKPOINTS}/checkpoint_match_${match_i}_summary.json"
  ck_rc=${PIPESTATUS[0]}
  set -e

  persist_sync_incremental >/dev/null 2>&1 || true

  python3 - <<'PY' "${CHECKPOINTS}/latest_checkpoint.json" "${ACQUIRE}/acquire_status.log" "${match_i}" "${MAX_MATCHES}" "${port}"
import json,sys
from pathlib import Path
ck=json.loads(Path(sys.argv[1]).read_text())
log=Path(sys.argv[2])
mi,mx,port=sys.argv[3],sys.argv[4],sys.argv[5]
lines=[
  f"match={mi}/{mx} port={port}",
  f"score={ck.get('referee',{}).get('score')}",
  f"lifecycle_valid={ck.get('referee',{}).get('valid_complete_match')}",
  f"new_trials={ck.get('new_trials_this_match')}",
  f"cum_enrolled={ck.get('n_enrolled_total')} T={ck.get('n_treatment_enrolled')} C={ck.get('n_control_enrolled')}",
  f"obs_primary T={ck.get('n_treatment_observable_primary')} C={ck.get('n_control_observable_primary')}",
  f"primary_success T={ck.get('primary_success_t')} C={ck.get('primary_success_c')} RD={ck.get('primary_rd')}",
  f"both_arm_matches={ck.get('matches_with_both_arms')}",
  f"seq_ok={ck.get('sequence_parity_100')} violations={len(ck.get('violations') or [])}",
  f"stop_met={ck.get('stop_met')} reason={ck.get('stop_reason')} hard_fail={ck.get('hard_fail')}",
  f"checkpoint={sys.argv[1]}",
]
print("\n".join(lines))
log.write_text(log.read_text()+ "\n" + "\n".join(lines) + "\n")
PY

  if [ "${ck_rc}" -eq 2 ]; then
    hard_fail="$(python3 -c 'import json;print(json.load(open("'"${CHECKPOINTS}/latest_checkpoint.json"'")).get("hard_fail") or "RANDOMIZATION_INTEGRITY_FAILED")')"
    final_reason="hard_fail"
    echo "HARD_STOP ${hard_fail}"
    break
  fi

  stop_met="$(python3 -c 'import json;print(json.load(open("'"${CHECKPOINTS}/latest_checkpoint.json"'")).get("stop_met"))')"
  if [ "${stop_met}" = "True" ]; then
    final_reason="$(python3 -c 'import json;print(json.load(open("'"${CHECKPOINTS}/latest_checkpoint.json"'")).get("stop_reason") or "targets_met")')"
    echo "STOPPING_RULE_MET ${final_reason}"
    break
  fi
done

echo "===== FINAL ITT ANALYSIS ====="
python3 "${ROOT}/script/finalize_v222_possession_randomized_acquire.py" \
  --acquire-root "${ACQUIRE}" \
  --ledger "${LEDGER}" \
  --plan "${PLAN}" \
  --manifest "${MANIFEST}" \
  --run-id "${RUN_ID}" \
  --persist "${PERSIST}" \
  --checkpoints "${CHECKPOINTS}" \
  --final-reason "${final_reason}" \
  --hard-fail "${hard_fail}" \
  --matches-run "${match_i}" \
  --doc-dir "${DOC}" \
  | tee "${ACQUIRE}/finalize_summary.json"

persist_sync_incremental
chmod a-w "${LEDGER}/ledger_events.jsonl" "${LEDGER}/ledger_header.json" 2>/dev/null || true
cp -a "${LEDGER}" "${PERSIST}/trial_ledger_readonly" 2>/dev/null || true

echo "ACQUIRE_COMPLETE reason=${final_reason} hard_fail=${hard_fail}"
echo "ARCHIVE=${PERSIST}"
echo "RUN_ID=${RUN_ID}"
echo "MATCHES_RUN=${match_i}"
