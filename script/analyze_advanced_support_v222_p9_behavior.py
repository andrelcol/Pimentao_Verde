#!/usr/bin/env python3
"""Retrospective P9 behavior study after V2.2.2 support creation.

No matches, no C++/JSON/flag changes. Manifest must exist before outcomes.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_feasible_region as fr  # noqa: E402
import analyze_advanced_support_v222_region_pocket as v222  # noqa: E402

NO = "not_observable"
V222 = "v2_2_2_region_aware_pocket"
Vec = Tuple[float, float]

MANIFEST_PATH = Path(
    "docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json"
)
OUT_DIR = Path("docs/game_analysis/advanced_support_v222_p9_behavior")


def load_manifest() -> Dict[str, Any]:
    if not MANIFEST_PATH.is_file():
        raise SystemExit(f"Missing analysis manifest (must exist before outcomes): {MANIFEST_PATH}")
    return json.loads(MANIFEST_PATH.read_text())


def thr(m: Dict[str, Any], key: str) -> float:
    return float(m["numeric_thresholds_preregistered"][key])


def as_vec(obj: Any) -> Optional[Vec]:
    if obj is None:
        return None
    if isinstance(obj, (list, tuple)) and len(obj) >= 2:
        return (float(obj[0]), float(obj[1]))
    if isinstance(obj, dict) and "x" in obj and "y" in obj:
        return (float(obj["x"]), float(obj["y"]))
    return None


def find_rcg(match_dir: Path) -> Optional[Path]:
    for base in (match_dir / "raw_match", match_dir / "logs", match_dir):
        if not base.is_dir():
            continue
        cands = list(base.glob("*.rcg")) + list(base.glob("*.rcg.gz"))
        if cands:
            return cands[0]
    return None


def load_side(match_dir: Path) -> str:
    meta = match_dir / "match_meta.jsonl"
    if meta.is_file():
        for line in meta.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("type") == "match_meta":
                s = str(r.get("side") or "right").lower()
                return "right" if s in ("right", "r") else "left"
    return "right"


def load_playon_cycles(match_dir: Path) -> set:
    out = set()
    cp = match_dir / "cycle_snapshot.jsonl"
    if not cp.is_file():
        return out
    for line in cp.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("play_mode") == "play_on" and isinstance(r.get("cycle"), int):
            out.add(int(r["cycle"]))
    return out


def archive_id_from_path(p: Path) -> str:
    for part in p.parts:
        if part.startswith("advanced_support_"):
            return part
    return p.name


def iter_support(match_dir: Path):
    sp = match_dir / "support_analysis.jsonl"
    if not sp.is_file():
        return
    for line in sp.open(encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            continue


def is_v222_selected(r: Dict[str, Any]) -> bool:
    ver = r.get("search_version") or r.get("pocket_search_version") or r.get("support_version")
    if ver != V222:
        return False
    if not r.get("pocket_search_attempted"):
        return False
    if r.get("pocket_search_result") == "selected":
        return True
    if r.get("pocket_selected"):
        return True
    idx = r.get("pocket_search_selected_index")
    return isinstance(idx, int) and idx >= 0


def primary_rejected_event(r: Dict[str, Any]) -> bool:
    if not r.get("pocket_attempted"):
        return False
    if r.get("primary_pocket_rejected_reason"):
        return True
    if r.get("pocket_rejected_reason") and not r.get("pocket_selected"):
        return True
    if r.get("pocket_search_attempted"):
        return True
    return False


def count_near(points: Dict[int, Vec], center: Vec, radius: float, exclude: Optional[int] = None) -> int:
    n = 0
    for u, p in points.items():
        if exclude is not None and u == exclude:
            continue
        if fr.dist(p, center) <= radius:
            n += 1
    return n


def segment_clearance(a: Vec, b: Vec, opponents: Dict[int, Vec]) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    best = 1e9
    for p in opponents.values():
        if L2 < 1e-12:
            d = fr.dist(a, p)
        else:
            t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
            proj = (ax + t * dx, ay + t * dy)
            d = fr.dist(proj, p)
        best = min(best, d)
    return best


def geometric_pass_lane(
    carrier: Vec,
    receiver: Vec,
    opponents: Dict[int, Vec],
    offside_line_x: float,
    m: Dict[str, Any],
) -> Dict[str, Any]:
    T = m["numeric_thresholds_preregistered"]
    dx = receiver[0] - carrier[0]
    dy = receiver[1] - carrier[1]
    dist_pass = math.hypot(dx, dy)
    if dx >= T["forward_pass_min_dx_m"]:
        direction = "forward"
    elif dx <= T["backward_max_dx_m"]:
        direction = "backward"
    else:
        direction = "lateral"
    clearance = segment_clearance(carrier, receiver, opponents)
    blocked = clearance < T["geometric_lane_min_clearance_m"]
    onside = fr.target_onside(receiver, offside_line_x)
    ahead = dx > T["ahead_x_margin_m"]
    # time proxies
    t_ball = dist_pass / max(T["ball_speed_proxy_mps"], 1e-6)
    nearest_opp = min((fr.dist(receiver, p) for p in opponents.values()), default=1e9)
    t_opp = nearest_opp / max(T["player_speed_proxy_mps"], 1e-6)
    margin = t_opp - t_ball
    recv_ok = margin >= T["geometric_lane_receiver_margin_m"]
    useful_forward = (
        direction == "forward"
        and ahead
        and not blocked
        and onside
        and recv_ok
    )
    useful_lateral = (
        direction == "lateral"
        and abs(dy) >= T["lateral_abs_dy_min_m"]
        and not blocked
        and onside
        and recv_ok
    )
    return {
        "method": "geometric_pass_lane",
        "distance": dist_pass,
        "dx": dx,
        "dy": dy,
        "direction": direction,
        "clearance": clearance,
        "blocked": blocked,
        "onside": onside,
        "ahead": ahead,
        "arrival_margin": margin,
        "useful_forward": useful_forward,
        "useful_lateral": useful_lateral,
        "useful_any": useful_forward or useful_lateral,
    }


def rcg_frame(rcg: fr.RcgIndex, cycle: int, side: str) -> Optional[Dict[str, Any]]:
    wc = rcg.get(cycle)
    if not wc:
        return None
    return wc.team_frame(side)


def likely_p9_possession(frame: Dict[str, Any], T: Dict[str, Any]) -> bool:
    ball = frame.get("ball")
    p9 = frame.get("teammates", {}).get(9)
    if not ball or not p9:
        return False
    return fr.dist(ball, p9) <= T["likely_possession_ball_dist_m"]


def run_f15(
    runner: Vec,
    carrier: Vec,
    ideal_slot: str,
    teammates: Dict[int, Vec],
    opponents: Dict[int, Vec],
    self_unum: int,
    offside: float,
    max_safe: float,
) -> Dict[str, Any]:
    ideal = fr.compute_ideal_target(carrier, ideal_slot, max_safe)
    cands = v222.generate_v222_candidates(runner, ideal, max_safe)
    sel = v222.select_first_valid(
        cands,
        runner,
        carrier,
        ideal_slot,
        teammates,
        opponents,
        self_unum,
        offside,
        evaluate_all=False,
    )
    return {"ideal": ideal, "candidates": cands, "selection": sel}


def collect_match_dirs(archive: Path) -> List[Path]:
    out = []
    for p in archive.rglob("support_analysis.jsonl"):
        if "invalid_" in str(p):
            continue
        md = p.parent
        if (md / "match_meta.jsonl").is_file():
            out.append(md)
    return sorted(set(out))


def extract_treated(archives: Dict[str, str], m: Dict[str, Any]) -> List[Dict[str, Any]]:
    T = m["numeric_thresholds_preregistered"]
    episodes = {}
    for aid, apath in archives.items():
        if aid in ("feasible_region",):
            continue
        root = Path(apath)
        if not root.is_dir():
            continue
        for md in collect_match_dirs(root):
            # only experiment arms for treated (V222 on)
            arm = "experiment" if "/experiment/" in str(md) or md.parent.name == "experiment" else (
                "control" if "/control/" in str(md) or md.parent.name == "control" else "unknown"
            )
            if arm != "experiment":
                continue
            side = load_side(md)
            playon = load_playon_cycles(md)
            rcg_path = find_rcg(md)
            if not rcg_path:
                continue
            rcg = fr.RcgIndex(rcg_path)
            for r in iter_support(md):
                if r.get("type") != "advanced_offensive_support":
                    continue
                if not is_v222_selected(r):
                    continue
                if not r.get("assignment_created"):
                    continue
                if r.get("carrier_unum") != 9:
                    continue
                cyc = r.get("cycle")
                if not isinstance(cyc, int):
                    continue
                runner_u = r.get("player_unum")
                if not isinstance(runner_u, int):
                    continue
                key = f"{aid}|{md.name}|{runner_u}|{cyc}"
                if key in episodes:
                    continue
                # PlayOn
                if playon and cyc not in playon:
                    # allow if cycle_snapshot sparse
                    pass
                frame = rcg_frame(rcg, cyc, side)
                if not frame:
                    continue
                if not likely_p9_possession(frame, T):
                    # still keep but mark possession_gate
                    poss_ok = False
                else:
                    poss_ok = True
                # need 15 cycles forward in RCG
                post_ok = all(rcg.get(cyc + d) is not None for d in range(1, 16))
                target = as_vec(r.get("assigned_target") or r.get("pocket_target"))
                runner = as_vec(r.get("player_pos")) or frame["teammates"].get(runner_u)
                carrier = as_vec(r.get("carrier_pos")) or frame["teammates"].get(9)
                if not target or not runner or not carrier:
                    continue
                episodes[key] = {
                    "key": key,
                    "archive_id": aid,
                    "match_id": md.name,
                    "match_dir": str(md),
                    "arm": arm,
                    "side": side,
                    "runner_unum": runner_u,
                    "carrier_unum": 9,
                    "index_cycle": cyc,
                    "ideal_slot": r.get("ideal_slot") or r.get("pocket_origin_slot"),
                    "radial": r.get("pocket_search_selected_radial"),
                    "angle": r.get("pocket_search_selected_angle_deg"),
                    "selected_index": r.get("pocket_search_selected_index"),
                    "target": target,
                    "runner_pos": runner,
                    "carrier_pos": carrier,
                    "ball_pos": frame.get("ball"),
                    "offside_line_x": frame.get("offside_line_x"),
                    "max_safe_x": frame.get("max_safe_x"),
                    "teammates": {str(k): v for k, v in frame["teammates"].items()},
                    "opponents": {str(k): v for k, v in frame["opponents"].items()},
                    "possession_ok": poss_ok,
                    "post15_ok": post_ok,
                    "rcg": str(rcg_path),
                    "support_event": {
                        k: r.get(k)
                        for k in (
                            "search_version",
                            "primary_pocket_rejected_reason",
                            "ideal_slot_rejected_reason",
                            "assignment_created",
                            "pocket_search_candidates_tested_until_selection",
                        )
                    },
                }
    return list(episodes.values())


def extract_shadow_controls(archives: Dict[str, str], m: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Control-arm states where F15 would select; geometric counterfactual only."""
    T = m["numeric_thresholds_preregistered"]
    out = []
    seen = set()
    for aid, apath in archives.items():
        root = Path(apath)
        if not root.is_dir():
            continue
        for md in collect_match_dirs(root):
            arm = "control" if "/control/" in str(md) or md.parent.name == "control" else (
                "experiment" if "/experiment/" in str(md) or md.parent.name == "experiment" else "other"
            )
            # shadow from V222-off arms primarily; also acquire (no V222)
            if arm == "experiment":
                continue
            side = load_side(md)
            rcg_path = find_rcg(md)
            if not rcg_path:
                continue
            rcg = fr.RcgIndex(rcg_path)
            for r in iter_support(md):
                if r.get("type") != "advanced_offensive_support":
                    continue
                if r.get("carrier_unum") != 9:
                    continue
                if not primary_rejected_event(r):
                    continue
                # skip if V222 already ran (should not on control)
                if is_v222_selected(r):
                    continue
                cyc = r.get("cycle")
                runner_u = r.get("player_unum")
                if not isinstance(cyc, int) or not isinstance(runner_u, int):
                    continue
                key = f"shadow|{aid}|{md.name}|{runner_u}|{cyc}"
                if key in seen:
                    continue
                frame = rcg_frame(rcg, cyc, side)
                if not frame or not likely_p9_possession(frame, T):
                    continue
                runner = as_vec(r.get("player_pos")) or frame["teammates"].get(runner_u)
                carrier = as_vec(r.get("carrier_pos")) or frame["teammates"].get(9)
                if not runner or not carrier:
                    continue
                ideal_slot = r.get("ideal_slot") or "same_side_half_space_ahead"
                f15 = run_f15(
                    runner,
                    carrier,
                    ideal_slot,
                    frame["teammates"],
                    frame["opponents"],
                    runner_u,
                    frame["offside_line_x"],
                    frame["max_safe_x"],
                )
                sel = f15["selection"]["selected"]
                if not sel:
                    continue
                seen.add(key)
                out.append(
                    {
                        "key": key,
                        "archive_id": aid,
                        "match_id": md.name,
                        "match_dir": str(md),
                        "arm": arm or "control",
                        "side": side,
                        "runner_unum": runner_u,
                        "carrier_unum": 9,
                        "index_cycle": cyc,
                        "ideal_slot": ideal_slot,
                        "radial": sel.get("radial_frac"),
                        "angle": sel.get("angle_deg"),
                        "selected_index": sel.get("index"),
                        "target": tuple(sel["pos"]),
                        "runner_pos": runner,
                        "carrier_pos": carrier,
                        "ball_pos": frame.get("ball"),
                        "offside_line_x": frame.get("offside_line_x"),
                        "max_safe_x": frame.get("max_safe_x"),
                        "teammates": {str(k): v for k, v in frame["teammates"].items()},
                        "opponents": {str(k): v for k, v in frame["opponents"].items()},
                        "possession_ok": True,
                        "post15_ok": all(rcg.get(cyc + d) is not None for d in range(1, 16)),
                        "rcg": str(rcg_path),
                        "shadow": True,
                    }
                )
    return out


def parity_check(treated: List[Dict[str, Any]], m: Dict[str, Any]) -> Dict[str, Any]:
    """Two layers:
    - generation_parity: runtime (radial,angle) regenerates runtime target
    - selection_parity: offline first-valid on RCG world matches runtime (shadow gate)
    """
    T = m["numeric_thresholds_preregistered"]
    gen_n = gen_ok = 0
    sel_n = sel_ok = 0
    details = []
    for ep in treated:
        runner = tuple(ep["runner_pos"])
        carrier = tuple(ep["carrier_pos"])
        runtime_pos = tuple(ep["target"])
        # --- generation parity (same inputs as runtime polar formula) ---
        ideal = fr.compute_ideal_target(
            carrier, ep["ideal_slot"] or "same_side_half_space_ahead", float(ep["max_safe_x"])
        )
        cands = v222.generate_v222_candidates(runner, ideal, float(ep["max_safe_x"]))
        gen_n += 1
        gen_match = False
        idx = ep.get("selected_index")
        if isinstance(idx, int) and 0 <= idx < len(cands):
            gen_match = fr.dist(cands[idx]["pos"], runtime_pos) <= T["parity_pos_tol_m"]
        if not gen_match and ep.get("radial") is not None and ep.get("angle") is not None:
            # find by params
            for c in cands:
                if abs(c["radial_frac"] - float(ep["radial"])) < 1e-9 and abs(
                    c["angle_deg"] - float(ep["angle"])
                ) < 1e-9:
                    gen_match = fr.dist(c["pos"], runtime_pos) <= T["parity_pos_tol_m"]
                    break
        if gen_match:
            gen_ok += 1

        # --- selection parity (RCG world first-valid) ---
        teammates = {int(k): tuple(v) for k, v in ep["teammates"].items()}
        opponents = {int(k): tuple(v) for k, v in ep["opponents"].items()}
        f15 = run_f15(
            runner,
            carrier,
            ep["ideal_slot"] or "same_side_half_space_ahead",
            teammates,
            opponents,
            ep["runner_unum"],
            float(ep["offside_line_x"]),
            float(ep["max_safe_x"]),
        )
        sel = f15["selection"]["selected"]
        sel_n += 1
        if not sel:
            details.append({"key": ep["key"], "gen_ok": gen_match, "sel_ok": False, "reason": "offline_no_select"})
            continue
        offline_pos = tuple(sel["pos"])
        d = fr.dist(offline_pos, runtime_pos)
        same_params = (
            abs(float(sel.get("radial_frac", -1)) - float(ep.get("radial") or -999)) < 1e-6
            and abs(float(sel.get("angle_deg", -999)) - float(ep.get("angle") or -9999)) < 1e-6
        )
        sel_match = d <= T["parity_pos_tol_m"] or same_params
        if sel_match:
            sel_ok += 1
        details.append(
            {
                "key": ep["key"],
                "gen_ok": gen_match,
                "sel_ok": sel_match,
                "dist": d,
                "runtime": runtime_pos,
                "offline": offline_pos,
                "offline_index": sel.get("index"),
                "runtime_index": ep.get("selected_index"),
            }
        )
    gen_rate = (gen_ok / gen_n) if gen_n else 0.0
    sel_rate = (sel_ok / sel_n) if sel_n else 0.0
    return {
        "generation": {"n": gen_n, "ok": gen_ok, "rate": gen_rate},
        "selection": {"n": sel_n, "ok": sel_ok, "rate": sel_rate},
        "n": sel_n,
        "ok": sel_ok,
        "rate": sel_rate,
        "pass": sel_rate >= m["parity_gate"]["min_rate"],
        "generation_pass": gen_rate >= m["parity_gate"]["min_rate"],
        "details": details,
        "note": "selection_parity uses RCG world; mismatches expected when runtime WorldModel differs from RCG",
    }


def covariates(ep: Dict[str, Any]) -> Dict[str, float]:
    carrier = tuple(ep["carrier_pos"])
    runner = tuple(ep["runner_pos"])
    target = tuple(ep["target"])
    ball = tuple(ep["ball_pos"]) if ep.get("ball_pos") else carrier
    opps = {int(k): tuple(v) for k, v in ep["opponents"].items()}
    tms = {int(k): tuple(v) for k, v in ep["teammates"].items()}
    slot = ep.get("ideal_slot") or ""
    slot_code = {"same_side_half_space_ahead": 0, "central_ahead": 1, "opposite_half_space_ahead": 2}.get(slot, 3)
    return {
        "carrier_x": carrier[0],
        "carrier_abs_y": abs(carrier[1]),
        "ball_x": ball[0],
        "ball_abs_y": abs(ball[1]),
        "runner_unum": float(ep["runner_unum"]),
        "runner_x": runner[0],
        "runner_abs_y": abs(runner[1]),
        "runner_carrier_dist": fr.dist(runner, carrier),
        "target_dist": fr.dist(runner, target),
        "nearest_opp_carrier": fr.nearest_opponent(opps, carrier),
        "nearest_opp_target": fr.nearest_opponent(opps, target),
        "opp_count_5": float(count_near(opps, carrier, 5.0)),
        "opp_count_8": float(count_near(opps, carrier, 8.0)),
        "opp_count_12": float(count_near(opps, carrier, 12.0)),
        "tm_count_5": float(count_near(tms, carrier, 5.0, exclude=9)),
        "tm_count_8": float(count_near(tms, carrier, 8.0, exclude=9)),
        "tm_count_12": float(count_near(tms, carrier, 12.0, exclude=9)),
        "offside_line_x": float(ep.get("offside_line_x") or 0),
        "slot_origin_code": float(slot_code),
        "possession_age": 0.0,
        "existing_forward_options": 0.0,
        "existing_lateral_options": 0.0,
        "score_diff": 0.0,
        "game_time_bucket": float(ep["index_cycle"] // 1000),
    }


def standardize(rows: List[Dict[str, float]], keys: List[str]) -> Tuple[List[List[float]], Dict[str, Tuple[float, float]]]:
    stats = {}
    for k in keys:
        xs = [r[k] for r in rows]
        med = statistics.median(xs) if xs else 0.0
        mad = statistics.median([abs(x - med) for x in xs]) if xs else 1.0
        scale = 1.4826 * mad if mad > 1e-9 else (statistics.pstdev(xs) if len(xs) > 1 and statistics.pstdev(xs) > 1e-9 else 1.0)
        stats[k] = (med, scale)
    mat = []
    for r in rows:
        mat.append([(r[k] - stats[k][0]) / stats[k][1] for k in keys])
    return mat, stats


def match_nn(
    treated: List[Dict[str, Any]],
    controls: List[Dict[str, Any]],
    m: Dict[str, Any],
    *,
    replacement: bool = False,
) -> Dict[str, Any]:
    keys = list(m["matching"]["variables"])
    caliper = float(m["matching"]["caliper_euclidean_on_standardized"])
    t_cov = [covariates(e) for e in treated]
    c_cov = [covariates(e) for e in controls]
    all_cov = t_cov + c_cov
    mat, _ = standardize(all_cov, keys)
    t_mat = mat[: len(treated)]
    c_mat = mat[len(treated) :]
    used = set()
    pairs = []
    unmatched = []
    for i, te in enumerate(treated):
        best_j, best_d = None, 1e18
        for j, ce in enumerate(controls):
            if not replacement and j in used:
                continue
            if m["matching"]["prefer_same_runner_unum"] and te["runner_unum"] != ce["runner_unum"]:
                # soft preference: add penalty rather than hard skip
                pass
            d = math.sqrt(sum((a - b) ** 2 for a, b in zip(t_mat[i], c_mat[j])))
            if m["matching"]["prefer_same_runner_unum"] and te["runner_unum"] != ce["runner_unum"]:
                d += 0.75
            if m["matching"]["prefer_same_slot_origin"] and (te.get("ideal_slot") != ce.get("ideal_slot")):
                d += 0.5
            if d < best_d:
                best_d, best_j = d, j
        if best_j is None or best_d > caliper:
            unmatched.append(te["key"])
            continue
        if not replacement:
            used.add(best_j)
        pairs.append(
            {
                "treated_key": te["key"],
                "control_key": controls[best_j]["key"],
                "distance": best_d,
                "treated_runner": te["runner_unum"],
                "control_runner": controls[best_j]["runner_unum"],
                "treated_slot": te.get("ideal_slot"),
                "control_slot": controls[best_j].get("ideal_slot"),
            }
        )
    # balance SMD on matched
    smd = {}
    if pairs:
        t_idx = {e["key"]: i for i, e in enumerate(treated)}
        c_idx = {e["key"]: i for i, e in enumerate(controls)}
        for k in keys:
            tv = [t_cov[t_idx[p["treated_key"]]][k] for p in pairs]
            cv = [c_cov[c_idx[p["control_key"]]][k] for p in pairs]
            mt, mc = statistics.mean(tv), statistics.mean(cv)
            pooled = math.sqrt(
                ((statistics.pstdev(tv) if len(tv) > 1 else 0.0) ** 2 + (statistics.pstdev(cv) if len(cv) > 1 else 0.0) ** 2) / 2
            )
            smd[k] = (mt - mc) / pooled if pooled > 1e-9 else 0.0
    return {
        "replacement": replacement,
        "n_treated": len(treated),
        "n_controls": len(controls),
        "n_matched": len(pairs),
        "n_unmatched": len(unmatched),
        "unmatched_keys": unmatched,
        "pairs": pairs,
        "smd_after": smd,
        "caliper": caliper,
    }


def simulate_episode(ep: Dict[str, Any], m: Dict[str, Any], *, is_shadow: bool) -> Dict[str, Any]:
    """Rebuild windows and compute primary outcomes from RCG."""
    T = m["numeric_thresholds_preregistered"]
    rcg = fr.RcgIndex(Path(ep["rcg"]))
    side = ep["side"]
    c0 = ep["index_cycle"]
    target = tuple(ep["target"])
    runner_u = ep["runner_unum"]
    lanes = []
    runner_dists = []
    option_flags = []
    censored_at = None
    censor_reason = None
    ball_xs = []
    p9_actions = []

    for d in range(0, 16):
        cyc = c0 + d
        frame = rcg_frame(rcg, cyc, side)
        if not frame or not frame.get("ball") or 9 not in frame["teammates"] or runner_u not in frame["teammates"]:
            censored_at = d
            censor_reason = "missing_data"
            break
        # possession end: ball far from our team / nearer to opponent
        ball = frame["ball"]
        p9 = frame["teammates"][9]
        runner = frame["teammates"][runner_u]
        if d > 0 and fr.dist(ball, p9) > 4.0:
            # check if opponent closer
            opp_near = fr.nearest_opponent(frame["opponents"], ball)
            if opp_near < fr.dist(ball, p9) - 0.5:
                censored_at = d
                censor_reason = "opponent_possession"
                break
        lane_target = geometric_pass_lane(p9, target, frame["opponents"], frame["offside_line_x"], m)
        lane_real = geometric_pass_lane(p9, runner, frame["opponents"], frame["offside_line_x"], m)
        lanes.append({"d": d, "target": lane_target, "real": lane_real})
        runner_dists.append(fr.dist(runner, target))
        option_flags.append(bool(lane_real["useful_any"]))
        ball_xs.append(ball[0])
        # crude action: if ball moved toward runner
        if d >= 1 and lanes:
            prev_ball = ball_xs[d - 1] if d - 1 < len(ball_xs) else ball[0]
            # store relative
            p9_actions.append(
                {
                    "d": d,
                    "ball_to_runner": fr.dist(ball, runner),
                    "ball_dx": ball[0] - prev_ball,
                }
            )

    # option lifetime consecutive from first true
    lifetime = 0
    first_opt = None
    run = 0
    for i, flag in enumerate(option_flags):
        if flag:
            if first_opt is None:
                first_opt = i
            run += 1
            lifetime = max(lifetime, run)
        else:
            run = 0

    target_useful = any(L["target"]["useful_any"] for L in lanes[:1]) or (
        geometric_pass_lane(
            tuple(ep["carrier_pos"]),
            target,
            {int(k): tuple(v) for k, v in ep["opponents"].items()},
            float(ep["offside_line_x"]),
            m,
        )["useful_any"]
    )
    # Use index lane on target as planned usefulness
    index_target_lane = geometric_pass_lane(
        tuple(ep["carrier_pos"]),
        target,
        {int(k): tuple(v) for k, v in ep["opponents"].items()},
        float(ep["offside_line_x"]),
        m,
    )
    target_useful = bool(index_target_lane["useful_any"])

    reached = any(d <= T["reach_useful_m"] for d in runner_dists)
    approached = any(d <= 5.0 for d in runner_dists)
    real_forward = any(L["real"]["useful_forward"] for L in lanes)
    real_any = any(L["real"]["useful_any"] for L in lanes)
    persist2 = lifetime >= T["option_persist_min_cycles"]
    progression = (max(ball_xs) - ball_xs[0]) if ball_xs else NO

    # P9 action after option
    action = "unknown"
    passed_to_runner = False
    if first_opt is not None:
        for a in p9_actions:
            if a["d"] < first_opt:
                continue
            if a["ball_to_runner"] <= 2.0:
                action = "pass_to_support_runner"
                passed_to_runner = True
                break
            if a["ball_dx"] >= T["forward_pass_min_dx_m"]:
                action = "forward_pass"
                break
            if a["ball_dx"] <= T["backward_max_dx_m"]:
                action = "backward_pass"
                break
        if action == "unknown" and censor_reason == "opponent_possession":
            action = "turnover"
        elif action == "unknown":
            action = "hold"

    # classification
    if not ep.get("post15_ok") and not lanes:
        klass = "H_NOT_OBSERVABLE"
    elif censor_reason in ("opponent_possession", "missing_data") and first_opt is None and not reached:
        klass = "G_POSSESSION_ENDED_BEFORE_EFFECT" if censor_reason == "opponent_possession" else "H_NOT_OBSERVABLE"
    elif not target_useful:
        klass = "A_TARGET_NOT_USEFUL"
    elif target_useful and not approached and not real_any:
        klass = "B_RUNNER_DID_NOT_ARRIVE"
    elif real_any and not persist2:
        klass = "C_OPTION_TOO_SHORT"
    elif persist2 and not passed_to_runner:
        klass = "D_OPTION_AVAILABLE_NOT_USED"
    elif passed_to_runner and (not isinstance(progression, float) or progression < 1.5):
        klass = "E_OPTION_USED_NO_PROGRESSION"
    elif passed_to_runner and isinstance(progression, float) and progression >= 1.5:
        klass = "F_OPTION_USED_AND_PROGRESSED"
    elif censor_reason == "opponent_possession":
        klass = "G_POSSESSION_ENDED_BEFORE_EFFECT"
    else:
        klass = "H_NOT_OBSERVABLE"

    # Episode join id: derived in extractors as "{archive}|{match}|{runner}|{cycle}".
    # Callers that build synthetic episodes (e.g. worldmodel-shadow bridge) may omit it;
    # never KeyError here — derive a stable id from required fields instead.
    ep_key = ep.get("key")
    if not ep_key:
        ep_key = (
            f"{ep.get('archive_id', '')}|{ep.get('match_id', '')}|"
            f"{ep.get('runner_unum')}|{ep.get('index_cycle')}"
        )
    return {
        "key": ep_key,
        "shadow": bool(is_shadow),
        "target_useful": target_useful,
        "index_target_lane": index_target_lane,
        "REAL_FORWARD_OPTION_CREATED": real_forward and persist2,
        "ANY_REAL_PASS_OPTION_CREATED": real_any and persist2,
        "RUNNER_REACHED_USEFUL_REGION": reached and real_any,
        "OPTION_LIFETIME": lifetime,
        "POSSESSION_PROGRESSION": progression,
        "P9_ACTION_AFTER_OPTION": action,
        "passed_to_runner": passed_to_runner,
        "min_runner_target_dist": min(runner_dists) if runner_dists else NO,
        "min_dist_3": min(runner_dists[:4]) if runner_dists else NO,
        "min_dist_7": min(runner_dists[:8]) if len(runner_dists) >= 1 else NO,
        "min_dist_15": min(runner_dists) if runner_dists else NO,
        "first_option_cycle_offset": first_opt if first_opt is not None else NO,
        "censored_at": censored_at if censored_at is not None else NO,
        "censor_reason": censor_reason or NO,
        "class": klass,
        "lanes_sample": lanes[:4],
    }


def within_pre_post(ep: Dict[str, Any], m: Dict[str, Any]) -> Dict[str, Any]:
    """PRE (-3..-1) vs POST (+1..+7) real-lane useful counts (descriptive)."""
    rcg = fr.RcgIndex(Path(ep["rcg"]))
    side = ep["side"]
    c0 = ep["index_cycle"]
    runner_u = ep["runner_unum"]

    def count_window(lo: int, hi: int) -> int:
        n = 0
        for d in range(lo, hi + 1):
            frame = rcg_frame(rcg, c0 + d, side)
            if not frame or 9 not in frame["teammates"] or runner_u not in frame["teammates"]:
                continue
            lane = geometric_pass_lane(
                frame["teammates"][9],
                frame["teammates"][runner_u],
                frame["opponents"],
                frame["offside_line_x"],
                m,
            )
            if lane["useful_any"]:
                n += 1
        return n

    pre = count_window(-3, -1)
    post = count_window(1, 7)
    return {"pre_useful_cycles": pre, "post_useful_cycles": post, "delta": post - pre}


def classify_bottleneck(class_counts: Counter) -> Tuple[str, str]:
    total = sum(class_counts.values())
    if total < 15:
        return "DATA_INSUFFICIENT", "fewer than 15 classified treated episodes"
    # map classes to bottlenecks
    mapping = {
        "A_TARGET_NOT_USEFUL": "TARGET_GEOMETRY",
        "B_RUNNER_DID_NOT_ARRIVE": "ARRIVAL",
        "C_OPTION_TOO_SHORT": "OPTION_PERSISTENCE",
        "D_OPTION_AVAILABLE_NOT_USED": "CARRIER_DECISION",
        "E_OPTION_USED_NO_PROGRESSION": "CONTINUATION",
        "F_OPTION_USED_AND_PROGRESSED": "CONTINUATION",  # success path
        "G_POSSESSION_ENDED_BEFORE_EFFECT": "POSSESSION_HORIZON",
    }
    bucket = Counter()
    for k, v in class_counts.items():
        if k.startswith("F_"):
            continue
        b = mapping.get(k)
        if b:
            bucket[b] += v
    if not bucket:
        return "MIXED", "no dominant failure class"
    top, n = bucket.most_common(1)[0]
    if n / total >= 0.4:
        return top, f"dominant class share {n}/{total}"
    return "MIXED", f"no class ≥40% (top {top}={n}/{total})"


def evidence_label(m: Dict[str, Any], treated_n: int, matched_n: int, parity: float, outcomes: List[Dict[str, Any]]) -> str:
    th = m["evidence_thresholds"]
    if treated_n < th["min_treated_p9"] or matched_n < th["min_balanced_shadow_controls"] or parity < th["min_f15_parity"]:
        return "BEHAVIORAL_DATA_INSUFFICIENT"
    classes = Counter(o["class"] for o in outcomes)
    used_prog = classes.get("F_OPTION_USED_AND_PROGRESSED", 0)
    not_useful = classes.get("A_TARGET_NOT_USEFUL", 0)
    real_opt = sum(1 for o in outcomes if o.get("ANY_REAL_PASS_OPTION_CREATED"))
    if not_useful >= 0.5 * max(treated_n, 1) and used_prog == 0:
        return "BEHAVIORAL_SIGNAL_NEGATIVE"
    if used_prog >= 1 and real_opt >= max(3, treated_n // 5):
        # still may be mixed if many different bottlenecks
        if len([c for c, n in classes.items() if n >= 2 and not c.startswith("H_")]) >= 3:
            return "BEHAVIORAL_SIGNAL_MIXED"
        return "BEHAVIORAL_SIGNAL_POSITIVE"
    if treated_n >= th["min_treated_p9"]:
        return "BEHAVIORAL_SIGNAL_MIXED"
    return "BEHAVIORAL_DATA_INSUFFICIENT"


def make_figure(ep: Dict[str, Any], outcome: Dict[str, Any], path: Path, title: str) -> None:
    rcg = fr.RcgIndex(Path(ep["rcg"]))
    side = ep["side"]
    c0 = ep["index_cycle"]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4))
    for ax, d in zip(axes, [0, 5, 10]):
        frame = rcg_frame(rcg, c0 + d, side)
        ax.set_title(f"c{c0}+{d}")
        ax.set_xlim(-52.5, 52.5)
        ax.set_ylim(-34, 34)
        ax.set_aspect("equal")
        if not frame:
            continue
        for p in frame["opponents"].values():
            ax.plot(p[0], p[1], "r.", ms=4)
        for u, p in frame["teammates"].items():
            ax.plot(p[0], p[1], "b.", ms=4)
            if u == 9:
                ax.plot(p[0], p[1], "bo", ms=8, label="P9")
            if u == ep["runner_unum"]:
                ax.plot(p[0], p[1], "go", ms=8, label="runner")
        tgt = ep["target"]
        ax.plot(tgt[0], tgt[1], "ks", ms=8, label="target")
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
            ax.plot(frame["ball"][0], frame["ball"][1], "ko", ms=5)
        ax.axvline(frame.get("offside_line_x", 0), color="orange", ls=":", lw=0.8)
    fig.suptitle(f"{title} | {outcome.get('class')}")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=110)
    plt.close(fig)


def write_report(summary: Dict[str, Any], path: Path) -> None:
    matching = summary.get("matching") or {}
    lines = [
        "# Advanced Support V2.2.2 → Player 9 Behavior (Retrospective)",
        "",
        f"**Behavioral evidence label: {summary['evidence_label']}**",
        "",
        f"**Dominant bottleneck: {summary['bottleneck']}** — {summary['bottleneck_reason']}",
        "",
        "No new matches. No C++/JSON/flag changes. Historical reports unchanged.",
        "Causal claim level: **descriptive / matched observational**; not same-seed causal.",
        "",
        "## Manifest",
        "",
        f"- `{MANIFEST_PATH}` (written before outcomes)",
        f"- F15 generation parity: **{(summary.get('parity') or {}).get('generation', {}).get('rate', NO)}**",
        f"- F15 selection parity (RCG world): **{(summary.get('parity') or {}).get('rate', NO)}** "
        f"(pass={ (summary.get('parity') or {}).get('pass') })",
        "",
        "## Sample",
        "",
        f"- Treated P9 episodes (analysis set): **{summary.get('n_treated')}**",
        f"- Shadow selectable controls: **{summary.get('n_shadow')}**",
        f"- Matched pairs (no replacement): **{matching.get('n_matched', NO)}**",
        f"- Unmatched treated: **{matching.get('n_unmatched', NO)}**",
        f"- Matching skipped: **{summary.get('matching_skipped', False)}**",
        "",
        "## Funnel (treated)",
        "",
        "```",
        json.dumps(summary.get("funnel") or {}, indent=2),
        "```",
        "",
        "## Episode classes",
        "",
        "```",
        json.dumps(summary.get("class_counts") or {}, indent=2),
        "```",
        "",
        "## Primary outcomes (treated rate)",
        "",
        "```",
        json.dumps(summary.get("primary_rates") or {}, indent=2),
        "```",
        "",
        "## Matching balance (SMD after)",
        "",
        "```",
        json.dumps(matching.get("smd_after"), indent=2),
        "```",
        "",
        "## DiD (descriptive useful-lane cycles PRE→POST)",
        "",
        f"- treated mean Δ: {(summary.get('did') or {}).get('treated_mean_delta')}",
        f"- control mean Δ: {(summary.get('did') or {}).get('control_mean_delta')}",
        f"- DiD: {(summary.get('did') or {}).get('did')}",
        "",
        "## Interpretation limits",
        "",
        "- Shadow controls are geometric counterfactuals; gameplay unchanged.",
        "- `geometric_pass_lane` ≠ runtime SimplePassChecker.",
        "- Selection parity may fail when RCG ≠ runtime WorldModel; generation parity tests F15 geometry.",
        "- P9 action from ball kinematics is approximate.",
        "- Does **not** enable V2.2.2 in production.",
        "",
        "## Recommendation (analysis only)",
        "",
        summary.get("recommendation") or "",
        "",
    ]
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = ap.parse_args()
    m = load_manifest()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "figures").mkdir(exist_ok=True)

    archives = m["archives_included"]
    treated_all = extract_treated(archives, m)
    # filter possession + post15 for primary analysis, keep others as NO
    treated = [e for e in treated_all if e.get("possession_ok") and e.get("post15_ok")]
    treated_obs = [e for e in treated_all if not (e.get("possession_ok") and e.get("post15_ok"))]

    parity = parity_check(treated, m)
    # Always compute treated-only outcomes (descriptive).
    treated_out = [simulate_episode(e, m, is_shadow=False) for e in treated]

    matching_skipped = False
    shadow: List[Dict[str, Any]] = []
    shadow_out: List[Dict[str, Any]] = []
    matching: Dict[str, Any] = {}
    matching_rep: Dict[str, Any] = {}
    did: Dict[str, Any] = {
        "treated_mean_delta": NO,
        "control_mean_delta": NO,
        "did": NO,
        "n_pairs": 0,
    }

    if not parity["pass"]:
        matching_skipped = True
        # Preregistered: do not match when selection parity < 95%.
        # Still emit treated funnel/classes.
    else:
        shadow = extract_shadow_controls(archives, m)
        shadow_out = [simulate_episode(e, m, is_shadow=True) for e in shadow if e.get("post15_ok")]
        matching = match_nn(treated, shadow, m, replacement=False)
        matching_rep = match_nn(treated, shadow, m, replacement=True)
        t_map = {e["key"]: e for e in treated}
        c_map = {e["key"]: e for e in shadow}
        t_deltas = []
        c_deltas = []
        for p in matching["pairs"]:
            td = within_pre_post(t_map[p["treated_key"]], m)["delta"]
            cd = within_pre_post(c_map[p["control_key"]], m)["delta"]
            t_deltas.append(td)
            c_deltas.append(cd)
        did = {
            "treated_mean_delta": statistics.mean(t_deltas) if t_deltas else NO,
            "control_mean_delta": statistics.mean(c_deltas) if c_deltas else NO,
            "did": (statistics.mean(t_deltas) - statistics.mean(c_deltas)) if t_deltas and c_deltas else NO,
            "n_pairs": len(t_deltas),
        }

    # funnel
    n = len(treated_out)
    funnel = {
        "F15_SELECTED": n,
        "TARGET_GEOMETRICALLY_USEFUL": sum(1 for o in treated_out if o["target_useful"]),
        "RUNNER_APPROACHED": sum(
            1
            for o in treated_out
            if isinstance(o["min_runner_target_dist"], float) and o["min_runner_target_dist"] <= 5.0
        ),
        "RUNNER_REACHED": sum(
            1
            for o in treated_out
            if isinstance(o["min_runner_target_dist"], float) and o["min_runner_target_dist"] <= 3.0
        ),
        "REAL_PASS_OPTION_CREATED": sum(1 for o in treated_out if o["ANY_REAL_PASS_OPTION_CREATED"]),
        "OPTION_PERSISTED_2C": sum(1 for o in treated_out if o["OPTION_LIFETIME"] >= 2),
        "P9_PASSED_TO_RUNNER": sum(1 for o in treated_out if o["passed_to_runner"]),
        "POSSESSION_PROGRESSED": sum(
            1
            for o in treated_out
            if isinstance(o["POSSESSION_PROGRESSION"], float) and o["POSSESSION_PROGRESSION"] >= 1.5
        ),
        "OPTION_USED_AND_PROGRESSED": sum(1 for o in treated_out if o["class"] == "F_OPTION_USED_AND_PROGRESSED"),
    }

    class_counts = Counter(o["class"] for o in treated_out)
    primary_rates = {
        "REAL_FORWARD_OPTION_CREATED": sum(1 for o in treated_out if o["REAL_FORWARD_OPTION_CREATED"]) / n if n else NO,
        "ANY_REAL_PASS_OPTION_CREATED": sum(1 for o in treated_out if o["ANY_REAL_PASS_OPTION_CREATED"]) / n if n else NO,
        "RUNNER_REACHED_USEFUL_REGION": sum(1 for o in treated_out if o["RUNNER_REACHED_USEFUL_REGION"]) / n if n else NO,
        "mean_OPTION_LIFETIME": statistics.mean([o["OPTION_LIFETIME"] for o in treated_out]) if treated_out else NO,
        "passed_to_runner_rate": sum(1 for o in treated_out if o["passed_to_runner"]) / n if n else NO,
    }

    bottleneck, bot_reason = classify_bottleneck(class_counts)
    if matching_skipped:
        evidence = "BEHAVIORAL_DATA_INSUFFICIENT"
        bottleneck = "DATA_INSUFFICIENT"
        bot_reason = (
            f"selection_parity={parity['rate']:.3f}<{m['parity_gate']['min_rate']} "
            f"(generation_parity={parity['generation']['rate']:.3f}); matching skipped per manifest"
        )
    else:
        evidence = evidence_label(m, len(treated), matching.get("n_matched", 0), parity["rate"], treated_out)

    rec_map = {
        "TARGET_GEOMETRY": "Revisar utilidade/ranking dos candidatos F15, não o alcance.",
        "ARRIVAL": "Revisar execução/horizonte do runner, não o F15.",
        "OPTION_PERSISTENCE": "Estabilizar slot/hold; opção dura pouco.",
        "CARRIER_DECISION": "Estudar pass generator/evaluator do player 9.",
        "CONTINUATION": "Estudar recepção e próxima ação após o passe.",
        "POSSESSION_HORIZON": "Ativação mais cedo/contexto; não hold cego.",
        "MIXED": "Segmentar por contexto; nenhum gargalo domina.",
        "DATA_INSUFFICIENT": "Instrumentação prospectiva adicional (WorldModel dump for shadow parity).",
    }

    # figures from treated classes
    by_class = defaultdict(list)
    for e, o in zip(treated, treated_out):
        by_class[o["class"]].append((e, o))
    fig_dir = args.out_dir / "figures"
    for klass, want in [
        ("A_TARGET_NOT_USEFUL", 3),
        ("B_RUNNER_DID_NOT_ARRIVE", 3),
        ("D_OPTION_AVAILABLE_NOT_USED", 3),
        ("F_OPTION_USED_AND_PROGRESSED", 99),
    ]:
        for i, (e, o) in enumerate(by_class.get(klass, [])[:want]):
            make_figure(e, o, fig_dir / f"{klass}_{i}.png", klass)

    summary = {
        "evidence_label": evidence,
        "bottleneck": bottleneck,
        "bottleneck_reason": bot_reason,
        "recommendation": rec_map.get(bottleneck, ""),
        "parity": parity,
        "matching_skipped": matching_skipped,
        "n_treated": len(treated),
        "n_treated_raw": len(treated_all),
        "n_treated_not_observable": len(treated_obs),
        "n_shadow": len(shadow),
        "matching": matching,
        "matching_with_replacement_sensitivity": {
            "n_matched": matching_rep.get("n_matched"),
            "n_unmatched": matching_rep.get("n_unmatched"),
        }
        if matching_rep
        else {},
        "funnel": funnel,
        "class_counts": dict(class_counts),
        "primary_rates": primary_rates,
        "did": did,
        "limitations": m["limitations"],
    }

    (args.out_dir / "episode_dataset.json").write_text(
        json.dumps(
            {
                "treated": treated,
                "treated_outcomes": treated_out,
                "shadow": shadow,
                "shadow_outcomes": shadow_out,
                "treated_not_observable": [e["key"] for e in treated_obs],
            },
            indent=2,
            default=str,
        )
        + "\n"
    )
    (args.out_dir / "matched_pairs.json").write_text(json.dumps(matching, indent=2) + "\n")
    (args.out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    (args.out_dir / "parity_details.json").write_text(json.dumps(parity, indent=2, default=str) + "\n")
    write_report(summary, Path("docs/game_analysis/advanced_support_v222_p9_behavior.md"))

    print("TREATED", len(treated), "SHADOW", len(shadow), "MATCHED", matching.get("n_matched", 0))
    print("GEN_PARITY", parity["generation"]["rate"], "SEL_PARITY", parity["rate"], "pass", parity["pass"])
    print("MATCHING_SKIPPED", matching_skipped)
    print("FUNNEL", json.dumps(funnel))
    print("CLASSES", dict(class_counts))
    print("BOTTLENECK", bottleneck)
    print("EVIDENCE", evidence)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
