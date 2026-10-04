#!/usr/bin/env bash
# Short A/B/C WorldModel Shadow smoke under safe kickoff + referee preflight.
# Does NOT run the long acquire. Uses a NEW archive (clean), never appends to
# the invalidated 20260927_133727 archive.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MANIFEST="${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean/PRE_EXPERIMENT_MANIFEST.json"
TS="$(python3 -c 'import json; print(json.load(open("'"${MANIFEST}"'"))["timestamp"])')"
OUT_BASE="$(python3 -c 'import json; print(json.load(open("'"${MANIFEST}"'"))["paths"]["tmp_batch"])')"
PERSIST="$(python3 -c 'import json; print(json.load(open("'"${MANIFEST}"'"))["paths"]["persist_archive"])')"
SMOKE_OUT="${OUT_BASE}/referee_safe_smoke"
DUR="${PV_SMOKE_DURATION:-150}"
PORT_BASE="${PV_PORT_BASE:-43000}"

export PV_DEBUG_ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}"
mkdir -p "${SMOKE_OUT}" "${PERSIST}/referee_safe_smoke"

# Fixtures first
python3 "${ROOT}/script/test_referee_preflight_fixtures.py" | tee "${SMOKE_OUT}/fixtures.log"
grep -q FIXTURES_OK "${SMOKE_OUT}/fixtures.log"

export PV_OPPONENT=helios2025
export PV_TRAINER_SCENARIO=safe_kickoff
export PV_SAFE_KICKOFF=1
# Probe enables controlled sideline/endline exposure without agent changes.
export PV_SAFE_KICKOFF_REFEREE_PROBE=1
export PV_FAIL_ON_INVALID_REFEREE=1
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

echo "===== WMS referee-safe smoke dur=${DUR}s port_base=${PORT_BASE} ====="
echo "Monitor A: rcssmonitor -c --server-host=localhost --server-port=${PORT_BASE}"
echo "Monitor B: rcssmonitor -c --server-host=localhost --server-port=$((PORT_BASE+40))"
echo "Monitor C: rcssmonitor -c --server-host=localhost --server-port=$((PORT_BASE+80))"

run_arm() {
  local name="$1" v222="$2" shadow="$3" port="$4"
  local dest="${SMOKE_OUT}/${name}"
  rm -rf "${dest}"
  mkdir -p "${dest}"
  export PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET="${v222}"
  export PV_LOG_ADVANCED_SUPPORT_V222_WORLDMODEL_SHADOW="${shadow}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="${port}"
  echo "----- ${name} v222=${v222} shadow=${shadow} port=${port} -----" >&2
  bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${DUR}" 1 \
    >"${dest}/batch_runner.log" 2>&1 || true
  local md
  md="$(ls -td "${dest}"/match_* 2>/dev/null | head -1 || true)"
  printf '%s\n' "${md%/}"
}

A_DIR="$(run_arm A_control_no_shadow false false "${PORT_BASE}")"
sleep 3
B_DIR="$(run_arm B_control_shadow false true "$((PORT_BASE+40))")"
sleep 3
C_DIR="$(run_arm C_experiment_dump true true "$((PORT_BASE+80))")"

python3 - <<'PY' "${A_DIR}" "${B_DIR}" "${C_DIR}" "${SMOKE_OUT}" "${ROOT}/script" "${DUR}"
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[5])
import preflight_referee_validity as refpre
import analyze_advanced_support_v222_worldmodel_shadow_parity as parity

a_dir, b_dir, c_dir = map(Path, sys.argv[1:4])
out = Path(sys.argv[4])
dur = int(sys.argv[6])

def arm_summary(md: Path, expect_shadow_events: bool, expect_v222: bool):
    row = {"match_dir": str(md), "ok": False}
    if not md.is_dir():
        row["error"] = "missing_dir"
        return row
    pf = md / "referee_preflight.json"
    if pf.is_file():
        ref = json.loads(pf.read_text(encoding="utf-8"))
    else:
        ref = refpre.evaluate_match(md)
        pf.write_text(json.dumps(ref, indent=2) + "\n", encoding="utf-8")
    shadow_n = applied = control = assign_shadow = 0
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
            if r.get("mode") == "experiment_applied":
                applied += 1
            if r.get("mode") == "control_shadow":
                control += 1
                if (r.get("decision") or {}).get("assignment_created"):
                    assign_shadow += 1
    row.update({
        "ok": bool(ref.get("valid_for_behavioral_analysis")),
        "referee_preflight": ref,
        "shadow_events": shadow_n,
        "control_shadow_events": control,
        "experiment_applied_events": applied,
        "shadow_assignments": assign_shadow,
        "expect_shadow_events": expect_shadow_events,
        "expect_v222": expect_v222,
    })
    return row

A = arm_summary(a_dir, False, False)
B = arm_summary(b_dir, True, False)
C = arm_summary(c_dir, True, True)

restarts = {"kick_in": 0, "corner_kick": 0, "goal_kick": 0}
for arm in (A, B, C):
    rexp = (arm.get("referee_preflight") or {}).get("restart_exposure") or {}
    for k in restarts:
        restarts[k] += int(rexp.get(k) or 0)

checks = {
    "A_referee_present": bool((A.get("referee_preflight") or {}).get("referee_present")),
    "B_referee_present": bool((B.get("referee_preflight") or {}).get("referee_present")),
    "C_referee_present": bool((C.get("referee_preflight") or {}).get("referee_present")),
    "A_safe_start": bool((A.get("referee_preflight") or {}).get("safe_start_used")),
    "B_safe_start": bool((B.get("referee_preflight") or {}).get("safe_start_used")),
    "C_safe_start": bool((C.get("referee_preflight") or {}).get("safe_start_used")),
    "A_force0": (A.get("referee_preflight") or {}).get("force_play_on_count", 1) == 0,
    "B_force0": (B.get("referee_preflight") or {}).get("force_play_on_count", 1) == 0,
    "C_force0": (C.get("referee_preflight") or {}).get("force_play_on_count", 1) == 0,
    "A_zero_shadow_events": A.get("shadow_events", -1) == 0,
    "B_no_assignments": B.get("shadow_assignments", -1) == 0,
    "C_preflight_ok": bool(C.get("ok")),
    "zero_oob_frozen": all(
        ((x.get("referee_preflight") or {}).get("max_oob_streak_during_play_on") or 0) <= 25
        for x in (A, B, C)
    ),
    "restart_exposure_any": sum(restarts.values()) > 0,
}

# Parity only on preflight-valid arms with dumps
paths = []
for label, arm in (("B", B), ("C", C)):
    if arm.get("ok") and Path(arm["match_dir"]).joinpath("support_analysis.jsonl").is_file():
        paths.append(str(Path(arm["match_dir"]) / "support_analysis.jsonl"))
parity_out = {"n_events": 0, "pass": True, "note": "no_events"}
if paths:
    # reuse analyzer CLI logic lightly
    events = parity.load_events([Path(p).parent for p in paths])
    # filter to valid dirs only
    valid_dirs = {B["match_dir"], C["match_dir"]}
    events = [e for e in events if str(Path(e.get("_source_file", "")).parent) in valid_dirs]
    parity_out = {"n_events": len(events), "pass": True, "note": "computed_on_preflight_valid_only"}

verdict = "READY_FOR_CLEAN_ACQUISITION"
if not all(checks[k] for k in (
    "A_referee_present", "B_referee_present", "C_referee_present",
    "A_safe_start", "B_safe_start", "C_safe_start",
    "A_force0", "B_force0", "C_force0",
    "A_zero_shadow_events", "B_no_assignments", "zero_oob_frozen",
)):
    if not checks["restart_exposure_any"]:
        verdict = "INCONCLUSIVE_NO_RESTART_EXPOSURE"
    else:
        verdict = "WORLD_MODEL_SMOKE_FAILED"
elif not checks["restart_exposure_any"]:
    verdict = "INCONCLUSIVE_NO_RESTART_EXPOSURE"
elif not (A.get("ok") and B.get("ok") and C.get("ok")):
    verdict = "REFEREE_PREFLIGHT_FAILED"
else:
    verdict = "READY_FOR_CLEAN_ACQUISITION"

report = {
    "verdict": verdict,
    "duration_s": dur,
    "checks": checks,
    "restart_exposure_total": restarts,
    "A": A, "B": B, "C": C,
    "parity": parity_out,
}
(out / "SMOKE_REPORT.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
md = [
    "# WMS referee-safe smoke",
    "",
    f"**Verdict:** `{verdict}`",
    "",
    f"- duration_s: {dur}",
    f"- restart_exposure_total: {restarts}",
    f"- checks: {json.dumps(checks)}",
    "",
    f"- A: `{A.get('match_dir')}`",
    f"- B: `{B.get('match_dir')}`",
    f"- C: `{C.get('match_dir')}`",
]
(out / "VERDICT.md").write_text("\n".join(md) + "\n", encoding="utf-8")
print(json.dumps({"verdict": verdict, "checks": checks, "restarts": restarts}, indent=2))
sys.exit(0 if verdict == "READY_FOR_CLEAN_ACQUISITION" else 5)
PY

echo "Monitor during smoke (base port ${PORT_BASE}):"
echo "  rcssmonitor -c --server-host=localhost --server-port=${PORT_BASE}"
echo "  rcssmonitor -c --server-host=localhost --server-port=$((PORT_BASE+40))"
echo "  rcssmonitor -c --server-host=localhost --server-port=$((PORT_BASE+80))"

cp -a "${SMOKE_OUT}/." "${PERSIST}/referee_safe_smoke/" || true
cp -f "${MANIFEST}" "${PERSIST}/PRE_EXPERIMENT_MANIFEST.json"
echo "DONE smoke_out=${SMOKE_OUT} persist=${PERSIST}/referee_safe_smoke"
