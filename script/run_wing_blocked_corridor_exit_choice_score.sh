#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARCHIVE_DIR="${PV_ARCHIVE_DIR:-/tmp/pv_debug/batch_runs/wing_blocked_corridor_exit_choice_score_$(date +%Y%m%d)}"
export PV_OPPONENT="${PV_OPPONENT:-helios2025}"
cd "${ROOT}/build" && cmake --build . -j"$(nproc)"
export PV_ARCHIVE_DIR="${ARCHIVE_DIR}"
"${ROOT}/script/run_real_match_batch.sh" 3 300
echo "Archive: ${ARCHIVE_DIR}"
python3 "${ROOT}/script/analyze_wing_blocked_corridor_exit_choice_score.py" "${ARCHIVE_DIR}"
