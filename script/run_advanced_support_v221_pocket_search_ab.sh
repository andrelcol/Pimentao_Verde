#!/usr/bin/env bash
# Paired A/B: Advanced Support V2.2+pocket control vs V2.2.1 pocket-search.
# Control:  V22=true, pocket=true, V221=false
# Experiment: V22=true, pocket=true, V221=true
# Does not modify committed JSON flags permanently (runtime patch via env only).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TS="$(date +%Y%m%d_%H%M%S)"
TMP_BATCH="${PV_V221_TMP:-/tmp/pv_debug/batch_runs/advanced_support_v221_pocket_search_ab_${TS}}"
mkdir -p "${TMP_BATCH}"

ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-}"
if [ -z "${ARCHIVE_ROOT}" ]; then
  echo "ERROR: PV_DEBUG_ARCHIVE_ROOT must be set"
  echo "  export PV_DEBUG_ARCHIVE_ROOT=${HOME}/Desktop/pv_debug_archives"
  exit 2
fi
mkdir -p "${ARCHIVE_ROOT}"
PERSIST_DEST="${ARCHIVE_ROOT}/advanced_support_v221_pocket_search_ab_${TS}"
mkdir -p "${PERSIST_DEST}"

MODE="${1:-ab}"  # smoke | ab | fixtures
DURATION_SMOKE="${PV_SMOKE_DURATION:-120}"
DURATION_AB="${PV_AB_DURATION:-300}"
PAIRS="${PV_AB_PAIRS:-5}"
PORT_BASE="${PV_PORT_BASE:-27400}"
MAX_PAIR_RETRIES="${PV_AB_MAX_PAIR_RETRIES:-3}"

export PV_OPPONENT=helios2025
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=true
export PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=true
export PV_LOG_ADVANCED_SUPPORT_ACTUATION=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false

echo "=== Advanced Support V2.2.1 pocket-search A/B ==="
echo "  mode=${MODE}"
echo "  tmp=${TMP_BATCH}"
echo "  persist=${PERSIST_DEST}"

run_fixtures() {
  python3 "${ROOT}/script/test_advanced_support_v221_pocket_search.py"
  python3 "${ROOT}/script/test_advanced_support_assignments.py"
}

set_arm_flag() {
  local flag="$1"  # false|true
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH="${flag}"
}

run_one_match() {
  local dest="$1"
  local dur="$2"
  local port="$3"
  mkdir -p "${dest}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="${port}"
  local runner_log="${dest}/batch_runner.log"
  if ! "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${dur}" 1 \
      >"${runner_log}" 2>&1; then
    echo "WARN: match runner non-zero (see ${runner_log})" >&2
  fi
  local match_dir
  match_dir="$(ls -td "${dest}"/match_*/ 2>/dev/null | head -1 || true)"
  match_dir="${match_dir%/}"
  # Only path on stdout (callers capture this).
  printf '%s\n' "${match_dir}"
}

validate_match_infra() {
  local match_dir="$1"
  python3 - <<'PY' "${match_dir}"
import json, sys
from pathlib import Path
md = Path(sys.argv[1])
ok = True
errs = []
if not md.is_dir():
    print("INVALID missing_dir"); sys.exit(2)
meta = md / "match_meta.jsonl"
sup = md / "support_analysis.jsonl"
if not meta.is_file():
    ok = False; errs.append("no_match_meta")
if not sup.is_file():
    ok = False; errs.append("no_support_analysis")
v22 = v221 = pocket = log_act = None
if meta.is_file():
    for line in meta.open(encoding="utf-8", errors="replace"):
        line=line.strip()
        if not line: continue
        try: r=json.loads(line)
        except: continue
        if r.get("type")!="match_meta": continue
        v22 = r.get("use_advanced_offensive_support_v22")
        v221 = r.get("use_advanced_offensive_support_v221_pocket_search")
        pocket = r.get("advanced_support_v22_enable_reachable_pocket")
        break
# quality heuristic
cycles=[]
cp = md / "cycle_snapshot.jsonl"
if cp.is_file():
    for line in cp.open(encoding="utf-8", errors="replace"):
        line=line.strip()
        if not line: continue
        try: cycles.append(json.loads(line))
        except: pass
modes={}
for r in cycles:
    modes[r.get("play_mode")]=modes.get(r.get("play_mode"),0)+1
play_on=modes.get("play_on",0)
goalie=modes.get("goalie_catch",0)
quality_ok = True
if play_on <= 12 and goalie >= play_on:
    quality_ok = False
    errs.append("stuck_goalie_catch")
print(json.dumps({
  "ok_infra": ok and meta.is_file() and sup.is_file(),
  "quality_ok": quality_ok,
  "v22": v22, "v221": v221, "pocket": pocket,
  "errors": errs,
  "play_on_snaps": play_on,
}))
if not (ok and meta.is_file() and sup.is_file()):
    sys.exit(3)
PY
}

persist_all() {
  mkdir -p "${PERSIST_DEST}"
  cp -a "${TMP_BATCH}/." "${PERSIST_DEST}/"
  {
    echo "timestamp=${TS}"
    echo "mode=${MODE}"
    echo "command=$0 $*"
    echo "git_commit=$(git -C "${ROOT}" rev-parse HEAD 2>/dev/null || echo unknown)"
    echo "git_diff_stat<<"
    git -C "${ROOT}" diff --stat -- \
      src/setting.h src/setting.cpp \
      src/move_off/bhv_offensive_move.cpp \
      src/debug/game_analysis_logger.cpp \
      src/data/settings/pimentao_verde.json \
      src/data/settings/helios2025.json \
      script/run_real_match_isolated.sh \
      script/analyze_advanced_support_assignments.py \
      script/analyze_advanced_support_v221_pocket_search.py \
      script/test_advanced_support_v221_pocket_search.py \
      script/run_advanced_support_v221_pocket_search_ab.sh \
      docs/game_analysis/advanced_support_v221_pocket_search_ab.md \
      2>/dev/null || true
    echo ">>"
    echo "note: rcssserver 19 has server::random_seed commented out; seeds recorded post-hoc per arm"
  } > "${PERSIST_DEST}/run_meta.txt"
  ( cd "${PERSIST_DEST}" && find . -type f \( \
      -name 'support_analysis.jsonl' -o -name 'match_meta.jsonl' -o \
      -name '*.rcg' -o -name '*.rcl' -o -name 'rcssserver.log' -o \
      -name '*.json' -o -name '*.md' -o -name 'run_meta.txt' \) -print0 \
      | sort -z | xargs -0 sha256sum ) > "${PERSIST_DEST}/checksums.sha256" || true
  echo "Persisted: ${PERSIST_DEST}"
}

run_pair() {
  local pair_id="$1"
  local dur="$2"
  local pair_dir="${TMP_BATCH}/pair_${pair_id}"
  local attempt=1
  while [ "${attempt}" -le "${MAX_PAIR_RETRIES}" ]; do
    echo ""
    echo "===== Pair ${pair_id} attempt ${attempt}/${MAX_PAIR_RETRIES} (${dur}s) ====="
    rm -rf "${pair_dir}"
    mkdir -p "${pair_dir}/control" "${pair_dir}/experiment"

    local port_c=$((PORT_BASE + (pair_id - 1) * 200 + (attempt - 1) * 20))
    local port_e=$((port_c + 100))

    set_arm_flag false
    echo "--- control V221=false port=${port_c} ---"
    local cdir
    cdir="$(run_one_match "${pair_dir}/control" "${dur}" "${port_c}")"
    local cjson
    cjson="$(validate_match_infra "${cdir}" || true)"
    echo "control_validate=${cjson}"

    set_arm_flag true
    echo "--- experiment V221=true port=${port_e} ---"
    local edir
    edir="$(run_one_match "${pair_dir}/experiment" "${dur}" "${port_e}")"
    local ejson
    ejson="$(validate_match_infra "${edir}" || true)"
    echo "experiment_validate=${ejson}"

    local rc=0
    python3 - <<'PY' "${cjson}" "${ejson}" "${pair_dir}/pair_meta.json" "${pair_id}" "${attempt}"
import json, sys
c=json.loads(sys.argv[1]); e=json.loads(sys.argv[2])
meta={
  "pair_id": int(sys.argv[4]),
  "attempt": int(sys.argv[5]),
  "control": c,
  "experiment": e,
  "accepted": bool(c.get("ok_infra") and e.get("ok_infra") and c.get("quality_ok") and e.get("quality_ok")
                   and c.get("v22") is True and e.get("v22") is True
                   and c.get("v221") is False and e.get("v221") is True
                   and c.get("pocket") is not False and e.get("pocket") is not False),
}
# smoke: infra ok is enough even if quality weak / zero assignments
open(sys.argv[3],"w").write(json.dumps(meta, indent=2)+"\n")
print("pair_accepted", meta["accepted"])
sys.exit(0 if meta["accepted"] else 4)
PY
    rc=$?
    if [ "${rc}" -eq 0 ]; then
      echo "Pair ${pair_id} ACCEPTED"
      return 0
    fi
    echo "Pair ${pair_id} rejected; retrying entire pair"
    attempt=$((attempt + 1))
  done
  echo "FAIL: pair ${pair_id} exhausted retries"
  return 1
}

run_smoke() {
  echo "=== SMOKE: 1 pair @ ${DURATION_SMOKE}s ==="
  # Smoke acceptance: infra + flags; quality_ok optional
  local pair_dir="${TMP_BATCH}/pair_smoke"
  rm -rf "${pair_dir}"
  mkdir -p "${pair_dir}/control" "${pair_dir}/experiment"
  set_arm_flag false
  local cdir
  cdir="$(run_one_match "${pair_dir}/control" "${DURATION_SMOKE}" "${PORT_BASE}")"
  set_arm_flag true
  local edir
  edir="$(run_one_match "${pair_dir}/experiment" "${DURATION_SMOKE}" $((PORT_BASE + 100)))"
  python3 - <<'PY' "${cdir}" "${edir}" "${pair_dir}/pair_meta.json"
import json, sys
from pathlib import Path

def check(md, expect_v221):
    md=Path(md)
    meta_path=md/"match_meta.jsonl"
    assert meta_path.is_file(), f"missing meta {md}"
    assert (md/"support_analysis.jsonl").is_file(), f"missing support {md}"
    v22=v221=pocket=None
    for line in meta_path.open(encoding="utf-8", errors="replace"):
        line=line.strip()
        if not line: continue
        try: r=json.loads(line)
        except: continue
        if r.get("type")!="match_meta": continue
        v22=r.get("use_advanced_offensive_support_v22")
        v221=r.get("use_advanced_offensive_support_v221_pocket_search")
        pocket=r.get("advanced_support_v22_enable_reachable_pocket")
        break
    assert v22 is True, v22
    assert bool(v221) is bool(expect_v221), (v221, expect_v221)
    assert pocket is not False, pocket
    return {"v22": v22, "v221": v221, "pocket": pocket, "dir": str(md)}

c=check(sys.argv[1], False)
e=check(sys.argv[2], True)
open(sys.argv[3],"w").write(json.dumps({"smoke": True, "control": c, "experiment": e}, indent=2)+"\n")
print("SMOKE_OK")
print(json.dumps({"control": c, "experiment": e}, indent=2))
PY
}

case "${MODE}" in
  fixtures)
    run_fixtures
    ;;
  smoke)
    run_fixtures
    run_smoke
    persist_all "$@"
    ;;
  ab)
    run_fixtures
    echo "=== Pre-AB smoke ==="
    run_smoke
    echo "=== Full A/B: ${PAIRS} pairs @ ${DURATION_AB}s ==="
    for i in $(seq 1 "${PAIRS}"); do
      run_pair "${i}" "${DURATION_AB}"
    done
    python3 "${ROOT}/script/analyze_advanced_support_v221_pocket_search.py" \
      --root "${TMP_BATCH}" \
      --out-json "${TMP_BATCH}/ab_report.json" \
      --out-md "${TMP_BATCH}/ab_report.md"
    persist_all "$@"
    # copy report into docs after persist (written by caller or here)
    cp -f "${TMP_BATCH}/ab_report.md" "${PERSIST_DEST}/ab_report.md" 2>/dev/null || true
    cp -f "${TMP_BATCH}/ab_report.json" "${PERSIST_DEST}/ab_report.json" 2>/dev/null || true
    ;;
  *)
    echo "Usage: $0 [fixtures|smoke|ab]"
    exit 2
    ;;
esac

# Ensure runtime env flag cleared for subsequent shells
unset PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH || true
set_arm_flag false
echo "Done. Persist=${PERSIST_DEST}"
echo "${PERSIST_DEST}" > "${TMP_BATCH}/PERSISTENT_PATH.txt"
