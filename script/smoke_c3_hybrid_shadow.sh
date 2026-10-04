#!/usr/bin/env bash
# C3 hybrid shadow prospective smoke — no apply, no RCT, no randomization.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOC="${ROOT}/docs/game_analysis/coordinated_offensive_support_v1"
MAN="${DOC}/C3_SHADOW_IMPLEMENTATION_MANIFEST.json"
TS="$(date +%Y%m%d_%H%M%S)"
OUT_BASE="${PV_C3_SMOKE_OUT:-/tmp/pv_debug/batch_runs/c3_hybrid_shadow_smoke_${TS}}"
PERSIST="${HOME}/Desktop/pv_debug_archives/c3_hybrid_shadow_smoke_${TS}"
DUR="$(python3 -c 'import json; print(json.load(open("'"${MAN}"'"))["smoke"]["match_duration_s"])')"
NMAX="$(python3 -c 'import json; print(json.load(open("'"${MAN}"'"))["smoke"]["n_matches_max"])')"
PORT_BASE="${PV_PORT_BASE:-44000}"

mkdir -p "${OUT_BASE}" "${PERSIST}"
echo "===== C3 shadow smoke dur=${DUR}s matches<=${NMAX} out=${OUT_BASE} ====="
echo "Monitor: rcssmonitor -c --server-host=localhost --server-port=${PORT_BASE}"

python3 "${ROOT}/script/test_c3_parity_repair_fixtures.py" | tee "${OUT_BASE}/fixtures.log"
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
export PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION=true
export PV_LOG_C3_HYBRID_SHADOW=true
export PV_ENABLE_GAME_ANALYSIS_LOG=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false
export PV_DEBUG_ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}"

for i in $(seq 1 "${NMAX}"); do
  dest="${OUT_BASE}/match_slot_${i}"
  rm -rf "${dest}"
  mkdir -p "${dest}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="$((PORT_BASE + (i - 1) * 40))"
  echo "----- match ${i} port=${PV_PORT_BASE} -----" >&2
  bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${DUR}" 1 \
    >"${dest}/batch_runner.log" 2>&1 || true

  # Early-stop if cumulative exposure bars met
  set +e
  python3 - <<PY
import json
from pathlib import Path
man=json.load(open("${MAN}"))
sm=man["smoke"]
mds=sorted(p for p in Path("${OUT_BASE}").glob("match_slot_*/match_*") if p.is_dir())
n_el=n_out=n_ns=0; runners=set(); fbs=set()
for md in mds:
  p=md/"support_analysis.jsonl"
  if not p.is_file(): continue
  for line in p.open(encoding="utf-8", errors="replace"):
    line=line.strip()
    if not line: continue
    try: o=json.loads(line)
    except Exception: continue
    if o.get("type")!="c3_hybrid_shadow" or o.get("decision")=="NOT_ELIGIBLE": continue
    n_el+=1
    if o.get("decision")=="OUTLET_AVAILABLE":
      n_out+=1
      u=(o.get("selected") or {}).get("runner_unum")
      if u: runners.add(int(u))
    else:
      n_ns+=1
      fb=(o.get("no_support") or {}).get("carrier_fallback_class")
      if fb: fbs.add(fb)
ok=(n_el>=max(20, sm["min_eligible_evaluations"]) and n_out>=sm["min_OUTLET_AVAILABLE"]
    and n_ns>=sm["min_NO_SUPPORT_REGION"] and len(runners)>=2 and len(fbs)>=sm["min_fallback_classes"])
print(f"CUMULATIVE el={n_el} out={n_out} ns={n_ns} runners={sorted(runners)} fb={sorted(fbs)} stop={ok}")
Path("${OUT_BASE}/cumulative.json").write_text(json.dumps({"ok":ok,"n_el":n_el,"n_out":n_out,"n_ns":n_ns})+"\n")
raise SystemExit(0 if ok else 1)
PY
  stop_rc=$?
  set -e
  if [[ ${stop_rc} -eq 0 ]]; then
    echo "Exposure bars met — stopping early."
    break
  fi
  sleep 2
done

mds=( $(find "${OUT_BASE}" -mindepth 2 -maxdepth 2 -type d -name 'match_*' | sort) )
python3 "${ROOT}/script/analyze_c3_shadow_smoke.py" "${OUT_BASE}" "${PERSIST}" "${mds[@]}"
echo "SMOKE_DONE out=${OUT_BASE}"
