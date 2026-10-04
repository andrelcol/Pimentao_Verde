#!/usr/bin/env python3
"""Offline PRESSURE_RELIEF_CARRY evaluator on C3 NO_SUPPORT dumps (geometry only)."""
from __future__ import annotations

import json
import math
import struct
from collections import Counter
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_carry_v1"
MAN = json.loads((DOC / "OFFLINE_DESIGN_MANIFEST.json").read_text())
ARCHIVE = Path(MAN["prerequisite"]["prospective_archive"])
PITCH_HALF_L = 52.5
PITCH_HALF_W = 34.0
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


def load_nosup():
    evs = []
    for md in sorted(ARCHIVE.glob("match_slot_*/match_*")):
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
                "age": int(p.get("age_cycles") or p.get("pos_count") or 0),
            }
        )
    return out


def pressure(carrier, opps):
    if not opps:
        return 99.0
    return min(dist(carrier, o["pos"]) for o in opps)


def dangerous_opp(carrier, opps):
    if not opps:
        return None
    return min(opps, key=lambda o: dist(carrier, o["pos"]))


def shoot_priority_approx(carrier, ball, opps):
    # Approximate: deep slot with clear lane to goal center
    if carrier[0] < 25.0:
        return False
    goal = (52.5, 0.0)
    if dist(carrier, goal) > 22.0:
        return False
    # lane clearance
    for o in opps:
        # point-line distance rough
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


def safe_pass_any(carrier, ball, tms, opps):
    """Any teammate with clear short/medium pass and receiver race margin."""
    for tm in tms:
        if tm.get("unum") in (None, 9):
            continue
        d = dist(carrier, tm["pos"])
        if d < 3.0 or d > 22.0:
            continue
        # progression optional; allow back-ish only if SAFE_BACK handled elsewhere
        if tm["pos"][0] < carrier[0] - 8.0:
            continue
        # lane clear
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
        # receiver race vs nearest opp to target
        eta_tm = d / V_RUN
        eta_opp = min((dist(tm["pos"], o["pos"]) / V_RUN) for o in opps) if opps else 99.0
        if eta_opp - eta_tm >= 0.20:
            return True
    return False


def mandatory_clear_zone(carrier, opps):
    # Own box-ish and extreme pressure
    if carrier[0] > -36.0:
        return False
    return pressure(carrier, opps) < 1.8


def hard_gates(carrier, body_deg, target, opps, ball, g):
    failed = []
    # sideline / endline
    if PITCH_HALF_W - abs(target[1]) < g["sideline_margin_m_min"]:
        failed.append("sideline")
    if PITCH_HALF_L - abs(target[0]) < g["endline_margin_m_min"]:
        failed.append("endline")
    # tackle reach at target / along path
    for o in opps:
        if dist(target, o["pos"]) < g["tackle_reach_m_max"]:
            failed.append("tackle_reach")
            break
        # mid-path
        mid = ((carrier[0] + target[0]) / 2, (carrier[1] + target[1]) / 2)
        if dist(mid, o["pos"]) < g["tackle_reach_m_max"] * 0.9:
            failed.append("tackle_path")
            break
    # intercept: opp eta to target vs p9 eta
    carry_d = dist(carrier, target)
    eta_p9 = carry_d / V_RUN
    if opps:
        eta_opp = min(dist(target, o["pos"]) / V_RUN for o in opps)
        if eta_opp - eta_p9 < g["intercept_margin_s_min"]:
            failed.append("intercept")
    # ball control margin: ball near carrier now
    if dist(carrier, ball) > g["ball_control_margin_m_min"] + 0.5:
        failed.append("ball_control")
    # turn under pressure
    desired = math.degrees(math.atan2(target[1] - carrier[1], target[0] - carrier[0]))
    turn = ang_diff(desired, body_deg)
    press = pressure(carrier, opps)
    if press < g["pressure_close_m"] and turn > g["max_turn_deg_under_pressure"]:
        failed.append("turn_under_pressure")
    # regression
    if target[0] < carrier[0] - g["max_regression_x_m"]:
        failed.append("regression")
    # congestion at target
    ncong = sum(1 for o in opps if dist(target, o["pos"]) < g["congestion_radius_m"])
    if ncong > g["congestion_opp_max"]:
        failed.append("congestion")
    # approach dangerous opp
    dang = dangerous_opp(carrier, opps)
    if dang and g.get("dangerous_opp_approach_forbidden"):
        if dist(target, dang["pos"]) + 0.3 < dist(carrier, dang["pos"]):
            # only fail if closing significantly toward that opp while pressured
            if press < 4.0 and dist(target, dang["pos"]) < 3.5:
                failed.append("approach_dangerous")
    return failed, {
        "sideline_margin": PITCH_HALF_W - abs(target[1]),
        "endline_margin": PITCH_HALF_L - abs(target[0]),
        "intercept_margin_s": (eta_opp - eta_p9) if opps else 9.0,
        "turn_deg": turn,
        "pressure_now": press,
        "pressure_at_target": pressure(target, opps),
        "progress_x": target[0] - carrier[0],
        "carry_dist": carry_d,
        "congestion": ncong,
        "dangerous_dist_gain": (dist(target, dang["pos"]) - dist(carrier, dang["pos"])) if dang else 0.0,
    }


def next_pass_option(target, tms, opps):
    for tm in tms:
        if tm.get("unum") in (None, 9):
            continue
        d = dist(target, tm["pos"])
        if 3.0 <= d <= 18.0 and tm["pos"][0] >= target[0] - 2.0:
            if not opps or min(dist(tm["pos"], o["pos"]) for o in opps) > 2.0:
                return True
    return False


def score_candidate(metrics, free_space, next_pass, w):
    press_relief = metrics["pressure_at_target"] - metrics["pressure_now"]
    # higher better if pressure_at_target larger (farther)
    s = 0.0
    s += w["pressure_relief"] * press_relief
    s += w["dangerous_opp_dist_gain"] * metrics["dangerous_dist_gain"]
    s += w["free_space"] * free_space
    s += w["sideline_margin"] * min(metrics["sideline_margin"], 6.0) / 6.0
    s += w["turn_cost"] * (metrics["turn_deg"] / 90.0)
    prog = max(-MAN["hard_safety_gates"]["max_regression_x_m"], min(metrics["progress_x"], w.get("progression_cap", 4.0)))
    s += MAN["utility"]["weights"]["progression_x"] * (prog / 4.0)
    s += w["next_pass_option"] * (1.0 if next_pass else 0.0)
    s += w["ball_control"] * 1.0
    # lateral indefinite: penalize near-zero progress with large |dy|
    if abs(metrics["progress_x"]) < 0.5 and metrics["carry_dist"] > 2.5:
        s -= 1.5
    return s


def evaluate_event(ev, variant="D0"):
    g = MAN["hard_safety_gates"]
    w = MAN["utility"]["weights"]
    geom = MAN["geometry"]
    dur = MAN["duration_variants"][variant]

    carrier = parse_xy(ev["p9"]["pos"])
    body = parse_num(ev["p9"].get("body_deg")) or 0.0
    ball = parse_xy(ev["ball"]["pos"])
    opps = players(ev, "perceived_opponents_complete")
    tms = players(ev, "perceived_teammates_complete")
    fb = (ev.get("no_support") or {}).get("carrier_fallback_class")

    exclusions = []
    if not ev["p9"].get("kickable") and not ev["p9"].get("is_carrier"):
        exclusions.append("not_kickable")
    if ev.get("playmode") != "play_on":
        exclusions.append("playmode")
    if ev.get("decision") != "NO_SUPPORT_REGION":
        exclusions.append("not_no_support")
    if int(ev.get("evaluation_index_in_possession") or 0) != 0:
        exclusions.append("not_first_eval_in_possession")
    if fb == "SAFE_BACK_PASS":
        exclusions.append("safe_back_pass_preferred")
    if shoot_priority_approx(carrier, ball, opps):
        exclusions.append("priority_shoot")
    if safe_pass_any(carrier, ball, tms, opps):
        exclusions.append("priority_safe_pass")
    if mandatory_clear_zone(carrier, opps):
        exclusions.append("mandatory_clear")
    # trial window: none in shadow dumps
    # C3 already NO_SUPPORT

    dirs = geom["directions_deg_rel_attack"]
    radii = geom["radii_m"]
    # D0 uses shorter effective radius preference via dash_count projection
    dash_count = dur["dash_count"] if isinstance(dur["dash_count"], int) else 2
    power = float(dur.get("dash_power_frac") or 0.6)
    # scale max radius slightly by dash_count
    max_r = radii[-1] * (0.7 + 0.15 * dash_count) * (0.85 + 0.15 * power)

    cands = []
    for di, deg in enumerate(dirs):
        rad = math.radians(deg)
        for r in radii:
            if r > max_r + 1e-9:
                continue
            tgt = (carrier[0] + r * math.cos(rad), carrier[1] + r * math.sin(rad))
            failed, metrics = hard_gates(carrier, body, tgt, opps, ball, g)
            free_space = min((dist(tgt, o["pos"]) for o in opps), default=10.0)
            npass = next_pass_option(tgt, tms, opps)
            sc = None if failed else score_candidate(metrics, free_space, npass, w)
            kind = "lateral" if abs(deg) >= 60 else ("frontal" if abs(deg) <= 15 else "diagonal")
            cands.append(
                {
                    "dir_deg": deg,
                    "dir_index": di,
                    "radius": r,
                    "target": tgt,
                    "failed_gates": failed,
                    "safe": not failed,
                    "score": sc,
                    "metrics": metrics,
                    "kind": kind,
                    "next_pass": npass,
                    "free_space": free_space,
                }
            )

    safe = [c for c in cands if c["safe"]]
    if not safe and "at_least_one_safe_carry_corridor" not in exclusions and not exclusions:
        exclusions.append("no_safe_corridor")
    elif not safe and exclusions:
        pass
    elif not safe:
        exclusions.append("no_safe_corridor")

    selected = None
    if safe and not exclusions:
        # tie-break
        def key(c):
            m = c["metrics"]
            return (
                -(c["score"] or -1e9),
                -(m["pressure_at_target"] - m["pressure_now"]),
                -m["sideline_margin"],
                abs(c["target"][1]),
                c["dir_index"],
                c["radius"],
            )

        selected = min(safe, key=key)

    eligible = len(exclusions) == 0 and selected is not None
    return {
        "cycle": ev.get("cycle"),
        "match": ev.get("_match"),
        "possession_id": ev.get("possession_id"),
        "fallback_class": fb,
        "classification": (ev.get("selected") or {}).get("classification"),
        "exclusions": exclusions,
        "eligible": eligible,
        "n_raw": len(cands),
        "n_safe": len(safe),
        "selected": None
        if not selected
        else {
            "dir_deg": selected["dir_deg"],
            "radius": selected["radius"],
            "kind": selected["kind"],
            "target": selected["target"],
            "score": selected["score"],
            "metrics": selected["metrics"],
            "next_pass": selected["next_pass"],
            "dash_count": dash_count,
            "dash_power_frac": power,
            "lock_cycles": dur.get("lock_cycles"),
        },
        "runtime_usec_est": 40 + 3 * len(cands),  # geometric offline estimate
    }


def perturb_event(ev, rng_scale_pos, rng_scale_deg, seed):
    # deterministic pseudo-random from seed
    def rnd(i):
        x = math.sin(seed * 12.9898 + i * 78.233) * 43758.5453
        return x - math.floor(x)

    e = deepcopy(ev)
    # perturb p9 pos, ball, body, opps
    for label, idx in [("p9", 0), ("ball", 1)]:
        pos = e[label]["pos"]
        xy = parse_xy(pos)
        dx = (rnd(idx) - 0.5) * 2 * rng_scale_pos
        dy = (rnd(idx + 3) - 0.5) * 2 * rng_scale_pos
        e[label]["pos"] = [xy[0] + dx, xy[1] + dy]
    body = parse_num(e["p9"].get("body_deg")) or 0.0
    e["p9"]["body_deg"] = body + (rnd(9) - 0.5) * 2 * rng_scale_deg
    for j, o in enumerate(e.get("perceived_opponents_complete") or []):
        xy = parse_xy(o.get("pos"))
        if not xy:
            continue
        o["pos"] = [
            xy[0] + (rnd(20 + j) - 0.5) * 2 * rng_scale_pos,
            xy[1] + (rnd(40 + j) - 0.5) * 2 * rng_scale_pos,
        ]
    return e


def exploratory_hist(ev, selected):
    """Geometry-only exploratory labels — no future outcome tuning."""
    fb = (ev.get("no_support") or {}).get("carrier_fallback_class")
    if not selected:
        return {"label": "EXPLORATORY_no_safe_carry", "note": "not_for_selection"}
    kind = selected["kind"]
    return {
        "label": "EXPLORATORY_outcome_not_for_selection",
        "shadow_fallback": fb,
        "carry_kind": kind,
        "projected_progress_x": selected["metrics"]["progress_x"],
        "projected_pressure_delta": selected["metrics"]["pressure_at_target"] - selected["metrics"]["pressure_now"],
        "note": "no player_decision.jsonl in archive; historical action not observed",
    }


def summarize(rows, variant):
    elig = [r for r in rows if r["eligible"]]
    pre = [r for r in rows if "safe_back_pass_preferred" not in r["exclusions"]]
    # dry among prefilter (passed structural gates except corridor)
    structural_ok = []
    for r in rows:
        ex = set(r["exclusions"])
        if ex <= {"no_safe_corridor"}:
            structural_ok.append(r)
    dry = [r for r in structural_ok if r["n_safe"] == 0]
    kinds = Counter((r["selected"]["kind"] for r in elig if r["selected"]))
    dirs = Counter((r["selected"]["dir_deg"] for r in elig if r["selected"]))
    matches = Counter((r["match"] for r in elig))
    times = sorted(r["runtime_usec_est"] for r in rows)

    def pct(q):
        if not times:
            return None
        return times[min(len(times) - 1, int(q * (len(times) - 1)))]

    med = lambda xs: sorted(xs)[len(xs) // 2] if xs else None
    return {
        "variant": variant,
        "n_nosup": len(rows),
        "n_prefilter_excl_safe_back": len(pre),
        "eligible": len(elig),
        "candidate_available_events": sum(1 for r in rows if r["n_raw"] > 0),
        "candidate_safe_events": sum(1 for r in rows if r["n_safe"] > 0),
        "dry_among_structural": len(dry),
        "dry_rate_structural": len(dry) / max(1, len(structural_ok)),
        "kind_share": {k: v / max(1, len(elig)) for k, v in kinds.items()},
        "direction_share": {str(k): v / max(1, len(elig)) for k, v in dirs.items()},
        "max_direction_share": max(dirs.values()) / max(1, len(elig)) if dirs else 0.0,
        "max_match_share": max(matches.values()) / max(1, len(elig)) if matches else 0.0,
        "n_matches_with_eligible": len(matches),
        "median_target_dist": med([r["selected"]["metrics"]["carry_dist"] for r in elig]),
        "median_pressure_delta": med(
            [
                r["selected"]["metrics"]["pressure_at_target"] - r["selected"]["metrics"]["pressure_now"]
                for r in elig
            ]
        ),
        "median_intercept_margin_s": med([r["selected"]["metrics"]["intercept_margin_s"] for r in elig]),
        "median_sideline_margin": med([r["selected"]["metrics"]["sideline_margin"] for r in elig]),
        "median_turn_deg": med([r["selected"]["metrics"]["turn_deg"] for r in elig]),
        "median_progress_x": med([r["selected"]["metrics"]["progress_x"] for r in elig]),
        "next_pass_rate": sum(1 for r in elig if r["selected"]["next_pass"]) / max(1, len(elig)),
        "runtime_us_p50": pct(0.5),
        "runtime_us_p90": pct(0.9),
        "runtime_us_p99": pct(0.99),
        "exclusion_counts": dict(Counter(x for r in rows for x in r["exclusions"])),
        "fallback_among_eligible": dict(Counter(r["fallback_class"] for r in elig)),
    }


def robustness(evs, variant="D0_ONE_ACTION_CARRY"):
    rb = MAN["robustness_bars"]
    base_rows = [evaluate_event(e, variant) for e in evs]
    base_sel = { (e.get("cycle"), e.get("_match")): r for e, r in zip(evs, base_rows) }
    n_trials = 0
    to_empty = 0
    dir_flip = 0
    gate_flip = 0
    for i, e in enumerate(evs):
        base = base_sel[(e.get("cycle"), e.get("_match"))]
        for t in range(rb["n_trials_per_event"]):
            pe = perturb_event(e, rb["perturb_m"], rb["perturb_deg"], seed=1000 * i + t + 1)
            pr = evaluate_event(pe, variant)
            n_trials += 1
            if base["eligible"] and not pr["eligible"]:
                to_empty += 1
            if base["eligible"] and pr["eligible"]:
                if base["selected"]["dir_deg"] != pr["selected"]["dir_deg"]:
                    dir_flip += 1
            # safety gate flip: any candidate that was safe becomes unsafe or vice versa count roughly via n_safe
            if (base["n_safe"] == 0) != (pr["n_safe"] == 0):
                gate_flip += 1
    return {
        "n_trials": n_trials,
        "selected_to_empty_rate": to_empty / max(1, n_trials),
        "direction_flip_rate": dir_flip / max(1, n_trials),
        "safety_gate_flip_rate": gate_flip / max(1, n_trials),
        "bars": rb,
        "pass": (
            to_empty / max(1, n_trials) <= rb["max_selected_to_empty_rate"]
            and dir_flip / max(1, n_trials) <= rb["max_direction_flip_rate"]
            and gate_flip / max(1, n_trials) <= rb["max_safety_gate_flip_rate"]
        ),
    }


def apply_bars(summary, rob):
    eb = MAN["exposure_bars"]
    sb = MAN["safety_bars"]
    rbars = MAN["runtime_bars"]
    fails = []
    if summary["n_nosup"] < eb["min_NO_SUPPORT_events"]:
        fails.append("exposure_nosup")
    if summary["eligible"] < eb["min_carry_eligible"]:
        fails.append("exposure_eligible")
    if summary["candidate_safe_events"] < eb["min_safe_candidate_events"]:
        fails.append("exposure_safe")
    if summary["dry_rate_structural"] > eb["max_dry_rate_among_eligible_prefilter"]:
        fails.append("dry_rate")
    if summary["max_direction_share"] > eb["max_direction_share"]:
        fails.append("direction_concentration")
    if summary["max_match_share"] > eb["max_match_share_among_eligible"]:
        fails.append("match_concentration")
    if summary["n_matches_with_eligible"] < eb["min_distinct_matches"]:
        fails.append("match_count")
    if (summary["median_sideline_margin"] or 0) < sb["min_median_sideline_margin_m"]:
        fails.append("sideline_margin")
    if (summary["median_progress_x"] or 0) < -sb["max_median_regression_x_m"]:
        fails.append("regression")
    if (summary["median_intercept_margin_s"] or 0) < sb["min_median_intercept_margin_s"]:
        fails.append("intercept_margin")
    if (summary["runtime_us_p99"] or 0) > rbars["p99_usec_le"]:
        fails.append("runtime")
    if not rob.get("pass"):
        fails.append("robustness")
    return fails


def pick_verdict(summaries, rob):
    # Prefer D0 if it passes bars
    order = [
        ("D0_ONE_ACTION_CARRY", "ONE_ACTION_CARRY_FEASIBLE"),
        ("D1_SHORT_LOCKED_CARRY", "SHORT_LOCKED_CARRY_FEASIBLE"),
        ("D2_EXISTING_DRIBBLE_PRIMITIVE", "EXISTING_DRIBBLE_PRIMITIVE_FEASIBLE"),
    ]
    for vid, verd in order:
        s = summaries[vid]
        fails = apply_bars(s, rob[vid])
        if not fails:
            return verd, vid, fails
    # classify dominant failure from D0
    fails = apply_bars(summaries["D0_ONE_ACTION_CARRY"], rob["D0_ONE_ACTION_CARRY"])
    if "exposure_eligible" in fails or "exposure_safe" in fails or "dry_rate" in fails:
        return "CARRY_EXPOSURE_INSUFFICIENT", "D0_ONE_ACTION_CARRY", fails
    if "sideline_margin" in fails or "intercept_margin" in fails or "regression" in fails:
        return "CARRY_SAFETY_INSUFFICIENT", "D0_ONE_ACTION_CARRY", fails
    if "robustness" in fails:
        return "CARRY_ROBUSTNESS_FAILED", "D0_ONE_ACTION_CARRY", fails
    return "DATA_INSUFFICIENT", "D0_ONE_ACTION_CARRY", fails


def main():
    assert MAN.get("written_before_replay") is True
    evs = load_nosup()
    variants = list(MAN["duration_variants"].keys())
    all_rows = {}
    summaries = {}
    rob = {}
    for v in variants:
        rows = [evaluate_event(e, v) for e in evs]
        all_rows[v] = rows
        summaries[v] = summarize(rows, v)
        rob[v] = robustness(evs, v)

    verdict, chosen, fails = pick_verdict(summaries, rob)

    # comparison table
    table = {
        "Current": {
            "eligible": 0,
            "note": "current P9 behavior; treatment not applied",
            "fallback_shadow": dict(
                Counter((e.get("no_support") or {}).get("carrier_fallback_class") for e in evs)
            ),
        }
    }
    for v, s in summaries.items():
        table[v] = s

    exploratory = [
        {
            "cycle": r["cycle"],
            "match": r["match"],
            "fallback": r["fallback_class"],
            "eligible": r["eligible"],
            "exploratory": exploratory_hist(e, r["selected"]),
        }
        for e, r in zip(evs, all_rows[chosen])
    ]

    results = {
        "manifest_frozen_before_replay": True,
        "archive": str(ARCHIVE),
        "n_NO_SUPPORT": len(evs),
        "verdict": verdict,
        "chosen_specification": chosen,
        "bar_failures_on_chosen_path": fails,
        "comparison_table": table,
        "robustness": rob,
        "primary_outcome": MAN["primary_outcome"],
        "selected_events": [
            {
                "cycle": r["cycle"],
                "match": r["match"],
                "fallback": r["fallback_class"],
                "exclusions": r["exclusions"],
                "eligible": r["eligible"],
                "selected": r["selected"],
            }
            for r in all_rows[chosen]
            if r["eligible"]
        ],
        "exclusion_events": [
            {
                "cycle": r["cycle"],
                "match": r["match"],
                "fallback": r["fallback_class"],
                "exclusions": r["exclusions"],
                "n_safe": r["n_safe"],
            }
            for r in all_rows[chosen]
            if not r["eligible"]
        ],
        "exploratory_historical": exploratory,
        "rct_blocked": True,
        "implementation": False,
    }

    (DOC / "OFFLINE_RESULTS.json").write_text(json.dumps(results, indent=2) + "\n")
    (DOC / "ROBUSTNESS.json").write_text(json.dumps(rob, indent=2) + "\n")

    # simple deterministic maps for a few selected
    figs = DOC / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        for i, r in enumerate([x for x in all_rows[chosen] if x["eligible"]][:6]):
            ev = next(e for e in evs if e.get("cycle") == r["cycle"] and e.get("_match") == r["match"])
            carrier = parse_xy(ev["p9"]["pos"])
            opps = players(ev, "perceived_opponents_complete")
            tgt = r["selected"]["target"]
            fig, ax = plt.subplots(figsize=(6, 4))
            ax.set_xlim(-52.5, 52.5)
            ax.set_ylim(-34, 34)
            ax.set_aspect("equal")
            ax.plot([carrier[0]], [carrier[1]], "go", label="P9")
            ax.plot([tgt[0]], [tgt[1]], "b*", label="carry")
            ax.arrow(
                carrier[0],
                carrier[1],
                tgt[0] - carrier[0],
                tgt[1] - carrier[1],
                head_width=0.6,
                length_includes_head=True,
                color="blue",
            )
            if opps:
                ax.plot([o["pos"][0] for o in opps], [o["pos"][1] for o in opps], "rx", label="opp")
            ax.set_title(f"carry c{r['cycle']} {r['selected']['kind']} d={r['selected']['dir_deg']}")
            ax.legend(loc="upper right", fontsize=7)
            fig.savefig(figs / f"carry_{i}_c{r['cycle']}.png", dpi=100)
            plt.close(fig)
    except Exception as ex:
        (figs / "MAPS_SKIPPED.txt").write_text(str(ex) + "\n")

    print(
        json.dumps(
            {
                "verdict": verdict,
                "chosen": chosen,
                "eligible": summaries[chosen]["eligible"],
                "safe_events": summaries[chosen]["candidate_safe_events"],
                "dry_rate": summaries[chosen]["dry_rate_structural"],
                "fails": fails,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
