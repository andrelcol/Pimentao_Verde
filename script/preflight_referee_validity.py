#!/usr/bin/env python3
"""Reusable referee / kickoff / full-match lifecycle preflight for behavioral acquires.

Marks a match invalid when coach-without-referee, force_play_on, illegal kickoff,
stuck OOB under play_on, permanent kick_off, incomplete logs, or incomplete
match lifecycle (missing second half / time_over / wrong start count) are detected.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

try:
    from verify_server_termination_config import parse_params_from_paths
except ImportError:  # pragma: no cover
    parse_params_from_paths = None  # type: ignore

BALL = re.compile(r"\(\(b\)\s+([-\d.eE+]+)\s+([-\d.eE+]+)")
SHOW = re.compile(r"^\(show\s+(\d+)")
PM = re.compile(r"^\(playmode\s+(\d+)\s+(\S+)\)")
REF = re.compile(r"\(referee\s+([^)]+)\)")
TIME_EXTENDED_RE = re.compile(r"\(referee\s+time_extended\)|time_extended", re.I)
PENALTY_SETUP_RE = re.compile(r"penalty_setup_|penalty_ready_|penalty_taken_", re.I)
FORCE_RE = re.compile(
    r"\[force_play_on\]\s+play_on\s+at\s+cycle|"
    r"doChangeMode\(\s*PM_PlayOn\s*\)|"
    r"sent_command=\(change_mode\s+play_on\)|"
    r"\(change_mode\s+play_on\)",
    re.I,
)
START_SENT_RE = re.compile(
    r"trainer:\s*\[safe_kickoff\]\s*sent_command=\(start\)(?P<body>.*)$",
    re.M,
)
START_ACK_RE = re.compile(
    r"trainer:\s*\[safe_kickoff\]\s*start_ack(?P<body>.*)$",
    re.M,
)
KV_RE = re.compile(r"(\w+)=(\S+)")
START_FALLBACK_RE = re.compile(r"sent_command=\(start\)|OK send command\s+\[\(start\)\]")
HALFTIME_LOG_RE = re.compile(r"trainer:\s*\[safe_kickoff\]\s*halftime_observed")
TIME_OVER_LOG_RE = re.compile(r"trainer:\s*\[safe_kickoff\]\s*normal_time_over|playmode_change.*to=time_over")
COACH_RE = re.compile(r"server::coach(?!_)=(?P<v>\S+)|\"coach\"\s*:\s*(?P<j>true|false|1|0)", re.I)
CWR_RE = re.compile(
    r"server::coach_w_referee=(?P<v>\S+)|\"coach_w_referee\"\s*:\s*(?P<j>true|false|1|0)",
    re.I,
)
WRAPPER_TIMEOUT_RE = re.compile(r"wrapper_timeout|MATCH_WRAPPER_TIMEOUT|killed_by_duration", re.I)

MAX_OOB_PLAY_ON_STREAK = 25
RESTART_PREFIXES = ("kick_in", "corner_kick", "goal_kick", "free_kick")
FORBIDDEN_START_PREV = (
    "play_on",
    "kick_in_l",
    "kick_in_r",
    "corner_kick_l",
    "corner_kick_r",
    "goal_kick_l",
    "goal_kick_r",
    "free_kick_l",
    "free_kick_r",
    "kick_off_l",
    "kick_off_r",
)


def _truthy(raw: str | None) -> bool | None:
    if raw is None:
        return None
    v = raw.strip().lower().rstrip(",")
    if v in {"1", "true", "on", "yes"}:
        return True
    if v in {"0", "false", "off", "no"}:
        return False
    return None


def parse_rcg(rcg: Path) -> dict[str, Any]:
    playmodes: list[tuple[int, str]] = []
    n_show = 0
    oob_play_on = 0
    max_streak_po = 0
    streak_po = 0
    first_play_on = None
    current = "before_kick_off"
    with rcg.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = PM.match(line)
            if m:
                cyc, mode = int(m.group(1)), m.group(2)
                playmodes.append((cyc, mode))
                current = mode
                if mode == "play_on" and first_play_on is None:
                    first_play_on = cyc
                if mode != "play_on":
                    streak_po = 0
                continue
            sm = SHOW.match(line)
            if not sm:
                continue
            n_show += 1
            b = BALL.search(line)
            if not b:
                continue
            x, y = float(b.group(1)), float(b.group(2))
            is_oob = abs(x) > 52.7 or abs(y) > 34.2
            if is_oob and current == "play_on":
                oob_play_on += 1
                streak_po += 1
                max_streak_po = max(max_streak_po, streak_po)
            else:
                streak_po = 0
    modes = [m for _, m in playmodes]
    kickoff_to_play_on = False
    for i in range(len(modes) - 1):
        if modes[i].startswith("kick_off") and modes[i + 1] == "play_on":
            kickoff_to_play_on = True
            break
    if not kickoff_to_play_on and first_play_on is not None:
        ko = [i for i, m in enumerate(modes) if m.startswith("kick_off")]
        po = [i for i, m in enumerate(modes) if m == "play_on"]
        if ko and po and min(ko) < min(po):
            kickoff_to_play_on = True
    stuck_kick_off = (
        bool(modes)
        and all(m.startswith("kick_off") or m == "before_kick_off" for m in modes)
        and first_play_on is None
    )

    # Lifecycle from RCG playmodes (not just names — sequence evidence).
    first_half_started = False
    first_half_play_on = False
    halftime_observed = False
    second_half_started = False
    second_half_play_on = False
    time_over = any(m == "time_over" for m in modes)
    kick_off_l_seen = False
    kick_off_r_seen = False
    saw_first_play_on = False
    for cyc, mode in playmodes:
        if mode == "kick_off_l":
            kick_off_l_seen = True
            if not saw_first_play_on:
                first_half_started = True
            elif halftime_observed and not second_half_started:
                # Unusual but legal if kickOff side logic differs.
                second_half_started = True
        if mode == "kick_off_r":
            kick_off_r_seen = True
            if saw_first_play_on:
                second_half_started = True
        if mode == "play_on":
            if not saw_first_play_on:
                first_half_play_on = True
                saw_first_play_on = True
            elif halftime_observed or second_half_started:
                second_half_play_on = True
        if mode == "before_kick_off" and saw_first_play_on and not time_over:
            # callHalfTime() returns to before_kick_off (stadium.cpp).
            if not second_half_started:
                halftime_observed = True

    # Side swap expectation for normal 2-half match: 1st kick_off_l, 2nd kick_off_r
    # (Stadium::kickOff uses (time/half_time)%2).
    sides_swapped_as_expected = bool(kick_off_l_seen and kick_off_r_seen and second_half_started)
    penalty_modes = any(PENALTY_SETUP_RE.search(m) for m in modes)

    return {
        "n_show": n_show,
        "playmodes": playmodes,
        "first_play_on_cycle": first_play_on,
        "kickoff_to_play_on": kickoff_to_play_on,
        "stuck_kick_off": stuck_kick_off,
        "oob_during_play_on_cycles": oob_play_on,
        "max_oob_streak_during_play_on": max_streak_po,
        "restart_exposure": {
            "kick_in": sum(1 for m in modes if m.startswith("kick_in")),
            "corner_kick": sum(1 for m in modes if m.startswith("corner_kick")),
            "goal_kick": sum(1 for m in modes if m.startswith("goal_kick")),
        },
        "lifecycle_rcg": {
            "first_half_started": first_half_started or kick_off_l_seen,
            "first_half_play_on": first_half_play_on,
            "halftime_observed": halftime_observed,
            "second_half_started": second_half_started,
            "second_half_play_on": second_half_play_on,
            "time_over": time_over,
            "kick_off_l_seen": kick_off_l_seen,
            "kick_off_r_seen": kick_off_r_seen,
            "sides_swapped_as_expected": sides_swapped_as_expected,
            "penalty_shootout_modes": penalty_modes,
        },
    }


def scan_logs(match_dir: Path) -> dict[str, Any]:
    force_count = 0
    coach = None
    cwr = None
    playmode_changes: list[str] = []
    start_commands: list[dict[str, Any]] = []
    start_acks: list[dict[str, Any]] = []
    halftime_log = False
    time_over_log = False
    time_extended_log = False
    wrapper_timeout = False
    raw_start_hits = 0
    requested_termination: dict[str, Any] | None = None
    effective_termination: dict[str, Any] | None = None
    termination_verify_ok: bool | None = None

    scan_names = {
        "trainer_force_play_on.log",
        "trainer_safe_kickoff.log",
        "rcssserver.log",
        "rcssserver_cmdline.txt",
        "referee_runtime.json",
        "termination_config_verify.json",
        "batch_runner.log",
        "match_1.runner.log",
    }
    for path in match_dir.rglob("*"):
        if not path.is_file():
            continue
        name = path.name
        if name.startswith("trainer_") and name.endswith(".log"):
            pass
        elif name not in scan_names and path.suffix not in {".log"}:
            if name not in {"rcssserver_cmdline.txt", "referee_runtime.json"}:
                continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        force_count += text.count("[force_play_on] play_on at cycle")
        force_count += len(re.findall(r"sent_command=\(change_mode\s+play_on\)", text))
        force_count += len(re.findall(r"OK send command\s+\[\(change_mode\s+play_on\)\]", text))
        if WRAPPER_TIMEOUT_RE.search(text):
            wrapper_timeout = True
        if HALFTIME_LOG_RE.search(text):
            halftime_log = True
        if TIME_OVER_LOG_RE.search(text):
            time_over_log = True
        if TIME_EXTENDED_RE.search(text):
            time_extended_log = True
        for m in START_SENT_RE.finditer(text):
            kv = dict(KV_RE.findall(m.group("body") or ""))
            start_commands.append(
                {
                    "reason": kv.get("reason", "unspecified"),
                    "ok": kv.get("ok"),
                    "cycle": int(kv["cycle"]) if kv.get("cycle", "").isdigit() else None,
                    "previous_mode": kv.get("previous_mode"),
                    "source": path.name,
                }
            )
        for m in START_ACK_RE.finditer(text):
            kv = dict(KV_RE.findall(m.group("body") or ""))
            start_acks.append(
                {
                    "reason": kv.get("reason", "unspecified"),
                    "cycle": int(kv["cycle"]) if kv.get("cycle", "").isdigit() else None,
                    "previous_mode": kv.get("previous_mode"),
                    "posterior_mode": kv.get("posterior_mode"),
                    "source": path.name,
                }
            )
        raw_start_hits += len(START_FALLBACK_RE.findall(text))
        for m in COACH_RE.finditer(text):
            coach = _truthy(m.group("v") or m.group("j")) if coach is None else coach
        for m in CWR_RE.finditer(text):
            cwr = _truthy(m.group("v") or m.group("j")) if cwr is None else cwr
        for line in text.splitlines():
            if "playmode_change" in line:
                playmode_changes.append(line.strip())

    rt = match_dir / "logs" / "referee_runtime.json"
    if not rt.is_file():
        rt = match_dir / "referee_runtime.json"
    if rt.is_file():
        try:
            data = json.loads(rt.read_text(encoding="utf-8"))
            if "coach" in data:
                coach = bool(data["coach"])
            if "coach_w_referee" in data:
                cwr = bool(data["coach_w_referee"])
            if "requested_termination" in data:
                requested_termination = data["requested_termination"]
            if "effective_termination" in data:
                effective_termination = data["effective_termination"]
            if "termination_verify_ok" in data:
                termination_verify_ok = bool(data["termination_verify_ok"])
        except Exception:
            pass
    ver = match_dir / "logs" / "termination_config_verify.json"
    if not ver.is_file():
        ver = match_dir / "termination_config_verify.json"
    if ver.is_file():
        try:
            v = json.loads(ver.read_text(encoding="utf-8"))
            effective_termination = v.get("effective") or effective_termination
            termination_verify_ok = bool(v.get("ok")) if termination_verify_ok is None else termination_verify_ok
        except Exception:
            pass

    # Prefer structured trainer records; fall back to raw count for older logs.
    if start_commands:
        start_count = len(start_commands)
    else:
        start_count = int(raw_start_hits)

    start_during_restart = any(
        (c.get("previous_mode") or "") in FORBIDDEN_START_PREV for c in start_commands
    )

    # Also scan rcl for referee time_extended
    for rcl in match_dir.rglob("*.rcl"):
        try:
            rtxt = rcl.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if TIME_EXTENDED_RE.search(rtxt):
            time_extended_log = True
            break

    return {
        "force_play_on_count": int(force_count),
        "safe_start_count": int(start_count),
        "start_commands": start_commands,
        "start_acks": start_acks,
        "halftime_log": halftime_log,
        "time_over_log": time_over_log,
        "time_extended_log": time_extended_log,
        "wrapper_timeout": wrapper_timeout,
        "start_during_restart": start_during_restart,
        "coach": coach,
        "coach_w_referee": cwr,
        "playmode_change_log_lines": playmode_changes[:200],
        "requested_termination": requested_termination,
        "effective_termination": effective_termination,
        "termination_verify_ok": termination_verify_ok,
    }


def port_residue_active(port: int | None) -> bool:
    if port is None:
        return False
    tokens = (f"-p {port}", f"-p {port + 1}", f"-p {port + 2}", f"server::port={port}", f"port={port}")
    bins = ("rcssserver", "sample_player", "sample_coach", "sample_trainer", "helios_player", "helios_coach")
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except (OSError, PermissionError):
            continue
        if not any(b in cmd for b in bins):
            continue
        if any(t in cmd for t in tokens):
            return True
    return False


def evaluate_match(
    match_dir: Path,
    *,
    max_oob_play_on_streak: int = MAX_OOB_PLAY_ON_STREAK,
    require_restart_if_oob_exposure: bool = True,
    require_complete_lifecycle: bool = True,
    expected_start_count: int = 2,
    port: int | None = None,
    check_port_residue: bool = False,
) -> dict[str, Any]:
    reasons: list[str] = []
    logs = scan_logs(match_dir)
    rcgs = sorted(match_dir.rglob("*.rcg")) + sorted(match_dir.rglob("*.rcg.gz"))
    truncated = False
    rcg_info: dict[str, Any] = {
        "n_show": 0,
        "playmodes": [],
        "first_play_on_cycle": None,
        "kickoff_to_play_on": False,
        "stuck_kick_off": False,
        "oob_during_play_on_cycles": 0,
        "max_oob_streak_during_play_on": 0,
        "restart_exposure": {"kick_in": 0, "corner_kick": 0, "goal_kick": 0},
        "lifecycle_rcg": {
            "first_half_started": False,
            "first_half_play_on": False,
            "halftime_observed": False,
            "second_half_started": False,
            "second_half_play_on": False,
            "time_over": False,
            "kick_off_l_seen": False,
            "kick_off_r_seen": False,
            "sides_swapped_as_expected": False,
        },
    }
    if not rcgs:
        truncated = True
        reasons.append("missing_rcg")
    else:
        try:
            rcg_info = parse_rcg(rcgs[0])
        except Exception as exc:  # noqa: BLE001
            truncated = True
            reasons.append(f"rcg_parse_error:{exc}")

    coach = logs["coach"]
    cwr = logs["coach_w_referee"]
    referee_present = True
    if coach is True and cwr is not True:
        referee_present = False
        reasons.append("coach_without_referee")
    if coach is None and cwr is None:
        if logs["force_play_on_count"] > 0:
            referee_present = False
            reasons.append("coach_referee_config_unknown_with_force_play_on")

    safe_start_used = logs["safe_start_count"] > 0
    if logs["force_play_on_count"] > 0:
        reasons.append("force_play_on_or_change_mode_play_on")
    if not safe_start_used and not truncated:
        if not rcg_info["kickoff_to_play_on"]:
            reasons.append("safe_start_not_logged")
    if not rcg_info["kickoff_to_play_on"] and rcg_info["first_play_on_cycle"] is None:
        reasons.append("no_legal_kickoff_to_play_on")
    if rcg_info["stuck_kick_off"]:
        reasons.append("stuck_kick_off_l")
    if rcg_info["max_oob_streak_during_play_on"] > max_oob_play_on_streak:
        reasons.append("oob_frozen_under_play_on")

    rexp = rcg_info["restart_exposure"]
    total_restarts = sum(rexp.values())
    oob_exposure = rcg_info["oob_during_play_on_cycles"] > 0 or rcg_info["max_oob_streak_during_play_on"] > 0
    restart_status = "observed" if total_restarts > 0 else "not_observable"
    if require_restart_if_oob_exposure and oob_exposure and total_restarts == 0:
        reasons.append("oob_exposure_without_restart")
    if truncated:
        reasons.append("truncated_or_incomplete_logs")
    if check_port_residue and port_residue_active(port):
        reasons.append("previous_run_processes_still_active")
    if logs["wrapper_timeout"]:
        reasons.append("wrapper_timeout_before_time_over")
    if logs["start_during_restart"]:
        reasons.append("start_during_normal_restart")

    life = rcg_info["lifecycle_rcg"]
    start_cmds = logs["start_commands"]
    reasons_set = {c.get("reason") for c in start_cmds}
    first_half_started_legally = bool(
        life["first_half_started"]
        and (
            any(c.get("reason") == "first_half_start" for c in start_cmds)
            or logs["safe_start_count"] >= 1
        )
    )
    second_half_started_legally = bool(
        life["second_half_started"]
        and (
            any(c.get("reason") == "second_half_start" for c in start_cmds)
            or (logs["safe_start_count"] >= 2 and life["halftime_observed"])
        )
    )
    halftime_observed = bool(life["halftime_observed"] or logs["halftime_log"])
    normal_time_over = bool(life["time_over"] or logs["time_over_log"])
    both_halves_play_on = bool(life["first_half_play_on"] and life["second_half_play_on"])
    start_command_count = int(logs["safe_start_count"])

    # Effective termination params from RCG server_param (authoritative).
    effective_from_rcg: dict[str, Any] = {}
    if rcgs and parse_params_from_paths is not None:
        effective_from_rcg = parse_params_from_paths([rcgs[0]])
    eff = logs.get("effective_termination") or {}
    if effective_from_rcg:
        eff = {
            "nr_extra_halfs": effective_from_rcg.get("nr_extra_halfs", eff.get("nr_extra_halfs")),
            "penalty_shoot_outs": effective_from_rcg.get(
                "penalty_shoot_outs", eff.get("penalty_shoot_outs")
            ),
            "golden_goal": effective_from_rcg.get("golden_goal", eff.get("golden_goal")),
            "half_time": effective_from_rcg.get("half_time", eff.get("half_time")),
            "nr_normal_halfs": effective_from_rcg.get(
                "nr_normal_halfs", eff.get("nr_normal_halfs")
            ),
            "source": effective_from_rcg.get("_source") or eff.get("source"),
        }
    req = logs.get("requested_termination") or {
        "nr_extra_halfs": 0,
        "penalty_shoot_outs": False,
        "golden_goal": False,
    }
    extra_cfg = eff.get("nr_extra_halfs")
    pens_cfg = eff.get("penalty_shoot_outs")
    time_extended_observed = bool(logs.get("time_extended_log"))
    penalty_modes = bool(life.get("penalty_shootout_modes"))

    if extra_cfg is None and require_complete_lifecycle and not truncated:
        reasons.append("termination_config_absent")
    if extra_cfg is not None and int(extra_cfg) != 0:
        reasons.append("extra_halfs_enabled")
    if pens_cfg is True:
        reasons.append("penalty_shoot_outs_enabled")
    if time_extended_observed:
        reasons.append("time_extended_observed")
    if penalty_modes:
        reasons.append("penalty_shootout_playmodes")
    if (
        logs.get("termination_verify_ok") is False
        and require_complete_lifecycle
    ):
        reasons.append("termination_config_verify_failed")
    if (
        req.get("nr_extra_halfs") is not None
        and extra_cfg is not None
        and int(req["nr_extra_halfs"]) != int(extra_cfg)
    ):
        reasons.append("termination_config_diverged_from_request")

    lifecycle = {
        "first_half_started_legally": first_half_started_legally,
        "halftime_observed": halftime_observed,
        "second_half_started_legally": second_half_started_legally,
        "normal_time_over_observed": normal_time_over,
        "regulation_time_over_observed": normal_time_over and not time_extended_observed,
        "start_command_count": start_command_count,
        "start_commands": [
            {"reason": c.get("reason"), "cycle": c.get("cycle"), "previous_mode": c.get("previous_mode")}
            for c in start_cmds
        ]
        or (
            [{"reason": "unspecified"} for _ in range(start_command_count)]
            if start_command_count
            else []
        ),
        "start_acks": logs["start_acks"],
        "both_halves_have_play_on": both_halves_play_on,
        "sides_swapped_as_expected": bool(life["sides_swapped_as_expected"]),
        "expected_start_count": expected_start_count,
        "extra_halfs_configured": extra_cfg,
        "penalty_shoot_outs_configured": pens_cfg,
        "time_extended_observed": time_extended_observed,
        "requested_termination": req,
        "effective_termination": eff,
    }

    if require_complete_lifecycle:
        if not first_half_started_legally:
            reasons.append("first_half_not_started_legally")
        if not halftime_observed:
            reasons.append("halftime_not_observed")
        if not second_half_started_legally:
            reasons.append("second_half_not_started")
        if not both_halves_play_on:
            reasons.append("missing_play_on_in_one_or_both_halves")
        if not normal_time_over:
            reasons.append("normal_time_over_not_observed")
        if start_command_count != expected_start_count:
            reasons.append(f"start_command_count_expected_{expected_start_count}_got_{start_command_count}")
        if start_command_count > expected_start_count:
            reasons.append("unexpected_extra_start_command")
        if not life["sides_swapped_as_expected"]:
            reasons.append("sides_not_swapped_as_expected")
        # Stuck waiting for second half: before_kick_off after halftime, no second kick_off
        if halftime_observed and not second_half_started_legally:
            reasons.append("stuck_before_kick_off_after_halftime")
        # Truncation right after regulation without time_over → inconclusive (not valid)
        if truncated and not normal_time_over:
            reasons.append("truncated_before_regulation_time_over")
        # RCG ends at/after regulation cycle budget with no time_over (classic 0-0
        # wrapper stop at cycle 6000 when extras were enabled / match hung).
        half_time_s = None
        if isinstance(eff.get("half_time"), (int, float)):
            half_time_s = int(eff["half_time"])
        elif effective_from_rcg.get("half_time") is not None:
            half_time_s = int(effective_from_rcg["half_time"])
        n_show = int(rcg_info.get("n_show") or 0)
        regulation_cycles = (half_time_s or 300) * 10 * 2  # two halves, 0.1s step
        if (
            not normal_time_over
            and not time_extended_observed
            and n_show >= max(1, regulation_cycles - 5)
        ):
            reasons.append("truncated_before_regulation_time_over")
            truncated = True

    valid_complete_match = (
        require_complete_lifecycle
        and first_half_started_legally
        and halftime_observed
        and second_half_started_legally
        and both_halves_play_on
        and normal_time_over
        and start_command_count == expected_start_count
        and life["sides_swapped_as_expected"]
        and not logs["start_during_restart"]
        and logs["force_play_on_count"] == 0
        and not time_extended_observed
        and extra_cfg == 0
        and pens_cfg is False
        and "wrapper_timeout_before_time_over" not in reasons
        and "termination_config_absent" not in reasons
    )
    lifecycle["valid_complete_match"] = bool(valid_complete_match)

    dedup_pm: list[tuple[int, str]] = []
    for cyc, mode in rcg_info["playmodes"]:
        if not dedup_pm or dedup_pm[-1][1] != mode:
            dedup_pm.append((cyc, mode))

    valid = len(reasons) == 0 and referee_present and logs["force_play_on_count"] == 0
    if not referee_present:
        valid = False
    if require_complete_lifecycle and not valid_complete_match:
        valid = False

    out = {
        "match_dir": str(match_dir),
        "referee_present": referee_present,
        "safe_start_used": safe_start_used,
        "force_play_on_count": logs["force_play_on_count"],
        "first_play_on_cycle": rcg_info["first_play_on_cycle"],
        "oob_during_play_on_cycles": rcg_info["oob_during_play_on_cycles"],
        "max_oob_streak_during_play_on": rcg_info["max_oob_streak_during_play_on"],
        "restart_exposure": rexp,
        "restart_status": restart_status,
        "kickoff_to_play_on": rcg_info["kickoff_to_play_on"],
        "stuck_kick_off": rcg_info["stuck_kick_off"],
        "coach": coach,
        "coach_w_referee": cwr,
        "playmodes_dedup": dedup_pm,
        "lifecycle": lifecycle,
        "first_half_started_legally": lifecycle["first_half_started_legally"],
        "halftime_observed": lifecycle["halftime_observed"],
        "second_half_started_legally": lifecycle["second_half_started_legally"],
        "normal_time_over_observed": lifecycle["normal_time_over_observed"],
        "regulation_time_over_observed": lifecycle["regulation_time_over_observed"],
        "start_command_count": lifecycle["start_command_count"],
        "start_commands": lifecycle["start_commands"],
        "both_halves_have_play_on": lifecycle["both_halves_have_play_on"],
        "extra_halfs_configured": lifecycle["extra_halfs_configured"],
        "penalty_shoot_outs_configured": lifecycle["penalty_shoot_outs_configured"],
        "time_extended_observed": lifecycle["time_extended_observed"],
        "valid_complete_match": lifecycle["valid_complete_match"],
        "valid_for_behavioral_analysis": bool(valid),
        "invalid_reasons": reasons,
        "max_oob_play_on_streak_allowed": max_oob_play_on_streak,
        "require_complete_lifecycle": require_complete_lifecycle,
        "start_reasons_seen": sorted(r for r in reasons_set if r),
    }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("match_dir", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--max-oob-play-on-streak", type=int, default=MAX_OOB_PLAY_ON_STREAK)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--check-port-residue", action="store_true")
    ap.add_argument(
        "--allow-incomplete-lifecycle",
        action="store_true",
        help="Do not require two halves + time_over (debug only).",
    )
    ap.add_argument("--expected-start-count", type=int, default=2)
    args = ap.parse_args()
    row = evaluate_match(
        args.match_dir,
        max_oob_play_on_streak=args.max_oob_play_on_streak,
        port=args.port,
        check_port_residue=args.check_port_residue,
        require_complete_lifecycle=not args.allow_incomplete_lifecycle,
        expected_start_count=args.expected_start_count,
    )
    text = json.dumps(row, indent=2)
    print(text)
    out = args.out or (args.match_dir / "referee_preflight.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf-8")
    return 0 if row["valid_for_behavioral_analysis"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
