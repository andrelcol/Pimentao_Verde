#!/usr/bin/env python3
"""Validate safe_kickoff smoke archives against referee-health criteria."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

BALL = re.compile(r"\(\(b\)\s+([-\d.eE+]+)\s+([-\d.eE+]+)")
SHOW = re.compile(r"^\(show\s+(\d+)")
PM = re.compile(r"^\(playmode\s+(\d+)\s+(\S+)\)")
REF = re.compile(r"\(referee\s+([^)]+)\)")
FORCE_PLAY_ON = re.compile(r"change_mode\s+play_on|force_play_on|\[force_play_on\]", re.I)
SAFE_START = re.compile(r"sent_command=\(start\)|doKickOff|\(start\)")

# Declared OOB freeze limit (cycles with |x|>52.7 or |y|>34.2 consecutively).
MAX_OOB_STREAK_ALLOWED = 25

RESTART_MODES = (
    "kick_in_l",
    "kick_in_r",
    "corner_kick_l",
    "corner_kick_r",
    "goal_kick_l",
    "goal_kick_r",
)


def parse_rcg(rcg: Path) -> dict[str, Any]:
    playmodes: list[tuple[int, str]] = []
    n_show = 0
    oob = 0
    max_streak = 0
    streak = 0
    max_streak_play_on = 0
    streak_play_on = 0
    first_oob = None
    first_oob_play_on = None
    first_play_on = None
    current_mode = "before_kick_off"
    with rcg.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = PM.match(line)
            if m:
                cyc, mode = int(m.group(1)), m.group(2)
                playmodes.append((cyc, mode))
                current_mode = mode
                if mode == "play_on" and first_play_on is None:
                    first_play_on = cyc
                # mode change breaks play_on OOB streak accounting
                if mode != "play_on":
                    streak_play_on = 0
                continue
            sm = SHOW.match(line)
            if not sm:
                continue
            cyc = int(sm.group(1))
            n_show += 1
            b = BALL.search(line)
            if not b:
                continue
            x, y = float(b.group(1)), float(b.group(2))
            is_oob = abs(x) > 52.7 or abs(y) > 34.2
            if is_oob:
                oob += 1
                if streak == 0:
                    first_oob = cyc
                streak += 1
                max_streak = max(max_streak, streak)
                if current_mode == "play_on":
                    if streak_play_on == 0:
                        first_oob_play_on = cyc
                    streak_play_on += 1
                    max_streak_play_on = max(max_streak_play_on, streak_play_on)
                else:
                    streak_play_on = 0
            else:
                streak = 0
                streak_play_on = 0
    return {
        "n_show": n_show,
        "ball_oob": oob,
        "ball_oob_pct": round(100.0 * oob / max(n_show, 1), 2),
        "max_oob_streak": max_streak,
        "max_oob_streak_during_play_on": max_streak_play_on,
        "first_oob_cycle": first_oob,
        "first_oob_during_play_on_cycle": first_oob_play_on,
        "first_play_on_cycle": first_play_on,
        "playmodes": playmodes,
        "modes_set": sorted({m for _, m in playmodes}),
    }


def parse_rcl_refs(rcl: Path | None) -> dict[str, int]:
    refs: dict[str, int] = {}
    if not rcl or not rcl.is_file():
        return refs
    with rcl.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = REF.search(line)
            if m:
                key = m.group(1).strip()
                refs[key] = refs.get(key, 0) + 1
    return refs


def scan_trainer_log(path: Path | None) -> dict[str, Any]:
    out = {
        "path": str(path) if path else None,
        "has_force_play_on": False,
        "has_start_command": False,
        "first_play_on_log": None,
        "playmode_changes": [],
        "probe_sideline": False,
        "probe_endline": False,
        "timeout_fail": False,
    }
    if not path or not path.is_file():
        return out
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if FORCE_PLAY_ON.search(line):
                out["has_force_play_on"] = True
            if "sent_command=(start)" in line or "trainer: [safe_kickoff] sent_command=(start)" in line:
                out["has_start_command"] = True
            if "first_play_on cycle=" in line:
                out["first_play_on_log"] = line.strip()
            if "playmode_change" in line:
                out["playmode_changes"].append(line.strip())
            if "probe_sideline" in line:
                out["probe_sideline"] = True
            if "probe_endline" in line:
                out["probe_endline"] = True
            if "FAIL timeout_waiting_play_on" in line:
                out["timeout_fail"] = True
    return out


def evaluate(match_dir: Path, max_oob_streak: int = MAX_OOB_STREAK_ALLOWED) -> dict[str, Any]:
    rcgs = sorted(match_dir.rglob("*.rcg"))
    rcls = sorted(match_dir.rglob("*.rcl"))
    trainer_logs = sorted(match_dir.rglob("trainer_safe_kickoff.log"))
    if not trainer_logs:
        trainer_logs = sorted(match_dir.rglob("trainer_*.log"))

    row: dict[str, Any] = {
        "match_dir": str(match_dir),
        "ok": False,
        "max_oob_streak_allowed": max_oob_streak,
    }
    if not rcgs:
        row["error"] = "no_rcg"
        row["verdict"] = "START_COMMAND_NOT_IDENTIFIED"
        return row

    rcg_info = parse_rcg(rcgs[0])
    refs = parse_rcl_refs(rcls[0] if rcls else None)
    tlog = scan_trainer_log(trainer_logs[0] if trainer_logs else None)
    modes = set(rcg_info["modes_set"])
    playmodes = rcg_info["playmodes"]

    entered_play_on = rcg_info["first_play_on_cycle"] is not None
    kickoff_seen = any(m.startswith("kick_off") or m == "before_kick_off" for m in modes) or any(
        m.startswith("kick_off") for _, m in playmodes
    )
    kick_in_seen = any(m.startswith("kick_in") for m in modes)
    endline_seen = any(m.startswith("corner_kick") or m.startswith("goal_kick") for m in modes)
    restart_seen = kick_in_seen or endline_seen or any(
        any(s in k for s in ("kick_in", "corner", "goal_kick")) for k in refs
    )

    # Transition evidence
    seq = [m for _, m in playmodes]
    has_kickoff_to_play_on = False
    for i in range(len(seq) - 1):
        if seq[i].startswith("kick_off") and seq[i + 1] == "play_on":
            has_kickoff_to_play_on = True
        if seq[i] == "before_kick_off" and seq[i + 1].startswith("kick_off"):
            kickoff_seen = True
    # also accept before_kick_off -> play_on only if start was somehow skipped (fail)
    if not has_kickoff_to_play_on and entered_play_on:
        # play_on after kick_off somewhere earlier in list
        idxs_ko = [i for i, m in enumerate(seq) if m.startswith("kick_off")]
        idxs_po = [i for i, m in enumerate(seq) if m == "play_on"]
        if idxs_ko and idxs_po and min(idxs_ko) < min(idxs_po):
            has_kickoff_to_play_on = True

    zero_force = not tlog["has_force_play_on"]
    # Also scan all logs for force_play_on
    for log in match_dir.rglob("*.log"):
        text = log.read_text(encoding="utf-8", errors="replace")
        if FORCE_PLAY_ON.search(text) and "safe_kickoff" not in log.name:
            # mention of forbidden command as usage
            if "force_play_on] play_on at cycle" in text or "doChangeMode( PM_PlayOn )" in text:
                zero_force = False
        if "[force_play_on] play_on at cycle" in text:
            zero_force = False

    # Goal celebrations leave the ball in the net under after_goal/kick_off — that is
    # legal. The freeze we care about is OOB while playmode stays play_on.
    oob_ok = rcg_info["max_oob_streak_during_play_on"] <= max_oob_streak
    artificial_play_on_oob = (
        rcg_info["max_oob_streak_during_play_on"] > max_oob_streak
        and not restart_seen
    )

    criteria = {
        "zero_force_play_on_change_mode": zero_force,
        "start_command_logged": tlog["has_start_command"] or kickoff_seen,
        "entered_play_on_normally": bool(entered_play_on and has_kickoff_to_play_on),
        "kick_in_restart": kick_in_seen,
        "endline_restart": endline_seen,
        "any_referee_restart": restart_seen,
        "oob_streak_within_limit": oob_ok,
        "not_artificial_play_on_oob": not artificial_play_on_oob,
        "trainer_timeout": tlog["timeout_fail"],
    }

    if tlog["timeout_fail"] or not entered_play_on:
        verdict = "START_COMMAND_NOT_IDENTIFIED" if not tlog["has_start_command"] else "KICKOFF_STARTS_BUT_REFEREE_RESTART_FAILS"
        if tlog["has_start_command"] and entered_play_on and not restart_seen:
            verdict = "INCONCLUSIVE_NO_RESTART_EXPOSURE"
        if not entered_play_on and tlog["has_start_command"]:
            verdict = "KICKOFF_STARTS_BUT_REFEREE_RESTART_FAILS"
    elif artificial_play_on_oob or not oob_ok:
        verdict = "KICKOFF_STARTS_BUT_REFEREE_RESTART_FAILS"
    elif criteria["entered_play_on_normally"] and restart_seen and kick_in_seen and endline_seen and zero_force and oob_ok:
        verdict = "SAFE_KICKOFF_HELPER_VALIDATED"
    elif criteria["entered_play_on_normally"] and restart_seen and zero_force and oob_ok:
        # kick_in OK but endline missing → still can validate if endline inconclusive
        if not endline_seen:
            verdict = "INCONCLUSIVE_NO_RESTART_EXPOSURE"
        else:
            verdict = "SAFE_KICKOFF_HELPER_VALIDATED"
    elif criteria["entered_play_on_normally"] and zero_force and oob_ok and not restart_seen:
        verdict = "INCONCLUSIVE_NO_RESTART_EXPOSURE"
    elif criteria["entered_play_on_normally"] and not restart_seen:
        verdict = "INCONCLUSIVE_NO_RESTART_EXPOSURE"
    else:
        verdict = "KICKOFF_STARTS_BUT_REFEREE_RESTART_FAILS"

    # Stricter: if play_on ok + kick_in + endline → VALIDATED
    if (
        criteria["entered_play_on_normally"]
        and kick_in_seen
        and endline_seen
        and zero_force
        and oob_ok
        and not artificial_play_on_oob
        and not tlog["timeout_fail"]
    ):
        verdict = "SAFE_KICKOFF_HELPER_VALIDATED"

    row.update(
        {
            "ok": True,
            "rcg": str(rcgs[0]),
            "rcl_referees": refs,
            "trainer": tlog,
            "criteria": criteria,
            "verdict": verdict,
            **rcg_info,
        }
    )
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("match_dir", type=Path)
    ap.add_argument("--max-oob-streak", type=int, default=MAX_OOB_STREAK_ALLOWED)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    row = evaluate(args.match_dir, max_oob_streak=args.max_oob_streak)
    text = json.dumps(row, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0 if row.get("verdict") == "SAFE_KICKOFF_HELPER_VALIDATED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
