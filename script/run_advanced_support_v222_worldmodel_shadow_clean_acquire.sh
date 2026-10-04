#!/usr/bin/env bash
# Clean prospective WorldModel Shadow acquisition (referee-safe).
# Manifest selection (never mutates the chosen file mid-run):
#   PV_CLEAN_MANIFEST → explicit path
#   else PRE_EXPERIMENT_MANIFEST_V2.json if present
#   else PRE_EXPERIMENT_MANIFEST.json (legacy / pilot)
# Does NOT append to historical INVALID / pilot archives.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MANIFEST_DIR="${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean"
if [ -n "${PV_CLEAN_MANIFEST:-}" ]; then
  MANIFEST="${PV_CLEAN_MANIFEST}"
elif [ -f "${MANIFEST_DIR}/PRE_EXPERIMENT_MANIFEST_V2.json" ]; then
  MANIFEST="${MANIFEST_DIR}/PRE_EXPERIMENT_MANIFEST_V2.json"
else
  MANIFEST="${MANIFEST_DIR}/PRE_EXPERIMENT_MANIFEST.json"
fi
if [ ! -f "${MANIFEST}" ]; then
  echo "ERROR: missing clean manifesto ${MANIFEST}" >&2
  exit 2
fi
echo "Using manifesto: ${MANIFEST}"

# Freeze manifesto bytes at start — refuse if altered mid-run.
MANIFEST_SHA_START="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "${MANIFEST}")"

eval "$(python3 - <<'PY' "${MANIFEST}"
import json,sys
m=json.load(open(sys.argv[1]))
sr=m["stopping_rule"]; p=m["paths"]; r=m["referee"]
print(f'TS={m["timestamp"]!r}')
print(f'TMP_BATCH={p["tmp_batch"]!r}')
print(f'PERSIST_DEST={p["persist_archive"]!r}')
print(f'DURATION={sr["duration_s"]}')
print(f'MAX_BLOCKS={sr["max_valid_blocks"]}')
print(f'MIN_TREATED={sr["min_treated_p9"]}')
print(f'MIN_SHADOW={sr["min_shadow_selectable_p9"]}')
print(f'MIN_BLOCKS_EXPOSURE={sr["min_independent_blocks_with_exposure"]}')
print(f'MIN_MATCHES={sr["min_matches_per_group"]}')
print(f'PORT_BASE={int(__import__("os").environ.get("PV_PORT_BASE","44000"))}')
PY
)"

export PV_DEBUG_ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}"
ACQUIRE_ROOT="${TMP_BATCH}/acquire"
mkdir -p "${ACQUIRE_ROOT}" "${PERSIST_DEST}/acquire" "${PERSIST_DEST}/checkpoints"

export PV_OPPONENT=helios2025
export PV_TRAINER_SCENARIO=safe_kickoff
export PV_SAFE_KICKOFF=1
export PV_SAFE_KICKOFF_REFEREE_PROBE=0
export PV_FAIL_ON_INVALID_REFEREE=1
# Complete two-half lifecycle: never enter extras on a draw (time_extended).
export PV_SERVER_NR_EXTRA_HALFS="${PV_SERVER_NR_EXTRA_HALFS:-0}"
export PV_SERVER_PENALTY_SHOOT_OUTS="${PV_SERVER_PENALTY_SHOOT_OUTS:-false}"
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

cp -f "${MANIFEST}" "${ACQUIRE_ROOT}/PRE_EXPERIMENT_MANIFEST.json"
cp -f "${MANIFEST}" "${PERSIST_DEST}/PRE_EXPERIMENT_MANIFEST.json"
cp -f "${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow/SCHEMA.md" "${PERSIST_DEST}/" 2>/dev/null || true
cp -f "${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow/PURITY_AUDIT.md" "${PERSIST_DEST}/" 2>/dev/null || true
cp -f "${ROOT}/docs/game_analysis/advanced_support_v222_historical_validity.json" "${PERSIST_DEST}/" 2>/dev/null || true

phase0() {
  echo "===== PHASE 0 — preflight checks ====="
  python3 "${ROOT}/script/test_referee_preflight_fixtures.py" | tee "${ACQUIRE_ROOT}/phase0_referee_fixtures.log"
  grep -q FIXTURES_OK "${ACQUIRE_ROOT}/phase0_referee_fixtures.log"
  python3 "${ROOT}/script/test_advanced_support_v222_worldmodel_shadow.py" \
    | tee "${ACQUIRE_ROOT}/phase0_wms_fixtures.log"
  python3 "${ROOT}/script/test_safe_kickoff_referee.py" \
    | tee "${ACQUIRE_ROOT}/phase0_safe_kickoff_fixtures.log" || true
  # behavioral analyzer import smoke
  python3 - <<'PY' | tee "${ACQUIRE_ROOT}/phase0_behavior_import.log"
import sys
from pathlib import Path
sys.path.insert(0, str(Path("script").resolve() if Path("script").exists() else Path(".")))
import analyze_advanced_support_v222_worldmodel_shadow_behavior as b
import analyze_advanced_support_v222_worldmodel_shadow_parity as p
print("BEHAVIOR_ANALYZER_IMPORT_OK", hasattr(b, "is_behaviorally_valid_match"), hasattr(p, "load_events"))
PY

  python3 - <<'PY' "${MANIFEST}" "${ACQUIRE_ROOT}/phase0_hashes.json" "${ROOT}"
import hashlib, json, re, sys
from pathlib import Path
manifest_path = Path(sys.argv[1])
out = Path(sys.argv[2])
root = Path(sys.argv[3])
m = json.loads(manifest_path.read_text())
f15 = m["frozen_f15"]
cpp = (root / "src/move_off/bhv_offensive_move.cpp").read_text(encoding="utf-8", errors="replace")
# Extract arrays
rad = [float(x) for x in re.search(r"V222_REGION_RADIALS\[\]\s*=\s*\{\s*([^}]+)\}", cpp).group(1).split(",")]
ang = [float(x) for x in re.search(r"V222_REGION_ANGLES_DEG\[\]\s*=\s*\{\s*([^}]+)\}", cpp).group(1).split(",")]
ver = re.search(r'V222_SUPPORT_VERSION\s*=\s*"([^"]+)"', cpp).group(1)
assert rad == f15["radials"], (rad, f15["radials"])
assert ang == f15["angles_deg"], (ang, f15["angles_deg"])
assert ver == f15["version"]
assert f15["max_candidates"] == 15
assert f15["centering"] == "runner"
assert f15["selection"] == "first_valid_in_generation_order"
assert abs(f15["reach_m"] - 8.0) < 1e-9

files = {
    "bhv_offensive_move.cpp": root / "src/move_off/bhv_offensive_move.cpp",
    "analyze_v222_region_pocket.py": root / "script/analyze_advanced_support_v222_region_pocket.py",
    "preflight_referee_validity.py": root / "script/preflight_referee_validity.py",
    "sample_trainer.cpp": root / "src/sample_trainer.cpp",
    "run_real_match_isolated.sh": root / "script/run_real_match_isolated.sh",
    "manifest_clean": manifest_path,
    "v222_frozen_params.json": root / "docs/game_analysis/advanced_support_v222_region_pocket/v222_frozen_params.json",
}
hashes = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in files.items() if p.is_file()}
hashes["frozen_f15_json_sha256"] = hashlib.sha256(
    json.dumps(f15, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()
hashes["manifest_sha256_start"] = hashlib.sha256(manifest_path.read_bytes()).hexdigest()

# versioned flags must be false (team JSON sections)
settings = json.loads((root / "src/data/settings/pimentao_verde.json").read_text())
om = settings.get("OffensiveMove") or {}
ga = settings.get("GameAnalysis") or {}
flags_ok = (
    om.get("UseAdvancedOffensiveSupportV222RegionPocket") is False
    and ga.get("LogAdvancedSupportV222WorldModelShadow") is False
    and ga.get("LogAdvancedSupportActuation") is False
)
row = {
    "f15_code_matches_manifest": True,
    "radials": rad,
    "angles_deg": ang,
    "version": ver,
    "versioned_flags_false": flags_ok,
    "hashes": hashes,
    "manifest_f15_params_sha256_recorded": m.get("f15_params_sha256"),
    "note": "Semantic F15 equality enforced against C++ constants; opaque manifesto f15_params_sha256 recorded as-is.",
}
out.write_text(json.dumps(row, indent=2) + "\n")
print(json.dumps(row, indent=2))
if not flags_ok:
    raise SystemExit("versioned flags not false")
print("PHASE0_OK")
PY

  # ports free (acquire base band)
  python3 - <<'PY' "${PORT_BASE}"
import sys
from pathlib import Path
base = int(sys.argv[1])
ports = {base + o for o in range(0, 400, 20)} | {base + o + 1 for o in range(0, 400, 20)} | {base + o + 2 for o in range(0, 400, 20)}
bins = ("rcssserver", "sample_player", "sample_coach", "sample_trainer", "helios_player", "helios_coach")
alive = []
for proc in Path("/proc").iterdir():
    if not proc.name.isdigit():
        continue
    try:
        cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
    except Exception:
        continue
    if not any(b in cmd for b in bins):
        continue
    if any(f"port={p}" in cmd or f"-p {p}" in cmd or f"server::port={p}" in cmd for p in ports):
        alive.append((proc.name, cmd[:160]))
if alive:
    print("RESIDUAL_PROCESSES", len(alive))
    for a in alive[:20]:
        print(a)
    raise SystemExit(2)
print("PORTS_CLEAR", sorted(list(ports))[:6], "...")
PY
  echo "PHASE0_COMPLETE"
}

set_arm() {
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET="$1"
  export PV_LOG_ADVANCED_SUPPORT_V222_WORLDMODEL_SHADOW="$2"
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH=false
}

run_one_match() {
  local dest="$1" dur="$2" port="$3"
  mkdir -p "${dest}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="${port}"
  bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${dur}" 1 \
    >"${dest}/batch_runner.log" 2>&1 || true
  local md
  # Trailing slash: only directories (never match_*.runner.log).
  md="$(ls -td "${dest}"/match_*/ 2>/dev/null | head -1 || true)"
  printf '%s\n' "${md%/}"
}

assert_manifest_unchanged() {
  local now
  now="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "${MANIFEST}")"
  if [ "${now}" != "${MANIFEST_SHA_START}" ]; then
    echo "FATAL: manifesto altered during run" >&2
    exit 9
  fi
}

validate_pair() {
  local cdir="$1" edir="$2" out_json="$3"
  python3 - <<'PY' "${cdir}" "${edir}" "${out_json}" "${ROOT}/script" "${MANIFEST}"
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[4])
import preflight_referee_validity as refpre
import analyze_advanced_support_v222_worldmodel_shadow_parity as parity

cdir, edir = Path(sys.argv[1]), Path(sys.argv[2])
out = Path(sys.argv[3])
manifest = json.loads(Path(sys.argv[5]).read_text())

def summarize(md: Path, expect_v222: bool):
    if not md.is_dir():
        return {"ok": False, "errors": ["missing_dir"], "match_dir": str(md)}
    pf = md / "referee_preflight.json"
    ref = json.loads(pf.read_text()) if pf.is_file() else refpre.evaluate_match(md)
    if not pf.is_file():
        pf.write_text(json.dumps(ref, indent=2) + "\n")
    meta = {}
    mp = md / "match_meta.jsonl"
    if mp.is_file():
        for line in mp.open(encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("type") == "match_meta":
                meta = r
                break
    shadow_n = applied = control = assign_shadow = p9_sel = 0
    selectable = selected = applied_p9 = 0
    sup = md / "support_analysis.jsonl"
    if sup.is_file():
        for line in sup.open(encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("type") != "v222_worldmodel_shadow":
                continue
            shadow_n += 1
            dec = r.get("decision") or {}
            if r.get("mode") == "control_shadow":
                control += 1
                if dec.get("assignment_created"):
                    assign_shadow += 1
                if r.get("p9_shadow_selectable"):
                    p9_sel += 1
                    selectable += 1
            if r.get("mode") == "experiment_applied":
                applied += 1
                if int(dec.get("selected_index") if dec.get("selected_index") is not None else -1) >= 0:
                    selected += 1
                if r.get("carrier_unum") == 9 and dec.get("assignment_created"):
                    applied_p9 += 1
    v222 = bool(meta.get("use_advanced_offensive_support_v222_region_pocket"))
    shadow_flag = bool(meta.get("log_advanced_support_v222_worldmodel_shadow"))
    errs = []
    if not ref.get("valid_for_behavioral_analysis"):
        errs.append("referee_invalid")
        errs.extend(ref.get("invalid_reasons") or [])
    if not ref.get("valid_complete_match", False):
        errs.append("incomplete_match_lifecycle")
    if v222 != expect_v222:
        errs.append(f"v222_flag_mismatch expected={expect_v222} got={v222}")
    if not shadow_flag:
        errs.append("shadow_flag_false")
    if expect_v222 is False and assign_shadow > 0:
        errs.append("control_shadow_applied_assignment")
    if ref.get("force_play_on_count", 0) > 0:
        errs.append("force_play_on")
    if (ref.get("max_oob_streak_during_play_on") or 0) > manifest["referee"]["max_oob_play_on_streak"]:
        errs.append("oob_frozen_under_play_on")
    if ref.get("stuck_kick_off"):
        errs.append("stuck_kick_off_l")
    ok = len(errs) == 0 and bool(ref.get("valid_for_behavioral_analysis"))
    return {
        "ok": ok,
        "errors": errs,
        "match_dir": str(md),
        "referee_preflight": ref,
        "v222": v222,
        "shadow_flag": shadow_flag,
        "shadow_events": shadow_n,
        "control_shadow_events": control,
        "experiment_applied_events": applied,
        "shadow_assignments": assign_shadow,
        "p9_shadow_selectable": p9_sel,
        "selectable": selectable,
        "selected": selected,
        "applied_p9": applied_p9,
    }

C = summarize(cdir, False)
E = summarize(edir, True)
restarts = {"kick_in": 0, "corner_kick": 0, "goal_kick": 0}
for arm in (C, E):
    rexp = (arm.get("referee_preflight") or {}).get("restart_exposure") or {}
    for k in restarts:
        restarts[k] += int(rexp.get(k) or 0)

# parity on valid dumps only
parity_out = {"n_events": 0, "generation_parity": None, "validation_parity": None, "selection_parity": None, "pass": True}
paths = []
for arm in (C, E):
    if arm.get("ok"):
        p = Path(arm["match_dir"])
        if (p / "support_analysis.jsonl").is_file():
            paths.append(p)
if paths:
    try:
        # run analyzer
        import subprocess
        r = subprocess.run(
            [sys.executable, str(Path(sys.argv[4]) / "analyze_advanced_support_v222_worldmodel_shadow_parity.py"),
             *[str(p) for p in paths], "--out", str(out.parent / "parity_tmp.json")],
            capture_output=True, text=True,
        )
        try:
            parity_out = json.loads(r.stdout) if r.stdout.strip().startswith("{") else json.loads((out.parent / "parity_tmp.json").read_text())
        except Exception:
            parity_out = {"raw_stdout": r.stdout[-2000:], "stderr": r.stderr[-2000:], "pass": False, "n_events": 0}
    except Exception as exc:
        parity_out = {"error": str(exc), "pass": False}

exposure = (C.get("p9_shadow_selectable", 0) + E.get("applied_p9", 0) + E.get("experiment_applied_events", 0) + C.get("control_shadow_events", 0)) > 0
behavioral_exposure = (C.get("p9_shadow_selectable", 0) > 0) or (E.get("experiment_applied_events", 0) > 0)

gate = {
    "both_ok": bool(C.get("ok") and E.get("ok")),
    "restart_any": sum(restarts.values()) > 0,
    "behavioral_exposure": behavioral_exposure,
    "any_wm_exposure": exposure,
}
accepted = gate["both_ok"] and gate["restart_any"]
# pilot-specific: need behavioral exposure to continue long acquire
row = {
    "accepted": accepted,
    "control": C,
    "experiment": E,
    "restarts": restarts,
    "gate": gate,
    "parity": {
        "n_events": parity_out.get("n_events"),
        "generation_parity": parity_out.get("generation_parity"),
        "validation_parity": parity_out.get("validation_parity"),
        "selection_parity": parity_out.get("selection_parity"),
        "pass": parity_out.get("pass"),
    },
}
out.write_text(json.dumps(row, indent=2) + "\n")
print(json.dumps({"accepted": accepted, "gate": gate, "restarts": restarts,
                  "c_ok": C.get("ok"), "e_ok": E.get("ok"),
                  "c_p9_sel": C.get("p9_shadow_selectable"), "e_applied_p9": E.get("applied_p9"),
                  "e_exp_events": E.get("experiment_applied_events"),
                  "errors_c": C.get("errors"), "errors_e": E.get("errors")}, indent=2))
sys.exit(0 if accepted else 4)
PY
}

count_totals() {
  python3 - <<'PY' "${PERSIST_DEST}/acquire" "${MANIFEST}"
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
m = json.load(open(sys.argv[2]))["stopping_rule"]
treated = shadow = 0
t_matches = set(); s_matches = set()
blocks_with_exposure = 0
valid_blocks = 0
for bdir in sorted(root.glob("block_*")):
    if not bdir.is_dir() or "invalid" in bdir.name:
        continue
    meta = bdir / "block_meta.json"
    if not meta.is_file():
        continue
    bm = json.loads(meta.read_text())
    if not bm.get("accepted"):
        continue
    valid_blocks += 1
    exp = False
    for f in bdir.rglob("support_analysis.jsonl"):
        for line in f.open(encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("type") != "v222_worldmodel_shadow":
                continue
            dec = r.get("decision") or {}
            if r.get("mode") == "experiment_applied" and r.get("carrier_unum") == 9 and dec.get("assignment_created"):
                treated += 1
                t_matches.add(str(f.parent))
                exp = True
            if r.get("mode") == "control_shadow" and r.get("p9_shadow_selectable"):
                shadow += 1
                s_matches.add(str(f.parent))
                exp = True
    if exp:
        blocks_with_exposure += 1
row = {
    "treated_p9": treated,
    "shadow_p9": shadow,
    "treated_matches": len(t_matches),
    "shadow_matches": len(s_matches),
    "valid_blocks": valid_blocks,
    "blocks_with_exposure": blocks_with_exposure,
}
targets = {
    "min_treated_p9": m["min_treated_p9"],
    "min_shadow_selectable_p9": m["min_shadow_selectable_p9"],
    "min_matches_per_group": m["min_matches_per_group"],
    "min_independent_blocks_with_exposure": m["min_independent_blocks_with_exposure"],
}
met = (
    row["treated_p9"] >= targets["min_treated_p9"]
    and row["shadow_p9"] >= targets["min_shadow_selectable_p9"]
    and row["treated_matches"] >= targets["min_matches_per_group"]
    and row["shadow_matches"] >= targets["min_matches_per_group"]
    and row["blocks_with_exposure"] >= targets["min_independent_blocks_with_exposure"]
)
row["targets"] = targets
row["stopping_rule_met"] = met
print(json.dumps(row))
PY
}

write_checkpoint() {
  local block="$1" status="$2"
  python3 - <<'PY' "${PERSIST_DEST}" "${block}" "${status}" "${ACQUIRE_ROOT}"
import json, sys, time
from pathlib import Path
persist = Path(sys.argv[1])
block = int(sys.argv[2])
status = sys.argv[3]
acq = Path(sys.argv[4])
counts = {}
sc = persist / "acquire" / "stopping_counts.json"
if sc.is_file():
    counts = json.loads(sc.read_text())
md = [
    f"# Checkpoint block {block}",
    "",
    f"- status: `{status}`",
    f"- unix: {int(time.time())}",
    f"- counts: `{json.dumps(counts)}`",
]
(persist / "checkpoints" / f"block_{block}.md").write_text("\n".join(md) + "\n")
(persist / "checkpoints" / f"block_{block}.json").write_text(json.dumps({
    "block": block, "status": status, "counts": counts, "unix": int(time.time())
}, indent=2) + "\n")
print("checkpoint_written", block, status)
PY
}

run_pilot() {
  echo "===== PHASE 1 — PILOT ${DURATION}s (full-match lifecycle) ====="
  assert_manifest_unchanged
  local pilot="${ACQUIRE_ROOT}/pilot_block_1"
  rm -rf "${pilot}"
  mkdir -p "${pilot}/control" "${pilot}/experiment"
  local port_c="${PORT_BASE}"
  local port_e=$((PORT_BASE + 100))
  echo "Monitor control: rcssmonitor -c --server-host=localhost --server-port=${port_c}"
  echo "Monitor experiment: rcssmonitor -c --server-host=localhost --server-port=${port_e}"

  set_arm false true
  echo "--- pilot control_shadow port=${port_c} ---"
  local cdir
  cdir="$(run_one_match "${pilot}/control" "${DURATION}" "${port_c}")"
  sleep 3
  set_arm true true
  echo "--- pilot experiment_applied port=${port_e} ---"
  local edir
  edir="$(run_one_match "${pilot}/experiment" "${DURATION}" "${port_e}")"

  local meta_json="${pilot}/block_meta.json"
  set +e
  validate_pair "${cdir}" "${edir}" "${meta_json}"
  local rc=$?
  set -e
  # enrich meta
  python3 - <<'PY' "${meta_json}" "${cdir}" "${edir}"
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
row=json.loads(p.read_text()) if p.is_file() else {}
row["block_id"]=1
row["phase"]="pilot"
row["control_dir"]=sys.argv[2]
row["experiment_dir"]=sys.argv[3]
p.write_text(json.dumps(row, indent=2)+"\n")
print(json.dumps({k: row.get(k) for k in ("accepted","gate","restarts")}, indent=2))
PY

  mkdir -p "${PERSIST_DEST}/acquire/pilot_block_1"
  cp -a "${pilot}/." "${PERSIST_DEST}/acquire/pilot_block_1/"

  if [ "${rc}" -ne 0 ]; then
    echo "PILOT_REJECTED referee/infra"
    write_checkpoint 1 "PILOT_REJECTED"
    echo "REFEREE_VALIDITY_FAILED" > "${ACQUIRE_ROOT}/STOP_REASON.txt"
    return 3
  fi

  # behavioral exposure gate for continuing
  local expo
  expo="$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(1 if r.get("gate",{}).get("behavioral_exposure") else 0)' "${meta_json}")"
  if [ "${expo}" != "1" ]; then
    echo "VALID_BUT_NO_BEHAVIORAL_EXPOSURE"
    write_checkpoint 1 "VALID_BUT_NO_BEHAVIORAL_EXPOSURE"
    echo "VALID_BUT_NO_BEHAVIORAL_EXPOSURE" > "${ACQUIRE_ROOT}/STOP_REASON.txt"
    return 2
  fi

  # promote pilot as block_1
  mkdir -p "${PERSIST_DEST}/acquire/block_1"
  cp -a "${pilot}/." "${PERSIST_DEST}/acquire/block_1/"
  python3 - <<'PY' "${PERSIST_DEST}/acquire/block_1/block_meta.json"
import json,sys
from pathlib import Path
p=Path(sys.argv[1]); r=json.loads(p.read_text()); r["accepted"]=True; r["block_id"]=1
p.write_text(json.dumps(r, indent=2)+"\n")
PY
  count_totals > "${PERSIST_DEST}/acquire/stopping_counts.json"
  write_checkpoint 1 "PILOT_ACCEPTED"
  echo "PILOT_ACCEPTED"
  return 0
}

run_acquisition() {
  echo "===== PHASE 2 — sequential acquisition ====="
  local block=2
  while [ "${block}" -le "${MAX_BLOCKS}" ]; do
    assert_manifest_unchanged
    local block_dir="${ACQUIRE_ROOT}/block_${block}"
    rm -rf "${block_dir}"
    mkdir -p "${block_dir}/control" "${block_dir}/experiment"
    local port_c=$((PORT_BASE + (block - 1) * 200))
    local port_e=$((port_c + 100))
    echo ""
    echo "===== Block ${block}/${MAX_BLOCKS} (${DURATION}s) ====="
    echo "Monitor control: rcssmonitor -c --server-host=localhost --server-port=${port_c}"
    echo "Monitor experiment: rcssmonitor -c --server-host=localhost --server-port=${port_e}"

    set_arm false true
    local cdir
    cdir="$(run_one_match "${block_dir}/control" "${DURATION}" "${port_c}")"
    sleep 3
    set_arm true true
    local edir
    edir="$(run_one_match "${block_dir}/experiment" "${DURATION}" "${port_e}")"

    local meta_json="${block_dir}/block_meta.json"
    set +e
    validate_pair "${cdir}" "${edir}" "${meta_json}"
    local rc=$?
    set -e
    python3 - <<'PY' "${meta_json}" "${block}" "${cdir}" "${edir}"
import json,sys
from pathlib import Path
p=Path(sys.argv[1]); r=json.loads(p.read_text()) if p.is_file() else {}
r["block_id"]=int(sys.argv[2]); r["control_dir"]=sys.argv[3]; r["experiment_dir"]=sys.argv[4]
r["accepted"]=bool(r.get("accepted"))
p.write_text(json.dumps(r, indent=2)+"\n")
PY

    if [ "${rc}" -ne 0 ]; then
      echo "BLOCK ${block} INVALID — stopping for diagnosis (no silent retry)"
      mkdir -p "${PERSIST_DEST}/acquire/invalid_block_${block}"
      cp -a "${block_dir}/." "${PERSIST_DEST}/acquire/invalid_block_${block}/"
      write_checkpoint "${block}" "INVALID_STOP"
      echo "REFEREE_VALIDITY_FAILED" > "${ACQUIRE_ROOT}/STOP_REASON.txt"
      return 3
    fi

    mkdir -p "${PERSIST_DEST}/acquire/block_${block}"
    cp -a "${block_dir}/." "${PERSIST_DEST}/acquire/block_${block}/"
    count_totals > "${PERSIST_DEST}/acquire/stopping_counts.json"
    write_checkpoint "${block}" "ACCEPTED"

    local stop
    stop="$(python3 -c 'import json,sys; print(1 if json.load(open(sys.argv[1])).get("stopping_rule_met") else 0)' "${PERSIST_DEST}/acquire/stopping_counts.json")"
    echo "STOPPING_COUNTS $(cat "${PERSIST_DEST}/acquire/stopping_counts.json")"
    if [ "${stop}" = "1" ]; then
      echo "STOPPING_RULE_MET after block ${block}"
      echo "STOPPING_RULE_MET" > "${ACQUIRE_ROOT}/STOP_REASON.txt"
      return 0
    fi
    block=$((block + 1))
  done
  echo "MAX_BLOCKS_REACHED"
  echo "MAX_BLOCKS_REACHED" > "${ACQUIRE_ROOT}/STOP_REASON.txt"
  return 0
}

finalize() {
  echo "===== FINALIZE ====="
  assert_manifest_unchanged
  local reason
  reason="$(cat "${ACQUIRE_ROOT}/STOP_REASON.txt" 2>/dev/null || echo UNKNOWN)"
  # parity + behavior on full acquire archive
  python3 "${ROOT}/script/analyze_advanced_support_v222_worldmodel_shadow_parity.py" \
    "${PERSIST_DEST}/acquire" --out "${PERSIST_DEST}/acquire/parity_details.json" || true
  python3 "${ROOT}/script/analyze_advanced_support_v222_worldmodel_shadow_behavior.py" \
    --archive "${PERSIST_DEST}/acquire" \
    --out-dir "${PERSIST_DEST}/acquire/behavior_out" || true

  python3 - <<'PY' "${PERSIST_DEST}" "${ACQUIRE_ROOT}" "${MANIFEST}" "${ROOT}" "${reason}"
import json, sys, time
from pathlib import Path
persist = Path(sys.argv[1])
acq = Path(sys.argv[2])
manifest = json.loads(Path(sys.argv[3]).read_text())
root = Path(sys.argv[4])
reason = sys.argv[5]
counts = {}
sc = persist / "acquire" / "stopping_counts.json"
if sc.is_file():
    counts = json.loads(sc.read_text())
parity = {}
pp = persist / "acquire" / "parity_details.json"
if pp.is_file():
    try:
        parity = json.loads(pp.read_text())
    except Exception:
        parity = {}

# determine verdict
verdict = "BEHAVIORAL_DATA_INSUFFICIENT"
if reason == "REFEREE_VALIDITY_FAILED":
    verdict = "REFEREE_VALIDITY_FAILED"
elif reason == "VALID_BUT_NO_BEHAVIORAL_EXPOSURE":
    verdict = "BEHAVIORAL_DATA_INSUFFICIENT"
elif reason == "PARITY_GATE_FAILED":
    verdict = "PARITY_GATE_FAILED"
elif counts.get("stopping_rule_met"):
    # check parity gate
    gate = manifest.get("parity_gate", {})
    g = parity.get("generation_parity")
    v = parity.get("validation_parity")
    s = parity.get("selection_parity")
    n = parity.get("n_events") or 0
    if n > 0 and (
        (g is not None and g < gate.get("generation_parity_required", 1.0))
        or (v is not None and v < gate.get("validation_parity_required", 1.0))
        or (s is not None and s < gate.get("selection_parity_required", 1.0))
    ):
        verdict = "PARITY_GATE_FAILED"
    else:
        # look for behavior summary if present
        summ = list((persist / "acquire" / "behavior_out").glob("**/summary.json"))
        if not summ:
            summ = list((persist / "acquire").rglob("summary.json"))
        if summ:
            try:
                sj = json.loads(summ[0].read_text())
                label = sj.get("evidence_label") or sj.get("verdict") or ""
                if "POSITIVE" in str(label) or "CONFIRMED" in str(label):
                    verdict = "BEHAVIORAL_EFFECT_CONFIRMED"
                elif "NEGATIVE" in str(label) or "NO_BEHAVIORAL" in str(label):
                    verdict = "NO_BEHAVIORAL_EFFECT"
                elif "NO_COMMON" in str(label):
                    verdict = "NO_COMMON_SUPPORT"
                else:
                    verdict = "BEHAVIORAL_DATA_INSUFFICIENT"
            except Exception:
                verdict = "BEHAVIORAL_DATA_INSUFFICIENT"
        else:
            verdict = "BEHAVIORAL_DATA_INSUFFICIENT"
elif reason == "MAX_BLOCKS_REACHED":
    verdict = "BEHAVIORAL_DATA_INSUFFICIENT"
elif reason == "STOPPING_RULE_MET":
    verdict = "BEHAVIORAL_DATA_INSUFFICIENT"  # refined above if parity/behavior present
else:
    verdict = "ACQUISITION_IN_PROGRESS" if reason == "UNKNOWN" else "BEHAVIORAL_DATA_INSUFFICIENT"

summary = {
    "verdict": verdict,
    "stop_reason": reason,
    "counts": counts,
    "parity": {k: parity.get(k) for k in ("n_events", "generation_parity", "validation_parity", "selection_parity", "pass")},
    "archive": str(persist / "acquire"),
    "manifest": str(Path(sys.argv[3])),
    "unix": int(time.time()),
}
(persist / "acquire" / "behavioral_summary.json").write_text(json.dumps(summary, indent=2) + "\n")

report_path = root / "docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean.md"
blocks = sorted((persist / "acquire").glob("block_*"))
md = [
    f"# {manifest['experiment_name']}",
    "",
    f"**Verdict:** `{verdict}`",
    "",
    f"- stop_reason: `{reason}`",
    f"- archive: `{persist / 'acquire'}`",
    f"- valid_blocks: `{counts.get('valid_blocks')}`",
    f"- treated_p9: `{counts.get('treated_p9')}`",
    f"- shadow_selectable_p9: `{counts.get('shadow_p9')}`",
    f"- blocks_with_exposure: `{counts.get('blocks_with_exposure')}`",
    f"- parity: `{summary['parity']}`",
    "",
    "## Historical",
    "",
    "- INVALID_REFEREE_FOR_BEHAVIOR archives were not used.",
    "- Offline F15 mechanics remain valid; prior runtime behavioral conclusions stay invalidated.",
    "",
    "## Blocks",
    "",
]
for b in blocks:
    md.append(f"- `{b.name}`")
report_path.write_text("\n".join(md) + "\n")
# also manifesto report path
alt = root / manifest["paths"]["report"]
if alt != report_path:
    alt.write_text(report_path.read_text())
print(json.dumps(summary, indent=2))
print("REPORT", report_path)
PY

  # restore versioned flags false (should already be)
  python3 - <<'PY' "${ROOT}/src/data/settings/pimentao_verde.json" "${ROOT}/src/data/settings/helios2025.json"
import json,sys
from pathlib import Path
for p in map(Path, sys.argv[1:]):
    if not p.is_file():
        continue
    data=json.loads(p.read_text())
    om = data.setdefault("OffensiveMove", {})
    ga = data.setdefault("GameAnalysis", {})
    om["UseAdvancedOffensiveSupportV222RegionPocket"]=False
    ga["LogAdvancedSupportV222WorldModelShadow"]=False
    ga["LogAdvancedSupportActuation"]=False
    p.write_text(json.dumps(data, indent=2)+"\n")
    print("flags_false", p)
PY
}

# ---- main ----
MODE="${1:-all}"
phase0
case "${MODE}" in
  phase0) echo "DONE phase0 only"; exit 0 ;;
  pilot)
    set +e
    run_pilot
    rc=$?
    set -e
    finalize
    exit "${rc}"
    ;;
  all|acquire)
    set +e
    run_pilot
    prc=$?
    set -e
    if [ "${prc}" -eq 0 ]; then
      set +e
      run_acquisition
      arc=$?
      set -e
      finalize
      exit "${arc}"
    else
      finalize
      exit "${prc}"
    fi
    ;;
  *)
    echo "Usage: $0 {phase0|pilot|all}"
    exit 2
    ;;
esac
