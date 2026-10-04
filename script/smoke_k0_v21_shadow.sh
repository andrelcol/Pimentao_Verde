#!/usr/bin/env bash
# K0 V2.1 shadow smoke — audited rcssserver pin required.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOC="${ROOT}/docs/game_analysis/p9_pressure_relief_touch_v2_1"
TS="$(date +%Y%m%d_%H%M%S)"
OUT_BASE="${OUT_BASE:-/tmp/pv_debug/batch_runs/k0_v21_shadow_smoke_${TS}}"
PERSIST="${HOME}/Desktop/pv_debug_archives/k0_v21_shadow_smoke_${TS}"
mkdir -p "${OUT_BASE}" "${PERSIST}" "${DOC}"

EXPECTED_SHA="e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9"
DEFAULT_BIN="${ROOT}/tools/rcssserver-19-audited/bin/rcssserver"
export PV_RCSSSERVER_BIN="${PV_RCSSSERVER_BIN:-${DEFAULT_BIN}}"
export PV_K0_V21_SMOKE_DUR="${PV_K0_V21_SMOKE_DUR:-75}"
export PV_K0_V21_SMOKE_MATCHES="${PV_K0_V21_SMOKE_MATCHES:-2}"

python3 - <<PY | tee "${OUT_BASE}/server_pin.log"
import hashlib, json, os, subprocess, pathlib
bin_path = os.environ["PV_RCSSSERVER_BIN"]
real = str(pathlib.Path(bin_path).resolve())
assert not real.endswith("/usr/local/bin/rcssserver"), "refuse global binary"
sha = hashlib.sha256(pathlib.Path(real).read_bytes()).hexdigest()
ver = subprocess.run([real, "--version"], capture_output=True, text=True)
ver_line = (ver.stdout or ver.stderr).strip().splitlines()[0]
expected = "${EXPECTED_SHA}"
ok = sha == expected
manifest = {
  "document": "SERVER_RUNTIME_PIN",
  "PV_RCSSSERVER_BIN": bin_path,
  "realpath": real,
  "sha256": sha,
  "expected_sha256": expected,
  "version": ver_line,
  "match": ok,
  "source_commit": "ce870013f2c6",
  "verdict": "SERVER_PIN_OK" if ok else "K0_V2_1_SERVER_PIN_FAILED",
}
pathlib.Path("${DOC}/SERVER_RUNTIME_PIN.json").write_text(json.dumps(manifest, indent=2)+"\n")
print(json.dumps(manifest, indent=2))
raise SystemExit(0 if ok else 1)
PY

"${ROOT}/build/src/k0_v21_fixtures" | tee "${OUT_BASE}/fixtures.log"
grep -q FIXTURES_OK "${OUT_BASE}/fixtures.log"

python3 "${ROOT}/script/k0_v21_historical_parity.py" | tee "${OUT_BASE}/historical_parity.log"

python3 "${ROOT}/script/k0_v21_shadow_smoke_run.py" --out "${OUT_BASE}" 2>&1 | tee "${OUT_BASE}/smoke_run.log"
python3 "${ROOT}/script/analyze_k0_v21_shadow_smoke.py" --archive "${OUT_BASE}" 2>&1 | tee "${OUT_BASE}/analyze.log"

# Persist archive
cp -a "${OUT_BASE}/." "${PERSIST}/" || true
echo "SMOKE_DONE out=${OUT_BASE} persist=${PERSIST}"
