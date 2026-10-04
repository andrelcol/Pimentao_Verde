#!/usr/bin/env bash
# Run one isolated real match on its own ports/runtime copy for parallel batches.
# Usage: ./script/run_real_match_isolated.sh <duration_seconds> <server_port> <archive_dir> <match_index>

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEAM_SRC="${ROOT}/build/src"
TITAS_DIR="${TITAS_DIR:-/home/andrelcol/Downloads/TitasDaRobotica-20260422T011357Z-3-001/TitasDaRobotica}"
HELIOS_DIR="${HELIOS_DIR:-/home/andrelcol/Downloads/HELIOS2025}"
OPPONENT="${PV_OPPONENT:-helios2025}"

DURATION="${1:?duration_seconds}"
PORT="${2:?server_port}"
ARCHIVE_DIR="${3:?archive_dir}"
MATCH_INDEX="${4:?match_index}"

RUN_ID="match_${MATCH_INDEX}_port_${PORT}"
RUNTIME_BASE="/tmp/pv_parallel_runtime"
DEBUG_ROOT="/tmp/pv_parallel_debug/${RUN_ID}"
LOG_ROOT="/tmp/pv_parallel_logs/${RUN_ID}"
RUNTIME_DIR="${RUNTIME_BASE}/${RUN_ID}"
OPPONENT_RUNTIME_BASE="/tmp/pv_parallel_opponent"
OPPONENT_RUNTIME_DIR=""
OPPONENT_PROFILE_JSON="${RUNTIME_DIR}/data/settings/titas_v2.json"
OPPONENT_NAME="TitasDaRobotica"
OPPONENT_LOG="${LOG_ROOT}/opponent.log"
OPPONENT_START_CMD=""
PID_FILE="${LOG_ROOT}/captured_pids.txt"
SERVER_PID=""
declare -a CHILD_PIDS=()

record_pid() {
  local pid="$1"
  local tag="$2"
  if [ -n "${pid}" ]; then
    CHILD_PIDS+=("${pid}")
    mkdir -p "${LOG_ROOT}"
    echo "${pid} ${tag}" >> "${PID_FILE}"
  fi
}

harvest_port_pids() {
  # Scan /proc for known binaries bound to this match's ports (no pkill/pgrep).
  python3 - <<'PY' "${PORT}" "${PID_FILE}"
import sys
from pathlib import Path
port = int(sys.argv[1])
pid_file = Path(sys.argv[2])
pid_file.parent.mkdir(parents=True, exist_ok=True)
want = ("helios_player", "helios_coach", "sample_player", "sample_coach",
        "sample_trainer", "rcssserver")
tokens = (f"-p {port}", f"-p {port+1}", f"-p {port+2}",
          f"server::port={port}", f"port={port}", f"port : {port}")
seen = set()
if pid_file.is_file():
    for line in pid_file.read_text(encoding="utf-8").splitlines():
        if line.strip():
            seen.add(line.split()[0])
new = []
for proc in Path("/proc").iterdir():
    if not proc.name.isdigit():
        continue
    try:
        cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
    except (OSError, PermissionError):
        continue
    if not any(b in cmd for b in want):
        continue
    if not any(t in cmd for t in tokens):
        if "rcssserver" in cmd and f"server::port={port}" not in cmd:
            continue
        if "rcssserver" not in cmd:
            continue
    if proc.name in seen:
        continue
    tag = next((b for b in want if b in cmd), "agent")
    new.append(f"{proc.name} {tag}_harvest")
    seen.add(proc.name)
if new:
    with pid_file.open("a", encoding="utf-8") as f:
        f.write("\n".join(new) + "\n")
PY
  CHILD_PIDS=()
  if [ -f "${PID_FILE}" ]; then
    while read -r pid tag; do
      [ -n "${pid:-}" ] || continue
      CHILD_PIDS+=("${pid}")
    done < "${PID_FILE}"
  fi
}

agents_listening_on_port() {
  python3 - <<'PY' "${PORT}"
import sys
from pathlib import Path
port = sys.argv[1]
tokens = (f"-p {port}", f"port={port}", f"port : {port}")
bins = ("helios_player", "helios_coach")
n = 0
for proc in Path("/proc").iterdir():
    if not proc.name.isdigit():
        continue
    try:
        cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
    except (OSError, PermissionError):
        continue
    if any(b in cmd for b in bins) and any(t in cmd for t in tokens):
        n += 1
print(n)
PY
}

cleanup() {
  local pid
  harvest_port_pids || true
  for pid in "${CHILD_PIDS[@]:-}"; do
    if [ -n "${pid}" ] && [ -d "/proc/${pid}" ]; then
      kill "${pid}" 2>/dev/null || true
    fi
  done
  sleep 1
  for pid in "${CHILD_PIDS[@]:-}"; do
    if [ -n "${pid}" ] && [ -d "/proc/${pid}" ]; then
      kill -9 "${pid}" 2>/dev/null || true
    fi
  done
}

trap cleanup EXIT INT TERM

rm -rf "${RUNTIME_DIR}" "${DEBUG_ROOT}" "${LOG_ROOT}"
mkdir -p "${ARCHIVE_DIR}" "${DEBUG_ROOT}" "${LOG_ROOT}" "${RUNTIME_BASE}" "${OPPONENT_RUNTIME_BASE}"
: > "${PID_FILE}"
cp -a "${TEAM_SRC}" "${RUNTIME_DIR}"
rm -f "${RUNTIME_DIR}"/*.rcg "${RUNTIME_DIR}"/*.rcl "${RUNTIME_DIR}"/*.rcg.gz "${RUNTIME_DIR}"/*.rcl.gz

TEAM_SETTINGS_FILE="${PV_TEAM_SETTINGS:-pimentao_verde.json}"
TEAM_SETTINGS_SRC="${ROOT}/src/data/settings/${TEAM_SETTINGS_FILE}"
TEAM_SETTINGS_PATCH_PATH="${RUNTIME_DIR}/data/settings/pimentao_verde.json"
SKIP_OPPONENT_SETTINGS_OVERRIDE=0

if [ ! -f "${TEAM_SETTINGS_SRC}" ]; then
  echo "ERRO: PV_TEAM_SETTINGS not found: ${TEAM_SETTINGS_SRC}" 1>&2
  exit 1
fi

if [ "${TEAM_SETTINGS_FILE}" != "pimentao_verde.json" ]; then
  cp -a "${TEAM_SETTINGS_SRC}" "${RUNTIME_DIR}/data/settings/${TEAM_SETTINGS_FILE}"
  TEAM_SETTINGS_PATCH_PATH="${RUNTIME_DIR}/data/settings/${TEAM_SETTINGS_FILE}"
  SKIP_OPPONENT_SETTINGS_OVERRIDE=1
  echo "Team profile: ${TEAM_SETTINGS_FILE} (opponent settings override disabled)"
fi

case "${OPPONENT}" in
  helios|helios2025|HELIOS2025)
    if [ ! -x "${HELIOS_DIR}/start.sh" ] || [ ! -x "${HELIOS_DIR}/start" ]; then
      echo "ERRO: HELIOS start launcher not found: ${HELIOS_DIR}" 1>&2
      exit 1
    fi
    OPPONENT_NAME="HELIOS2025"
    OPPONENT_PROFILE_JSON="${RUNTIME_DIR}/data/settings/helios2025.json"
    OPPONENT_RUNTIME_DIR="${OPPONENT_RUNTIME_BASE}/${RUN_ID}_helios"
    rm -rf "${OPPONENT_RUNTIME_DIR}"
    cp -a "${HELIOS_DIR}" "${OPPONENT_RUNTIME_DIR}"
    python3 - "${OPPONENT_RUNTIME_DIR}/start" "${OPPONENT_RUNTIME_DIR}/player.conf" "${PORT}" <<'PY'
import pathlib
import sys

start_path = pathlib.Path(sys.argv[1])
player_conf = pathlib.Path(sys.argv[2])
port = sys.argv[3]

start_text = start_path.read_text(encoding="utf-8")
start_text = start_text.replace("port=6000", f"port={port}", 1)
start_path.write_text(start_text, encoding="utf-8")

conf_text = player_conf.read_text(encoding="utf-8")
conf_text = conf_text.replace("port : 6000", f"port : {port}", 1)
player_conf.write_text(conf_text, encoding="utf-8")
PY
    OPPONENT_START_CMD="cd \"${OPPONENT_RUNTIME_DIR}\" && ./start.sh"
    ;;
  titas|titasdarobotica|TitasDaRobotica)
    if [ ! -x "${TITAS_DIR}/start.sh" ]; then
      echo "ERRO: Titas start.sh not found: ${TITAS_DIR}" 1>&2
      exit 1
    fi
    OPPONENT_NAME="TitasDaRobotica"
    OPPONENT_PROFILE_JSON="${RUNTIME_DIR}/data/settings/titas_v2.json"
    OPPONENT_START_CMD="cd \"${TITAS_DIR}\" && ./start.sh -h localhost -p \"${PORT}\""
    ;;
  *)
    echo "ERRO: unsupported PV_OPPONENT='${OPPONENT}'" 1>&2
    exit 1
    ;;
esac

# Runtime-only teams.conf remap so patched JSON is actually loaded.
# Does not modify src/data/settings/teams.conf in the working tree.
# Player Setting::SetTeamName loads our team then optionally overrides with
# the opponent key — both must point at the files this script patches.
python3 - "${RUNTIME_DIR}/data/settings/teams.conf" \
  "${TEAM_SETTINGS_FILE}" \
  "${OPPONENT_NAME}" \
  "${SKIP_OPPONENT_SETTINGS_OVERRIDE}" <<'PY'
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
team_file = sys.argv[2]
opponent_name = sys.argv[3]
skip_opponent = sys.argv[4].strip() in {"1", "true", "yes", "on"}

with path.open(encoding="utf-8") as f:
    data = json.load(f)

for team_name in ("Rinobot-Team", "Pimentao_Verde"):
    data[team_name] = f"data/settings/{team_file}"

if skip_opponent:
    for opponent_key in ("HELIOS2025", "HELIOS2022", "HELIOS2023"):
        data.pop(opponent_key, None)
elif opponent_name == "HELIOS2025":
    data["HELIOS2025"] = "data/settings/helios2025.json"
elif opponent_name == "TitasDaRobotica":
    data["TitasDaRobotica"] = "data/settings/titas_v2.json"

with path.open("w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
    f.write("\n")
print(
    f"Runtime teams.conf: Rinobot-Team->data/settings/{team_file}"
    f" opponent={opponent_name} skip_override={skip_opponent}"
)
PY

export PV_PATCH_SKIP_OPPONENT="${SKIP_OPPONENT_SETTINGS_OVERRIDE}"

python3 - "${TEAM_SETTINGS_PATCH_PATH}" "${OPPONENT_PROFILE_JSON}" "${DEBUG_ROOT}" <<'PY'
import json
import os
import sys

pv_path, opponent_path, debug_root = sys.argv[1:4]

def as_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}

def maybe_float(name: str):
    value = os.environ.get(name)
    return None if value is None else float(value)

def patch_json(path: str) -> None:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    strategy = data.setdefault("Strategy", {})
    if "PV_FORMATION" in os.environ:
        strategy["Formation"] = os.environ["PV_FORMATION"]

    ga = data.setdefault("GameAnalysis", {})
    ga["EnableGameAnalysisLog"] = True
    ga["GameAnalysisLogDir"] = debug_root
    ga.setdefault("GameAnalysisLogFullMode", False)
    ga.setdefault("GameAnalysisSnapshotInterval", 50)
    ga.setdefault("GameAnalysisTopNCandidates", 5)
    if "PV_P9_U10_PASS_EXECUTION_AUDIT" in os.environ:
        ga["P9U10PassExecutionAudit"] = as_bool("PV_P9_U10_PASS_EXECUTION_AUDIT", False)
    if "PV_ENABLE_U10_SECOND_LINE_RUNNER_PROBE" in os.environ:
        ga["EnableU10SecondLineRunnerProbe"] = as_bool(
            "PV_ENABLE_U10_SECOND_LINE_RUNNER_PROBE", False
        )
    if "PV_LOG_ADVANCED_SUPPORT_ACTUATION" in os.environ:
        ga["LogAdvancedSupportActuation"] = as_bool(
            "PV_LOG_ADVANCED_SUPPORT_ACTUATION", False
        )
    if "PV_LOG_ADVANCED_SUPPORT_V222_WORLDMODEL_SHADOW" in os.environ:
        ga["LogAdvancedSupportV222WorldModelShadow"] = as_bool(
            "PV_LOG_ADVANCED_SUPPORT_V222_WORLDMODEL_SHADOW", False
        )
    if "PV_LOG_C3_HYBRID_SHADOW" in os.environ:
        ga["LogC3HybridShadow"] = as_bool("PV_LOG_C3_HYBRID_SHADOW", False)
    if "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_SHADOW" in os.environ:
        ga["LogP9PressureReliefTouchK0Shadow"] = as_bool(
            "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_SHADOW", False
        )
    if "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V21_SHADOW" in os.environ:
        ga["LogP9PressureReliefTouchK0V21Shadow"] = as_bool(
            "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V21_SHADOW", False
        )
    if "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_SHADOW" in os.environ:
        ga["LogP9PressureReliefTouchK0V212Shadow"] = as_bool(
            "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_SHADOW", False
        )
    if "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_ACTUATION" in os.environ:
        ga["LogP9PressureReliefTouchK0Actuation"] = as_bool(
            "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_ACTUATION", False
        )
    if "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_ACTUATION" in os.environ:
        ga["LogP9PressureReliefTouchK0V212Actuation"] = as_bool(
            "PV_LOG_P9_PRESSURE_RELIEF_TOUCH_K0_V212_ACTUATION", False
        )
    if "PV_LOG_V222_POSSESSION_TRIAL" in os.environ:
        ga["LogV222PossessionTrial"] = as_bool("PV_LOG_V222_POSSESSION_TRIAL", False)
    if "PV_LOG_FINALISTS_ATTACK_INSPIRED_PROBE" in os.environ:
        ga["LogFinalistsAttackInspiredProbe"] = as_bool(
            "PV_LOG_FINALISTS_ATTACK_INSPIRED_PROBE", False
        )
    if "PV_LOG_P9_PASS_VS_DRIBBLE_PARETO_SHADOW" in os.environ:
        ga["LogP9PassVsDribbleParetoShadow"] = as_bool(
            "PV_LOG_P9_PASS_VS_DRIBBLE_PARETO_SHADOW", False
        )
    if "PV_V222_TRIAL_PLAN_PATH" in os.environ:
        ga["V222PossessionTrialPlanPath"] = os.environ["PV_V222_TRIAL_PLAN_PATH"]
    if "PV_V222_TRIAL_LEDGER_PATH" in os.environ:
        ga["V222PossessionTrialLedgerPath"] = os.environ["PV_V222_TRIAL_LEDGER_PATH"]
    if "PV_V222_TRIAL_RUN_ID" in os.environ:
        ga["V222PossessionTrialRunId"] = os.environ["PV_V222_TRIAL_RUN_ID"]
    if "PV_K0_V212_PILOT_PLAN_PATH" in os.environ:
        ga["K0V212PilotPlanPath"] = os.environ["PV_K0_V212_PILOT_PLAN_PATH"]
    if "PV_K0_V212_PILOT_LEDGER_PATH" in os.environ:
        ga["K0V212PilotLedgerPath"] = os.environ["PV_K0_V212_PILOT_LEDGER_PATH"]
    if "PV_K0_V212_PILOT_RUN_ID" in os.environ:
        ga["K0V212PilotRunId"] = os.environ["PV_K0_V212_PILOT_RUN_ID"]

    chain = data.setdefault("ChainAction", {})
    offensive = data.setdefault("OffensiveMove", {})
    if "PV_USE_SMART_SHOOT" in os.environ:
        chain["UseSmartShoot"] = as_bool("PV_USE_SMART_SHOOT", True)
    if "PV_CENTER_INSIDE_SELECTION_PREFERENCE" in os.environ:
        chain["UseCenterInsideSelectionPreference"] = as_bool(
            "PV_CENTER_INSIDE_SELECTION_PREFERENCE", False
        )
    if "PV_TIEBREAK_ENABLE" in os.environ:
        chain["UseCentralLaneRawBestTieBreak"] = as_bool("PV_TIEBREAK_ENABLE", False)
    if "PV_TIEBREAK_MARGIN" in os.environ:
        chain["CentralLaneRawBestScoreMargin"] = float(os.environ["PV_TIEBREAK_MARGIN"])
    if "PV_TIEBREAK_MAX_ABS_Y" in os.environ:
        chain["CentralLaneRawBestMaxAbsY"] = float(os.environ["PV_TIEBREAK_MAX_ABS_Y"])
    if "PV_TIEBREAK_ALLOW_HALFSPACE" in os.environ:
        chain["CentralLaneRawBestAllowHalfSpace"] = as_bool("PV_TIEBREAK_ALLOW_HALFSPACE", True)
    if "PV_TIEBREAK_APPLY_TO_PASS" in os.environ:
        chain["CentralLaneRawBestApplyToPass"] = as_bool("PV_TIEBREAK_APPLY_TO_PASS", True)
    if "PV_TIEBREAK_APPLY_TO_DRIBBLE" in os.environ:
        chain["CentralLaneRawBestApplyToDribble"] = as_bool("PV_TIEBREAK_APPLY_TO_DRIBBLE", True)
    if "PV_CENTRALITY_REWARD_ENABLE" in os.environ:
        chain["UseCentralityRewardEvaluator"] = as_bool("PV_CENTRALITY_REWARD_ENABLE", False)
    if "PV_CENTRALITY_REWARD_MAX_BONUS" in os.environ:
        chain["CentralityRewardMaxBonus"] = float(os.environ["PV_CENTRALITY_REWARD_MAX_BONUS"])
    if "PV_CENTRALITY_REWARD_START_X" in os.environ:
        chain["CentralityRewardStartX"] = float(os.environ["PV_CENTRALITY_REWARD_START_X"])
    if "PV_CENTRALITY_REWARD_MAX_ABS_Y" in os.environ:
        chain["CentralityRewardMaxAbsY"] = float(os.environ["PV_CENTRALITY_REWARD_MAX_ABS_Y"])
    if "PV_CENTRALITY_REWARD_TARGET_ABS_Y" in os.environ:
        chain["CentralityRewardTargetAbsY"] = float(os.environ["PV_CENTRALITY_REWARD_TARGET_ABS_Y"])
    if "PV_CENTRALITY_REWARD_APPLY_TO_PASS" in os.environ:
        chain["CentralityRewardApplyToPass"] = as_bool("PV_CENTRALITY_REWARD_APPLY_TO_PASS", True)
    if "PV_CENTRALITY_REWARD_APPLY_TO_DRIBBLE" in os.environ:
        chain["CentralityRewardApplyToDribble"] = as_bool("PV_CENTRALITY_REWARD_APPLY_TO_DRIBBLE", True)
    if "PV_APPROACH_CENTRAL_REWARD_ENABLE" in os.environ:
        chain["UseApproachCentralLaneReward"] = as_bool("PV_APPROACH_CENTRAL_REWARD_ENABLE", False)
    if "PV_APPROACH_CENTRAL_REWARD_BONUS" in os.environ:
        chain["ApproachCentralLaneRewardBonus"] = float(os.environ["PV_APPROACH_CENTRAL_REWARD_BONUS"])
    if "PV_APPROACH_CENTRAL_REWARD_MIN_SELF_X" in os.environ:
        chain["ApproachCentralLaneRewardMinSelfX"] = float(os.environ["PV_APPROACH_CENTRAL_REWARD_MIN_SELF_X"])
    if "PV_APPROACH_CENTRAL_REWARD_MIN_TARGET_X" in os.environ:
        chain["ApproachCentralLaneRewardMinTargetX"] = float(os.environ["PV_APPROACH_CENTRAL_REWARD_MIN_TARGET_X"])
    if "PV_APPROACH_CENTRAL_REWARD_APPLY_TO_PASS" in os.environ:
        chain["ApproachCentralLaneRewardApplyToPass"] = as_bool("PV_APPROACH_CENTRAL_REWARD_APPLY_TO_PASS", True)
    if "PV_APPROACH_CENTRAL_REWARD_APPLY_TO_DRIBBLE" in os.environ:
        chain["ApproachCentralLaneRewardApplyToDribble"] = as_bool("PV_APPROACH_CENTRAL_REWARD_APPLY_TO_DRIBBLE", True)
    if "PV_APPROACH_CENTRAL_REWARD_ALLOW_CENTER" in os.environ:
        chain["ApproachCentralLaneRewardAllowCenter"] = as_bool("PV_APPROACH_CENTRAL_REWARD_ALLOW_CENTER", True)
    if "PV_APPROACH_CENTRAL_REWARD_ALLOW_HALFSPACE" in os.environ:
        chain["ApproachCentralLaneRewardAllowHalfSpace"] = as_bool("PV_APPROACH_CENTRAL_REWARD_ALLOW_HALFSPACE", True)
    if "PV_LINE_BREAK_PASS_PREFERENCE_ENABLE" in os.environ:
        chain["UseLineBreakPassPreference"] = as_bool("PV_LINE_BREAK_PASS_PREFERENCE_ENABLE", False)
    if "PV_LINE_BREAK_PASS_PREFERENCE_MARGIN" in os.environ:
        chain["LineBreakPassPreferenceScoreMargin"] = float(os.environ["PV_LINE_BREAK_PASS_PREFERENCE_MARGIN"])
    if "PV_LINE_BREAK_PASS_PREFERENCE_MIN_CARRIER_X" in os.environ:
        chain["LineBreakPassPreferenceMinCarrierX"] = float(os.environ["PV_LINE_BREAK_PASS_PREFERENCE_MIN_CARRIER_X"])
    if "PV_LINE_BREAK_PASS_PREFERENCE_MIN_TARGET_X_GAIN" in os.environ:
        chain["LineBreakPassPreferenceMinTargetXGain"] = float(os.environ["PV_LINE_BREAK_PASS_PREFERENCE_MIN_TARGET_X_GAIN"])
    if "PV_LINE_BREAK_PASS_PREFERENCE_MAX_MARK_DIST" in os.environ:
        chain["LineBreakPassPreferenceMaxReceiverMarkDist"] = float(os.environ["PV_LINE_BREAK_PASS_PREFERENCE_MAX_MARK_DIST"])
    if "PV_LINE_BREAK_PASS_PREFERENCE_ALLOW_HALFSPACE" in os.environ:
        chain["LineBreakPassPreferenceAllowHalfSpace"] = as_bool("PV_LINE_BREAK_PASS_PREFERENCE_ALLOW_HALFSPACE", True)
    if "PV_LINE_BREAK_PASS_PREFERENCE_ALLOW_CENTER" in os.environ:
        chain["LineBreakPassPreferenceAllowCenter"] = as_bool("PV_LINE_BREAK_PASS_PREFERENCE_ALLOW_CENTER", True)
    if "PV_LINE_BREAK_PASS_PREFERENCE_DRY_RUN" in os.environ:
        chain["LineBreakPassPreferenceDryRun"] = as_bool("PV_LINE_BREAK_PASS_PREFERENCE_DRY_RUN", False)
    if "PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE" in os.environ:
        chain["UseProgressivePassTierBonus"] = as_bool("PV_PROGRESSIVE_PASS_TIER_BONUS_ENABLE", False)
    if "PV_PROGRESSIVE_PASS_TIER2_BONUS" in os.environ:
        chain["ProgressivePassTier2Bonus"] = float(os.environ["PV_PROGRESSIVE_PASS_TIER2_BONUS"])
    if "PV_PROGRESSIVE_PASS_TIER3_BONUS" in os.environ:
        chain["ProgressivePassTier3Bonus"] = float(os.environ["PV_PROGRESSIVE_PASS_TIER3_BONUS"])
    if "PV_PROGRESSIVE_PASS_TIER4_BONUS" in os.environ:
        chain["ProgressivePassTier4Bonus"] = float(os.environ["PV_PROGRESSIVE_PASS_TIER4_BONUS"])
    if "PV_PROGRESSIVE_PASS_APPLY_ONLY_SELECTED_TIER_LOW" in os.environ:
        chain["ProgressivePassBonusApplyOnlyWhenSelectedTierLow"] = as_bool("PV_PROGRESSIVE_PASS_APPLY_ONLY_SELECTED_TIER_LOW", True)
    if "PV_PROGRESSIVE_PASS_MIN_INTERCEPT_MARGIN" in os.environ:
        chain["ProgressivePassBonusMinInterceptMargin"] = float(os.environ["PV_PROGRESSIVE_PASS_MIN_INTERCEPT_MARGIN"])
    if "PV_PROGRESSIVE_PASS_MAX_SCORE_GAP" in os.environ:
        chain["ProgressivePassBonusMaxScoreGap"] = float(os.environ["PV_PROGRESSIVE_PASS_MAX_SCORE_GAP"])
    if "PV_PROGRESSIVE_PASS_ALLOW_MEDIUM_RISK" in os.environ:
        chain["ProgressivePassBonusAllowMediumRisk"] = as_bool("PV_PROGRESSIVE_PASS_ALLOW_MEDIUM_RISK", True)
    if "PV_PROGRESSIVE_PASS_ALLOW_HIGH_RISK" in os.environ:
        chain["ProgressivePassBonusAllowHighRisk"] = as_bool("PV_PROGRESSIVE_PASS_ALLOW_HIGH_RISK", False)
    if "PV_GOAL_TERMINAL_RESCORE" in os.environ:
        chain["UseGoalTerminalRescore"] = as_bool("PV_GOAL_TERMINAL_RESCORE", False)
    if "PV_CHAIN_PLANNED_SECOND_STEP_SHOOT" in os.environ:
        chain["UseChainPlannedSecondStepShoot"] = as_bool("PV_CHAIN_PLANNED_SECOND_STEP_SHOOT", False)
    if "PV_CHAIN_PLANNED_SHOOT_MAX_WAIT" in os.environ:
        chain["ChainPlannedShootMaxWaitCycles"] = int(os.environ["PV_CHAIN_PLANNED_SHOOT_MAX_WAIT"])
    if "PV_CHAIN_PLANNED_SHOOT_REQUIRE_KICKABLE" in os.environ:
        chain["ChainPlannedShootRequireKickable"] = as_bool("PV_CHAIN_PLANNED_SHOOT_REQUIRE_KICKABLE", True)
    if "PV_CHAIN_PLANNED_SHOOT_REQUIRE_SMART_VALID" in os.environ:
        chain["ChainPlannedShootRequireSmartShootValid"] = as_bool("PV_CHAIN_PLANNED_SHOOT_REQUIRE_SMART_VALID", True)
    if "PV_CHAIN_PLANNED_SHOOT_REQUIRE_COURSES" in os.environ:
        chain["ChainPlannedShootRequireCoursesPushed"] = as_bool("PV_CHAIN_PLANNED_SHOOT_REQUIRE_COURSES", True)
    if "PV_CHAIN_PLANNED_SHOOT_RELEASE_ON_ZERO" in os.environ:
        chain["ChainPlannedShootReleaseOnCoursesZero"] = as_bool("PV_CHAIN_PLANNED_SHOOT_RELEASE_ON_ZERO", True)
    if "PV_CHAIN_PLANNED_SHOOT_KEEPALIVE_ON_ZERO" in os.environ:
        chain["ChainPlannedShootKeepAliveOnCoursesZero"] = as_bool("PV_CHAIN_PLANNED_SHOOT_KEEPALIVE_ON_ZERO", False)
    if "PV_CHAIN_PLANNED_SHOOT_MAX_ZERO_CYCLES" in os.environ:
        chain["ChainPlannedShootMaxCoursesZeroCycles"] = int(os.environ["PV_CHAIN_PLANNED_SHOOT_MAX_ZERO_CYCLES"])
    if "PV_CHAIN_PLANNED_SHOOT_RELEASE_DIST" in os.environ:
        chain["ChainPlannedShootReleaseIfDistIncreasesBy"] = float(os.environ["PV_CHAIN_PLANNED_SHOOT_RELEASE_DIST"])
    if "PV_CHAIN_PLANNED_SHOOT_RELEASE_LOST_KICK" in os.environ:
        chain["ChainPlannedShootReleaseIfLostKickable"] = as_bool("PV_CHAIN_PLANNED_SHOOT_RELEASE_LOST_KICK", True)
    if "PV_CHAIN_PLANNED_SHOOT_RELEASE_PLAY_MODE" in os.environ:
        chain["ChainPlannedShootReleaseIfPlayModeNotPlayOn"] = as_bool("PV_CHAIN_PLANNED_SHOOT_RELEASE_PLAY_MODE", True)
    if "PV_FINAL_APPROACH_CUTIN_DRIBBLE" in os.environ:
        chain["UseFinalApproachCutInDribble"] = as_bool("PV_FINAL_APPROACH_CUTIN_DRIBBLE", False)
    if "PV_FINAL_APPROACH_CUTIN_ONLY_UNUM9" in os.environ:
        chain["FinalApproachCutInOnlyForUnum9"] = as_bool("PV_FINAL_APPROACH_CUTIN_ONLY_UNUM9", True)
    if "PV_FINAL_APPROACH_CUTIN_MIN_DIST" in os.environ:
        chain["FinalApproachCutInMinDistToGoal"] = float(os.environ["PV_FINAL_APPROACH_CUTIN_MIN_DIST"])
    if "PV_FINAL_APPROACH_CUTIN_MAX_DIST" in os.environ:
        chain["FinalApproachCutInMaxDistToGoal"] = float(os.environ["PV_FINAL_APPROACH_CUTIN_MAX_DIST"])
    if "PV_FINAL_APPROACH_CUTIN_MIN_ABS_Y" in os.environ:
        chain["FinalApproachCutInMinAbsY"] = float(os.environ["PV_FINAL_APPROACH_CUTIN_MIN_ABS_Y"])
    if "PV_FINAL_APPROACH_CUTIN_MAX_ABS_Y" in os.environ:
        chain["FinalApproachCutInMaxAbsY"] = float(os.environ["PV_FINAL_APPROACH_CUTIN_MAX_ABS_Y"])
    if "PV_FINAL_APPROACH_CUTIN_CENTER_STEP" in os.environ:
        chain["FinalApproachCutInCenterStep"] = float(os.environ["PV_FINAL_APPROACH_CUTIN_CENTER_STEP"])
    if "PV_FINAL_APPROACH_CUTIN_GOAL_STEP" in os.environ:
        chain["FinalApproachCutInGoalStep"] = float(os.environ["PV_FINAL_APPROACH_CUTIN_GOAL_STEP"])
    if "PV_FINAL_APPROACH_CUTIN_REQUIRE_NO_COURSES" in os.environ:
        chain["FinalApproachCutInRequireNoCourses"] = as_bool("PV_FINAL_APPROACH_CUTIN_REQUIRE_NO_COURSES", True)
    if "PV_FINAL_APPROACH_CUTIN_REQUIRE_FINAL_THIRD" in os.environ:
        chain["FinalApproachCutInRequireFinalThird"] = as_bool("PV_FINAL_APPROACH_CUTIN_REQUIRE_FINAL_THIRD", True)
    if "PV_FINAL_APPROACH_CUTIN_MAX_NEAREST_OPP" in os.environ:
        chain["FinalApproachCutInMaxNearestOpponentDist"] = float(os.environ["PV_FINAL_APPROACH_CUTIN_MAX_NEAREST_OPP"])
    if "PV_FINAL_APPROACH_CUTIN_MAX_CYCLES_POSSESSION" in os.environ:
        chain["FinalApproachCutInMaxCyclesPerPossession"] = int(os.environ["PV_FINAL_APPROACH_CUTIN_MAX_CYCLES_POSSESSION"])
    if "PV_FINAL_APPROACH_CUTIN_DRYRUN" in os.environ:
        chain["FinalApproachCutInDryRun"] = as_bool("PV_FINAL_APPROACH_CUTIN_DRYRUN", False)
    if "PV_BLOCKED_WING_INSIDE_PREFERENCE" in os.environ:
        chain["UseBlockedWingInsideDribblePreference"] = as_bool("PV_BLOCKED_WING_INSIDE_PREFERENCE", False)
    if "PV_BLOCKED_WING_INSIDE_MAX_SCORE_GAP" in os.environ:
        chain["BlockedWingInsideMaxScoreGap"] = float(os.environ["PV_BLOCKED_WING_INSIDE_MAX_SCORE_GAP"])
    if "PV_BLOCKED_WING_INSIDE_MIN_ABS_Y_REDUCTION" in os.environ:
        chain["BlockedWingInsideMinAbsYReduction"] = float(os.environ["PV_BLOCKED_WING_INSIDE_MIN_ABS_Y_REDUCTION"])
    if "PV_BLOCKED_WING_INSIDE_MAX_PER_POSSESSION" in os.environ:
        chain["BlockedWingInsideMaxPerPossession"] = int(os.environ["PV_BLOCKED_WING_INSIDE_MAX_PER_POSSESSION"])
    if "PV_BLOCKED_WING_INSIDE_MIN_NEAREST_OPPONENT_DIST" in os.environ:
        chain["BlockedWingInsideMinNearestOpponentDist"] = float(
            os.environ["PV_BLOCKED_WING_INSIDE_MIN_NEAREST_OPPONENT_DIST"]
        )
    if "PV_PASS_TO_9_TRAP_RISK_PENALTY" in os.environ:
        chain["UsePassTo9TrapRiskPenalty"] = as_bool("PV_PASS_TO_9_TRAP_RISK_PENALTY", False)
    if "PV_PASS_TO_9_TRAP_PENALTY_VALUE" in os.environ:
        chain["PassTo9TrapRiskPenaltyValue"] = float(os.environ["PV_PASS_TO_9_TRAP_PENALTY_VALUE"])
    if "PV_PASS_TO_9_TRAP_MIN_DIST" in os.environ:
        chain["PassTo9TrapRiskPenaltyMinDistToGoal"] = float(os.environ["PV_PASS_TO_9_TRAP_MIN_DIST"])
    if "PV_PASS_TO_9_TRAP_MAX_DIST" in os.environ:
        chain["PassTo9TrapRiskPenaltyMaxDistToGoal"] = float(os.environ["PV_PASS_TO_9_TRAP_MAX_DIST"])
    if "PV_PASS_TO_9_TRAP_MIN_TRAP_SCORE" in os.environ:
        chain["PassTo9TrapRiskPenaltyMinTrapRiskScore"] = float(os.environ["PV_PASS_TO_9_TRAP_MIN_TRAP_SCORE"])
    if "PV_PASS_TO_9_TRAP_MAX_PER_POSSESSION" in os.environ:
        chain["PassTo9TrapRiskPenaltyMaxPerPossession"] = int(os.environ["PV_PASS_TO_9_TRAP_MAX_PER_POSSESSION"])
    if "PV_PASS_TO_9_TRAP_REQUIRE_PASSER_UNUM" in os.environ:
        chain["PassTo9TrapRiskPenaltyRequirePasserUnum"] = as_bool(
            "PV_PASS_TO_9_TRAP_REQUIRE_PASSER_UNUM", False
        )
    if "PV_PASS_TO_9_TRAP_PASSER_UNUM" in os.environ:
        chain["PassTo9TrapRiskPenaltyPasserUnum"] = int(os.environ["PV_PASS_TO_9_TRAP_PASSER_UNUM"])
    if "PV_P9_WING_TRAP_DRIBBLE_PENALTY" in os.environ:
        chain["UseP9WingTrapDribblePenalty"] = as_bool("PV_P9_WING_TRAP_DRIBBLE_PENALTY", False)
    if "PV_P9_WING_TRAP_PENALTY_VALUE" in os.environ:
        chain["P9WingTrapDribblePenaltyValue"] = float(os.environ["PV_P9_WING_TRAP_PENALTY_VALUE"])
    if "PV_P9_WING_TRAP_PENALTY_MAX" in os.environ:
        chain["P9WingTrapDribblePenaltyMaxValue"] = float(os.environ["PV_P9_WING_TRAP_PENALTY_MAX"])
    if "PV_P9_WING_TRAP_PENALTY_MIN_X" in os.environ:
        chain["P9WingTrapDribblePenaltyMinX"] = float(os.environ["PV_P9_WING_TRAP_PENALTY_MIN_X"])
    if "PV_P9_WING_TRAP_PENALTY_MAX_X" in os.environ:
        chain["P9WingTrapDribblePenaltyMaxX"] = float(os.environ["PV_P9_WING_TRAP_PENALTY_MAX_X"])
    if "PV_P9_WING_TRAP_PENALTY_MIN_ABS_Y" in os.environ:
        chain["P9WingTrapDribblePenaltyMinAbsY"] = float(os.environ["PV_P9_WING_TRAP_PENALTY_MIN_ABS_Y"])
    if "PV_P9_WING_TRAP_PENALTY_REPEATED_BONUS" in os.environ:
        chain["P9WingTrapDribblePenaltyRepeatedDribbleBonus"] = float(
            os.environ["PV_P9_WING_TRAP_PENALTY_REPEATED_BONUS"]
        )
    if "PV_P9_WING_TRAP_PENALTY_PRESSURE_BONUS" in os.environ:
        chain["P9WingTrapDribblePenaltyPressureBonus"] = float(
            os.environ["PV_P9_WING_TRAP_PENALTY_PRESSURE_BONUS"]
        )
    if "PV_P9_EXPLICIT_WING_CUT_IN" in os.environ:
        chain["UseP9ExplicitWingCutInDribbleCandidates"] = as_bool(
            "PV_P9_EXPLICIT_WING_CUT_IN", False
        )
    if "PV_P9_EXPLICIT_WING_CUT_IN_MIN_X" in os.environ:
        chain["P9ExplicitWingCutInMinX"] = float(os.environ["PV_P9_EXPLICIT_WING_CUT_IN_MIN_X"])
    if "PV_P9_EXPLICIT_WING_CUT_IN_MAX_X" in os.environ:
        chain["P9ExplicitWingCutInMaxX"] = float(os.environ["PV_P9_EXPLICIT_WING_CUT_IN_MAX_X"])
    if "PV_P9_EXPLICIT_WING_CUT_IN_MIN_ABS_Y" in os.environ:
        chain["P9ExplicitWingCutInMinAbsY"] = float(os.environ["PV_P9_EXPLICIT_WING_CUT_IN_MIN_ABS_Y"])
    if "PV_P9_EXPLICIT_WING_CUT_IN_MAX_CANDIDATES" in os.environ:
        chain["P9ExplicitWingCutInMaxCandidates"] = int(
            os.environ["PV_P9_EXPLICIT_WING_CUT_IN_MAX_CANDIDATES"]
        )
    if "PV_P9_EXPLICIT_WING_CUT_IN_MAX_RISK_OPP_DIST" in os.environ:
        chain["P9ExplicitWingCutInMaxRiskOppDist"] = float(
            os.environ["PV_P9_EXPLICIT_WING_CUT_IN_MAX_RISK_OPP_DIST"]
        )
    if "PV_GOAL_TERMINAL_BASE_SCORE" in os.environ:
        chain["GoalTerminalBaseScore"] = float(os.environ["PV_GOAL_TERMINAL_BASE_SCORE"])
    if "PV_GOAL_TERMINAL_OPEN_ANGLE_MULT" in os.environ:
        chain["GoalTerminalOpenAngleMultiplier"] = float(os.environ["PV_GOAL_TERMINAL_OPEN_ANGLE_MULT"])
    if "PV_GOAL_TERMINAL_MIN_BALL_X" in os.environ:
        chain["GoalTerminalMinBallX"] = float(os.environ["PV_GOAL_TERMINAL_MIN_BALL_X"])
    if "PV_GOAL_TERMINAL_MAX_ABS_Y" in os.environ:
        chain["GoalTerminalMaxAbsY"] = float(os.environ["PV_GOAL_TERMINAL_MAX_ABS_Y"])
    if "PV_GOAL_TERMINAL_RAW_BELOW" in os.environ:
        chain["GoalTerminalApplyOnlyWhenRawBelow"] = float(os.environ["PV_GOAL_TERMINAL_RAW_BELOW"])
    if "PV_SIDE_AWARE_SHOOT_GOAL" in os.environ:
        chain["UseSideAwareShootGoal"] = as_bool("PV_SIDE_AWARE_SHOOT_GOAL", False)
    if "PV_USE_CENTRALIZING_CHAIN_DRIBBLE" in os.environ:
        chain["UseCentralizingChainDribble"] = as_bool("PV_USE_CENTRALIZING_CHAIN_DRIBBLE", False)

    if "PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE" in os.environ:
        offensive["UseAdvancedOffensiveSupport"] = as_bool("PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE", False)
    if "PV_ADVANCED_SUPPORT_CARRIER_MIN_X" in os.environ:
        offensive["AdvancedSupportCarrierMinX"] = float(os.environ["PV_ADVANCED_SUPPORT_CARRIER_MIN_X"])
    if "PV_ADVANCED_SUPPORT_MIN_FORWARD_OPTIONS" in os.environ:
        offensive["AdvancedSupportMinForwardOptions"] = int(os.environ["PV_ADVANCED_SUPPORT_MIN_FORWARD_OPTIONS"])
    if "PV_ADVANCED_SUPPORT_MAX_CENTRAL_AHEAD" in os.environ:
        offensive["AdvancedSupportMaxCentralAhead"] = int(os.environ["PV_ADVANCED_SUPPORT_MAX_CENTRAL_AHEAD"])
    if "PV_ADVANCED_SUPPORT_TARGET_X_OFFSET" in os.environ:
        offensive["AdvancedSupportTargetXOffset"] = float(os.environ["PV_ADVANCED_SUPPORT_TARGET_X_OFFSET"])
    if "PV_ADVANCED_SUPPORT_MAX_TARGET_X" in os.environ:
        offensive["AdvancedSupportMaxTargetX"] = float(os.environ["PV_ADVANCED_SUPPORT_MAX_TARGET_X"])
    if "PV_ADVANCED_SUPPORT_HALFSPACE_Y" in os.environ:
        offensive["AdvancedSupportHalfSpaceY"] = float(os.environ["PV_ADVANCED_SUPPORT_HALFSPACE_Y"])
    if "PV_ADVANCED_SUPPORT_CENTER_Y" in os.environ:
        offensive["AdvancedSupportCenterY"] = float(os.environ["PV_ADVANCED_SUPPORT_CENTER_Y"])
    if "PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE" in os.environ:
        offensive["UseAdvancedOffensiveSupportV2"] = as_bool("PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE", False)
    if "PV_ADVANCED_SUPPORT_V2_CARRIER_MIN_X" in os.environ:
        offensive["AdvancedSupportV2CarrierMinX"] = float(os.environ["PV_ADVANCED_SUPPORT_V2_CARRIER_MIN_X"])
    if "PV_ADVANCED_SUPPORT_V2_SMALL_FORWARD_MARGIN" in os.environ:
        offensive["AdvancedSupportV2SmallForwardMargin"] = float(os.environ["PV_ADVANCED_SUPPORT_V2_SMALL_FORWARD_MARGIN"])
    if "PV_ADVANCED_SUPPORT_V2_FORWARD_OFFSET" in os.environ:
        offensive["AdvancedSupportV2ForwardOffset"] = float(os.environ["PV_ADVANCED_SUPPORT_V2_FORWARD_OFFSET"])
    if "PV_ADVANCED_SUPPORT_V2_MAX_SAFE_X" in os.environ:
        offensive["AdvancedSupportV2MaxSafeX"] = float(os.environ["PV_ADVANCED_SUPPORT_V2_MAX_SAFE_X"])
    if "PV_ADVANCED_SUPPORT_V2_HALFSPACE_Y" in os.environ:
        offensive["AdvancedSupportV2HalfSpaceY"] = float(os.environ["PV_ADVANCED_SUPPORT_V2_HALFSPACE_Y"])
    if "PV_ADVANCED_SUPPORT_V2_CENTER_Y" in os.environ:
        offensive["AdvancedSupportV2CenterY"] = float(os.environ["PV_ADVANCED_SUPPORT_V2_CENTER_Y"])
    if "PV_ADVANCED_SUPPORT_V2_MIN_SAFE_FORWARD_OPTIONS" in os.environ:
        offensive["AdvancedSupportV2MinSafeForwardOptions"] = int(os.environ["PV_ADVANCED_SUPPORT_V2_MIN_SAFE_FORWARD_OPTIONS"])
    if "PV_ADVANCED_SUPPORT_V2_MAX_CENTRAL_AHEAD_OPTIONS" in os.environ:
        offensive["AdvancedSupportV2MaxCentralAheadOptions"] = int(os.environ["PV_ADVANCED_SUPPORT_V2_MAX_CENTRAL_AHEAD_OPTIONS"])
    if "PV_ADVANCED_SUPPORT_V2_MIN_OPPONENT_DIST_TO_SLOT" in os.environ:
        offensive["AdvancedSupportV2MinOpponentDistToSlot"] = float(os.environ["PV_ADVANCED_SUPPORT_V2_MIN_OPPONENT_DIST_TO_SLOT"])
    if "PV_ADVANCED_SUPPORT_V2_HOLD_CYCLES" in os.environ:
        offensive["AdvancedSupportV2HoldCycles"] = int(os.environ["PV_ADVANCED_SUPPORT_V2_HOLD_CYCLES"])
    if "PV_ADVANCED_SUPPORT_V2_MAX_ASSIGNMENT_DISTANCE" in os.environ:
        offensive["AdvancedSupportV2MaxAssignmentDistance"] = float(os.environ["PV_ADVANCED_SUPPORT_V2_MAX_ASSIGNMENT_DISTANCE"])
    if "PV_ADVANCED_SUPPORT_V2_RELEASE_IF_KICKABLE" in os.environ:
        offensive["AdvancedSupportV2ReleaseIfKickable"] = as_bool("PV_ADVANCED_SUPPORT_V2_RELEASE_IF_KICKABLE", True)
    if "PV_ADVANCED_SUPPORT_V2_RELEASE_IF_UNSAFE" in os.environ:
        offensive["AdvancedSupportV2ReleaseIfUnsafe"] = as_bool("PV_ADVANCED_SUPPORT_V2_RELEASE_IF_UNSAFE", True)
    if "PV_ADVANCED_SUPPORT_V2_RELEASE_IF_OFFSIDE_RISK" in os.environ:
        offensive["AdvancedSupportV2ReleaseIfOffsideRisk"] = as_bool("PV_ADVANCED_SUPPORT_V2_RELEASE_IF_OFFSIDE_RISK", True)
    if "PV_ADVANCED_SUPPORT_V2_USE_THIRD_RUNNER" in os.environ:
        offensive["AdvancedSupportV2UseThirdRunner"] = as_bool("PV_ADVANCED_SUPPORT_V2_USE_THIRD_RUNNER", False)
    if "PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE" in os.environ:
        offensive["UseAdvancedOffensiveSupportV22"] = as_bool("PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE", False)
    if "PV_ADVANCED_SUPPORT_V22_CARRIER_MIN_X" in os.environ:
        offensive["AdvancedSupportV22CarrierMinX"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_CARRIER_MIN_X"])
    if "PV_ADVANCED_SUPPORT_V22_HOLD_CYCLES" in os.environ:
        offensive["AdvancedSupportV22HoldCycles"] = int(os.environ["PV_ADVANCED_SUPPORT_V22_HOLD_CYCLES"])
    if "PV_ADVANCED_SUPPORT_V22_MAX_ASSIGNMENT_DISTANCE" in os.environ:
        offensive["AdvancedSupportV22MaxAssignmentDistance"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_MAX_ASSIGNMENT_DISTANCE"])
    if "PV_ADVANCED_SUPPORT_V22_FORWARD_OFFSET" in os.environ:
        offensive["AdvancedSupportV22ForwardOffset"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_FORWARD_OFFSET"])
    if "PV_ADVANCED_SUPPORT_V22_SMALL_FORWARD_MARGIN" in os.environ:
        offensive["AdvancedSupportV22SmallForwardMargin"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_SMALL_FORWARD_MARGIN"])
    if "PV_ADVANCED_SUPPORT_V22_HALF_SPACE_Y" in os.environ:
        offensive["AdvancedSupportV22HalfSpaceY"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_HALF_SPACE_Y"])
    if "PV_ADVANCED_SUPPORT_V22_CENTER_Y" in os.environ:
        offensive["AdvancedSupportV22CenterY"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_CENTER_Y"])
    if "PV_ADVANCED_SUPPORT_V22_MAX_SAFE_X" in os.environ:
        offensive["AdvancedSupportV22MaxSafeX"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_MAX_SAFE_X"])
    if "PV_ADVANCED_SUPPORT_V22_MIN_OPPONENT_DIST_TO_SLOT" in os.environ:
        offensive["AdvancedSupportV22MinOpponentDistToSlot"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_MIN_OPPONENT_DIST_TO_SLOT"])
    if "PV_ADVANCED_SUPPORT_V22_USE_THIRD_RUNNER" in os.environ:
        offensive["AdvancedSupportV22UseThirdRunner"] = as_bool("PV_ADVANCED_SUPPORT_V22_USE_THIRD_RUNNER", False)
    if "PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET" in os.environ:
        offensive["AdvancedSupportV22EnableReachablePocket"] = as_bool("PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET", True)
    if "PV_ADVANCED_SUPPORT_V22_MAX_RUNNER_CARRIER_DISTANCE" in os.environ:
        offensive["AdvancedSupportV22MaxRunnerCarrierDistance"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_MAX_RUNNER_CARRIER_DISTANCE"])
    if "PV_ADVANCED_SUPPORT_V22_POCKET_MAX_ASSIGNMENT_DISTANCE" in os.environ:
        offensive["AdvancedSupportV22PocketMaxAssignmentDistance"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_POCKET_MAX_ASSIGNMENT_DISTANCE"])
    if "PV_ADVANCED_SUPPORT_V22_POCKET_FORWARD_STEP" in os.environ:
        offensive["AdvancedSupportV22PocketForwardStep"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_POCKET_FORWARD_STEP"])
    if "PV_ADVANCED_SUPPORT_V22_POCKET_CENTER_BLEND" in os.environ:
        offensive["AdvancedSupportV22PocketCenterBlend"] = float(os.environ["PV_ADVANCED_SUPPORT_V22_POCKET_CENTER_BLEND"])
    if "PV_ADVANCED_SUPPORT_V22_LOG_REJECTED_IDEAL_ONLY_WHEN_POCKET_CANDIDATE" in os.environ:
        offensive["AdvancedSupportV22LogRejectedIdealOnlyWhenPocketCandidate"] = as_bool("PV_ADVANCED_SUPPORT_V22_LOG_REJECTED_IDEAL_ONLY_WHEN_POCKET_CANDIDATE", True)
    if "PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH" in os.environ:
        offensive["UseAdvancedOffensiveSupportV221PocketSearch"] = as_bool(
            "PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH", False
        )
    if "PV_ADVANCED_SUPPORT_V221_POCKET_SEARCH_MAX_CANDIDATES" in os.environ:
        offensive["AdvancedSupportV221PocketSearchMaxCandidates"] = int(
            os.environ["PV_ADVANCED_SUPPORT_V221_POCKET_SEARCH_MAX_CANDIDATES"]
        )
    if "PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET" in os.environ:
        offensive["UseAdvancedOffensiveSupportV222RegionPocket"] = as_bool(
            "PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET", False
        )
    if "PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION" in os.environ:
        offensive["EnableC3HybridShadowEvaluation"] = as_bool(
            "PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION", False
        )
    if "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0" in os.environ:
        # Default false in versioned JSON; isolated sanity may set true temporarily.
        offensive["UseP9PressureReliefTouchK0"] = as_bool(
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0", False
        )
    if "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21" in os.environ:
        offensive["UseP9PressureReliefTouchK0V21"] = as_bool(
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V21", False
        )
    if "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212" in os.environ:
        offensive["UseP9PressureReliefTouchK0V212"] = as_bool(
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212", False
        )
    if "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT" in os.environ:
        offensive["UseP9PressureReliefTouchK0V212RandomizedPilot"] = as_bool(
            "PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT", False
        )
    if "PV_V222_POSSESSION_RANDOMIZED_TRIAL" in os.environ:
        offensive["UseV222PossessionRandomizedTrial"] = as_bool(
            "PV_V222_POSSESSION_RANDOMIZED_TRIAL", False
        )
    if "PV_ADVANCED_SUPPORT_V222_REGION_POCKET_MAX_CANDIDATES" in os.environ:
        offensive["AdvancedSupportV222RegionPocketMaxCandidates"] = int(
            os.environ["PV_ADVANCED_SUPPORT_V222_REGION_POCKET_MAX_CANDIDATES"]
        )
    if "PV_P9_HALF_SPACE_SUPPORT" in os.environ:
        offensive["UseP9HalfSpaceSupport"] = as_bool("PV_P9_HALF_SPACE_SUPPORT", False)
    if "PV_P9_HALF_SPACE_SUPPORT_ENABLE_U10" in os.environ:
        offensive["P9HalfSpaceSupportEnableU10"] = as_bool("PV_P9_HALF_SPACE_SUPPORT_ENABLE_U10", True)
    if "PV_P9_HALF_SPACE_SUPPORT_ENABLE_U11" in os.environ:
        offensive["P9HalfSpaceSupportEnableU11"] = as_bool("PV_P9_HALF_SPACE_SUPPORT_ENABLE_U11", True)
    if "PV_P9_HALF_SPACE_SUPPORT_HOLD_CYCLES" in os.environ:
        offensive["P9HalfSpaceSupportHoldCycles"] = int(os.environ["PV_P9_HALF_SPACE_SUPPORT_HOLD_CYCLES"])
    if "PV_P9_HALF_SPACE_SUPPORT_MIN_DIST" in os.environ:
        offensive["P9HalfSpaceSupportMinDistToGoal"] = float(os.environ["PV_P9_HALF_SPACE_SUPPORT_MIN_DIST"])
    if "PV_P9_HALF_SPACE_SUPPORT_MAX_DIST" in os.environ:
        offensive["P9HalfSpaceSupportMaxDistToGoal"] = float(os.environ["PV_P9_HALF_SPACE_SUPPORT_MAX_DIST"])
    if "PV_P9_HALF_SPACE_SUPPORT_MAX_ASSIGN_DIST" in os.environ:
        offensive["P9HalfSpaceSupportMaxAssignmentDistance"] = float(os.environ["PV_P9_HALF_SPACE_SUPPORT_MAX_ASSIGN_DIST"])
    if "PV_P9_PRESUPPORT_U10" in os.environ:
        offensive["UseP9HalfSpaceSupportPreSupportU10"] = as_bool("PV_P9_PRESUPPORT_U10", False)
    if "PV_P9_HALF_SPACE_SUPPORT_REQUIRE_CARRIER" in os.environ:
        offensive["P9HalfSpaceSupportRequireP9CarrierOrKickable"] = as_bool("PV_P9_HALF_SPACE_SUPPORT_REQUIRE_CARRIER", True)
    if "PV_P9_PRESUPPORT_TRIGGER_BALL_WING" in os.environ:
        offensive["P9HalfSpaceSupportTriggerBallWingProgression"] = as_bool("PV_P9_PRESUPPORT_TRIGGER_BALL_WING", False)
    if "PV_P9_PRESUPPORT_RELEASE_P9_LEFT_WING" in os.environ:
        offensive["P9HalfSpaceSupportReleaseOnP9LeftWing"] = as_bool("PV_P9_PRESUPPORT_RELEASE_P9_LEFT_WING", True)
    if "PV_P9_PRESUPPORT_RELEASE_POSSESSION_LOST" in os.environ:
        offensive["P9HalfSpaceSupportReleaseOnPossessionLost"] = as_bool("PV_P9_PRESUPPORT_RELEASE_POSSESSION_LOST", True)
    if "PV_P9_PRESUPPORT_RELEASE_TARGET_MARKED" in os.environ:
        offensive["P9HalfSpaceSupportReleaseOnTargetMarked"] = as_bool("PV_P9_PRESUPPORT_RELEASE_TARGET_MARKED", True)
    if "PV_P9_PRESUPPORT_RELEASE_REACHED_SAFE_PASS" in os.environ:
        offensive["P9HalfSpaceSupportReleaseOnReachedAndSafePass"] = as_bool("PV_P9_PRESUPPORT_RELEASE_REACHED_SAFE_PASS", True)
    if "PV_P9_PRESUPPORT_EXTEND_ON_CARRIER" in os.environ:
        offensive["P9HalfSpaceSupportExtendOnP9Carrier"] = as_bool("PV_P9_PRESUPPORT_EXTEND_ON_CARRIER", False)
    if "PV_P9_PRESUPPORT_EXTEND_CYCLES" in os.environ:
        offensive["P9HalfSpaceSupportExtendCyclesAfterP9Carrier"] = int(os.environ["PV_P9_PRESUPPORT_EXTEND_CYCLES"])
    if "PV_P9_PRESUPPORT_RELAX_LEFT_WING" in os.environ:
        offensive["P9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier"] = as_bool("PV_P9_PRESUPPORT_RELAX_LEFT_WING", False)
    if "PV_P9_PRESUPPORT_LEFT_WING_TOLERANCE" in os.environ:
        offensive["P9HalfSpaceSupportP9LeftWingReleaseToleranceCycles"] = int(os.environ["PV_P9_PRESUPPORT_LEFT_WING_TOLERANCE"])
    if "PV_P9_PRESUPPORT_RELAX_TARGET_MARKED" in os.environ:
        offensive["P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff"] = as_bool("PV_P9_PRESUPPORT_RELAX_TARGET_MARKED", False)
    if "PV_P9_PRESUPPORT_HEAVY_MARK_DIST" in os.environ:
        offensive["P9HalfSpaceSupportHeavyMarkDist"] = float(os.environ["PV_P9_PRESUPPORT_HEAVY_MARK_DIST"])
    if "PV_P9_U10_MACRO_HALF_SPACE" in os.environ:
        offensive["UseP9U10MacroHalfSpaceSupport"] = as_bool("PV_P9_U10_MACRO_HALF_SPACE", False)
    if "PV_P9_U10_MACRO_HALF_SPACE_MIN_BALL_X" in os.environ:
        offensive["P9U10MacroHalfSpaceMinBallX"] = float(os.environ["PV_P9_U10_MACRO_HALF_SPACE_MIN_BALL_X"])
    if "PV_P9_U10_MACRO_HALF_SPACE_MAX_BALL_X" in os.environ:
        offensive["P9U10MacroHalfSpaceMaxBallX"] = float(os.environ["PV_P9_U10_MACRO_HALF_SPACE_MAX_BALL_X"])
    if "PV_P9_U10_MACRO_HALF_SPACE_MIN_ABS_BALL_Y" in os.environ:
        offensive["P9U10MacroHalfSpaceMinAbsBallY"] = float(os.environ["PV_P9_U10_MACRO_HALF_SPACE_MIN_ABS_BALL_Y"])
    if "PV_P9_U10_MACRO_HALF_SPACE_REQUIRE_POSSESSION" in os.environ:
        offensive["P9U10MacroHalfSpaceRequirePossession"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_REQUIRE_POSSESSION", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_REQUIRE_P9_WIDE" in os.environ:
        offensive["P9U10MacroHalfSpaceRequireP9Wide"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_REQUIRE_P9_WIDE", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_REQUIRE_OFF_BUILD" in os.environ:
        offensive["P9U10MacroHalfSpaceRequireOffensiveThirdOrBuild"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_REQUIRE_OFF_BUILD", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_MAX_MOVE_DIST" in os.environ:
        offensive["P9U10MacroHalfSpaceMaxMoveDist"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_MAX_MOVE_DIST"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TARGET_DX" in os.environ:
        offensive["P9U10MacroHalfSpaceTargetDx"] = float(os.environ["PV_P9_U10_MACRO_HALF_SPACE_TARGET_DX"])
    if "PV_P9_U10_MACRO_HALF_SPACE_TARGET_INWARD" in os.environ:
        offensive["P9U10MacroHalfSpaceTargetInward"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_TARGET_INWARD"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_MAX_ABS_Y" in os.environ:
        offensive["P9U10MacroHalfSpaceMaxAbsY"] = float(os.environ["PV_P9_U10_MACRO_HALF_SPACE_MAX_ABS_Y"])
    if "PV_P9_U10_MACRO_HALF_SPACE_MIN_MARK_DIST" in os.environ:
        offensive["P9U10MacroHalfSpaceMinMarkDist"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_MIN_MARK_DIST"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_RELEASE_BALL_CENTRAL" in os.environ:
        offensive["P9U10MacroHalfSpaceReleaseWhenBallCentral"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_RELEASE_BALL_CENTRAL", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_RELEASE_DEFENSE" in os.environ:
        offensive["P9U10MacroHalfSpaceReleaseWhenDefense"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_RELEASE_DEFENSE", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_REACH_STABLE" in os.environ:
        offensive["UseP9U10MacroHalfSpaceSupportReachStable"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_REACH_STABLE", False
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_LEAD_POCKET" in os.environ:
        offensive["UseP9U10MacroHalfSpaceSupportLeadPocket"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_LEAD_POCKET", False
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_HOLD_MIN_CYCLES" in os.environ:
        offensive["P9U10MacroHalfSpaceHoldMinCycles"] = int(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_HOLD_MIN_CYCLES"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_FREEZE_TARGET" in os.environ:
        offensive["P9U10MacroHalfSpaceFreezeTargetDuringHold"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_FREEZE_TARGET", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_POSSESSION_GRACE" in os.environ:
        offensive["P9U10MacroHalfSpacePossessionGraceCycles"] = int(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_POSSESSION_GRACE"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_BALL_X_GRACE" in os.environ:
        offensive["P9U10MacroHalfSpaceBallXGraceCycles"] = int(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_BALL_X_GRACE"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_EARLY_BUILD_MIN_BALL_X" in os.environ:
        offensive["P9U10MacroHalfSpaceEarlyBuildMinBallX"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_EARLY_BUILD_MIN_BALL_X"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_EARLY_BUILD_REQUIRE_P9_WIDE" in os.environ:
        offensive["P9U10MacroHalfSpaceEarlyBuildRequireP9Wide"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_EARLY_BUILD_REQUIRE_P9_WIDE", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_EARLY_BUILD_REQUIRE_BALL_SIDE" in os.environ:
        offensive["P9U10MacroHalfSpaceEarlyBuildRequireBallSide"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_EARLY_BUILD_REQUIRE_BALL_SIDE", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_KEEP_WHILE_REDUCING" in os.environ:
        offensive["P9U10MacroHalfSpaceKeepWhileReducingDistance"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_KEEP_WHILE_REDUCING", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_RELEASE_ONLY_AFTER_HOLD" in os.environ:
        offensive["P9U10MacroHalfSpaceReleaseOnlyAfterHold"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_RELEASE_ONLY_AFTER_HOLD", True
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_MAX_HOLD_CYCLES" in os.environ:
        offensive["P9U10MacroHalfSpaceMaxHoldCycles"] = int(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_MAX_HOLD_CYCLES"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC" in os.environ:
        offensive["UseP9U10MacroHalfSpaceSupportTimingSync"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC", False
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_HOLD_MIN" in os.environ:
        offensive["P9U10MacroHalfSpaceTimingSyncHoldMinCycles"] = int(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_HOLD_MIN"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_MAX_HOLD" in os.environ:
        offensive["P9U10MacroHalfSpaceTimingSyncMaxHoldCycles"] = int(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_MAX_HOLD"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_FREEZE" in os.environ:
        offensive["P9U10MacroHalfSpaceTimingSyncFreezeCycles"] = int(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_FREEZE"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_EARLY_BALL_X" in os.environ:
        offensive["P9U10MacroHalfSpaceTimingSyncEarlyBuildMinBallX"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_EARLY_BALL_X"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_PREFERRED_BALL_X" in os.environ:
        offensive["P9U10MacroHalfSpaceTimingSyncEarlyBuildPreferredBallX"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_PREFERRED_BALL_X"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_MAX_LEAD_DX" in os.environ:
        offensive["P9U10MacroHalfSpaceTimingSyncMaxLeadDx"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_MAX_LEAD_DX"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_MAX_TARGET_MOVE" in os.environ:
        offensive["P9U10MacroHalfSpaceTimingSyncMaxTargetMovePerCycle"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_TIMING_SYNC_MAX_TARGET_MOVE"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK" in os.environ:
        offensive["UseP9U10MacroHalfSpaceSupportStageLock"] = as_bool(
            "PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK", False
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MIN_BALL_REF_CYCLES" in os.environ:
        offensive["P9U10MacroHalfSpaceStageLockMinBallRefCycles"] = int(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MIN_BALL_REF_CYCLES"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_REACH_DIST" in os.environ:
        offensive["P9U10MacroHalfSpaceStageLockReachDist"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_REACH_DIST"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_BODY_POCKET_TARGET_DIST" in os.environ:
        offensive["P9U10MacroHalfSpaceStageLockBodyPocketTargetDist"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_BODY_POCKET_TARGET_DIST"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MAX_LEAD_DX_BEFORE_REACH" in os.environ:
        offensive["P9U10MacroHalfSpaceStageLockMaxLeadDxBeforeReach"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MAX_LEAD_DX_BEFORE_REACH"]
        )
    if "PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MAX_LEAD_DX_AFTER_REACH" in os.environ:
        offensive["P9U10MacroHalfSpaceStageLockMaxLeadDxAfterReach"] = float(
            os.environ["PV_P9_U10_MACRO_HALF_SPACE_STAGE_LOCK_MAX_LEAD_DX_AFTER_REACH"]
        )
    if "PV_P9_HALF_SPACE_RECEIVE_POCKET" in os.environ:
        offensive["UseP9HalfSpaceReceivePocket"] = as_bool("PV_P9_HALF_SPACE_RECEIVE_POCKET", False)
    _p9_pocket_float = (
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_MIN_BALL_X", "P9HalfSpaceReceivePocketMinBallX"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_MAX_BALL_X", "P9HalfSpaceReceivePocketMaxBallX"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_MIN_P9_X", "P9HalfSpaceReceivePocketMinP9X"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_MAX_P9_X", "P9HalfSpaceReceivePocketMaxP9X"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_TARGET_ABS_Y", "P9HalfSpaceReceivePocketTargetAbsY"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_MAX_MOVE_FROM_HOME", "P9HalfSpaceReceivePocketMaxMoveFromHome"),
    )
    for env_key, json_key in _p9_pocket_float:
        if env_key in os.environ:
            offensive[json_key] = float(os.environ[env_key])
    _p9_pocket_int = (
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_MIN_HOLD_CYCLES", "P9HalfSpaceReceivePocketMinHoldCycles"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_MAX_HOLD_CYCLES", "P9HalfSpaceReceivePocketMaxHoldCycles"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_POSSESSION_GRACE_CYCLES", "P9HalfSpaceReceivePocketPossessionGraceCycles"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_RECENT_POSSESSION_CYCLES", "P9HalfSpaceReceivePocketRecentPossessionCycles"),
    )
    for env_key, json_key in _p9_pocket_int:
        if env_key in os.environ:
            offensive[json_key] = int(os.environ[env_key])
    _p9_pocket_bool = (
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_ALLOW_PROBABLE_POSSESSION", "P9HalfSpaceReceivePocketAllowProbablePossession"),
        ("PV_P9_HALF_SPACE_RECEIVE_POCKET_ALLOW_RECENT_POSSESSION", "P9HalfSpaceReceivePocketAllowRecentPossession"),
    )
    for env_key, json_key in _p9_pocket_bool:
        if env_key in os.environ:
            offensive[json_key] = as_bool(env_key, False)
    if "PV_P9_U10_SLOT_DX" in os.environ:
        offensive["P9HalfSpaceSupportU10SlotDx"] = float(os.environ["PV_P9_U10_SLOT_DX"])
    if "PV_P9_U10_SLOT_INWARD" in os.environ:
        offensive["P9HalfSpaceSupportU10SlotInward"] = float(os.environ["PV_P9_U10_SLOT_INWARD"])
    if "PV_P9_U11_SHORT_ESCAPE" in os.environ:
        offensive["UseP9U11ShortEscapeSupport"] = as_bool("PV_P9_U11_SHORT_ESCAPE", False)
    if "PV_P9_U11_SHORT_ESCAPE_UNMARK" in os.environ:
        offensive["UseP9U11ShortEscapeUnmarkAssist"] = as_bool("PV_P9_U11_SHORT_ESCAPE_UNMARK", False)
    if "PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V1" in os.environ:
        offensive["UseP9U11ShortEscapeSlotGeometryV1"] = as_bool(
            "PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V1", False
        )
    if "PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V2" in os.environ:
        offensive["UseP9U11ShortEscapeSlotGeometryV2"] = as_bool(
            "PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V2", False
        )
    if "PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V3" in os.environ:
        offensive["UseP9U11ShortEscapeSlotGeometryV3"] = as_bool(
            "PV_P9_U11_SHORT_ESCAPE_SLOT_GEOMETRY_V3", False
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_MAX_INWARD_PREFERRED" in os.environ:
        offensive["P9U11ShortEscapeV3MaxInwardPreferred"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_V3_MAX_INWARD_PREFERRED"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_DEEP_INWARD_PENALTY" in os.environ:
        offensive["P9U11ShortEscapeV3DeepInwardPenalty"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_V3_DEEP_INWARD_PENALTY"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_MAX_REACH_AT_HANDOFF" in os.environ:
        offensive["P9U11ShortEscapeV3MaxReachAtHandoff"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_V3_MAX_REACH_AT_HANDOFF"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_BODY_DISTANCE_PENALTY_START" in os.environ:
        offensive["P9U11ShortEscapeV3BodyDistancePenaltyStart"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_V3_BODY_DISTANCE_PENALTY_START"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_FORWARD_DX_MIN" in os.environ:
        offensive["P9U11ShortEscapeV3ForwardDxMin"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_V3_FORWARD_DX_MIN"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_LATERAL_BAD_RATIO" in os.environ:
        offensive["P9U11ShortEscapeV3LateralBadRatio"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_V3_LATERAL_BAD_RATIO"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX3_IN8" in os.environ:
        offensive["P9U11ShortEscapeV3PreferDx3In8"] = as_bool(
            "PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX3_IN8", True
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX3_IN10" in os.environ:
        offensive["P9U11ShortEscapeV3PreferDx3In10"] = as_bool(
            "PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX3_IN10", True
        )
    if "PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX4_IN8" in os.environ:
        offensive["P9U11ShortEscapeV3PreferDx4In8"] = as_bool(
            "PV_P9_U11_SHORT_ESCAPE_V3_PREFER_DX4_IN8", True
        )
    if "PV_P9_U11_SHORT_ESCAPE_HANDOFF_FREEZE_CYCLES" in os.environ:
        offensive["P9U11ShortEscapeHandoffFreezeCycles"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_HANDOFF_FREEZE_CYCLES"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_RETARGET_MAX_MOVE" in os.environ:
        offensive["P9U11ShortEscapeRetargetMaxMoveWithoutHeavyMark"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_RETARGET_MAX_MOVE"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_REACH_SOFT_GATE" in os.environ:
        offensive["P9U11ShortEscapeReachSoftGateCycles"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_REACH_SOFT_GATE"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_DX4_IN10_PENALTY" in os.environ:
        offensive["P9U11ShortEscapeDx4In10Penalty"] = float(
            os.environ["PV_P9_U11_SHORT_ESCAPE_DX4_IN10_PENALTY"]
        )
    if "PV_P9_U11_SHORT_ESCAPE_ALLOW_RETARGET_HEAVY" in os.environ:
        offensive["P9U11ShortEscapeAllowRetargetIfHeavilyMarked"] = as_bool(
            "PV_P9_U11_SHORT_ESCAPE_ALLOW_RETARGET_HEAVY", True
        )
    if "PV_P9_U11_SHORT_ESCAPE_DX" in os.environ:
        offensive["P9U11ShortEscapeDx"] = float(os.environ["PV_P9_U11_SHORT_ESCAPE_DX"])
    if "PV_P9_U11_SHORT_ESCAPE_INWARD" in os.environ:
        offensive["P9U11ShortEscapeInward"] = float(os.environ["PV_P9_U11_SHORT_ESCAPE_INWARD"])
    if "PV_P9_U11_SHORT_ESCAPE_HOLD_CYCLES" in os.environ:
        offensive["P9U11ShortEscapeHoldCycles"] = int(os.environ["PV_P9_U11_SHORT_ESCAPE_HOLD_CYCLES"])
    if "PV_P9_U11_SHORT_ESCAPE_EXTEND_ON_CARRIER" in os.environ:
        offensive["P9U11ShortEscapeExtendOnP9Carrier"] = as_bool("PV_P9_U11_SHORT_ESCAPE_EXTEND_ON_CARRIER", True)
    if "PV_P9_U11_SHORT_ESCAPE_EXTEND_CYCLES" in os.environ:
        offensive["P9U11ShortEscapeExtendCyclesAfterP9Carrier"] = int(os.environ["PV_P9_U11_SHORT_ESCAPE_EXTEND_CYCLES"])
    if "PV_P9_U11_SHORT_ESCAPE_RELAX_TARGET_MARKED" in os.environ:
        offensive["P9U11ShortEscapeRelaxTargetMarkedDuringHandoff"] = as_bool("PV_P9_U11_SHORT_ESCAPE_RELAX_TARGET_MARKED", True)
    if "PV_P9_U11_SHORT_ESCAPE_HEAVY_MARK_DIST" in os.environ:
        offensive["P9U11ShortEscapeHeavyMarkDist"] = float(os.environ["PV_P9_U11_SHORT_ESCAPE_HEAVY_MARK_DIST"])
    if "PV_P9_U11_SHORT_ESCAPE_MIN_P9X" in os.environ:
        offensive["P9U11ShortEscapeMinP9X"] = float(os.environ["PV_P9_U11_SHORT_ESCAPE_MIN_P9X"])
    if "PV_P9_U11_SHORT_ESCAPE_MAX_P9X" in os.environ:
        offensive["P9U11ShortEscapeMaxP9X"] = float(os.environ["PV_P9_U11_SHORT_ESCAPE_MAX_P9X"])
    if "PV_P9_U10_WING_ESCAPE_PREFERENCE" in os.environ:
        offensive["UseP9U10WingEscapePreference"] = as_bool("PV_P9_U10_WING_ESCAPE_PREFERENCE", False)
    if "PV_P9_U10_WING_ESCAPE_MAX_BONUS" in os.environ:
        offensive["P9U10WingEscapePreferenceMaxBonus"] = float(os.environ["PV_P9_U10_WING_ESCAPE_MAX_BONUS"])
    if "PV_P9_U10_WING_ESCAPE_MAX_GAP" in os.environ:
        offensive["P9U10WingEscapePreferenceMaxGap"] = float(os.environ["PV_P9_U10_WING_ESCAPE_MAX_GAP"])
    if "PV_P9_U10_WING_ESCAPE_MIN_U10_MARK" in os.environ:
        offensive["P9U10WingEscapePreferenceMinU10MarkDist"] = float(os.environ["PV_P9_U10_WING_ESCAPE_MIN_U10_MARK"])
    if "PV_P9_U10_WING_ESCAPE_REQUIRE_SAFE" in os.environ:
        offensive["P9U10WingEscapePreferenceRequireSafe"] = as_bool("PV_P9_U10_WING_ESCAPE_REQUIRE_SAFE", True)
    if "PV_P9_U10_WING_ESCAPE_REQUIRE_WING_DRIBBLE" in os.environ:
        offensive["P9U10WingEscapePreferenceRequireSelectedWingDribble"] = as_bool("PV_P9_U10_WING_ESCAPE_REQUIRE_WING_DRIBBLE", True)
    if "PV_P9_U10_WING_ESCAPE_REQUIRE_PRESUPPORT_OR_ISO" in os.environ:
        offensive["P9U10WingEscapePreferenceRequirePresupportOrIsolation"] = as_bool("PV_P9_U10_WING_ESCAPE_REQUIRE_PRESUPPORT_OR_ISO", True)
    if "PV_P9_U10_WING_ESCAPE_REQUIRE_TARGET_HS_CENTER" in os.environ:
        offensive["P9U10WingEscapePreferenceRequireTargetHalfSpaceOrCenter"] = as_bool("PV_P9_U10_WING_ESCAPE_REQUIRE_TARGET_HS_CENTER", True)
    if "PV_P9_U10_WING_ESCAPE_BLOCK_BACKWARD" in os.environ:
        offensive["P9U10WingEscapePreferenceBlockBackwardPass"] = as_bool("PV_P9_U10_WING_ESCAPE_BLOCK_BACKWARD", False)
    if "PV_P9_U10_WING_ESCAPE_MIN_FORWARD_DX" in os.environ:
        offensive["P9U10WingEscapePreferenceMinForwardDx"] = float(os.environ["PV_P9_U10_WING_ESCAPE_MIN_FORWARD_DX"])
    if "PV_P9_U10_WING_ESCAPE_REQUIRE_BALL_TOWARD_TARGET" in os.environ:
        offensive["P9U10WingEscapePreferenceRequireBallTowardTarget"] = as_bool("PV_P9_U10_WING_ESCAPE_REQUIRE_BALL_TOWARD_TARGET", False)
    if "PV_P9_U10_WING_ESCAPE_REQUIRE_SMART_KICK" in os.environ:
        offensive["P9U10WingEscapePreferenceRequireSmartKickSuccess"] = as_bool("PV_P9_U10_WING_ESCAPE_REQUIRE_SMART_KICK", False)
    if "PV_P9_U10_WING_ESCAPE_MAX_RECEIVER_CYCLE" in os.environ:
        offensive["P9U10WingEscapePreferenceMaxReceiverCycle"] = int(os.environ["PV_P9_U10_WING_ESCAPE_MAX_RECEIVER_CYCLE"])
    if "PV_P9_U10_WING_ESCAPE_MAX_PASS_ANGLE_ABS" in os.environ:
        offensive["P9U10WingEscapePreferenceMaxPassAngleAbs"] = float(os.environ["PV_P9_U10_WING_ESCAPE_MAX_PASS_ANGLE_ABS"])
    if "PV_P9_U10_WING_ESCAPE_MIN_CARRIER_OPP_DIST" in os.environ:
        offensive["P9U10WingEscapePreferenceMinCarrierOpponentDist"] = float(os.environ["PV_P9_U10_WING_ESCAPE_MIN_CARRIER_OPP_DIST"])

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent="\t")
        f.write("\n")

patch_json(pv_path)
skip_opponent = os.environ.get("PV_PATCH_SKIP_OPPONENT", "0").lower() in {"1", "true", "yes", "on"}
if not skip_opponent and os.path.abspath(opponent_path) != os.path.abspath(pv_path):
    patch_json(opponent_path)
PY

echo "Team profile: ${TEAM_SETTINGS_FILE}"
echo "Run ID: ${RUN_ID}"
echo "Archive root: ${ARCHIVE_DIR}"
echo "Debug root: ${DEBUG_ROOT}"
echo "Port: ${PORT}"
echo "Opponent: ${OPPONENT_NAME}"
echo "Opponent start command: ${OPPONENT_START_CMD}"

# Behavioral default: safe_kickoff + coach_w_referee. force_play_on is forbidden
# unless PV_ALLOW_FORCE_PLAY_ON=1 (debug only; never for acquires).
if [ -z "${PV_TRAINER_SCENARIO:-}" ]; then
  if [ "${PV_SAFE_KICKOFF:-1}" = "0" ]; then
    TRAINER_SCENARIO="safe_kickoff"
  else
    TRAINER_SCENARIO="safe_kickoff"
  fi
else
  TRAINER_SCENARIO="${PV_TRAINER_SCENARIO}"
fi
if [ "${TRAINER_SCENARIO}" = "force_play_on" ] && [ "${PV_ALLOW_FORCE_PLAY_ON:-0}" != "1" ]; then
  echo "ERRO: force_play_on is forbidden for behavioral runners (set PV_ALLOW_FORCE_PLAY_ON=1 only for debug)." 1>&2
  exit 2
fi

COACH_ENABLED=true
COACH_W_REFEREE=true
AUTO_MODE=false
if [ "${TRAINER_SCENARIO}" = "off" ] \
   || [ "${TRAINER_SCENARIO}" = "none" ] \
   || [ "${TRAINER_SCENARIO}" = "disabled" ] \
   || [ "${PV_NO_TRAINER:-0}" = "1" ]; then
  # Without offline coach, still keep referee; auto_mode may kick off.
  COACH_ENABLED=true
  COACH_W_REFEREE=true
  AUTO_MODE=true
fi

# Hard fail: coach without referee is never allowed.
if [ "${COACH_ENABLED}" = "true" ] && [ "${COACH_W_REFEREE}" != "true" ]; then
  echo "ERRO: refusing coach without coach_w_referee (referee would be cleared)." 1>&2
  exit 2
fi

# Optional runtime-only lifecycle knobs (isolated copy / cmdline only).
# safe_kickoff acquires require a finite two-half match: force extras/penalties
# off so a draw does not emit time_extended (rcssserver defaults: extras=2, pens=true).
if [ "${TRAINER_SCENARIO}" = "safe_kickoff" ]; then
  PV_SERVER_NR_EXTRA_HALFS="${PV_SERVER_NR_EXTRA_HALFS:-0}"
  PV_SERVER_PENALTY_SHOOT_OUTS="${PV_SERVER_PENALTY_SHOOT_OUTS:-false}"
  PV_SERVER_GOLDEN_GOAL="${PV_SERVER_GOLDEN_GOAL:-false}"
fi
SERVER_EXTRA_ARGS=()
if [ -n "${PV_SERVER_HALF_TIME:-}" ]; then
  SERVER_EXTRA_ARGS+=("server::half_time=${PV_SERVER_HALF_TIME}")
fi
if [ -n "${PV_SERVER_NR_EXTRA_HALFS:-}" ]; then
  SERVER_EXTRA_ARGS+=("server::nr_extra_halfs=${PV_SERVER_NR_EXTRA_HALFS}")
fi
if [ -n "${PV_SERVER_PENALTY_SHOOT_OUTS:-}" ]; then
  SERVER_EXTRA_ARGS+=("server::penalty_shoot_outs=${PV_SERVER_PENALTY_SHOOT_OUTS}")
fi
if [ -n "${PV_SERVER_GOLDEN_GOAL:-}" ]; then
  SERVER_EXTRA_ARGS+=("server::golden_goal=${PV_SERVER_GOLDEN_GOAL}")
fi

echo "A iniciar rcssserver (coach=${COACH_ENABLED}, coach_w_referee=${COACH_W_REFEREE}, auto_mode=${AUTO_MODE}, port=${PORT}, extra=${SERVER_EXTRA_ARGS[*]:-none})..."
CMDLINE_FILE="${LOG_ROOT}/rcssserver_cmdline.txt"
{
  echo "rcssserver"
  echo "server::port=${PORT}"
  echo "server::coach_port=$((PORT + 1))"
  echo "server::olcoach_port=$((PORT + 2))"
  echo "server::coach=${COACH_ENABLED}"
  echo "server::coach_w_referee=${COACH_W_REFEREE}"
  echo "server::auto_mode=${AUTO_MODE}"
  for a in "${SERVER_EXTRA_ARGS[@]:-}"; do echo "${a}"; done
  echo "server::game_log_dir=${LOG_ROOT}"
  echo "server::text_log_dir=${LOG_ROOT}"
} > "${CMDLINE_FILE}"

rcssserver \
  server::port="${PORT}" \
  server::coach_port="$((PORT + 1))" \
  server::olcoach_port="$((PORT + 2))" \
  server::coach="${COACH_ENABLED}" \
  server::coach_w_referee="${COACH_W_REFEREE}" \
  server::auto_mode="${AUTO_MODE}" \
  ${SERVER_EXTRA_ARGS[@]+"${SERVER_EXTRA_ARGS[@]}"} \
  server::game_log_dir="${LOG_ROOT}" \
  server::text_log_dir="${LOG_ROOT}" \
  > "${LOG_ROOT}/rcssserver.log" 2>&1 &
SERVER_PID=$!
record_pid "${SERVER_PID}" "rcssserver"
sleep 4

case "${OPPONENT_NAME}" in
  HELIOS2025)
    echo "A iniciar HELIOS2025 (LEFT)..."
    (
      cd "${OPPONENT_RUNTIME_DIR}"
      ./start.sh > "${OPPONENT_LOG}" 2>&1
    ) &
    record_pid "$!" "helios_launcher"
    sleep 8
    harvest_port_pids
    if [ "$(agents_listening_on_port)" -lt 1 ]; then
      echo "ERRO: HELIOS2025 failed to start reliably." 1>&2
      echo "Command: ${OPPONENT_START_CMD}" 1>&2
      echo "Log: ${OPPONENT_LOG}" 1>&2
      sed -n '1,120p' "${OPPONENT_LOG}" 1>&2 || true
      exit 1
    fi
    ;;
  TitasDaRobotica)
    echo "A iniciar TitasDaRobotica (LEFT)..."
    (
      cd "${TITAS_DIR}"
      ./start.sh -h localhost -p "${PORT}" > "${OPPONENT_LOG}" 2>&1
    ) &
    record_pid "$!" "titas_launcher"
    sleep 15
    harvest_port_pids
    ;;
esac

echo "A iniciar Rinobot-Team (RIGHT)..."
(
  cd "${RUNTIME_DIR}"
  ./start.sh -h localhost -p "${PORT}" > "${LOG_ROOT}/rinobot.log" 2>&1
) &
record_pid "$!" "rinobot_launcher"
sleep 10
harvest_port_pids

PV_TRAINER_META_PATH="${PV_TRAINER_META_PATH:-${DEBUG_ROOT}/trainer_scenario.meta}"
export PV_TRAINER_META_PATH
if [ "${TRAINER_SCENARIO}" = "off" ] \
   || [ "${TRAINER_SCENARIO}" = "none" ] \
   || [ "${TRAINER_SCENARIO}" = "disabled" ] \
   || [ "${PV_NO_TRAINER:-0}" = "1" ]; then
  echo "Trainer desligado (PV_TRAINER_SCENARIO=${TRAINER_SCENARIO}); auto_mode=${AUTO_MODE}."
  sleep 3
else
  if [ "${TRAINER_SCENARIO}" = "safe_kickoff" ]; then
    echo "Verificando params efetivos de término (antes do kickoff)..."
    VERIFY_EXTRA_ARGS=(--expect-extra "${PV_SERVER_NR_EXTRA_HALFS:-0}")
    if [ "${PV_SERVER_PENALTY_SHOOT_OUTS:-false}" = "true" ] || [ "${PV_SERVER_PENALTY_SHOOT_OUTS:-false}" = "1" ]; then
      VERIFY_EXTRA_ARGS+=(--expect-penalties)
    fi
    python3 "${ROOT}/script/verify_server_termination_config.py" \
      "${LOG_ROOT}" \
      --timeout 60 \
      "${VERIFY_EXTRA_ARGS[@]}" \
      --out "${LOG_ROOT}/termination_config_verify.json" \
      || {
        echo "ERRO: CONFIGURATION_NOT_APPLIED — effective termination params mismatch" 1>&2
        cat "${LOG_ROOT}/termination_config_verify.json" 1>&2 || true
        exit 2
      }
  fi
  echo "A iniciar trainer ${TRAINER_SCENARIO} (port $((PORT + 1)); kickoff=(start))..."
  (
    cd "${ROOT}"
    PV_TRAINER_SCENARIO="${TRAINER_SCENARIO}" \
    PV_TRAINER_SHOOT_CASE="${PV_TRAINER_SHOOT_CASE:-}" \
    PV_TRAINER_CARRIER_UNUM="${PV_TRAINER_CARRIER_UNUM:-10}" \
    PV_TRAINER_FIELD_BLOCKER_LAYOUT="${PV_TRAINER_FIELD_BLOCKER_LAYOUT:-frontal}" \
    PV_TRAINER_META_PATH="${PV_TRAINER_META_PATH}" \
    PV_SAFE_KICKOFF_REFEREE_PROBE="${PV_SAFE_KICKOFF_REFEREE_PROBE:-0}" \
    PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES="${PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES:-800}" \
    ./build/src/sample_trainer -h localhost -p "$((PORT + 1))" \
      > "${LOG_ROOT}/trainer_${TRAINER_SCENARIO}.log" 2>&1
  ) &
  record_pid "$!" "sample_trainer"
  sleep 3
  harvest_port_pids
fi

# Runtime-observed referee config (not only requested argv).
python3 - <<'PY' "${LOG_ROOT}/referee_runtime.json" "${COACH_ENABLED}" "${COACH_W_REFEREE}" "${AUTO_MODE}" "${TRAINER_SCENARIO}" "${PORT}" "${PID_FILE}" "${PV_SERVER_NR_EXTRA_HALFS:-}" "${PV_SERVER_PENALTY_SHOOT_OUTS:-}" "${PV_SERVER_GOLDEN_GOAL:-}" "${LOG_ROOT}/termination_config_verify.json"
import json, sys, time
from pathlib import Path
out, coach, cwr, auto, scenario, port, pid_file = sys.argv[1:8]
req_extra, req_pen, req_gg, ver_path = sys.argv[8:12]
pids = []
pf = Path(pid_file)
if pf.is_file():
    for line in pf.read_text(encoding="utf-8").splitlines():
        if line.strip():
            parts = line.split(maxsplit=1)
            pids.append({"pid": int(parts[0]), "tag": parts[1] if len(parts) > 1 else ""})
observed = {
    "type": "referee_runtime",
    "wall_unix": int(time.time()),
    "port": int(port),
    "coach": coach.lower() in ("1", "true", "on", "yes"),
    "coach_w_referee": cwr.lower() in ("1", "true", "on", "yes"),
    "auto_mode": auto.lower() in ("1", "true", "on", "yes"),
    "trainer_scenario": scenario,
    "kickoff_command": "(start)" if scenario == "safe_kickoff" else None,
    "forbidden_actions": ["force_play_on_scenario", "change_mode_to_play_on"],
    "captured_pids": pids,
    "source": "run_real_match_isolated.sh argv+pid harvest",
}
if req_extra != "":
    observed["requested_termination"] = {
        "nr_extra_halfs": int(req_extra),
        "penalty_shoot_outs": req_pen.lower() in ("1", "true", "on", "yes"),
        "golden_goal": req_gg.lower() in ("1", "true", "on", "yes") if req_gg else False,
    }
ver = Path(ver_path)
if ver.is_file():
    try:
        v = json.loads(ver.read_text(encoding="utf-8"))
        observed["effective_termination"] = v.get("effective")
        observed["termination_verify_ok"] = bool(v.get("ok"))
    except Exception:
        observed["termination_verify_ok"] = False
if observed["coach"] and not observed["coach_w_referee"]:
    raise SystemExit("refusing to write runtime with coach without coach_w_referee")
Path(out).write_text(json.dumps(observed, indent=2) + "\n", encoding="utf-8")
print(json.dumps(observed, indent=2))
PY

echo "Match a correr ${DURATION}s..."
# Poll only for regulation time_over (do not use trainer:finished — it can precede time_over).
_elapsed=0
_poll=5
while [ "${_elapsed}" -lt "${DURATION}" ]; do
  if grep -q 'time_over' "${LOG_ROOT}/incomplete.rcg" 2>/dev/null; then
    echo "Early exit: time_over in incomplete.rcg after ${_elapsed}s (cap=${DURATION}s)"
    break
  fi
  if ls "${LOG_ROOT}"/*-vs-*.rcg >/dev/null 2>&1; then
    if grep -q 'time_over' "${LOG_ROOT}"/*-vs-*.rcg 2>/dev/null; then
      echo "Early exit: time_over in final rcg after ${_elapsed}s (cap=${DURATION}s)"
      break
    fi
  fi
  sleep "${_poll}"
  _elapsed=$((_elapsed + _poll))
done
if [ "${_elapsed}" -ge "${DURATION}" ]; then
  echo "Duration cap reached (${DURATION}s)"
fi

harvest_port_pids
cleanup
trap - EXIT INT TERM
sleep 3

# Trailing slash: only directories (never match_*.log files).
MATCH_DIR="$(ls -td "${DEBUG_ROOT}"/match_*/ 2>/dev/null | head -1 || true)"
MATCH_DIR="${MATCH_DIR%/}"
if [ -z "${MATCH_DIR}" ]; then
  echo "ERRO: no match dir under ${DEBUG_ROOT}" 1>&2
  exit 1
fi

DEST="${ARCHIVE_DIR}/match_${MATCH_INDEX}_$(basename "${MATCH_DIR}")"
cp -a "${MATCH_DIR}" "${DEST}"

mkdir -p "${DEST}/logs" "${DEST}/raw_match" "${DEST}/runtime_settings"
cp -a "${LOG_ROOT}/." "${DEST}/logs/" 2>/dev/null || true

if [ -f "${TEAM_SETTINGS_PATCH_PATH}" ]; then
  cp -a "${TEAM_SETTINGS_PATCH_PATH}" \
    "${DEST}/runtime_settings/$(basename "${TEAM_SETTINGS_PATCH_PATH}")"
fi
if [ -f "${RUNTIME_DIR}/data/settings/teams.conf" ]; then
  cp -a "${RUNTIME_DIR}/data/settings/teams.conf" \
    "${DEST}/runtime_settings/teams.conf"
fi
if [ -f "${OPPONENT_PROFILE_JSON}" ]; then
  cp -a "${OPPONENT_PROFILE_JSON}" \
    "${DEST}/runtime_settings/$(basename "${OPPONENT_PROFILE_JSON}")"
fi

for pattern in "*.rcg" "*.rcl" "*.rcg.gz" "*.rcl.gz"; do
  shopt -s nullglob
  for artifact in "${LOG_ROOT}"/${pattern}; do
    cp -a "${artifact}" "${DEST}/raw_match/"
  done
  shopt -u nullglob
done

# Enrich runtime JSON with first_play_on from trainer log if present
python3 - <<'PY' "${DEST}/logs"
import json, re
from pathlib import Path
log_root = Path(__import__("sys").argv[1])
rt = log_root / "referee_runtime.json"
first_po = None
pms = []
for tlog in log_root.glob("trainer_*.log"):
    for line in tlog.read_text(encoding="utf-8", errors="replace").splitlines():
        if "first_play_on cycle=" in line:
            m = re.search(r"first_play_on cycle=(\d+)", line)
            if m:
                first_po = int(m.group(1))
        if "playmode_change" in line:
            pms.append(line.strip())
data = {}
if rt.is_file():
    data = json.loads(rt.read_text(encoding="utf-8"))
data["first_play_on_cycle"] = first_po
data["playmode_changes_logged"] = pms[:100]
rt.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY

# Referee preflight — behavioral gate
PREFLIGHT_JSON="${DEST}/referee_preflight.json"
if python3 "${ROOT}/script/preflight_referee_validity.py" "${DEST}" \
    --out "${PREFLIGHT_JSON}" --port "${PORT}"; then
  echo "Referee preflight: VALID (${PREFLIGHT_JSON})"
else
  echo "Referee preflight: INVALID — see ${PREFLIGHT_JSON}" 1>&2
  if [ "${PV_FAIL_ON_INVALID_REFEREE:-1}" = "1" ]; then
    # still keep archive; fail the runner so acquires don't swallow invalid matches
    VALIDATION_JSON="${DEST}/archive_validation.json"
    python3 "${ROOT}/script/validate_match_archive.py" "${DEST}" \
      --json-out "${VALIDATION_JSON}" \
      --min-p9-decision-lines "${PV_VALIDATE_MIN_P9_DECISION_LINES:-50}" || true
    echo "Saved (invalid referee): ${DEST}"
    exit 3
  fi
fi

VALIDATION_JSON="${DEST}/archive_validation.json"
if python3 "${ROOT}/script/validate_match_archive.py" "${DEST}" \
    --json-out "${VALIDATION_JSON}" \
    --min-p9-decision-lines "${PV_VALIDATE_MIN_P9_DECISION_LINES:-50}"; then
  echo "Archive validation: VALID (${VALIDATION_JSON})"
else
  echo "Archive validation: INVALID — see ${VALIDATION_JSON}" 1>&2
  if [ "${PV_FAIL_ON_INVALID_ARCHIVE:-0}" = "1" ]; then
    exit 1
  fi
fi

echo "Saved: ${DEST}"
exit 0