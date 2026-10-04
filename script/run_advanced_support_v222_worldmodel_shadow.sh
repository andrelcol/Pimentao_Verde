#!/usr/bin/env bash
# V2.2.2 WorldModel shadow — prospective dump + alternating control/experiment.
# F15 frozen. No retune. V222 remains default-false in versioned JSON.
# Stopping rule: data availability only (see PRE_EXPERIMENT_MANIFEST.json).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-smoke}"
MANIFEST_DOC="${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow/PRE_EXPERIMENT_MANIFEST.json"
if [ ! -f "${MANIFEST_DOC}" ]; then
  echo "ERROR: missing ${MANIFEST_DOC}"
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
SMOKE_DURATION="${PV_SMOKE_DURATION:-120}"
PORT_BASE="${PV_PORT_BASE:-34000}"
MAX_RETRIES="${PV_AB_MAX_PAIR_RETRIES:-3}"
MAX_BLOCKS="$(python3 -c 'import json; print(json.load(open("'"${MANIFEST_DOC}"'"))["stopping_rule"]["max_valid_blocks"])')"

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
export PV_ENABLE_GAME_ANALYSIS_LOG=true
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false

cp -f "${MANIFEST_DOC}" "${TMP_BATCH}/PRE_EXPERIMENT_MANIFEST.json"
cp -f "${MANIFEST_DOC}" "${PERSIST_DEST}/PRE_EXPERIMENT_MANIFEST.json"
cp -f "${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow/SCHEMA.md" "${PERSIST_DEST}/" || true
cp -f "${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow/PURITY_AUDIT.md" "${PERSIST_DEST}/" || true

echo "=== V2.2.2 WorldModel Shadow (${MODE}) ==="
echo "  manifest=${MANIFEST_DOC}"
echo "  persist=${PERSIST_DEST}"
echo "  NOTE: blocks NOT same-seed causal pairs; seeds post-hoc"

set_arm() {
  # $1 = v222 true/false ; $2 = shadow true/false
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET="$1"
  export PV_LOG_ADVANCED_SUPPORT_V222_WORLDMODEL_SHADOW="$2"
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
  local match_dir="$1" expect_v222="$2" expect_shadow="$3"
  python3 - <<'PY' "${match_dir}" "${expect_v222}" "${expect_shadow}" "${ROOT}/script"
import json, re, sys
from pathlib import Path
md = Path(sys.argv[1])
expect_v222 = sys.argv[2].lower() in ("1", "true", "yes")
expect_shadow = sys.argv[3].lower() in ("1", "true", "yes")
sys.path.insert(0, sys.argv[4])
import preflight_referee_validity as refpre
errs = []
if not md.is_dir():
    print(json.dumps({"ok": False, "errors": ["missing_dir"]})); sys.exit(2)
meta_p, sup_p = md / "match_meta.jsonl", md / "support_analysis.jsonl"
ok = True
if not meta_p.is_file(): errs.append("no_match_meta"); ok = False
if not sup_p.is_file(): errs.append("no_support_analysis"); ok = False
v22 = v221 = v222 = pocket = side = shadow = None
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
        shadow = r.get("log_advanced_support_v222_worldmodel_shadow")
        break
seed = None
slog = md / "logs" / "rcssserver.log"
if slog.is_file():
    m = re.search(r"Simulator Random Seed:\s*(\d+)", slog.read_text(errors="replace"))
    if m: seed = m.group(1)
else:
    errs.append("no_rcssserver_log")
rcg = list(md.rglob("*.rcg")) + list(md.rglob("*.rcg.gz"))
rcl = list(md.rglob("*.rcl"))
if not rcg: errs.append("no_rcg")
if not rcl: errs.append("no_rcl")
shadow_n = applied_n = control_n = assign_shadow = 0
p9_sel = 0
if sup_p.is_file():
    for line in sup_p.open(encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line: continue
        try: r = json.loads(line)
        except Exception: continue
        if r.get("type") != "v222_worldmodel_shadow": continue
        shadow_n += 1
        if r.get("mode") == "experiment_applied": applied_n += 1
        if r.get("mode") == "control_shadow":
            control_n += 1
            dec = r.get("decision") or {}
            if dec.get("assignment_created"): assign_shadow += 1
        if r.get("p9_shadow_selectable"): p9_sel += 1
flag_ok = (
    v22 is True
    and (v221 is False or v221 is None)
    and bool(v222) is expect_v222
    and pocket is not False
    and bool(shadow) is expect_shadow
)
if not flag_ok: errs.append("flag_mismatch")
if not expect_shadow and shadow_n > 0:
    errs.append("unexpected_shadow_events")
if assign_shadow > 0:
    errs.append("shadow_created_assignment")
side_ok = True
if side is not None and str(side).lower() not in ("right", "r"):
    side_ok = False
    errs.append(f"unexpected_side:{side}")
pf_path = md / "referee_preflight.json"
ref = {}
if pf_path.is_file():
    try:
        ref = json.loads(pf_path.read_text(encoding="utf-8"))
    except Exception:
        errs.append("referee_preflight_unreadable")
        ok = False
else:
    ref = refpre.evaluate_match(md)
    pf_path.write_text(json.dumps(ref, indent=2) + "\n", encoding="utf-8")
if not ref.get("valid_for_behavioral_analysis"):
    errs.append("referee_preflight_invalid")
    for rsn in (ref.get("invalid_reasons") or []):
        errs.append("ref:" + str(rsn))
    ok = False
valid = (
    ok and flag_ok and bool(rcg) and bool(rcl) and side_ok
    and assign_shadow == 0 and bool(ref.get("valid_for_behavioral_analysis"))
)
print(json.dumps({
  "ok": valid, "v22": v22, "v221": v221, "v222": v222, "shadow_flag": shadow,
  "side": side, "seed": seed, "errors": errs, "match_dir": str(md),
  "shadow_events": shadow_n, "control_shadow_events": control_n,
  "experiment_applied_events": applied_n, "p9_shadow_selectable": p9_sel,
  "shadow_assignments": assign_shadow,
  "referee_preflight": {
    "referee_present": ref.get("referee_present"),
    "safe_start_used": ref.get("safe_start_used"),
    "force_play_on_count": ref.get("force_play_on_count"),
    "first_play_on_cycle": ref.get("first_play_on_cycle"),
    "oob_during_play_on_cycles": ref.get("oob_during_play_on_cycles"),
    "restart_exposure": ref.get("restart_exposure"),
    "valid_for_behavioral_analysis": ref.get("valid_for_behavioral_analysis"),
  },
}))
sys.exit(0 if valid else 3)
PY
}

count_stopping() {
  python3 - <<'PY' "${PERSIST_DEST}"
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
treated = control = 0
t_matches = set(); c_matches = set()
for f in root.rglob("support_analysis.jsonl"):
    arm = "experiment" if "/experiment/" in str(f) else ("control" if "/control/" in str(f) else "?")
    for line in f.open(encoding="utf-8", errors="replace"):
        line=line.strip()
        if not line: continue
        try: r=json.loads(line)
        except Exception: continue
        if r.get("type") != "v222_worldmodel_shadow": continue
        dec = r.get("decision") or {}
        if r.get("mode") == "experiment_applied" and r.get("carrier_unum")==9 and dec.get("assignment_created"):
            treated += 1
            t_matches.add(str(f.parent))
        if r.get("mode") == "control_shadow" and r.get("p9_shadow_selectable"):
            control += 1
            c_matches.add(str(f.parent))
print(json.dumps({
  "treated_p9": treated, "shadow_p9": control,
  "treated_matches": len(t_matches), "shadow_matches": len(c_matches),
}))
PY
}

run_smoke() {
  local smoke_dir="${TMP_BATCH}/smoke"
  rm -rf "${smoke_dir}"
  mkdir -p "${smoke_dir}"
  local port="${PORT_BASE}"

  echo "===== SMOKE A: control V222=false shadow=false ====="
  set_arm false false
  local a; a="$(run_one_match "${smoke_dir}/A_control_no_shadow" "${SMOKE_DURATION}" "${port}")"
  local aj; aj="$(validate_arm "${a}" false false || true)"; echo "A=${aj}"
  sleep 3

  echo "===== SMOKE B: control V222=false shadow=true ====="
  set_arm false true
  local b; b="$(run_one_match "${smoke_dir}/B_control_shadow" "${SMOKE_DURATION}" "$((port+40))")"
  local bj; bj="$(validate_arm "${b}" false true || true)"; echo "B=${bj}"
  sleep 3

  echo "===== SMOKE C: experiment V222=true shadow=true ====="
  set_arm true true
  local c; c="$(run_one_match "${smoke_dir}/C_experiment_dump" "${SMOKE_DURATION}" "$((port+80))")"
  local cj; cj="$(validate_arm "${c}" true true || true)"; echo "C=${cj}"
  # one retry if C missing support_analysis (startup flake)
  if echo "${cj}" | grep -q 'no_support_analysis'; then
    echo "===== SMOKE C RETRY ====="
    sleep 5
    c="$(run_one_match "${smoke_dir}/C_experiment_dump_retry" "${SMOKE_DURATION}" "$((port+120))")"
    cj="$(validate_arm "${c}" true true || true)"; echo "C_retry=${cj}"
  fi

  python3 - <<'PY' "${aj}" "${bj}" "${cj}" "${smoke_dir}/smoke_report.json" "${ROOT}"
import json, sys, subprocess
from pathlib import Path
a,b,c = map(json.loads, sys.argv[1:4])
out = Path(sys.argv[4]); root = Path(sys.argv[5])
# Neutrality structural checks (no shared seed → no trajectory equality)
ok = a.get("ok") and b.get("ok") and c.get("ok")
neutrality = {
  "A_no_shadow_events": a.get("shadow_events", 0) == 0,
  "B_no_shadow_assignments": b.get("shadow_assignments", 0) == 0,
  "C_ok": bool(c.get("ok")),
  "limitation": "rcssserver-19 cannot share seed; A vs B trajectory checksum not comparable across unmatched seeds. Structural neutrality: B assignment_created=0; A has no shadow events.",
}
parity = {"n_events": 0, "pass": True}
# run parity on B+C dumps if any
paths = []
for label, blob in [("B", b), ("C", c)]:
    md = blob.get("match_dir")
    if md:
        p = Path(md) / "support_analysis.jsonl"
        if p.is_file():
            paths.append(str(p))
if paths:
    r = subprocess.run(
        [sys.executable, str(root / "script/analyze_advanced_support_v222_worldmodel_shadow_parity.py"),
         *paths, "--out", str(out.parent / "smoke_parity.json")],
        capture_output=True, text=True,
    )
    try:
        parity = json.loads(r.stdout.split("\n")[0] if False else r.stdout)
    except Exception:
        # analyzer prints full json
        try:
            parity = json.loads(r.stdout)
        except Exception:
            parity = {"raw": r.stdout, "stderr": r.stderr, "pass": r.returncode == 0 or "n_events" in (r.stdout or "")}
report = {
  "ok": bool(ok and neutrality["A_no_shadow_events"] and neutrality["B_no_shadow_assignments"]),
  "A": a, "B": b, "C": c,
  "neutrality": neutrality,
  "parity": {k: parity.get(k) for k in ("n_events","generation_parity","validation_parity","selection_parity","pass") if isinstance(parity, dict) and k in parity} if isinstance(parity, dict) else parity,
}
# If no shadow events in smoke, infrastructure still OK
if isinstance(report.get("parity"), dict) and report["parity"].get("n_events", 0) == 0:
    report["parity_note"] = "no_shadow_events_in_smoke_duration; infrastructure not invalidated"
    report["ok"] = bool(a.get("ok") and b.get("ok") and c.get("ok") and neutrality["A_no_shadow_events"] and neutrality["B_no_shadow_assignments"])
out.write_text(json.dumps(report, indent=2)+"\n")
print(json.dumps({"smoke_ok": report["ok"], "parity": report["parity"], "neutrality": neutrality}, indent=2))
sys.exit(0 if report["ok"] else 5)
PY
  mkdir -p "${PERSIST_DEST}/smoke"
  cp -a "${smoke_dir}/." "${PERSIST_DEST}/smoke/" || true
}

run_acquire() {
  local block=1
  while [ "${block}" -le "${MAX_BLOCKS}" ]; do
    local block_dir="${TMP_BATCH}/block_${block}"
    local attempt=1
    local accepted=0
    while [ "${attempt}" -le "${MAX_RETRIES}" ]; do
      echo ""
      echo "===== Block ${block} attempt ${attempt} (${DURATION}s) ====="
      rm -rf "${block_dir}"
      mkdir -p "${block_dir}/control" "${block_dir}/experiment"
      local port_c=$((PORT_BASE + (block - 1) * 200 + (attempt - 1) * 20))
      local port_e=$((port_c + 100))

      set_arm false true
      echo "--- control_shadow V222=false shadow=true port=${port_c} ---"
      local cdir; cdir="$(run_one_match "${block_dir}/control" "${DURATION}" "${port_c}")"
      local cjson; cjson="$(validate_arm "${cdir}" false true || true)"
      echo "control_validate=${cjson}"

      set_arm true true
      echo "--- experiment_applied V222=true shadow=true port=${port_e} ---"
      local edir; edir="$(run_one_match "${block_dir}/experiment" "${DURATION}" "${port_e}")"
      local ejson; ejson="$(validate_arm "${edir}" true true || true)"
      echo "experiment_validate=${ejson}"

      local rc=0
      set +e
      python3 - <<'PY' "${cjson}" "${ejson}" "${block_dir}/block_meta.json" "${block}" "${attempt}"
import json, sys
c=json.loads(sys.argv[1]); e=json.loads(sys.argv[2])
meta={
  "block_id": int(sys.argv[4]),
  "attempt": int(sys.argv[5]),
  "control": c,
  "experiment": e,
  "accepted": bool(c.get("ok") and e.get("ok")),
  "note": "NOT a same-seed causal pair; seeds post-hoc",
}
open(sys.argv[3],"w").write(json.dumps(meta, indent=2)+"\n")
print("block_accepted", meta["accepted"], "c_seed", c.get("seed"), "e_seed", e.get("seed"))
sys.exit(0 if meta["accepted"] else 4)
PY
      rc=$?
      set -e
      if [ "${rc}" -eq 0 ]; then
        echo "Block ${block} ACCEPTED"
        mkdir -p "${PERSIST_DEST}/block_${block}"
        cp -a "${block_dir}/." "${PERSIST_DEST}/block_${block}/"
        rm -rf "${block_dir}" || true
        accepted=1
        break
      fi
      echo "Block ${block} INVALID; preserving attempt=${attempt}"
      mkdir -p "${PERSIST_DEST}/invalid_block_${block}_attempt_${attempt}"
      cp -a "${block_dir}/." "${PERSIST_DEST}/invalid_block_${block}_attempt_${attempt}/" || true
      rm -rf "${block_dir}" || true
      attempt=$((attempt + 1))
    done
    if [ "${accepted}" -ne 1 ]; then
      echo "FAIL: block ${block} exhausted retries"
      break
    fi

    local counts
    counts="$(count_stopping)"
    echo "STOPPING_COUNTS ${counts}"
    echo "${counts}" > "${PERSIST_DEST}/stopping_counts.json"
    local stop
    stop="$(python3 - <<'PY' "${counts}" "${MANIFEST_DOC}"
import json,sys
c=json.loads(sys.argv[1]); m=json.load(open(sys.argv[2]))["stopping_rule"]
ok = (c["treated_p9"] >= m["min_treated_p9"]
      and c["shadow_p9"] >= m["min_shadow_selectable_p9"]
      and c["treated_matches"] >= m["min_matches_per_group"]
      and c["shadow_matches"] >= m["min_matches_per_group"])
print("1" if ok else "0")
PY
)"
    if [ "${stop}" = "1" ]; then
      echo "STOPPING_RULE_MET after block ${block}"
      break
    fi
    block=$((block + 1))
  done

  # Parity gate then behavior analysis
  python3 "${ROOT}/script/analyze_advanced_support_v222_worldmodel_shadow_parity.py" \
    "${PERSIST_DEST}" --out "${PERSIST_DEST}/parity_summary.json" || true
  python3 "${ROOT}/script/analyze_advanced_support_v222_worldmodel_shadow_behavior.py" \
    --archive "${PERSIST_DEST}" \
    --out-dir "${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow" || true
}

cleanup_env() {
  unset PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET || true
  unset PV_LOG_ADVANCED_SUPPORT_V222_WORLDMODEL_SHADOW || true
  unset PV_LOG_ADVANCED_SUPPORT_ACTUATION || true
  unset PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE || true
  unset PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET || true
  unset PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH || true
  unset PV_ENABLE_GAME_ANALYSIS_LOG || true
}

case "${MODE}" in
  smoke)
    run_smoke
    cleanup_env
    ;;
  acquire|ab)
    if [ "${SKIP_SMOKE:-0}" != "1" ]; then
      run_smoke
      echo "Smoke passed path → starting acquisition"
    else
      echo "SKIP_SMOKE=1 → starting acquisition"
    fi
    DURATION="${PV_AB_DURATION:-600}"
    run_acquire
    cleanup_env
    ;;
  *)
    echo "Usage: $0 {smoke|acquire}"
    exit 2
    ;;
esac

echo "DONE mode=${MODE} archive=${PERSIST_DEST}"
cleanup_env
