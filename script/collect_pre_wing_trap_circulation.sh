#!/usr/bin/env bash
# Wrapper — delegates to wing_trap_recycle_choice_score collector.
# Usage: ./script/collect_pre_wing_trap_circulation.sh [target_traps] [max_matches] [duration_sec]

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec "${ROOT}/script/run_wing_trap_recycle_choice_score_collect.sh" "$@"
