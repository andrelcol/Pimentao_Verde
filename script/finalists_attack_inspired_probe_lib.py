#!/usr/bin/env python3
"""Pure offline helpers for FinalistsAttackInspiredProbe (no runtime side effects)."""
from __future__ import annotations

import json
import math
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/finalists_attack_inspired_probe_v1"
EVT = "finalists_attack_inspired_probe_v1"

PASS_SPEED_THRESHOLD = 1.5
NEAR_PASS_DIST_THR = 4.0
FAR_PASS_DIST_THR = 35.0
VALID_TEAMMATE_ACCURACY = 8
OPPONENT_DIST_THR = 5.0
OUR_PENALTY_LINE_X = -36.0  # approx ServerParam ourPenaltyAreaLineX for standard field
PENALTY_HALF_WIDTH = 20.0


def corridor(abs_y: float) -> str:
    if abs_y <= 8.5:
        return "CENTER"
    if abs_y <= 20.0:
        return "HALF_SPACE"
    return "WING"


def direction(dx: float) -> str:
    if dx >= 0.5:
        return "FORWARD"
    if dx <= -0.5:
        return "BACKWARD"
    return "LATERAL"


def median(xs: List[float]) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    n = len(s)
    if n % 2:
        return s[n // 2]
    return 0.5 * (s[n // 2 - 1] + s[n // 2])


def stdev_pop(xs: List[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


def classify_defense_from_opponents(
    ball_xy: Tuple[float, float],
    opponents: List[Dict[str, Any]],
    offside_line_x: float,
) -> Dict[str, Any]:
    """opponents already in attack frame (+x = our attack). No goalies."""
    out: Dict[str, Any] = {
        "shape_class": "UNCLASSIFIED",
        "features_valid": False,
        "confidence_margin": 0.0,
        "n_valid_field_opponents": 0,
        "n_ghost": 0,
        "ball_x": ball_xy[0],
        "ball_dist_to_opp_goal": math.hypot(52.5 - ball_xy[0], -ball_xy[1]),
        "offside_line_x": offside_line_x,
    }
    valid = [o for o in opponents if o.get("x") is not None and o.get("y") is not None]
    out["n_valid_field_opponents"] = len(valid)
    out["n_ghost"] = sum(1 for o in valid if o.get("ghost"))
    if len(valid) < 6 or out["n_ghost"] >= len(valid) // 2:
        return out

    ordered = sorted(valid, key=lambda o: -float(o["x"]))
    back4 = ordered[:4]
    mid4 = ordered[4:8]
    back4_x = [float(o["x"]) for o in back4]
    back4_y = [float(o["y"]) for o in back4]
    out["back4_median_x"] = median(back4_x)
    out["opponent_defensive_line_x"] = out["back4_median_x"]
    out["back4_x_dispersion"] = stdev_pop(back4_x)
    out["longitudinal_compaction"] = out["back4_x_dispersion"]
    out["back4_lateral_width"] = max(back4_y) - min(back4_y)
    out["lateral_compaction"] = 34.0 - min(34.0, out["back4_lateral_width"])
    out["back_to_mid_line_gap"] = (
        out["back4_median_x"] - median([float(o["x"]) for o in mid4]) if mid4 else 0.0
    )
    bx = ball_xy[0]
    out["n_opponents_behind_ball"] = sum(1 for o in valid if float(o["x"]) < bx)
    out["n_opponents_between_ball_and_goal"] = sum(
        1 for o in valid if bx <= float(o["x"]) <= 52.5
    )
    out["central_density"] = sum(
        1 for o in valid if 0 <= float(o["x"]) <= 52.5 and abs(float(o["y"])) <= 8.5
    )
    out["half_space_density"] = sum(
        1
        for o in valid
        if 0 <= float(o["x"]) <= 52.5 and 8.5 < abs(float(o["y"])) <= 20.0
    )
    out["features_valid"] = True
    m = out["back4_median_x"]
    disp = out["back4_x_dispersion"]
    if m <= 9.0 and disp <= 2.0 and out["n_opponents_between_ball_and_goal"] >= 4:
        out["shape_class"] = "HIGH_COMPACT_LINE"
    elif m > 28.0:
        out["shape_class"] = "DEEP_BLOCK"
    elif 18.0 < m <= 28.0 and disp <= 3.0:
        out["shape_class"] = "LOW_WALL"
    elif 9.0 < m <= 18.0:
        out["shape_class"] = "MID_BLOCK"
    else:
        out["shape_class"] = "UNCLASSIFIED"
    out["confidence_margin"] = min(abs(m - c) for c in (9.0, 18.0, 28.0))
    return out


def offline_pass_hard_gates(
    ball_xy: Tuple[float, float],
    receiver_xy: Tuple[float, float],
    target_xy: Tuple[float, float],
    first_speed: float,
    offside_line_x: float,
    opponents: List[Dict[str, Any]],
    receiver_age: int = 0,
    receiver_ghost: bool = False,
    receiver_unum: int = 2,
    carrier_unum: int = 1,
) -> Dict[str, Any]:
    """Mirror SimplePassChecker hard gates (production constants). Pure offline."""
    reasons: List[str] = []
    if carrier_unum == receiver_unum:
        reasons.append("self_pass")
    if first_speed < PASS_SPEED_THRESHOLD:
        reasons.append("speed_lt_threshold")
    if receiver_ghost or receiver_age > VALID_TEAMMATE_ACCURACY:
        reasons.append("receiver_accuracy")
    dist = math.hypot(target_xy[0] - ball_xy[0], target_xy[1] - ball_xy[1])
    if dist <= NEAR_PASS_DIST_THR:
        reasons.append("too_near")
    if dist >= FAR_PASS_DIST_THR:
        reasons.append("too_far")
    if receiver_xy[0] >= offside_line_x:
        reasons.append("offside")
    if (
        target_xy[0] <= OUR_PENALTY_LINE_X + 3.0
        and abs(target_xy[1]) <= PENALTY_HALF_WIDTH + 3.0
    ):
        reasons.append("our_penalty")
    if abs(target_xy[0]) > 52.5 or abs(target_xy[1]) > 34.0:
        reasons.append("out_of_field")
    thr2 = OPPONENT_DIST_THR ** 2
    for o in opponents:
        if o.get("x") is None or o.get("y") is None:
            continue
        dx = float(o["x"]) - target_xy[0]
        dy = float(o["y"]) - target_xy[1]
        if dx * dx + dy * dy < thr2:
            reasons.append("opponent_near_receive")
            break
    ok = len(reasons) == 0
    return {
        "accepted": ok,
        "rejection_reasons": reasons,
        "pass_distance": dist,
        "corridor": corridor(abs(target_xy[1])),
        "direction": direction(target_xy[0] - ball_xy[0]),
    }


def parity_check_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    """Compare offline gates vs logged accepted for chain pass candidates."""
    defense = ev.get("defense") or {}
    ball = ev.get("ball_pos_attack") or {}
    if ball.get("x") is None:
        return {"n": 0, "agree": 0, "disagree": 0}
    ball_xy = (float(ball["x"]), float(ball["y"]))
    offside = float(defense.get("offside_line_x") or 52.5)
    # Reconstruct coarse opponents from densities is insufficient; use teammate-relative
    # only when event embeds opponent list — otherwise skip.
    opps = []
    # Optional: events may not embed full opp coords; parity uses target/receiver only
    # plus logged offside; opponent_near uses empty list → NOT full parity.
    tms = {(t["unum"]): t for t in (ev.get("attack") or {}).get("teammates") or []}
    agree = disagree = n = 0
    details = []
    for c in ev.get("chain_candidates") or []:
        if int(c.get("category", -1)) != 2:  # Pass
            continue
        tgt = c.get("target_attack") or {}
        if tgt.get("x") is None:
            continue
        recv_u = int(c.get("receiver") or -1)
        tm = tms.get(recv_u) or {}
        rpos = c.get("receiver_pos_attack") or {"x": tm.get("x"), "y": tm.get("y")}
        if rpos.get("x") is None:
            continue
        n += 1
        offline = offline_pass_hard_gates(
            ball_xy,
            (float(rpos["x"]), float(rpos["y"])),
            (float(tgt["x"]), float(tgt["y"])),
            float(c.get("first_speed") or 0.0),
            offside,
            opps,
            receiver_age=int(tm.get("age") or 0),
            receiver_ghost=bool(tm.get("ghost")),
            receiver_unum=recv_u,
            carrier_unum=int(ev.get("carrier") or 0),
        )
        logged_acc = bool(c.get("accepted"))
        # Without opponent coords, ignore opponent_near mismatches: treat offline
        # without that reason vs logged.
        offline_acc = offline["accepted"]
        # If only disagreement would be opponent pressure not in offline, count soft.
        match = offline_acc == logged_acc
        if match:
            agree += 1
        else:
            disagree += 1
        details.append(
            {
                "rank": c.get("rank"),
                "receiver": recv_u,
                "logged_accepted": logged_acc,
                "offline_accepted": offline_acc,
                "offline_reasons": offline["rejection_reasons"],
            }
        )
    rate = (agree / n) if n else 0.0
    return {
        "n": n,
        "agree": agree,
        "disagree": disagree,
        "agree_rate": rate,
        "parity_ok": n >= 10 and rate >= 0.70,
        "details_head": details[:20],
        "note": "Opponent-near gate not fully parity-checked without logged opp coords; "
        "geometric gates (near/far/offside/speed/accuracy) are checked.",
    }


BOTTLENECK_PRIORITY = [
    "CENTRAL_ROUTE_SELECTED",
    "CHAIN_SELECTION_GAP",
    "CANDIDATE_GENERATION_GAP",
    "SUPPORT_GEOMETRY_GAP",
    "NO_FORWARD_ROUTE_BUT_VALID_RECYCLE",
    "NOT_OBSERVABLE",
]


def classify_bottleneck(
    ev: Dict[str, Any],
    parity_ok: bool,
    offline_central_feasible: Optional[bool],
) -> str:
    cands = ev.get("chain_candidates") or []
    selected = (ev.get("selected_route_type") or "").upper()
    sel_corr = ev.get("selected_corridor")
    sel_dir = ev.get("selected_direction")
    sel_acc = bool(ev.get("selected_safe_with_noise")) and int(ev.get("selected_danger") or 0) <= 0

    central_selected = (
        selected
        in ("DIRECT_PASS", "LEAD_PASS", "THROUGH_PASS", "RECYCLE")
        and sel_corr in ("CENTER", "HALF_SPACE")
        and sel_dir == "FORWARD"
        and sel_acc
    ) or (
        bool(ev.get("has_central_forward_accepted"))
        and sel_corr in ("CENTER", "HALF_SPACE")
        and sel_dir == "FORWARD"
        and (ev.get("selected_action") == "pass")
        and sel_acc
    )

    if central_selected:
        return "CENTRAL_ROUTE_SELECTED"

    has_accepted_central = bool(ev.get("has_central_forward_accepted"))
    if has_accepted_central and not (
        sel_corr in ("CENTER", "HALF_SPACE") and sel_dir == "FORWARD"
    ):
        return "CHAIN_SELECTION_GAP"

    if not parity_ok:
        return "NOT_OBSERVABLE"

    if offline_central_feasible is True and not has_accepted_central:
        return "CANDIDATE_GENERATION_GAP"

    if offline_central_feasible is False:
        # recycle?
        recycle = any(
            int(c.get("category", -1)) == 2
            and bool(c.get("accepted"))
            and c.get("direction") in ("BACKWARD", "LATERAL")
            for c in cands
        )
        if recycle:
            return "NO_FORWARD_ROUTE_BUT_VALID_RECYCLE"
        return "SUPPORT_GEOMETRY_GAP"

    return "NOT_OBSERVABLE"


def find_offline_central_feasible(ev: Dict[str, Any]) -> Optional[bool]:
    """Among teammates ahead in center/half-space, does any hard-gate pass exist?"""
    defense = ev.get("defense") or {}
    ball = ev.get("ball_pos_attack") or {}
    if ball.get("x") is None:
        return None
    ball_xy = (float(ball["x"]), float(ball["y"]))
    offside = float(defense.get("offside_line_x") or 52.5)
    carrier = int(ev.get("carrier") or 0)
    tms = (ev.get("attack") or {}).get("teammates") or []
    any_checked = False
    for t in tms:
        x, y = t.get("x"), t.get("y")
        if x is None or y is None:
            continue
        if float(x) < ball_xy[0] + 0.5:
            continue
        if corridor(abs(float(y))) not in ("CENTER", "HALF_SPACE"):
            continue
        any_checked = True
        # Use receiver current pos as target (direct) with nominal speed 2.5
        target = (float(x), float(y))
        r = offline_pass_hard_gates(
            ball_xy,
            target,
            target,
            2.5,
            offside,
            [],  # without opp coords: geometric only
            receiver_age=int(t.get("age") or 0),
            receiver_ghost=bool(t.get("ghost")),
            receiver_unum=int(t.get("unum") or -1),
            carrier_unum=carrier,
        )
        if r["accepted"] and r["direction"] == "FORWARD":
            return True
    if not any_checked:
        return False
    return False


def load_probe_events(md: Path) -> List[Dict[str, Any]]:
    out = []
    for f in md.rglob("support_analysis.jsonl"):
        for line in f.open(errors="replace"):
            if EVT not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == EVT:
                out.append(o)
    return out
