#!/usr/bin/env python3
"""Canonical v1 fingerprints + external RCG/RCL behavior metrics (proxies)."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

SHOW_RE = re.compile(
    r"\(\(([lr]) (\d+)\) (\d+) 0x[0-9a-f]+ ([-\d.]+) ([-\d.]+)"
)
TG_RE = re.compile(r'\(team_graphic_([lr]) (.+)\)"?\s*$')
INIT_RE = re.compile(r"\(init (\S+) \(version (\d+)\)")
GOAL_RE = re.compile(r"^(\d+),.*\(referee (goal_[lr])")
KICK_RE = re.compile(r"Recv (\S+)_(\d+): \(kick ")
DASH_RE = re.compile(r"Recv (\S+)_(\d+): \(dash ")
TURN_RE = re.compile(r"Recv (\S+)_(\d+): \(turn ")
MOVE_RE = re.compile(r"Recv (\S+)_(\d+): \(move ")


def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _canon_xy(x: float, y: float) -> tuple[float, float]:
    def nz(v: float) -> float:
        r = round(float(v), 3)
        if r == 0.0:
            return 0.0
        return r
    return nz(x), nz(y)


def formation_canonical_v1(points: list[dict]) -> tuple[str, str]:
    pts = sorted(points, key=lambda p: p["unum"])
    payload = json.dumps(
        [
            {
                "unum": int(p["unum"]),
                "x": _canon_xy(p["x"], p["y"])[0],
                "y": _canon_xy(p["x"], p["y"])[1],
            }
            for p in pts
        ],
        separators=(",", ":"),
    )
    return payload, sha(payload)


def team_graphic_canonical_v1(tiles: list[str]) -> tuple[str, str]:
    payload = "\n".join(sorted(tiles))
    return payload, sha(payload)


MOVE_CMD = re.compile(r"Recv Rinobot-Team_(\d+): \(move ([-\d.]+) ([-\d.]+)\)")


def formation_from_first_moves(rcl: Path, rinobot_side: str) -> list[dict]:
    found: dict[int, tuple[float, float]] = {}
    with rcl.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            m = MOVE_CMD.search(line)
            if not m:
                continue
            u = int(m.group(1))
            if u in found:
                continue
            x, y = float(m.group(2)), float(m.group(3))
            found[u] = (x, y)
            if len(found) == 11:
                break
    return [{"unum": u, "x": found[u][0], "y": found[u][1]} for u in sorted(found)]


def parse_rcg_startup(rcg: Path, rinobot_side: str | None = None, rcl: Path | None = None) -> dict:
    text_head = rcg.read_text(encoding="utf-8", errors="replace")[:2_000_000]
    # team names from show or team line
    team_m = re.search(r"\(team \d+ (\S+) (\S+)", text_head)
    left_name = team_m.group(1) if team_m else "?"
    right_name = team_m.group(2) if team_m else "?"
    if rinobot_side is None:
        rinobot_side = "LEFT" if "Rinobot" in left_name else "RIGHT"
    side_char = "l" if rinobot_side == "LEFT" else "r"
    tg_side = side_char
    tiles = []
    for line in text_head.splitlines():
        if f"team_graphic_{tg_side}" in line:
            m = re.search(r"\(team_graphic_[lr] (.+)\)\"?\s*$", line.strip())
            if m:
                tiles.append(m.group(1))
    show1 = None
    for line in text_head.splitlines():
        if line.startswith("(show 1 "):
            show1 = line
            break
    pts = []
    if show1:
        for m in SHOW_RE.finditer(show1):
            if m.group(1) != side_char:
                continue
            x, y = float(m.group(4)), float(m.group(5))
            if rinobot_side == "RIGHT":
                x, y = -x, -y
            pts.append({"unum": int(m.group(2)), "x": x, "y": y})
    if rcl and rcl.is_file():
        mv = formation_from_first_moves(rcl, rinobot_side)
        if len(mv) == 11:
            pts = mv
    form_payload, form_sha = formation_canonical_v1(pts)
    tg_payload, tg_sha = team_graphic_canonical_v1(tiles)
    return {
        "left_name": left_name,
        "right_name": right_name,
        "rinobot_side": rinobot_side,
        "n_tiles": len(tiles),
        "formation_payload": form_payload,
        "formation_sha256": form_sha,
        "team_graphic_sha256": tg_sha,
        "n_points": len(pts),
    }


def parse_rcl_inits(rcl: Path, team="Rinobot-Team") -> dict:
    versions = []
    with rcl.open(encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i > 4000:
                break
            if f"Recv {team}" in line and "(init " in line and "(version " in line:
                m = re.search(r"\(init \S+ \(version (\d+)\)", line)
                if m:
                    versions.append(int(m.group(1)))
    return {"init_count": len(versions), "versions": sorted(set(versions))}


def l1_norm_distance(a: dict, b: dict, keys: list[str]) -> float:
    diffs = []
    for k in keys:
        va, vb = float(a.get(k, 0.0)), float(b.get(k, 0.0))
        diffs.append(abs(va - vb))
    return sum(diffs) / max(len(diffs), 1)


def external_metrics(rcg: Path, rcl: Path, rinobot="Rinobot-Team") -> dict:
    rcl_text = rcl.read_text(encoding="utf-8", errors="replace")
    goals = [(int(c), g) for c, g in GOAL_RE.findall(rcl_text)]
    time_over = "time_over" in rcl_text
    kicks = len(re.findall(rf"Recv {re.escape(rinobot)}_\d+: \(kick ", rcl_text))
    dashes = len(re.findall(rf"Recv {re.escape(rinobot)}_\d+: \(dash ", rcl_text))
    turns = len(re.findall(rf"Recv {re.escape(rinobot)}_\d+: \(turn ", rcl_text))
    moves = len(re.findall(rf"Recv {re.escape(rinobot)}_\d+: \(move ", rcl_text))
    # proxy: consecutive kicks by same unum = dribble-ish; different unum nearby = pass-ish
    kick_events = []
    for m in re.finditer(rf"^(\d+),.*?Recv {re.escape(rinobot)}_(\d+): \(kick ", rcl_text, re.M):
        kick_events.append((int(m.group(1)), int(m.group(2))))
    passes_est = 0
    dribble_seq = 0
    for i in range(1, len(kick_events)):
        c0, u0 = kick_events[i - 1]
        c1, u1 = kick_events[i]
        if 0 < c1 - c0 <= 25:
            if u0 != u1:
                passes_est += 1
            else:
                dribble_seq += 1
    # P9 proxy: unum 9 kickable / kicks
    p9_kicks = sum(1 for _, u in kick_events if u == 9)
    # ball x from sparse show lines
    xs = []
    p9_pos = []
    support_10 = []
    support_11 = []
    with rcg.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith("(show "):
                continue
            mcycle = re.match(r"\(show (\d+) ", line)
            if not mcycle:
                continue
            cy = int(mcycle.group(1))
            if cy % 20 != 0:
                continue
            bm = re.search(r"\(b [^)]*?([-\d.]+) ([-\d.]+)", line)
            if bm:
                xs.append(float(bm.group(1)))
            for m in SHOW_RE.finditer(line):
                unum = int(m.group(2))
                x, y = float(m.group(4)), float(m.group(5))
                # cannot know rinobot side here easily; skip side filter in first pass
                if unum == 9:
                    p9_pos.append((float(x), float(y)))
                if unum == 10:
                    support_10.append((float(x), float(y)))
                if unum == 11:
                    support_11.append((float(x), float(y)))
    def avg(pts):
        if not pts:
            return None
        return [sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)]
    final_third = sum(1 for x in xs if abs(x) > 36.0)
    return {
        "time_over": time_over,
        "goals": goals,
        "kicks_proxy": kicks,
        "dashes_proxy": dashes,
        "turns_proxy": turns,
        "bko_moves_proxy": moves,
        "passes_est_proxy": passes_est,
        "dribble_seq_proxy": dribble_seq,
        "p9_kicks_proxy": p9_kicks,
        "final_third_entries_proxy": final_third,
        "mean_ball_x_proxy": (sum(xs) / len(xs)) if xs else None,
        "p9_mean_pos_unnormalized": avg(p9_pos),
        "u10_mean_pos_unnormalized": avg(support_10),
        "u11_mean_pos_unnormalized": avg(support_11),
        "note": "All attack/P9 counts are RCL/RCG proxies, not WorldModel.",
    }


if __name__ == "__main__":
    import sys
    print(json.dumps(parse_rcg_startup(Path(sys.argv[1])), indent=2))
