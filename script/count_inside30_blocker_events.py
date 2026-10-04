#!/usr/bin/env python3
"""Count inside30 + gate none + t25 + courses_pushed=0 events with target_block_details."""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys


def load_jsonl(path: str):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def match_dirs(root: str) -> list[str]:
    out: list[str] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        if os.path.isfile(os.path.join(md, "match_meta.jsonl")):
            out.append(md)
            continue
        for sub in glob.glob(os.path.join(md, "match_*")):
            if os.path.isfile(os.path.join(sub, "match_meta.jsonl")):
                out.append(sub)
    return out


def is_inside30_t25_zero(row: dict) -> bool:
    if row.get("type") != "shoot_generator_summary":
        return False
    if not (row.get("kickable") and row.get("final_third")):
        return False
    dist = row.get("self_dist_to_goal")
    if dist is None or float(dist) > 30.0:
        return False
    if row.get("gate_failed") != "none":
        return False
    if int(row.get("target_points_tested") or 0) != 25:
        return False
    if int(row.get("courses_pushed") or 0) != 0:
        return False
    return True


def has_target_block_details(row: dict) -> bool:
    details = row.get("target_block_details")
    return isinstance(details, list) and len(details) > 0


def dedupe_rows(rows: list[dict]) -> list[dict]:
    best: dict[tuple, tuple] = {}
    for r in rows:
        if not is_inside30_t25_zero(r):
            continue
        key = (r.get("_match"), r.get("cycle"), r.get("unum"))
        score = (
            1 if has_target_block_details(r) else 0,
            int(r.get("target_points_tested") or 0),
            int(r.get("courses_pushed") or 0),
        )
        if key not in best or score > best[key][0]:
            best[key] = (score, r)
    return [v[1] for v in best.values()]


def count_batch(root: str) -> dict:
    rows: list[dict] = []
    for md in match_dirs(root):
        for path in glob.glob(os.path.join(md, "player_*_shoot.jsonl")):
            for row in load_jsonl(path):
                row = dict(row)
                row["_match"] = md
                rows.append(row)
    deduped = dedupe_rows(rows)
    inside30 = [r for r in deduped if is_inside30_t25_zero(r)]
    with_details = [r for r in inside30 if has_target_block_details(r)]
    return {
        "matches": len(match_dirs(root)),
        "shoot_summaries": len(rows),
        "inside30_t25_zero_deduped": len(inside30),
        "with_target_block_details": len(with_details),
        "inside30_any": len([r for r in deduped if float(r.get("self_dist_to_goal") or 999) <= 30]),
        "gate_none": len(
            [
                r
                for r in deduped
                if float(r.get("self_dist_to_goal") or 999) <= 30
                and r.get("gate_failed") == "none"
            ]
        ),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("archive_dir", help="Batch archive directory")
    ap.add_argument("--json", action="store_true", help="Print JSON one line")
    args = ap.parse_args()
    stats = count_batch(args.archive_dir)
    if args.json:
        print(json.dumps(stats))
    else:
        print(f"matches={stats['matches']}")
        print(f"inside30_t25_zero_deduped={stats['inside30_t25_zero_deduped']}")
        print(f"with_target_block_details={stats['with_target_block_details']}")
        print(f"gate_none_inside30={stats['gate_none']}")
    sys.exit(0)


if __name__ == "__main__":
    main()
