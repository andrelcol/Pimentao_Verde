#!/usr/bin/env python3
"""External lifecycle validator for packaging. Does not touch player source.

Goals: only referee goal_l / goal_r (optional _N suffix). Never goal_kick_*.
time_over: referee token, multiline-safe.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Multiline so tokens on later lines are found. goal_kick does not match:
# after "goal_" the next char in goal_kick is "k", not l/r.
GOAL_RE = re.compile(r"\(referee\s+goal_(l|r)(?:_\d+)?\)", re.M)
GOAL_KICK_RE = re.compile(r"\(referee\s+goal_kick_[lr](?:_\d+)?\)", re.M)
TIME_OVER_RE = re.compile(r"\(referee\s+time_over\)", re.M)
START_RE = re.compile(r"sent_command=\(start\)", re.M)
PLAY_ON_RE = re.compile(r"\(referee\s+play_on\)", re.M)
KICK_OFF_RE = re.compile(r"\(referee\s+kick_off_[lr]\)", re.M)


def parse_rcl_text(text: str) -> dict:
    goals = GOAL_RE.findall(text)
    kicks = GOAL_KICK_RE.findall(text)
    time_over = bool(TIME_OVER_RE.search(text))
    starts = START_RE.findall(text)
    play_on = PLAY_ON_RE.findall(text)
    kick_off = KICK_OFF_RE.findall(text)
    gl = sum(1 for s in goals if s == "l")
    gr = sum(1 for s in goals if s == "r")
    return {
        "goal_l": gl,
        "goal_r": gr,
        "goal_kick_events_ignored": len(kicks),
        "time_over": time_over,
        "start_count": len(starts),
        "play_on_count": len(play_on),
        "kick_off_count": len(kick_off),
        "two_halves_proxy": len(kick_off) >= 2 or (len(play_on) >= 2 and time_over),
    }


def score_rinobot(parsed: dict, rinobot_side: str) -> tuple[int, int]:
    if rinobot_side.upper() == "LEFT":
        return parsed["goal_l"], parsed["goal_r"]
    return parsed["goal_r"], parsed["goal_l"]


def run_fixtures(fixture_dir: Path) -> dict:
    cases = [
        ("goal_l.rcl", {"goal_l": 1, "goal_r": 0, "time_over": True}),
        ("goal_r.rcl", {"goal_l": 0, "goal_r": 1, "time_over": True}),
        ("goal_kick_l.rcl", {"goal_l": 0, "goal_r": 0, "time_over": True, "goal_kick_events_ignored": 1}),
        ("goal_kick_r.rcl", {"goal_l": 0, "goal_r": 0, "time_over": True, "goal_kick_events_ignored": 1}),
        ("time_over_other_line.rcl", {"time_over": True}),
        ("no_time_over.rcl", {"time_over": False}),
    ]
    failures = []
    for name, expect in cases:
        p = fixture_dir / name
        got = parse_rcl_text(p.read_text(encoding="utf-8"))
        for k, v in expect.items():
            if got.get(k) != v:
                failures.append({"file": name, "key": k, "expected": v, "got": got.get(k)})
    ok = not failures
    return {"PACKAGING_VALIDATOR_FIXTURES_OK": ok, "failures": failures}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixtures", type=Path)
    ap.add_argument("--rcl", type=Path)
    ap.add_argument("--side", default="LEFT")
    args = ap.parse_args()
    if args.fixtures:
        report = run_fixtures(args.fixtures)
        print(json.dumps(report, indent=2))
        print(f"PACKAGING_VALIDATOR_FIXTURES_OK={str(report['PACKAGING_VALIDATOR_FIXTURES_OK']).lower()}")
        return 0 if report["PACKAGING_VALIDATOR_FIXTURES_OK"] else 1
    if args.rcl:
        parsed = parse_rcl_text(args.rcl.read_text(encoding="utf-8", errors="replace"))
        gf, ga = score_rinobot(parsed, args.side)
        parsed["rinobot_gf"] = gf
        parsed["rinobot_ga"] = ga
        print(json.dumps(parsed, indent=2))
        return 0
    ap.error("need --fixtures or --rcl")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
