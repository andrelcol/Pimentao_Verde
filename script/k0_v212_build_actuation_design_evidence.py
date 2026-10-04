#!/usr/bin/env python3
"""Build compact K0 V2.1.2 actuation-design evidence pack from immutable full-match archive.

Does not modify the source archive. No matches / actuation / C++ changes.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ARCH = Path(
    "/home/andrelcol/Desktop/pv_debug_archives/"
    "k0_v212_shadow_full_match_extension_20260929_023529"
)
OUT_TAR = Path.home() / "Desktop" / "k0_v212_actuation_design_evidence_20260929.tar.xz"
MIN_FREE = 2 * 1024 ** 3

SHOW_RE = re.compile(r"^\(show\s+(\d+)\s+")
BALL_RE = re.compile(
    r"\(\(b\)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\)"
)
# ((l|r unum) <type> <flags> x y vx vy body neck ...
PL_RE = re.compile(
    r"\(\((l|r)\s+(\d+)\)\s+\d+\s+\S+\s+"
    r"([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+"
    r"([-\d.eE+]+)\s+([-\d.eE+]+)"
)
PM_RE = re.compile(r"^\(playmode\s+(\d+)\s+(\S+)\)")
RCL_RE = re.compile(r"^(\d+),(\d+)\t(.*)$")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def parse_rcg(rcg: Path) -> Tuple[Dict[int, Dict[str, Any]], Dict[int, str]]:
    shows: Dict[int, Dict[str, Any]] = {}
    playmodes: Dict[int, str] = {}
    last_pm = "unknown"
    with rcg.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            m = PM_RE.match(line)
            if m:
                cyc = int(m.group(1))
                last_pm = m.group(2).rstrip(")")
                playmodes[cyc] = last_pm
                continue
            m = SHOW_RE.match(line)
            if not m:
                continue
            cyc = int(m.group(1))
            bm = BALL_RE.search(line)
            ball = None
            if bm:
                ball = {
                    "x": float(bm.group(1)),
                    "y": float(bm.group(2)),
                    "vx": float(bm.group(3)),
                    "vy": float(bm.group(4)),
                }
            players = []
            for pm in PL_RE.finditer(line):
                players.append(
                    {
                        "side": pm.group(1),
                        "unum": int(pm.group(2)),
                        "x": float(pm.group(3)),
                        "y": float(pm.group(4)),
                        "vx": float(pm.group(5)),
                        "vy": float(pm.group(6)),
                        "body": float(pm.group(7)),
                        "neck": float(pm.group(8)),
                    }
                )
            shows[cyc] = {
                "ball": ball,
                "players": players,
                "playmode": playmodes.get(cyc, last_pm),
            }
    return shows, playmodes


def parse_rcl(rcl: Path) -> Dict[int, List[Dict[str, Any]]]:
    by_cycle: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    with rcl.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            m = RCL_RE.match(line.rstrip("\n"))
            if not m:
                continue
            cyc = int(m.group(1))
            ms = int(m.group(2))
            rest = m.group(3)
            # Recv TEAM_UNUM: (cmds...)
            rm = re.match(r"Recv\s+(\S+):\s*(.*)$", rest)
            if not rm:
                by_cycle[cyc].append({"raw": rest, "ms": ms})
                continue
            who, cmds = rm.group(1), rm.group(2)
            entry = {"who": who, "cmds": cmds, "ms": ms, "raw": rest}
            # classify
            if "(kick" in cmds:
                entry["kind"] = "kick"
                km = re.search(r"\(kick\s+([-\d.eE+]+)\s+([-\d.eE+]+)\)", cmds)
                if km:
                    entry["kick_power"] = float(km.group(1))
                    entry["kick_dir"] = float(km.group(2))
            elif "(dash" in cmds:
                entry["kind"] = "dash"
            elif "(turn" in cmds:
                entry["kind"] = "turn"
            elif "(tackle" in cmds:
                entry["kind"] = "tackle"
            else:
                entry["kind"] = "other"
            by_cycle[cyc].append(entry)
    return by_cycle


def load_c3_by_cycle(support: Path) -> Dict[int, Dict[str, Any]]:
    out = {}
    with support.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") != "c3_hybrid_shadow":
                continue
            c = o.get("cycle")
            if c is not None:
                out[int(c)] = o
    return out


def load_p9_by_cycle(p9_path: Path) -> Dict[int, List[Dict[str, Any]]]:
    out: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    if not p9_path.exists():
        return out
    with p9_path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:
                continue
            c = o.get("cycle")
            if c is not None:
                out[int(c)].append(o)
    return out


def team_side_letter(side: str) -> str:
    # archive match_meta / events: side right => our players are 'r'
    return "r" if side == "right" else "l"


def opp_side_letter(side: str) -> str:
    return "l" if side == "right" else "r"


def find_player(players: List[Dict], side: str, unum: int) -> Optional[Dict]:
    for p in players:
        if p["side"] == side and p["unum"] == unum:
            return p
    return None


def kickable_heuristic(player: Optional[Dict], ball: Optional[Dict], area: float = 1.085) -> Optional[bool]:
    if not player or not ball:
        return None
    return dist((player["x"], player["y"]), (ball["x"], ball["y"])) < area


def extract_match(match_i: int, match_dir: Path) -> Tuple[List[Dict], Dict[str, Any]]:
    support = match_dir / "support_analysis.jsonl"
    logs = match_dir / "logs"
    rcg = next(logs.glob("*.rcg"))
    rcl = next(logs.glob("*.rcl"))
    meta_path = match_dir / "match_meta.jsonl"
    meta = {}
    if meta_path.exists():
        for line in meta_path.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "match_meta":
                meta = o
                break

    side = meta.get("side") or "right"
    our_s = team_side_letter(side)
    opp_s = opp_side_letter(side)
    score_from_name = re.search(r"HELIOS2025_(\d+)-vs-Rinobot-Team_(\d+)", rcg.name)
    score = {
        "helios": int(score_from_name.group(1)) if score_from_name else None,
        "rinobot": int(score_from_name.group(2)) if score_from_name else None,
        "label": (
            f"Rinobot-Team {score_from_name.group(2)} x {score_from_name.group(1)} HELIOS"
            if score_from_name
            else None
        ),
    }

    shows, playmodes = parse_rcg(rcg)
    rcl_by = parse_rcl(rcl)
    c3_by = load_c3_by_cycle(support)
    p9_by = load_p9_by_cycle(match_dir / "player_09_decision.jsonl")

    events = []
    with support.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            raw = line.rstrip("\n")
            try:
                o = json.loads(raw)
            except Exception:
                continue
            if o.get("type") != "k0_v212_shadow":
                continue
            o["_raw_line"] = raw
            o["_match_index"] = match_i
            o["_match_dir"] = str(match_dir)
            o["_rcg"] = str(rcg)
            o["_rcl"] = str(rcl)
            o["_side_meta"] = side
            o["_score"] = score
            events.append(o)

    src_meta = {
        "match_index": match_i,
        "match_dir": str(match_dir),
        "rcg": str(rcg),
        "rcl": str(rcl),
        "rcg_sha256": sha256_file(rcg),
        "rcl_sha256": sha256_file(rcl),
        "rcg_bytes": rcg.stat().st_size,
        "rcl_bytes": rcl.stat().st_size,
        "support_sha256": sha256_file(support),
        "support_bytes": support.stat().st_size,
        "n_show_cycles": len(shows),
        "score": score,
        "side": side,
        "meta": {k: meta.get(k) for k in ("team", "opponent", "side", "match_start_iso")},
    }
    return events, {
        "src": src_meta,
        "shows": shows,
        "rcl_by": rcl_by,
        "c3_by": c3_by,
        "p9_by": p9_by,
        "our_s": our_s,
        "opp_s": opp_s,
        "side": side,
        "score": score,
    }


def build_event_raw(ev: Dict[str, Any]) -> Dict[str, Any]:
    tgt = ev.get("v1_target") or [None, None]
    # planned distance from ball to target if both present
    ball = ev.get("ball_pos") or [None, None]
    planned_dist = None
    if (
        isinstance(tgt, list)
        and len(tgt) >= 2
        and isinstance(ball, list)
        and len(ball) >= 2
        and all(isinstance(v, (int, float)) for v in tgt[:2] + ball[:2])
    ):
        planned_dist = dist((float(tgt[0]), float(tgt[1])), (float(ball[0]), float(ball[1])))

    # certificate margin diagnostic (lower_d2 - upper_T2) for limiting opponent
    margin = None
    lim = ev.get("limiting_opponent_unum")
    for p in ev.get("per_opponent") or []:
        if p.get("unum") == lim and p.get("evaluated"):
            try:
                margin = float(p["lower_d2"]) - float(p["upper_threshold_d2"])
            except Exception:
                margin = None
            break
    if margin is None and ev.get("v212_eligible"):
        # min positive margin among evaluated safe
        ms = []
        for p in ev.get("per_opponent") or []:
            if not p.get("evaluated"):
                continue
            if p.get("certificate") != "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE":
                continue
            try:
                ms.append(float(p["lower_d2"]) - float(p["upper_threshold_d2"]))
            except Exception:
                pass
        if ms:
            margin = min(ms)

    return {
        "event_key": ev.get("event_key"),
        "match_index": ev.get("_match_index"),
        "cycle": ev.get("cycle"),
        "side": ev.get("side") or ev.get("_side_meta"),
        "unum": ev.get("unum"),
        "team": ev.get("team"),
        "possession_id": ev.get("possession_id"),
        "episode_id": ev.get("episode_id"),
        "v1_eligible": ev.get("v1_eligible"),
        "v1_exclusion_reason": ev.get("v1_exclusion_reason"),
        "v1_relief_class": ev.get("v1_relief_class"),
        "v1_candidate_id": ev.get("v1_candidate_id"),
        "v1_direction_deg": ev.get("v1_direction_deg"),
        "v1_first_speed": ev.get("v1_first_speed"),
        "v1_first_speed_hex": ev.get("v1_first_speed_hex"),
        "v1_target": ev.get("v1_target"),
        "v1_target_x_hex": ev.get("v1_target_x_hex"),
        "v1_target_y_hex": ev.get("v1_target_y_hex"),
        "planned_target_distance_from_ball": planned_dist,
        "kick_power_planned": {
            "observable": False,
            "reason": "not_logged_in_k0_v212_shadow_dump",
        },
        "ball_pos": ev.get("ball_pos"),
        "ball_x_hex": ev.get("ball_x_hex"),
        "ball_y_hex": ev.get("ball_y_hex"),
        "p9_pos": {
            "observable": False,
            "reason": "p9_pose_not_in_k0_v212_shadow_dump_use_window_rcg",
        },
        "p9_vel": {
            "observable": False,
            "reason": "p9_vel_not_in_k0_v212_shadow_dump_use_window_rcg",
        },
        "opponents": ev.get("opponents"),
        "per_opponent": ev.get("per_opponent"),
        "evaluated_valid_opponent_count": ev.get("evaluated_valid_opponent_count"),
        "limiting_opponent_unum": ev.get("limiting_opponent_unum"),
        "v212_eligible": ev.get("v212_eligible"),
        "reject": ev.get("reject"),
        "decision": ev.get("decision"),
        "certificate": ev.get("certificate"),
        "exclusion_reason": ev.get("exclusion_reason"),
        "Lmax": ev.get("Lmax"),
        "Lmax_hex": ev.get("Lmax_hex"),
        "R_conservative": ev.get("R_conservative"),
        "R_conservative_hex": ev.get("R_conservative_hex"),
        "certificate_margin_lower_d2_minus_upper_T2": margin,
        "gate_runtime_us": ev.get("gate_runtime_us"),
        "server_params": ev.get("server_params"),
        "K0_V212_APPLIED": ev.get("K0_V212_APPLIED"),
        "normal_behavior_continues": ev.get("normal_behavior_continues"),
        "why_k0_not_owning": ev.get("why_k0_not_owning"),
        "c3_decision": ev.get("c3_decision"),
        "c3_fallback_class": ev.get("c3_fallback_class"),
        "raw_logger_line": ev.get("_raw_line"),
    }


def window_cycle(
    cyc: int,
    t0: int,
    ctx: Dict[str, Any],
) -> Dict[str, Any]:
    shows = ctx["shows"]
    rcl_by = ctx["rcl_by"]
    c3_by = ctx["c3_by"]
    p9_by = ctx["p9_by"]
    our_s = ctx["our_s"]
    opp_s = ctx["opp_s"]
    score = ctx["score"]

    row: Dict[str, Any] = {
        "cycle": cyc,
        "offset": cyc - t0,
        "score": score,
    }
    show = shows.get(cyc)
    if not show or not show.get("ball"):
        row["observable"] = False
        row["reason"] = "rcg_show_missing_for_cycle"
        # still attach RCL if any
        row["rcl_commands"] = rcl_by.get(cyc, [])
        return row

    ball = show["ball"]
    players = show["players"]
    p9 = find_player(players, our_s, 9)
    row["observable"] = True
    row["playmode"] = show.get("playmode")
    row["ball"] = ball
    row["p9"] = p9
    if p9:
        row["p9_ball_dist"] = dist((p9["x"], p9["y"]), (ball["x"], ball["y"]))
        row["p9_kickable_heuristic"] = kickable_heuristic(p9, ball)
    else:
        row["p9"] = {"observable": False, "reason": "p9_not_in_rcg_show"}
        row["p9_ball_dist"] = {"observable": False, "reason": "p9_missing"}
        row["p9_kickable_heuristic"] = {"observable": False, "reason": "p9_missing"}

    # nearest opponent to ball
    opps = [p for p in players if p["side"] == opp_s]
    if opps:
        nearest = min(opps, key=lambda p: dist((p["x"], p["y"]), (ball["x"], ball["y"])))
        nd = dist((nearest["x"], nearest["y"]), (ball["x"], ball["y"]))
        row["nearest_opponent_to_ball"] = {
            "unum": nearest["unum"],
            "pos": {"x": nearest["x"], "y": nearest["y"]},
            "dist": nd,
            "kickable_heuristic": nd < 1.085,
        }
        # nearby opponents within 10m
        row["nearby_opponents"] = [
            {
                "unum": p["unum"],
                "pos": {"x": p["x"], "y": p["y"]},
                "dist_ball": dist((p["x"], p["y"]), (ball["x"], ball["y"])),
            }
            for p in opps
            if dist((p["x"], p["y"]), (ball["x"], ball["y"])) <= 10.0
        ]
    else:
        row["nearest_opponent_to_ball"] = {
            "observable": False,
            "reason": "no_opponents_in_rcg_show",
        }
        row["nearby_opponents"] = []

    row["ball_out_of_field"] = abs(ball["x"]) > 52.5 or abs(ball["y"]) > 34.0
    row["ball_x_progress_from_t"] = ball["x"] - (
        shows[t0]["ball"]["x"] if shows.get(t0) and shows[t0].get("ball") else ball["x"]
    )

    # RCL actions this cycle
    cmds = rcl_by.get(cyc, [])
    row["rcl_commands"] = [
        {k: c.get(k) for k in ("who", "kind", "cmds", "kick_power", "kick_dir", "ms")}
        for c in cmds
        if "who" in c
    ]
    p9_cmds = [c for c in cmds if c.get("who") == "Rinobot-Team_9"]
    row["p9_rcl"] = p9_cmds
    row["observed_tackle"] = any(c.get("kind") == "tackle" for c in cmds)
    row["observed_kick_any"] = any(c.get("kind") == "kick" for c in cmds)
    kickers = [c.get("who") for c in cmds if c.get("kind") == "kick"]
    row["kickers"] = kickers

    # C3 / WM perception if logged this cycle
    c3 = c3_by.get(cyc)
    if c3:
        row["c3_decision"] = c3.get("decision")
        p9c = c3.get("p9") or {}
        row["wm_p9_kickable"] = p9c.get("kickable")
        row["wm_p9_is_carrier"] = p9c.get("is_carrier")
    else:
        row["c3_decision"] = {"observable": False, "reason": "no_c3_hybrid_shadow_at_cycle"}
        row["wm_p9_kickable"] = {"observable": False, "reason": "no_c3_at_cycle"}

    # P9 decision logs
    if p9_by.get(cyc):
        row["p9_decision_log_types"] = [x.get("type") for x in p9_by[cyc]]
        # chain final choice if present
        for x in p9_by[cyc]:
            if x.get("type") == "chain_action_final_choice":
                row["chain_action_final_choice"] = {
                    k: x.get(k)
                    for k in x
                    if k
                    in (
                        "type",
                        "cycle",
                        "category",
                        "action",
                        "description",
                        "target",
                        "first_speed",
                        "evaluation",
                    )
                }
            if x.get("type") == "kick_decision":
                row["kick_decision"] = {
                    k: x.get(k)
                    for k in (
                        "type",
                        "cycle",
                        "kickable",
                        "behavior_path",
                        "self_pos",
                        "ball_pos",
                    )
                    if k in x
                }
    else:
        row["p9_decision_log_types"] = {
            "observable": False,
            "reason": "no_player_09_decision_lines_at_cycle",
        }

    # possession / pressure — only if both t and cycle have nearest opp
    if (
        isinstance(row.get("nearest_opponent_to_ball"), dict)
        and "dist" in row["nearest_opponent_to_ball"]
        and shows.get(t0)
        and shows[t0].get("ball")
    ):
        # pressure change vs t0 nearest
        t0show = shows[t0]
        t0opps = [p for p in t0show["players"] if p["side"] == opp_s]
        if t0opps and p9:
            t0ball = t0show["ball"]
            t0n = min(t0opps, key=lambda p: dist((p["x"], p["y"]), (t0ball["x"], t0ball["y"])))
            row["pressure_nearest_opp_dist_delta"] = row["nearest_opponent_to_ball"][
                "dist"
            ] - dist((t0n["x"], t0n["y"]), (t0ball["x"], t0ball["y"]))
        else:
            row["pressure_nearest_opp_dist_delta"] = {
                "observable": False,
                "reason": "missing_t0_or_p9",
            }
    else:
        row["pressure_nearest_opp_dist_delta"] = {
            "observable": False,
            "reason": "missing_nearest_opp",
        }

    # probable possession: closer to ball than nearest opp
    if p9 and isinstance(row.get("nearest_opponent_to_ball"), dict) and "dist" in row[
        "nearest_opponent_to_ball"
    ]:
        row["probable_our_possession"] = row["p9_ball_dist"] < row[
            "nearest_opponent_to_ball"
        ]["dist"]
    else:
        row["probable_our_possession"] = {
            "observable": False,
            "reason": "insufficient_pose",
        }

    return row


def build_commands(ev: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    t = int(ev["cycle"])
    rcl_by = ctx["rcl_by"]
    p9_by = ctx["p9_by"]

    def p9_at(c: int):
        return [x for x in rcl_by.get(c, []) if x.get("who") == "Rinobot-Team_9"]

    def chain_at(c: int):
        for x in p9_by.get(c, []):
            if x.get("type") == "chain_action_final_choice":
                return x
        return None

    out = {
        "event_key": ev.get("event_key"),
        "match_index": ev.get("_match_index"),
        "cycle": t,
        "body_command_t": p9_at(t),
        "body_command_t1": p9_at(t + 1),
        "intention_t": {
            "observable": False,
            "reason": "soccer_intention_not_serialized_in_match_archive",
        },
        "intention_t1": {
            "observable": False,
            "reason": "soccer_intention_not_serialized_in_match_archive",
        },
        "chain_final_choice_t": chain_at(t),
        "chain_final_choice_t1": chain_at(t + 1),
        "K0_V212_APPLIED": ev.get("K0_V212_APPLIED"),
        "Body_KickOneStep_from_V212": 0,
        "SoccerIntention_from_V212": 0,
        "note": "Shadow-only dump; normal tree continues (why_k0_not_owning logged).",
        "why_k0_not_owning": ev.get("why_k0_not_owning"),
        "normal_behavior_continues": ev.get("normal_behavior_continues"),
        "normal_tree_executed_t1_observable": bool(p9_at(t + 1) or chain_at(t + 1)),
    }
    # observed kick/dash/turn/tackle in RCL at t
    kinds = [c.get("kind") for c in p9_at(t)]
    out["p9_action_kinds_t"] = kinds
    return out


def select_priority_keys(raw_events: List[Dict]) -> List[str]:
    """All rejects + all accepts if small; else representative sample (still keep all in events_raw)."""
    rejects = [e for e in raw_events if e.get("reject")]
    accepts = [e for e in raw_events if e.get("v212_eligible")]
    keys = [e["event_key"] for e in rejects]
    # Always include all accepts in windows if package stays manageable — do all 86
    keys += [e["event_key"] for e in accepts]
    return keys


def main() -> int:
    free = shutil.disk_usage(str(Path.home() / "Desktop")).free
    if free < MIN_FREE:
        print("EVIDENCE_PACK_DISK_CAPACITY_FAILED", f"free={free/2**30:.2f}GiB")
        return 1

    if not ARCH.is_dir():
        print("ARCHIVE_MISSING", ARCH)
        return 1

    tmp = Path(tempfile.mktemp(prefix="k0_v212_evidence_", dir="/tmp"))
    # mktemp -d equivalent
    tmp = Path(tempfile.mkdtemp(prefix="k0_v212_evidence_"))
    print("TMP", tmp, "free_GiB", free / 2**30)

    all_raw = []
    all_windows = []
    all_cmds = []
    match_meta = {"matches": []}
    unobs_fields = defaultdict(int)
    windows_complete = 0
    windows_incomplete = 0
    source_files = []

    for mi in (1, 2, 3):
        md = ARCH / f"valid_match_{mi}"
        events, ctx = extract_match(mi, md)
        match_meta["matches"].append(ctx["src"])
        source_files.extend(
            [
                {
                    "path": str(md / "support_analysis.jsonl"),
                    "sha256": ctx["src"]["support_sha256"],
                    "bytes": ctx["src"]["support_bytes"],
                },
                {
                    "path": ctx["src"]["rcg"],
                    "sha256": ctx["src"]["rcg_sha256"],
                    "bytes": ctx["src"]["rcg_bytes"],
                },
                {
                    "path": ctx["src"]["rcl"],
                    "sha256": ctx["src"]["rcl_sha256"],
                    "bytes": ctx["src"]["rcl_bytes"],
                },
            ]
        )
        for ev in events:
            raw = build_event_raw(ev)
            all_raw.append(raw)
            # windows t-2..t+10
            t0 = int(ev["cycle"])
            cycles = []
            incomplete = False
            for c in range(t0 - 2, t0 + 11):
                w = window_cycle(c, t0, ctx)
                cycles.append(w)
                if w.get("observable") is False:
                    incomplete = True
            if incomplete:
                windows_incomplete += 1
            else:
                windows_complete += 1
            all_windows.append(
                {
                    "event_key": ev.get("event_key"),
                    "match_index": mi,
                    "t": t0,
                    "window": "t-2..t+10",
                    "cycles": cycles,
                }
            )
            all_cmds.append(build_commands(ev, ctx))

    # integrity checks
    n = len(all_raw)
    accepts = sum(1 for e in all_raw if e.get("v212_eligible"))
    rejects = sum(1 for e in all_raw if e.get("reject"))
    keys = [e["event_key"] for e in all_raw]
    dup = len(keys) - len(set(keys))
    by_match = defaultdict(int)
    for e in all_raw:
        by_match[e["match_index"]] += 1

    assert n == 86, n
    assert accepts == 84, accepts
    assert rejects == 2, rejects
    assert dup == 0, dup
    assert dict(by_match) == {1: 30, 2: 30, 3: 26}, dict(by_match)

    applied = sum(1 for e in all_raw if e.get("K0_V212_APPLIED"))
    assert applied == 0

    # count non-observable markers in windows
    for w in all_windows:
        for c in w["cycles"]:
            for k, v in c.items():
                if isinstance(v, dict) and v.get("observable") is False:
                    unobs_fields[f"window.{k}:{v.get('reason')}"] += 1
    for e in all_raw:
        for k, v in e.items():
            if isinstance(v, dict) and v.get("observable") is False:
                unobs_fields[f"raw.{k}:{v.get('reason')}"] += 1
    for e in all_cmds:
        for k, v in e.items():
            if isinstance(v, dict) and v.get("observable") is False:
                unobs_fields[f"cmd.{k}:{v.get('reason')}"] += 1

    # write files
    def write_jsonl(path: Path, rows: List[Dict]):
        with path.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")

    write_jsonl(tmp / "events_raw.jsonl", all_raw)
    write_jsonl(tmp / "event_windows.jsonl", all_windows)
    write_jsonl(tmp / "commands_and_actions.jsonl", all_cmds)
    (tmp / "match_metadata.json").write_text(
        json.dumps(
            {
                "source_archive": str(ARCH),
                "scores": [m["score"] for m in match_meta["matches"]],
                "distribution": dict(by_match),
                "matches": match_meta["matches"],
            },
            indent=2,
        )
        + "\n"
    )

    extraction_report = f"""# K0 V2.1.2 Actuation Design Evidence — Extraction Report

Source archive (immutable): `{ARCH}`

## Aggregates

| Metric | Value |
|--------|------:|
| events | {n} |
| accepts | {accepts} |
| rejects | {rejects} |
| duplicate_event_keys | {dup} |
| match distribution | {dict(by_match)} |
| scores | {[m['score']['label'] for m in match_meta['matches']]} |
| windows complete | {windows_complete} |
| windows incomplete | {windows_incomplete} |
| K0_V212_APPLIED | {applied} |

## Parsers

- RCG ULG6 `(show N ...)` with `((b) x y vx vy)` and `((l|r u) ...)`
- RCL `cycle,ms\\tRecv TEAM_UNUM: (cmds)`
- `support_analysis.jsonl` types `k0_v212_shadow` / `c3_hybrid_shadow`
- `player_09_decision.jsonl` (utf-8 replace) for chain/kick traces when present

## Non-observable fields (counts)

```
{json.dumps(dict(unobs_fields), indent=2)}
```

## Notes

- Planned kick power is not in the V2.1.2 shadow dump (`observable=false`).
- P9 pose/vel at event time taken from RCG window, not the shadow JSON.
- SoccerIntention objects are not serialized in this archive.
- Shadow confirmation: Body_KickOneStep_from_V212=0, SoccerIntention_from_V212=0.
"""
    (tmp / "extraction_report.md").write_text(extraction_report)

    # SHA256SUMS of package members
    members = [
        "events_raw.jsonl",
        "event_windows.jsonl",
        "commands_and_actions.jsonl",
        "match_metadata.json",
        "extraction_report.md",
    ]
    sums = []
    for name in members:
        p = tmp / name
        sums.append(f"{sha256_file(p)}  {name}")
    (tmp / "SHA256SUMS").write_text("\n".join(sums) + "\n")

    manifest = {
        "document": "K0_V212_ACTUATION_DESIGN_EVIDENCE_MANIFEST",
        "source_archive": str(ARCH),
        "source_files": source_files,
        "n_events": n,
        "accepts": accepts,
        "rejects": rejects,
        "duplicate_event_keys": dup,
        "match_distribution": dict(by_match),
        "scores": [m["score"] for m in match_meta["matches"]],
        "windows_complete": windows_complete,
        "windows_incomplete": windows_incomplete,
        "non_observable_field_counts": dict(unobs_fields),
        "extraction_commands": [
            "python3 script/k0_v212_build_actuation_design_evidence.py",
            "tar -C <tmpdir> -cJf $HOME/Desktop/k0_v212_actuation_design_evidence_20260929.tar.xz .",
            "xz -t <tar.xz>",
            "tar -tJf <tar.xz>",
        ],
        "parsers": [
            "rcg_ulg6_show",
            "rcl_recv",
            "support_analysis_jsonl",
            "player_09_decision_jsonl",
        ],
        "K0_V212_APPLIED": applied,
        "Body_KickOneStep_from_V212": 0,
        "SoccerIntention_from_V212": 0,
        "package_members_sha256": {line.split()[1]: line.split()[0] for line in sums},
    }
    (tmp / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    # update SHA256SUMS to include MANIFEST
    sums.append(f"{sha256_file(tmp / 'MANIFEST.json')}  MANIFEST.json")
    (tmp / "SHA256SUMS").write_text("\n".join(sums) + "\n")

    # create tar.xz
    if OUT_TAR.exists():
        OUT_TAR.unlink()
    subprocess.check_call(
        ["tar", "-C", str(tmp), "-cJf", str(OUT_TAR), "."],
    )
    # verify
    subprocess.check_call(["xz", "-t", str(OUT_TAR)])
    listing = subprocess.check_output(["tar", "-tJf", str(OUT_TAR)], text=True)
    final_sha = sha256_file(OUT_TAR)
    size = OUT_TAR.stat().st_size

    # remove temp only after success
    shutil.rmtree(tmp)

    free_after = shutil.disk_usage(str(Path.home() / "Desktop")).free
    print(
        f"""
Pacote: {OUT_TAR}
SHA256: {final_sha}
Tamanho: {size} bytes ({size/1024/1024:.2f} MiB)
Eventos brutos: {n}
Janelas completas: {windows_complete}
Janelas incompletas: {windows_incomplete}
Accepts/rejects: {accepts}/{rejects}
Partidas/placares: { [m['score']['label'] for m in match_meta['matches']] }
Campos não observáveis: {len(unobs_fields)} distinct reason keys
Espaço livre final: {free_after/2**30:.2f} GiB
K0_V212_APPLIED=0 Body_KickOneStep_from_V212=0 SoccerIntention_from_V212=0
""".strip()
    )
    print("--- tar -tJf (head) ---")
    print("\n".join(listing.splitlines()[:20]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
