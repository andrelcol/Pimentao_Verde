#!/usr/bin/env python3
"""Validate a single archived match directory for game-analysis integrity."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any


REQUIRED = [
    "player_09_decision.jsonl",
    "player_09_shoot.jsonl",
    "cycle_snapshot.jsonl",
    "match_meta.jsonl",
]

OPTIONAL_RUNTIME_SETTINGS = [
    "runtime_settings/pimentao_verde.json",
]


def count_lines(path: str) -> int:
    if not os.path.isfile(path):
        return 0
    n = 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.strip():
                n += 1
    return n


def find_rcg_rcl(match_dir: str) -> tuple[bool, list[str]]:
    found: list[str] = []
    for sub in ("raw_match", "logs", "."):
        base = os.path.join(match_dir, sub) if sub != "." else match_dir
        if not os.path.isdir(base):
            continue
        for name in os.listdir(base):
            if name.endswith((".rcg", ".rcl", ".rcg.gz", ".rcl.gz")):
                found.append(os.path.join(sub, name) if sub != "." else name)
    return (len(found) > 0, found)


def find_rcssserver_log(match_dir: str) -> str | None:
    for rel in ("logs/rcssserver.log", "rcssserver.log", "logs/rcssserver"):
        path = os.path.join(match_dir, rel)
        if os.path.isfile(path):
            return rel
    return None


def load_jsonl_first(path: str, want_type: str | None = None) -> dict | None:
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if want_type is None or row.get("type") == want_type:
                return row
    return None


def read_settings_flags(match_dir: str) -> dict[str, Any]:
    flags: dict[str, Any] = {}
    meta = load_jsonl_first(os.path.join(match_dir, "match_meta.jsonl"), "match_meta")
    if meta:
        flags["enable_game_analysis_log"] = meta.get("enable_game_analysis_log")
        flags["use_smart_shoot"] = meta.get("use_smart_shoot")
        flags["side"] = meta.get("side")
        flags["opponent"] = meta.get("opponent")
        flags["team"] = meta.get("team")
    rt = os.path.join(match_dir, "runtime_settings", "pimentao_verde.json")
    if os.path.isfile(rt):
        with open(rt, encoding="utf-8") as f:
            data = json.load(f)
        ga = data.get("GameAnalysis") or {}
        flags["runtime_enable_game_analysis_log"] = ga.get("EnableGameAnalysisLog")
    return flags


def validate_match(
    match_dir: str,
    min_p9_decision_lines: int = 50,
    min_p9_shoot_lines: int = 0,
) -> dict[str, Any]:
    missing: list[str] = []
    for rel in REQUIRED:
        if not os.path.isfile(os.path.join(match_dir, rel)):
            missing.append(rel)

    rcss = find_rcssserver_log(match_dir)
    if rcss is None:
        missing.append("logs/rcssserver.log")

    has_replay, replay_files = find_rcg_rcl(match_dir)
    if not has_replay:
        missing.append("raw_match/*.rcg or *.rcl")

    rt_path = os.path.join(match_dir, "runtime_settings", "pimentao_verde.json")
    if not os.path.isfile(rt_path):
        missing.append("runtime_settings/pimentao_verde.json")

    p9_dec = os.path.join(match_dir, "player_09_decision.jsonl")
    p9_shoot = os.path.join(match_dir, "player_09_shoot.jsonl")
    p9_dec_lines = count_lines(p9_dec)
    p9_shoot_lines = count_lines(p9_shoot)
    cycle_snap_lines = count_lines(os.path.join(match_dir, "cycle_snapshot.jsonl"))

    if cycle_snap_lines < 1:
        missing.append(f"cycle_snapshot.jsonl:empty (got {cycle_snap_lines} lines)")

    if p9_dec_lines < 1:
        missing.append("player_09_decision.jsonl:empty")

    if p9_dec_lines < min_p9_decision_lines:
        missing.append(
            f"player_09_decision.jsonl:lines<{min_p9_decision_lines} (got {p9_dec_lines})"
        )
    if min_p9_shoot_lines > 0 and p9_shoot_lines < min_p9_shoot_lines:
        missing.append(
            f"player_09_shoot.jsonl:lines<{min_p9_shoot_lines} (got {p9_shoot_lines})"
        )

    flags = read_settings_flags(match_dir)
    warnings: list[str] = []
    if flags.get("enable_game_analysis_log") is False:
        warnings.append("match_meta enable_game_analysis_log is false")
    if flags.get("runtime_enable_game_analysis_log") is False:
        warnings.append("runtime EnableGameAnalysisLog is false")
    side = (flags.get("side") or "").lower()
    if side and side != "right":
        warnings.append(f"side={side} (expected right)")
    opp = str(flags.get("opponent") or "").upper()
    if opp and "HELIOS" not in opp:
        warnings.append(f"opponent={flags.get('opponent')} (expected HELIOS)")

    valid = len(missing) == 0
    return {
        "match_dir": match_dir,
        "valid": valid,
        "missing": missing,
        "warnings": warnings,
        "line_counts": {
            "player_09_decision": p9_dec_lines,
            "player_09_shoot": p9_shoot_lines,
            "cycle_snapshot": cycle_snap_lines,
        },
        "rcssserver_log": rcss,
        "replay_files": replay_files,
        "flags": flags,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate archived match directory")
    ap.add_argument("match_dir", help="Path to archived match_* folder")
    ap.add_argument("--min-p9-decision-lines", type=int, default=50)
    ap.add_argument("--min-p9-shoot-lines", type=int, default=0)
    ap.add_argument("--json-out", help="Write validation JSON to this path")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    match_dir = os.path.abspath(args.match_dir)
    if not os.path.isdir(match_dir):
        print(f"ERRO: not a directory: {match_dir}", file=sys.stderr)
        return 2

    result = validate_match(
        match_dir,
        min_p9_decision_lines=args.min_p9_decision_lines,
        min_p9_shoot_lines=args.min_p9_shoot_lines,
    )

    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
            f.write("\n")
    else:
        default_out = os.path.join(match_dir, "archive_validation.json")
        with open(default_out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
            f.write("\n")

    if not args.quiet:
        status = "VALID" if result["valid"] else "INVALID"
        print(f"{status}: {match_dir}")
        if result["missing"]:
            print("  missing:")
            for m in result["missing"]:
                print(f"    - {m}")
        if result["warnings"]:
            print("  warnings:")
            for w in result["warnings"]:
                print(f"    - {w}")
        print(
            f"  lines: p9_decision={result['line_counts']['player_09_decision']} "
            f"p9_shoot={result['line_counts']['player_09_shoot']}"
        )
        fl = result.get("flags") or {}
        print(
            f"  flags: EnableGameAnalysisLog={fl.get('enable_game_analysis_log')} "
            f"side={fl.get('side')} opponent={fl.get('opponent')}"
        )

    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
