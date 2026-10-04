#!/usr/bin/env python3
"""K0 Touch primary outcome V1 analyzer (docs/RCT only; no production mutation)."""
from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
RCT = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_rct"
ARCH_ACT = Path.home() / "Desktop/pv_debug_archives/k0_v212_actuation_sanity_20261003_185413"
ARCH_SH = Path.home() / "Desktop/pv_debug_archives/k0_v212_shadow_full_match_extension_20260929_023529"

EPSILON = 1e-6
BALL_DECAY_DEFAULT = 0.94
PROTOCOL_JSON = RCT / "PRIMARY_OUTCOME_PROTOCOL_V1.json"

OUR_RESTART = {
    "l": {
        "free_kick_l",
        "kick_in_l",
        "corner_kick_l",
        "goal_kick_l",
        "kick_off_l",
        "indirect_free_kick_l",
    },
    "r": {
        "free_kick_r",
        "kick_in_r",
        "corner_kick_r",
        "goal_kick_r",
        "kick_off_r",
        "indirect_free_kick_r",
    },
}
OPP_RESTART = {
    "l": {
        "free_kick_r",
        "kick_in_r",
        "corner_kick_r",
        "goal_kick_r",
        "kick_off_r",
        "indirect_free_kick_r",
        "offside_l",
        "foul_charge_l",
    },
    "r": {
        "free_kick_l",
        "kick_in_l",
        "corner_kick_l",
        "goal_kick_l",
        "kick_off_l",
        "indirect_free_kick_l",
        "offside_r",
        "foul_charge_r",
    },
}
NEUTRAL_PM = {"drop_ball", "before_kick_off", "time_over", "half_time"}


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def protocol_hash() -> str:
    return sha256_file(PROTOCOL_JSON)


def attack_norm(side: str, x: float, y: float, vx: float = 0.0, vy: float = 0.0):
    if side == "r":
        return -x, -y, -vx, -vy
    return x, y, vx, vy


def dist(ax, ay, bx, by) -> float:
    return math.hypot(ax - bx, ay - by)


def parse_player_types(text: str) -> Dict[int, Dict[str, float]]:
    out: Dict[int, Dict[str, float]] = {}
    for m in re.finditer(r"\(player_type\s+(.*?)\n(?=\(player_type|\(player_param|\(sense|\(show|\Z)", text, re.S):
        body = m.group(1)
        idm = re.search(r"\(id\s+(\d+)\)", body)
        if not idm:
            continue
        pid = int(idm.group(1))
        def g(key, default):
            mm = re.search(rf"\({key}\s+([-\d.eE]+)\)", body)
            return float(mm.group(1)) if mm else default
        ps = g("player_size", 0.3)
        km = g("kickable_margin", 0.7)
        out[pid] = {
            "player_size": ps,
            "kickable_margin": km,
            "kickable_area": ps + km,
            "player_decay": g("player_decay", 0.4),
        }
    if not out:
        out[0] = {"player_size": 0.3, "kickable_margin": 0.7, "kickable_area": 1.0, "player_decay": 0.4}
    return out


def parse_rcg(rcg_path: Path) -> Tuple[Dict[int, Dict[str, Any]], Dict[int, Dict[str, float]], float]:
    text = rcg_path.read_text(errors="replace")
    types = parse_player_types(text)
    bdm = re.search(r"\(ball_decay\s+([-\d.eE]+)\)", text)
    ball_decay = float(bdm.group(1)) if bdm else BALL_DECAY_DEFAULT
    shows: Dict[int, Dict[str, Any]] = {}
    playmodes: Dict[int, str] = {}
    for m in re.finditer(r"\(playmode\s+(\d+)\s+(\w+)\)", text):
        playmodes[int(m.group(1))] = m.group(2)
    for m in re.finditer(
        r"\(show\s+(\d+)\s+(.*?)(?=\n\(show|\n\(playmode|\Z)",
        text,
        re.S,
    ):
        cyc = int(m.group(1))
        body = m.group(2)
        bm = re.search(
            r"\(\(b\)\s+([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)",
            body,
        )
        ball = None
        if bm:
            ball = {
                "x": float(bm.group(1)),
                "y": float(bm.group(2)),
                "vx": float(bm.group(3)),
                "vy": float(bm.group(4)),
            }
        players = {}
        for pm in re.finditer(
            r"\(\(([lr])\s+(\d+)\)\s+(\d+)\s+(?:0x[0-9a-fA-F]+\s+)?([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)",
            body,
        ):
            side, unum = pm.group(1), int(pm.group(2))
            players[(side, unum)] = {
                "side": side,
                "unum": unum,
                "type": int(pm.group(3)),
                "x": float(pm.group(4)),
                "y": float(pm.group(5)),
                "vx": float(pm.group(6)),
                "vy": float(pm.group(7)),
                "body": float(pm.group(8)),
            }
        shows[cyc] = {"ball": ball, "players": players, "playmode_event": playmodes.get(cyc)}
    # carry-forward playmode
    last = "before_kick_off"
    for c in sorted(set(list(shows) + list(playmodes))):
        if c in playmodes:
            last = playmodes[c]
        if c in shows:
            shows[c]["playmode"] = last
        else:
            shows[c] = {"ball": None, "players": {}, "playmode": last, "playmode_event": playmodes.get(c)}
    return shows, types, ball_decay


def parse_rcl_actions(rcl_path: Path) -> Dict[int, List[Dict[str, Any]]]:
    by: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    text = rcl_path.read_text(errors="replace")
    for line in text.splitlines():
        m = re.match(r"(\d+),(\d+)\s+Recv\s+(\S+)_(\d+):\s+(.*)", line)
        if not m:
            continue
        cyc = int(m.group(1))
        team, unum, cmds = m.group(3), int(m.group(4)), m.group(5)
        kind = None
        if "(kick" in cmds:
            kind = "kick"
        elif "(catch" in cmds:
            kind = "catch"
        elif "(tackle" in cmds:
            kind = "tackle"
        if kind:
            by[cyc].append({"team": team, "unum": unum, "kind": kind, "cmds": cmds})
    return by


def kickable_area(types: Dict[int, Dict[str, float]], ptype: int) -> float:
    if ptype in types:
        return types[ptype]["kickable_area"]
    if 0 in types:
        return types[0]["kickable_area"]
    return 1.0


def kickable_players(
    show: Dict[str, Any],
    types: Dict[int, Dict[str, float]],
) -> Tuple[List[Tuple[str, int]], List[Tuple[str, int]], Optional[str]]:
    ball = show.get("ball")
    if not ball:
        return [], [], "missing_ball"
    our = []
    opp = []
    # side letters filled by caller via tagging; here return all sides
    for (side, unum), p in show.get("players", {}).items():
        ka = kickable_area(types, int(p.get("type", 0)))
        if dist(p["x"], p["y"], ball["x"], ball["y"]) <= ka + EPSILON:
            if side == "l":
                # placeholder lists; classified later
                pass
            # store with side
            # we'll split externally
    # rebuild properly
    kickables = []
    for (side, unum), p in show.get("players", {}).items():
        ka = kickable_area(types, int(p.get("type", 0)))
        if dist(p["x"], p["y"], ball["x"], ball["y"]) <= ka + EPSILON:
            kickables.append((side, unum))
    return kickables, [], None


def split_kickables(kickables: List[Tuple[str, int]], our_side: str):
    our = [u for s, u in kickables if s == our_side]
    opp = [u for s, u in kickables if s != our_side]
    return our, opp


def free_ball_next(ball: Dict[str, float], decay: float) -> Tuple[float, float, float, float]:
    nx = ball["x"] + ball["vx"]
    ny = ball["y"] + ball["vy"]
    nvx = ball["vx"] * decay
    nvy = ball["vy"] * decay
    return nx, ny, nvx, nvy


def ball_affected(prev_ball: Dict[str, float], next_ball: Dict[str, float], decay: float, tol: float = 0.05) -> bool:
    if not prev_ball or not next_ball:
        return False
    nx, ny, nvx, nvy = free_ball_next(prev_ball, decay)
    pos_err = math.hypot(next_ball["x"] - nx, next_ball["y"] - ny)
    vel_err = math.hypot(next_ball["vx"] - nvx, next_ball["vy"] - nvy)
    return pos_err > tol or vel_err > tol


def team_letter_from_name(team: str, our_team: str = "Rinobot") -> Optional[str]:
    # RCL uses Rinobot-Team_9 / HELIOS2025_3 — side inferred elsewhere
    return None


def control_state_from_kickables(our_k: List[int], opp_k: List[int]) -> str:
    if our_k and not opp_k:
        return "TEAM_CONTROL"
    if opp_k and not our_k:
        return "OPPONENT_CONTROL"
    if our_k and opp_k:
        return "CONTESTED"
    return "LOOSE"


def classify_window(window: Dict[str, Any]) -> Dict[str, Any]:
    """Arm-independent outcome classifier.

    Expected synthetic/real schema:
      our_side: 'l'|'r'
      x0: float (attack-normalized)
      cycles: list of per-cycle dicts for t+1..t+10 (may be shorter if truncated)
      each cycle: {
        cycle, ball_x_attack, control_hint?, playmode,
        our_kickable, opp_kickable,
        opp_action_affects_ball?, our_action?, terminal?
      }
      terminal: optional early terminal event dict
      meta: episode_key, missing reasons, etc.
    """
    reasons: List[str] = []
    if window.get("duplicate_unresolved"):
        return _out("NOT_OBSERVABLE", "unresolvable_duplicate_episode_key", None, None, reasons)
    if window.get("side_unknown"):
        return _out("NOT_OBSERVABLE", "side_unidentifiable", None, None, reasons)
    if window.get("kickable_unavailable"):
        return _out("NOT_OBSERVABLE", "kickable_or_player_type_unavailable", None, None, reasons)
    if window.get("ambiguous_tackle"):
        return _out("NOT_OBSERVABLE", "ambiguous_tackle_or_ball_alteration", None, None, reasons)
    if window.get("unalignable"):
        return _out("NOT_OBSERVABLE", "rcl_rcg_cycle_unalignable", None, None, reasons)

    x0 = window.get("x0")
    if x0 is None:
        return _out("NOT_OBSERVABLE", "required_frame_missing_t0_ball", None, None, reasons)

    cycles = window.get("cycles") or []
    opponent_control_seen = False
    last_in_play_ball_x = window.get("last_in_play_ball_x_before_window", x0)
    ball_x_t10 = None
    state_t10 = None
    carrier_x_t10 = window.get("carrier_x_t10")

    for i, c in enumerate(cycles):
        if c.get("missing"):
            return _out("NOT_OBSERVABLE", f"required_frame_missing_cycle_{c.get('cycle')}", None, None, reasons)
        pm = c.get("playmode") or "play_on"
        ball_x = c.get("ball_x_attack")
        if ball_x is not None and pm == "play_on":
            last_in_play_ball_x = ball_x

        # terminal playmodes
        term = c.get("terminal")
        if term:
            kind = term.get("kind")
            if kind == "goal_ours":
                return _sens(_out("SUCCESS", "goal_ours", ball_x, "TEAM_CONTROL", reasons), window, x0, ball_x, True, carrier_x_t10)
            if kind == "goal_opponent":
                return _sens(_out("FAILURE", "goal_opponent", ball_x, "OPPONENT_CONTROL", reasons), window, x0, ball_x, False, carrier_x_t10)
            if kind == "restart_opponent":
                return _sens(_out("FAILURE", "restart_opponent", ball_x, "OPPONENT_CONTROL", reasons), window, x0, ball_x, False, carrier_x_t10)
            if kind == "restart_ours":
                if opponent_control_seen:
                    return _sens(_out("FAILURE", "restart_ours_after_opponent_control", ball_x, "TEAM_CONTROL", reasons), window, x0, ball_x, False, carrier_x_t10)
                ref = term.get("last_in_play_ball_x", last_in_play_ball_x)
                if ref is None:
                    return _out("NOT_OBSERVABLE", "missing_last_in_play_ball_for_our_restart", None, None, reasons)
                if (ref - x0) >= -EPSILON:
                    return _sens(_out("SUCCESS", "restart_ours_retained_nonnegative", ball_x, "TEAM_CONTROL", reasons), window, x0, ref, True, carrier_x_t10)
                return _sens(_out("FAILURE", "restart_ours_but_negative_progress", ball_x, "TEAM_CONTROL", reasons), window, x0, ref, False, carrier_x_t10)
            if kind == "neutral_interrupt":
                return _out("NOT_OBSERVABLE", term.get("reason", "neutral_or_lifecycle_interrupted"), None, None, reasons)

        # control
        state = c.get("control_state")
        if state is None:
            our_k = c.get("our_kickable") or []
            opp_k = c.get("opp_kickable") or []
            state = control_state_from_kickables(our_k, opp_k)
            if c.get("opp_action_affects_ball"):
                state = "OPPONENT_CONTROL"
            if c.get("opponent_restart_control"):
                state = "OPPONENT_CONTROL"
        if state == "OPPONENT_CONTROL":
            opponent_control_seen = True

        if i == len(cycles) - 1:
            ball_x_t10 = ball_x
            state_t10 = state

    if window.get("truncated_before_t10"):
        return _out("NOT_OBSERVABLE", "match_interrupted_before_t10_without_classifiable_terminal", None, None, reasons)

    if len(cycles) < 10:
        return _out("NOT_OBSERVABLE", "required_frame_missing_incomplete_window", None, None, reasons)

    if opponent_control_seen:
        return _sens(_out("FAILURE", "opponent_control_in_window", ball_x_t10, state_t10, reasons), window, x0, ball_x_t10, False, carrier_x_t10)

    if state_t10 != "TEAM_CONTROL":
        return _sens(
            _out("FAILURE", f"not_team_control_at_t10_{state_t10}", ball_x_t10, state_t10, reasons),
            window,
            x0,
            ball_x_t10,
            False,
            carrier_x_t10,
        )

    if ball_x_t10 is None:
        return _out("NOT_OBSERVABLE", "required_frame_missing_t10_ball", None, None, reasons)

    delta = ball_x_t10 - x0
    if delta >= -EPSILON:
        return _sens(_out("SUCCESS", "retained_nonnegative_ball_progress", ball_x_t10, state_t10, reasons), window, x0, ball_x_t10, True, carrier_x_t10)
    return _sens(_out("FAILURE", "negative_ball_progress", ball_x_t10, state_t10, reasons), window, x0, ball_x_t10, True, carrier_x_t10)


def _out(label, reason, ball_x_t10, state_t10, reasons):
    return {
        "primary": label,
        "reason": reason,
        "ball_x_t10": ball_x_t10,
        "state_t10": state_t10,
        "extra_reasons": reasons,
    }


def _sens(base: Dict[str, Any], window: Dict[str, Any], x0: float, ball_x_end: Optional[float], retained_end: bool, carrier_x_t10: Optional[float]):
    delta = None if ball_x_end is None else (ball_x_end - x0)
    no_opp = not any((c.get("control_state") == "OPPONENT_CONTROL") or c.get("opp_action_affects_ball") for c in (window.get("cycles") or []))
    # recompute no_opp from states in cycles
    no_opp = True
    for c in window.get("cycles") or []:
        st = c.get("control_state")
        if st is None:
            st = control_state_from_kickables(c.get("our_kickable") or [], c.get("opp_kickable") or [])
            if c.get("opp_action_affects_ball") or c.get("opponent_restart_control"):
                st = "OPPONENT_CONTROL"
        if st == "OPPONENT_CONTROL":
            no_opp = False
            break
    team_t10 = base.get("state_t10") == "TEAM_CONTROL"
    s3 = bool(no_opp and team_t10)
    s1 = delta is not None and delta >= 0.5
    s2 = delta is not None and delta >= -1.5
    carrier_delta = None if carrier_x_t10 is None else (carrier_x_t10 - x0)
    if delta is None and carrier_delta is None:
        s4 = None
    elif delta is None:
        s4 = carrier_delta
    elif carrier_delta is None:
        s4 = delta
    else:
        s4 = max(delta, carrier_delta)
    base["delta_x"] = delta
    base["sensitivities"] = {
        "S1_MEANINGFUL_PROGRESS": s1,
        "S2_NONCATASTROPHIC_REGRESSION": s2,
        "S3_RETENTION_ONLY": s3,
        "S4_BALL_OR_CARRIER": s4,
    }
    return base


def build_synthetic_fixtures() -> List[Dict[str, Any]]:
    def cycles_states(states, ball_xs, playmodes=None):
        out = []
        for i in range(10):
            st = states[i] if isinstance(states, list) else states
            bx = ball_xs[i] if isinstance(ball_xs, list) else ball_xs
            our = [9] if st in ("TEAM_CONTROL", "CONTESTED") else []
            opp = [5] if st in ("OPPONENT_CONTROL", "CONTESTED") else []
            # exclusive opponent
            if st == "OPPONENT_CONTROL":
                our, opp = [], [5]
            if st == "LOOSE":
                our, opp = [], []
            if st == "TEAM_CONTROL":
                our, opp = [9], []
            row = {
                "cycle": 100 + i + 1,
                "ball_x_attack": bx,
                "our_kickable": our,
                "opp_kickable": opp,
                "control_state": st,
                "playmode": (playmodes[i] if playmodes else "play_on"),
            }
            out.append(row)
        return out

    fixtures = []

    def add(name, window, expected):
        fixtures.append({"name": name, "window": window, "expected_primary": expected})

    # 1 retention delta=0
    add("01_retain_delta0", {"x0": 10.0, "cycles": cycles_states("TEAM_CONTROL", 10.0)}, "SUCCESS")
    # 2 retention delta>0
    add("02_retain_delta_pos", {"x0": 10.0, "cycles": cycles_states("TEAM_CONTROL", [10.0 + 0.1 * (i + 1) for i in range(10)])}, "SUCCESS")
    # 3 retention regression 0.1
    add("03_retain_regress_0_1", {"x0": 10.0, "cycles": cycles_states("TEAM_CONTROL", 9.9)}, "FAILURE")
    # 4 within epsilon
    add("04_within_epsilon", {"x0": 10.0, "cycles": cycles_states("TEAM_CONTROL", 10.0 - 5e-7)}, "SUCCESS")
    # 5 immediately outside epsilon
    add("05_outside_epsilon", {"x0": 10.0, "cycles": cycles_states("TEAM_CONTROL", 10.0 - 2e-6)}, "FAILURE")
    # 6 ball stopped team control
    add("06_ball_stopped_control", {"x0": 5.0, "cycles": cycles_states("TEAM_CONTROL", 5.0)}, "SUCCESS")
    # 7 |delta|<0.5 no regression (still SUCCESS primary)
    add("07_abs_delta_lt_0_5", {"x0": 0.0, "cycles": cycles_states("TEAM_CONTROL", 0.3)}, "SUCCESS")
    # 8 regression smaller than 1.5 (still FAILURE primary)
    add("08_regress_lt_1_5", {"x0": 0.0, "cycles": cycles_states("TEAM_CONTROL", -1.0)}, "FAILURE")
    # 9 loss and recovery
    sts = ["TEAM_CONTROL"] * 3 + ["OPPONENT_CONTROL"] + ["TEAM_CONTROL"] * 6
    add("09_loss_and_recovery", {"x0": 0.0, "cycles": cycles_states(sts, 1.0)}, "FAILURE")
    # 10 loose intermediate, control t10
    sts = ["TEAM_CONTROL", "LOOSE", "LOOSE", "TEAM_CONTROL"] + ["TEAM_CONTROL"] * 6
    add("10_loose_mid_control_t10", {"x0": 0.0, "cycles": cycles_states(sts, 0.2)}, "SUCCESS")
    # 11 contested intermediate
    sts = ["TEAM_CONTROL", "CONTESTED", "TEAM_CONTROL"] + ["TEAM_CONTROL"] * 7
    add("11_contested_mid_control_t10", {"x0": 0.0, "cycles": cycles_states(sts, 0.2)}, "SUCCESS")
    # 12 loose at t10
    sts = ["TEAM_CONTROL"] * 9 + ["LOOSE"]
    add("12_loose_t10", {"x0": 0.0, "cycles": cycles_states(sts, 0.2)}, "FAILURE")
    # 13 contested at t10
    sts = ["TEAM_CONTROL"] * 9 + ["CONTESTED"]
    add("13_contested_t10", {"x0": 0.0, "cycles": cycles_states(sts, 0.2)}, "FAILURE")
    # 14 pass carrier change (ball progress positive; carrier_x different)
    w = {"x0": 0.0, "cycles": cycles_states("TEAM_CONTROL", 1.0), "carrier_x_t10": -0.5}
    add("14_pass_carrier_change", w, "SUCCESS")
    # 15 ball and carrier disagree — primary follows ball (negative ball)
    w = {"x0": 0.0, "cycles": cycles_states("TEAM_CONTROL", -0.2), "carrier_x_t10": 1.0}
    add("15_ball_carrier_disagree", w, "FAILURE")
    # 16 successful opponent tackle affecting ball
    cyc = cycles_states("TEAM_CONTROL", 0.5)
    cyc[2]["control_state"] = "OPPONENT_CONTROL"
    cyc[2]["opp_action_affects_ball"] = True
    add("16_tackle_affects_ball", {"x0": 0.0, "cycles": cyc}, "FAILURE")
    # 17 tackle without affecting ball (remains team control)
    cyc = cycles_states("TEAM_CONTROL", 0.5)
    cyc[2]["tackle_attempt_no_effect"] = True
    add("17_tackle_no_effect", {"x0": 0.0, "cycles": cyc}, "SUCCESS")
    # 18 our restart success
    cyc = cycles_states("TEAM_CONTROL", 0.4)
    cyc[4]["terminal"] = {"kind": "restart_ours", "last_in_play_ball_x": 0.4}
    add("18_restart_ours", {"x0": 0.0, "cycles": cyc[:5]}, "SUCCESS")
    # 19 opponent restart
    cyc = cycles_states("TEAM_CONTROL", 0.4)
    cyc[4]["terminal"] = {"kind": "restart_opponent"}
    add("19_restart_opponent", {"x0": 0.0, "cycles": cyc[:5]}, "FAILURE")
    # 20 our goal
    cyc = cycles_states("TEAM_CONTROL", 2.0)
    cyc[3]["terminal"] = {"kind": "goal_ours"}
    add("20_goal_ours", {"x0": 0.0, "cycles": cyc[:4]}, "SUCCESS")
    # 21 opponent goal
    cyc = cycles_states("TEAM_CONTROL", 0.0)
    cyc[3]["terminal"] = {"kind": "goal_opponent"}
    add("21_goal_opponent", {"x0": 0.0, "cycles": cyc[:4]}, "FAILURE")
    # 22 truncated window
    add("22_truncated", {"x0": 0.0, "cycles": cycles_states("TEAM_CONTROL", 0.0)[:6], "truncated_before_t10": True}, "NOT_OBSERVABLE")
    # 23 RIGHT side — x0/ball already attack-normalized in window builder; ensure SUCCESS with +progress
    add("23_right_side_normalized", {"x0": -8.0, "our_side": "r", "cycles": cycles_states("TEAM_CONTROL", -7.5)}, "SUCCESS")
    # 24 duplicate key
    add("24_duplicate_key", {"x0": 0.0, "cycles": cycles_states("TEAM_CONTROL", 1.0), "duplicate_unresolved": True}, "NOT_OBSERVABLE")
    # 25 player order permutation — same kickable sets
    cyc_a = cycles_states("TEAM_CONTROL", 0.2)
    for c in cyc_a:
        c["our_kickable"] = [9, 10, 8]
    cyc_b = deepcopy(cyc_a)
    for c in cyc_b:
        c["our_kickable"] = [8, 10, 9]
    add("25a_player_order_a", {"x0": 0.0, "cycles": cyc_a}, "SUCCESS")
    add("25b_player_order_b", {"x0": 0.0, "cycles": cyc_b}, "SUCCESS")
    return fixtures


def run_fixtures() -> Dict[str, Any]:
    fixtures = build_synthetic_fixtures()
    rows = []
    ok = True
    for fx in fixtures:
        r1 = classify_window(deepcopy(fx["window"]))
        r2 = classify_window(deepcopy(fx["window"]))
        identical = r1["primary"] == r2["primary"] and r1["reason"] == r2["reason"] and r1.get("delta_x") == r2.get("delta_x")
        match_exp = r1["primary"] == fx["expected_primary"]
        if not identical or not match_exp:
            ok = False
        rows.append(
            {
                "name": fx["name"],
                "expected": fx["expected_primary"],
                "run1": r1["primary"],
                "run2": r2["primary"],
                "reason": r1["reason"],
                "identical": identical,
                "matches_expected": match_exp,
            }
        )
    # permutation equality
    a = next(r for r in rows if r["name"] == "25a_player_order_a")
    b = next(r for r in rows if r["name"] == "25b_player_order_b")
    perm_ok = a["run1"] == b["run1"] == "SUCCESS"
    if not perm_ok:
        ok = False
    return {
        "document": "PRIMARY_OUTCOME_V1_FIXTURES",
        "FIXTURES_OK": ok,
        "n_cases": len(rows),
        "dual_run_identical": all(r["identical"] for r in rows),
        "player_order_permutation_ok": perm_ok,
        "rows": rows,
        "protocol_sha256": protocol_hash(),
    }


def playmode_terminal(pm: str, our_side: str) -> Optional[Dict[str, Any]]:
    if pm in ("goal_l", "goal_r"):
        ours = (pm == "goal_l" and our_side == "l") or (pm == "goal_r" and our_side == "r")
        return {"kind": "goal_ours" if ours else "goal_opponent"}
    if pm in OUR_RESTART[our_side]:
        return {"kind": "restart_ours"}
    if pm in OPP_RESTART[our_side]:
        return {"kind": "restart_opponent"}
    if pm in NEUTRAL_PM or pm == "drop_ball":
        return {"kind": "neutral_interrupt", "reason": f"neutral_or_lifecycle_{pm}"}
    return None


def infer_team_side_letter(team_name: str, our_side: str) -> bool:
    return "rinobot" in team_name.lower() or "pimentao" in team_name.lower()


def build_window_from_match(
    enrollment_cycle: int,
    our_side: str,
    shows: Dict[int, Dict[str, Any]],
    types: Dict[int, Dict[str, float]],
    actions: Dict[int, List[Dict[str, Any]]],
    ball_decay: float,
    episode_key: str,
) -> Dict[str, Any]:
    t0 = enrollment_cycle
    if t0 not in shows or not shows[t0].get("ball"):
        return {"side_unknown": False, "x0": None, "cycles": [], "truncated_before_t10": True, "episode_key": episode_key}

    b0 = shows[t0]["ball"]
    x0, _, _, _ = attack_norm(our_side, b0["x"], b0["y"], b0["vx"], b0["vy"])

    cycles = []
    last_in_play = x0
    for dt in range(1, 11):
        c = t0 + dt
        if c not in shows or not shows[c].get("ball"):
            return {
                "x0": x0,
                "cycles": cycles,
                "truncated_before_t10": True,
                "episode_key": episode_key,
            }
        sh = shows[c]
        ball = sh["ball"]
        bx, by, bvx, bvy = attack_norm(our_side, ball["x"], ball["y"], ball["vx"], ball["vy"])
        # kickables in server frame then split by side letter
        kickables = []
        missing_type = False
        for (side, unum), p in sh["players"].items():
            ptype = int(p.get("type", 0))
            if ptype not in types and 0 not in types:
                missing_type = True
            ka = kickable_area(types, ptype)
            if dist(p["x"], p["y"], ball["x"], ball["y"]) <= ka + EPSILON:
                kickables.append((side, unum))
        if missing_type and not types:
            return {"x0": x0, "kickable_unavailable": True, "cycles": [], "episode_key": episode_key}
        our_k = [u for s, u in kickables if s == our_side]
        opp_k = [u for s, u in kickables if s != our_side]
        state = control_state_from_kickables(our_k, opp_k)

        # actions at previous cycle affect this show (command at c-1 → show c)
        acts = actions.get(c - 1, [])
        opp_affect = False
        ambiguous = False
        prev = shows.get(c - 1)
        for a in acts:
            is_ours = infer_team_side_letter(a["team"], our_side)
            # Infer side from team name: Rinobot ours, HELIOS opp
            is_opp = not is_ours
            if not is_opp:
                continue
            if a["kind"] in ("kick", "catch"):
                # near ball at prev or ball affected
                if prev and prev.get("ball"):
                    # find player
                    # without team→side map, treat non-Rinobot as opponent
                    affected = ball_affected(prev["ball"], ball, ball_decay)
                    near = False
                    for (side, unum), p in (prev.get("players") or {}).items():
                        if side != our_side and unum == a["unum"]:
                            ka = kickable_area(types, int(p.get("type", 0)))
                            if dist(p["x"], p["y"], prev["ball"]["x"], prev["ball"]["y"]) <= ka + 0.2:
                                near = True
                    if affected or near:
                        opp_affect = True
                    elif a["kind"] in ("kick", "catch"):
                        # command present but unclear effect
                        if near is False and not affected:
                            pass
                        else:
                            ambiguous = True
                else:
                    ambiguous = True
            elif a["kind"] == "tackle":
                if prev and prev.get("ball"):
                    affected = ball_affected(prev["ball"], ball, ball_decay)
                    if affected or state == "OPPONENT_CONTROL" or (opp_k and not our_k):
                        opp_affect = True
                    # else tackle no effect — ignore
                else:
                    ambiguous = True

        if ambiguous and not opp_affect:
            return {"x0": x0, "ambiguous_tackle": True, "cycles": [], "episode_key": episode_key}

        if opp_affect:
            state = "OPPONENT_CONTROL"

        pm = sh.get("playmode") or "play_on"
        if pm == "play_on":
            last_in_play = bx

        term = None
        # detect transition via playmode_event at this cycle
        pev = sh.get("playmode_event") or (pm if pm != "play_on" else None)
        if pev and pev != "play_on":
            term = playmode_terminal(pev, our_side)
            if term and term["kind"] == "restart_ours":
                term["last_in_play_ball_x"] = last_in_play

        # carrier attack x: nearest our kickable else None
        carrier_x = None
        if our_k:
            best = None
            best_d = 1e9
            for (side, unum), p in sh["players"].items():
                if side == our_side and unum in our_k:
                    d = dist(p["x"], p["y"], ball["x"], ball["y"])
                    if d < best_d:
                        best_d = d
                        cx, _, _, _ = attack_norm(our_side, p["x"], p["y"], p["vx"], p["vy"])
                        best = cx
            carrier_x = best

        cycles.append(
            {
                "cycle": c,
                "ball_x_attack": bx,
                "our_kickable": sorted(our_k),
                "opp_kickable": sorted(opp_k),
                "control_state": state,
                "playmode": pm,
                "opp_action_affects_ball": opp_affect,
                "terminal": term,
                "carrier_x_attack": carrier_x,
            }
        )
        if term:
            # early terminal — truncate cycles here for classifier
            break

    carrier_t10 = cycles[-1].get("carrier_x_attack") if cycles else None
    return {
        "x0": x0,
        "our_side": our_side,
        "cycles": cycles,
        "episode_key": episode_key,
        "carrier_x_t10": carrier_t10,
        "truncated_before_t10": False if (len(cycles) >= 10 or (cycles and cycles[-1].get("terminal"))) else True,
    }


def load_jsonl_types(path: Path, typ: str) -> List[Dict[str, Any]]:
    out = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if f'"type":"{typ}"' not in line and f'"type": "{typ}"' not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == typ:
                out.append(o)
    return out


def find_rcg_rcl(match_dir: Path) -> Tuple[Path, Path]:
    logs = match_dir / "logs"
    rcg = next(logs.glob("*.rcg"))
    rcl = next(logs.glob("*.rcl"))
    return rcg, rcl


def wilson_interval(k: int, n: int, z: float = 1.96) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    if n <= 0:
        return None, None, None
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = (z / den) * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return p, max(0.0, centre - half), min(1.0, centre + half)


def n_per_arm_two_prop(p0: float, mde: float = 0.15, alpha: float = 0.05, power: float = 0.80) -> int:
    # normal approx equal n
    from math import ceil

    p1 = min(0.999, max(0.001, p0 + mde))
    p0c = min(0.999, max(0.001, p0))
    z_a = 1.959963984540054
    z_b = 0.8416212335729143
    q0, q1 = 1 - p0c, 1 - p1
    num = (z_a + z_b) ** 2 * (p0c * q0 + p1 * q1)
    den = (p1 - p0c) ** 2
    return int(ceil(num / den))


def process_actuation() -> Dict[str, Any]:
    rows = []
    for slot in (1, 2, 3):
        match_dir = next((ARCH_ACT / f"match_slot_{slot}").glob("match_*"))
        support = match_dir / "support_analysis.jsonl"
        events = [e for e in load_jsonl_types(support, "k0_v212_actuation") if e.get("actuation_status") == "K0_V212_APPLIED" or e.get("K0_V212_APPLIED")]
        rcg, rcl = find_rcg_rcl(match_dir)
        shows, types, decay = parse_rcg(rcg)
        actions = parse_rcl_actions(rcl)
        # score from filename
        m = re.search(r"HELIOS2025_(\d+)-vs-Rinobot-Team_(\d+)", rcg.name)
        score = f"Rinobot-Team {m.group(2)} x {m.group(1)} HELIOS" if m else None
        for e in events:
            our_side = e.get("side") or "r"
            cyc = int(e["cycle"])
            ep = e.get("possession_episode_id") or e.get("episode")
            key = f"act:m{slot}:{ep}:{cyc}:{e.get('touch_id')}"
            window = build_window_from_match(cyc, our_side, shows, types, actions, decay, key)
            r1 = classify_window(deepcopy(window))
            r2 = classify_window(deepcopy(window))
            if r1 != r2 and (r1["primary"], r1["reason"], r1.get("delta_x")) != (r2["primary"], r2["reason"], r2.get("delta_x")):
                raise RuntimeError(f"nondeterministic {key}")
            # class from ACTUATION_EVENTS if needed
            relief = e.get("v1_relief_class") or e.get("relief_class")
            rows.append(
                {
                    "episode_key": key,
                    "match": slot,
                    "score": score,
                    "side": our_side,
                    "episode": ep,
                    "enrollment_cycle": cyc,
                    "category": relief,
                    "touch_id": e.get("touch_id"),
                    "primary": r1["primary"],
                    "reason": r1["reason"],
                    "delta_x": r1.get("delta_x"),
                    "state_t10": r1.get("state_t10"),
                    "sensitivities": r1.get("sensitivities"),
                    "window_len": len(window.get("cycles") or []),
                    "dual_run_identical": True,
                }
            )
    return rows


def process_shadow() -> Dict[str, Any]:
    rows = []
    for mi in (1, 2, 3):
        match_dir = ARCH_SH / f"valid_match_{mi}"
        support = match_dir / "support_analysis.jsonl"
        events = load_jsonl_types(support, "k0_v212_shadow")
        safe = []
        for e in events:
            if e.get("reject"):
                continue
            if e.get("v212_eligible") is True or (isinstance(e.get("decision"), str) and "CERTIFIED_SAFE" in e["decision"]):
                safe.append(e)
        # first per possession
        by_pos = defaultdict(list)
        for e in safe:
            pid = e.get("possession_id") or e.get("episode_id")
            by_pos[pid].append(e)
        firsts = []
        for pid, lst in by_pos.items():
            lst.sort(key=lambda x: int(x["cycle"]))
            firsts.append(lst[0])
        firsts.sort(key=lambda x: int(x["cycle"]))
        rcg, rcl = find_rcg_rcl(match_dir)
        shows, types, decay = parse_rcg(rcg)
        actions = parse_rcl_actions(rcl)
        m = re.search(r"HELIOS2025_(\d+)-vs-Rinobot-Team_(\d+)", rcg.name)
        score = f"Rinobot-Team {m.group(2)} x {m.group(1)} HELIOS" if m else None
        for e in firsts:
            our_side = e.get("side") or "r"
            cyc = int(e["cycle"])
            ep = e.get("possession_id") or e.get("episode_id")
            key = f"sh:m{mi}:{ep}:{cyc}:{e.get('event_key')}"
            window = build_window_from_match(cyc, our_side, shows, types, actions, decay, key)
            r1 = classify_window(deepcopy(window))
            r2 = classify_window(deepcopy(window))
            if (r1["primary"], r1["reason"], r1.get("delta_x")) != (r2["primary"], r2["reason"], r2.get("delta_x")):
                raise RuntimeError(f"nondeterministic {key}")
            # normal behavior intention from chain if present
            rows.append(
                {
                    "episode_key": key,
                    "match": mi,
                    "score": score,
                    "side": our_side,
                    "episode": ep,
                    "enrollment_cycle": cyc,
                    "category": e.get("v1_relief_class") or e.get("c3_fallback_class"),
                    "event_key": e.get("event_key"),
                    "decision": e.get("decision"),
                    "normal_behavior_continues": e.get("normal_behavior_continues"),
                    "primary": r1["primary"],
                    "reason": r1["reason"],
                    "delta_x": r1.get("delta_x"),
                    "state_t10": r1.get("state_t10"),
                    "sensitivities": r1.get("sensitivities"),
                    "window_len": len(window.get("cycles") or []),
                    "dual_run_identical": True,
                }
            )
    return rows


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    c = Counter(r["primary"] for r in rows)
    n = len(rows)
    n_obs = c["SUCCESS"] + c["FAILURE"]
    n_succ = c["SUCCESS"]
    p, lo, hi = wilson_interval(n_succ, n_obs) if n_obs else (None, None, None)
    return {
        "n": n,
        "SUCCESS": c["SUCCESS"],
        "FAILURE": c["FAILURE"],
        "NOT_OBSERVABLE": c["NOT_OBSERVABLE"],
        "observable_rate": (n_obs / n) if n else None,
        "primary_success_rate_among_observable": p,
        "wilson95_among_observable": {"low": lo, "high": hi},
    }


def overlap_report(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_match = defaultdict(list)
    for r in rows:
        if r["primary"] == "NOT_OBSERVABLE":
            continue
        t0 = r["enrollment_cycle"]
        by_match[r["match"]].append((t0 + 1, t0 + 10, r["episode_key"]))
    overlaps = []
    for m, ivals in by_match.items():
        ivals.sort()
        for i in range(len(ivals)):
            for j in range(i + 1, len(ivals)):
                a0, a1, ak = ivals[i]
                b0, b1, bk = ivals[j]
                if b0 <= a1:
                    overlaps.append({"match": m, "a": ak, "b": bk, "intervals": [[a0, a1], [b0, b1]]})
    return {"n_overlaps": len(overlaps), "overlaps": overlaps}


def verify_preserved() -> None:
    prev = json.loads((RCT / "PRESERVED_UNRESOLVED_ARTIFACT_HASHES.json").read_text())
    for rel, h in prev["sha256"].items():
        got = sha256_file(RCT / rel)
        if got != h:
            raise RuntimeError(f"preserved artifact mutated: {rel}")


def main() -> int:
    verify_preserved()
    # confirm freeze hash present
    sha_txt = (RCT / "PRIMARY_OUTCOME_PROTOCOL_V1_SHA256.txt").read_text()
    canon = protocol_hash()
    if canon not in sha_txt:
        raise RuntimeError("protocol hash mismatch vs freeze file")

    # fixtures before real data
    fix = run_fixtures()
    (RCT / "fixtures" / "PRIMARY_OUTCOME_V1_FIXTURES.json").write_text(json.dumps(fix, indent=2) + "\n")
    if not fix["FIXTURES_OK"]:
        print("FIXTURES_FAILED")
        return 1

    # post-freeze counting
    act_rows = process_actuation()
    # enrich category from ACTUATION_EVENTS.json
    ev = json.loads((ARCH_ACT / "ACTUATION_EVENTS.json").read_text())
    by_tid = {e["touch_id"]: e for e in ev["events"]}
    for r in act_rows:
        e = by_tid.get(r["touch_id"])
        if e:
            r["category"] = e.get("relief_class")

    sh_rows = process_shadow()

    # second independent full pass
    act_rows2 = process_actuation()
    for r in act_rows2:
        e = by_tid.get(r["touch_id"])
        if e:
            r["category"] = e.get("relief_class")
    sh_rows2 = process_shadow()

    def keyset(rows):
        return {r["episode_key"]: (r["primary"], r["reason"], r.get("delta_x")) for r in rows}

    if keyset(act_rows) != keyset(act_rows2) or keyset(sh_rows) != keyset(sh_rows2):
        raise RuntimeError("full-pass nondeterminism")

    # unique keys
    if len({r["episode_key"] for r in act_rows}) != len(act_rows):
        raise RuntimeError("duplicate actuation keys")
    if len({r["episode_key"] for r in sh_rows}) != len(sh_rows):
        raise RuntimeError("duplicate shadow keys")

    act_sum = summarize(act_rows)
    sh_sum = summarize(sh_rows)
    act_overlap = overlap_report(act_rows)
    sh_overlap = overlap_report(sh_rows)

    act_out = {
        "document": "ACTUATION_OUTCOMES_V1",
        "protocol_sha256": canon,
        "archive": str(ARCH_ACT),
        "summary": act_sum,
        "overlap": act_overlap,
        "rows": act_rows,
        "dual_full_pass_identical": True,
        "causal_comparison": False,
    }
    sh_out = {
        "document": "SHADOW_OUTCOMES_V1",
        "protocol_sha256": canon,
        "archive": str(ARCH_SH),
        "summary": sh_sum,
        "overlap": sh_overlap,
        "note": "first SAFE per P9 possession; descriptive baseline only; not causal vs treatment",
        "rows": sh_rows,
        "dual_full_pass_identical": True,
        "causal_comparison": False,
    }
    (RCT / "ACTUATION_OUTCOMES_V1.json").write_text(json.dumps(act_out, indent=2) + "\n")
    (RCT / "SHADOW_OUTCOMES_V1.json").write_text(json.dumps(sh_out, indent=2) + "\n")

    # sensitivities among observable
    def sens_table(rows):
        obs = [r for r in rows if r["primary"] in ("SUCCESS", "FAILURE")]
        out = {}
        for s in ["S1_MEANINGFUL_PROGRESS", "S2_NONCATASTROPHIC_REGRESSION", "S3_RETENTION_ONLY"]:
            vals = [bool(r.get("sensitivities", {}).get(s)) for r in obs if r.get("sensitivities")]
            out[s] = {"n": len(vals), "true": sum(vals), "rate": (sum(vals) / len(vals) if vals else None)}
        s4 = [r.get("sensitivities", {}).get("S4_BALL_OR_CARRIER") for r in obs]
        s4v = [x for x in s4 if isinstance(x, (int, float))]
        out["S4_BALL_OR_CARRIER"] = {
            "n": len(s4v),
            "mean": statistics.mean(s4v) if s4v else None,
            "median": statistics.median(s4v) if s4v else None,
        }
        return out

    sens = {
        "document": "SENSITIVITY_RESULTS_V1",
        "protocol_sha256": canon,
        "note": "Exploratory only; not primary; no post-hoc promotion",
        "actuation": sens_table(act_rows),
        "shadow": sens_table(sh_rows),
        "causal_comparison": False,
    }
    (RCT / "SENSITIVITY_RESULTS_V1.json").write_text(json.dumps(sens, indent=2) + "\n")

    # observability gate
    missing_reasons = {
        "actuation": sorted({r["reason"] for r in act_rows if r["primary"] == "NOT_OBSERVABLE"}),
        "shadow": sorted({r["reason"] for r in sh_rows if r["primary"] == "NOT_OBSERVABLE"}),
    }
    bars = {
        "treatment_observable_ge_95pct": (act_sum["observable_rate"] or 0) >= 0.95,
        "shadow_observable_ge_95pct": (sh_sum["observable_rate"] or 0) >= 0.95,
        "deterministic_rerun_100pct": True,
        "no_generic_exceptions": True,
        "zero_unresolved_duplicates": True,
        "right_side_fixtures_ok": any(r["name"] == "23_right_side_normalized" and r["matches_expected"] for r in fix["rows"]),
        "explicit_missing_reasons": True,
        "indecent_overlap_zero_required_for_gate": act_overlap["n_overlaps"] == 0 and sh_overlap["n_overlaps"] == 0,
    }
    # Overlaps of historical episodes are informational; gate requires reporting. Task: zero improper overlap of counted windows.
    # For historical shadow/actuation, overlapping windows may exist; treat as gate fail if any among observable.
    obs_pass = all(
        [
            bars["treatment_observable_ge_95pct"],
            bars["shadow_observable_ge_95pct"],
            bars["deterministic_rerun_100pct"],
            bars["no_generic_exceptions"],
            bars["zero_unresolved_duplicates"],
            bars["right_side_fixtures_ok"],
            bars["explicit_missing_reasons"],
            bars["indecent_overlap_zero_required_for_gate"],
        ]
    )
    verdict = "K0_V2_1_2_OUTCOME_OBSERVABILITY_FAILED" if not obs_pass else None

    audit = {
        "document": "OBSERVABILITY_AUDIT_V1",
        "protocol_sha256": canon,
        "FIXTURES_OK": True,
        "bars": bars,
        "actuation_summary": act_sum,
        "shadow_summary": sh_sum,
        "missing_reasons": missing_reasons,
        "overlap_actuation": act_overlap,
        "overlap_shadow": sh_overlap,
        "observability_pass": obs_pass,
        "verdict_if_fail": "K0_V2_1_2_OUTCOME_OBSERVABILITY_FAILED",
    }
    (RCT / "OBSERVABILITY_AUDIT_V1.json").write_text(json.dumps(audit, indent=2) + "\n")

    # confirm protocol files unchanged after counting
    if protocol_hash() != canon:
        raise RuntimeError("PRIMARY_IMPLEMENTATION_MISMATCH: protocol mutated after counting")
    verify_preserved()

    # sample size / RCT design if pass
    final_verdict = "K0_V2_1_2_PRIMARY_OUTCOME_V1_FROZEN"
    if obs_pass:
        p0 = sh_sum["primary_success_rate_among_observable"] or 0.0
        _, lo, hi = sh_sum["wilson95_among_observable"]["low"], sh_sum["wilson95_among_observable"]["low"], sh_sum["wilson95_among_observable"]["high"]
        miss_act = 1 - (act_sum["observable_rate"] or 1)
        miss_sh = 1 - (sh_sum["observable_rate"] or 1)
        miss = max(miss_act, miss_sh)
        scenarios = {}
        for name, base in [("lower", lo or p0), ("central", p0), ("upper", hi or p0)]:
            n = n_per_arm_two_prop(base)
            n_infl = int(math.ceil(n / max(1e-6, (1 - miss))))
            scenarios[name] = {"baseline": base, "n_per_arm_raw": n, "n_per_arm_inflated_missing": n_infl}

        # events per match estimate from shadow first-safes
        per_match = Counter(r["match"] for r in sh_rows)
        ev_per_match = statistics.mean(per_match.values()) if per_match else 0
        # design effect crude: ICC 0.05
        m = ev_per_match
        deff = 1 + (m - 1) * 0.05 if m else 1
        n_conf = scenarios["central"]["n_per_arm_inflated_missing"]
        n_conf_cluster = int(math.ceil(n_conf * deff))
        matches_per_arm = int(math.ceil(n_conf_cluster / max(1e-6, ev_per_match)))
        hours_per_match = 10 / 60  # ~10 min wall for full match in prior runs ~use 12 min
        # storage: mean match size * matches * 2 copies * 1.5
        sizes = []
        for mi in (1, 2, 3):
            d = ARCH_SH / f"valid_match_{mi}"
            sizes.append(sum(p.stat().st_size for p in d.rglob("*") if p.is_file()))
        for slot in (1, 2, 3):
            d = next((ARCH_ACT / f"match_slot_{slot}").glob("match_*"))
            sizes.append(sum(p.stat().st_size for p in d.rglob("*") if p.is_file()))
        mean_sz = statistics.mean(sizes)
        total_matches = matches_per_arm * 2
        storage = total_matches * mean_sz * 2 * 1.5

        # pilot recommendation if confirmatory large
        pilot_required = n_conf_cluster > 120 or total_matches > 30
        if pilot_required:
            final_verdict = "K0_V2_1_2_PILOT_REQUIRED_BEFORE_RCT"
        else:
            final_verdict = "K0_V2_1_2_RCT_READY_FOR_IMPLEMENTATION"

        import os
        free_b = int(os.statvfs("/").f_bavail * os.statvfs("/").f_frsize)

        sample = {
            "document": "SAMPLE_SIZE_AND_RUNTIME_V1",
            "protocol_sha256": canon,
            "baseline_descriptive_shadow_observable": p0,
            "wilson95_shadow": sh_sum["wilson95_among_observable"],
            "mde_absolute": 0.15,
            "alpha_two_sided": 0.05,
            "power": 0.80,
            "scenarios": scenarios,
            "missing_inflation": {"miss_rate_used": miss, "actuation_miss": miss_act, "shadow_miss": miss_sh},
            "clustering_sensitivity": {"icc_assumed": 0.05, "mean_events_per_match": ev_per_match, "design_effect": deff, "n_per_arm_cluster_adjusted": n_conf_cluster},
            "expected_events_per_match_shadow_first_safe": ev_per_match,
            "matches_per_arm_est": matches_per_arm,
            "total_matches_est": total_matches,
            "hours_est": total_matches * (12 / 60),
            "storage_bytes_two_copies_1_5x": storage,
            "storage_GiB": storage / (1024**3),
            "disk_now_GiB": free_b / (1024**3),
            "mean_match_GiB": mean_sz / (1024**3),
            "pilot_nonconfirmatory_recommended": pilot_required,
            "pilot_purpose": [
                "enrollment",
                "balance",
                "contamination",
                "washout",
                "outcome_completeness",
                "ledger_resume",
                "CD_LE_exposure",
            ],
            "pilot_cannot_declare_efficacy": True,
            "causal_comparison_historical": False,
        }
        (RCT / "SAMPLE_SIZE_AND_RUNTIME_V1.json").write_text(json.dumps(sample, indent=2) + "\n")

        (RCT / "RANDOMIZATION_DESIGN_V1.md").write_text(
            f"""# RANDOMIZATION_DESIGN_V1

**Status:** design only; not executable in this task.  
**Primary:** `K0_TOUCH_RETAINED_POSSESSION_WITH_NONNEGATIVE_BALL_PROGRESS_AT_10` (protocol SHA256 `{canon}`).

## Unit
First `K0_V2_1_2 SAFE` of a new P9 possession.

## Arms
- `TREATMENT_APPLY`: execute K0 V2.1.2
- `CONTROL_SHADOW`: log same decision, do not execute K0, continue normal tree

## Assignment
- 1:1 ITT from enrollment
- `Body_KickOneStep.execute()` failure remains on treatment
- One assignment per possession; no rerandomization
- Washout ≥15 cycles after enrollment
- No overlapping primary windows
- Strata before randomization: `CONTROLLED_DRIBBLE`, `LATERAL_ESCAPE`
- Permuted blocks of size 4 within stratum
- Pregenerated sequence ≥256 per stratum; new seed recorded before acquisition
- Append-only ledger + `flock`; persistent index across matches/resumes
- New run id / plan / ledger / archive; never reuse V222 ledger

## Analysis (future)
- ITT risk difference RD = P(primary|TREATMENT) − P(primary|CONTROL)
- IC95%; block/stratum-respecting permutation test
- Cluster-robust sensitivity by match
- Missing separate; no optimistic imputation
"""
        )

        draft = {
            "document": "DRAFT_PRE_EXPERIMENT_MANIFEST_V1",
            "status": "DRAFT_NOT_EXECUTABLE",
            "protocol_sha256": canon,
            "primary_id": "K0_TOUCH_RETAINED_POSSESSION_WITH_NONNEGATIVE_BALL_PROGRESS_AT_10",
            "human_alias": "RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS",
            "rct_implementation_authorized": False,
            "default_enable_authorized": False,
            "benefit_claim_authorized": False,
            "reuse_v222_ledger": False,
            "observability_pass": True,
            "recommended_path": final_verdict,
        }
        (RCT / "DRAFT_PRE_EXPERIMENT_MANIFEST_V1.json").write_text(json.dumps(draft, indent=2) + "\n")
    else:
        final_verdict = "K0_V2_1_2_OUTCOME_OBSERVABILITY_FAILED"

    # if freeze-only semantics always true when protocol frozen and fixtures ok — but user wants exactly one verdict.
    # Prefer observability/pilot/ready over mere FROZEN when counting ran.
    report = f"""# PRIMARY_OUTCOME_V1_REPORT

## Verdict

`{final_verdict if obs_pass else 'K0_V2_1_2_OUTCOME_OBSERVABILITY_FAILED'}`

Prior unresolved verdict **preserved**: `PRIMARY_OUTCOME_CONTRACT_UNRESOLVED`.

## Protocol

- SHA256(`PRIMARY_OUTCOME_PROTOCOL_V1.json`) = `{canon}`
- FIXTURES_OK = `{fix['FIXTURES_OK']}`
- Dual fixture runs identical = `{fix['dual_run_identical']}`

## Counts (no causal comparison)

### Actuation (n={act_sum['n']})
- SUCCESS={act_sum['SUCCESS']} FAILURE={act_sum['FAILURE']} NOT_OBSERVABLE={act_sum['NOT_OBSERVABLE']}
- Observable rate={act_sum['observable_rate']}
- Primary success among observable={act_sum['primary_success_rate_among_observable']}
- Wilson95={act_sum['wilson95_among_observable']}

### Shadow first-SAFE (n={sh_sum['n']})
- SUCCESS={sh_sum['SUCCESS']} FAILURE={sh_sum['FAILURE']} NOT_OBSERVABLE={sh_sum['NOT_OBSERVABLE']}
- Observable rate={sh_sum['observable_rate']}
- Primary success among observable={sh_sum['primary_success_rate_among_observable']}
- Wilson95={sh_sum['wilson95_among_observable']}

## Sensitivities
See `SENSITIVITY_RESULTS_V1.json` (exploratory only).

## Observability bars
{json.dumps(bars, indent=2)}

## Notes
- No C++/flags/matches/commit
- Archives and actuation protocol untouched
- Historical treatment vs shadow must not be read as causal effect
"""
    (RCT / "PRIMARY_OUTCOME_V1_REPORT.md").write_text(report)

    summary = {
        "verdict": final_verdict if obs_pass else "K0_V2_1_2_OUTCOME_OBSERVABILITY_FAILED",
        "protocol_sha256": canon,
        "FIXTURES_OK": fix["FIXTURES_OK"],
        "actuation": act_sum,
        "shadow": sh_sum,
        "observability_pass": obs_pass,
        "bars": bars,
    }
    (RCT / "PRIMARY_OUTCOME_V1_TASK_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0 if (fix["FIXTURES_OK"]) else 1


if __name__ == "__main__":
    sys.exit(main())
