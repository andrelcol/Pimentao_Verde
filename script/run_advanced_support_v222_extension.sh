#!/usr/bin/env bash
# V2.2.2 extension confirmatory — 5 blocks × 600s. NO algorithm/F15/C++ behavior changes.
# Does NOT modify historical confirmatory verdict/report.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MANIFEST_DOC="${ROOT}/docs/game_analysis/advanced_support_v222_extension/PRE_EXPERIMENT_MANIFEST.json"
if [ ! -f "${MANIFEST_DOC}" ]; then
  echo "ERROR: missing pre-experiment manifest ${MANIFEST_DOC}"
  exit 2
fi

TS="$(python3 -c 'import json; print(json.load(open("'"${MANIFEST_DOC}"'"))["timestamp"])')"
TMP_BATCH="$(python3 -c 'import json; print(json.load(open("'"${MANIFEST_DOC}"'"))["paths"]["tmp_batch"])')"
PERSIST_DEST="$(python3 -c 'import json; print(json.load(open("'"${MANIFEST_DOC}"'"))["paths"]["persist_archive"])')"
mkdir -p "${TMP_BATCH}" "${PERSIST_DEST}"

if [ -z "${PV_DEBUG_ARCHIVE_ROOT:-}" ]; then
  echo "ERROR: PV_DEBUG_ARCHIVE_ROOT must be set"
  exit 2
fi

DURATION="${PV_AB_DURATION:-600}"
PORT_BASE="${PV_PORT_BASE:-33000}"
MAX_RETRIES="${PV_AB_MAX_PAIR_RETRIES:-3}"
N_BLOCKS=5

export PV_OPPONENT=helios2025
export PV_TRAINER_SCENARIO=safe_kickoff
export PV_SAFE_KICKOFF=1
export PV_SAFE_KICKOFF_REFEREE_PROBE="${PV_SAFE_KICKOFF_REFEREE_PROBE:-0}"
export PV_FAIL_ON_INVALID_REFEREE="${PV_FAIL_ON_INVALID_REFEREE:-1}"
export PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=true
export PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=true
export PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH=false
export PV_LOG_ADVANCED_SUPPORT_ACTUATION=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false

echo "=== V2.2.2 EXTENSION (5×${DURATION}s) ==="
echo "  manifest=${MANIFEST_DOC}"
echo "  tmp=${TMP_BATCH}"
echo "  persist=${PERSIST_DEST}"
echo "  NOTE: no early stop; historical confirmatory verdict immutable"

cp -f "${MANIFEST_DOC}" "${TMP_BATCH}/PRE_EXPERIMENT_MANIFEST.json"
cp -f "${MANIFEST_DOC}" "${PERSIST_DEST}/PRE_EXPERIMENT_MANIFEST.json"

set_arm_flag() {
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET="$1"
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH=false
}

run_one_match() {
  local dest="$1" dur="$2" port="$3"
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
  printf '%s\n' "${match_dir%/}"
}

validate_arm() {
  local match_dir="$1" expect_v222="$2"
  python3 - <<'PY' "${match_dir}" "${expect_v222}"
import json, re, sys
from pathlib import Path
md = Path(sys.argv[1])
expect_v222 = sys.argv[2].lower() in ("1", "true", "yes")
errs = []
if not md.is_dir():
    print(json.dumps({"ok": False, "errors": ["missing_dir"]})); sys.exit(2)
meta_p, sup_p = md / "match_meta.jsonl", md / "support_analysis.jsonl"
ok = True
if not meta_p.is_file(): errs.append("no_match_meta"); ok = False
if not sup_p.is_file(): errs.append("no_support_analysis"); ok = False
v22 = v221 = v222 = pocket = side = None
if meta_p.is_file():
    for line in meta_p.open(encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line: continue
        try: r = json.loads(line)
        except Exception: continue
        if r.get("type") != "match_meta": continue
        v22 = r.get("use_advanced_offensive_support_v22")
        v221 = r.get("use_advanced_offensive_support_v221_pocket_search")
        v222 = r.get("use_advanced_offensive_support_v222_region_pocket")
        pocket = r.get("advanced_support_v22_enable_reachable_pocket")
        side = r.get("side")
        break
seed = None
slog = md / "logs" / "rcssserver.log"
if slog.is_file():
    m = re.search(r"Simulator Random Seed:\s*(\d+)", slog.read_text(errors="replace"))
    if m: seed = m.group(1)
else:
    errs.append("no_rcssserver_log")
rcg = list((md / "raw_match").glob("*.rcg")) + list((md / "logs").glob("*.rcg"))
rcl = list((md / "raw_match").glob("*.rcl")) + list((md / "logs").glob("*.rcl"))
if not rcg: errs.append("no_rcg")
if not rcl: errs.append("no_rcl")
cycles = []
cp = md / "cycle_snapshot.jsonl"
if cp.is_file():
    for line in cp.open(encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line: continue
        try: cycles.append(json.loads(line))
        except Exception: pass
modes = {}
for r in cycles:
    modes[r.get("play_mode")] = modes.get(r.get("play_mode"), 0) + 1
play_on = modes.get("play_on", 0)
goalie = modes.get("goalie_catch", 0)
quality_ok = not (play_on <= 12 and goalie >= play_on)
if not quality_ok: errs.append("stuck_goalie_catch")
flag_ok = (
    v22 is True
    and (v221 is False or v221 is None)
    and bool(v222) is expect_v222
    and pocket is not False
)
if not flag_ok: errs.append("flag_mismatch")
side_ok = True
if side is not None and str(side).lower() not in ("right", "r"):
    side_ok = False
    errs.append(f"unexpected_side:{side}")
seed_ok = seed is not None
if not seed_ok: errs.append("seed_missing")
valid = ok and flag_ok and quality_ok and seed_ok and bool(rcg) and bool(rcl) and side_ok
print(json.dumps({
  "ok": valid, "quality_ok": quality_ok,
  "v22": v22, "v221": v221, "v222": v222, "pocket": pocket,
  "side": side, "seed": seed, "play_on_snaps": play_on,
  "errors": errs, "match_dir": str(md),
}))
sys.exit(0 if valid else 3)
PY
}

run_block() {
  local block_id="$1"
  local planned_label="$2"
  local block_dir="${TMP_BATCH}/block_${block_id}"
  local attempt=1
  while [ "${attempt}" -le "${MAX_RETRIES}" ]; do
    echo ""
    echo "===== Block ${block_id} label=${planned_label} attempt ${attempt}/${MAX_RETRIES} (${DURATION}s) ====="
    rm -rf "${block_dir}"
    mkdir -p "${block_dir}/control" "${block_dir}/experiment"
    local port_c=$((PORT_BASE + (block_id - 1) * 200 + (attempt - 1) * 20))
    local port_e=$((port_c + 100))

    set_arm_flag false
    echo "--- control V222=false port=${port_c} ---"
    local cdir; cdir="$(run_one_match "${block_dir}/control" "${DURATION}" "${port_c}")"
    local cjson; cjson="$(validate_arm "${cdir}" false || true)"
    echo "control_validate=${cjson}"

    set_arm_flag true
    echo "--- experiment V222=true port=${port_e} ---"
    local edir; edir="$(run_one_match "${block_dir}/experiment" "${DURATION}" "${port_e}")"
    local ejson; ejson="$(validate_arm "${edir}" true || true)"
    echo "experiment_validate=${ejson}"

    local rc=0
    set +e
    python3 - <<'PY' "${cjson}" "${ejson}" "${block_dir}/block_meta.json" "${block_id}" "${attempt}" "${planned_label}"
import json, sys
c=json.loads(sys.argv[1]); e=json.loads(sys.argv[2])
meta={
  "block_id": int(sys.argv[4]),
  "attempt": int(sys.argv[5]),
  "planned_label": int(sys.argv[6]),
  "control": c,
  "experiment": e,
  "accepted": bool(c.get("ok") and e.get("ok")),
  "note": "NOT a same-seed causal pair; seeds post-hoc; sequential control→experiment",
}
open(sys.argv[3],"w").write(json.dumps(meta, indent=2)+"\n")
print("block_accepted", meta["accepted"], "c_seed", c.get("seed"), "e_seed", e.get("seed"))
sys.exit(0 if meta["accepted"] else 4)
PY
    rc=$?
    set -e
    if [ "${rc}" -eq 0 ]; then
      echo "Block ${block_id} ACCEPTED"
      mkdir -p "${PERSIST_DEST}/block_${block_id}"
      cp -a "${block_dir}/." "${PERSIST_DEST}/block_${block_id}/"
      return 0
    fi
    echo "Block ${block_id} INVALID; preserving attempt=${attempt}"
    mkdir -p "${PERSIST_DEST}/invalid_block_${block_id}_attempt_${attempt}"
    cp -a "${block_dir}/." "${PERSIST_DEST}/invalid_block_${block_id}_attempt_${attempt}/" || true
    attempt=$((attempt + 1))
  done
  echo "FAIL: block ${block_id} exhausted retries"
  return 1
}

mapfile -t PLANNED < <(python3 - <<'PY' "${MANIFEST_DOC}"
import json,sys
m=json.load(open(sys.argv[1]))
for b in m["planned_blocks"]:
    print(b["block_id"], b["planned_label"])
PY
)
mapfile -t RESERVES < <(python3 - <<'PY' "${MANIFEST_DOC}"
import json,sys
m=json.load(open(sys.argv[1]))
for r in m["reserve_blocks"]:
    print(r["planned_label"])
PY
)

RESERVE_IDX=0
SUBSTITUTIONS=()
for line in "${PLANNED[@]}"; do
  block_id="${line%% *}"
  label="${line##* }"
  if ! run_block "${block_id}" "${label}"; then
    ok=0
    while [ "${RESERVE_IDX}" -lt "${#RESERVES[@]}" ]; do
      rlabel="${RESERVES[$RESERVE_IDX]}"
      RESERVE_IDX=$((RESERVE_IDX + 1))
      echo "Using RESERVE label=${rlabel} for block ${block_id}"
      SUBSTITUTIONS+=("block=${block_id} reserve=${rlabel}")
      if run_block "${block_id}" "${rlabel}"; then
        ok=1
        break
      fi
    done
    if [ "${ok}" -ne 1 ]; then
      echo "FATAL: could not complete block ${block_id}"
      exit 5
    fi
  fi
done

printf '%s\n' "${SUBSTITUTIONS[@]:-}" > "${TMP_BATCH}/substitutions.txt"
cp -f "${TMP_BATCH}/substitutions.txt" "${PERSIST_DEST}/substitutions.txt"

echo "=== Analyzing extension (isolated + cumulative) ==="
python3 "${ROOT}/script/analyze_advanced_support_v222_extension.py" \
  --manifest "${MANIFEST_DOC}" \
  --root "${TMP_BATCH}" \
  --out-json "${TMP_BATCH}/extension_report.json" \
  --out-md "${ROOT}/docs/game_analysis/advanced_support_v222_extension_confirmatory.md"

cp -a "${TMP_BATCH}/." "${PERSIST_DEST}/"
cp -f "${ROOT}/docs/game_analysis/advanced_support_v222_extension_confirmatory.md" "${PERSIST_DEST}/"
{
  echo "timestamp=${TS}"
  echo "command=$0"
  echo "git_commit=$(git -C "${ROOT}" rev-parse HEAD)"
  echo "git_diff_stat<<"
  git -C "${ROOT}" diff --stat -- \
    script/run_advanced_support_v222_extension.sh \
    script/analyze_advanced_support_v222_extension.py \
    docs/game_analysis/advanced_support_v222_extension/ \
    docs/game_analysis/advanced_support_v222_extension_confirmatory.md \
    2>/dev/null || true
  echo ">>"
  echo "historical_confirmatory_untouched=docs/game_analysis/advanced_support_v222_confirmatory_ab.md"
} > "${PERSIST_DEST}/run_meta.txt"
( cd "${PERSIST_DEST}" && find . -type f \( \
    -name 'support_analysis.jsonl' -o -name 'match_meta.jsonl' -o \
    -name '*.rcg' -o -name '*.rcl' -o -name '*.json' -o -name '*.md' -o \
    -name 'run_meta.txt' -o -name 'PRE_EXPERIMENT_MANIFEST.json' \) -print0 \
    | sort -z | xargs -0 sha256sum ) > "${PERSIST_DEST}/checksums.sha256" || true

unset PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET || true
unset PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH || true
unset PV_LOG_ADVANCED_SUPPORT_ACTUATION || true
unset PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE || true
echo "DONE persist=${PERSIST_DEST}"
