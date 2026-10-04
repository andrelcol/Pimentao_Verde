#!/usr/bin/env python3
"""Offline fixtures for danger semantics (no production side effects)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

FIX = Path(__file__).resolve().parent / "fixtures/p9_dribble_vs_central_pass_audit_v1"


def pass_danger_increment(pos_count: int) -> int:
    if pos_count > 5:
        return (pos_count - 5) // 5 + 1
    return 0


def dribble_danger_from_diff(diff: int) -> int:
    if diff <= 3:
        return max(3 - diff, 0)
    return 0


def logger_rejection(safe: bool, danger: int) -> tuple[bool, str]:
    accepted = safe and danger <= 0
    if accepted:
        return True, ""
    if not safe:
        return False, "unsafe_or_reason"
    return False, "danger_gt_0"


def main() -> int:
    p = json.loads((FIX / "danger_pass_poscount.json").read_text())
    got = pass_danger_increment(int(p["inputs"]["receiver_pos_count"]))
    assert got == int(p["expected_danger_increment"]), (got, p)

    d = json.loads((FIX / "danger_dribble_race.json").read_text())
    got_d = dribble_danger_from_diff(int(d["inputs"]["opp_reach_minus_ball_cycle_diff"]))
    assert got_d == int(d["expected_danger"]), (got_d, d)

    g = json.loads((FIX / "danger_gt_0_logger.json").read_text())
    for case in g["cases"]:
        acc, reason = logger_rejection(bool(case["safe_with_noise"]), int(case["danger"]))
        assert acc == bool(case["expected_accepted"]), case
        assert reason == case["expected_rejection_reason"], (reason, case)

    print("FIXTURES_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
