#!/usr/bin/env python3
"""Offline joint useful-region candidate generators J0/J1/J2.

Consumes frozen OFFLINE_DESIGN_MANIFEST.json. No C++ / no matches.
RCG opponents = labeled rcg_proxy_offline_only.
"""
from __future__ import annotations

import json
import math
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))

import analyze_advanced_support_feasible_region as fr  # noqa: E402
import analyze_advanced_support_target_utility_v1 as util  # noqa: E402
import analyze_advanced_support_v222_p9_behavior as p9b  # noqa: E402
from checkpoint_v222_possession_randomized import (  # noqa: E402
    build_episode_from_enroll,
    resolve_match_dir,
)
from v222_possession_trial_ledger import TrialLedger, load_plan  # noqa: E402

DOC = ROOT / "docs/game_analysis/advanced_support_joint_generator_v1"
MAN_PATH = DOC / "OFFLINE_DESIGN_MANIFEST.json"
FIG = DOC / "figures"
ACQ_DOC = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized"
BASE = Path("/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627/acquire")
PLAN = ACQ_DOC / "RANDOMIZATION_PLAN.json"
AM_PATH = ROOT / "docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json"
RUN_ID = "v222_poss_rand_acquire_20260928_063627"
Vec = Tuple[float, float]

V_RUN = 7.0
R_MAX = 8.5
HORIZON_S = 1.5
THETA_MAX = 75.0
OFFSIDE_M = 1.0
LANE_CLR = 2.0
RACE_M = 0.20
PASS_MIN, PASS_MAX = 3.0, 28.0
SEP_MIN = 2.5


def ang_diff_deg(a: float, b: float) -> float:
    d = (a - b + 180.0) % 360.0 - 180.0
    return abs(d)


def body_dir_deg(wm: dict) -> float:
    """Proxy facing: prefer runner→carrier+forward blend; no future info."""
    runner = wm.get("runner")
    carrier = wm.get("carrier")
    if runner and carrier:
        # face somewhat toward ball/carrier support geometry, with +x bias
        dx = (carrier[0] - runner[0]) * 0.35 + 1.0
        dy = (carrier[1] - runner[1]) * 0.35
        return math.degrees(math.atan2(dy, dx))
    return 0.0


def in_field(p: Vec) -> bool:
    return abs(p[0]) <= fr.PITCH_HALF_LENGTH and abs(p[1]) <= fr.PITCH_HALF_WIDTH


def reachable(p: Vec, wm: dict) -> Tuple[bool, float, float]:
    runner = wm["runner"]
    if not runner:
        return False, 1e9, 1e9
    dist = util.vdist(runner, p)
    if dist > R_MAX:
        return False, dist, 1e9
    bdir = body_dir_deg(wm)
    adir = math.degrees(math.atan2(p[1] - runner[1], p[0] - runner[0]))
    turn = ang_diff_deg(bdir, adir)
    if turn > THETA_MAX:
        return False, dist, 1e9
    eta = dist / V_RUN + (turn / 180.0) * 0.25
    return eta <= HORIZON_S, dist, eta


def evaluate_point(p: Vec, wm: dict, am_lane: dict) -> Dict[str, Any]:
    carrier = wm["carrier"]
    runner = wm["runner"]
    opponents = wm["opponents"]
    teammates = wm["teammates"]
    offside = wm["offside_line_x"]
    ru = wm["runner_unum"]
    if not carrier or not runner:
        return {"full_pass": False, "stage": "missing_agents"}

    # invariants
    if not in_field(p):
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

    ok_r, rdist, reta = reachable(p, wm)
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
            "pass_dist": pdist,
        }

    if opponents:
        nearest = min(util.vdist(p, q) for q in opponents.values())
    else:
        nearest = 1e9
    deta = nearest / V_RUN
    race_margin = deta - reta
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
    prog_ok = gain_x >= -1.0 or (dy >= 1.0 and gain_x >= -3.0)
    if not prog_ok:
        return {
            "full_pass": False,
            "stage": "progression",
            "gain_x": gain_x,
            "clearance": clearance,
            "race_margin": race_margin,
            "runner_eta": reta,
            "onside_margin": onside_margin,
        }

    # soft interior preference baked into score keys
    return {
        "full_pass": True,
        "stage": "full_pass",
        "onside_margin": onside_margin,
        "pass_dist": pdist,
        "team_sep": sep,
        "runner_dist": rdist,
        "runner_eta": reta,
        "clearance": clearance,
        "race_margin": race_margin,
        "gain_x": gain_x,
        "lane_useful_any": bool(lane.get("useful_any")),
        "lane_useful_forward": bool(lane.get("useful_forward")),
        "forward": gain_x >= 1.5,
        "lateral": abs(gain_x) < 1.5 and dy >= 1.0,
        "backward": gain_x < -1.0,
    }


def score_key(ev: dict, gen_index: int) -> tuple:
    # prefer interior: soft already via margins in ordering
    return (
        -float(ev.get("race_margin") or 0.0),
        -float(ev.get("clearance") or 0.0),
        float(ev.get("runner_eta") or 99.0),
        -float(ev.get("gain_x") or 0.0),
        -float(ev.get("team_sep") or 0.0),
        gen_index,
    )


def generate_J0(wm: dict) -> List[Vec]:
    runner = wm["runner"]
    if not runner:
        return []
    bdir = body_dir_deg(wm)
    radials = [2.0, 3.5, 5.0, 6.5, 8.0]
    angs = [-60, -30, -15, 0, 15, 30, 60]
    out = []
    for r in radials:
        for a in angs:
            if len(out) >= 48:
                return out
            ang = math.radians(bdir + a)
            p = (runner[0] + r * math.cos(ang), runner[1] + r * math.sin(ang))
            ok, _, _ = reachable(p, wm)
            if ok and in_field(p):
                out.append(p)
    return out


def generate_J1(wm: dict) -> List[Vec]:
    carrier = wm["carrier"]
    if not carrier:
        return []
    rays = [-60, -40, -20, -10, 0, 10, 20, 40, 60]
    dists = [5, 8, 11, 14, 18, 22]
    out = []
    for a in rays:
        for d in dists:
            if len(out) >= 48:
                return out
            ang = math.radians(a)  # relative to +x attack
            p = (carrier[0] + d * math.cos(ang), carrier[1] + d * math.sin(ang))
            ok, _, _ = reachable(p, wm)
            if ok and in_field(p):
                out.append(p)
    return out


def generate_J2(wm: dict) -> List[Vec]:
    runner = wm["runner"]
    carrier = wm["carrier"]
    offside = wm["offside_line_x"]
    opponents = wm["opponents"]
    if not runner or not carrier:
        return []
    out: List[Vec] = []

    def push(p: Vec):
        if len(out) >= 48:
            return
        if in_field(p):
            out.append(p)

    # (a) offside margin line
    y0 = runner[1]
    for dy in [-12, -8, -4, 0, 4, 8, 12]:
        push((offside - 1.5, y0 + dy))
    # (b) midpoints between nearest opponents
    opps = sorted(opponents.values(), key=lambda q: util.vdist(runner, q))[:4]
    for i in range(len(opps)):
        for j in range(i + 1, len(opps)):
            mid = ((opps[i][0] + opps[j][0]) / 2.0, (opps[i][1] + opps[j][1]) / 2.0)
            push(mid)
    # (c) reach boundary arc
    bdir = body_dir_deg(wm)
    for a in [-60, -30, 0, 30, 60]:
        ang = math.radians(bdir + a)
        push((runner[0] + 7.5 * math.cos(ang), runner[1] + 7.5 * math.sin(ang)))
    # (d) forward race-ish samples
    for d in [4, 6, 8]:
        push((runner[0] + d, runner[1]))
        push((runner[0] + d * 0.7, runner[1] + 3))
        push((runner[0] + d * 0.7, runner[1] - 3))
    return out[:48]


GENERATORS = {"J0": generate_J0, "J1": generate_J1, "J2": generate_J2}


def select_from_raw(raw: List[Vec], wm: dict, am_lane: dict) -> Dict[str, Any]:
    funnel = Counter()
    full = []
    t0 = time.perf_counter()
    for i, p in enumerate(raw[:48]):
        ev = evaluate_point(p, wm, am_lane)
        funnel[ev["stage"]] += 1
        if ev.get("full_pass"):
            # interior soft: skip fragile if better exists later — still collect all
            full.append((score_key(ev, i), i, p, ev))
    elapsed_us = (time.perf_counter() - t0) * 1e6
    if not full:
        return {
            "selected": False,
            "pos": None,
            "eval": None,
            "funnel": dict(funnel),
            "n_raw": len(raw),
            "n_full": 0,
            "elapsed_us": elapsed_us,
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
        "elapsed_us": elapsed_us,
        "empty_reason": None,
    }


def f15_baseline_select(wm: dict, am_lane: dict) -> Dict[str, Any]:
    """Diagnostic: F15 primary evaluated under same joint hard gates."""
    f15 = util.f15_valid_candidates(wm)
    primary = f15.get("primary")
    if not primary:
        return {"selected": False, "n_valid": f15.get("n_valid", 0)}
    ev = evaluate_point(tuple(primary["pos"]), wm, am_lane)
    return {
        "selected": bool(ev.get("full_pass")),
        "pos": tuple(primary["pos"]) if ev.get("full_pass") else None,
        "eval": ev if ev.get("full_pass") else ev,
        "n_valid": f15.get("n_valid", 0),
        "n_raw": f15.get("n_generated", 0),
    }


def main() -> int:
    FIG.mkdir(parents=True, exist_ok=True)
    man = json.loads(MAN_PATH.read_text())
    assert man["written_before_variant_comparison"] is True
    bars = man["exposure_bars_pre_registered"]
    rob_cfg = man["robustness"]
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

    variants = ["J0", "J1", "J2"]
    rows = []
    times = {v: [] for v in variants}

    for e in enr:
        md = resolve_match_dir(BASE, e)
        if not md:
            rows.append({"trial_index": e["trial_index"], "missing_archive": True})
            continue
        ep = build_episode_from_enroll(e, md, am)
        side = (ep or {}).get("side") or "right"
        wm = util.build_wm_view(md, e, side)
        if not wm.get("carrier") or not wm.get("runner"):
            rows.append(
                {
                    "trial_index": e["trial_index"],
                    "arm": e["assigned_arm"],
                    "match_id": e.get("match_id"),
                    "missing_agents": True,
                    "wm_opponents_source": wm.get("opponents_source"),
                }
            )
            continue

        hist = None
        if ep and ep.get("post15_ok") and not ep.get("build_error"):
            sim = p9b.simulate_episode(ep, am, is_shadow=(e["assigned_arm"] == "CONTROL_SHADOW"))
            hist = {
                "class": sim.get("class"),
                "target_useful": sim.get("target_useful"),
                "primary_success": bool(sim.get("ANY_REAL_PASS_OPTION_CREATED")),
            }

        row = {
            "trial_index": e["trial_index"],
            "arm": e["assigned_arm"],
            "match_id": e.get("match_id"),
            "block_id": e.get("block_id"),
            "runner_unum": e.get("runner_unum"),
            "eligible_cycle": e.get("eligible_cycle"),
            "missing_archive": False,
            "wm_opponents_source": wm.get("opponents_source"),
            "historical": hist,
            "F15": f15_baseline_select(wm, am_lane),
        }
        row["_wm"] = wm
        for v in variants:
            raw = GENERATORS[v](wm)
            sel = select_from_raw(raw, wm, am_lane)
            times[v].append(sel["elapsed_us"])
            row[v] = {
                "selected": sel["selected"],
                "pos": sel["pos"],
                "n_raw": sel["n_raw"],
                "n_full": sel["n_full"],
                "funnel": sel["funnel"],
                "empty_reason": sel["empty_reason"],
                "elapsed_us": sel["elapsed_us"],
                "eval": {k: sel["eval"].get(k) for k in (sel["eval"] or {}) if k != "stage"} if sel["eval"] else None,
                "geometric_useful": bool((sel.get("eval") or {}).get("lane_useful_any")) if sel["selected"] else False,
            }
        rows.append(row)

    eligible = [r for r in rows if not r.get("missing_archive") and not r.get("missing_agents") and "J0" in r]
    n_el = len(eligible)
    matches = sorted({r["match_id"] for r in eligible})

    def pct(xs, q):
        if not xs:
            return None
        s = sorted(xs)
        return s[min(len(s) - 1, int(q * (len(s) - 1)))]

    def summarize(tag: str) -> dict:
        sels = [r for r in eligible if r[tag]["selected"]]
        by_match = Counter(r["match_id"] for r in sels)
        by_runner = Counter(int(r["runner_unum"]) for r in sels)
        dry = [m for m in matches if by_match[m] == 0]
        useful = [r for r in sels if r[tag].get("geometric_useful")]
        fwd = sum(1 for r in sels if (r[tag].get("eval") or {}).get("forward"))
        lat = sum(1 for r in sels if (r[tag].get("eval") or {}).get("lateral"))
        back = sum(1 for r in sels if (r[tag].get("eval") or {}).get("backward"))
        empty_reasons = Counter(r[tag].get("empty_reason") for r in eligible if not r[tag]["selected"])
        clrs = [r[tag]["eval"]["clearance"] for r in sels if r[tag].get("eval")]
        races = [r[tag]["eval"]["race_margin"] for r in sels if r[tag].get("eval")]
        etas = [r[tag]["eval"]["runner_eta"] for r in sels if r[tag].get("eval")]
        offs = [r[tag]["eval"]["onside_margin"] for r in sels if r[tag].get("eval")]
        tlist = times.get(tag) or [r[tag]["elapsed_us"] for r in eligible]
        offside_viol = sum(1 for r in sels if (r[tag].get("eval") or {}).get("onside_margin", 99) < OFFSIDE_M)
        hard_viol = 0  # by construction selected implies full_pass
        return {
            "states_evaluated": n_el,
            "non_empty_useful_region": sum(1 for r in eligible if r[tag]["n_full"] > 0),
            "non_empty_rate": sum(1 for r in eligible if r[tag]["n_full"] > 0) / max(1, n_el),
            "selected": len(sels),
            "selection_rate": len(sels) / max(1, n_el),
            "full_pass_fraction_among_raw_mean": (
                sum(r[tag]["n_full"] / max(1, r[tag]["n_raw"]) for r in eligible) / max(1, n_el)
            ),
            "candidates_raw_mean": sum(r[tag]["n_raw"] for r in eligible) / max(1, n_el),
            "candidates_full_mean": sum(r[tag]["n_full"] for r in eligible) / max(1, n_el),
            "runtime_us_p50": pct(tlist, 0.50),
            "runtime_us_p90": pct(tlist, 0.90),
            "runtime_us_p99": pct(tlist, 0.99),
            "budget_usec": man["compute_budget"]["estimated_usec_budget_per_cycle"],
            "runtime_within_budget_p90": (pct(tlist, 0.90) or 0) <= man["compute_budget"]["estimated_usec_budget_per_cycle"],
            "dry_match_fraction": len(dry) / max(1, len(matches)),
            "enrollments_per_match": len(sels) / max(1, len(matches)),
            "runner_share": {str(k): v / max(1, len(sels)) for k, v in by_runner.items()},
            "max_runner_share": max(by_runner.values()) / max(1, len(sels)) if sels else 0.0,
            "max_match_share": max(by_match.values()) / max(1, len(sels)) if sels else 0.0,
            "useful_fraction_among_selected": len(useful) / max(1, len(sels)),
            "forward_n": fwd,
            "lateral_n": lat,
            "backward_n": back,
            "mean_lane_clearance": sum(clrs) / len(clrs) if clrs else None,
            "mean_race_margin": sum(races) / len(races) if races else None,
            "mean_runner_eta": sum(etas) / len(etas) if etas else None,
            "mean_offside_margin": sum(offs) / len(offs) if offs else None,
            "offside_violations": offside_viol,
            "hard_gate_violations": hard_viol,
            "empty_reason_top": empty_reasons.most_common(8),
        }

    summaries = {v: summarize(v) for v in variants}
    f15_sels = [r for r in eligible if r["F15"].get("selected")]
    summaries["F15"] = {
        "states_evaluated": n_el,
        "selected": len(f15_sels),
        "selection_rate": len(f15_sels) / max(1, n_el),
        "note": "F15 primary under identical joint hard gates (diagnostic)",
        "mean_n_valid": sum(r["F15"].get("n_valid") or 0 for r in eligible) / max(1, n_el),
    }

    def passes(s: dict) -> List[str]:
        fail = []
        if s["selection_rate"] < bars["min_selection_rate_among_historical_eligible_states"]:
            fail.append("selection_rate")
        if s["useful_fraction_among_selected"] < bars["min_geometric_useful_fraction_among_selected"]:
            fail.append("useful_fraction")
        if s["dry_match_fraction"] > bars["max_dry_match_fraction"]:
            fail.append("dry_matches")
        if s["max_runner_share"] > bars["runner_dominant_max_share"]:
            fail.append("runner_balance")
        if s["max_match_share"] > bars["match_dominant_max_share"]:
            fail.append("match_concentration")
        if s["offside_violations"] > 0:
            fail.append("offside")
        if s["hard_gate_violations"] > 0:
            fail.append("hard_gate")
        if not s["runtime_within_budget_p90"]:
            fail.append("compute_budget")
        return fail

    feasibility = {v: {"fail": passes(summaries[v]), "ok": not passes(summaries[v])} for v in variants}

    # Robustness
    random.seed(rob_cfg["seed"])
    robustness = {}
    for v in variants:
        flips = 0
        changes = 0
        n = 0
        sample = eligible[:: max(1, len(eligible) // 35)][:35]
        for r in sample:
            wm0 = r["_wm"]
            base = select_from_raw(GENERATORS[v](wm0), wm0, am_lane)
            for _ in range(rob_cfg["n_perturbations_per_state"]):
                wm = {
                    **wm0,
                    "carrier": (
                        wm0["carrier"][0] + random.uniform(-rob_cfg["carrier_jitter_m"], rob_cfg["carrier_jitter_m"]),
                        wm0["carrier"][1] + random.uniform(-rob_cfg["carrier_jitter_m"], rob_cfg["carrier_jitter_m"]),
                    ),
                    "runner": (
                        wm0["runner"][0] + random.uniform(-rob_cfg["runner_jitter_m"], rob_cfg["runner_jitter_m"]),
                        wm0["runner"][1] + random.uniform(-rob_cfg["runner_jitter_m"], rob_cfg["runner_jitter_m"]),
                    ),
                    "offside_line_x": wm0["offside_line_x"]
                    + random.uniform(-rob_cfg["offside_jitter_m"], rob_cfg["offside_jitter_m"]),
                    "opponents": {
                        uid: (
                            p[0] + random.uniform(-rob_cfg["opponent_jitter_m"], rob_cfg["opponent_jitter_m"]),
                            p[1] + random.uniform(-rob_cfg["opponent_jitter_m"], rob_cfg["opponent_jitter_m"]),
                        )
                        for uid, p in (wm0.get("opponents") or {}).items()
                    },
                }
                wm["teammates"] = dict(wm0["teammates"])
                wm["teammates"][9] = wm["carrier"]
                wm["teammates"][wm0["runner_unum"]] = wm["runner"]
                wm["max_safe_x"] = wm["offside_line_x"] - 1.0
                dec = select_from_raw(GENERATORS[v](wm), wm, am_lane)
                n += 1
                if base["selected"] and not dec["selected"]:
                    flips += 1
                if base["selected"] and dec["selected"]:
                    if util.vdist(base["pos"], dec["pos"]) > 1.0:
                        changes += 1
        flip_rate = flips / max(1, n)
        robustness[v] = {
            "n_evals": n,
            "selected_to_empty_flip_rate": flip_rate,
            "candidate_move_rate_given_both_selected": changes / max(1, n),
            "robust_ok": flip_rate <= rob_cfg["max_selected_to_empty_flip_rate"],
        }

    # Choose variant
    verdict = "JOINT_USEFUL_REGION_TOO_RARE"
    chosen = None
    order = [
        ("J1", "JOINT_GENERATOR_LANE_SEEDED_FEASIBLE"),
        ("J0", "JOINT_GENERATOR_LATTICE_FEASIBLE"),
        ("J2", "JOINT_GENERATOR_BOUNDARY_FEASIBLE"),
    ]
    # Prefer lane-seeded if feasible (aligns with pass corridor construction)
    for v, lab in order:
        if feasibility[v]["ok"] and robustness[v]["robust_ok"]:
            chosen = v
            verdict = lab
            break
    if chosen is None:
        if any(not summaries[v]["runtime_within_budget_p90"] for v in variants) and all(
            summaries[v]["selection_rate"] < bars["min_selection_rate_among_historical_eligible_states"] for v in variants
        ):
            # budget not the binding issue if selection also fails
            pass
        if all(not robustness[v]["robust_ok"] for v in variants) and any(
            summaries[v]["selection_rate"] >= bars["min_selection_rate_among_historical_eligible_states"] for v in variants
        ):
            verdict = "ROBUSTNESS_FAILED"
        elif any(not summaries[v]["runtime_within_budget_p90"] for v in variants) and any(
            feasibility[v]["ok"] for v in variants
        ):
            verdict = "COMPUTATIONAL_BUDGET_FAILED"
        elif man["historical_data_policy"]["rcg_proxy_offline_only"] and all(
            summaries[v]["selection_rate"] < 0.10 for v in variants
        ):
            # Still declare region rare; proxy limitation noted separately
            verdict = "JOINT_USEFUL_REGION_TOO_RARE"
        else:
            verdict = "JOINT_USEFUL_REGION_TOO_RARE"

    # Exploratory historical audit AFTER choice (even if none chosen, report for best selection_rate)
    v_audit = chosen or max(variants, key=lambda v: summaries[v]["selection_rate"])
    acc = [r for r in eligible if r[v_audit]["selected"] and r.get("historical")]
    rej = [r for r in eligible if (not r[v_audit]["selected"]) and r.get("historical")]
    exploratory = {
        "label": "EXPLORATORY_not_for_selection",
        "variant_reported": v_audit,
        "accepted_primary_rate": sum(1 for r in acc if r["historical"].get("primary_success")) / max(1, len(acc)),
        "accepted_class_counts": dict(Counter(r["historical"]["class"] for r in acc)),
        "rejected_primary_rate": sum(1 for r in rej if r["historical"].get("primary_success")) / max(1, len(rej)),
        "rejected_historical_successes": [r["trial_index"] for r in rej if r["historical"].get("primary_success")][:25],
        "accepted_historical_A_failures": [
            r["trial_index"] for r in acc if r["historical"].get("class") == "A_TARGET_NOT_USEFUL"
        ][:25],
    }

    # Figures: 2 selected + 2 empty for audit variant
    fig_meta = []
    sels = [r for r in eligible if r[v_audit]["selected"]]
    empt = [r for r in eligible if not r[v_audit]["selected"]]
    for label, lst in [("selected", sels[:2]), ("empty", empt[:2])]:
        for r in lst:
            wm = r["_wm"]
            path = FIG / f"{v_audit}_{label}_trial{r['trial_index']}.png"
            fig, ax = plt.subplots(figsize=(6, 4))
            ax.set_xlim(-52.5, 52.5)
            ax.set_ylim(-34, 34)
            ax.set_aspect("equal")
            for p in (wm.get("opponents") or {}).values():
                ax.plot(p[0], p[1], "r.", ms=4)
            for p in (wm.get("teammates") or {}).values():
                ax.plot(p[0], p[1], "b.", ms=4)
            if wm.get("carrier"):
                ax.plot(*wm["carrier"], "bo", ms=8)
            if wm.get("runner"):
                ax.plot(*wm["runner"], "go", ms=8)
            if r[v_audit].get("pos"):
                ax.plot(*r[v_audit]["pos"], "mD", ms=9)
            ax.axvline(wm.get("offside_line_x", 0), color="orange", ls=":")
            ax.set_title(f"{v_audit} {label} t{r['trial_index']}")
            fig.tight_layout()
            fig.savefig(path, dpi=110)
            plt.close(fig)
            fig_meta.append({"file": str(path.relative_to(DOC)), "trial": r["trial_index"], "label": label})

    serial = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    results = {
        "verdict": verdict,
        "chosen_variant": chosen,
        "rcg_proxy_offline_only": True,
        "n_eligible_states": n_el,
        "summaries": summaries,
        "feasibility": feasibility,
        "comparison_note": "F15 column = primary under same joint gates",
        "figures": fig_meta,
        "implementation_sentence": (
            f"Implement joint generator {chosen} only after full-WM opponent logging and 100% runtime/offline parity smoke."
            if chosen
            else "Do not implement a joint generator yet: joint useful region too rare under frozen constraints on this development set (proxy opponents); next step is richer candidate geometry and mandatory full-WM dumps — not constraint relaxation."
        ),
    }

    compute_budget = {
        "manifest_budget_usec": man["compute_budget"]["estimated_usec_budget_per_cycle"],
        "observed": {v: {k: summaries[v][k] for k in ("runtime_us_p50", "runtime_us_p90", "runtime_us_p99", "runtime_within_budget_p90")} for v in variants},
        "max_raw": 48,
        "max_evaluated": 48,
    }

    (DOC / "OFFLINE_RESULTS.json").write_text(json.dumps({"summary": results, "trials": serial}, indent=2) + "\n")
    (DOC / "ROBUSTNESS.json").write_text(json.dumps(robustness, indent=2) + "\n")
    (DOC / "COMPUTE_BUDGET.json").write_text(json.dumps(compute_budget, indent=2) + "\n")
    (DOC / "exploratory_historical_audit.json").write_text(json.dumps(exploratory, indent=2) + "\n")

    print("VERDICT", verdict, "CHOSEN", chosen)
    for v in variants:
        print(v, "sel", summaries[v]["selection_rate"], "useful", summaries[v]["useful_fraction_among_selected"], "p90us", summaries[v]["runtime_us_p90"], "fail", feasibility[v]["fail"], "rob", robustness[v]["robust_ok"])
    print("F15_sel", summaries["F15"]["selection_rate"])
    print("JOINT_OFFLINE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
