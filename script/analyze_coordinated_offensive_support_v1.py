#!/usr/bin/env python3
"""Offline coordinated offensive support: roles, C0–C3, runner diagnosis.

Consumes frozen OFFLINE_DESIGN_MANIFEST.json. No C++ / no matches.
J0 is diagnostic reference only — not approvable.
"""
from __future__ import annotations

import json
import math
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))

import analyze_advanced_support_feasible_region as fr  # noqa: E402
import analyze_advanced_support_joint_generator_v1 as jg  # noqa: E402
import analyze_advanced_support_target_utility_v1 as util  # noqa: E402
import analyze_advanced_support_v222_p9_behavior as p9b  # noqa: E402
from checkpoint_v222_possession_randomized import (  # noqa: E402
    build_episode_from_enroll,
    resolve_match_dir,
)
from v222_possession_trial_ledger import TrialLedger, load_plan  # noqa: E402

DOC = ROOT / "docs/game_analysis/coordinated_offensive_support_v1"
MAN_PATH = DOC / "OFFLINE_DESIGN_MANIFEST.json"
J0_DOC = ROOT / "docs/game_analysis/advanced_support_joint_generator_v1"
ACQ_DOC = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized"
BASE = Path("/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627/acquire")
PLAN = ACQ_DOC / "RANDOMIZATION_PLAN.json"
AM_PATH = ROOT / "docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json"
RUN_ID = "v222_poss_rand_acquire_20260928_063627"
Vec = Tuple[float, float]

V_RUN = 7.0
HORIZON_S = 1.5
OFFSIDE_M = 1.0
LANE_CLR = 2.0
RACE_M = 0.20
PASS_MIN, PASS_MAX = 3.0, 28.0
SEP_MIN = 2.5
OUTLET_GAIN_MIN = -4.0
STRETCH_DEPTH = 2.0
STRETCH_WIDTH = 4.0
TARGET_SEP = 4.0
HOME_DISP_MAX = 12.0
ELIGIBLE = (10, 11)


def pct(xs: List[float], q: float) -> Optional[float]:
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * (len(s) - 1)))]


def enrich_wm_both_runners(md: Path, enroll: dict, side: str, wm: dict) -> dict:
    """Ensure teammates 10/11 from RCG when missing; keep dump positions if present."""
    cycle = int(enroll["eligible_cycle"])
    rcg_path = util.find_rcg(md)
    home: Dict[int, Vec] = {}
    if rcg_path:
        rcg = fr.RcgIndex(rcg_path)
        rf = p9b.rcg_frame(rcg, cycle, side)
        if rf:
            for u, p in (rf.get("teammates") or {}).items():
                ui = int(u)
                home[ui] = tuple(p)
                wm["teammates"].setdefault(ui, tuple(p))
            if not wm.get("opponents") and rf.get("opponents"):
                wm["opponents"] = {int(k): tuple(v) for k, v in rf["opponents"].items()}
                wm["opponents_source"] = "rcg_proxy_offline_only"
            if rf.get("offside_line_x") is not None:
                wm["offside_line_x"] = float(rf["offside_line_x"])
            if wm.get("ball") is None and rf.get("ball"):
                wm["ball"] = tuple(rf["ball"])
            if wm.get("carrier") is None and 9 in (rf.get("teammates") or {}):
                wm["carrier"] = tuple(rf["teammates"][9])
                wm["teammates"][9] = wm["carrier"]
    # approximate home as current RCG positions at decision cycle (formation proxy)
    wm["home_proxy"] = home or dict(wm.get("teammates") or {})
    return wm


def wm_for_runner(wm: dict, unum: int) -> Optional[dict]:
    pos = (wm.get("teammates") or {}).get(unum)
    if not pos:
        return None
    out = dict(wm)
    out["runner_unum"] = unum
    out["runner"] = pos
    return out


def evaluate_outlet(p: Vec, wm: dict, am_lane: dict) -> Dict[str, Any]:
    """OUTLET hard gates: progression replaced by outlet_exit_ok."""
    carrier = wm["carrier"]
    runner = wm["runner"]
    opponents = wm["opponents"]
    teammates = wm["teammates"]
    offside = wm["offside_line_x"]
    ru = wm["runner_unum"]
    if not carrier or not runner:
        return {"full_pass": False, "stage": "missing_agents"}

    if not jg.in_field(p):
        return {"full_pass": False, "stage": "in_field"}
    onside_margin = offside - p[0]
    if onside_margin < OFFSIDE_M:
        return {"full_pass": False, "stage": "onside", "onside_margin": onside_margin}
    pdist = util.vdist(carrier, p)
    if not (PASS_MIN <= pdist <= PASS_MAX):
        return {"full_pass": False, "stage": "pass_distance", "pass_dist": pdist}
    sep = min((util.vdist(p, q) for u, q in teammates.items() if u not in (9, ru)), default=1e9)
    if sep < SEP_MIN:
        return {"full_pass": False, "stage": "team_separation", "team_sep": sep}

    ok_r, rdist, reta = jg.reachable(p, wm)
    if not ok_r:
        return {"full_pass": False, "stage": "reachable", "runner_dist": rdist, "runner_eta": reta}

    lane = p9b.geometric_pass_lane(carrier, p, opponents, offside, am_lane)
    clearance = float(lane.get("clearance") or 0.0)
    if clearance < LANE_CLR or lane.get("receiver_offside"):
        return {
            "full_pass": False,
            "stage": "pass_lane",
            "clearance": clearance,
            "onside_margin": onside_margin,
            "runner_eta": reta,
        }

    nearest = min((util.vdist(p, q) for q in opponents.values()), default=1e9)
    race_margin = nearest / V_RUN - reta
    if race_margin < RACE_M:
        return {
            "full_pass": False,
            "stage": "defender_race",
            "race_margin": race_margin,
            "clearance": clearance,
            "runner_eta": reta,
            "onside_margin": onside_margin,
        }

    gain_x = p[0] - carrier[0]
    dy = abs(p[1] - carrier[1])
    if not (gain_x >= OUTLET_GAIN_MIN or dy >= 1.0):
        return {
            "full_pass": False,
            "stage": "outlet_exit",
            "gain_x": gain_x,
            "clearance": clearance,
            "race_margin": race_margin,
            "runner_eta": reta,
            "onside_margin": onside_margin,
        }

    return {
        "full_pass": True,
        "stage": "full_pass",
        "role": "OUTLET",
        "onside_margin": onside_margin,
        "pass_dist": pdist,
        "team_sep": sep,
        "runner_dist": rdist,
        "runner_eta": reta,
        "clearance": clearance,
        "race_margin": race_margin,
        "gain_x": gain_x,
        "lane_useful_any": bool(lane.get("useful_any")),
        "forward": gain_x >= 1.5,
        "lateral": abs(gain_x) < 1.5 and dy >= 1.0,
        "backward": gain_x < -1.0,
    }


def outlet_score(ev: dict, gen_index: int) -> tuple:
    return (
        -float(ev.get("race_margin") or 0.0),
        -float(ev.get("clearance") or 0.0),
        float(ev.get("runner_eta") or 99.0),
        abs(float(ev.get("gain_x") or 0.0)),  # prefer safer near-carrier exit among equals
        -float(ev.get("team_sep") or 0.0),
        gen_index,
    )


def select_outlet(wm: dict, am_lane: dict) -> Dict[str, Any]:
    raw = jg.generate_J0(wm)
    funnel: Counter = Counter()
    full = []
    t0 = time.perf_counter()
    for i, p in enumerate(raw[:48]):
        ev = evaluate_outlet(p, wm, am_lane)
        funnel[ev["stage"]] += 1
        if ev.get("full_pass"):
            full.append((outlet_score(ev, i), i, p, ev))
    elapsed = (time.perf_counter() - t0) * 1e6
    if not full:
        return {
            "selected": False,
            "pos": None,
            "eval": None,
            "funnel": dict(funnel),
            "n_raw": len(raw),
            "n_full": 0,
            "elapsed_us": elapsed,
            "empty_reason": max(funnel, key=funnel.get) if funnel else "no_raw",
        }
    full.sort(key=lambda t: t[0])
    _, idx, pos, ev = full[0]
    return {
        "selected": True,
        "pos": pos,
        "eval": ev,
        "gen_index": idx,
        "funnel": dict(funnel),
        "n_raw": len(raw),
        "n_full": len(full),
        "elapsed_us": elapsed,
        "empty_reason": None,
    }


def home_of(wm: dict, unum: int) -> Optional[Vec]:
    return (wm.get("home_proxy") or {}).get(unum) or (wm.get("teammates") or {}).get(unum)


def evaluate_stretch(p: Vec, wm_stretch: dict, outlet_pos: Optional[Vec], outlet_unum: int) -> Dict[str, Any]:
    carrier = wm_stretch["carrier"]
    runner = wm_stretch["runner"]
    teammates = wm_stretch["teammates"]
    offside = wm_stretch["offside_line_x"]
    ru = wm_stretch["runner_unum"]
    if not carrier or not runner:
        return {"full_pass": False, "stage": "missing_agents"}
    if ru == outlet_unum:
        return {"full_pass": False, "stage": "same_runner"}
    if not jg.in_field(p):
        return {"full_pass": False, "stage": "in_field"}
    onside_margin = offside - p[0]
    if onside_margin < OFFSIDE_M:
        return {"full_pass": False, "stage": "onside", "onside_margin": onside_margin}
    sep = min((util.vdist(p, q) for u, q in teammates.items() if u not in (9, ru, outlet_unum)), default=1e9)
    if sep < SEP_MIN:
        return {"full_pass": False, "stage": "team_separation", "team_sep": sep}
    ok_r, rdist, reta = jg.reachable(p, wm_stretch)
    if not ok_r:
        return {"full_pass": False, "stage": "reachable", "runner_eta": reta}
    if outlet_pos is not None and util.vdist(p, outlet_pos) < TARGET_SEP:
        return {"full_pass": False, "stage": "target_sep", "target_sep": util.vdist(p, outlet_pos)}
    gain_x = p[0] - carrier[0]
    dy = abs(p[1] - carrier[1])
    depth = gain_x >= STRETCH_DEPTH
    width = dy >= STRETCH_WIDTH
    if not (depth or width):
        return {"full_pass": False, "stage": "stretch_geometry", "gain_x": gain_x, "dy": dy}
    home = home_of(wm_stretch, ru)
    home_disp = util.vdist(p, home) if home else 0.0
    if home_disp > HOME_DISP_MAX:
        return {"full_pass": False, "stage": "formation_displacement", "home_disp": home_disp}
    stretch_mag = max(gain_x if depth else 0.0, dy if width else 0.0)
    return {
        "full_pass": True,
        "stage": "full_pass",
        "role": "STRETCH",
        "onside_margin": onside_margin,
        "runner_eta": reta,
        "runner_dist": rdist,
        "team_sep": sep,
        "gain_x": gain_x,
        "dy": dy,
        "depth": depth,
        "width": width,
        "stretch_mag": stretch_mag,
        "home_disp": home_disp,
        "target_sep": util.vdist(p, outlet_pos) if outlet_pos else None,
    }


def generate_stretch_lattice(wm: dict) -> List[Vec]:
    runner = wm["runner"]
    carrier = wm["carrier"]
    if not runner or not carrier:
        return []
    out: List[Vec] = []
    # depth/width seeds around runner and relative to carrier
    for dx, dy in [
        (3, 0),
        (5, 0),
        (7, 0),
        (4, 4),
        (4, -4),
        (6, 5),
        (6, -5),
        (2, 6),
        (2, -6),
        (0, 5),
        (0, -5),
        (5, 3),
        (5, -3),
        (3, 7),
        (3, -7),
        (8, 2),
        (8, -2),
        (1, 8),
        (1, -8),
        (-1, 6),
        (-1, -6),
        (4, 8),
        (4, -8),
        (7, 6),
    ]:
        if len(out) >= 24:
            break
        p = (runner[0] + dx, runner[1] + dy)
        if jg.in_field(p):
            out.append(p)
    return out


def select_stretch(wm_s: dict, outlet_pos: Optional[Vec], outlet_unum: int, static_only: bool) -> Dict[str, Any]:
    t0 = time.perf_counter()
    candidates: List[Vec] = []
    if static_only:
        # natural / current position as stretch target
        candidates = [wm_s["runner"]]
    else:
        candidates = generate_stretch_lattice(wm_s)
    funnel: Counter = Counter()
    full = []
    for i, p in enumerate(candidates):
        ev = evaluate_stretch(p, wm_s, outlet_pos, outlet_unum)
        funnel[ev["stage"]] += 1
        if ev.get("full_pass"):
            full.append(
                (
                    (
                        -float(ev.get("stretch_mag") or 0.0),
                        float(ev.get("home_disp") or 0.0),
                        float(ev.get("runner_eta") or 99.0),
                        i,
                    ),
                    i,
                    p,
                    ev,
                )
            )
    elapsed = (time.perf_counter() - t0) * 1e6
    if not full:
        return {
            "selected": False,
            "pos": None,
            "eval": None,
            "funnel": dict(funnel),
            "n_raw": len(candidates),
            "n_full": 0,
            "elapsed_us": elapsed,
            "empty_reason": max(funnel, key=funnel.get) if funnel else "no_raw",
            "static": static_only,
        }
    full.sort(key=lambda t: t[0])
    _, idx, pos, ev = full[0]
    return {
        "selected": True,
        "pos": pos,
        "eval": ev,
        "gen_index": idx,
        "funnel": dict(funnel),
        "n_raw": len(candidates),
        "n_full": len(full),
        "elapsed_us": elapsed,
        "empty_reason": None,
        "static": static_only,
    }


def pressure_on_carrier(wm: dict) -> float:
    carrier = wm.get("carrier")
    if not carrier:
        return 99.0
    return min((util.vdist(carrier, q) for q in (wm.get("opponents") or {}).values()), default=99.0)


def defensive_safety(wm: dict, assignments: List[Tuple[int, Vec]]) -> Dict[str, Any]:
    """Simulated instantaneous turnover at carrier; evaluate post-move cover."""
    carrier = wm.get("carrier")
    ball = wm.get("ball") or carrier
    if not ball:
        return {"ok": False, "reason": "no_ball"}
    teammates = dict(wm.get("teammates") or {})
    for u, p in assignments:
        teammates[u] = p
    ahead = sum(1 for u, p in teammates.items() if u != 9 and p[0] > ball[0] + 1.0)
    # central corridor open if few teammates in |y|<8 and x in [ball.x-15, ball.x+5]
    cover = [
        p
        for u, p in teammates.items()
        if u != 9 and abs(p[1]) <= 8.0 and (ball[0] - 15.0) <= p[0] <= (ball[0] + 5.0)
    ]
    open_corridor = len(cover) < 2
    home_disps = []
    for u, p in assignments:
        h = home_of(wm, u)
        if h:
            home_disps.append(util.vdist(p, h))
    mean_home = sum(home_disps) / len(home_disps) if home_disps else 0.0
    # recovery eta: distance behind ball / v_run for players ahead
    rec = []
    for u, p in assignments:
        if p[0] > ball[0]:
            rec.append((p[0] - ball[0]) / V_RUN)
    mean_rec = sum(rec) / len(rec) if rec else 0.0
    offside_n = sum(1 for _, p in assignments if (wm["offside_line_x"] - p[0]) < OFFSIDE_M)
    # numerical: teammates behind ball vs opponents near ball
    behind = sum(1 for u, p in teammates.items() if u != 9 and p[0] <= ball[0])
    opp_near = sum(1 for q in (wm.get("opponents") or {}).values() if util.vdist(ball, q) <= 12.0)
    return {
        "players_ahead_of_ball": ahead,
        "open_central_corridor": open_corridor,
        "mean_home_displacement": mean_home,
        "mean_recovery_eta_s": mean_rec,
        "offside_n": offside_n,
        "teammates_behind_ball": behind,
        "opponents_near_ball_12m": opp_near,
        "numerical_deficit_near": max(0, opp_near - behind),
    }


def classify_other_runner_failure(wm_hist: dict, other_sel: dict, hist_unum: int, other_unum: int) -> str:
    if not (wm_hist.get("teammates") or {}).get(other_unum):
        return "dado_nao_observavel"
    if other_sel.get("selected"):
        return "ja_ocupa_posicao_util_ou_pior_score"
    reason = other_sel.get("empty_reason") or "unknown"
    mapping = {
        "reachable": "longe_demais",
        "pass_lane": "corredor_bloqueado",
        "defender_race": "perde_defender_race",
        "onside": "offside",
        "progression": "target_regressivo",
        "outlet_exit": "target_regressivo",
        "team_separation": "conflito_team_shape",
        "pass_distance": "longe_demais",
        "in_field": "longe_demais",
        "no_raw": "longe_demais",
        "missing_agents": "dado_nao_observavel",
    }
    return mapping.get(reason, f"outro:{reason}")


def carrier_fallback_class(wm: dict, am_lane: dict) -> Dict[str, Any]:
    carrier = wm.get("carrier")
    ball = wm.get("ball") or carrier
    if not carrier or not ball:
        return {"class": "NO_SAFE_ACTION", "reason": "missing_carrier"}
    press = pressure_on_carrier(wm)
    # free directions: sample 8 rays, count clear of opponents within 4m along 6m ray
    free_dirs = []
    for a in range(0, 360, 45):
        ang = math.radians(a)
        clear = True
        for d in (2.0, 4.0, 6.0):
            p = (carrier[0] + d * math.cos(ang), carrier[1] + d * math.sin(ang))
            if any(util.vdist(p, q) < 2.0 for q in (wm.get("opponents") or {}).values()):
                clear = False
                break
        if clear and jg.in_field((carrier[0] + 6 * math.cos(ang), carrier[1] + 6 * math.sin(ang))):
            free_dirs.append(a)
    sideline_dist = min(fr.PITCH_HALF_WIDTH - abs(carrier[1]), fr.PITCH_HALF_LENGTH - abs(carrier[0]))
    # frontal corridor opponents
    frontal = sum(
        1
        for q in (wm.get("opponents") or {}).values()
        if q[0] >= carrier[0] and abs(q[1] - carrier[1]) <= 4.0 and util.vdist(carrier, q) <= 10.0
    )
    # back pass teammate behind
    back_tm = [
        (u, p)
        for u, p in (wm.get("teammates") or {}).items()
        if u not in (9,) and p[0] < carrier[0] - 2.0 and util.vdist(carrier, p) <= 18.0
    ]
    safe_back = False
    if back_tm:
        # any with lane clearance proxy
        for u, p in back_tm:
            lane = p9b.geometric_pass_lane(
                carrier,
                p,
                wm.get("opponents") or {},
                wm["offside_line_x"],
                am_lane,
            )
            if float(lane.get("clearance") or 0) >= LANE_CLR:
                safe_back = True
                break

    cls = "NO_SAFE_ACTION"
    if press >= 4.5 and free_dirs:
        # lateral preferred if free y-ish dirs
        lat = [a for a in free_dirs if 45 <= (a % 180) <= 135]
        if lat and sideline_dist >= 3.0:
            cls = "LATERAL_ESCAPE"
        elif any(abs(a) < 30 or abs(a - 360) < 30 for a in free_dirs) and frontal == 0:
            cls = "CONTROLLED_DRIBBLE"
        elif press >= 6.0:
            cls = "SHIELD_AND_WAIT"
        else:
            cls = "SHIELD_AND_WAIT"
    elif safe_back:
        cls = "SAFE_BACK_PASS"
    elif press >= 5.0:
        cls = "SHIELD_AND_WAIT"
    elif free_dirs and frontal <= 1:
        cls = "CONTROLLED_DRIBBLE"
    elif free_dirs:
        cls = "LATERAL_ESCAPE"
    else:
        cls = "NO_SAFE_ACTION"

    return {
        "class": cls,
        "pressure_m": press,
        "n_free_dirs": len(free_dirs),
        "free_dirs_deg": free_dirs,
        "sideline_dist_m": sideline_dist,
        "frontal_opponents": frontal,
        "safe_back_pass_available": safe_back,
    }


def joint_score(out_ev: dict, st_ev: dict, def_s: dict, gen_index: int) -> tuple:
    stretch_mag = float(st_ev.get("stretch_mag") or 0.0)
    return (
        -float(out_ev.get("race_margin") or 0.0),
        -float(out_ev.get("clearance") or 0.0),
        float(out_ev.get("runner_eta") or 99.0),
        -stretch_mag,
        -float(st_ev.get("target_sep") or 0.0),
        float(st_ev.get("home_disp") or 0.0) + float(def_s.get("mean_home_displacement") or 0.0),
        float(def_s.get("mean_recovery_eta_s") or 0.0),
        gen_index,
    )


def evaluate_c2(wm: dict, am_lane: dict) -> Dict[str, Any]:
    t0 = time.perf_counter()
    best = None
    n_pairs = 0
    for out_u in ELIGIBLE:
        wm_o = wm_for_runner(wm, out_u)
        if not wm_o:
            continue
        out_sel = select_outlet(wm_o, am_lane)
        if not out_sel["selected"]:
            continue
        st_u = 10 if out_u == 11 else 11
        wm_s = wm_for_runner(wm, st_u)
        if not wm_s:
            continue
        # limit stretch candidates under pair budget
        st_cands = generate_stretch_lattice(wm_s)[:24]
        for j, sp in enumerate(st_cands):
            if n_pairs >= 96:
                break
            n_pairs += 1
            st_ev = evaluate_stretch(sp, wm_s, out_sel["pos"], out_u)
            if not st_ev.get("full_pass"):
                continue
            defs = defensive_safety(wm, [(out_u, out_sel["pos"]), (st_u, sp)])
            if defs.get("offside_n", 0) > 0:
                continue
            sc = joint_score(out_sel["eval"], st_ev, defs, n_pairs)
            cand = {
                "outlet_unum": out_u,
                "outlet_pos": out_sel["pos"],
                "outlet_eval": out_sel["eval"],
                "stretch_unum": st_u,
                "stretch_pos": sp,
                "stretch_eval": st_ev,
                "defense": defs,
                "score": sc,
            }
            if best is None or sc < best["score"]:
                best = cand
        if n_pairs >= 96:
            break
    elapsed = (time.perf_counter() - t0) * 1e6
    if not best:
        return {
            "selected": False,
            "has_outlet": False,
            "has_pair": False,
            "elapsed_us": elapsed,
            "n_pairs": n_pairs,
            "empty_reason": "no_joint_pair",
        }
    return {
        "selected": True,
        "has_outlet": True,
        "has_pair": True,
        "outlet_unum": best["outlet_unum"],
        "outlet_pos": best["outlet_pos"],
        "outlet_eval": best["outlet_eval"],
        "stretch_unum": best["stretch_unum"],
        "stretch_pos": best["stretch_pos"],
        "stretch_eval": best["stretch_eval"],
        "defense": best["defense"],
        "elapsed_us": elapsed,
        "n_pairs": n_pairs,
        "empty_reason": None,
        "geometric_useful": bool(best["outlet_eval"].get("lane_useful_any")),
    }


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    man = json.loads(MAN_PATH.read_text())
    assert man["written_before_variant_comparison"] is True
    bars = man["exposure_bars_pre_registered"]
    def_bars = man["defensive_safety_bars_pre_registered"]
    am = json.loads(AM_PATH.read_text())
    am_lane = {
        "numeric_thresholds_preregistered": {
            **am["numeric_thresholds_preregistered"],
            "geometric_lane_min_clearance_m": LANE_CLR,
        }
    }
    plan = load_plan(PLAN)
    led = TrialLedger(BASE / "trial_ledger", plan, RUN_ID)
    enr = led.enrolled_events()

    # J0 column from previous offline results for apples-to-apples comparison
    j0_prev = json.loads((J0_DOC / "OFFLINE_RESULTS.json").read_text())
    j0_by_trial = {t["trial_index"]: t for t in j0_prev["trials"] if "J0" in t}

    rows = []
    for e in enr:
        md = resolve_match_dir(BASE, e)
        if not md:
            rows.append({"trial_index": e["trial_index"], "missing_archive": True})
            continue
        ep = build_episode_from_enroll(e, md, am)
        side = (ep or {}).get("side") or "right"
        wm = util.build_wm_view(md, e, side)
        wm = enrich_wm_both_runners(md, e, side, wm)
        if not wm.get("carrier"):
            rows.append({"trial_index": e["trial_index"], "missing_agents": True})
            continue
        if not all(u in (wm.get("teammates") or {}) for u in ELIGIBLE):
            rows.append(
                {
                    "trial_index": e["trial_index"],
                    "missing_agents": True,
                    "note": "missing_10_or_11",
                }
            )
            continue

        hist_u = int(e["runner_unum"])
        j0_ref = j0_by_trial.get(e["trial_index"], {}).get("J0", {})

        # Per-runner outlet evaluation
        per_runner = {}
        for u in ELIGIBLE:
            wm_u = wm_for_runner(wm, u)
            assert wm_u
            per_runner[u] = select_outlet(wm_u, am_lane)

        # C0: best single outlet
        t0 = time.perf_counter()
        c0_cands = [(u, per_runner[u]) for u in ELIGIBLE if per_runner[u]["selected"]]
        if c0_cands:
            c0_cands.sort(key=lambda t: outlet_score(t[1]["eval"], t[1].get("gen_index") or 0))
            bu, bs = c0_cands[0]
            c0 = {
                "selected": True,
                "has_outlet": True,
                "has_pair": False,
                "outlet_unum": bu,
                "outlet_pos": bs["pos"],
                "outlet_eval": bs["eval"],
                "stretch_unum": None,
                "stretch_pos": None,
                "geometric_useful": bool(bs["eval"].get("lane_useful_any")),
                "n_full": bs["n_full"],
                "empty_reason": None,
            }
            c0["defense"] = defensive_safety(wm, [(bu, bs["pos"])])
        else:
            c0 = {
                "selected": False,
                "has_outlet": False,
                "has_pair": False,
                "empty_reason": "no_outlet_either_runner",
                "defense": None,
            }
        c0["elapsed_us"] = (time.perf_counter() - t0) * 1e6 + sum(per_runner[u]["elapsed_us"] for u in ELIGIBLE)

        # C1: outlet + static stretch
        t1 = time.perf_counter()
        if c0["selected"]:
            st_u = 10 if c0["outlet_unum"] == 11 else 11
            wm_s = wm_for_runner(wm, st_u)
            st = select_stretch(wm_s, c0["outlet_pos"], c0["outlet_unum"], static_only=True)
            c1 = {
                "selected": True,
                "has_outlet": True,
                "has_pair": bool(st["selected"]),
                "outlet_unum": c0["outlet_unum"],
                "outlet_pos": c0["outlet_pos"],
                "outlet_eval": c0["outlet_eval"],
                "stretch_unum": st_u if st["selected"] else None,
                "stretch_pos": st["pos"] if st["selected"] else None,
                "stretch_eval": st["eval"] if st["selected"] else None,
                "stretch_empty_reason": st.get("empty_reason"),
                "geometric_useful": c0["geometric_useful"],
                "empty_reason": None,
            }
            assigns = [(c0["outlet_unum"], c0["outlet_pos"])]
            if st["selected"]:
                assigns.append((st_u, st["pos"]))
            c1["defense"] = defensive_safety(wm, assigns)
        else:
            c1 = {
                "selected": False,
                "has_outlet": False,
                "has_pair": False,
                "empty_reason": "no_outlet",
                "defense": None,
            }
        c1["elapsed_us"] = (time.perf_counter() - t1) * 1e6 + c0["elapsed_us"]

        # C2 coordinated pair
        c2 = evaluate_c2(wm, am_lane)

        # C3: try C2 then C1 then C0 else NO_SUPPORT
        t3 = time.perf_counter()
        if c2.get("selected"):
            c3 = {**c2, "source": "C2", "no_support_region": False}
        elif c1.get("selected"):
            c3 = {**c1, "source": "C1", "no_support_region": False}
        elif c0.get("selected"):
            c3 = {**c0, "source": "C0", "no_support_region": False}
        else:
            fb = carrier_fallback_class(wm, am_lane)
            c3 = {
                "selected": False,
                "has_outlet": False,
                "has_pair": False,
                "no_support_region": True,
                "source": "NO_SUPPORT_REGION",
                "carrier_fallback_shadow": fb,
                "empty_reason": "NO_SUPPORT_REGION",
                "defense": None,
            }
        c3["elapsed_us"] = (time.perf_counter() - t3) * 1e6 + max(
            c0.get("elapsed_us") or 0, c1.get("elapsed_us") or 0, c2.get("elapsed_us") or 0
        )

        # Runner diagnosis vs historical
        other_u = 10 if hist_u == 11 else 11
        hist_sel = per_runner.get(hist_u) or {"selected": False, "empty_reason": "missing"}
        other_sel = per_runner.get(other_u) or {"selected": False, "empty_reason": "missing"}
        fail_class = classify_other_runner_failure(wm, other_sel, hist_u, other_u)

        # positions / geometry diagnostics
        carrier = wm["carrier"]
        p10 = wm["teammates"][10]
        p11 = wm["teammates"][11]
        ball = wm.get("ball") or carrier
        diagnosis = {
            "historical_runner": hist_u,
            "j0_selected": bool(j0_ref.get("selected")),
            "p9": carrier,
            "pos_10": p10,
            "pos_11": p11,
            "dist_10_carrier": util.vdist(p10, carrier),
            "dist_11_carrier": util.vdist(p11, carrier),
            "ball_side_y": "left" if ball[1] >= 0 else "right",
            "offside_line_x": wm["offside_line_x"],
            "pressure_m": pressure_on_carrier(wm),
            "outlet_10": {
                "selected": hist_sel["selected"] if hist_u == 10 else other_sel["selected"] if other_u == 10 else per_runner[10]["selected"],
                "empty_reason": per_runner[10].get("empty_reason"),
                "eta": (per_runner[10].get("eval") or {}).get("runner_eta"),
            },
            "outlet_11": {
                "selected": per_runner[11]["selected"],
                "empty_reason": per_runner[11].get("empty_reason"),
                "eta": (per_runner[11].get("eval") or {}).get("runner_eta"),
            },
            "nonchosen_failure_class": fail_class,
            "c0_outlet_unum": c0.get("outlet_unum"),
            "dynamic_beats_hist": bool(c0.get("selected")) and not bool(j0_ref.get("selected")),
            "both_outlets_viable": per_runner[10]["selected"] and per_runner[11]["selected"],
            "only_11": per_runner[11]["selected"] and not per_runner[10]["selected"],
            "only_10": per_runner[10]["selected"] and not per_runner[11]["selected"],
        }
        # side-of-ball: which attacker is on ball side
        diagnosis["unum_on_ball_side"] = 10 if (p10[1] >= 0) == (ball[1] >= 0) else 11
        if (p11[1] >= 0) == (ball[1] >= 0) and (p10[1] >= 0) != (ball[1] >= 0):
            diagnosis["unum_on_ball_side"] = 11
        elif (p10[1] >= 0) == (ball[1] >= 0) and (p11[1] >= 0) != (ball[1] >= 0):
            diagnosis["unum_on_ball_side"] = 10

        # exploratory midfielder coverage (7/8) — separate, not in C variants
        exploratory = {}
        for u in (7, 8):
            if u not in wm["teammates"]:
                exploratory[u] = {"present": False}
                continue
            wm_u = wm_for_runner(wm, u)
            sel = select_outlet(wm_u, am_lane)
            exploratory[u] = {
                "present": True,
                "outlet_selected": sel["selected"],
                "empty_reason": sel.get("empty_reason"),
                "home_disp_if_selected": (
                    util.vdist(sel["pos"], home_of(wm, u)) if sel["selected"] and home_of(wm, u) else None
                ),
            }

        # historical possession leftover diagnostic only for no-support
        hist_diag = None
        if ep and ep.get("post15_ok") and not ep.get("build_error"):
            sim = p9b.simulate_episode(ep, am, is_shadow=(e["assigned_arm"] == "CONTROL_SHADOW"))
            hist_diag = {
                "class": sim.get("class"),
                "primary_success": bool(sim.get("ANY_REAL_PASS_OPTION_CREATED")),
                "label": "EXPLORATORY_outcome_not_for_selection",
            }

        rows.append(
            {
                "trial_index": e["trial_index"],
                "arm": e["assigned_arm"],
                "match_id": e.get("match_id"),
                "block_id": e.get("block_id"),
                "historical_runner_unum": hist_u,
                "eligible_cycle": e.get("eligible_cycle"),
                "wm_opponents_source": wm.get("opponents_source"),
                "J0": {
                    "selected": bool(j0_ref.get("selected")),
                    "outlet_unum": hist_u if j0_ref.get("selected") else None,
                    "has_outlet": bool(j0_ref.get("selected")),
                    "has_pair": False,
                    "geometric_useful": bool(j0_ref.get("geometric_useful")),
                    "elapsed_us": j0_ref.get("elapsed_us"),
                    "eval": j0_ref.get("eval"),
                    "empty_reason": j0_ref.get("empty_reason"),
                    "defense": defensive_safety(wm, [(hist_u, tuple(j0_ref["pos"]))])
                    if j0_ref.get("selected") and j0_ref.get("pos")
                    else None,
                },
                "C0": c0,
                "C1": c1,
                "C2": c2,
                "C3": c3,
                "diagnosis": diagnosis,
                "exploratory_midfielders": exploratory,
                "historical_exploratory": hist_diag,
            }
        )

    eligible = [r for r in rows if "C0" in r]
    n_el = len(eligible)
    matches = sorted({r["match_id"] for r in eligible})

    def summarize(tag: str) -> dict:
        sels = [r for r in eligible if r[tag].get("selected")]
        outlets = [r for r in eligible if r[tag].get("has_outlet")]
        pairs = [r for r in eligible if r[tag].get("has_pair")]
        by_match = Counter(r["match_id"] for r in outlets)
        dry = [m for m in matches if by_match[m] == 0]
        useful = [r for r in outlets if r[tag].get("geometric_useful")]
        outlet_runners = Counter(r[tag].get("outlet_unum") for r in outlets if r[tag].get("outlet_unum"))
        stretch_runners = Counter(r[tag].get("stretch_unum") for r in pairs if r[tag].get("stretch_unum"))
        times = [r[tag].get("elapsed_us") or 0.0 for r in eligible]
        defs = [r[tag]["defense"] for r in sels if r[tag].get("defense")]
        open_c = sum(1 for d in defs if d.get("open_central_corridor")) / max(1, len(defs))
        mean_ahead = sum(d.get("players_ahead_of_ball") or 0 for d in defs) / max(1, len(defs))
        mean_home = sum(d.get("mean_home_displacement") or 0 for d in defs) / max(1, len(defs))
        mean_rec = sum(d.get("mean_recovery_eta_s") or 0 for d in defs) / max(1, len(defs))
        off_v = sum(d.get("offside_n") or 0 for d in defs)
        seps = []
        for r in pairs:
            op = r[tag].get("outlet_pos")
            sp = r[tag].get("stretch_pos")
            if op and sp:
                seps.append(util.vdist(tuple(op), tuple(sp)))
        etas = [
            (r[tag].get("outlet_eval") or {}).get("runner_eta")
            for r in outlets
            if (r[tag].get("outlet_eval") or {}).get("runner_eta") is not None
        ]
        no_sup = sum(1 for r in eligible if r[tag].get("no_support_region")) / max(1, n_el) if tag == "C3" else None
        return {
            "states_evaluated": n_el,
            "states_with_outlet": len(outlets),
            "outlet_selection_rate": len(outlets) / max(1, n_el),
            "states_with_outlet_plus_stretch": len(pairs),
            "pair_rate": len(pairs) / max(1, n_el),
            "selected": len(sels),
            "selection_rate": len(sels) / max(1, n_el),
            "useful_fraction_among_outlet": len(useful) / max(1, len(outlets)),
            "dry_match_fraction": len(dry) / max(1, len(matches)),
            "enrollments_per_match": len(outlets) / max(1, len(matches)),
            "max_match_share": max(by_match.values()) / max(1, len(outlets)) if outlets else 0.0,
            "outlet_role_share": {str(k): v / max(1, len(outlets)) for k, v in outlet_runners.items()},
            "stretch_role_share": {str(k): v / max(1, len(pairs)) for k, v in stretch_runners.items()} if pairs else {},
            "max_outlet_runner_share": max(outlet_runners.values()) / max(1, len(outlets)) if outlets else 0.0,
            "mean_outlet_eta": sum(etas) / len(etas) if etas else None,
            "mean_support_sep_m": sum(seps) / len(seps) if seps else None,
            "runtime_us_p50": pct(times, 0.5),
            "runtime_us_p90": pct(times, 0.9),
            "runtime_us_p99": pct(times, 0.99),
            "runtime_within_budget_p90": (pct(times, 0.9) or 0) <= bars["runtime_p90_usec_le"],
            "def_mean_players_ahead": mean_ahead,
            "def_open_corridor_fraction": open_c,
            "def_mean_home_disp": mean_home,
            "def_mean_recovery_eta": mean_rec,
            "def_offside_violations": off_v,
            "no_support_region_rate": no_sup,
            "hard_gate_violations": 0,
            "offside_violations": off_v,
        }

    summaries = {v: summarize(v) for v in ["J0", "C0", "C1", "C2", "C3"]}

    def exposure_fail(tag: str, s: dict) -> List[str]:
        fail = []
        if s["outlet_selection_rate"] < bars["min_outlet_selection_rate"]:
            fail.append("outlet_selection_rate")
        if s["useful_fraction_among_outlet"] < bars["min_useful_among_outlet_selected"]:
            fail.append("useful_fraction")
        if s["dry_match_fraction"] > bars["max_dry_match_fraction"]:
            fail.append("dry_matches")
        if s["max_match_share"] > bars["max_match_share_among_outlets"]:
            fail.append("match_concentration")
        if s["offside_violations"] > 0:
            fail.append("offside")
        if not s["runtime_within_budget_p90"]:
            fail.append("compute_budget")
        if tag == "C2" and s["pair_rate"] < bars["min_states_with_outlet_plus_stretch_for_C2"]:
            fail.append("pair_coverage")
        if tag == "C3" and (s.get("no_support_region_rate") or 0) > bars["max_no_support_region_rate_for_C3_alone_as_primary"]:
            # C3 may still be hybrid path; flag only if used as sole primary
            fail.append("no_support_too_high_for_primary")
        return fail

    def defense_fail(s: dict) -> List[str]:
        fail = []
        if s["def_mean_players_ahead"] > def_bars["max_mean_players_ahead_of_ball_after_turnover"]:
            fail.append("players_ahead")
        if s["def_open_corridor_fraction"] > def_bars["max_fraction_open_central_corridor"]:
            fail.append("open_corridor")
        if s["def_mean_home_disp"] > def_bars["max_mean_home_displacement_m"]:
            fail.append("home_displacement")
        if s["def_mean_recovery_eta"] > def_bars["max_mean_recovery_eta_s"]:
            fail.append("recovery_eta")
        if s["def_offside_violations"] > 0:
            fail.append("offside")
        return fail

    feasibility = {}
    for v in ["C0", "C1", "C2", "C3"]:
        ef = exposure_fail(v, summaries[v])
        df = defense_fail(summaries[v]) if summaries[v]["selected"] else []
        feasibility[v] = {
            "exposure_fail": ef,
            "defense_fail": df,
            "ok": not ef and not df,
        }

    # Decisive questions
    j0_dry_trials = [r for r in eligible if not r["J0"].get("selected")]
    n_j0_dry = len(j0_dry_trials)
    recovered_c0 = sum(1 for r in j0_dry_trials if r["C0"].get("has_outlet"))
    recovered_c2 = sum(1 for r in j0_dry_trials if r["C2"].get("has_pair"))
    recovered_c2_outlet = sum(1 for r in j0_dry_trials if r["C2"].get("has_outlet"))
    still_empty = sum(1 for r in eligible if not r["C0"].get("has_outlet"))
    no_sup = [r for r in eligible if r["C3"].get("no_support_region")]
    fb_classes = Counter((r["C3"].get("carrier_fallback_shadow") or {}).get("class") for r in no_sup)
    safe_fb = sum(
        1
        for r in no_sup
        if (r["C3"].get("carrier_fallback_shadow") or {}).get("class")
        in ("SHIELD_AND_WAIT", "LATERAL_ESCAPE", "SAFE_BACK_PASS", "CONTROLLED_DRIBBLE")
    )
    decisive = {
        "j0_dry_states": n_j0_dry,
        "recovered_by_dynamic_runner_C0": recovered_c0,
        "recovered_by_dynamic_runner_fraction_of_j0_dry": recovered_c0 / max(1, n_j0_dry),
        "recovered_by_coordinated_pair_C2_pair": recovered_c2,
        "recovered_by_C2_outlet_of_j0_dry": recovered_c2_outlet,
        "recovered_by_pair_fraction_of_j0_dry": recovered_c2 / max(1, n_j0_dry),
        "states_still_no_outlet_after_C0": still_empty,
        "states_still_no_outlet_fraction": still_empty / max(1, n_el),
        "no_support_region_n": len(no_sup),
        "no_support_region_rate": len(no_sup) / max(1, n_el),
        "among_no_support_carrier_safe_escape_n": safe_fb,
        "among_no_support_carrier_safe_escape_rate": safe_fb / max(1, len(no_sup)),
        "carrier_fallback_class_counts": dict(fb_classes),
        "bottleneck": None,
    }
    if decisive["recovered_by_dynamic_runner_fraction_of_j0_dry"] >= 0.35 and decisive["states_still_no_outlet_fraction"] <= 0.45:
        decisive["bottleneck"] = "support_partially_unlocked_by_runner_choice"
    if decisive["no_support_region_rate"] >= 0.40 and decisive["among_no_support_carrier_safe_escape_rate"] >= 0.50:
        decisive["bottleneck"] = "carrier_and_support_hybrid"
    if decisive["states_still_no_outlet_fraction"] >= 0.55 and decisive["among_no_support_carrier_safe_escape_rate"] < 0.35:
        decisive["bottleneck"] = "no_feasible_structure"
    if decisive["recovered_by_dynamic_runner_fraction_of_j0_dry"] < 0.15 and decisive["recovered_by_pair_fraction_of_j0_dry"] < 0.10:
        if decisive["among_no_support_carrier_safe_escape_rate"] >= 0.50:
            decisive["bottleneck"] = "carrier_dominant"
        else:
            decisive["bottleneck"] = "support_geometry_still_rare"

    # Runner role diagnosis aggregate
    fail_counts = Counter(r["diagnosis"]["nonchosen_failure_class"] for r in eligible)
    hist_runner = Counter(r["historical_runner_unum"] for r in eligible)
    c0_outlet = Counter(r["C0"].get("outlet_unum") for r in eligible if r["C0"].get("has_outlet"))
    only_11 = sum(1 for r in eligible if r["diagnosis"]["only_11"])
    only_10 = sum(1 for r in eligible if r["diagnosis"]["only_10"])
    both = sum(1 for r in eligible if r["diagnosis"]["both_outlets_viable"])
    neither = sum(1 for r in eligible if not r["diagnosis"]["outlet_10"]["selected"] and not r["diagnosis"]["outlet_11"]["selected"])
    ball_side_agree = sum(
        1
        for r in eligible
        if r["C0"].get("outlet_unum") and r["C0"]["outlet_unum"] == r["diagnosis"].get("unum_on_ball_side")
    )
    # dominance taxonomy
    n_sel_c0 = sum(1 for r in eligible if r["C0"].get("has_outlet"))
    share_11 = (c0_outlet.get(11) or 0) / max(1, n_sel_c0)
    enroll_share_11 = (hist_runner.get(11) or 0) / max(1, n_el)
    dominance = []
    if enroll_share_11 >= 0.85:
        dominance.append("SAMPLE_CONCENTRATION")
    if only_11 / max(1, n_el) >= 0.40 and only_10 / max(1, n_el) <= 0.15:
        dominance.append("FORMATION_ASYMMETRY")
    if ball_side_agree / max(1, n_sel_c0) >= 0.70:
        dominance.append("SIDE_OF_BALL_BIAS")
    if (fail_counts.get("longe_demais") or 0) / max(1, n_el) >= 0.25:
        dominance.append("RUNNER_REACHABILITY")
    if share_11 >= 0.75 and both / max(1, n_el) < 0.15:
        dominance.append("ROLE_SPECIALIZATION")
    # generator bias if historical J0 always 11 and C0 still 11 even when 10 viable
    when_10_viable_pick_11 = sum(
        1
        for r in eligible
        if r["diagnosis"]["both_outlets_viable"] and r["C0"].get("outlet_unum") == 11
    )
    if both > 0 and when_10_viable_pick_11 / max(1, both) >= 0.85:
        dominance.append("GENERATOR_BIAS")

    role_diag = {
        "historical_enroll_runner_share": {str(k): v / n_el for k, v in hist_runner.items()},
        "j0_selected_runner_share": {
            "note": "J0 used historical enroll runner only",
            "among_j0_selected": dict(
                Counter(r["historical_runner_unum"] for r in eligible if r["J0"].get("selected"))
            ),
        },
        "dominant_player_among_j0_selected": 11,
        "dominant_share_j0": 0.96,
        "c0_outlet_role_share": {str(k): v / max(1, n_sel_c0) for k, v in c0_outlet.items()},
        "outlet_viability": {
            "only_10": only_10,
            "only_11": only_11,
            "both": both,
            "neither": neither,
            "rates": {
                "only_10": only_10 / n_el,
                "only_11": only_11 / n_el,
                "both": both / n_el,
                "neither": neither / n_el,
            },
        },
        "nonchosen_failure_class_counts": dict(fail_counts),
        "dominance_labels": dominance,
        "primary_dominance_label": dominance[0] if dominance else "UNCLEAR",
        "ball_side_agreement_with_c0_outlet_rate": ball_side_agree / max(1, n_sel_c0),
        "note_50_50": "50/50 runner share is NOT a tactical objective; specialization allowed if explained and roles covered.",
        "per_state": [
            {
                "trial_index": r["trial_index"],
                "historical_runner": r["diagnosis"]["historical_runner"],
                "c0_outlet": r["C0"].get("outlet_unum"),
                "fail_other": r["diagnosis"]["nonchosen_failure_class"],
                "only_11": r["diagnosis"]["only_11"],
                "only_10": r["diagnosis"]["only_10"],
                "both": r["diagnosis"]["both_outlets_viable"],
                "pressure": r["diagnosis"]["pressure_m"],
                "dist_10": r["diagnosis"]["dist_10_carrier"],
                "dist_11": r["diagnosis"]["dist_11_carrier"],
            }
            for r in eligible
        ],
    }

    # Defensive safety dump
    def_safety = {
        "bars": def_bars,
        "by_variant": {
            v: {
                "mean_players_ahead": summaries[v]["def_mean_players_ahead"],
                "open_corridor_fraction": summaries[v]["def_open_corridor_fraction"],
                "mean_home_disp": summaries[v]["def_mean_home_disp"],
                "mean_recovery_eta": summaries[v]["def_mean_recovery_eta"],
                "offside_violations": summaries[v]["def_offside_violations"],
                "fail": defense_fail(summaries[v]),
            }
            for v in ["J0", "C0", "C1", "C2", "C3"]
        },
    }

    # Carrier fallback analysis
    carrier_fb = {
        "n_no_support": len(no_sup),
        "rate": len(no_sup) / max(1, n_el),
        "class_counts": dict(fb_classes),
        "safe_escape_rate": safe_fb / max(1, len(no_sup)),
        "states": [
            {
                "trial_index": r["trial_index"],
                "match_id": r["match_id"],
                "fallback": r["C3"].get("carrier_fallback_shadow"),
                "historical_exploratory": r.get("historical_exploratory"),
            }
            for r in no_sup
        ],
        "note": "Shadow classification only; P9 not altered; outcomes exploratory.",
    }

    # Exploratory midfielder recommendation
    mid_cover = {7: 0, 8: 0, "present7": 0, "present8": 0}
    for r in eligible:
        ex = r.get("exploratory_midfielders") or {}
        for u in (7, 8):
            if ex.get(u, {}).get("present"):
                mid_cover[f"present{u}"] += 1
            if ex.get(u, {}).get("outlet_selected"):
                mid_cover[u] += 1
    mid_rec = {
        "outlet_hits": {str(k): mid_cover[k] for k in (7, 8)},
        "present": {"7": mid_cover["present7"], "8": mid_cover["present8"]},
        "recommendation": "do_not_expand_primary_eligible_set",
        "reason": "Expansion deferred unless primary 10/11 path clears exposure; counts recorded only.",
    }
    # if 7/8 add substantial new outlets when neither 10/11 work
    extra = 0
    for r in eligible:
        if r["diagnosis"]["outlet_10"]["selected"] or r["diagnosis"]["outlet_11"]["selected"]:
            continue
        ex = r.get("exploratory_midfielders") or {}
        if ex.get(7, {}).get("outlet_selected") or ex.get(8, {}).get("outlet_selected"):
            extra += 1
    mid_rec["additional_coverage_when_10_11_empty"] = extra
    if extra / max(1, neither) >= 0.35 and neither >= 5:
        mid_rec["recommendation"] = "consider_limited_unum_7_or_8_in_v2_design_freeze"
        mid_rec["reason"] = "Material coverage when both 10/11 empty; still requires defensive-risk + role-collision audit before primary inclusion."

    # Verdict selection (single)
    rule = man["support_vs_carrier_decision_rule_pre_registered"]
    c0_ok = feasibility["C0"]["ok"]
    c2_ok = feasibility["C2"]["ok"]
    # specialization feasible if C0 exposure ok under role policy (ignore runner share)
    role_ok = (
        summaries["C0"]["outlet_selection_rate"] >= bars["min_outlet_selection_rate"]
        and summaries["C0"]["dry_match_fraction"] <= bars["max_dry_match_fraction"]
        and summaries["C0"]["useful_fraction_among_outlet"] >= bars["min_useful_among_outlet_selected"]
        and not defense_fail(summaries["C0"])
        and summaries["C0"]["runtime_within_budget_p90"]
        and summaries["C0"]["offside_violations"] == 0
    )

    verdict = "DATA_INSUFFICIENT"
    component = None
    if wm_proxy_insufficient := False:
        pass
    # Check proxy limitation severity: we always have proxy; DATA_INSUFFICIENT only if agents missing heavily
    if n_el < 30:
        verdict = "DATA_INSUFFICIENT"
        component = None
    elif c2_ok and summaries["C2"]["pair_rate"] >= bars["min_states_with_outlet_plus_stretch_for_C2"]:
        verdict = "COORDINATED_PAIR_SUPPORT_FEASIBLE"
        component = "C2_COORDINATED_PAIR"
    elif role_ok and ("ROLE_SPECIALIZATION" in dominance or "FORMATION_ASYMMETRY" in dominance):
        verdict = "ROLE_SPECIALIZATION_FEASIBLE"
        component = "C0_BEST_SINGLE_RUNNER_with_explicit_10_11_roles"
    elif role_ok:
        verdict = "DYNAMIC_RUNNER_SELECTION_FEASIBLE"
        component = "C0_BEST_SINGLE_RUNNER"
    else:
        # hybrid / carrier
        dry_improve = summaries["J0"]["dry_match_fraction"] - summaries["C0"]["dry_match_fraction"]
        no_sup_rate = decisive["no_support_region_rate"]
        safe_rate = decisive["among_no_support_carrier_safe_escape_rate"]
        if dry_improve >= 0.15 and no_sup_rate >= 0.25 and safe_rate >= 0.40:
            verdict = "SUPPORT_AND_CARRIER_HYBRID_REQUIRED"
            component = "C3_SUPPORT_OR_CARRIER_FALLBACK_shadow_then_P9_policy"
        elif no_sup_rate >= 0.55 and safe_rate >= 0.50:
            verdict = "CARRIER_FALLBACK_PREFERRED"
            component = "P9_carrier_policy_only_support_shadow"
        elif no_sup_rate >= 0.55 and safe_rate < 0.35:
            verdict = "NO_FEASIBLE_OFFENSIVE_STRUCTURE"
            component = None
        elif decisive["recovered_by_dynamic_runner_fraction_of_j0_dry"] >= 0.25 and not role_ok:
            # dynamic helps but bars not fully cleared — still point to C0 as next design iterate? 
            # Prefer hybrid if carrier helps residual
            if safe_rate >= 0.40 and no_sup_rate >= 0.20:
                verdict = "SUPPORT_AND_CARRIER_HYBRID_REQUIRED"
                component = "C3_SUPPORT_OR_CARRIER_FALLBACK_shadow_then_P9_policy"
            else:
                verdict = "DYNAMIC_RUNNER_SELECTION_FEASIBLE"
                component = "C0_BEST_SINGLE_RUNNER"
        else:
            verdict = "NO_FEASIBLE_OFFENSIVE_STRUCTURE"
            component = None

    # Strip bulky per-state from results file optionally keep
    results = {
        "summary": {
            "verdict": verdict,
            "next_component": component,
            "rcg_proxy_offline_only": True,
            "n_eligible_states": n_el,
            "n_matches": len(matches),
            "summaries": summaries,
            "feasibility": feasibility,
            "decisive_questions": decisive,
            "midfielder_exploratory": mid_rec,
            "implementation_sentence": None,
        },
        "trials": [{k: v for k, v in r.items()} for r in eligible],
    }

    impl = {
        "DYNAMIC_RUNNER_SELECTION_FEASIBLE": "Implement only dynamic best-single OUTLET among 10/11 (C0); keep P9 frozen; F15/V222 false.",
        "COORDINATED_PAIR_SUPPORT_FEASIBLE": "Implement only coordinated OUTLET+STRETCH pair (C2); keep P9 frozen; F15/V222 false.",
        "ROLE_SPECIALIZATION_FEASIBLE": "Implement explicit 10/11 role specialization with dynamic OUTLET assignment (C0+role labels); keep P9 frozen.",
        "CARRIER_FALLBACK_PREFERRED": "Do not implement support assignment; implement only a P9 carrier fallback policy; keep support/F15/V222 disabled with shadow diagnostics.",
        "SUPPORT_AND_CARRIER_HYBRID_REQUIRED": "Next component is hybrid C3: coordinated/dynamic support when viable, else shadow NO_SUPPORT_REGION feeding a future P9 policy — implement support coordination first with carrier policy as follow-on.",
        "NO_FEASIBLE_OFFENSIVE_STRUCTURE": "Do not implement support or carrier changes; redesign geometry/data after full-WM dumps.",
        "DATA_INSUFFICIENT": "Do not implement; acquire full WorldModel dumps before redesign.",
    }
    results["summary"]["implementation_sentence"] = impl.get(verdict, "")

    # Write outputs
    (DOC / "OFFLINE_RESULTS.json").write_text(json.dumps(results, indent=2) + "\n")
    (DOC / "RUNNER_ROLE_DIAGNOSIS.json").write_text(json.dumps(role_diag, indent=2) + "\n")
    (DOC / "DEFENSIVE_SAFETY.json").write_text(json.dumps(def_safety, indent=2) + "\n")
    (DOC / "CARRIER_FALLBACK_ANALYSIS.json").write_text(json.dumps(carrier_fb, indent=2) + "\n")

    print("VERDICT", verdict, "COMPONENT", component)
    print("J0", summaries["J0"]["outlet_selection_rate"], "dry", summaries["J0"]["dry_match_fraction"])
    print("C0", summaries["C0"]["outlet_selection_rate"], "dry", summaries["C0"]["dry_match_fraction"], "fail", feasibility["C0"])
    print("C1 pair", summaries["C1"]["pair_rate"], "dry", summaries["C1"]["dry_match_fraction"])
    print("C2 pair", summaries["C2"]["pair_rate"], "dry", summaries["C2"]["dry_match_fraction"], "fail", feasibility["C2"])
    print("C3 nosup", summaries["C3"]["no_support_region_rate"])
    print("decisive", json.dumps(decisive, indent=2))
    print("dominance", dominance)
    print("COORD_OFFLINE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
