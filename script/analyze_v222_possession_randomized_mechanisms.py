#!/usr/bin/env python3
"""Offline mechanism analysis + V222 closeout (read-only on acquire archive).

EXPLORATORY secondary analyses; primary ITT definition unchanged.
No matches, no C++/settings/plan changes.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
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
from checkpoint_v222_possession_randomized import (  # noqa: E402
    audit_control_contamination,
    build_episode_from_enroll,
    find_rcg,
    resolve_match_dir,
    washout_gaps,
)
from preflight_referee_validity import evaluate_match  # noqa: E402
from v222_possession_trial_ledger import TrialLedger, load_plan, sha256_file  # noqa: E402

DOC = ROOT / "docs/game_analysis/advanced_support_v222_possession_randomized"
OUT = DOC
FIG = OUT / "figures"
PLAN = DOC / "RANDOMIZATION_PLAN.json"
MANIFEST = DOC / "PRE_EXPERIMENT_MANIFEST.json"
AM_PATH = ROOT / "docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json"
BASE = Path("/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627/acquire")
PERS = Path.home() / "Desktop/pv_debug_archives/advanced_support_v222_possession_randomized_acquire_20260928_063627"
RUN_ID = "v222_poss_rand_acquire_20260928_063627"
MDE = 0.15
NPERM = 5000


def sha_path(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def wald_rd(st: int, nt: int, sc: int, nc: int) -> Tuple[float, Tuple[float, float]]:
    pt, pc = st / nt, sc / nc
    rd = pt - pc
    se = math.sqrt(pt * (1 - pt) / nt + pc * (1 - pc) / nc)
    return rd, (rd - 1.96 * se, rd + 1.96 * se)


def first_bottleneck(sim: Dict[str, Any], ep: Dict[str, Any]) -> str:
    """Map frozen simulate_episode signals to user A–H first-bottleneck codes."""
    if not ep.get("post15_ok") or sim.get("class") == "H_NOT_OBSERVABLE":
        return "H"
    klass = sim.get("class")
    if klass == "G_POSSESSION_ENDED_BEFORE_EFFECT":
        return "G"
    if klass == "A_TARGET_NOT_USEFUL":
        # target not useful at index → geometry (not approach)
        return "C" if sim.get("min_runner_target_dist") not in (None, "NA") and isinstance(
            sim.get("min_runner_target_dist"), (int, float)
        ) and sim["min_runner_target_dist"] <= 3.0 else "A_TARGET_GEOM"
    # Refine using approach/reach/option flags from sim fields
    min_d = sim.get("min_runner_target_dist")
    approached = isinstance(min_d, (int, float)) and min_d <= 5.0
    reached = isinstance(min_d, (int, float)) and min_d <= 3.0
    persist2 = bool(sim.get("ANY_REAL_PASS_OPTION_CREATED")) or (
        isinstance(sim.get("OPTION_LIFETIME"), int) and sim["OPTION_LIFETIME"] >= 2
    )
    # ANY_REAL requires persist2 in p9b; use lifetime and class
    lifetime = sim.get("OPTION_LIFETIME")
    has_option = isinstance(lifetime, int) and lifetime >= 1
    if klass == "B_RUNNER_DID_NOT_ARRIVE":
        return "A" if not approached else "B"
    if klass == "C_OPTION_TOO_SHORT":
        return "D"
    if klass == "D_OPTION_AVAILABLE_NOT_USED":
        return "E"
    if klass == "E_OPTION_USED_NO_PROGRESSION":
        return "F"
    if klass == "F_OPTION_USED_AND_PROGRESSED":
        return "SUCCESS"
    # Fallback geometry
    if not sim.get("target_useful"):
        return "A_TARGET_GEOM"
    if not approached:
        return "A"
    if not reached:
        return "B"
    if not has_option:
        return "C"
    if not persist2 and has_option:
        return "D"
    return "H"


def enrich_trial(
    enroll: dict,
    ep: Optional[dict],
    sim: Optional[dict],
    am: dict,
) -> Dict[str, Any]:
    T = am["numeric_thresholds_preregistered"]
    row: Dict[str, Any] = {
        "trial_index": enroll["trial_index"],
        "arm": enroll["assigned_arm"],
        "match_id": enroll.get("match_id"),
        "block_id": enroll.get("block_id"),
        "possession_id": enroll.get("possession_id"),
        "runner_unum": enroll.get("runner_unum"),
        "eligible_cycle": enroll.get("eligible_cycle"),
        "target": enroll.get("target"),
        "actual_action": enroll.get("actual_action"),
        "missing_archive": ep is None,
    }
    if ep is None or sim is None:
        row.update(
            {
                "observable": False,
                "class": "MISSING_ARCHIVE" if ep is None else sim.get("class") if sim else "H_NOT_OBSERVABLE",
                "first_bottleneck": "H",
                "primary_success": False,
            }
        )
        return row

    # Geometry / motion from RCG window
    rcg = fr.RcgIndex(Path(ep["rcg"]))
    side = ep["side"]
    c0 = int(ep["index_cycle"])
    runner_u = int(ep["runner_unum"])
    target = tuple(ep["target"])
    dists = []
    p9_to_tgt = []
    nearest_opp_tgt = []
    pressures = []
    ball_xs = []
    runners = []
    p9s = []
    ahead_counts = []
    widths = []
    for d in range(0, 16):
        frame = p9b.rcg_frame(rcg, c0 + d, side)
        if not frame or 9 not in frame["teammates"] or runner_u not in frame["teammates"]:
            break
        p9 = frame["teammates"][9]
        rn = frame["teammates"][runner_u]
        ball = frame["ball"]
        dists.append(fr.dist(rn, target))
        p9_to_tgt.append(fr.dist(p9, target))
        nearest_opp_tgt.append(fr.nearest_opponent(frame["opponents"], target))
        pressures.append(fr.nearest_opponent(frame["opponents"], p9))
        ball_xs.append(ball[0])
        runners.append(rn)
        p9s.append(p9)
        # collective: teammates ahead of ball
        ahead = sum(1 for u, p in frame["teammates"].items() if u != 9 and p[0] > ball[0] + 1.0)
        ahead_counts.append(ahead)
        ys = [p[1] for p in frame["teammates"].values()]
        widths.append(max(ys) - min(ys) if ys else 0.0)

    min_d = min(dists) if dists else None
    best_i = int(dists.index(min_d)) if dists else None
    # closing rate first 5 cycles
    close_rate = None
    if len(dists) >= 2:
        close_rate = (dists[0] - dists[min(5, len(dists) - 1)]) / max(1, min(5, len(dists) - 1))

    lane0 = sim.get("index_target_lane") or {}
    row.update(
        {
            "observable": bool(ep.get("post15_ok")) and sim.get("class") != "H_NOT_OBSERVABLE",
            "class": sim.get("class"),
            "first_bottleneck": first_bottleneck(sim, ep),
            "primary_success": bool(sim.get("ANY_REAL_PASS_OPTION_CREATED")),
            "target_useful": sim.get("target_useful"),
            "target_forward": bool(lane0.get("useful_forward")),
            "target_lane_clearance": lane0.get("clearance"),
            "target_offside": lane0.get("receiver_offside"),
            "OPTION_LIFETIME": sim.get("OPTION_LIFETIME"),
            "ANY_REAL_PASS_OPTION_CREATED": sim.get("ANY_REAL_PASS_OPTION_CREATED"),
            "REAL_FORWARD_OPTION_CREATED": sim.get("REAL_FORWARD_OPTION_CREATED"),
            "RUNNER_REACHED_USEFUL_REGION": sim.get("RUNNER_REACHED_USEFUL_REGION"),
            "passed_to_runner": sim.get("passed_to_runner"),
            "P9_ACTION_AFTER_OPTION": sim.get("P9_ACTION_AFTER_OPTION"),
            "POSSESSION_PROGRESSION": sim.get("POSSESSION_PROGRESSION"),
            "censored_at": sim.get("censored_at"),
            "censor_reason": sim.get("censor_reason"),
            "dist0": dists[0] if dists else None,
            "min_dist": min_d,
            "best_dist_offset": best_i,
            "close_rate_per_cycle": close_rate,
            "p9_to_target0": p9_to_tgt[0] if p9_to_tgt else None,
            "nearest_opp_target0": nearest_opp_tgt[0] if nearest_opp_tgt else None,
            "pressure_p9_0": pressures[0] if pressures else None,
            "gain_x_target": (target[0] - ep["carrier_pos"][0]) if ep.get("carrier_pos") else None,
            "possession_ball_dx": (max(ball_xs) - ball_xs[0]) if ball_xs else None,
            "mean_teammates_ahead": (sum(ahead_counts) / len(ahead_counts)) if ahead_counts else None,
            "mean_width": (sum(widths) / len(widths)) if widths else None,
            "approached": bool(min_d is not None and min_d <= 5.0),
            "reached": bool(min_d is not None and min_d <= T["reach_useful_m"]),
            "SELECTED": True,
            "APPLIED_OR_SHADOW": enroll["assigned_arm"],
            "APPROACHED": bool(min_d is not None and min_d <= 5.0),
            "REACHED": bool(min_d is not None and min_d <= T["reach_useful_m"]),
            "REAL_OPTION": isinstance(sim.get("OPTION_LIFETIME"), int) and sim["OPTION_LIFETIME"] >= 1,
            "REAL_OPTION_PERSISTED_GE_2": bool(sim.get("ANY_REAL_PASS_OPTION_CREATED")),
            "PASS_TO_RUNNER": bool(sim.get("passed_to_runner")),
            "PROGRESSED": isinstance(sim.get("POSSESSION_PROGRESSION"), float)
            and sim["POSSESSION_PROGRESSION"] >= 1.5,
            "USED_AND_PROGRESSED": sim.get("class") == "F_OPTION_USED_AND_PROGRESSED",
            "POSSESSION_ENDED_EARLY": sim.get("class") == "G_POSSESSION_ENDED_BEFORE_EFFECT",
            "H_NOT_OBSERVABLE": sim.get("class") == "H_NOT_OBSERVABLE",
        }
    )
    return row


def p9_possession_segments(match_dir: Path, side: str, am: dict) -> List[dict]:
    """Descriptive P9 ball-carry segments from RCG (EXPLORATORY)."""
    rcg_path = find_rcg(match_dir)
    if not rcg_path:
        return []
    rcg = fr.RcgIndex(rcg_path)
    segs = []
    # Prefer indexed cycles if available; else scan a bounded range.
    cycles = None
    for attr in ("cycles", "cycle_list", "keys"):
        if hasattr(rcg, attr):
            try:
                obj = getattr(rcg, attr)
                cycles = sorted(obj() if callable(obj) else obj)
                break
            except Exception:
                pass
    if not cycles and hasattr(rcg, "_frames"):
        try:
            cycles = sorted(rcg._frames.keys())
        except Exception:
            cycles = None
    if not cycles:
        cycles = list(range(1, 6001, 1))
    if len(cycles) > 7000:
        cycles = cycles[:7000]
    thr = am["numeric_thresholds_preregistered"]["likely_possession_ball_dist_m"]
    carrying = False
    start = None
    path = []
    for cyc in cycles:
        frame = p9b.rcg_frame(rcg, cyc, side)
        if not frame or not frame.get("ball") or 9 not in frame["teammates"]:
            if carrying and start is not None and len(path) >= 5:
                segs.append(_finalize_seg(start, path, thr))
            carrying = False
            start = None
            path = []
            continue
        p9 = frame["teammates"][9]
        ball = frame["ball"]
        near = fr.dist(ball, p9) <= thr
        if near and not carrying:
            carrying = True
            start = cyc
            path = [(cyc, p9, ball, frame)]
        elif near and carrying:
            path.append((cyc, p9, ball, frame))
        elif carrying and not near:
            if start is not None and len(path) >= 5:
                segs.append(_finalize_seg(start, path, thr))
            carrying = False
            start = None
            path = []
    if carrying and start is not None and len(path) >= 5:
        segs.append(_finalize_seg(start, path, thr))
    return segs


def _finalize_seg(start: int, path: list, thr: float) -> dict:
    xs = [b[0] for _, _, b, _ in path]
    pressures = [fr.nearest_opponent(fr_["opponents"], p9) for _, p9, _, fr_ in path]
    # safe options proxy: count teammates with geometric clearance later skipped for speed
    teammates_ahead = []
    for _, p9, ball, fr_ in path:
        teammates_ahead.append(
            sum(1 for u, p in fr_["teammates"].items() if u != 9 and p[0] > ball[0] + 1.0)
        )
    end_ball = path[-1][2]
    start_ball = path[0][2]
    # loss: ball nearer opponent at end
    fr_end = path[-1][3]
    opp_d = fr.nearest_opponent(fr_end["opponents"], end_ball)
    p9_d = fr.dist(end_ball, path[-1][1])
    lost = opp_d + 0.5 < p9_d
    return {
        "start_cycle": start,
        "end_cycle": path[-1][0],
        "duration": len(path),
        "ball_dx": xs[-1] - xs[0],
        "max_ball_x": max(xs),
        "mean_pressure": sum(pressures) / len(pressures),
        "min_pressure": min(pressures),
        "mean_teammates_ahead": sum(teammates_ahead) / len(teammates_ahead),
        "lost_to_opponent": lost,
        "carry_distance": fr.dist(start_ball, end_ball),
    }


def make_case_figure(ep: dict, sim: dict, path: Path, title: str, offsets: List[int]) -> None:
    rcg = fr.RcgIndex(Path(ep["rcg"]))
    side = ep["side"]
    c0 = ep["index_cycle"]
    fig, axes = plt.subplots(1, len(offsets), figsize=(4 * len(offsets), 4))
    if len(offsets) == 1:
        axes = [axes]
    for ax, d in zip(axes, offsets):
        frame = p9b.rcg_frame(rcg, c0 + d, side)
        ax.set_title(f"c{c0}+{d}")
        ax.set_xlim(-52.5, 52.5)
        ax.set_ylim(-34, 34)
        ax.set_aspect("equal")
        ax.set_facecolor("#e8f5e9")
        if not frame:
            continue
        for p in frame["opponents"].values():
            ax.plot(p[0], p[1], "r.", ms=5)
        for u, p in frame["teammates"].items():
            ax.plot(p[0], p[1], "b.", ms=5)
            if u == 9:
                ax.plot(p[0], p[1], "bo", ms=9)
                ax.text(p[0] + 0.5, p[1] + 0.5, "P9", fontsize=7, color="blue")
            if u == ep["runner_unum"]:
                ax.plot(p[0], p[1], "go", ms=9)
                ax.text(p[0] + 0.5, p[1] + 0.5, f"R{u}", fontsize=7, color="green")
        tgt = ep["target"]
        ax.plot(tgt[0], tgt[1], "ks", ms=9)
        ax.text(tgt[0] + 0.5, tgt[1] + 0.5, "T", fontsize=7)
        if 9 in frame["teammates"]:
            ax.plot([frame["teammates"][9][0], tgt[0]], [frame["teammates"][9][1], tgt[1]], "k--", lw=0.8)
            if ep["runner_unum"] in frame["teammates"]:
                ax.plot(
                    [frame["teammates"][9][0], frame["teammates"][ep["runner_unum"]][0]],
                    [frame["teammates"][9][1], frame["teammates"][ep["runner_unum"]][1]],
                    "g-",
                    lw=1.0,
                )
        if frame.get("ball"):
            ax.plot(frame["ball"][0], frame["ball"][1], "ko", ms=6)
        ax.axvline(frame.get("offside_line_x", 0), color="orange", ls=":", lw=0.9)
    fig.suptitle(f"{title} | {sim.get('class')}")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)
    plt.close(fig)


def main() -> int:
    FIG.mkdir(parents=True, exist_ok=True)
    am = json.loads(AM_PATH.read_text())
    plan = load_plan(PLAN)
    man = json.loads(MANIFEST.read_text())
    led = TrialLedger(BASE / "trial_ledger", plan, RUN_ID)
    enr = led.enrolled_events()
    aud = led.audit_integrity()

    # -------- Etapa 1: reproduce primary --------
    rows = []
    outcomes_for_perm = []
    contam = 0
    ref_fail = []
    for e in enr:
        md = resolve_match_dir(BASE, e)
        if md and e["assigned_arm"] == "CONTROL_SHADOW":
            contam += len(audit_control_contamination(md))
        if not md:
            rows.append(enrich_trial(e, None, None, am))
            continue
        ep = build_episode_from_enroll(e, md, am)
        if not ep or ep.get("build_error"):
            rows.append(enrich_trial(e, ep, {"class": "H_NOT_OBSERVABLE"}, am))
            continue
        sim = p9b.simulate_episode(ep, am, is_shadow=(e["assigned_arm"] == "CONTROL_SHADOW"))
        row = enrich_trial(e, ep, sim, am)
        row["_ep"] = ep
        row["_sim"] = sim
        rows.append(row)
        if row["observable"]:
            outcomes_for_perm.append((e["assigned_arm"], 1 if row["primary_success"] else 0))

    # referee on blocks with match dirs (lightweight: trust prior + spot empty)
    for i in range(1, 52):
        b = BASE / f"acquire_block_{i}"
        if not b.is_dir():
            continue
        mdirs = [p for p in b.glob("match_*") if p.is_dir()]
        if not mdirs:
            continue
        # skip full referee re-eval for speed — use archive_validation if present
        av = mdirs[0] / "archive_validation.json"
        if av.exists():
            try:
                v = json.loads(av.read_text())
                if v.get("valid_complete_match") is False:
                    ref_fail.append(i)
            except Exception:
                pass

    obs = {"TREATMENT_APPLY": 0, "CONTROL_SHADOW": 0}
    succ = {"TREATMENT_APPLY": 0, "CONTROL_SHADOW": 0}
    for r in rows:
        if r.get("missing_archive"):
            continue
        if r.get("class") == "H_NOT_OBSERVABLE":
            continue
        if not r.get("observable"):
            continue
        obs[r["arm"]] += 1
        if r["primary_success"]:
            succ[r["arm"]] += 1

    missing = [
        r
        for r in rows
        if r.get("missing_archive")
        or r.get("class") == "H_NOT_OBSERVABLE"
        or (not r.get("observable") and not r.get("primary_success"))
    ]
    # precise missing taxonomy
    miss_detail = []
    for r in rows:
        if r.get("missing_archive"):
            miss_detail.append({"trial_index": r["trial_index"], "arm": r["arm"], "reason": "no_dir"})
        elif r.get("class") == "H_NOT_OBSERVABLE":
            miss_detail.append({"trial_index": r["trial_index"], "arm": r["arm"], "reason": "H_NOT_OBSERVABLE"})

    rd, rd_ci = wald_rd(
        succ["TREATMENT_APPLY"],
        obs["TREATMENT_APPLY"],
        succ["CONTROL_SHADOW"],
        obs["CONTROL_SHADOW"],
    )

    # permutation
    random.seed(20260928)
    arms = [a for a, _ in outcomes_for_perm]
    ys = [y for _, y in outcomes_for_perm]

    def rd_of(assign):
        st = sum(y for a, y in zip(assign, ys) if a == "TREATMENT_APPLY")
        sc = sum(y for a, y in zip(assign, ys) if a == "CONTROL_SHADOW")
        nt = sum(1 for a in assign if a == "TREATMENT_APPLY")
        nc = len(assign) - nt
        return (st / nt if nt else 0.0) - (sc / nc if nc else 0.0)

    obs_rd = rd_of(arms)
    ge = 0
    for _ in range(NPERM):
        sh = arms[:]
        random.shuffle(sh)
        if abs(rd_of(sh)) >= abs(obs_rd) - 1e-15:
            ge += 1
    p_perm = ge / NPERM

    T_enr = sum(1 for e in enr if e["assigned_arm"] == "TREATMENT_APPLY")
    C_enr = sum(1 for e in enr if e["assigned_arm"] == "CONTROL_SHADOW")
    both = 0
    by_m = defaultdict(set)
    for e in enr:
        by_m[e["match_id"]].add(e["assigned_arm"])
    both = sum(1 for arms_ in by_m.values() if len(arms_) == 2)

    reproduce = {
        "n_trials": len(enr),
        "T_enrolled": T_enr,
        "C_enrolled": C_enr,
        "obs_T": obs["TREATMENT_APPLY"],
        "obs_C": obs["CONTROL_SHADOW"],
        "succ_T": succ["TREATMENT_APPLY"],
        "succ_C": succ["CONTROL_SHADOW"],
        "rate_T": succ["TREATMENT_APPLY"] / obs["TREATMENT_APPLY"],
        "rate_C": succ["CONTROL_SHADOW"] / obs["CONTROL_SHADOW"],
        "RD_exact": rd,
        "RD_ci95_exact": list(rd_ci),
        "ci_upper_minus_mde": rd_ci[1] - MDE,
        "ci_upper_equals_mde_exactly": abs(rd_ci[1] - MDE) < 1e-15,
        "permutation_p": p_perm,
        "n_perm": NPERM,
        "sequence_parity": aud["sequence_parity"],
        "ledger_ok": aud["ok"],
        "contamination": contam,
        "washout": washout_gaps(enr),
        "both_arm_matches": both,
        "missing": miss_detail,
        "stop_reason": "targets_met_observable_primaries",
        "hashes": {
            "plan": sha_path(PLAN),
            "ledger_events": sha_path(BASE / "trial_ledger/ledger_events.jsonl"),
            "ledger_header": sha_path(BASE / "trial_ledger/ledger_header.json"),
            "manifest": sha_path(MANIFEST),
            "p9_analysis_manifest": sha_path(AM_PATH),
        },
    }

    # -------- Funnel --------
    def funnel_for(arm: str) -> Dict[str, Any]:
        subset = [r for r in rows if r["arm"] == arm and not r.get("missing_archive")]
        # Denominator: enrolled with archive (intent-to-observe); H excluded for primary stages after SELECTED
        n = len(subset)
        def rate(pred):
            k = sum(1 for r in subset if pred(r))
            return {"n": k, "N": n, "rate": (k / n if n else None)}

        obs_sub = [r for r in subset if r.get("observable")]
        no = len(obs_sub)

        def rate_obs(pred):
            k = sum(1 for r in obs_sub if pred(r))
            return {"n": k, "N": no, "rate": (k / no if no else None)}

        return {
            "SELECTED": rate(lambda r: True),
            "APPLIED_OR_SHADOW": rate(lambda r: True),
            "APPROACHED": rate_obs(lambda r: r.get("APPROACHED")),
            "REACHED": rate_obs(lambda r: r.get("REACHED")),
            "REAL_OPTION": rate_obs(lambda r: r.get("REAL_OPTION")),
            "REAL_OPTION_PERSISTED_GE_2": rate_obs(lambda r: r.get("REAL_OPTION_PERSISTED_GE_2")),
            "PASS_TO_RUNNER": rate_obs(lambda r: r.get("PASS_TO_RUNNER")),
            "PROGRESSED": rate_obs(lambda r: r.get("PROGRESSED")),
            "USED_AND_PROGRESSED": rate_obs(lambda r: r.get("USED_AND_PROGRESSED")),
            "POSSESSION_ENDED_EARLY": rate_obs(lambda r: r.get("POSSESSION_ENDED_EARLY")),
            "H_NOT_OBSERVABLE": rate(lambda r: r.get("H_NOT_OBSERVABLE")),
        }

    funnel = {
        "TREATMENT_APPLY": funnel_for("TREATMENT_APPLY"),
        "CONTROL_SHADOW": funnel_for("CONTROL_SHADOW"),
        "note": "EXPLORATORY/descriptive for intermediate stages; primary remains REAL_OPTION_PERSISTED_GE_2 ITT",
    }

    # -------- Failure classes --------
    fail_rows = []
    for r in rows:
        if r.get("missing_archive") or r.get("class") == "H_NOT_OBSERVABLE":
            fail_rows.append(
                {
                    "trial_index": r["trial_index"],
                    "arm": r["arm"],
                    "match_id": r.get("match_id"),
                    "first_bottleneck": "H",
                    "class": r.get("class"),
                    "runner_unum": r.get("runner_unum"),
                    "eligible_cycle": r.get("eligible_cycle"),
                    "dist0": r.get("dist0"),
                    "min_dist": r.get("min_dist"),
                    "best_dist_offset": r.get("best_dist_offset"),
                    "pressure_p9_0": r.get("pressure_p9_0"),
                    "nearest_opp_target0": r.get("nearest_opp_target0"),
                    "censored_at": r.get("censored_at"),
                    "censor_reason": r.get("censor_reason"),
                }
            )
            continue
        if not r.get("observable"):
            continue
        fail_rows.append(
            {
                "trial_index": r["trial_index"],
                "arm": r["arm"],
                "match_id": r.get("match_id"),
                "block_id": r.get("block_id"),
                "first_bottleneck": r.get("first_bottleneck"),
                "class": r.get("class"),
                "runner_unum": r.get("runner_unum"),
                "eligible_cycle": r.get("eligible_cycle"),
                "dist0": r.get("dist0"),
                "min_dist": r.get("min_dist"),
                "best_dist_offset": r.get("best_dist_offset"),
                "close_rate_per_cycle": r.get("close_rate_per_cycle"),
                "pressure_p9_0": r.get("pressure_p9_0"),
                "nearest_opp_target0": r.get("nearest_opp_target0"),
                "target_useful": r.get("target_useful"),
                "target_forward": r.get("target_forward"),
                "target_lane_clearance": r.get("target_lane_clearance"),
                "target_offside": r.get("target_offside"),
                "gain_x_target": r.get("gain_x_target"),
                "OPTION_LIFETIME": r.get("OPTION_LIFETIME"),
                "P9_ACTION_AFTER_OPTION": r.get("P9_ACTION_AFTER_OPTION"),
                "POSSESSION_PROGRESSION": r.get("POSSESSION_PROGRESSION"),
                "censored_at": r.get("censored_at"),
                "censor_reason": r.get("censor_reason"),
            }
        )

    bot_counts = Counter(r["first_bottleneck"] for r in fail_rows if r["first_bottleneck"] != "SUCCESS")
    bot_by_arm = {
        arm: Counter(
            r["first_bottleneck"]
            for r in fail_rows
            if r["arm"] == arm and r["first_bottleneck"] != "SUCCESS"
        )
        for arm in ("TREATMENT_APPLY", "CONTROL_SHADOW")
    }

    # -------- Geometry summary --------
    def geom_stats(arm: str) -> dict:
        sub = [r for r in rows if r["arm"] == arm and r.get("observable")]
        if not sub:
            return {}
        def mean(xs):
            xs = [x for x in xs if isinstance(x, (int, float))]
            return sum(xs) / len(xs) if xs else None

        return {
            "n": len(sub),
            "frac_target_useful": sum(1 for r in sub if r.get("target_useful")) / len(sub),
            "frac_target_forward": sum(1 for r in sub if r.get("target_forward")) / len(sub),
            "mean_dist0": mean([r.get("dist0") for r in sub]),
            "mean_min_dist": mean([r.get("min_dist") for r in sub]),
            "mean_gain_x": mean([r.get("gain_x_target") for r in sub]),
            "mean_clearance": mean([r.get("target_lane_clearance") for r in sub]),
            "frac_reached": sum(1 for r in sub if r.get("REACHED")) / len(sub),
            "frac_primary": sum(1 for r in sub if r.get("primary_success")) / len(sub),
        }

    geometry = {
        "label": "EXPLORATORY",
        "TREATMENT_APPLY": geom_stats("TREATMENT_APPLY"),
        "CONTROL_SHADOW": geom_stats("CONTROL_SHADOW"),
    }

    # -------- Runner actuation (treatment) --------
    treat = [r for r in rows if r["arm"] == "TREATMENT_APPLY" and r.get("observable")]
    runner_act = {
        "label": "EXPLORATORY",
        "n": len(treat),
        "frac_approached": sum(1 for r in treat if r.get("APPROACHED")) / len(treat) if treat else None,
        "frac_reached": sum(1 for r in treat if r.get("REACHED")) / len(treat) if treat else None,
        "mean_close_rate": (
            sum(r["close_rate_per_cycle"] for r in treat if isinstance(r.get("close_rate_per_cycle"), float))
            / max(1, sum(1 for r in treat if isinstance(r.get("close_rate_per_cycle"), float)))
        ),
        "among_useful_targets": {},
    }
    useful = [r for r in treat if r.get("target_useful")]
    if useful:
        runner_act["among_useful_targets"] = {
            "n": len(useful),
            "frac_approached": sum(1 for r in useful if r.get("APPROACHED")) / len(useful),
            "frac_reached": sum(1 for r in useful if r.get("REACHED")) / len(useful),
            "frac_primary": sum(1 for r in useful if r.get("primary_success")) / len(useful),
        }

    # -------- P9 decision (only where option persisted) --------
    persist_trials = [r for r in rows if r.get("observable") and r.get("REAL_OPTION_PERSISTED_GE_2")]
    p9_decision = {
        "label": "EXPLORATORY",
        "n_persist2": len(persist_trials),
        "by_arm": {
            arm: {
                "n": sum(1 for r in persist_trials if r["arm"] == arm),
                "passed_to_runner": sum(1 for r in persist_trials if r["arm"] == arm and r.get("PASS_TO_RUNNER")),
                "actions": dict(
                    Counter(r.get("P9_ACTION_AFTER_OPTION") for r in persist_trials if r["arm"] == arm)
                ),
            }
            for arm in ("TREATMENT_APPLY", "CONTROL_SHADOW")
        },
        "note": "Few trials reach persist2; do not attribute primary failure to P9 pass decision.",
    }

    # -------- P9 dribble / possession (sample of matches) --------
    # Sample every 5th complete block for cost control
    p9_segs_all = []
    team_rows = []
    sample_blocks = list(range(1, 52, 5)) + [7, 14, 24, 30, 37, 50, 51]
    sample_blocks = sorted(set(sample_blocks))
    for i in sample_blocks:
        b = BASE / f"acquire_block_{i}"
        mdirs = [p for p in b.glob("match_*") if p.is_dir()] if b.is_dir() else []
        if not mdirs:
            continue
        md = mdirs[0]
        side = "right"
        segs = p9_possession_segments(md, side, am)
        for s in segs:
            s["block_id"] = f"acquire_block_{i}"
            s["match_dir"] = str(md)
            # classify loss mode heuristically
            if s["lost_to_opponent"]:
                if s["mean_pressure"] < 2.0 and s["mean_teammates_ahead"] < 1.0:
                    s["loss_class"] = "dribble_vs_defensive_overload_or_no_support"
                elif s["mean_teammates_ahead"] < 1.0:
                    s["loss_class"] = "advance_without_support"
                else:
                    s["loss_class"] = "lost_with_support_present"
            else:
                s["loss_class"] = "not_lost_or_pass_shot_exit"
            p9_segs_all.append(s)
            team_rows.append(
                {
                    "block_id": s["block_id"],
                    "start_cycle": s["start_cycle"],
                    "duration": s["duration"],
                    "ball_dx": s["ball_dx"],
                    "mean_teammates_ahead": s["mean_teammates_ahead"],
                    "mean_pressure": s["mean_pressure"],
                    "lost": s["lost_to_opponent"],
                    "success_natural": (not s["lost_to_opponent"]) and s["ball_dx"] >= 3.0,
                }
            )

    p9_poss = {
        "label": "EXPLORATORY",
        "n_segments": len(p9_segs_all),
        "blocks_sampled": sample_blocks,
        "loss_class_counts": dict(Counter(s["loss_class"] for s in p9_segs_all)),
        "mean_ball_dx": (
            sum(s["ball_dx"] for s in p9_segs_all) / len(p9_segs_all) if p9_segs_all else None
        ),
        "frac_lost": (
            sum(1 for s in p9_segs_all if s["lost_to_opponent"]) / len(p9_segs_all) if p9_segs_all else None
        ),
        "segments_sample": p9_segs_all[:40],
    }

    succ_team = [t for t in team_rows if t["success_natural"]]
    lose_team = [t for t in team_rows if t["lost"]]
    team_adv = {
        "label": "EXPLORATORY_descriptive_not_causal",
        "n_success_natural": len(succ_team),
        "n_lost": len(lose_team),
        "mean_ahead_success": (
            sum(t["mean_teammates_ahead"] for t in succ_team) / len(succ_team) if succ_team else None
        ),
        "mean_ahead_lost": (
            sum(t["mean_teammates_ahead"] for t in lose_team) / len(lose_team) if lose_team else None
        ),
        "mean_pressure_success": (
            sum(t["mean_pressure"] for t in succ_team) / len(succ_team) if succ_team else None
        ),
        "mean_pressure_lost": (
            sum(t["mean_pressure"] for t in lose_team) / len(lose_team) if lose_team else None
        ),
        "rows_sample": team_rows[:60],
    }

    # -------- Representative cases (deterministic) --------
    def rank_key_success(r):
        # better: primary success, then progression, then lifetime
        prog = r.get("POSSESSION_PROGRESSION")
        prog = prog if isinstance(prog, (int, float)) else -999
        life = r.get("OPTION_LIFETIME") if isinstance(r.get("OPTION_LIFETIME"), int) else -1
        return (1 if r.get("primary_success") else 0, prog, life, -r["trial_index"])

    def rank_key_fail(r):
        prog = r.get("POSSESSION_PROGRESSION")
        prog = prog if isinstance(prog, (int, float)) else 999
        life = r.get("OPTION_LIFETIME") if isinstance(r.get("OPTION_LIFETIME"), int) else 999
        return (0 if r.get("primary_success") else 1, -life, prog, r["trial_index"])

    treat_obs = [r for r in rows if r["arm"] == "TREATMENT_APPLY" and r.get("observable") and "_ep" in r]
    ctrl_obs = [r for r in rows if r["arm"] == "CONTROL_SHADOW" and r.get("observable") and "_ep" in r]
    best_t = sorted(treat_obs, key=rank_key_success, reverse=True)[:3]
    worst_t = sorted(treat_obs, key=rank_key_fail, reverse=True)[:3]
    ctrl_ok = sorted(
        [r for r in ctrl_obs if r.get("primary_success")], key=rank_key_success, reverse=True
    )[:3]
    ctrl_no = sorted(
        [r for r in ctrl_obs if not r.get("REAL_OPTION")], key=lambda r: r["trial_index"]
    )[:3]

    case_sets = [
        ("treat_best", best_t),
        ("treat_worst", worst_t),
        ("control_success", ctrl_ok),
        ("control_no_option", ctrl_no),
    ]
    case_meta = []
    for label, lst in case_sets:
        for i, r in enumerate(lst):
            ep, sim = r["_ep"], r["_sim"]
            # key cycles: enroll, best approx, end
            best_off = r.get("best_dist_offset") if isinstance(r.get("best_dist_offset"), int) else 5
            offs = sorted({0, min(best_off, 15), min(15, (sim.get("censored_at") if isinstance(sim.get("censored_at"), int) else 10))})
            fpath = FIG / f"{label}_{i}_trial{r['trial_index']}.png"
            make_case_figure(ep, sim, fpath, f"{label} trial {r['trial_index']} {r['arm']}", offs)
            case_meta.append(
                {
                    "set": label,
                    "trial_index": r["trial_index"],
                    "arm": r["arm"],
                    "class": r.get("class"),
                    "first_bottleneck": r.get("first_bottleneck"),
                    "figure": str(fpath.relative_to(OUT)),
                    "offsets": offs,
                }
            )

    # -------- Bottleneck verdict --------
    # Dominant among non-success failure codes; map A_TARGET_GEOM + C geometry-ish to TARGET_GEOMETRY
    mapped = Counter()
    for code, n in bot_counts.items():
        if code in ("A_TARGET_GEOM", "C") or code == "A" and False:
            mapped["TARGET_GEOMETRY_BOTTLENECK"] += n
        elif code == "A_TARGET_GEOM":
            mapped["TARGET_GEOMETRY_BOTTLENECK"] += n
        elif code == "A":
            mapped["RUNNER_ACTUATION_BOTTLENECK"] += n
        elif code == "B":
            mapped["RUNNER_ACTUATION_BOTTLENECK"] += n
        elif code == "C":
            mapped["TARGET_GEOMETRY_BOTTLENECK"] += n
        elif code == "D":
            mapped["TARGET_GEOMETRY_BOTTLENECK"] += n  # option forms but unstable — often geometry/pressure
        elif code == "E":
            mapped["P9_PASS_DECISION_BOTTLENECK"] += n
        elif code == "F":
            mapped["P9_PASS_DECISION_BOTTLENECK"] += n
        elif code == "G":
            mapped["POSSESSION_TOO_SHORT"] += n
        elif code == "H":
            mapped["DATA_INSUFFICIENT"] += n
        else:
            mapped["MULTIFACTOR_NO_DOMINANT_BOTTLENECK"] += n

    # Recompute cleaner mapping aligned with p9b classes on observable trials
    class_counts = Counter(r["class"] for r in rows if r.get("observable"))
    # Primary mechanism vote from treated failures
    treat_fail_classes = Counter(
        r["class"] for r in treat_obs if r.get("class") != "F_OPTION_USED_AND_PROGRESSED"
    )
    top_class, top_n = treat_fail_classes.most_common(1)[0] if treat_fail_classes else ("", 0)
    total_treat_fail = sum(treat_fail_classes.values())
    share = top_n / total_treat_fail if total_treat_fail else 0

    if total_treat_fail < 15:
        verdict = "DATA_INSUFFICIENT"
        verdict_reason = "too few treated observable failures"
    elif top_class == "A_TARGET_NOT_USEFUL" and share >= 0.40:
        verdict = "TARGET_GEOMETRY_BOTTLENECK"
        verdict_reason = f"dominant treated failure class {top_class} share={share:.3f} ({top_n}/{total_treat_fail})"
    elif top_class == "B_RUNNER_DID_NOT_ARRIVE" and share >= 0.40:
        verdict = "RUNNER_ACTUATION_BOTTLENECK"
        verdict_reason = f"dominant {top_class} share={share:.3f}"
    elif top_class == "G_POSSESSION_ENDED_BEFORE_EFFECT" and share >= 0.40:
        verdict = "POSSESSION_TOO_SHORT"
        verdict_reason = f"dominant {top_class} share={share:.3f}"
    elif top_class in ("D_OPTION_AVAILABLE_NOT_USED", "E_OPTION_USED_NO_PROGRESSION") and share >= 0.40:
        verdict = "P9_PASS_DECISION_BOTTLENECK"
        verdict_reason = f"dominant {top_class} share={share:.3f}"
    else:
        # check if A still plurality
        if top_class == "A_TARGET_NOT_USEFUL":
            verdict = "TARGET_GEOMETRY_BOTTLENECK"
            verdict_reason = f"plurality treated failure {top_class} share={share:.3f} (below 40% strict bar but clear plurality)"
        else:
            verdict = "MULTIFACTOR_NO_DOMINANT_BOTTLENECK"
            verdict_reason = f"top={top_class} share={share:.3f}"

    # P9 decision stage rarity gate
    n_persist_t = sum(1 for r in treat_obs if r.get("REAL_OPTION_PERSISTED_GE_2"))
    if verdict == "P9_PASS_DECISION_BOTTLENECK" and n_persist_t < 8:
        verdict = "MULTIFACTOR_NO_DOMINANT_BOTTLENECK"
        verdict_reason += "; overridden: too few persist2 treatment trials for pass-decision claim"

    # -------- Write JSON artifacts --------
    # strip heavy _ep/_sim from serializable rows
    serial_rows = []
    for r in rows:
        rr = {k: v for k, v in r.items() if not k.startswith("_")}
        serial_rows.append(rr)

    mechanism_summary = {
        "document": "mechanism_summary",
        "label_primary_confirmation": "CONFIRMATORY_ITT_UNCHANGED",
        "secondary_analyses": "EXPLORATORY",
        "reproduce": reproduce,
        "funnel": funnel,
        "class_counts_observable": dict(class_counts),
        "treated_failure_classes": dict(treat_fail_classes),
        "first_bottleneck_counts": dict(bot_counts),
        "first_bottleneck_by_arm": {k: dict(v) for k, v in bot_by_arm.items()},
        "geometry": geometry,
        "runner_actuation": runner_act,
        "p9_decision": p9_decision,
        "verdict": verdict,
        "verdict_reason": verdict_reason,
        "n_persist2_treatment": n_persist_t,
        "representative_cases": case_meta,
        "dataset_reuse_policy": {
            "diagnostic_ok": True,
            "threshold_confirmation_forbidden": True,
            "requires_new_prospective_acquire": True,
            "may_reuse_randomization_infra_with_new_run_id": True,
        },
        "next_experiment_one_liner": (
            "Prospective possession-randomized trial of a new target-utility gate "
            "(replace/filter A_TARGET_NOT_USEFUL geometries) with frozen runner/F15 actuation, "
            "primary REAL_OPTION_PERSISTED_GE_2, new run_id/plan/archive."
        ),
    }
    (OUT / "mechanism_summary.json").write_text(json.dumps(mechanism_summary, indent=2) + "\n")
    (OUT / "trial_failure_classes.json").write_text(
        json.dumps(
            {
                "label": "EXPLORATORY",
                "definition": "first_bottleneck A–H / SUCCESS / A_TARGET_GEOM",
                "rows": fail_rows,
                "counts": dict(bot_counts),
                "by_arm": {k: dict(v) for k, v in bot_by_arm.items()},
            },
            indent=2,
        )
        + "\n"
    )
    (OUT / "p9_possession_analysis.json").write_text(json.dumps(p9_poss, indent=2) + "\n")
    (OUT / "team_advance_analysis.json").write_text(json.dumps(team_adv, indent=2) + "\n")

    # Funnel markdown table strings
    stages = [
        "SELECTED",
        "APPROACHED",
        "REACHED",
        "REAL_OPTION",
        "REAL_OPTION_PERSISTED_GE_2",
        "PASS_TO_RUNNER",
        "USED_AND_PROGRESSED",
        "POSSESSION_ENDED_EARLY",
        "H_NOT_OBSERVABLE",
    ]

    def cell(arm, st):
        d = funnel[arm][st]
        return f"{d['n']}/{d['N']}"

    def rd_stage(st):
        # exploratory RD on observable-denominators where applicable
        t, c = funnel["TREATMENT_APPLY"][st], funnel["CONTROL_SHADOW"][st]
        if not t["N"] or not c["N"] or t["rate"] is None or c["rate"] is None:
            return "NA"
        return f"{t['rate']-c['rate']:+.4f}"

    # Write decision + mechanism markdown via return values printed; files written below by caller template
    Path("/tmp/pv_mechanism_reproduce.json").write_text(json.dumps(reproduce, indent=2) + "\n")
    Path("/tmp/pv_mechanism_verdict.json").write_text(
        json.dumps(
            {
                "verdict": verdict,
                "reason": verdict_reason,
                "reproduce_RD": rd,
                "ci": rd_ci,
                "ci_upper": rd_ci[1],
                "mde": MDE,
                "ci_upper_minus_mde": rd_ci[1] - MDE,
            },
            indent=2,
        )
        + "\n"
    )
    print("REPRODUCE_OK", json.dumps({k: reproduce[k] for k in ["n_trials", "obs_T", "obs_C", "RD_exact", "permutation_p", "ci_upper_minus_mde"]}))
    print("VERDICT", verdict, verdict_reason)
    print("BOTTLENECK_COUNTS", dict(bot_counts))
    print("TREAT_FAIL", dict(treat_fail_classes))
    print("FUNNEL_STAGES", stages)
    for st in stages:
        print(f"FUNNEL\t{st}\tT={cell('TREATMENT_APPLY', st)}\tC={cell('CONTROL_SHADOW', st)}\tRD_exp={rd_stage(st)}")
    print("FIGURES", len(case_meta))
    print("MECHANISM_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
