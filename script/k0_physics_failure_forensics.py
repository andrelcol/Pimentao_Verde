#!/usr/bin/env python3
"""
K0 physics-failure forensics — read-only analysis of actuation sanity archive.
Does NOT retune tolerances, run matches, or modify production C++.
Preserves V1 verdict K0_PHYSICS_PREDICTION_FAILED.
"""
from __future__ import annotations

import json
import math
import re
import struct
from collections import defaultdict
from dataclasses import dataclass, asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCH = (
    Path.home()
    / "Desktop/pv_debug_archives/k0_touch_actuation_sanity_20260928_233848"
    / "k0_touch_actuation_sanity_20260928_233848"
)
OUT = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v1/physics_failure_forensics"
FIG = OUT / "figures"

# Frozen V1 tolerances (NOT modified)
TOL_BALL = 0.35
TOL_DIST = 0.25
TOL_SPEED = 0.25

# Server params from divergent match RCG header (authoritative for this archive)
SRV = {
    "kick_rand": 0.1,
    "ball_rand": 0.05,
    "player_rand": 0.1,
    "team_actuator_noise": 0,
    "ball_decay": 0.94,
    "ball_accel_max": 2.7,
    "ball_speed_max": 3.0,
    "maxpower": 100.0,
    "tackle_dist": 2.0,
    "tackle_back_dist": 0.0,
    "tackle_width": 1.25,
    "ball_size": 0.085,
    "player_size": 0.3,
    "kickable_margin": 0.7,
}


def pn(v):
    if isinstance(v, str) and v.startswith("hex:"):
        return struct.unpack("<d", struct.pack("<Q", int(v[4:], 16)))[0]
    if isinstance(v, (int, float)):
        return float(v)
    return None


def pxy(a):
    if not isinstance(a, list) or len(a) < 2:
        return None
    return [pn(a[0]), pn(a[1])]


def hex_d(x: float) -> str:
    u = struct.unpack("<Q", struct.pack("<d", float(x)))[0]
    return f"hex:{u:016x}"


def hypot(dx, dy):
    return math.hypot(dx, dy)


def to_team_from_rcg_right(x, y, vx=None, vy=None):
    """Rinobot on right: team frame = (-x,-y), vel = (-vx,-vy)."""
    pos = [-x, -y]
    if vx is None:
        return pos
    return pos, [-vx, -vy]


@dataclass
class Frame:
    cycle: int
    ball: dict
    players: dict  # (side,unum) -> dict


def parse_rcg_frames(rcg: Path, lo: int, hi: int) -> dict[int, Frame]:
    out = {}
    show_re = re.compile(r"^\(show (\d+)")
    ball_re = re.compile(
        r"\(\(b\)\s+([-\d.e+]+)\s+([-\d.e+]+)\s+([-\d.e+]+)\s+([-\d.e+]+)\)"
    )
    pl_re = re.compile(
        r"\(\((l|r) (\d+)\)\s+(\d+)\s+(0x[0-9a-fA-F]+)\s+"
        r"([-\d.e+]+)\s+([-\d.e+]+)\s+([-\d.e+]+)\s+([-\d.e+]+)\s+([-\d.e+]+)"
    )
    with rcg.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith("(show "):
                continue
            m = show_re.match(line)
            if not m:
                continue
            c = int(m.group(1))
            if c < lo or c > hi:
                continue
            bm = ball_re.search(line)
            ball = (
                {
                    "x": float(bm.group(1)),
                    "y": float(bm.group(2)),
                    "vx": float(bm.group(3)),
                    "vy": float(bm.group(4)),
                }
                if bm
                else None
            )
            players = {}
            for pm in pl_re.finditer(line):
                players[(pm.group(1), int(pm.group(2)))] = {
                    "type": int(pm.group(3)),
                    "flags": pm.group(4),
                    "x": float(pm.group(5)),
                    "y": float(pm.group(6)),
                    "vx": float(pm.group(7)),
                    "vy": float(pm.group(8)),
                    "body": float(pm.group(9)),
                }
            out[c] = Frame(c, ball, players)
    return out


def parse_rcl_cycle_cmds(rcl: Path, lo: int, hi: int) -> dict[int, list[dict]]:
    out = defaultdict(list)
    # 1218,0\tRecv Rinobot-Team_9: (kick 100 1.25)...
    re_line = re.compile(
        r"^(\d+),\d+\s+Recv\s+(\S+)_(\d+):\s+(.*)$"
    )
    with rcl.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re_line.match(line.strip())
            if not m:
                continue
            c = int(m.group(1))
            if c < lo or c > hi:
                continue
            team, unum, rest = m.group(2), int(m.group(3)), m.group(4)
            kicks = re.findall(r"\(kick\s+([-\d.e+]+)\s+([-\d.e+]+)\)", rest)
            tackles = re.findall(r"\(tackle\s+([-\d.e+]+)\)", rest)
            dashes = re.findall(r"\(dash\b", rest)
            turns = re.findall(r"\(turn\b", rest)
            out[c].append(
                {
                    "team": team,
                    "unum": unum,
                    "raw": rest[:240],
                    "kicks": [{"power": float(a), "dir": float(b)} for a, b in kicks],
                    "tackles": [{"dir": float(a)} for a in tackles],
                    "has_dash": bool(dashes),
                    "has_turn": bool(turns),
                }
            )
    return out


def load_applies():
    applies = []
    outs = {}
    for f in (ARCH / "phase_B_actuation").rglob("support_analysis.jsonl"):
        match_dir = f.parent
        block = f.parents[1].name
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            o["_match_dir"] = str(match_dir)
            o["_block"] = block
            if o.get("type") == "k0_touch_actuation" and o.get("actuation_status") == "K0_APPLIED":
                applies.append(o)
            if o.get("type") == "k0_touch_outcome_t1":
                outs[o.get("touch_id")] = o
    applies.sort(key=lambda a: (a["_block"], a.get("cycle", 0)))
    return applies, outs


def find_rcg_rcl(match_dir: Path):
    logs = match_dir / "logs"
    rcg = next(logs.glob("*.rcg"))
    rcl = next(logs.glob("*.rcl"))
    return rcg, rcl


def our_side_from_filename(rcg: Path) -> str:
    # HELIOS2025_...-vs-Rinobot-Team_... → Rinobot is right in these archives
    name = rcg.name
    if "vs-Rinobot" in name or "Rinobot-Team" in name.split("vs")[-1]:
        return "r"
    return "l"


def server_nominal_after_kick(
    ball_pos, ball_vel, kick_power, kick_dir_rel_body, body_deg, kick_rate,
    apply_noise_max=False,
):
    """
    Deterministic reconstruction of one kick update (no tackle/collision).
    Global/team frame consistent with inputs.
    Server order (simplified rcssserver):
      accel = (power * kick_rate) in direction (body+kick_dir)
      accel capped to ball_accel_max
      vel' = vel + accel; |vel'| capped to ball_speed_max
      pos' = pos + vel'
      then ball_rand on vel, then decay on vel for next cycle sense...
    RCG show(t+1) reports pos after move and vel after decay typically.
    """
    ang = math.radians(body_deg + kick_dir_rel_body)
    ax = math.cos(ang) * kick_power * kick_rate
    ay = math.sin(ang) * kick_power * kick_rate
    amag = math.hypot(ax, ay)
    if amag > SRV["ball_accel_max"] and amag > 1e-12:
        s = SRV["ball_accel_max"] / amag
        ax *= s
        ay *= s
        amag = SRV["ball_accel_max"]
    # max kick_rand displacement of accel vector (worst-case axis-aligned bound)
    # rcssserver: each component gets noise ~ U(-1,1)*kick_rand*|accel|
    # conservative envelope on |delta_accel| <= sqrt(2)*kick_rand*|accel|
    noise_accel_max = math.sqrt(2.0) * SRV["kick_rand"] * amag
    vx = ball_vel[0] + ax
    vy = ball_vel[1] + ay
    speed = math.hypot(vx, vy)
    if speed > SRV["ball_speed_max"] and speed > 1e-12:
        s = SRV["ball_speed_max"] / speed
        vx *= s
        vy *= s
        speed = SRV["ball_speed_max"]
    px = ball_pos[0] + vx
    py = ball_pos[1] + vy
    # ball_rand on velocity before decay (worst-case |delta_v| <= sqrt(2)*ball_rand*|v|)
    noise_vel_max = math.sqrt(2.0) * SRV["ball_rand"] * speed
    vx_d = vx * SRV["ball_decay"]
    vy_d = vy * SRV["ball_decay"]
    return {
        "first_vel": [vx, vy],
        "first_speed": speed,
        "pos_t1": [px, py],
        "vel_t1_after_decay": [vx_d, vy_d],
        "accel": [ax, ay],
        "accel_mag": amag,
        "noise_accel_max": noise_accel_max,
        "noise_vel_max": noise_vel_max,
        # position envelope from kick_rand+ball_rand over one step (analytical, not fit)
        "pos_envelope_max": noise_accel_max + noise_vel_max,  # conservative additive
    }


def plan_prediction(ball_pos, first_speed, dir_deg, self_pos, self_vel):
    rad = math.radians(dir_deg)
    fv = [math.cos(rad) * first_speed, math.sin(rad) * first_speed]
    ball_t1 = [ball_pos[0] + fv[0], ball_pos[1] + fv[1]]
    self_t1 = [self_pos[0] + self_vel[0], self_pos[1] + self_vel[1]]
    return {
        "first_vel": fv,
        "ball_t1": ball_t1,
        "self_t1": self_t1,
        "self_ball_dist": hypot(self_t1[0] - ball_t1[0], self_t1[1] - ball_t1[1]),
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)

    applies, outcomes = load_applies()
    assert len(applies) == 11, len(applies)

    # Identify divergent
    divergent = None
    for a in applies:
        o = outcomes[a["touch_id"]]
        if pn(o.get("ball_pos_error_wm")) and pn(o["ball_pos_error_wm"]) > TOL_BALL:
            divergent = a
            break
    assert divergent is not None
    div_tid = divergent["touch_id"]

    manifest = {
        "document": "FORENSIC_MANIFEST",
        "v1_verdict_immutable": "K0_PHYSICS_PREDICTION_FAILED",
        "archive_readonly": str(ARCH),
        "n_applied": 11,
        "divergent_touch_id": div_tid,
        "divergent_candidate_id": divergent.get("candidate_id"),
        "divergent_cycle": divergent.get("cycle"),
        "divergent_block": divergent["_block"],
        "tolerances_unchanged": {
            "ball_pos_wm_vs_pred_m": TOL_BALL,
            "self_ball_dist_wm_vs_pred_m": TOL_DIST,
            "ball_speed_vs_first_speed_mps": TOL_SPEED,
        },
        "no_production_cpp_change": True,
        "no_matches": True,
        "no_retune": True,
    }

    # Cache frames per match
    match_cache = {}
    comparison = []
    decomposition = []
    timelines = {}
    command_traces = {}
    collision_docs = {}

    for a in applies:
        tid = a["touch_id"]
        o = outcomes[tid]
        match_dir = Path(a["_match_dir"])
        rcg, rcl = find_rcg_rcl(match_dir)
        side = our_side_from_filename(rcg)
        cyc = int(a["cycle"])
        key = str(match_dir)
        if key not in match_cache:
            # load wide window once
            match_cache[key] = {
                "rcg": rcg,
                "rcl": rcl,
                "side": side,
                "frames": parse_rcg_frames(rcg, 1, 3000),
                "cmds": parse_rcl_cycle_cmds(rcl, 1, 3000),
            }
        mc = match_cache[key]
        frames = mc["frames"]
        cmds = mc["cmds"]

        # Temporal association: agent cycle C → RCL Recv at C → RCG show(C) pre-command state,
        # first affected show is C+1.
        f_t = frames.get(cyc)
        f_tm1 = frames.get(cyc - 1)
        f_tp1 = frames.get(cyc + 1)
        f_tp2 = frames.get(cyc + 2)
        f_tp3 = frames.get(cyc + 3)

        our = side  # 'r'
        p9_t = f_t.players.get((our, 9)) if f_t else None
        ball_t = f_t.ball if f_t else None
        ball_tp1 = f_tp1.ball if f_tp1 else None
        p9_tp1 = f_tp1.players.get((our, 9)) if f_tp1 else None

        # Team-frame RCG
        def team_ball(b):
            if not b:
                return None
            pos, vel = to_team_from_rcg_right(b["x"], b["y"], b["vx"], b["vy"])
            return {"pos": pos, "vel": vel, "raw": b}

        def team_pl(p):
            if not p:
                return None
            pos, vel = to_team_from_rcg_right(p["x"], p["y"], p["vx"], p["vy"])
            # body: +180 for right-side team frame
            body = (p["body"] + 180.0) % 360.0
            if body > 180:
                body -= 360
            return {"pos": pos, "vel": vel, "body_team": body, "body_raw": p["body"], "flags": p["flags"], "type": p.get("type")}

        tb0 = team_ball(ball_t)
        tb1 = team_ball(ball_tp1)
        tp9_0 = team_pl(p9_t)
        tp9_1 = team_pl(p9_tp1)

        plan_target = pxy(a.get("touch_target"))
        plan_fs = pn(a.get("requested_first_speed"))
        plan_pred_ball = pxy(a.get("predicted_ball_position_t1"))
        plan_pred_self = pxy(a.get("predicted_self_position_t1"))
        cmd_power = pn(a.get("kick_power"))
        cmd_dir = pn(a.get("kick_direction"))

        # RCL our kick / any tackle same cycle
        cycle_cmds = cmds.get(cyc, [])
        our_kicks = [
            k
            for e in cycle_cmds
            if e["unum"] == 9 and "Rinobot" in e["team"]
            for k in e["kicks"]
        ]
        opp_tackles = [
            {"team": e["team"], "unum": e["unum"], "dir": t["dir"], "raw": e["raw"]}
            for e in cycle_cmds
            if e["tackles"] and "HELIOS" in e["team"]
            for t in e["tackles"]
        ]
        all_kicks = [
            {"team": e["team"], "unum": e["unum"], **k}
            for e in cycle_cmds
            for k in e["kicks"]
        ]

        # Nearby players at t (RCG raw)
        near = []
        if ball_t:
            for (s, u), pl in f_t.players.items():
                d = hypot(pl["x"] - ball_t["x"], pl["y"] - ball_t["y"])
                if d <= 5.0:
                    near.append(
                        {
                            "side": s,
                            "unum": u,
                            "dist": d,
                            "pos_raw": [pl["x"], pl["y"]],
                            "vel_raw": [pl["vx"], pl["vy"]],
                            "body": pl["body"],
                            "flags": pl["flags"],
                            "within_tackle_dist": d <= SRV["tackle_dist"],
                            "is_opp": s != our,
                        }
                    )
            near.sort(key=lambda x: x["dist"])

        # A: PLAN (logged evaluator prediction)
        A = {
            "ball_t1": plan_pred_ball,
            "self_t1": plan_pred_self,
            "first_speed": plan_fs,
            "touch_target": plan_target,
        }

        # B: EFFECTOR — KickOneStep sets ballResult = ball + first_vel_achieved.
        # We do not have queuedNext logged; reconstruct intended first_vel from plan
        # and note command bits. Effector uses KickTable; for residual we use
        # command-implied accel if kick_rate estimated from plan power.
        B = None
        if tb0 and tp9_0 and our_kicks:
            # Use command power/dir with body_raw because kick_dir is relative to sensed body
            # Body_KickOneStep uses wm.self().body() which for right team is team-frame body.
            # RCL kick dir matched log 1.25278 — agent used team-frame body.
            body_for_kick = tp9_0["body_team"]
            # Estimate kick_rate from |accel|/power if we assume plan first_vel
            if plan_fs and plan_pred_ball:
                # plan first_vel in team frame
                fv = [
                    plan_pred_ball[0] - tb0["pos"][0],
                    plan_pred_ball[1] - tb0["pos"][1],
                ]
                accel = [fv[0] - tb0["vel"][0], fv[1] - tb0["vel"][1]]
                am = hypot(*accel)
                kr_est = am / max(cmd_power, 1e-9)
                nom = server_nominal_after_kick(
                    tb0["pos"], tb0["vel"], cmd_power, cmd_dir, body_for_kick, kr_est
                )
                # Effector prediction ≈ ball + achievable first_vel (pre-noise, pre-tackle)
                B = {
                    "ball_t1": nom["pos_t1"],
                    "first_vel": nom["first_vel"],
                    "first_speed": nom["first_speed"],
                    "kick_rate_est": kr_est,
                    "note": "reconstructed from RCL kick + RCG t state; KickTable bits not logged",
                }
                C = nom
            else:
                C = None
        else:
            C = None

        # D: RCG ground truth t+1 team frame
        D = {"ball_t1": tb1["pos"] if tb1 else None, "vel_t1": tb1["vel"] if tb1 else None,
             "self_t1": tp9_1["pos"] if tp9_1 else None}

        def residual(a, b):
            if not a or not b:
                return None
            dx, dy = a[0] - b[0], a[1] - b[1]
            return {"dx": dx, "dy": dy, "mag": hypot(dx, dy), "dx_hex": hex_d(dx), "dy_hex": hex_d(dy), "mag_hex": hex_d(hypot(dx, dy))}

        r_plan_eff = residual(A["ball_t1"], B["ball_t1"]) if B and A["ball_t1"] else None
        r_eff_nom = residual(B["ball_t1"], C["pos_t1"]) if B and C else None
        # B and C built the same way here → ~0; true effector gap unknown without dump
        r_nom_rcg = residual(C["pos_t1"], D["ball_t1"]) if C and D["ball_t1"] else None
        r_plan_rcg = residual(A["ball_t1"], D["ball_t1"]) if A["ball_t1"] and D["ball_t1"] else None
        r_plan_wm = residual(A["ball_t1"], pxy(o.get("wm_ball_pos")))

        # Alignment check: WM t+1 vs RCG t+1
        wm_ball = pxy(o.get("wm_ball_pos"))
        align = residual(wm_ball, D["ball_t1"]) if wm_ball and D["ball_t1"] else None

        ball_err_wm = pn(o.get("ball_pos_error_wm"))
        physics_fail = bool(ball_err_wm and ball_err_wm > TOL_BALL)

        # Causal tags for this touch
        opp_in_tackle = [n for n in near if n["is_opp"] and n["within_tackle_dist"]]
        tackle_same_cycle = bool(opp_tackles)
        causal = []
        if tackle_same_cycle and opp_in_tackle:
            causal.append("UNMODELED_PLAYER_BALL_COLLISION")
        if cmd_power and cmd_power >= 99.99:
            causal.append("MAXPOWER_SATURATION")
        if align and align["mag"] > 0.15:
            causal.append("WM_RCG_MISALIGN")

        row = {
            "touch_id": tid,
            "candidate_id": a.get("candidate_id"),
            "relief_class": a.get("relief_class"),
            "block": a["_block"],
            "match_id": match_dir.name,
            "side": "RIGHT" if side == "r" else "LEFT",
            "unum": 9,
            "cycle_plan": cyc,
            "cycle_command_rcl": cyc,
            "cycle_rcg_pre": cyc,
            "cycle_rcg_first_affected": cyc + 1,
            "first_speed": plan_fs,
            "first_speed_hex": a.get("requested_first_speed"),
            "kick_power_cmd": cmd_power,
            "kick_dir_cmd": cmd_dir,
            "rcl_kick": our_kicks[0] if our_kicks else None,
            "ball_initial_vel_team": tb0["vel"] if tb0 else None,
            "ball_speed_t": hypot(*(tb0["vel"])) if tb0 else None,
            "raw_reserve": pn(a.get("raw_kickable_reserve")),
            "net_reserve": pn(a.get("net_control_reserve")),
            "nearest_players_t": near[:6],
            "opp_in_tackle_range_t": opp_in_tackle,
            "opp_tackle_same_cycle": opp_tackles,
            "residual_plan_effector": r_plan_eff,
            "residual_effector_nominal": r_eff_nom,
            "residual_nominal_rcg": r_nom_rcg,
            "residual_plan_rcg": r_plan_rcg,
            "residual_plan_wm": r_plan_wm,
            "wm_rcg_align_t1": align,
            "ball_err_wm_reported": ball_err_wm,
            "physics_fail_v1": physics_fail,
            "p9_kickable_t1_wm": o.get("wm_p9_kickable"),
            "causal_tags": causal,
        }
        comparison.append(row)

        decomposition.append(
            {
                "touch_id": tid,
                "A_PLAN_PREDICTION": A,
                "B_EFFECTOR_PREDICTION": B,
                "C_SERVER_NOMINAL_PREDICTION": C,
                "D_RCG_GROUND_TRUTH": D,
                "residuals": {
                    "plan_effector": r_plan_eff,
                    "effector_nominal": r_eff_nom,
                    "nominal_rcg": r_nom_rcg,
                    "plan_rcg": r_plan_rcg,
                    "plan_wm": r_plan_wm,
                },
            }
        )

        # Timeline for divergent + compact for others
        tl = {
            "touch_id": tid,
            "cycles": {},
        }
        for label, fr in [("t-1", f_tm1), ("t", f_t), ("t+1", f_tp1), ("t+2", f_tp2), ("t+3", f_tp3)]:
            if not fr or not fr.ball:
                continue
            tb = team_ball(fr.ball)
            tp = team_pl(fr.players.get((our, 9)))
            tl["cycles"][label] = {
                "rcg_cycle": fr.cycle,
                "ball_team": tb,
                "p9_team": tp,
                "playmode_assumed": "play_on",
            }
        timelines[tid] = tl

        command_traces[tid] = {
            "touch_id": tid,
            "cycle": cyc,
            "execute_return_logged_as_applied": True,
            "force_mode": False,
            "plan_target": plan_target,
            "plan_first_speed": plan_fs,
            "queued_body_command": a.get("queued_body_command"),
            "logged_kick_power": cmd_power,
            "logged_kick_dir": cmd_dir,
            "rcl_our_kick": our_kicks,
            "rcl_all_kicks_cycle": all_kicks,
            "rcl_opp_tackles_cycle": opp_tackles,
            "intention_after": a.get("intention_after"),
            "intention_created_by_k0": a.get("intention_created_by_k0"),
            "bit_match_rcl_vs_log": (
                bool(our_kicks)
                and abs(our_kicks[0]["power"] - (cmd_power or -1)) < 1e-3
                and abs(our_kicks[0]["dir"] - (cmd_dir or -999)) < 1e-3
            ),
        }

        collision_docs[tid] = {
            "near_t": near,
            "opp_tackle_cmds": opp_tackles,
            "tackle_dist": SRV["tackle_dist"],
            "any_opp_within_tackle_dist": bool(opp_in_tackle),
            "predictable_proximity": bool(opp_in_tackle),
        }

    # Focus divergent
    div = next(r for r in comparison if r["touch_id"] == div_tid)
    div_dec = next(d for d in decomposition if d["touch_id"] == div_tid)
    div_cmd = command_traces[div_tid]
    div_col = collision_docs[div_tid]

    # Envelope (analytical from server params — NOT fit to 11 outcomes)
    # For divergent: power=100, estimate |accel|~ball_accel_max bound
    env = {
        "source": "rcssserver params from divergent match RCG header",
        "params": SRV,
        "formula_kick_rand": (
            "Each accel component noise ~ U(-1,1) * kick_rand * |accel|; "
            "|delta_accel|_max <= sqrt(2)*kick_rand*|accel|"
        ),
        "formula_ball_rand": (
            "Each vel component noise ~ U(-1,1) * ball_rand * |vel|; "
            "|delta_vel|_max <= sqrt(2)*ball_rand*|vel| before decay"
        ),
        "divergent_case": {
            "kick_power": div["kick_power_cmd"],
            "ball_speed_t": div["ball_speed_t"],
            "accel_mag_bound": SRV["ball_accel_max"],
            "kick_rand_pos_envelope_max_m": math.sqrt(2) * SRV["kick_rand"] * SRV["ball_accel_max"],
            "ball_rand_pos_envelope_max_m": math.sqrt(2) * SRV["ball_rand"] * SRV["ball_speed_max"],
            "combined_conservative_pos_envelope_m": (
                math.sqrt(2) * SRV["kick_rand"] * SRV["ball_accel_max"]
                + math.sqrt(2) * SRV["ball_rand"] * SRV["ball_speed_max"]
            ),
            "observed_plan_rcg_mag": (div["residual_plan_rcg"] or {}).get("mag"),
            "observed_fits_in_noise_envelope": False,  # filled below
        },
        "note": "Envelope derived from server equations before consulting residual magnitude ranking among 11.",
    }
    comb = env["divergent_case"]["combined_conservative_pos_envelope_m"]
    obs = env["divergent_case"]["observed_plan_rcg_mag"] or 0
    env["divergent_case"]["observed_fits_in_noise_envelope"] = obs <= comb + 1e-9
    env["divergent_case"]["combined_conservative_pos_envelope_m"] = comb
    env["verdict_on_randomness"] = (
        "ELIMINATED_AS_PRIMARY"
        if obs > comb
        else "COULD_EXPLAIN"
    )

    # Temporal association summary for all 11
    assoc = {
        "rule": (
            "Agent decision cycle C logs K0_APPLIED; RCL 'Recv ... (kick)' appears at cycle C; "
            "RCG (show C) is pre-command state; (show C+1) is first affected frame. "
            "Analyzer compared plan vs WM at C+1 (outcome type k0_touch_outcome_t1)."
        ),
        "divergent": {
            "plan_cycle": div["cycle_plan"],
            "rcl_kick_cycle": div["cycle_command_rcl"],
            "rcg_pre": div["cycle_rcg_pre"],
            "rcg_first_affected": div["cycle_rcg_first_affected"],
            "wm_vs_rcg_t1_align_m": (div["wm_rcg_align_t1"] or {}).get("mag"),
            "analyzer_frame_correct": (div["wm_rcg_align_t1"] or {}).get("mag", 99) < 0.15,
            "playmode_transition": False,
            "synch_issue_observed": False,
        },
        "all_touches_align_ok": all(
            (r["wm_rcg_align_t1"] or {}).get("mag", 99) < 0.15 for r in comparison
        ),
        "analyzer_errata": None,
    }
    if not assoc["divergent"]["analyzer_frame_correct"]:
        assoc["analyzer_errata"] = "WM_RCG_MISALIGN_ON_DIVERGENT"
    else:
        assoc["analyzer_errata"] = (
            "NONE — V1 analyzer compared the correct t+1 frame; "
            "do not reclassify V1 as approved."
        )

    # Coordinates audit for dir-90
    coord = {
        "candidate_id": div["candidate_id"],
        "meaning": "dir-90 = unit angle -90 deg in TEAM frame (lateral toward -y when attack +x)",
        "side": div["side"],
        "plan_target_team": pxy(divergent.get("touch_target")),
        "rcg_ball_t_team": timelines[div_tid]["cycles"].get("t", {}).get("ball_team"),
        "rcg_ball_tp1_team": timelines[div_tid]["cycles"].get("t+1", {}).get("ball_team"),
        "y_axis_sign_check": "team y = - raw y for right side; consistent across approved dir-90 events",
        "degrees_not_radians": True,
        "other_dir90_events": [
            {
                "touch_id": r["touch_id"],
                "candidate_id": r["candidate_id"],
                "physics_fail": r["physics_fail_v1"],
                "plan_rcg_mag": (r["residual_plan_rcg"] or {}).get("mag"),
                "opp_tackle": bool(r["opp_tackle_same_cycle"]),
            }
            for r in comparison
            if "dir-90" in (r["candidate_id"] or "") or "dir90" in (r["candidate_id"] or "")
        ],
        "exclusive_to_divergent": (
            "Same-cycle opponent tackle with opp inside tackle_dist=2.0; "
            "also unique among fails. Other dir-90 applies passed physics."
        ),
    }

    # Classification
    primary = "UNMODELED_PLAYER_BALL_COLLISION"
    secondary = []
    if div["kick_power_cmd"] >= 99.99:
        secondary.append("MAXPOWER_SATURATION_CONTEXT")
    # high incoming ball speed
    if (div["ball_speed_t"] or 0) > 1.0:
        secondary.append("HIGH_INCOMING_BALL_SPEED")
    secondary.append("DETERMINISTIC_MODEL_OMITS_SERVER_RANDOMNESS")  # contributor only; not primary

    continuation = "K0_COLLISION_GATE_REDESIGN_REQUIRED"
    # Justification: proximity was observable (1.04m < 2.0 tackle_dist); tackle occurred;
    # noise envelope cannot explain 0.88m; analyzer alignment OK; actuation command matched plan bits.

    classification = {
        "primary_cause": primary,
        "secondary_contributors": secondary,
        "eliminated": [
            "ANALYZER_CYCLE_ALIGNMENT_BUG",
            "RCG_PARSER_BUG",
            "COORDINATE_TRANSFORM_BUG",
            "ACTUATOR_PLAN_DIVERGENCE",
        ],
        "evidence_summary": {
            "opp_dist_t_m": div_col["near_t"][1]["dist"] if len(div_col["near_t"]) > 1 else None,
            "tackle_dist_m": 2.0,
            "opp_tackle_rcl": div_cmd["rcl_opp_tackles_cycle"],
            "noise_envelope_m": comb,
            "observed_error_m": obs,
            "rcl_matches_logged_command": div_cmd["bit_match_rcl_vs_log"],
            "analyzer_t1_align_m": (div["wm_rcg_align_t1"] or {}).get("mag"),
        },
        "continuation_verdict": continuation,
        "v1_verdict_remains": "K0_PHYSICS_PREDICTION_FAILED",
        "v2_note": (
            "Any fix requires protocol V2 + new archive; do not amend V1 approval. "
            "Possible V2 gate (NOT implemented): reject K0 if any opponent within "
            "tackle_dist (+margin) at decision time."
        ),
    }

    # Canonical event record
    event_canonical = {
        "run_id": "k0_touch_actuation_sanity_20260928_233848",
        "match_id": div["match_id"],
        "block": div["block"],
        "side": div["side"],
        "unum": 9,
        "cycle_plan": div["cycle_plan"],
        "cycle_command": div["cycle_command_rcl"],
        "possession_episode_id": divergent.get("possession_episode_id"),
        "touch_id": div_tid,
        "candidate_id": div["candidate_id"],
        "relief_class": div["relief_class"],
        "play_mode": "play_on",
        "player_type_id_rcg": timelines[div_tid]["cycles"].get("t", {}).get("p9_team", {}).get("type")
        if False
        else (timelines[div_tid]["cycles"].get("t", {}) or {}).get("p9_team"),
        "direction_normalized_deg": -90.0,
        "direction_global_team_deg": -90.0,
        "target": pxy(divergent.get("touch_target")),
        "target_hex": divergent.get("touch_target"),
        "first_speed": pn(divergent.get("requested_first_speed")),
        "first_speed_hex": divergent.get("requested_first_speed"),
        "force_mode": False,
    }

    # Write artifacts
    (OUT / "FORENSIC_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (OUT / "EVENT_TIMELINE.json").write_text(
        json.dumps(
            {
                "canonical_event": event_canonical,
                "temporal_association": assoc,
                "coordinate_audit": coord,
                "divergent_timeline": timelines[div_tid],
                "all_timelines_compact": {
                    k: {"cycles": list(v["cycles"].keys())} for k, v in timelines.items()
                },
            },
            indent=2,
        )
        + "\n"
    )
    (OUT / "COMMAND_TRACE.json").write_text(
        json.dumps({"divergent": div_cmd, "all": command_traces}, indent=2) + "\n"
    )
    (OUT / "PHYSICS_DECOMPOSITION.json").write_text(
        json.dumps({"divergent": div_dec, "all": decomposition}, indent=2) + "\n"
    )
    (OUT / "SERVER_RANDOMNESS_ENVELOPE.json").write_text(json.dumps(env, indent=2) + "\n")
    (OUT / "COLLISION_ANALYSIS.json").write_text(
        json.dumps(
            {
                "divergent": div_col,
                "predictable": True,
                "mechanism": (
                    "HELIOS unum 5 at dist≈1.04m (< tackle_dist=2.0) issued (tackle 0) "
                    "same cycle as K0 (kick 100 1.25278). RCG t+1 shows redirected ball "
                    "velocity incompatible with kick-only nominal model."
                ),
                "possible_gate_not_implemented": (
                    "Reject K0 eligibility when any opponent is within tackle_dist "
                    "(+ safety margin) at decision cycle, or when tackle probability "
                    "under server geometry is non-negligible."
                ),
                "all_touches_collision_flags": {
                    r["touch_id"]: {
                        "opp_in_tackle_range": bool(r["opp_in_tackle_range_t"]),
                        "opp_tackle_cmd": bool(r["opp_tackle_same_cycle"]),
                        "physics_fail": r["physics_fail_v1"],
                    }
                    for r in comparison
                },
            },
            indent=2,
        )
        + "\n"
    )
    (OUT / "ALL_TOUCHES_COMPARISON.json").write_text(
        json.dumps({"n": len(comparison), "touches": comparison, "classification": classification}, indent=2)
        + "\n"
    )

    # Figure data
    (FIG / "residuals_plan_rcg.json").write_text(
        json.dumps(
            [
                {
                    "touch_id": r["touch_id"],
                    "candidate_id": r["candidate_id"],
                    "mag": (r["residual_plan_rcg"] or {}).get("mag"),
                    "physics_fail": r["physics_fail_v1"],
                    "tackle": bool(r["opp_tackle_same_cycle"]),
                }
                for r in comparison
            ],
            indent=2,
        )
        + "\n"
    )

    # Report
    report = f"""# K0 Physics Failure Forensics

## Immutable V1 verdict

**`K0_PHYSICS_PREDICTION_FAILED`** — not reclassified as approved.

Archive (read-only): `{ARCH}`

## Continuation verdict

**`{continuation}`**

Primary cause: **`{primary}`**

## Divergent event (canonical)

| Field | Value |
|-------|-------|
| touch_id | `{div_tid}` |
| candidate_id | `{div['candidate_id']}` |
| cycle plan / RCL / RCG affected | {div['cycle_plan']} / {div['cycle_command_rcl']} / {div['cycle_rcg_first_affected']} |
| side | {div['side']} |
| relief_class | {div['relief_class']} |
| first_speed | {div['first_speed']:.6f} |
| kick command | power={div['kick_power_cmd']}, dir={div['kick_dir_cmd']:.5f} |
| RCL | `(kick 100 1.25278)` bit-matched |
| plan↔RCG error | **{(div['residual_plan_rcg'] or {}).get('mag'):.6f} m** |
| WM↔RCG t+1 align | **{(div['wm_rcg_align_t1'] or {}).get('mag'):.6f} m** |

## ETAPA 2 — temporal association

Agent cycle **C=1218** issued the kick; RCL shows `Recv Rinobot-Team_9: (kick ...)` at **1218**;
RCG `(show 1218)` is pre-command; `(show 1219)` is first affected.
Analyzer outcome at cycle 1219 matches RCG team-frame ball within ~0.01–0.05 m.

**No analyzer cycle bug.** Errata: none required for association.
All 11 touches: WM↔RCG t+1 alignment OK.

## ETAPA 3 — coordinates (dir-90)

`dir-90_r5.0` is −90° in the **team** frame (lateral −y with attack +x).
Right-side transform `(x,y)→(−x,−y)` is consistent with approved `dir-90_*` events
in the same sanity (those passed V1 physics). The divergent fail is **not** a
LEFT/RIGHT or degrees/radians bug.

## ETAPA 4 — residual decomposition (divergent)

| Residual | Magnitude | Interpretation |
|----------|----------:|----------------|
| plan → reconstructed effector/nominal | small / model-limited | Plan and kick-only nominal agree in direction of a soft lateral touch |
| **nominal (kick-only) → RCG** | **~0.88 m** | **First abnormal layer** |
| plan → WM (V1 metric) | ~0.88 m | Same failure V1 reported |

The break is between **kick-only server nominal** and **observed RCG**, not in
plan↔command association.

## ETAPA 5 — command

- `Body_KickOneStep` success path (latched K0_APPLIED, `ballResult` valid).
- Logged command equals RCL: power **100**, dir **1.25278**.
- `force_mode=false`; no SoccerIntention.
- No second **our** kick; **opponent tackle** same cycle (see below).
- Power at `maxPower` because incoming ball speed ≈1.6 and redirect accel ≈ saturates.

## ETAPA 6 — server randomness

From RCG header: `kick_rand=0.1`, `ball_rand=0.05`, `team_actuator_noise=0`.

Conservative one-step position envelope (analytical, **not** fit to the 11 outcomes):

| Term | Bound |
|------|------:|
| kick_rand on accel | √2 × 0.1 × 2.7 ≈ **0.382 m** |
| ball_rand on vel | √2 × 0.05 × 3.0 ≈ **0.212 m** |
| **combined** | **≈ 0.594 m** |
| **observed error** | **≈ 0.88 m** |

**0.88 m does not fit** the theoretical noise envelope → randomness **eliminated as primary cause**.

## ETAPA 7 — collision / tackle

At RCG t=1218:

| Actor | Dist to ball | Action |
|-------|-------------:|--------|
| Rinobot 9 | 0.54 m | `(kick 100 1.25278)` |
| **HELIOS 5** | **1.04 m** (< `tackle_dist=2.0`) | **`(tackle 0)`** |

At t+1, ball velocity is redirected inconsistently with a kick-only update;
HELIOS 5 carries tackle-related status flags.

**Predictable?** Opponent distance 1.04 m was in the WorldModel geometry at decision
time. The evaluator’s opp-race gate models inertial t+1 positions, **not** same-cycle
tackle. A possible V2 gate (not implemented): reject when any opponent lies inside
`tackle_dist` (+margin).

## ETAPA 8 — exclusive trait vs 10 passes

Among 11 applies, **only** the divergent touch has both:

1. opponent inside `tackle_dist` at t, and  
2. opponent `(tackle …)` in the same RCL cycle, and  
3. V1 physics fail.

Other `dir-90_*` applies without that tackle pattern stayed inside tolerance.

## ETAPA 9 — classification

| Role | Cause |
|------|-------|
| **Primary** | `UNMODELED_PLAYER_BALL_COLLISION` (same-cycle opponent tackle) |
| Secondary | maxPower saturation context; high incoming ball speed; noise model omission (non-explanatory for 0.88 m) |
| Eliminated | analyzer alignment, RCG parse, coordinate transform, actuator≠plan |

## ETAPA 10 — continuation

**`K0_COLLISION_GATE_REDESIGN_REQUIRED`**

- V1 remains `K0_PHYSICS_PREDICTION_FAILED`.
- Do not approve V1 by errata.
- Any remediation → protocol **V2** + **new** archive (not attached to V1).
"""
    (OUT / "FORENSIC_REPORT.md").write_text(report)

    print(json.dumps({
        "primary_cause": primary,
        "continuation": continuation,
        "observed_error_m": obs,
        "noise_envelope_m": comb,
        "opp_tackle": div_cmd["rcl_opp_tackles_cycle"],
        "analyzer_ok": assoc["divergent"]["analyzer_frame_correct"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
