#!/usr/bin/env bash
# Infrastructure smoke: full match lifecycle under safe_kickoff.
# Uses runtime-only short half_time (does NOT touch versioned server configs).
# Never uses force_play_on / change_mode play_on.
#
# Env:
#   PV_LIFECYCLE_SMOKE_OUT   archive root
#   PV_PORT_BASE            default 45200
#   PV_SERVER_HALF_TIME     default 25  (raw seconds → ~250 cycles/half)
#   PV_SMOKE_DURATION       wall seconds for short half smoke (default 180)
#   PV_REAL_DURATION        wall seconds for default-half validation (default 750)
#   PV_SKIP_REAL_DURATION=1 skip the long default-half confirmation match

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="${PV_LIFECYCLE_SMOKE_OUT:-/tmp/pv_debug/safe_full_match_lifecycle_${STAMP}}"
PORT_BASE="${PV_PORT_BASE:-45200}"
SHORT_HALF="${PV_SERVER_HALF_TIME:-25}"
SHORT_DUR="${PV_SMOKE_DURATION:-180}"
REAL_DUR="${PV_REAL_DURATION:-750}"
mkdir -p "${OUT}/short_half" "${OUT}/real_duration"

echo "===== FIXTURES ====="
python3 "${ROOT}/script/test_referee_preflight_fixtures.py" | tee "${OUT}/fixtures_preflight.log"
python3 "${ROOT}/script/test_safe_kickoff_referee.py" | tee "${OUT}/fixtures_safe_kickoff.log" || true

echo "===== SHORT HALF SMOKE half_time=${SHORT_HALF} duration=${SHORT_DUR}s port=${PORT_BASE} ====="
export PV_TRAINER_SCENARIO=safe_kickoff
export PV_SAFE_KICKOFF_REFEREE_PROBE="${PV_SAFE_KICKOFF_REFEREE_PROBE:-1}"
export PV_SERVER_HALF_TIME="${SHORT_HALF}"
export PV_SERVER_NR_EXTRA_HALFS="${PV_SERVER_NR_EXTRA_HALFS:-0}"
export PV_SERVER_PENALTY_SHOOT_OUTS="${PV_SERVER_PENALTY_SHOOT_OUTS:-false}"

SHORT_DEST="$(
  bash "${ROOT}/script/run_safe_kickoff_match.sh" \
    "${SHORT_DUR}" "${PORT_BASE}" "${OUT}/short_half" 1 \
    | tee "${OUT}/short_half/runner.log" \
    | tail -n 1
)"
echo "SHORT_DEST=${SHORT_DEST}"

python3 "${ROOT}/script/preflight_referee_validity.py" "${SHORT_DEST}" \
  --out "${SHORT_DEST}/referee_preflight.json" \
  | tee "${OUT}/short_half/preflight.json"

python3 - <<'PY' "${SHORT_DEST}" "${OUT}/short_half/verdict.json"
import json, sys
from pathlib import Path
pre = json.loads(Path(sys.argv[1], "referee_preflight.json").read_text())
life = pre.get("lifecycle", pre)
ok = (
    pre.get("referee_present") is True
    and pre.get("force_play_on_count", 1) == 0
    and int(life.get("start_command_count", 0)) == 2
    and life.get("first_half_started_legally")
    and life.get("second_half_started_legally")
    and life.get("both_halves_have_play_on")
    and life.get("halftime_observed")
    and life.get("normal_time_over_observed")
    and life.get("valid_complete_match")
    and pre.get("valid_for_behavioral_analysis")
)
reasons = list(pre.get("invalid_reasons") or [])
if int(life.get("start_command_count", 0)) > 2:
    verdict = "START_COMMAND_DUPLICATED"
elif not life.get("second_half_started_legally"):
    verdict = "SECOND_HALF_START_FAILED"
elif not life.get("normal_time_over_observed"):
    verdict = "NORMAL_TIME_OVER_NOT_OBSERVED"
elif ok:
    verdict = "SAFE_FULL_MATCH_LIFECYCLE_VALIDATED"
else:
    verdict = "INCONCLUSIVE"
    if reasons:
        verdict = "INCONCLUSIVE"
out = {
    "verdict": verdict,
    "ok": ok,
    "match_dir": sys.argv[1],
    "preflight": pre,
}
Path(sys.argv[2]).write_text(json.dumps(out, indent=2) + "\n")
print("SHORT_VERDICT", verdict)
raise SystemExit(0 if ok else 1)
PY
SHORT_OK=$?

REAL_OK=0
if [ "${PV_SKIP_REAL_DURATION:-0}" != "1" ] && [ "${SHORT_OK}" -eq 0 ]; then
  echo "===== REAL DURATION CONFIRMATION duration=${REAL_DUR}s (default half_time) port=$((PORT_BASE + 40)) ====="
  unset PV_SERVER_HALF_TIME || true
  export PV_SERVER_NR_EXTRA_HALFS=0
  export PV_SERVER_PENALTY_SHOOT_OUTS=false
  export PV_SAFE_KICKOFF_REFEREE_PROBE=0
  REAL_DEST="$(
    bash "${ROOT}/script/run_safe_kickoff_match.sh" \
      "${REAL_DUR}" "$((PORT_BASE + 40))" "${OUT}/real_duration" 1 \
      | tee "${OUT}/real_duration/runner.log" \
      | tail -n 1
  )"
  echo "REAL_DEST=${REAL_DEST}"
  python3 "${ROOT}/script/preflight_referee_validity.py" "${REAL_DEST}" \
    --out "${REAL_DEST}/referee_preflight.json" \
    | tee "${OUT}/real_duration/preflight.json"
  python3 - <<'PY' "${REAL_DEST}" "${OUT}/real_duration/verdict.json"
import json, sys
from pathlib import Path
pre = json.loads(Path(sys.argv[1], "referee_preflight.json").read_text())
life = pre.get("lifecycle", pre)
ok = bool(pre.get("valid_complete_match") and pre.get("valid_for_behavioral_analysis"))
if int(life.get("start_command_count", 0)) > 2:
    verdict = "START_COMMAND_DUPLICATED"
elif not life.get("second_half_started_legally"):
    verdict = "SECOND_HALF_START_FAILED"
elif not life.get("normal_time_over_observed"):
    verdict = "NORMAL_TIME_OVER_NOT_OBSERVED"
elif ok:
    verdict = "SAFE_FULL_MATCH_LIFECYCLE_VALIDATED"
else:
    verdict = "INCONCLUSIVE"
out = {"verdict": verdict, "ok": ok, "match_dir": sys.argv[1], "preflight": pre}
Path(sys.argv[2]).write_text(json.dumps(out, indent=2) + "\n")
print("REAL_VERDICT", verdict)
raise SystemExit(0 if ok else 1)
PY
  REAL_OK=$?
fi

python3 - <<'PY' "${OUT}" "${SHORT_OK}" "${REAL_OK}"
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
short_ok = int(sys.argv[2]) == 0
real_ok = int(sys.argv[3]) == 0
short = {}
real = {}
sp = out / "short_half" / "verdict.json"
rp = out / "real_duration" / "verdict.json"
if sp.is_file():
    short = json.loads(sp.read_text())
if rp.is_file():
    real = json.loads(rp.read_text())
if short_ok and (real_ok or not rp.is_file()):
    verdict = "SAFE_FULL_MATCH_LIFECYCLE_VALIDATED"
elif short.get("verdict") in {
    "SECOND_HALF_START_FAILED",
    "START_COMMAND_DUPLICATED",
    "NORMAL_TIME_OVER_NOT_OBSERVED",
}:
    verdict = short["verdict"]
elif real.get("verdict") in {
    "SECOND_HALF_START_FAILED",
    "START_COMMAND_DUPLICATED",
    "NORMAL_TIME_OVER_NOT_OBSERVED",
}:
    verdict = real["verdict"]
else:
    verdict = "INCONCLUSIVE"
summary = {
    "verdict": verdict,
    "archive": str(out),
    "short_half": short,
    "real_duration": real,
}
(out / "SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary, indent=2))
print("FINAL_VERDICT", verdict)
raise SystemExit(0 if verdict == "SAFE_FULL_MATCH_LIFECYCLE_VALIDATED" else 1)
PY
