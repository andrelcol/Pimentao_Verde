#!/usr/bin/env bash
# Smoke validation for safe_kickoff helper + referee FSM.
# Archive + verdict under /tmp/pv_debug/safe_kickoff_referee_<stamp>/
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="${PV_SAFE_KICKOFF_SMOKE_OUT:-/tmp/pv_debug/safe_kickoff_referee_${STAMP}}"
DUR="${PV_SMOKE_DURATION:-240}"
PORT="${PV_PORT_BASE:-42000}"
MAX_OOB="${PV_MAX_OOB_STREAK:-25}"

mkdir -p "${OUT}"
export PV_SAFE_KICKOFF_REFEREE_PROBE="${PV_SAFE_KICKOFF_REFEREE_PROBE:-1}"
export PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES="${PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES:-800}"

echo "===== safe_kickoff referee smoke dur=${DUR}s port=${PORT} out=${OUT} ====="
echo "Monitor: rcssmonitor --server-host=localhost --server-port=${PORT}"

# Unit fixtures first
python3 "${ROOT}/script/test_safe_kickoff_referee.py" \
  > "${OUT}/fixture_tests.log" 2>&1
echo "fixture_tests: OK (see ${OUT}/fixture_tests.log)"

DEST_LINE="$(
  bash "${ROOT}/script/run_safe_kickoff_match.sh" "${DUR}" "${PORT}" "${OUT}" 1 \
    | tee "${OUT}/runner.log" \
    | tail -n 1
)"
MATCH_DIR="${DEST_LINE}"
if [ ! -d "${MATCH_DIR}" ]; then
  # fallback: newest match_* under OUT
  MATCH_DIR="$(ls -td "${OUT}"/match_* 2>/dev/null | head -1 || true)"
fi
echo "MATCH_DIR=${MATCH_DIR}"

python3 "${ROOT}/script/analyze_safe_kickoff_referee.py" \
  "${MATCH_DIR}" \
  --max-oob-streak "${MAX_OOB}" \
  --out "${OUT}/analysis.json" \
  | tee "${OUT}/analysis_pretty.json"

python3 - <<'PY' "${OUT}" "${MATCH_DIR}" "${PORT}"
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
match = sys.argv[2]
port = sys.argv[3]
analysis = json.loads((out / "analysis.json").read_text(encoding="utf-8"))
verdict = analysis.get("verdict", "INCONCLUSIVE_NO_RESTART_EXPOSURE")
c = analysis.get("criteria", {})
md = []
md.append("# Safe kickoff referee smoke")
md.append("")
md.append(f"- match_dir: `{match}`")
md.append(f"- port: `{port}`")
md.append(f"- monitor: `rcssmonitor --server-host=localhost --server-port={port}`")
md.append(f"- first_play_on_cycle: `{analysis.get('first_play_on_cycle')}`")
md.append(f"- playmodes: `{analysis.get('playmodes')}`")
md.append(f"- max_oob_streak: `{analysis.get('max_oob_streak')}` (limit {analysis.get('max_oob_streak_allowed')})")
md.append(f"- kick_in: `{c.get('kick_in_restart')}` endline: `{c.get('endline_restart')}`")
md.append(f"- zero_force_play_on: `{c.get('zero_force_play_on_change_mode')}`")
md.append(f"- entered_play_on_normally: `{c.get('entered_play_on_normally')}`")
md.append("")
md.append(f"**Verdict:** `{verdict}`")
md.append("")
md.append("## Criteria")
for k, v in c.items():
    md.append(f"- {k}: `{v}`")
(out / "VERDICT.md").write_text("\n".join(md) + "\n", encoding="utf-8")
print("\n".join(md))
print("OUTDIR", out)
PY

echo "DONE out=${OUT}"
