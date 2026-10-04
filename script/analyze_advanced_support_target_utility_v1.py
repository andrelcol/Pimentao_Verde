#!/usr/bin/env python3
"""Offline target utility gate v1 — F15 candidates unchanged; gate filter/rerank only.

Written to consume frozen OFFLINE_EVALUATION_MANIFEST.json.
Does not modify C++/F15/settings. No new matches.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))

import analyze_advanced_support_feasible_region as fr  # noqa: E402
import analyze_advanced_support_v222_p9_behavior as p9b  # noqa: E402
import analyze_advanced_support_v222_region_pocket as v222  # noqa: E402
from checkpoint_v222_possession_randomized import (  # noqa: E402
    build_episode_from_enroll,
    find_rcg,
    resolve_match_dir,
)
from v222_possession_trial_ledger import TrialLedger, load_plan  # noqa: E402

DOC = ROOT / "docs/game_analysis/advanced_support_target_utility_v1"
MAN = DOC / "OFFLINE_EVALUATION_MANIFEST.json"
FIG = DOC / "figures"
ACQ_DOC = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized"
BASE = Path("/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627/acquire")
PLAN = ACQ_DOC / "RANDOMIZATION_PLAN.json"
AM_PATH = ROOT / "docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json"
RUN_ID = "v222_poss_rand_acquire_20260928_063627"
Vec = Tuple[float, float]


def vdist(a: Vec, b: Vec) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def load_jsonl_safe(path: Path) -> List[dict]:
    out = []
    if not path.is_file():
        return out
    for line in path.open(errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def nearest_support_rows(md: Path, cycle: int, runner: int) -> Dict[str, Any]:
    rows = load_jsonl_safe(md / "support_analysis.jsonl")
    snap = None
    aos = None
    trial = None
    for o in rows:
        c = o.get("cycle")
        if c is None:
            continue
        if o.get("type") == "offensive_support_snapshot":
            if snap is None or abs(c - cycle) < abs(snap.get("cycle", 10**9) - cycle):
                if abs(c - cycle) <= 30:
                    snap = o
        if o.get("type") == "advanced_offensive_support" and int(o.get("player_unum", -1)) == runner:
            if aos is None or abs(c - cycle) < abs(aos.get("cycle", 10**9) - cycle):
                if abs(c - cycle) <= 30:
                    aos = o
        if o.get("type") == "v222_possession_trial" and int(o.get("runner_unum", -1)) == runner:
            if trial is None or abs(c - cycle) < abs(trial.get("cycle", 10**9) - cycle):
                trial = o
    return {"snapshot": snap, "aos": aos, "trial_log": trial}


def build_wm_view(md: Path, enroll: dict, side: str) -> Dict[str, Any]:
    """Perceived-ish view from dumps + RCG opponents as labeled offline proxy."""
    cycle = int(enroll["eligible_cycle"])
    runner_u = int(enroll["runner_unum"])
    ctx = nearest_support_rows(md, cycle, runner_u)
    snap = ctx["snapshot"]
    aos = ctx["aos"]

    # Ball / carrier from snapshot or aos
    ball = None
    carrier = None
    teammates: Dict[int, Vec] = {}
    playmode = "play_on"
    if snap:
        playmode = snap.get("play_mode") or playmode
        if snap.get("ball_pos"):
            ball = (float(snap["ball_pos"]["x"]), float(snap["ball_pos"]["y"]))
        if snap.get("ball_carrier_pos"):
            carrier = (float(snap["ball_carrier_pos"]["x"]), float(snap["ball_carrier_pos"]["y"]))
            teammates[9] = carrier
        for tm in snap.get("teammates") or []:
            u = int(tm["unum"])
            teammates[u] = (float(tm["pos"]["x"]), float(tm["pos"]["y"]))
    if aos:
        if aos.get("carrier_pos"):
            carrier = (float(aos["carrier_pos"]["x"]), float(aos["carrier_pos"]["y"]))
            teammates[9] = carrier
        if aos.get("player_pos"):
            teammates[runner_u] = (float(aos["player_pos"]["x"]), float(aos["player_pos"]["y"]))

    # cycle_snapshot for ball if needed
    cs_path = md / "cycle_snapshot.jsonl"
    cs_best = None
    for o in load_jsonl_safe(cs_path):
        if o.get("cycle") is None:
            continue
        if cs_best is None or abs(o["cycle"] - cycle) < abs(cs_best["cycle"] - cycle):
            cs_best = o
    if cs_best and ball is None and cs_best.get("ball_pos"):
        ball = (float(cs_best["ball_pos"]["x"]), float(cs_best["ball_pos"]["y"]))

    # RCG frame for missing pieces + opponent proxy
    rcg_path = find_rcg(md)
    rcg_frame = None
    opponents: Dict[int, Vec] = {}
    offside = 0.0
    opp_source = "missing"
    if rcg_path:
        rcg = fr.RcgIndex(rcg_path)
        rcg_frame = p9b.rcg_frame(rcg, cycle, side)
        if rcg_frame:
            offside = float(rcg_frame.get("offside_line_x", 0.0))
            opponents = {int(k): tuple(v) for k, v in rcg_frame.get("opponents", {}).items()}
            opp_source = "rcg_proxy_offline_only"
            if carrier is None and 9 in rcg_frame.get("teammates", {}):
                carrier = tuple(rcg_frame["teammates"][9])
                teammates[9] = carrier
            if runner_u not in teammates and runner_u in rcg_frame.get("teammates", {}):
                teammates[runner_u] = tuple(rcg_frame["teammates"][runner_u])
            if ball is None and rcg_frame.get("ball"):
                ball = tuple(rcg_frame["ball"])
            # fill missing teammates from RCG only if snapshot empty
            if len(teammates) < 3:
                for u, p in rcg_frame.get("teammates", {}).items():
                    teammates.setdefault(int(u), tuple(p))

    ideal_slot = "forward"
    if aos and aos.get("ideal_slot"):
        ideal_slot = str(aos["ideal_slot"])
    elif aos and aos.get("selected_slot"):
        ideal_slot = str(aos["selected_slot"])
    elif aos and aos.get("support_slot"):
        ideal_slot = str(aos["support_slot"])

    max_safe = offside - 1.0 if side else offside - 1.0
    # attack +x for right side team typically
    max_safe = offside - 1.0

    return {
        "cycle": cycle,
        "playmode": playmode,
        "side": side,
        "ball": ball,
        "carrier": carrier,
        "runner_unum": runner_u,
        "runner": teammates.get(runner_u),
        "teammates": teammates,
        "opponents": opponents,
        "opponents_source": opp_source,
        "offside_line_x": offside,
        "ideal_slot": ideal_slot,
        "max_safe_x": max_safe,
        "snapshot_cycle": (snap or {}).get("cycle"),
        "aos_cycle": (aos or {}).get("cycle"),
        "wm_teammates_from_dump": bool(snap and snap.get("teammates")),
        "rcg_frame_available": rcg_frame is not None,
    }


def eta(dist: float, speed: float) -> float:
    return dist / max(speed, 1e-6)


def evaluate_target(
    target: Vec,
    wm: dict,
    gates: dict,
) -> Dict[str, Any]:
    carrier = wm["carrier"]
    runner = wm["runner"]
    opponents = wm["opponents"]
    teammates = wm["teammates"]
    offside = wm["offside_line_x"]
    runner_u = wm["runner_unum"]
    if carrier is None or runner is None:
        return {"hard_pass": False, "reason": "missing_carrier_or_runner", "components": {}}

    g = gates
    # ONSIDE
    onside_margin = offside - target[0]
    onside_ok = onside_margin >= g["ONSIDE"]["min_margin_m"]

    # PASS_LANE via frozen geometric helper
    am_lane = {
        "numeric_thresholds_preregistered": {
            "geometric_lane_min_clearance_m": g["PASS_LANE"]["min_clearance_m"],
            "geometric_lane_receiver_margin_m": 0.5,
            "forward_pass_min_dx_m": 1.5,
            "ball_speed_proxy_mps": 12.0,
            "player_speed_proxy_mps": g["RUNNER_REACHABILITY"]["player_speed_proxy_mps"],
            "cycle_dt_s": g["RUNNER_REACHABILITY"]["cycle_dt_s"],
            "ahead_x_margin_m": 1.0,
            "lateral_abs_dy_min_m": 1.0,
            "backward_max_dx_m": -1.0,
            "reach_useful_m": 3.0,
            "option_persist_min_cycles": 2,
        }
    }
    lane = p9b.geometric_pass_lane(carrier, target, opponents, offside, am_lane)
    clearance = float(lane.get("clearance") or 0.0)
    lane_ok = clearance >= g["PASS_LANE"]["min_clearance_m"] and not lane.get("receiver_offside")

    # REACHABILITY
    rdist = vdist(runner, target)
    r_eta = eta(rdist, g["RUNNER_REACHABILITY"]["player_speed_proxy_mps"])
    reach_ok = rdist <= g["RUNNER_REACHABILITY"]["max_dist_m"] and r_eta <= g["RUNNER_REACHABILITY"]["max_eta_s"]

    # DEFENDER_RACE
    if opponents:
        nearest_opp_d = min(vdist(target, p) for p in opponents.values())
    else:
        nearest_opp_d = 1e9
    d_eta = eta(nearest_opp_d, g["RUNNER_REACHABILITY"]["player_speed_proxy_mps"])
    eta_margin = d_eta - r_eta
    race_ok = eta_margin >= g["DEFENDER_RACE"]["min_eta_margin_s"]

    # PROGRESSION
    gain_x = target[0] - carrier[0]
    dy = abs(target[1] - carrier[1])
    prog = g["PROGRESSION"]
    prog_ok = gain_x >= prog["min_gain_x_m"] or (
        dy >= prog["lateral_abs_dy_min_m"] and gain_x >= prog["lateral_min_gain_x_m"]
    )

    # PASSABILITY
    pdist = vdist(carrier, target)
    pass_ok = g["PASSABILITY"]["min_pass_dist_m"] <= pdist <= g["PASSABILITY"]["max_pass_dist_m"]

    # TEAM_SHAPE
    sep = min(
        (vdist(target, p) for u, p in teammates.items() if u not in (9, runner_u)),
        default=1e9,
    )
    shape_ok = sep >= g["TEAM_SHAPE"]["min_teammate_separation_m"]

    hard = all([onside_ok, lane_ok, reach_ok, race_ok, prog_ok, pass_ok, shape_ok])
    reasons = []
    if not onside_ok:
        reasons.append("offside_margin")
    if not lane_ok:
        reasons.append("pass_lane")
    if not reach_ok:
        reasons.append("runner_reachability")
    if not race_ok:
        reasons.append("defender_race")
    if not prog_ok:
        reasons.append("progression")
    if not pass_ok:
        reasons.append("passability")
    if not shape_ok:
        reasons.append("team_shape")

    # G2 score
    w = {
        "onside": 1.0,
        "pass_lane": 1.2,
        "reachability": 1.0,
        "defender_race": 1.0,
        "progression": 0.8,
        "passability": 0.6,
        "team_shape": 0.5,
    }
    score = 0.0
    score += w["onside"] * (1.0 if onside_ok else 0.0)
    score += w["pass_lane"] * (1.0 if lane_ok else 0.0)
    score += w["pass_lane"] * 0.3 * max(0.0, min(1.0, (clearance - 2.0) / 3.0))
    score += w["reachability"] * (1.0 if reach_ok else 0.0)
    score += w["defender_race"] * (1.0 if race_ok else 0.0)
    score += w["progression"] * (1.0 if prog_ok else 0.0)
    score += w["progression"] * max(-0.2, min(0.5, gain_x / 10.0))
    score += w["passability"] * (1.0 if pass_ok else 0.0)
    score += w["team_shape"] * (1.0 if shape_ok else 0.0)

    return {
        "hard_pass": hard,
        "reason": ",".join(reasons) if reasons else "ok",
        "score": score,
        "components": {
            "onside_ok": onside_ok,
            "onside_margin": onside_margin,
            "lane_ok": lane_ok,
            "clearance": clearance,
            "lane_useful_any": bool(lane.get("useful_any")),
            "lane_useful_forward": bool(lane.get("useful_forward")),
            "receiver_offside": bool(lane.get("receiver_offside")),
            "reach_ok": reach_ok,
            "runner_dist": rdist,
            "runner_eta": r_eta,
            "race_ok": race_ok,
            "defender_eta": d_eta,
            "eta_margin": eta_margin,
            "prog_ok": prog_ok,
            "gain_x": gain_x,
            "pass_ok": pass_ok,
            "pass_dist": pdist,
            "shape_ok": shape_ok,
            "teammate_sep": sep,
        },
    }


def f15_valid_candidates(wm: dict) -> Dict[str, Any]:
    runner = wm["runner"]
    carrier = wm["carrier"]
    if runner is None or carrier is None:
        return []
    ideal = fr.compute_ideal_target(carrier, wm["ideal_slot"], wm["max_safe_x"])
    cands = v222.generate_v222_candidates(runner, ideal, wm["max_safe_x"])
    sel = v222.select_first_valid(
        cands,
        runner,
        carrier,
        wm["ideal_slot"],
        wm["teammates"],
        wm["opponents"],
        wm["runner_unum"],
        wm["offside_line_x"],
        evaluate_all=True,
    )
    primary = sel.get("selected")
    valid = [c for c in sel.get("candidates") or [] if c.get("valid")]
    return {
        "ideal": ideal,
        "primary": primary,
        "valid": valid,
        "all": sel.get("candidates") or [],
        "n_generated": len(cands),
        "n_valid": len(valid),
    }


def decide_variant(variant: str, f15: dict, wm: dict, gates: dict) -> Dict[str, Any]:
    primary = f15.get("primary")
    valid = f15.get("valid") or []
    if primary is None and not valid:
        return {
            "action": "REJECT_NO_USEFUL_TARGET",
            "reason": "no_f15_valid",
            "chosen_index": None,
            "chosen_pos": None,
            "eval": None,
        }

    def eval_cand(c):
        pos = tuple(c["pos"])
        ev = evaluate_target(pos, wm, gates)
        return {**ev, "f15_index": c.get("index"), "pos": pos, "radial": c.get("radial_frac"), "angle": c.get("angle_deg")}

    if variant == "G0":
        if primary is None:
            return {"action": "REJECT_NO_USEFUL_TARGET", "reason": "no_primary", "chosen_index": None, "chosen_pos": None, "eval": None}
        ev = eval_cand(primary)
        if ev["hard_pass"]:
            return {"action": "ACCEPT_PRIMARY", "reason": "primary_pass", "chosen_index": primary["index"], "chosen_pos": ev["pos"], "eval": ev}
        return {"action": "REJECT_NO_USEFUL_TARGET", "reason": ev["reason"], "chosen_index": None, "chosen_pos": None, "eval": ev}

    if variant == "G1":
        # original order among valid
        ordered = sorted(valid, key=lambda c: c["index"])
        primary_idx = primary["index"] if primary else None
        for c in ordered:
            ev = eval_cand(c)
            if ev["hard_pass"]:
                action = "ACCEPT_PRIMARY" if c["index"] == primary_idx else "SELECT_EXISTING_ALTERNATIVE"
                return {"action": action, "reason": "first_useful", "chosen_index": c["index"], "chosen_pos": ev["pos"], "eval": ev}
        # reject; keep primary eval for diagnostics
        pev = eval_cand(primary) if primary else None
        return {"action": "REJECT_NO_USEFUL_TARGET", "reason": (pev or {}).get("reason", "none_useful"), "chosen_index": None, "chosen_pos": None, "eval": pev}

    if variant == "G2":
        scored = []
        for c in valid:
            ev = eval_cand(c)
            scored.append((ev["score"], c["index"], c, ev))
        if not scored:
            return {"action": "REJECT_NO_USEFUL_TARGET", "reason": "no_valid", "chosen_index": None, "chosen_pos": None, "eval": None}
        scored.sort(key=lambda t: (-t[0], t[1]))
        best = scored[0]
        if not best[3]["hard_pass"]:
            # still require hard pass
            hard_passers = [t for t in scored if t[3]["hard_pass"]]
            if not hard_passers:
                return {"action": "REJECT_NO_USEFUL_TARGET", "reason": best[3]["reason"], "chosen_index": None, "chosen_pos": None, "eval": best[3]}
            best = hard_passers[0]
        c, ev = best[2], best[3]
        primary_idx = primary["index"] if primary else None
        action = "ACCEPT_PRIMARY" if c["index"] == primary_idx else "SELECT_EXISTING_ALTERNATIVE"
        return {"action": action, "reason": "max_score", "chosen_index": c["index"], "chosen_pos": ev["pos"], "eval": ev, "score": ev["score"]}

    raise ValueError(variant)


def historical_useful(ep, sim) -> bool:
    return bool(sim.get("target_useful"))


def main() -> int:
    FIG.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MAN.read_text())
    gates = manifest["utility_hard_gates"]
    bars = manifest["exposure_bars_pre_registered"]
    am = json.loads(AM_PATH.read_text())
    plan = load_plan(PLAN)
    led = TrialLedger(BASE / "trial_ledger", plan, RUN_ID)
    enr = led.enrolled_events()

    variants = ["G0", "G1", "G2"]
    per_trial = []
    # original baseline usefulness from frozen simulator on historical target
    baseline_rows = []

    for e in enr:
        md = resolve_match_dir(BASE, e)
        side = "right"
        if not md:
            row = {
                "trial_index": e["trial_index"],
                "arm": e["assigned_arm"],
                "missing_archive": True,
            }
            for v in variants:
                row[v] = {"action": "REJECT_NO_USEFUL_TARGET", "reason": "missing_archive"}
            per_trial.append(row)
            continue

        # side from trial logs / build_episode
        ep = build_episode_from_enroll(e, md, am)
        if ep:
            side = ep.get("side") or side
        wm = build_wm_view(md, e, side)
        f15 = f15_valid_candidates(wm) if wm.get("carrier") and wm.get("runner") else {
            "primary": None, "valid": [], "all": [], "n_generated": 0, "n_valid": 0, "ideal": None
        }

        # historical outcome EXPLORATORY later
        hist = None
        if ep and not ep.get("build_error") and ep.get("post15_ok"):
            sim = p9b.simulate_episode(ep, am, is_shadow=(e["assigned_arm"] == "CONTROL_SHADOW"))
            hist = {
                "class": sim.get("class"),
                "target_useful": sim.get("target_useful"),
                "primary_success": bool(sim.get("ANY_REAL_PASS_OPTION_CREATED")),
            }
            baseline_rows.append({"trial_index": e["trial_index"], "arm": e["assigned_arm"], **hist})

        # match historical primary to F15 index if possible
        hist_target = (float(e["target"]["x"]), float(e["target"]["y"]))
        matched_idx = None
        for c in f15.get("all") or []:
            if vdist(tuple(c["pos"]), hist_target) <= 0.40:
                matched_idx = c.get("index")
                break

        row = {
            "trial_index": e["trial_index"],
            "arm": e["assigned_arm"],
            "match_id": e.get("match_id"),
            "block_id": e.get("block_id"),
            "runner_unum": e.get("runner_unum"),
            "eligible_cycle": e.get("eligible_cycle"),
            "historical_target": hist_target,
            "historical_f15_index_approx": matched_idx,
            "missing_archive": False,
            "wm": {
                "opponents_source": wm.get("opponents_source"),
                "wm_teammates_from_dump": wm.get("wm_teammates_from_dump"),
                "snapshot_cycle": wm.get("snapshot_cycle"),
                "aos_cycle": wm.get("aos_cycle"),
                "offside_line_x": wm.get("offside_line_x"),
                "ideal_slot": wm.get("ideal_slot"),
                "n_teammates": len(wm.get("teammates") or {}),
                "n_opponents": len(wm.get("opponents") or {}),
            },
            "f15": {
                "n_generated": f15.get("n_generated"),
                "n_valid": f15.get("n_valid"),
                "primary_index": (f15.get("primary") or {}).get("index"),
            },
            "historical": hist,
        }
        for v in variants:
            d = decide_variant(v, f15, wm, gates)
            # geometric useful among accepted via lane_useful_any
            if d.get("eval"):
                d["geometric_useful"] = bool(d["eval"]["components"].get("lane_useful_any"))
                d["forward"] = bool(d["eval"]["components"].get("lane_useful_forward"))
                d["gain_x"] = d["eval"]["components"].get("gain_x")
                d["clearance"] = d["eval"]["components"].get("clearance")
                d["onside_margin"] = d["eval"]["components"].get("onside_margin")
                d["runner_eta"] = d["eval"]["components"].get("runner_eta")
                d["defender_eta"] = d["eval"]["components"].get("defender_eta")
                d["eta_margin"] = d["eval"]["components"].get("eta_margin")
                d["pass_dist"] = d["eval"]["components"].get("pass_dist")
            row[v] = d
            row["_wm"] = wm
            row["_f15"] = f15
        per_trial.append(row)

    # Summaries per variant
    hist_enroll_matches = sorted({r["match_id"] for r in per_trial if not r.get("missing_archive")})
    n_hist = sum(1 for r in per_trial if not r.get("missing_archive"))

    def summarize(v: str) -> dict:
        rows = [r for r in per_trial if not r.get("missing_archive")]
        accepts = [r for r in rows if r[v]["action"] in ("ACCEPT_PRIMARY", "SELECT_EXISTING_ALTERNATIVE")]
        rejected = [r for r in rows if r[v]["action"] == "REJECT_NO_USEFUL_TARGET"]
        replaced = [r for r in accepts if r[v]["action"] == "SELECT_EXISTING_ALTERNATIVE"]
        primary_acc = [r for r in accepts if r[v]["action"] == "ACCEPT_PRIMARY"]
        useful = [r for r in accepts if r[v].get("geometric_useful")]
        forward = [r for r in accepts if r[v].get("forward")]
        by_match = Counter(r["match_id"] for r in accepts)
        by_runner = Counter(int(r["runner_unum"]) for r in accepts)
        reject_reasons = Counter((r[v].get("reason") or "").split(",")[0] for r in rejected)
        matches_with_hist = set(r["match_id"] for r in rows)
        dry = [m for m in matches_with_hist if by_match[m] == 0]
        gains = [r[v].get("gain_x") for r in accepts if isinstance(r[v].get("gain_x"), (int, float))]
        return {
            "candidates_evaluated_mean": sum(r["f15"]["n_valid"] or 0 for r in rows) / max(1, len(rows)),
            "n_enrollments": len(rows),
            "accepted": len(accepts),
            "accept_rate": len(accepts) / max(1, len(rows)),
            "accepted_primary": len(primary_acc),
            "replaced": len(replaced),
            "rejected": len(rejected),
            "useful_fraction_among_accepted": len(useful) / max(1, len(accepts)),
            "forward_fraction_among_accepted": len(forward) / max(1, len(accepts)),
            "mean_gain_x_accepted": (sum(gains) / len(gains)) if gains else None,
            "mean_accepts_per_match": len(accepts) / max(1, len(matches_with_hist)),
            "dry_match_fraction": len(dry) / max(1, len(matches_with_hist)),
            "runner_share": {str(k): v / max(1, len(accepts)) for k, v in by_runner.items()},
            "max_match_share": (max(by_match.values()) / max(1, len(accepts))) if accepts else 0.0,
            "reject_reason_top": reject_reasons.most_common(8),
            "estimated_matches_for_30_obs_per_arm": (
                None
                if not accepts
                else (30.0 / max(1e-9, len(accepts) / max(1, len(matches_with_hist)))) * 2 / 1.0
            ),
            # crude: need 30 obs/arm; if accept rate relative to historical enrollment density
            "est_enrollments_per_match": len(accepts) / max(1, len(matches_with_hist)),
        }

    # Original V222 column: historical target usefulness on observable treated+control
    orig_obs = [b for b in baseline_rows]
    orig = {
        "n_observable": len(orig_obs),
        "useful_fraction": sum(1 for b in orig_obs if b.get("target_useful")) / max(1, len(orig_obs)),
        "treated_useful_fraction_ref": bars["reference_historical_useful_rate_treated"],
        "primary_success_fraction_exploratory": sum(1 for b in orig_obs if b.get("primary_success")) / max(1, len(orig_obs)),
        "accepted": "all_historical_enrollments_applied_or_shadowed",
        "note": "Original always consumed enrollment; usefulness ~15.6% treated.",
    }

    summaries = {v: summarize(v) for v in variants}

    # Exposure feasibility
    def passes_bars(s: dict) -> List[str]:
        fail = []
        if s["accept_rate"] < bars["min_accept_rate_among_historical_enrollments"]:
            fail.append("accept_rate")
        if s["useful_fraction_among_accepted"] < bars["min_geometric_useful_fraction_among_accepted"]:
            fail.append("useful_fraction")
        if s["mean_accepts_per_match"] < bars["min_mean_accepts_per_match_with_enrollment"]:
            fail.append("mean_accepts_per_match")
        if s["dry_match_fraction"] > bars["max_dry_match_fraction_among_matches_with_historical_enrollment"]:
            fail.append("dry_matches")
        shares = list(s["runner_share"].values())
        if shares and max(shares) > bars["runner_10_11_balance_max_share"]:
            fail.append("runner_balance")
        if s["max_match_share"] > bars["max_single_match_share_of_accepts"]:
            fail.append("match_concentration")
        return fail

    feasibility = {v: {"fail_bars": passes_bars(summaries[v]), "ok": not passes_bars(summaries[v])} for v in variants}

    # Robustness on G1/G2 accepts sample
    random.seed(manifest["robustness"]["seed"])
    rob = {}
    for v in variants:
        flips = 0
        cand_changes = 0
        n = 0
        rows = [r for r in per_trial if not r.get("missing_archive") and "_wm" in r]
        # sample up to 40
        sample = rows[:: max(1, len(rows) // 40)][:40]
        for r in sample:
            wm0 = r["_wm"]
            f15 = r["_f15"]
            base_dec = decide_variant(v, f15, wm0, gates)
            for _ in range(manifest["robustness"]["n_perturbations_per_trial"]):
                wm = json.loads(json.dumps({k: wm0[k] for k in wm0 if k not in ()}))
                # perturb opponents/runner/offside/target indirectly via wm fields
                jitter_o = manifest["robustness"]["opponent_pos_jitter_m"]
                jitter_r = manifest["robustness"]["runner_pos_jitter_m"]
                jitter_off = manifest["robustness"]["offside_jitter_m"]
                opps = {}
                for uid, p in (wm0.get("opponents") or {}).items():
                    opps[uid] = (
                        p[0] + random.uniform(-jitter_o, jitter_o),
                        p[1] + random.uniform(-jitter_o, jitter_o),
                    )
                wm["opponents"] = opps
                if wm0.get("runner"):
                    rr = wm0["runner"]
                    wm["runner"] = (
                        rr[0] + random.uniform(-jitter_r, jitter_r),
                        rr[1] + random.uniform(-jitter_r, jitter_r),
                    )
                    wm["teammates"] = dict(wm0["teammates"])
                    wm["teammates"][wm0["runner_unum"]] = wm["runner"]
                wm["offside_line_x"] = float(wm0["offside_line_x"]) + random.uniform(-jitter_off, jitter_off)
                wm["max_safe_x"] = wm["offside_line_x"] - 1.0
                # regenerate F15 under perturbed geometry
                f15p = f15_valid_candidates(wm)
                dec = decide_variant(v, f15p, wm, gates)
                n += 1
                base_acc = base_dec["action"] != "REJECT_NO_USEFUL_TARGET"
                new_acc = dec["action"] != "REJECT_NO_USEFUL_TARGET"
                if base_acc != new_acc:
                    flips += 1
                if (base_dec.get("chosen_index") != dec.get("chosen_index")) and (base_acc or new_acc):
                    cand_changes += 1
        rob[v] = {
            "n_evals": n,
            "flip_rate": flips / max(1, n),
            "candidate_change_rate": cand_changes / max(1, n),
            "flip_bar": manifest["robustness"]["max_accept_reject_flip_rate"],
            "robust_ok": (flips / max(1, n)) <= manifest["robustness"]["max_accept_reject_flip_rate"],
        }

    # WM vs RCG parity on available fields: rebuild wm with forced RCG teammates too
    parity_rows = []
    for r in [x for x in per_trial if not x.get("missing_archive") and "_wm" in x][::2][:50]:
        wm = r["_wm"]
        # Already using RCG opponents; compare decision if we drop dump teammates and use only RCG
        md = resolve_match_dir(BASE, {"block_id": r["block_id"], "match_id": r["match_id"], "possession_id": "", "trial_id": ""})
        # simpler: re-get enroll
        e = next(x for x in enr if x["trial_index"] == r["trial_index"])
        md = resolve_match_dir(BASE, e)
        side = wm["side"]
        rcg_path = find_rcg(md)
        if not rcg_path:
            continue
        frame = p9b.rcg_frame(fr.RcgIndex(rcg_path), int(e["eligible_cycle"]), side)
        if not frame:
            continue
        wm_rcg = dict(wm)
        wm_rcg["teammates"] = {int(u): tuple(p) for u, p in frame["teammates"].items()}
        wm_rcg["carrier"] = tuple(frame["teammates"][9]) if 9 in frame["teammates"] else wm["carrier"]
        ru = int(e["runner_unum"])
        wm_rcg["runner"] = tuple(frame["teammates"][ru]) if ru in frame["teammates"] else wm["runner"]
        wm_rcg["opponents"] = {int(u): tuple(p) for u, p in frame["opponents"].items()}
        wm_rcg["offside_line_x"] = float(frame.get("offside_line_x", 0))
        wm_rcg["max_safe_x"] = wm_rcg["offside_line_x"] - 1.0
        f15a = f15_valid_candidates(wm)
        f15b = f15_valid_candidates(wm_rcg)
        da = decide_variant("G1", f15a, wm, gates)
        db = decide_variant("G1", f15b, wm_rcg, gates)
        parity_rows.append(
            {
                "trial_index": r["trial_index"],
                "decision_match": da["action"] == db["action"] and da.get("chosen_index") == db.get("chosen_index"),
                "action_dump_proxy": da["action"],
                "action_rcg": db["action"],
                "offside_delta": abs(wm["offside_line_x"] - wm_rcg["offside_line_x"]),
            }
        )
    parity = {
        "n": len(parity_rows),
        "decision_parity_rate": sum(1 for p in parity_rows if p["decision_match"]) / max(1, len(parity_rows)),
        "wm_opponent_dump_complete": False,
        "opponents_source": "rcg_proxy_offline_only",
        "recommendation": "Add full perceived opponent (+ confidence/age) dumps at enrollment for prospective RCT; do not fit thresholds on RCG GT.",
        "sample": parity_rows[:20],
    }

    # EXPLORATORY historical outcomes after freeze
    exploratory = {}
    for v in variants:
        acc = [r for r in per_trial if not r.get("missing_archive") and r[v]["action"] != "REJECT_NO_USEFUL_TARGET" and r.get("historical")]
        rej = [r for r in per_trial if not r.get("missing_archive") and r[v]["action"] == "REJECT_NO_USEFUL_TARGET" and r.get("historical")]
        exploratory[v] = {
            "label": "EXPLORATORY_not_for_selection",
            "accepted_n_with_hist": len(acc),
            "accepted_primary_rate": sum(1 for r in acc if r["historical"].get("primary_success")) / max(1, len(acc)),
            "accepted_class_counts": dict(Counter(r["historical"]["class"] for r in acc)),
            "rejected_n_with_hist": len(rej),
            "rejected_primary_rate": sum(1 for r in rej if r["historical"].get("primary_success")) / max(1, len(rej)),
            "rejected_historical_successes": [
                r["trial_index"] for r in rej if r["historical"].get("primary_success")
            ][:20],
            "accepted_historical_failures_A": [
                r["trial_index"] for r in acc if r["historical"].get("class") == "A_TARGET_NOT_USEFUL"
            ][:20],
        }

    # Choose specification
    # Prefer G1 then G2 then G0 among those passing bars + robust
    verdict = "NO_ROBUST_UTILITY_RULE"
    chosen = None
    reason = []
    # Check if F15 ever has useful alts
    any_g1_replace = summaries["G1"]["replaced"] > 0
    mean_valid = sum(r["f15"]["n_valid"] or 0 for r in per_trial if not r.get("missing_archive")) / max(1, n_hist)

    for v, label in [("G1", "UTILITY_GATE_RERANK_FEASIBLE"), ("G2", "UTILITY_GATE_RERANK_FEASIBLE"), ("G0", "UTILITY_GATE_FILTER_FEASIBLE")]:
        # G1/G2 are filter+select existing; map G0 to FILTER
        ok = feasibility[v]["ok"] and rob[v]["robust_ok"]
        if v == "G0" and summaries["G0"]["accept_rate"] < 0.20:
            reason.append("G0 starvation-like accept_rate")
            continue
        if ok:
            chosen = v
            verdict = "UTILITY_GATE_FILTER_FEASIBLE" if v == "G0" else "UTILITY_GATE_RERANK_FEASIBLE"
            break
    if chosen is None:
        # Structural diagnosis: F15 valids exist but almost never jointly satisfy utility.
        if mean_valid >= 1.0 and summaries["G1"]["accept_rate"] < bars["min_accept_rate_among_historical_enrollments"]:
            verdict = "EXISTING_F15_CANDIDATES_INSUFFICIENT"
            reason.append(
                "F15 yields valid candidates (mean≈{:.2f}) but joint utility hard-pass is near-zero; "
                "lane∧race often conflicts with progression — do not relax utility to force approval.".format(mean_valid)
            )
        elif summaries["G0"]["accept_rate"] < 0.20 and summaries["G1"]["accept_rate"] < bars["min_accept_rate_among_historical_enrollments"]:
            verdict = "UTILITY_GATE_STARVATION"
        elif not rob["G1"]["robust_ok"] and not rob["G2"]["robust_ok"]:
            verdict = "NO_ROBUST_UTILITY_RULE"
        elif parity["decision_parity_rate"] < manifest["parity_bars"]["wm_vs_rcg_decision_parity_warn_below"]:
            verdict = "WORLD_MODEL_PARITY_INSUFFICIENT"
        else:
            verdict = "UTILITY_GATE_STARVATION"

    # Deterministic figure cases: 2 accepts + 2 rejects for chosen or G1
    vfig = chosen or "G1"
    acc = [r for r in per_trial if not r.get("missing_archive") and r[vfig]["action"] != "REJECT_NO_USEFUL_TARGET" and "_wm" in r]
    rej = [r for r in per_trial if not r.get("missing_archive") and r[vfig]["action"] == "REJECT_NO_USEFUL_TARGET" and "_wm" in r]
    fig_cases = []
    for label, lst in [("accept", sorted(acc, key=lambda r: r["trial_index"])[:2]), ("reject", sorted(rej, key=lambda r: r["trial_index"])[:2])]:
        for r in lst:
            wm = r["_wm"]
            path = FIG / f"{vfig}_{label}_trial{r['trial_index']}.png"
            fig, ax = plt.subplots(figsize=(6, 4))
            ax.set_xlim(-52.5, 52.5)
            ax.set_ylim(-34, 34)
            ax.set_aspect("equal")
            for p in (wm.get("opponents") or {}).values():
                ax.plot(p[0], p[1], "r.", ms=4)
            for u, p in (wm.get("teammates") or {}).items():
                ax.plot(p[0], p[1], "b.", ms=4)
            if wm.get("carrier"):
                ax.plot(wm["carrier"][0], wm["carrier"][1], "bo", ms=8)
            if wm.get("runner"):
                ax.plot(wm["runner"][0], wm["runner"][1], "go", ms=8)
            ht = r["historical_target"]
            ax.plot(ht[0], ht[1], "ks", ms=8, label="hist")
            cp = r[vfig].get("chosen_pos")
            if cp:
                ax.plot(cp[0], cp[1], "mD", ms=8, label="gate")
            ax.axvline(wm.get("offside_line_x", 0), color="orange", ls=":")
            ax.set_title(f"{vfig} {label} trial {r['trial_index']} {r[vfig]['action']}")
            fig.tight_layout()
            fig.savefig(path, dpi=110)
            plt.close(fig)
            fig_cases.append({"file": str(path.relative_to(DOC)), "trial_index": r["trial_index"], "label": label})

    # Strip heavy fields for JSON
    serial = []
    for r in per_trial:
        rr = {k: v for k, v in r.items() if not k.startswith("_")}
        serial.append(rr)

    results = {
        "original_v222": orig,
        "variants": summaries,
        "feasibility_vs_bars": feasibility,
        "chosen_variant": chosen,
        "verdict": verdict,
        "reason": reason,
        "mean_f15_valid_candidates": mean_valid,
        "n_trials": len(enr),
        "n_with_archive": n_hist,
        "comparison_table_note": "See variants.* vs original_v222.useful_fraction",
        "figures": fig_cases,
        "implementation_one_liner": (
            f"Implement utility-gate variant {chosen} as post-F15 module only (no F15/codegen/actuation changes): "
            "valid candidates in F15 order/score → ACCEPT_PRIMARY | SELECT_EXISTING_ALTERNATIVE | REJECT_NO_USEFUL_TARGET."
            if chosen
            else "Do not implement a gate on existing F15 set; design a new candidate generator under a separate manifesto."
        ),
    }
    (DOC / "OFFLINE_RESULTS.json").write_text(json.dumps({"summary": results, "trials": serial}, indent=2) + "\n")
    (DOC / "WORLD_MODEL_PARITY.json").write_text(json.dumps(parity, indent=2) + "\n")
    (DOC / "ROBUSTNESS.json").write_text(json.dumps(rob, indent=2) + "\n")
    (DOC / "exploratory_historical_audit.json").write_text(json.dumps(exploratory, indent=2) + "\n")

    print("VERDICT", verdict, "CHOSEN", chosen)
    print("G0", json.dumps(summaries["G0"], indent=2)[:500])
    print("G1", json.dumps(summaries["G1"], indent=2)[:500])
    print("G2", json.dumps(summaries["G2"], indent=2)[:500])
    print("FEAS", feasibility)
    print("ROB", {k: {a: rob[k][a] for a in ("flip_rate", "robust_ok")} for k in rob})
    print("PARITY", parity["decision_parity_rate"], "n", parity["n"])
    print("ORIG_USEFUL", orig["useful_fraction"])
    print("UTILITY_OFFLINE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
