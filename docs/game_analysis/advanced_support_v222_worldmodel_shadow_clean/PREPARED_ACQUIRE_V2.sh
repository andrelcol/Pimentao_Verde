#!/usr/bin/env bash
# Prepared clean acquire (V2) — DO NOT run unless explicitly requested.
# Uses PRE_EXPERIMENT_MANIFEST_V2.json and a fresh archive; never appends …_182427.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "${ROOT}"
export PV_DEBUG_ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}"
export PV_PORT_BASE="${PV_PORT_BASE:-45500}"
export PV_CLEAN_MANIFEST="${ROOT}/docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean/PRE_EXPERIMENT_MANIFEST_V2.json"
export PV_SERVER_NR_EXTRA_HALFS=0
export PV_SERVER_PENALTY_SHOOT_OUTS=false
export PV_SERVER_GOLDEN_GOAL=false
exec bash "${ROOT}/script/run_advanced_support_v222_worldmodel_shadow_clean_acquire.sh" all
