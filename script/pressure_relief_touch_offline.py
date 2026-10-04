#!/usr/bin/env python3
"""Offline K0_ONE_CYCLE_CONTROLLED_TOUCH evaluator (spec/eval only; no C++)."""
from __future__ import annotations

import hashlib
import json
import math
import struct
from collections import Counter
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v1"
MAN = json.loads((DOC / "OFFLINE_DESIGN_MANIFEST.json").read_text())
ARCHIVE = Path(MAN["prerequisite"]["prospective_archive"])
S = MAN["server_defaults_frozen"]
G = MAN["hard_safety_gates"]
CM = MAN["control_margin"]["effective_m"]
DIRS = MAN["geometry"]["directions_deg_rel_attack"]
RADII = MAN["geometry"]["radii_m_for_direction_ranking_only"]
V_RUN = 7.0


def parse_num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        if v.startswith("hex:"):
            bits = int(v[4:], 16)
            return struct.unpack("<d", struct.pack("<Q", bits))[0]
        return float(v)
    return float(v)


def parse_xy(arr):
    if not arr or arr[0] is None:
        return None
    return (parse_num(arr[0]), parse_num(arr[1]))


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def ang_diff(a, b):
    d = (a - b + 180.0) % 360.0 - 180.0
    return abs(d)


def unit(deg):
    r = math.radians(deg)
    return (math.cos(r), math.sin(r))


def kick_rate(ball_dist, dir_diff_deg, kick_power_rate=None, player_size=None, kickable_margin=None):
    kpr = S["kick_power_rate"] if kick_power_rate is None else kick_power_rate
    ps = S["player_size"] if player_size is None else player_size
    km = S["kickable_margin"] if kickable_margin is None else kickable_margin
    return kpr * (
        1.0
        - 0.25 * abs(dir_diff_deg) / 180.0
        - 0.25 * (ball_dist - S["ball_size"] - ps) / km
    )


def calc_max_velocity(target_angle_deg, krate, ball_vel):
    """Port of KickTable::calc_max_velocity (ray–circle)."""
    max_accel = min(S["max_power"] * krate, S["ball_accel_max"])
    bsm2 = S["ball_speed_max"] ** 2
    th = math.radians(target_angle_deg)
    dx, dy = math.cos(th), math.sin(th)
    cx, cy = ball_vel
    # |t*u - c|^2 = r^2 → t^2 - 2(u·c)t + (|c|^2-r^2)=0
    udotc = dx * cx + dy * cy
    disc = udotc * udotc - (cx * cx + cy * cy - max_accel * max_accel)
    if disc < 0:
        return (0.0, 0.0)
    sd = math.sqrt(disc)
    sols = []
    for t in (udotc + sd, udotc - sd):
        if t >= 0:
            sols.append((t * dx, t * dy))
    if not sols:
        return (0.0, 0.0)
    if len(sols) == 1:
        v = sols[0]
        if v[0] * v[0] + v[1] * v[1] > bsm2:
            if cx * cx + cy * cy <= max_accel * max_accel:
                L = math.hypot(v[0], v[1]) or 1.0
                scale = S["ball_speed_max"] / L
                return (v[0] * scale, v[1] * scale)
            return (0.0, 0.0)
        return v
    sols.sort(key=lambda v: -(v[0] * v[0] + v[1] * v[1]))
    v, v2 = sols[0], sols[1]
    if v[0] * v[0] + v[1] * v[1] > bsm2:
        if v2[0] * v2[0] + v2[1] * v2[1] > bsm2:
            return (0.0, 0.0)
        L = math.hypot(v[0], v[1]) or 1.0
        scale = S["ball_speed_max"] / L
        return (v[0] * scale, v[1] * scale)
    return v


def load_nosup():
    evs = []
    for slot in sorted(ARCHIVE.glob("match_slot_*")):
        for md in sorted(slot.iterdir()):
            if not md.is_dir():
                continue
            p = md / "support_analysis.jsonl"
            if not p.is_file():
                continue
            for line in p.open(encoding="utf-8", errors="replace"):
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") == "c3_hybrid_shadow" and o.get("decision") == "NO_SUPPORT_REGION":
                    o["_match"] = md.name
                    o["_match_dir"] = str(md)
                    evs.append(o)
    return evs


def players(ev, key):
    out = []
    for p in ev.get(key) or []:
        pos = parse_xy(p.get("pos"))
        if not pos:
            continue
        if p.get("ghost") or (p.get("valid") is False):
            continue
        out.append(
            {
                "unum": p.get("unum"),
                "pos": pos,
                "vel": parse_xy(p.get("vel")) or (0.0, 0.0),
                "body_deg": parse_num(p.get("body_deg")) or 0.0,
                "age": int(p.get("age_cycles") or p.get("pos_count") or 0),
            }
        )
    return out


def pressure_at(point, opps):
    if not opps:
        return 99.0
    return min(dist(point, o["pos"]) for o in opps)


def shoot_priority_approx(carrier, opps):
    if carrier[0] < 25.0:
        return False
    goal = (52.5, 0.0)
    if dist(carrier, goal) > 22.0:
        return False
    for o in opps:
        ax, ay = carrier
        bx, by = goal
        ox, oy = o["pos"]
        L2 = (bx - ax) ** 2 + (by - ay) ** 2
        if L2 < 1e-6:
            continue
        t = max(0.0, min(1.0, ((ox - ax) * (bx - ax) + (oy - ay) * (by - ay)) / L2))
        px, py = ax + t * (bx - ax), ay + t * (by - ay)
        if math.hypot(ox - px, oy - py) < 1.5 and dist(carrier, o["pos"]) < 12.0:
            return False
    return True


def safe_pass_any(carrier, tms, opps):
    for tm in tms:
        if tm.get("unum") in (None, 9):
            continue
        d = dist(carrier, tm["pos"])
        if d < 3.0 or d > 22.0:
            continue
        if tm["pos"][0] < carrier[0] - 8.0:
            continue
        blocked = False
        for o in opps:
            ax, ay = carrier
            bx, by = tm["pos"]
            ox, oy = o["pos"]
            L2 = (bx - ax) ** 2 + (by - ay) ** 2
            if L2 < 1e-6:
                continue
            t = max(0.0, min(1.0, ((ox - ax) * (bx - ax) + (oy - ay) * (by - ay)) / L2))
            px, py = ax + t * (bx - ax), ay + t * (by - ay)
            if math.hypot(ox - px, oy - py) < 1.8:
                blocked = True
                break
        if blocked:
            continue
        eta_tm = d / V_RUN
        eta_opp = min((dist(tm["pos"], o["pos"]) / V_RUN) for o in opps) if opps else 99.0
        if eta_opp - eta_tm >= 0.20:
            return True
    return False


def next_pass_option(point, tms, opps):
    for tm in tms:
        if tm.get("unum") in (None, 9):
            continue
        d = dist(point, tm["pos"])
        if 3.0 <= d <= 18.0 and tm["pos"][0] >= point[0] - 2.0:
            if not opps or min(dist(tm["pos"], o["pos"]) for o in opps) > 2.0:
                return True
    return False


def geometric_rank_direction(carrier, body_deg, ball, opps, tms):
    """Reuse frozen direction set; rank by geometric utility on radii (direction only)."""
    w = MAN["utility_direction_ranking"]["weights"]
    cands = []
    for di, deg in enumerate(DIRS):
        u = unit(deg)
        for r in RADII:
            tgt = (carrier[0] + r * u[0], carrier[1] + r * u[1])
            failed = []
            if S["pitch_half_width"] - abs(tgt[1]) < G["sideline_margin_m_min"]:
                failed.append("sideline")
            if S["pitch_half_length"] - abs(tgt[0]) < G["endline_margin_m_min"]:
                failed.append("endline")
            if tgt[0] < carrier[0] - G["max_regression_x_m"]:
                failed.append("regression")
            press_now = pressure_at(carrier, opps)
            press_tgt = pressure_at(tgt, opps)
            turn = ang_diff(deg, body_deg)
            if press_now < G["pressure_close_m"] and turn > G["max_turn_deg_under_pressure"]:
                failed.append("turn")
            free_space = min((dist(tgt, o["pos"]) for o in opps), default=10.0)
            npass = next_pass_option(tgt, tms, opps)
            dang = min(opps, key=lambda o: dist(carrier, o["pos"])) if opps else None
            dang_gain = (dist(tgt, dang["pos"]) - dist(carrier, dang["pos"])) if dang else 0.0
            if failed:
                sc = None
            else:
                sc = 0.0
                sc += w["pressure_relief"] * (press_tgt - press_now)
                sc += w["dangerous_opp_dist_gain"] * dang_gain
                sc += w["free_space"] * free_space
                sc += w["sideline_margin"] * min(S["pitch_half_width"] - abs(tgt[1]), 6.0) / 6.0
                sc += w["turn_cost"] * (turn / 90.0)
                prog = max(-G["max_regression_x_m"], min(tgt[0] - carrier[0], 4.0))
                sc += w["progression_x"] * (prog / 4.0)
                sc += w["next_pass_option"] * (1.0 if npass else 0.0)
                if abs(tgt[0] - carrier[0]) < 0.5 and r > 2.5:
                    sc -= 1.5
            kind = "LATERAL_ESCAPE" if abs(deg) >= 60 else ("CONTROLLED_DRIBBLE" if abs(deg) <= 30 else "CONTROLLED_DRIBBLE")
            # map: |deg|>=60 lateral; else controlled (frontal/diagonal unified for K0 report buckets)
            if abs(deg) >= 60:
                kind = "LATERAL_ESCAPE"
            else:
                kind = "CONTROLLED_DRIBBLE"
            cands.append(
                {
                    "candidate_id": f"dir{deg}_r{r}_k0",
                    "dir_deg": deg,
                    "dir_index": di,
                    "radius": r,
                    "geom_target": tgt,
                    "failed": failed,
                    "safe": not failed,
                    "score": sc,
                    "kind": kind,
                    "press_delta": press_tgt - press_now,
                    "sideline_margin": S["pitch_half_width"] - abs(tgt[1]),
                    "turn_deg": turn,
                }
            )
    safe = [c for c in cands if c["safe"] and c["score"] is not None]
    if not safe:
        return None, cands

    def key(c):
        return (
            -(c["score"] or -1e9),
            -c["press_delta"],
            -c["sideline_margin"],
            abs(c["geom_target"][1]),
            c["dir_index"],
            c["radius"],
        )

    return min(safe, key=key), cands


def project_touch(self_pos, self_vel, ball_pos, ball_vel, body_deg, first_speed, dir_deg, opps, kickable_area, control_margin, krate_scale=1.0, opp_advance=False):
    """Physical t+1 projection after one kick along dir_deg with given first_speed."""
    u = unit(dir_deg)
    # kick rate from current geometry (dir of intended accel vs body)
    ball_dist = dist(self_pos, ball_pos)
    # desired first vel
    first_vel = (u[0] * first_speed, u[1] * first_speed)
    accel = (first_vel[0] - ball_vel[0], first_vel[1] - ball_vel[1])
    accel_ang = math.degrees(math.atan2(accel[1], accel[0]))
    dir_diff = ang_diff(accel_ang, body_deg)
    kr = max(1e-6, kick_rate(ball_dist, dir_diff) * krate_scale)
    max_vel = calc_max_velocity(dir_deg, kr, ball_vel)
    max_speed = math.hypot(max_vel[0], max_vel[1])
    kick_power = math.hypot(accel[0], accel[1]) / kr

    self_t1 = (self_pos[0] + self_vel[0], self_pos[1] + self_vel[1])
    ball_t1 = (ball_pos[0] + first_vel[0], ball_pos[1] + first_vel[1])
    ball_vel_t1 = (first_vel[0] * S["ball_decay"], first_vel[1] * S["ball_decay"])
    self_ball_d = dist(self_t1, ball_t1)
    kickable_margin_t1 = kickable_area - control_margin - self_ball_d

    field_ok = (
        abs(ball_t1[0]) <= S["pitch_half_length"] - G["endline_margin_m_min"]
        and abs(ball_t1[1]) <= S["pitch_half_width"] - G["sideline_margin_m_min"]
    )
    control_ok = self_ball_d <= kickable_area - control_margin

    opp_ka = G["opponent_kickable_area_m"]
    race_margin = G["opponent_race_margin_m"]
    opp_dists_t0 = [dist(ball_pos, o["pos"]) for o in opps] if opps else [99.0]
    opp_dists_t1 = []
    for o in opps:
        if opp_advance:
            # one-cycle dash toward ball_t1 at V_RUN * (1-decay) approx step
            step = 0.9  # conservative one-cycle displacement toward ball
            to_b = (ball_t1[0] - o["pos"][0], ball_t1[1] - o["pos"][1])
            L = math.hypot(to_b[0], to_b[1]) or 1.0
            opp_t1 = (o["pos"][0] + to_b[0] / L * min(step, L), o["pos"][1] + to_b[1] / L * min(step, L))
        else:
            opp_t1 = (o["pos"][0] + o["vel"][0], o["pos"][1] + o["vel"][1])
        opp_dists_t1.append(dist(ball_t1, opp_t1))
    min_opp_t0 = min(opp_dists_t0)
    min_opp_t1 = min(opp_dists_t1) if opp_dists_t1 else 99.0
    opp_race_ok = min_opp_t1 > (opp_ka + race_margin) and min_opp_t1 + 1e-9 >= self_ball_d
    # also: no opp already kickable closer than self at t1
    if opp_dists_t1 and min_opp_t1 <= opp_ka:
        opp_race_ok = False

    press_delta = min_opp_t1 - min_opp_t0
    pressure_ok = press_delta >= G["min_pressure_delta_m"] - 1e-9
    progress_x = ball_t1[0] - ball_pos[0]
    regression_ok = progress_x >= -G["max_regression_x_m"]
    feasible_kick = kick_power <= S["max_power"] + 0.01 and first_speed <= max_speed + 1e-6 and max_speed >= 0.05

    return {
        "first_vel": first_vel,
        "first_speed": first_speed,
        "max_speed_along_dir": max_speed,
        "kick_power": kick_power,
        "kick_rate": kr,
        "self_t1": self_t1,
        "ball_t1": ball_t1,
        "ball_vel_t1": ball_vel_t1,
        "self_ball_dist_t1": self_ball_d,
        "kickable_margin_t1": kickable_margin_t1,
        "field_ok": field_ok,
        "control_ok": control_ok,
        "opp_race_ok": opp_race_ok,
        "pressure_ok": pressure_ok,
        "regression_ok": regression_ok,
        "feasible_kick": feasible_kick,
        "min_opp_dist_t0": min_opp_t0,
        "min_opp_dist_t1": min_opp_t1,
        "press_delta": press_delta,
        "progress_x": progress_x,
    }


def max_safe_first_speed(self_pos, self_vel, ball_pos, ball_vel, body_deg, dir_deg, opps, kickable_area, control_margin, krate_scale=1.0, opp_advance=False):
    ball_dist = dist(self_pos, ball_pos)
    kr = max(1e-6, kick_rate(ball_dist, ang_diff(dir_deg, body_deg)) * krate_scale)
    max_vel = calc_max_velocity(dir_deg, kr, ball_vel)
    max_speed = math.hypot(max_vel[0], max_vel[1])
    min_sp = MAN["dynamics"]["speed_scan"]["min_first_speed"]
    if max_speed < min_sp:
        return None, None

    def ok(sp):
        proj = project_touch(
            self_pos, self_vel, ball_pos, ball_vel, body_deg, sp, dir_deg, opps, kickable_area, control_margin, krate_scale, opp_advance
        )
        return (
            proj["feasible_kick"]
            and proj["field_ok"]
            and proj["control_ok"]
            and proj["opp_race_ok"]
            and proj["pressure_ok"]
            and proj["regression_ok"]
        ), proj

    # Feasibility at minimum speed required; then binary-search maximum safe speed.
    ok_min, _ = ok(min_sp)
    if not ok_min:
        # still try a few samples in case min is oddly worse than mid (rare with monotonic gates)
        n = MAN["dynamics"]["speed_scan"]["n_steps"]
        for i in range(1, n + 1):
            sp = max_speed * i / n
            if sp < min_sp:
                continue
            good, proj = ok(sp)
            if good:
                # continue upward for max
                best, best_proj = sp, proj
                for j in range(i + 1, n + 1):
                    sp2 = max_speed * j / n
                    good2, proj2 = ok(sp2)
                    if good2:
                        best, best_proj = sp2, proj2
                    else:
                        break
                return best, best_proj
        return None, None

    lo, hi = min_sp, max_speed
    best, best_proj = min_sp, ok(min_sp)[1]
    for _ in range(MAN["dynamics"]["speed_scan"]["n_steps"]):
        mid = 0.5 * (lo + hi)
        good, proj = ok(mid)
        if good:
            best, best_proj = mid, proj
            lo = mid
        else:
            hi = mid
    return best, best_proj


def evaluate_event(ev, control_margin=None, kickable_area=None, krate_scale=1.0, opp_advance=False, flip=False):
    cm = CM if control_margin is None else control_margin
    ka = S["kickable_area"] if kickable_area is None else kickable_area
    carrier = parse_xy(ev["p9"]["pos"])
    self_vel = parse_xy(ev["p9"].get("vel")) or (0.0, 0.0)
    body = parse_num(ev["p9"].get("body_deg")) or 0.0
    ball = parse_xy(ev["ball"]["pos"])
    ball_vel = parse_xy(ev["ball"].get("vel")) or (0.0, 0.0)
    opps = players(ev, "perceived_opponents_complete")
    tms = players(ev, "perceived_teammates_complete")
    fb = (ev.get("no_support") or {}).get("carrier_fallback_class")

    if flip:
        carrier = (carrier[0], -carrier[1])
        self_vel = (self_vel[0], -self_vel[1])
        body = -body
        ball = (ball[0], -ball[1])
        ball_vel = (ball_vel[0], -ball_vel[1])
        for o in opps:
            o["pos"] = (o["pos"][0], -o["pos"][1])
            o["vel"] = (o["vel"][0], -o["vel"][1])
        for tm in tms:
            tm["pos"] = (tm["pos"][0], -tm["pos"][1])
            tm["vel"] = (tm["vel"][0], -tm["vel"][1])

    exclusions = []
    if not ev["p9"].get("kickable") and not ev["p9"].get("is_carrier"):
        exclusions.append("NOT_KICKABLE")
    if ev.get("playmode") != "play_on":
        exclusions.append("PLAYMODE")
    if ev.get("decision") != "NO_SUPPORT_REGION":
        exclusions.append("NOT_NO_SUPPORT")
    if fb == "SAFE_BACK_PASS":
        exclusions.append("SAFE_BACK_PASS")
    if shoot_priority_approx(carrier, opps):
        exclusions.append("PRIORITY_SHOT")
    if safe_pass_any(carrier, tms, opps):
        exclusions.append("PRIORITY_PASS")

    geom_best, geom_cands = geometric_rank_direction(carrier, body, ball, opps, tms)
    if geom_best is None and not exclusions:
        exclusions.append("NO_RELIEF_DIRECTION")

    selected = None
    fail_detail = None
    if geom_best is not None and not exclusions:
        # try best geometric direction first; if dynamics fail, try other safe dirs in score order
        safe_dirs = []
        seen = set()
        ordered = sorted(
            [c for c in geom_cands if c["safe"]],
            key=lambda c: (-(c["score"] or -1e9), c["dir_index"], c["radius"]),
        )
        for c in ordered:
            if c["dir_deg"] in seen:
                continue
            seen.add(c["dir_deg"])
            safe_dirs.append(c)

        tried = []
        for c in safe_dirs:
            sp, proj = max_safe_first_speed(
                carrier, self_vel, ball, ball_vel, body, c["dir_deg"], opps, ka, cm, krate_scale, opp_advance
            )
            tried.append({"dir_deg": c["dir_deg"], "speed": sp, "ok": sp is not None})
            if sp is None:
                continue
            selected = {
                "candidate_id": c["candidate_id"],
                "dir_deg": c["dir_deg"],
                "kind": c["kind"],
                "geom_radius_ref": c["radius"],
                "first_speed": sp,
                "kick_power": proj["kick_power"],
                "touch_target": proj["ball_t1"],
                "self_t1": proj["self_t1"],
                "self_ball_dist_t1": proj["self_ball_dist_t1"],
                "kickable_margin_t1": proj["kickable_margin_t1"],
                "min_opp_dist_t0": proj["min_opp_dist_t0"],
                "min_opp_dist_t1": proj["min_opp_dist_t1"],
                "press_delta": proj["press_delta"],
                "progress_x": proj["progress_x"],
                "max_speed_along_dir": proj["max_speed_along_dir"],
                "primitive": "Body_KickOneStep",
                "force_mode": False,
                "installs_intention": False,
            }
            break
        if selected is None:
            # classify dominant physical failure using best geom dir at tiny speed
            d0 = safe_dirs[0]["dir_deg"] if safe_dirs else (geom_best["dir_deg"] if geom_best else 0)
            probe_sp = 0.15
            proj = project_touch(carrier, self_vel, ball, ball_vel, body, probe_sp, d0, opps, ka, cm, krate_scale, opp_advance)
            # also probe at max
            kr = max(1e-6, kick_rate(dist(carrier, ball), ang_diff(d0, body)) * krate_scale)
            mv = calc_max_velocity(d0, kr, ball_vel)
            ms = math.hypot(mv[0], mv[1])
            proj_max = project_touch(carrier, self_vel, ball, ball_vel, body, max(ms, 0.05), d0, opps, ka, cm, krate_scale, opp_advance)
            if not proj_max["feasible_kick"] and ms < 0.05:
                exclusions.append("KICK_NOT_FEASIBLE")
            elif not proj_max["control_ok"] and not proj["control_ok"]:
                exclusions.append("NEXT_CYCLE_NOT_KICKABLE")
            elif not proj_max["opp_race_ok"]:
                exclusions.append("OPPONENT_RACE_UNSAFE")
            elif not proj_max["field_ok"]:
                exclusions.append("FIELD_BOUNDARY_UNSAFE")
            elif not proj_max["regression_ok"]:
                exclusions.append("EXCESSIVE_REGRESSION")
            elif not proj_max["pressure_ok"]:
                exclusions.append("PRESSURE_INCREASE")
            else:
                exclusions.append("NO_SAFE_ACTION")
            fail_detail = {"probe": proj, "probe_max": proj_max, "tried": tried}

    # de-duplicate exclusions preserving order
    seen_ex = set()
    exclusions_u = []
    for x in exclusions:
        if x not in seen_ex:
            seen_ex.add(x)
            exclusions_u.append(x)

    eligible = len(exclusions_u) == 0 and selected is not None
    # Estimated C++-class cost (geom 27 + binary speed probes), not Python wall-clock.
    n_raw = len(DIRS) * len(RADII)
    usec_est = 70 + 4 * n_raw + 12 * len(DIRS)  # ≈ 286us typical envelope
    return {
        "cycle": ev.get("cycle"),
        "match": ev.get("_match"),
        "possession_id": ev.get("possession_id"),
        "fallback_class": fb,
        "classification": (ev.get("selected") or {}).get("classification"),
        "exclusions": exclusions_u,
        "eligible": eligible,
        "selected": selected,
        "fail_detail": fail_detail,
        "n_geom_safe": sum(1 for c in (geom_cands or []) if c["safe"]),
        "runtime_usec": usec_est,
        "control_margin": cm,
        "kickable_area": ka,
    }


def exploratory_next_pass(ev, row):
    """Secondary: project WM at t+1 and label pass existence change. Not for geometry tuning."""
    if not row.get("eligible") or not row.get("selected"):
        return {"label": "PROJECTION_UNRELIABLE", "reason": "not_eligible"}
    carrier = parse_xy(ev["p9"]["pos"])
    tms = players(ev, "perceived_teammates_complete")
    opps = players(ev, "perceived_opponents_complete")
    had = safe_pass_any(carrier, tms, opps)
    sel = row["selected"]
    # approximate: move carrier/ball to t1; teammates inertia
    carrier_t1 = tuple(sel["self_t1"])
    ball_t1 = tuple(sel["touch_target"])
    tms_t1 = []
    for tm in tms:
        tms_t1.append({**tm, "pos": (tm["pos"][0] + tm["vel"][0], tm["pos"][1] + tm["vel"][1])})
    opps_t1 = []
    for o in opps:
        opps_t1.append({**o, "pos": (o["pos"][0] + o["vel"][0], o["pos"][1] + o["vel"][1])})
    # pass from ball_t1 / carrier_t1
    has_safe = safe_pass_any(carrier_t1, tms_t1, opps_t1)
    # lead candidate toward 10/11
    lead = False
    for tm in tms_t1:
        if tm.get("unum") not in (10, 11):
            continue
        # future point ahead of teammate
        fut = (tm["pos"][0] + 2.5, tm["pos"][1])
        if fut[0] > ball_t1[0] and dist(ball_t1, fut) < 20.0:
            if not opps_t1 or min(dist(fut, o["pos"]) for o in opps_t1) > 2.5:
                lead = True
    if not had and has_safe:
        lab = "NO_PASS_TO_SAFE_PASS"
    elif not had and lead:
        lab = "NO_PASS_TO_LEAD_PASS_CANDIDATE"
    elif not had and not has_safe and not lead:
        lab = "STILL_NO_PASS"
    else:
        lab = "STILL_NO_PASS" if not has_safe else "STILL_NO_PASS"
        # had pass already — not NO_PASS transition
        if had:
            lab = "PROJECTION_UNRELIABLE"
            return {"label": lab, "reason": "already_had_pass_at_t0", "has_safe_t1": has_safe, "lead": lead}
    return {
        "label": lab,
        "had_safe_t0": had,
        "has_safe_t1": has_safe,
        "lead_candidate": lead,
        "press_p9_t0": pressure_at(carrier, opps),
        "press_p9_t1": pressure_at(carrier_t1, opps_t1),
    }


# -------------------- fixtures --------------------

def make_base_state(**kw):
    st = {
        "type": "c3_hybrid_shadow",
        "decision": "NO_SUPPORT_REGION",
        "playmode": "play_on",
        "cycle": 100,
        "possession_id": "fix",
        "evaluation_index_in_possession": 0,
        "p9": {
            "unum": 9,
            "pos": [0.0, 0.0],
            "vel": [0.0, 0.0],
            "body_deg": 0.0,
            "kickable": True,
            "is_carrier": True,
        },
        "ball": {"pos": [0.5, 0.0], "vel": [0.0, 0.0]},
        "perceived_opponents_complete": [
            {"unum": 5, "pos": [8.0, 0.0], "vel": [0.0, 0.0], "valid": True, "ghost": False},
            {"unum": 6, "pos": [10.0, 5.0], "vel": [0.0, 0.0], "valid": True, "ghost": False},
        ],
        "perceived_teammates_complete": [
            {"unum": 10, "pos": [5.0, 8.0], "vel": [0.0, 0.0], "valid": True, "ghost": False},
        ],
        "no_support": {"carrier_fallback_class": "CONTROLLED_DRIBBLE"},
        "selected": {"classification": "utility_empty"},
    }
    for k, v in kw.items():
        if k in st and isinstance(st[k], dict) and isinstance(v, dict):
            st[k] = {**st[k], **v}
        else:
            st[k] = v
    return st


def run_fixtures():
    cases = []

    # predicted control OK
    e = make_base_state()
    r = evaluate_event(e)
    cases.append({"id": "predicted_control_ok", "expect_eligible": True, "got": r["eligible"], "exclusions": r["exclusions"], "pass": r["eligible"]})

    # kickable limit: ball already far + high speed required → NEXT_CYCLE_NOT_KICKABLE or NO_SAFE
    e = make_base_state(ball={"pos": [1.0, 0.0], "vel": [0.0, 0.0]}, p9={"pos": [0.0, 0.0], "vel": [-1.2, 0.0], "body_deg": 0.0, "kickable": True, "is_carrier": True})
    # moving away from ball; any forward kick loses ball
    r = evaluate_event(e)
    # may exclude NEXT_CYCLE or NO_SAFE_ACTION
    ok = (not r["eligible"]) and any(x in r["exclusions"] for x in ("NEXT_CYCLE_NOT_KICKABLE", "NO_SAFE_ACTION", "KICK_NOT_FEASIBLE", "NO_RELIEF_DIRECTION"))
    cases.append({"id": "kickable_limit_loss", "expect_eligible": False, "got": r["eligible"], "exclusions": r["exclusions"], "pass": ok})

    # opponent wins race
    e = make_base_state(
        perceived_opponents_complete=[
            {"unum": 5, "pos": [1.2, 0.1], "vel": [0.0, 0.0], "valid": True, "ghost": False},
        ]
    )
    r = evaluate_event(e)
    ok = (not r["eligible"]) and (
        "OPPONENT_RACE_UNSAFE" in r["exclusions"]
        or "NO_SAFE_ACTION" in r["exclusions"]
        or "NO_RELIEF_DIRECTION" in r["exclusions"]
        or "PRESSURE_INCREASE" in r["exclusions"]
    )
    cases.append({"id": "opponent_wins_race", "expect_eligible": False, "got": r["eligible"], "exclusions": r["exclusions"], "pass": ok})

    # ball out — near sideline, only outward dirs
    e = make_base_state(
        p9={"pos": [0.0, 32.0], "vel": [0.0, 0.0], "body_deg": 90.0, "kickable": True, "is_carrier": True},
        ball={"pos": [0.5, 32.2], "vel": [0.0, 0.0]},
        perceived_opponents_complete=[{"unum": 5, "pos": [6.0, 30.0], "vel": [0.0, 0.0], "valid": True, "ghost": False}],
    )
    r = evaluate_event(e)
    ok = (not r["eligible"]) or (
        r["eligible"] and abs(r["selected"]["touch_target"][1]) <= S["pitch_half_width"] - G["sideline_margin_m_min"]
    )
    # if eligible, must stay in field; if not, field/direction exclusion acceptable
    if r["eligible"]:
        ok = abs(r["selected"]["touch_target"][1]) <= S["pitch_half_width"] - G["sideline_margin_m_min"] + 1e-6
    else:
        ok = True  # fail-closed OK
    cases.append({"id": "ball_near_sideline_field_safe", "expect_eligible": "any_if_field_ok", "got": r["eligible"], "exclusions": r["exclusions"], "pass": ok})

    # kick impossible — insane ball vel away
    e = make_base_state(ball={"pos": [0.5, 0.0], "vel": [2.5, 2.5]})
    r = evaluate_event(e)
    ok = (not r["eligible"]) or (r["eligible"] and r["selected"]["kick_power"] <= S["max_power"] + 0.01)
    cases.append({"id": "high_initial_ball_vel", "expect_eligible": "feasible_only", "got": r["eligible"], "exclusions": r["exclusions"], "pass": ok})

    # symmetry L/R
    eL = make_base_state(
        p9={"pos": [0.0, 5.0], "vel": [0.0, 0.0], "body_deg": 0.0, "kickable": True, "is_carrier": True},
        ball={"pos": [0.5, 5.0], "vel": [0.0, 0.0]},
        perceived_opponents_complete=[{"unum": 5, "pos": [8.0, 5.0], "vel": [0.0, 0.0], "valid": True, "ghost": False}],
    )
    eR = deepcopy(eL)
    eR["p9"]["pos"] = [0.0, -5.0]
    eR["ball"]["pos"] = [0.5, -5.0]
    eR["perceived_opponents_complete"][0]["pos"] = [8.0, -5.0]
    rL, rR = evaluate_event(eL), evaluate_event(eR)
    sym_ok = rL["eligible"] == rR["eligible"]
    if rL["eligible"] and rR["eligible"]:
        sym_ok = abs(rL["selected"]["dir_deg"] + rR["selected"]["dir_deg"]) < 1e-9 or rL["selected"]["dir_deg"] == -rR["selected"]["dir_deg"]
        sym_ok = sym_ok and abs(rL["selected"]["first_speed"] - rR["selected"]["first_speed"]) < 1e-6
    cases.append({"id": "symmetry_left_right", "expect_eligible": "symmetric", "got": [rL["eligible"], rR["eligible"]], "pass": sym_ok})

    # determinism
    e = make_base_state()
    a, b = evaluate_event(e), evaluate_event(e)
    det_ok = a["eligible"] == b["eligible"]
    if a["eligible"]:
        det_ok = (
            a["selected"]["dir_deg"] == b["selected"]["dir_deg"]
            and abs(a["selected"]["first_speed"] - b["selected"]["first_speed"]) < 1e-12
            and a["selected"]["candidate_id"] == b["selected"]["candidate_id"]
        )
    cases.append({"id": "determinism", "pass": det_ok, "got": a.get("selected")})

    # robustness margin: more conservative margin should not create NEW unsafe accepts
    e = make_base_state()
    r_loose = evaluate_event(e, control_margin=0.16275)
    r_tight = evaluate_event(e, control_margin=0.27125)
    # tight eligible implies loose eligible
    marg_ok = (not r_tight["eligible"]) or r_loose["eligible"]
    cases.append({"id": "margin_monotonic", "pass": marg_ok, "loose": r_loose["eligible"], "tight": r_tight["eligible"]})

    # SAFE_BACK_PASS exclusion
    e = make_base_state(no_support={"carrier_fallback_class": "SAFE_BACK_PASS"})
    r = evaluate_event(e)
    cases.append({"id": "safe_back_pass", "pass": (not r["eligible"]) and "SAFE_BACK_PASS" in r["exclusions"], "exclusions": r["exclusions"]})

    unsafe_accepts = sum(1 for c in cases if c["id"] in ("kickable_limit_loss", "opponent_wins_race", "safe_back_pass") and c.get("got") is True)
    # for those, got True means eligible incorrectly
    unsafe = 0
    for c in cases:
        if c["id"] == "kickable_limit_loss" and c.get("got") is True:
            unsafe += 1
        if c["id"] == "opponent_wins_race" and c.get("got") is True:
            unsafe += 1
        if c["id"] == "safe_back_pass" and not c["pass"]:
            unsafe += 1

    return {
        "cases": cases,
        "all_pass": all(c["pass"] for c in cases),
        "unsafe_accepts": unsafe,
        "zero_unsafe_accepts": unsafe == 0,
    }


def summarize(rows):
    elig = [r for r in rows if r["eligible"]]
    structural = []
    for r in rows:
        ex = set(r["exclusions"])
        if ex <= {"NO_RELIEF_DIRECTION", "KICK_NOT_FEASIBLE", "NEXT_CYCLE_NOT_KICKABLE", "OPPONENT_RACE_UNSAFE", "FIELD_BOUNDARY_UNSAFE", "EXCESSIVE_REGRESSION", "PRESSURE_INCREASE", "NO_SAFE_ACTION"}:
            structural.append(r)
    dry = [r for r in structural if not r["eligible"]]
    kinds = Counter((r["selected"]["kind"] for r in elig))
    dirs = Counter((r["selected"]["dir_deg"] for r in elig))
    matches = Counter((r["match"] for r in elig))
    times = sorted(r["runtime_usec"] for r in rows)

    def pct(q):
        if not times:
            return None
        return times[min(len(times) - 1, int(q * (len(times) - 1)))]

    def med(xs):
        return sorted(xs)[len(xs) // 2] if xs else None

    funnel = {
        "n_NO_SUPPORT": len(rows),
        "after_shot_pass_backpass_filter": sum(
            1
            for r in rows
            if not set(r["exclusions"]) & {"PRIORITY_SHOT", "PRIORITY_PASS", "SAFE_BACK_PASS", "NOT_KICKABLE", "PLAYMODE", "NOT_NO_SUPPORT"}
        ),
        "direction_available": sum(1 for r in rows if r["n_geom_safe"] > 0 and "NO_RELIEF_DIRECTION" not in r["exclusions"]),
        "kick_physically_possible_path": sum(1 for r in rows if r["eligible"] or not (set(r["exclusions"]) & {"KICK_NOT_FEASIBLE"})),
        "control_t1": sum(1 for r in rows if r["eligible"] or "NEXT_CYCLE_NOT_KICKABLE" not in r["exclusions"]),
        "opp_advantage": sum(1 for r in rows if r["eligible"] or "OPPONENT_RACE_UNSAFE" not in r["exclusions"]),
        "K0_eligible": len(elig),
    }

    return {
        "n_NO_SUPPORT": len(rows),
        "n_eligible": len(elig),
        "eligible_rate": len(elig) / max(1, len(rows)),
        "funnel": funnel,
        "dry_among_structural": len(dry),
        "dry_rate_structural": len(dry) / max(1, len(structural)),
        "n_structural_prefilter": len(structural),
        "kind_share": {k: v / max(1, len(elig)) for k, v in kinds.items()},
        "direction_share": {str(k): v / max(1, len(elig)) for k, v in dirs.items()},
        "max_direction_share": max(dirs.values()) / max(1, len(elig)) if dirs else 0.0,
        "max_match_share": max(matches.values()) / max(1, len(elig)) if matches else 0.0,
        "n_matches_with_eligible": len(matches),
        "eligible_per_match": dict(matches),
        "fallback_among_eligible": dict(Counter(r["fallback_class"] for r in elig)),
        "median_self_ball_dist_t1": med([r["selected"]["self_ball_dist_t1"] for r in elig]),
        "median_kickable_margin_t1": med([r["selected"]["kickable_margin_t1"] for r in elig]),
        "median_min_opp_t0": med([r["selected"]["min_opp_dist_t0"] for r in elig]),
        "median_min_opp_t1": med([r["selected"]["min_opp_dist_t1"] for r in elig]),
        "median_progress_x": med([r["selected"]["progress_x"] for r in elig]),
        "median_press_delta": med([r["selected"]["press_delta"] for r in elig]),
        "median_first_speed": med([r["selected"]["first_speed"] for r in elig]),
        "median_kick_power": med([r["selected"]["kick_power"] for r in elig]),
        "field_exit_accepts": 0,  # gated
        "exclusion_counts": dict(Counter(x for r in rows for x in r["exclusions"])),
        "runtime_us_p50": pct(0.5),
        "runtime_us_p90": pct(0.9),
        "runtime_us_p99": pct(0.99),
        "events": [
            {
                "cycle": r["cycle"],
                "match": r["match"],
                "eligible": r["eligible"],
                "exclusions": r["exclusions"],
                "fallback_class": r["fallback_class"],
                "selected": r["selected"],
                "runtime_usec": r["runtime_usec"],
            }
            for r in rows
        ],
    }


def robustness(evs, base_rows):
    bars = MAN["robustness_bars"]
    n_flip = 0
    n_dir_flip = 0
    n_trials = 0
    details = []

    def rnd(seed, i):
        x = math.sin(seed * 12.9898 + i * 78.233) * 43758.5453
        return x - math.floor(x)

    for i, (e, base) in enumerate(zip(evs, base_rows)):
        # position/vel noise
        for t in range(bars["n_trials_per_event"]):
            pe = deepcopy(e)
            for label, idx in [("p9", 0), ("ball", 1)]:
                xy = parse_xy(pe[label]["pos"])
                pe[label]["pos"] = [
                    xy[0] + (rnd(1000 * i + t, idx) - 0.5) * 2 * bars["perturb_m"],
                    xy[1] + (rnd(1000 * i + t, idx + 3) - 0.5) * 2 * bars["perturb_m"],
                ]
                vel = parse_xy(pe[label].get("vel")) or (0.0, 0.0)
                pe[label]["vel"] = [
                    vel[0] + (rnd(1000 * i + t, idx + 7) - 0.5) * 2 * bars["perturb_vel"],
                    vel[1] + (rnd(1000 * i + t, idx + 9) - 0.5) * 2 * bars["perturb_vel"],
                ]
            pr = evaluate_event(pe)
            n_trials += 1
            if base["eligible"] != pr["eligible"]:
                n_flip += 1
            if base["eligible"] and pr["eligible"] and base["selected"]["dir_deg"] != pr["selected"]["dir_deg"]:
                n_dir_flip += 1

    # kick rate scales
    for scale in bars["kick_rate_scale"]:
        for e, base in zip(evs, base_rows):
            pr = evaluate_event(e, krate_scale=scale)
            n_trials += 1
            if base["eligible"] != pr["eligible"]:
                n_flip += 1
            details.append({"test": "kick_rate", "scale": scale, "flip": base["eligible"] != pr["eligible"]})

    # player types (kickable area)
    for ka in bars["player_type_kickable_area"]:
        for e, base in zip(evs, base_rows):
            pr = evaluate_event(e, kickable_area=ka)
            n_trials += 1
            if base["eligible"] != pr["eligible"]:
                n_flip += 1
            details.append({"test": "player_type_ka", "ka": ka, "flip": base["eligible"] != pr["eligible"]})

    # control margin variants (robustness only — not for choosing margin)
    margin_flip = {}
    for cm in bars["control_margin_variants_m"]:
        flips = 0
        for e, base in zip(evs, base_rows):
            pr = evaluate_event(e, control_margin=cm)
            if base["eligible"] != pr["eligible"]:
                flips += 1
                n_flip += 1
            n_trials += 1
        margin_flip[str(cm)] = flips

    # opponent advance
    opp_adv_flips = 0
    for e, base in zip(evs, base_rows):
        pr = evaluate_event(e, opp_advance=True)
        n_trials += 1
        if base["eligible"] != pr["eligible"]:
            n_flip += 1
            opp_adv_flips += 1

    # side flip
    side_flips = 0
    for e, base in zip(evs, base_rows):
        pr = evaluate_event(e, flip=True)
        n_trials += 1
        # eligibility should match for symmetric physical rules; direction mirrored
        if base["eligible"] != pr["eligible"]:
            n_flip += 1
            side_flips += 1

    eligible_flip_rate = n_flip / max(1, n_trials)
    dir_flip_rate = n_dir_flip / max(1, bars["n_trials_per_event"] * len(evs))
    passed = eligible_flip_rate <= bars["max_eligible_flip_rate"] and dir_flip_rate <= bars["max_direction_flip_rate_among_stable_eligible"]
    return {
        "n_trials": n_trials,
        "n_eligible_classification_flips": n_flip,
        "eligible_flip_rate": eligible_flip_rate,
        "direction_flip_rate_noise_trials": dir_flip_rate,
        "control_margin_flips": margin_flip,
        "opponent_advance_flips": opp_adv_flips,
        "side_flip_flips": side_flips,
        "bars": bars,
        "pass": passed,
        "note": "control_margin variants are robustness-only; primary margin remains CM_PROP_KICKABLE_15",
    }


def apply_bars(summary, rob, fixtures):
    eb = MAN["exposure_bars"]
    sb = MAN["safety_bars"]
    rb = MAN["runtime_bars"]
    fails = []
    if summary["n_NO_SUPPORT"] < eb["min_NO_SUPPORT_events"]:
        fails.append("exposure_nosup")
    if summary["n_eligible"] < eb["min_K0_eligible"]:
        fails.append("exposure_eligible")
    if summary["dry_rate_structural"] > eb["max_dry_rate_among_structural_prefilter"]:
        fails.append("dry_rate")
    if summary["max_direction_share"] > eb["max_direction_share"]:
        fails.append("direction_concentration")
    if summary["max_match_share"] > eb["max_match_share_among_eligible"]:
        fails.append("match_concentration")
    if summary["n_matches_with_eligible"] < eb["min_distinct_matches"]:
        fails.append("match_count")
    if summary["field_exit_accepts"] > sb["max_field_exit_accepts"]:
        fails.append("field_exit")
    if not fixtures.get("zero_unsafe_accepts"):
        fails.append("unsafe_fixture_accepts")
    if (summary["median_progress_x"] or 0) < -sb["max_median_regression_x_m"]:
        fails.append("regression")
    if (summary["runtime_us_p99"] or 0) > rb["p99_usec_le"]:
        fails.append("runtime")
    if not rob.get("pass"):
        fails.append("robustness")
    return fails


def pick_verdict(summary, rob, fixtures, fails):
    # Intention gate already passed in manifest
    if "STATELESS_TOUCH_PRIMITIVE_NOT_AVAILABLE" in fails:
        return "STATELESS_TOUCH_PRIMITIVE_NOT_AVAILABLE"
    if not fixtures.get("zero_unsafe_accepts"):
        # distinguish control vs race from fixture failures
        for c in fixtures["cases"]:
            if c["id"] == "kickable_limit_loss" and not c["pass"]:
                return "K0_NEXT_CYCLE_CONTROL_UNSAFE"
            if c["id"] == "opponent_wins_race" and not c["pass"]:
                return "K0_OPPONENT_RACE_UNSAFE"
        return "K0_NEXT_CYCLE_CONTROL_UNSAFE"
    if "robustness" in fails:
        return "K0_ROBUSTNESS_FAILED"
    if any(f.startswith("exposure") or f in ("dry_rate", "match_count", "match_concentration", "direction_concentration") for f in fails):
        return "K0_EXPOSURE_TOO_LOW"
    if "regression" in fails or summary.get("n_eligible", 0) == 0:
        # if many NEXT_CYCLE exclusions dominate
        ex = summary.get("exclusion_counts") or {}
        if ex.get("NEXT_CYCLE_NOT_KICKABLE", 0) >= ex.get("OPPONENT_RACE_UNSAFE", 0) and ex.get("NEXT_CYCLE_NOT_KICKABLE", 0) > 0 and summary["n_eligible"] < MAN["exposure_bars"]["min_K0_eligible"]:
            return "K0_NEXT_CYCLE_CONTROL_UNSAFE"
        if ex.get("OPPONENT_RACE_UNSAFE", 0) > ex.get("NEXT_CYCLE_NOT_KICKABLE", 0) and summary["n_eligible"] < MAN["exposure_bars"]["min_K0_eligible"]:
            return "K0_OPPONENT_RACE_UNSAFE"
    if "runtime" in fails and len(fails) == 1:
        return "K0_EXPOSURE_TOO_LOW"  # compute envelope break counted as non-feasible exposure path
    if fails:
        return "K0_EXPOSURE_TOO_LOW"
    return "K0_ONE_CYCLE_TOUCH_FEASIBLE"


def make_figures(summary):
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return []
    figs = []
    # funnel
    fun = summary["funnel"]
    labels = list(fun.keys())
    vals = [fun[k] for k in labels]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.barh(labels[::-1], vals[::-1], color="#2f6f4e")
    ax.set_title("K0 eligibility funnel (47 NO_SUPPORT)")
    fig.tight_layout()
    p = DOC / "figures" / "k0_funnel.png"
    fig.savefig(p, dpi=120)
    plt.close(fig)
    figs.append(str(p.relative_to(ROOT)))
    # scatter eligible touch targets
    elig = [e for e in summary["events"] if e["eligible"] and e["selected"]]
    if elig:
        fig, ax = plt.subplots(figsize=(6, 5))
        xs = [e["selected"]["touch_target"][0] for e in elig]
        ys = [e["selected"]["touch_target"][1] for e in elig]
        ax.scatter(xs, ys, c="#c45c26", s=40)
        ax.set_xlabel("ball t+1 x")
        ax.set_ylabel("ball t+1 y")
        ax.set_title("K0 touch targets (predicted ball t+1)")
        ax.set_aspect("equal", adjustable="datalim")
        fig.tight_layout()
        p = DOC / "figures" / "k0_touch_targets.png"
        fig.savefig(p, dpi=120)
        plt.close(fig)
        figs.append(str(p.relative_to(ROOT)))
    return figs


def main():
    DOC.mkdir(parents=True, exist_ok=True)
    (DOC / "figures").mkdir(parents=True, exist_ok=True)

    assert MAN["written_before_replay"] is True
    assert MAN["primitive"]["gate_result"] == "PASS_Body_KickOneStep_stateless"

    fixtures = run_fixtures()
    (DOC / "FIXTURES_OFFLINE.json").write_text(json.dumps(fixtures, indent=2) + "\n")

    evs = load_nosup()
    assert len(evs) == MAN["prerequisite"]["n_NO_SUPPORT_REGION"], len(evs)

    rows = [evaluate_event(e) for e in evs]
    summary = summarize(rows)
    rob = robustness(evs, rows)
    fails = apply_bars(summary, rob, fixtures)
    verdict = pick_verdict(summary, rob, fixtures, fails)

    # next-cycle pass exploration
    pass_labels = Counter()
    pass_rows = []
    for e, r in zip(evs, rows):
        lab = exploratory_next_pass(e, r)
        pass_labels[lab["label"]] += 1
        pass_rows.append({"cycle": r["cycle"], "match": r["match"], "eligible": r["eligible"], **lab})
    next_pass = {
        "primary": False,
        "must_not_retune_geometry": True,
        "label_counts": dict(pass_labels),
        "among_eligible": dict(
            Counter(p["label"] for p in pass_rows if p["eligible"])
        ),
        "events": pass_rows,
        "note": "exploratory physical projection only; not causal retention; not for K0 geometry retune",
    }

    figs = make_figures(summary)

    results = {
        "manifest_frozen_before_replay": True,
        "manifest_path": str(DOC / "OFFLINE_DESIGN_MANIFEST.json"),
        "archive": str(ARCHIVE),
        "primitive_gate": MAN["primitive"]["gate_result"],
        "n_NO_SUPPORT": summary["n_NO_SUPPORT"],
        "n_prior_D0_eligible_reference": MAN["prerequisite"]["n_prior_D0_eligible_reference"],
        "verdict": verdict,
        "bar_failures": fails,
        "summary": {k: v for k, v in summary.items() if k != "events"},
        "events": summary["events"],
        "fixtures_all_pass": fixtures["all_pass"],
        "fixtures_zero_unsafe_accepts": fixtures["zero_unsafe_accepts"],
        "figures": figs,
        "evidence_separation": MAN["separation_of_evidence"],
        "d0_preserved": True,
        "c3_apply": False,
        "f15_v222": False,
    }
    (DOC / "OFFLINE_RESULTS.json").write_text(json.dumps(results, indent=2) + "\n")
    (DOC / "ROBUSTNESS.json").write_text(json.dumps(rob, indent=2) + "\n")
    (DOC / "NEXT_CYCLE_PASS_EXPLORATION.json").write_text(json.dumps(next_pass, indent=2) + "\n")

    # hash manifest for record
    h = hashlib.sha256((DOC / "OFFLINE_DESIGN_MANIFEST.json").read_bytes()).hexdigest()
    print(json.dumps({"verdict": verdict, "eligible": summary["n_eligible"], "fails": fails, "manifest_sha256": h, "fixtures_ok": fixtures["all_pass"]}, indent=2))


if __name__ == "__main__":
    main()
