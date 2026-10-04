#!/usr/bin/env python3
"""Analyze archived real-match events from rcg/rcl/log artifacts."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Deque, Dict, Iterable, List, Optional, Set, Tuple


INFO_RE = re.compile(r"^\(Info \(state (\d+) ([^ )]+) (\d+) (\d+)\)")
BALL_RE = re.compile(r"\(ball ([^ )]+) ([^ )]+) ([^ )]+) ([^ )]+)\)")
PLAYER_RE = re.compile(r"\(player ([lr]) (\d+)")
CARD_TOKEN_RE = re.compile(r"\b(yellow|red|card|sendoff|foul|penalty)\b", re.I)
RCL_TACKLE_RE = re.compile(r"^(\d+),\d+\s+Recv\s+([^:]+):.*\((tackle)\b")

RCG_TOOL = "/home/andrelcol/Desktop/pimentaoVerde/pimentao_verde_lib/bin/rcg2txt"
RCG_LIB_DIR = "/home/andrelcol/Desktop/pimentaoVerde/pimentao_verde_lib/lib"

SET_PLAY_KEYWORDS = (
    "free_kick",
    "goal_kick",
    "corner_kick",
    "kick_in",
    "offside",
    "foul",
    "back_pass",
    "ind_free_kick",
)

EXPECTED_FALSE_FLAGS = (
    "use_advanced_offensive_support",
    "use_advanced_offensive_support_v2",
    "use_centralizing_chain_dribble",
    "use_centralizing_final_third_dribble",
    "use_centrality_reward_evaluator",
    "use_approach_central_lane_reward",
    "use_central_lane_raw_best_tiebreak",
)

EXPECTED_TRUE = ("use_smart_shoot",)


@dataclass
class StateInfo:
    cycle: int
    playmode: str
    score_left: int
    score_right: int
    ball_x: float
    ball_y: float
    left_players: Set[int]
    right_players: Set[int]


@dataclass
class GoalEvent:
    cycle: int
    scoring_side: str
    playmode: str
    score_left: int
    score_right: int
    classified_as: str
    after_red_card: bool
    after_our_attack: bool


@dataclass
class SendoffEvent:
    cycle: int
    side: str
    missing_players: List[int]
    trigger: str


def load_first_jsonl(path: str) -> Dict[str, object]:
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                return json.loads(line)
    raise ValueError(f"no JSON rows in {path}")


def find_match_dirs(root: str) -> List[str]:
    if os.path.isfile(os.path.join(root, "match_meta.jsonl")):
        return [root]
    return sorted(
        path
        for path in glob.glob(os.path.join(root, "match_*"))
        if os.path.isdir(path) and os.path.isfile(os.path.join(path, "match_meta.jsonl"))
    )


def iter_decoded_rcg(rcg_path: str) -> Iterable[str]:
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = (
        f"{RCG_LIB_DIR}:{env.get('LD_LIBRARY_PATH', '')}"
        if env.get("LD_LIBRARY_PATH")
        else RCG_LIB_DIR
    )
    proc = subprocess.Popen(
        [RCG_TOOL, rcg_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        yield line.rstrip("\n")
    stderr = proc.stderr.read() if proc.stderr is not None else ""
    code = proc.wait()
    if code != 0:
        raise RuntimeError(f"rcg2txt failed for {rcg_path}: {stderr.strip()}")


def parse_rcl_tackles(rcl_path: Optional[str], team_name: str) -> Dict[int, List[int]]:
    tackles: Dict[int, List[int]] = defaultdict(list)
    if not rcl_path or not os.path.isfile(rcl_path):
        return tackles
    prefix = f"{team_name}_"
    with open(rcl_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            match = RCL_TACKLE_RE.search(line)
            if not match:
                continue
            cycle = int(match.group(1))
            actor = match.group(2)
            if not actor.startswith(prefix):
                continue
            try:
                unum = int(actor[len(prefix) :])
            except ValueError:
                continue
            tackles[cycle].append(unum)
    return tackles


def ball_team_x(raw_x: float, our_side: str) -> float:
    return raw_x if our_side == "left" else -raw_x


def classify_goal(
    cycle: int,
    playmode: str,
    recent_states: Iterable[StateInfo],
    our_side: str,
) -> Tuple[str, bool, bool]:
    states = [state for state in recent_states if state.cycle <= cycle]
    recent_30 = [state for state in states if cycle - state.cycle <= 30]
    recent_modes = [state.playmode for state in recent_30]
    if "penalty" in playmode or any("penalty" in mode for mode in recent_modes):
        kind = "penalty"
    elif any(any(keyword in mode for keyword in SET_PLAY_KEYWORDS) for mode in recent_modes):
        kind = "set_play"
    else:
        kind = "open_play"

    our_player_counts = [
        len(state.left_players) if our_side == "left" else len(state.right_players)
        for state in recent_30
    ]
    after_red_card = any(count < 11 for count in our_player_counts)

    recent_team_x = [ball_team_x(state.ball_x, our_side) for state in recent_30]
    after_our_attack = any(x > 15.0 for x in recent_team_x)

    if kind == "open_play" and after_our_attack:
        kind = "after_our_attack_counter"

    return kind, after_red_card, after_our_attack


def parse_rcg_events(match_dir: str, meta: Dict[str, object]) -> Dict[str, object]:
    matches = []
    for pattern in ("raw_match/*.rcg", "raw_match/*.rcg.gz"):
        matches.extend(glob.glob(os.path.join(match_dir, pattern)))
    rcg_path = matches[0] if matches else None
    if rcg_path is None:
        raise FileNotFoundError(f"no rcg artifact under {match_dir}")

    rcl_matches = []
    for pattern in ("raw_match/*.rcl", "raw_match/*.rcl.gz"):
        rcl_matches.extend(glob.glob(os.path.join(match_dir, pattern)))
    rcl_path = rcl_matches[0] if rcl_matches else None

    team_name = str(meta.get("team", "Rinobot-Team"))
    our_side = str(meta.get("side", "right")).lower()
    opponent_name = str(meta.get("opponent", "unknown"))

    tackles = parse_rcl_tackles(rcl_path, team_name)
    recent_states: Deque[StateInfo] = deque(maxlen=64)
    playmode_changes: List[Tuple[int, str]] = []
    foul_events: List[Tuple[int, str]] = []
    explicit_card_lines: List[Tuple[int, str]] = []
    sendoffs: List[SendoffEvent] = []
    goals: List[GoalEvent] = []

    prev_state: Optional[StateInfo] = None
    final_state: Optional[StateInfo] = None

    for line in iter_decoded_rcg(rcg_path):
        if CARD_TOKEN_RE.search(line) and not line.startswith("(Init "):
            cycle_match = INFO_RE.search(line)
            cycle = int(cycle_match.group(1)) if cycle_match else -1
            explicit_card_lines.append((cycle, line))

        info = INFO_RE.match(line)
        if not info:
            continue

        cycle = int(info.group(1))
        playmode = info.group(2)
        score_left = int(info.group(3))
        score_right = int(info.group(4))

        ball_match = BALL_RE.search(line)
        if not ball_match:
            continue
        bx = float(ball_match.group(1))
        by = float(ball_match.group(2))

        left_players: Set[int] = set()
        right_players: Set[int] = set()
        for side, unum_text in PLAYER_RE.findall(line):
            if side == "l":
                left_players.add(int(unum_text))
            else:
                right_players.add(int(unum_text))

        state = StateInfo(
            cycle=cycle,
            playmode=playmode,
            score_left=score_left,
            score_right=score_right,
            ball_x=bx,
            ball_y=by,
            left_players=left_players,
            right_players=right_players,
        )

        if prev_state is None or prev_state.playmode != playmode:
            playmode_changes.append((cycle, playmode))
            if any(keyword in playmode for keyword in ("foul", "penalty", "free_kick", "corner_kick", "kick_in", "goal_kick", "offside")):
                foul_events.append((cycle, playmode))

        if prev_state is not None:
            if score_left != prev_state.score_left or score_right != prev_state.score_right:
                scoring_side = "l" if score_left > prev_state.score_left else "r"
                kind, after_red_card, after_our_attack = classify_goal(
                    cycle, playmode, recent_states, our_side
                )
                goals.append(
                    GoalEvent(
                        cycle=cycle,
                        scoring_side=scoring_side,
                        playmode=playmode,
                        score_left=score_left,
                        score_right=score_right,
                        classified_as=kind,
                        after_red_card=after_red_card,
                        after_our_attack=after_our_attack,
                    )
                )

            if len(left_players) < len(prev_state.left_players):
                missing = sorted(prev_state.left_players - left_players)
                sendoffs.append(SendoffEvent(cycle, "l", missing, "player_count_drop"))
            if len(right_players) < len(prev_state.right_players):
                missing = sorted(prev_state.right_players - right_players)
                sendoffs.append(SendoffEvent(cycle, "r", missing, "player_count_drop"))

        recent_states.append(state)
        prev_state = state
        final_state = state

    if final_state is None:
        raise RuntimeError(f"no Info states decoded from {rcg_path}")

    our_score = final_state.score_left if our_side == "left" else final_state.score_right
    their_score = final_state.score_right if our_side == "left" else final_state.score_left
    our_sendoffs = [event for event in sendoffs if event.side == ("l" if our_side == "left" else "r")]
    their_sendoffs = [event for event in sendoffs if event.side != ("l" if our_side == "left" else "r")]

    sendoff_tackle_context = []
    for event in our_sendoffs:
        nearby_tackles: List[Tuple[int, List[int]]] = []
        for cycle in range(max(0, event.cycle - 10), event.cycle + 1):
            if tackles.get(cycle):
                nearby_tackles.append((cycle, sorted(tackles[cycle])))
        sendoff_tackle_context.append(
            {
                "cycle": event.cycle,
                "players": event.missing_players,
                "nearby_tackles": nearby_tackles,
            }
        )

    return {
        "rcg_path": rcg_path,
        "rcl_path": rcl_path,
        "team_name": team_name,
        "opponent_name": opponent_name,
        "our_side": our_side,
        "final_score_us": our_score,
        "final_score_them": their_score,
        "playmode_changes": playmode_changes,
        "foul_events": foul_events,
        "explicit_card_lines": explicit_card_lines,
        "sendoffs_us": our_sendoffs,
        "sendoffs_them": their_sendoffs,
        "sendoff_tackle_context": sendoff_tackle_context,
        "goals": goals,
    }


def load_runtime_settings(match_dir: str) -> Dict[str, object]:
    settings_path = os.path.join(match_dir, "runtime_settings", "pimentao_verde.json")
    if not os.path.isfile(settings_path):
        return {}
    with open(settings_path, encoding="utf-8") as f:
        return json.load(f)


def flags_audit(match_dir: str, meta: Dict[str, object]) -> Dict[str, object]:
    runtime_settings = load_runtime_settings(match_dir)
    chain = runtime_settings.get("ChainAction", {}) if isinstance(runtime_settings, dict) else {}
    offensive = runtime_settings.get("OffensiveMove", {}) if isinstance(runtime_settings, dict) else {}
    game_analysis = runtime_settings.get("GameAnalysis", {}) if isinstance(runtime_settings, dict) else {}

    problems: List[str] = []
    runtime_false_flags = {
        "use_advanced_offensive_support": bool(offensive.get("UseAdvancedOffensiveSupport", meta.get("use_advanced_offensive_support", False))),
        "use_advanced_offensive_support_v2": bool(offensive.get("UseAdvancedOffensiveSupportV2", meta.get("use_advanced_offensive_support_v2", False))),
        "use_centralizing_chain_dribble": bool(chain.get("UseCentralizingChainDribble", meta.get("use_centralizing_chain_dribble", False))),
        "use_centralizing_final_third_dribble": bool(chain.get("UseCentralizingFinalThirdDribble", meta.get("use_centralizing_final_third_dribble", False))),
        "use_centrality_reward_evaluator": bool(chain.get("UseCentralityRewardEvaluator", meta.get("use_centrality_reward_evaluator", False))),
        "use_approach_central_lane_reward": bool(chain.get("UseApproachCentralLaneReward", meta.get("use_approach_central_lane_reward", False))),
        "use_central_lane_raw_best_tiebreak": bool(chain.get("UseCentralLaneRawBestTieBreak", meta.get("use_central_lane_raw_best_tiebreak", False))),
        "use_side_aware_shoot_goal": bool(runtime_settings.get("UseSideAwareShootGoal", False)),
    }
    for flag, active in runtime_false_flags.items():
        if active:
            problems.append(f"{flag}=true")
    for flag in EXPECTED_TRUE:
        if flag == "use_smart_shoot":
            active = bool(runtime_settings.get("UseSmartShoot", meta.get(flag, False)))
        else:
            active = bool(meta.get(flag, False))
        if not active:
            problems.append(f"{flag}=false")
    if runtime_settings and not bool(game_analysis.get("EnableGameAnalysisLog", False)):
        problems.append("enable_game_analysis_log=false")
    return {
        "ok": not problems,
        "problems": problems,
    }


def analyze_root(root: str) -> Dict[str, object]:
    matches = []
    for match_dir in find_match_dirs(root):
        meta = load_first_jsonl(os.path.join(match_dir, "match_meta.jsonl"))
        rcg = parse_rcg_events(match_dir, meta)
        rcg["match_dir"] = match_dir
        rcg["meta"] = meta
        rcg["flags"] = flags_audit(match_dir, meta)
        matches.append(rcg)
    return {"root": root, "matches": matches}


def summarize(analysis: Dict[str, object]) -> None:
    matches: List[Dict[str, object]] = analysis["matches"]  # type: ignore[assignment]
    print(f"MATCH_EVENT_AUDIT matches={len(matches)}")
    print("MATCH_FOLDERS:")
    for match in matches:
        print(f"  {match['match_dir']}")

    print("\n=== FINAL SCORES ===")
    for match in matches:
        print(
            f"  {os.path.basename(str(match['match_dir']))}: "
            f"{match['final_score_us']}-{match['final_score_them']}"
        )

    print("\n=== GOALS CONCEDED ===")
    conceded_total = 0
    for match in matches:
        our_side = str(match["our_side"])
        them_side = "r" if our_side == "left" else "l"
        conceded = [goal for goal in match["goals"] if goal.scoring_side == them_side]
        conceded_total += len(conceded)
        for goal in conceded:
            print(
                f"  {os.path.basename(str(match['match_dir']))}: cycle={goal.cycle} "
                f"playmode={goal.playmode} classified={goal.classified_as} "
                f"score={goal.score_left}-{goal.score_right} "
                f"after_red_card={goal.after_red_card} after_our_attack={goal.after_our_attack}"
            )
    if conceded_total == 0:
        print("  none")

    print("\n=== FOUL / PENALTY / SET-PLAY MODES ===")
    foul_total = 0
    for match in matches:
        for cycle, playmode in match["foul_events"]:
            foul_total += 1
            print(f"  {os.path.basename(str(match['match_dir']))}: cycle={cycle} playmode={playmode}")
    if foul_total == 0:
        print("  none")

    print("\n=== CARDS / SENDOFFS ===")
    sendoff_total = 0
    explicit_total = 0
    for match in matches:
        for cycle, line in match["explicit_card_lines"]:
            explicit_total += 1
            print(f"  {os.path.basename(str(match['match_dir']))}: explicit cycle={cycle} line={line[:160]}")
        for event in match["sendoffs_us"]:
            sendoff_total += 1
            print(
                f"  {os.path.basename(str(match['match_dir']))}: us sendoff cycle={event.cycle} "
                f"players={event.missing_players}"
            )
        for event in match["sendoffs_them"]:
            sendoff_total += 1
            print(
                f"  {os.path.basename(str(match['match_dir']))}: them sendoff cycle={event.cycle} "
                f"players={event.missing_players}"
            )
    if explicit_total == 0 and sendoff_total == 0:
        print("  none")

    print("\n=== SENDOFF VS TACKLE CONTEXT ===")
    tackle_context_total = 0
    for match in matches:
        for ctx in match["sendoff_tackle_context"]:
            tackle_context_total += 1
            print(
                f"  {os.path.basename(str(match['match_dir']))}: cycle={ctx['cycle']} "
                f"players={ctx['players']} nearby_tackles={ctx['nearby_tackles']}"
            )
    if tackle_context_total == 0:
        print("  none")

    print("\n=== FLAG AUDIT ===")
    for match in matches:
        status = "ok" if match["flags"]["ok"] else "problem"
        problems = match["flags"]["problems"]
        print(
            f"  {os.path.basename(str(match['match_dir']))}: {status}"
            + ("" if not problems else f" ({', '.join(problems)})")
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="archive root or single archived match dir")
    args = ap.parse_args()
    analysis = analyze_root(args.root)
    summarize(analysis)


if __name__ == "__main__":
    main()
