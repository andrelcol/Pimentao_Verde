#!/usr/bin/env python3
"""Parse / verify regulation-time termination server params.

Semantics (rcssserver-18/19, confirmed in Downloads/rcssserver-18.0.0):
  - nr_extra_halfs: integer count of extra-time periods if drawn.
    Default NR_EXTRA_HALFS=2. Unit: number of halves (not seconds).
    When 0, maximum_time == normal_time; at end of regulation the referee
    emits time_up → PM_TimeOver (unless penalty_shoot_outs handles a draw).
  - penalty_shoot_outs: bool. Default true. If true and score tied after
    maximum_time, PenaltyRef takes over instead of TimeOver.
  - golden_goal: bool. Default false (v15+). Can end OT early on score diff.
  - time_extended: referee audio when entering an extra half via callHalfTime
    after a draw at end of normal time (requires nr_extra_halfs > 0).

For clean acquires we require: nr_extra_halfs=0, penalty_shoot_outs=false,
golden_goal=false so every match ends with regulation time_over and exactly
two (start) commands.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

PARAM_RE = re.compile(r"\((nr_extra_halfs|penalty_shoot_outs|golden_goal|half_time|nr_normal_halfs)\s+([^)]+)\)")


def parse_params_text(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for m in PARAM_RE.finditer(text):
        key, raw = m.group(1), m.group(2).strip().strip('"')
        if key in {"nr_extra_halfs", "half_time", "nr_normal_halfs"}:
            try:
                out[key] = int(float(raw))
            except ValueError:
                out[key] = raw
        elif key in {"penalty_shoot_outs", "golden_goal"}:
            out[key] = raw in {"1", "true", "on", "yes"}
        else:
            out[key] = raw
    return out


def parse_params_from_paths(paths: list[Path]) -> dict[str, Any]:
    for path in paths:
        if not path.is_file():
            continue
        try:
            # server_param is near the top of ULG rcg
            text = path.read_text(encoding="utf-8", errors="replace")[:50000]
        except OSError:
            continue
        got = parse_params_text(text)
        if "nr_extra_halfs" in got or "penalty_shoot_outs" in got:
            got["_source"] = str(path)
            return got
    return {}


def wait_for_params(
    search_roots: list[Path],
    *,
    timeout_s: float = 45.0,
    poll_s: float = 0.5,
) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    patterns = ("*.rcg", "*.rcg.gz", "*.rcl")
    while time.time() < deadline:
        paths: list[Path] = []
        for root in search_roots:
            if not root.exists():
                continue
            for pat in patterns:
                paths.extend(sorted(root.rglob(pat)))
            # also plain text logs that may echo params
            paths.extend(sorted(root.rglob("*.log")))
        got = parse_params_from_paths(paths)
        if "nr_extra_halfs" in got and "penalty_shoot_outs" in got:
            return got
        time.sleep(poll_s)
    return {}


def verify(
    got: dict[str, Any],
    *,
    expect_extra: int = 0,
    expect_penalties: bool = False,
    expect_golden_goal: bool = False,
    require_present: bool = True,
) -> dict[str, Any]:
    reasons: list[str] = []
    if require_present and "nr_extra_halfs" not in got:
        reasons.append("nr_extra_halfs_absent")
    if require_present and "penalty_shoot_outs" not in got:
        reasons.append("penalty_shoot_outs_absent")
    if "nr_extra_halfs" in got and int(got["nr_extra_halfs"]) != int(expect_extra):
        reasons.append(
            f"nr_extra_halfs_mismatch expected={expect_extra} got={got['nr_extra_halfs']}"
        )
    if "penalty_shoot_outs" in got and bool(got["penalty_shoot_outs"]) != bool(expect_penalties):
        reasons.append(
            f"penalty_shoot_outs_mismatch expected={expect_penalties} got={got['penalty_shoot_outs']}"
        )
    if "golden_goal" in got and bool(got["golden_goal"]) != bool(expect_golden_goal):
        reasons.append(
            f"golden_goal_mismatch expected={expect_golden_goal} got={got['golden_goal']}"
        )
    return {
        "ok": len(reasons) == 0,
        "reasons": reasons,
        "effective": {
            "nr_extra_halfs": got.get("nr_extra_halfs"),
            "penalty_shoot_outs": got.get("penalty_shoot_outs"),
            "golden_goal": got.get("golden_goal"),
            "half_time": got.get("half_time"),
            "nr_normal_halfs": got.get("nr_normal_halfs"),
            "source": got.get("_source"),
        },
        "expected": {
            "nr_extra_halfs": expect_extra,
            "penalty_shoot_outs": expect_penalties,
            "golden_goal": expect_golden_goal,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("roots", nargs="+", type=Path, help="Dirs to search for rcg/logs")
    ap.add_argument("--timeout", type=float, default=45.0)
    ap.add_argument("--expect-extra", type=int, default=0)
    ap.add_argument("--expect-penalties", action="store_true")
    ap.add_argument("--allow-penalties", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--no-wait", action="store_true")
    args = ap.parse_args()
    expect_pen = bool(args.expect_penalties or args.allow_penalties)
    if args.no_wait:
        paths: list[Path] = []
        for root in args.roots:
            if root.is_file():
                paths.append(root)
            elif root.is_dir():
                paths.extend(root.rglob("*.rcg"))
                paths.extend(root.rglob("*.log"))
        got = parse_params_from_paths(paths)
    else:
        got = wait_for_params(args.roots, timeout_s=args.timeout)
    row = verify(
        got,
        expect_extra=args.expect_extra,
        expect_penalties=expect_pen,
        require_present=True,
    )
    text = json.dumps(row, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0 if row["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
