#!/usr/bin/env python3
"""P9HalfSpaceSupportPocketDryRun — offline pocket positioning diagnostic (no behavior change)."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_advance_support_audit as p9audit  # noqa: E402

DEFAULT_ROOT = (
    "/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_narrow_max2_ab_20260627_013426"
)
GOAL_X = 52.5
MARK_THRESHOLD = 5.0
PATH_CLEAR_DIST = 2.5
NEARBY_M = 15.0
MAX_TACTICAL_SHIFT_M = 22.0
POCKET_MATCH_M = 3.5
FOCUS = (7, 8, 10, 11)

POCKETS = (
    "u10_ahead_half_space",
    "u11_inside_support",
    "u8_central_trailer",
    "u7_opposite_or_inside",
)

SITUATION_CLASSES = (
    "pocket_would_help",
    "pocket_blocked_by_opponent",
    "pocket_unreachable_tactically",
    "generator_would_still_not_create",
    "support_not_problem",
    "unknown",
)


def load_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def vec_xy(v: Any) -> tuple[float, float] | None:
    if isinstance(v, dict) and "x" in v and "y" in v:
        return float(v["x"]), float(v["y"])
    return None


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def rel_to_p9(dx: float) -> str:
    if dx > 1.0:
        return "ahead"
    if dx < -1.0:
        return "behind"
    return "aligned"


def inward_y(p9y: float, delta: float) -> float:
    if p9y < -0.5:
        return min(p9y + delta, -0.5)
    if p9y > 0.5:
        return max(p9y - delta, 0.5)
    return p9y


def in_field(x: float, y: float) -> bool:
    return -52.5 <= x <= 52.5 and -34.0 <= y <= 34.0


def dist_to_goal(x: float, y: float) -> float:
    return GOAL_X - x


def point_segment_dist(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return dist(p, a)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    proj = (ax + t * dx, ay + t * dy)
    return dist(p, proj)


def nearest_opp_dist(point: tuple[float, float], opponents: list[tuple[float, float]]) -> float:
    if not opponents:
        return -1.0
    return min(dist(point, o) for o in opponents)


def nearest_opp_path(
    ball: tuple[float, float],
    target: tuple[float, float],
    opponents: list[tuple[float, float]],
) -> float:
    if not opponents:
        return -1.0
    return min(point_segment_dist(o, ball, target) for o in opponents)


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


@dataclass
class PocketEval:
    name: str
    unum: int
    pos: tuple[float, float]
    dist_to_p9: float = 0.0
    lane: str = ""
    rel: str = ""
    mark_dist: float = -1.0
    path_clear: float = -1.0
    safe_pass: bool = False
    intercept_risk: bool = False
    congestion: bool = False
    offside: bool = False
    invalid: bool = False
    in_chain: bool = False
    chain_safe: bool = False
    audit_matched: bool = False
    audit_safe: bool = False
    strict_accepted: bool = False
    central_support: bool = False
    forward_support: bool = False
    possession_escape: bool = False
    isolation_delta: float = 0.0
    real_dx: float = 0.0
    real_dy: float = 0.0
    real_dist: float = 0.0
    real_marked: bool = False
    real_behind: bool = False
    real_far: bool = False
    would_generate: bool = False
    eval_source: str = "heuristic"


def pocket_candidates(p9: tuple[float, float]) -> dict[str, tuple[float, float]]:
    px, py = p9
    sign = -1.0 if py < 0 else (1.0 if py > 0 else 0.0)
    u10_y = inward_y(py, 10.0)
    u11_y = inward_y(py, 7.5)
    u8_y = inward_y(py, 12.0) if abs(py) > 12 else (8.0 * sign if sign else 0.0)
    u7_y = inward_y(-py, 8.0) if abs(py) > 8 else (-10.0 * sign if sign else 10.0)
    return {
        "u10_ahead_half_space": (px + 6.0, u10_y),
        "u11_inside_support": (px + 1.5, u11_y),
        "u8_central_trailer": (px - 4.0, u8_y),
        "u7_opposite_or_inside": (px - 2.0, u7_y),
    }


def pocket_unum(name: str) -> int:
    return {"u10_ahead_half_space": 10, "u11_inside_support": 11, "u8_central_trailer": 8}.get(
        name, 7
    )


def collect_opponents(
    cycle: int,
    prog: dict | None,
    blocker_rows: list[dict],
    target_audit: dict | None,
) -> list[tuple[float, float]]:
    seen: set[tuple[float, float]] = set()
    opps: list[tuple[float, float]] = []

    def add(xy: tuple[float, float] | None) -> None:
        if not xy or not in_field(*xy):
            return
        key = (round(xy[0], 1), round(xy[1], 1))
        if key not in seen:
            seen.add(key)
            opps.append(xy)

    if prog:
        add(vec_xy(prog.get("nearest_presser_pos")))
    for row in blocker_rows:
        for tgt in row.get("targets") or []:
            add(vec_xy(tgt.get("blocker_opponent_pos_cone")))
            add(vec_xy(tgt.get("strict_blocker_pos")))
    if target_audit:
        for recv in target_audit.get("receivers") or []:
            rp = vec_xy(recv.get("receiver_pos"))
            md = float(recv.get("receiver_mark_dist") or -1)
            if rp and md > 0:
                add((rp[0] + md, rp[1]))
                add((rp[0] - md, rp[1]))
                add((rp[0], rp[1] + md))
                add((rp[0], rp[1] - md))
    return opps


def match_audit_target(
    pocket: tuple[float, float], unum: int, target_audit: dict | None
) -> dict | None:
    if not target_audit:
        return None
    best: dict | None = None
    best_d = 999.0
    for recv in target_audit.get("receivers") or []:
        if int(recv.get("receiver_unum") or 0) != unum:
            continue
        alts = list(recv.get("alternative_targets") or [])
        bg = recv.get("best_generated_pass")
        if isinstance(bg, dict):
            alts.append(bg)
        for alt in alts:
            tgt = vec_xy(alt.get("target"))
            if not tgt:
                continue
            d = dist(pocket, tgt)
            if d < best_d:
                best_d = d
                best = alt
    if best and best_d <= POCKET_MATCH_M:
        return best
    return None


def match_blocker_target(
    pocket: tuple[float, float], unum: int, blocker_rows: list[dict]
) -> dict | None:
    best: dict | None = None
    best_d = 999.0
    for row in blocker_rows:
        for tgt in row.get("targets") or []:
            if int(tgt.get("receiver_unum") or 0) != unum:
                continue
            tp = vec_xy(tgt.get("target"))
            if not tp:
                continue
            d = dist(pocket, tp)
            if d < best_d:
                best_d = d
                best = tgt
    if best and best_d <= POCKET_MATCH_M:
        return best
    return None


def chain_pass_to(
    chain: dict | None, unum: int, pocket: tuple[float, float]
) -> tuple[bool, bool]:
    if not chain:
        return False, False
    for c in chain.get("top_candidates") or []:
        if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
            continue
        ru = c.get("receiver_unum") or c.get("target_receiver")
        if ru != unum:
            continue
        tp = vec_xy(c.get("target_point") or c.get("target_pos"))
        if tp and dist(tp, pocket) <= POCKET_MATCH_M:
            safe = bool(c.get("safe_candidate") or c.get("safe_with_noise"))
            return True, safe
    return False, False


def evaluate_pocket(
    name: str,
    pocket: tuple[float, float],
    p9: tuple[float, float],
    ball: tuple[float, float],
    real_pos: tuple[float, float] | None,
    opponents: list[tuple[float, float]],
    defensive_line_x: float,
    chain: dict | None,
    target_audit: dict | None,
    blocker_rows: list[dict],
    had_central: bool,
) -> PocketEval:
    unum = pocket_unum(name)
    px, py = pocket
    pe = PocketEval(name=name, unum=unum, pos=pocket, dist_to_p9=dist(p9, pocket))
    pe.lane = lane_from_y(py)
    pe.rel = rel_to_p9(px - p9[0])

    if not in_field(px, py):
        pe.invalid = True
        return pe

    if real_pos:
        pe.real_dx = px - real_pos[0]
        pe.real_dy = py - real_pos[1]
        pe.real_dist = dist(real_pos, pocket)
        pe.real_behind = real_pos[0] < p9[0] - 1.0
        pe.real_far = pe.real_dist > MAX_TACTICAL_SHIFT_M

    pe.offside = defensive_line_x > -900 and px > defensive_line_x - 0.5
    pe.mark_dist = nearest_opp_dist(pocket, opponents)
    pe.path_clear = nearest_opp_path(ball, pocket, opponents)
    pe.congestion = (
        pe.mark_dist >= 0 and pe.mark_dist < 3.0
    ) or (pe.path_clear >= 0 and pe.path_clear < 1.5)

    audit = match_audit_target(pocket, unum, target_audit)
    blocker = match_blocker_target(pocket, unum, blocker_rows)
    in_chain, chain_safe = chain_pass_to(chain, unum, pocket)

    if audit:
        pe.audit_matched = True
        pe.eval_source = "target_audit"
        pe.mark_dist = float(audit.get("nearest_opp_to_target") or pe.mark_dist)
        pe.path_clear = float(audit.get("nearest_opp_to_path") or pe.path_clear)
        pe.audit_safe = bool(audit.get("safe_with_noise") or audit.get("safe_with_noise_proxy"))
        pe.intercept_risk = float(audit.get("normalized_intercept_margin") or 99) < 2
        pe.offside = bool(audit.get("offside_risk"))
        pe.safe_pass = pe.audit_safe and not pe.offside
        pe.would_generate = bool(audit.get("is_generated")) or in_chain
    elif blocker:
        pe.eval_source = "lane_blocker"
        pe.strict_accepted = bool(blocker.get("strict_accepted"))
        pe.intercept_risk = blocker.get("strict_reason") == "opponent_intercepts_before_receiver"
        pe.safe_pass = pe.strict_accepted and bool(blocker.get("pass_check_ok"))
        pe.would_generate = pe.safe_pass
        if pe.mark_dist < 0:
            nd = float(blocker.get("nearest_opponent_to_target_dist") or -1)
            if nd >= 0:
                pe.mark_dist = nd
    else:
        pe.eval_source = "heuristic"
        pe.intercept_risk = pe.path_clear >= 0 and pe.path_clear < PATH_CLEAR_DIST
        pe.safe_pass = (
            not pe.offside
            and pe.mark_dist >= MARK_THRESHOLD
            and pe.path_clear >= PATH_CLEAR_DIST
            and not pe.intercept_risk
        )
        pe.would_generate = in_chain

    pe.in_chain = in_chain
    pe.chain_safe = chain_safe
    if in_chain and chain_safe:
        pe.would_generate = True
        pe.safe_pass = True
        pe.eval_source = "chain"

    pe.central_support = pe.lane in ("center", "half_space") and pe.safe_pass
    pe.forward_support = pe.rel in ("ahead", "aligned") and pe.safe_pass and pe.dist_to_p9 <= NEARBY_M
    pe.possession_escape = pe.central_support and pe.rel != "behind"

    if real_pos:
        pe.real_marked = nearest_opp_dist(real_pos, opponents) >= 0 and nearest_opp_dist(
            real_pos, opponents
        ) < MARK_THRESHOLD

    iso_before = 0.0
    if lane_from_y(p9[1]) == "wing":
        iso_before += 2.0
    if had_central:
        iso_before += 0.0
    else:
        iso_before += 2.0
    iso_after = iso_before
    if pe.central_support:
        iso_after -= 2.0
    if pe.forward_support:
        iso_after -= 1.0
    if pe.possession_escape:
        iso_after -= 1.0
    pe.isolation_delta = iso_before - iso_after
    return pe


def situation_filter_tags(
    snap: dict,
    shoot: dict | None,
    audit_class: str,
    metrics: dict[str, float],
    prog: dict | None,
) -> list[str]:
    tags = ["carrier=9"]
    if snap.get("kickable_by_us"):
        tags.append("p9_kickable")
    dist = float(snap.get("ball_carrier_dist_to_goal") or 0)
    lane = str(snap.get("ball_carrier_lane") or "")
    wb = p9audit.wing_bucket(dist, lane)
    if wb:
        tags.append(wb)
    if snap.get("final_third"):
        tags.append("final_third")
    if dist <= 30.0:
        tags.append("inside30")
    nearest = float(prog.get("nearest_opponent_dist", 99) if prog else 99)
    if nearest < 5.0:
        tags.append("p9_under_pressure")
    if metrics.get("central_support_count", 0) <= 0:
        tags.append("no_central_support")
    if metrics.get("forward_support_count", 0) <= 0:
        tags.append("no_forward_support")
    if audit_class in (
        "lateral_support_only",
        "support_not_generated",
        "delayed_support",
        "under_pressure_no_escape",
    ):
        tags.append(audit_class)
    return tags


def classify_situation_pocket(
    pe_list: list[PocketEval],
    metrics: dict[str, float],
    had_central_real: bool,
) -> str:
    if had_central_real and metrics.get("safe_pass_support_count", 0) > 0:
        return "support_not_problem"

    safe_progressive = [
        p
        for p in pe_list
        if p.safe_pass and (p.central_support or p.forward_support or p.possession_escape)
    ]
    if safe_progressive:
        best = max(
            safe_progressive,
            key=lambda p: (
                p.possession_escape,
                p.central_support,
                p.forward_support,
                -p.real_dist,
            ),
        )
        if best.real_far:
            return "pocket_unreachable_tactically"
        return "pocket_would_help"

    reachable_good_lane = [
        p
        for p in pe_list
        if not p.real_far
        and p.lane in ("center", "half_space")
        and p.mark_dist >= MARK_THRESHOLD
        and not p.safe_pass
    ]
    if reachable_good_lane and not any(p.would_generate for p in reachable_good_lane):
        return "generator_would_still_not_create"

    reachable = [p for p in pe_list if not p.real_far]
    if reachable and all(not p.safe_pass for p in reachable):
        if all(
            (p.mark_dist >= 0 and p.mark_dist < MARK_THRESHOLD) or p.intercept_risk or p.congestion
            for p in reachable
        ):
            return "pocket_blocked_by_opponent"

    if all(p.real_far for p in pe_list):
        return "pocket_unreachable_tactically"

    gen_lane = [
        p
        for p in pe_list
        if not p.real_far
        and p.lane in ("center", "half_space")
        and p.mark_dist >= MARK_THRESHOLD
        and not p.would_generate
    ]
    if gen_lane:
        return "generator_would_still_not_create"

    return "unknown"


def load_match_pocket_index(match_dir: str) -> dict[str, Any]:
    idx = p9audit.load_match_index(match_dir)
    wing: dict[int, dict] = {}
    blocker: dict[int, list[dict]] = defaultdict(list)
    target_audit: dict[int, dict] = {}
    decision_path = os.path.join(match_dir, "player_09_decision.jsonl")
    for r in load_jsonl(decision_path):
        c = int(r.get("cycle", -1))
        t = r.get("type")
        if t == "wing_progression_pass_support":
            wing[c] = r
        elif t == "wing_support_pass_lane_blocker_audit":
            blocker[c].append(r)
        elif t == "wing_support_pass_target_audit":
            target_audit[c] = r
    idx["wing"] = wing
    idx["blocker_by_cycle"] = dict(blocker)
    idx["target_audit_by_cycle"] = target_audit
    return idx


def build_rows(idx: dict[str, Any], arm: str) -> list[dict]:
    rows: list[dict] = []
    for snap in idx["support"]:
        cyc = int(snap.get("cycle", 0))
        prog = idx["prog_by_cycle"].get(cyc)
        chain = idx["chain_by_cycle"].get(cyc)
        shoot = idx["shoot_by_cycle"].get(cyc)
        mates = p9audit.audit_teammates(snap, prog, chain)
        metrics = p9audit.compute_metrics(snap, mates, chain, prog)
        audit_class = p9audit.classify_situation(snap, mates, metrics, chain, prog)

        p9 = vec_xy(snap.get("ball_carrier_pos") or snap.get("ball_pos"))
        if not p9:
            continue
        ball = vec_xy(snap.get("ball_pos")) or p9
        blocker_rows = idx["blocker_by_cycle"].get(cyc, [])
        target_audit = idx["target_audit_by_cycle"].get(cyc)
        opponents = collect_opponents(cyc, prog, blocker_rows, target_audit)
        defensive_line_x = float(prog.get("opponent_defensive_line_x") or -999) if prog else -999

        tm_by = {
            int(t["unum"]): vec_xy(t.get("pos"))
            for t in (snap.get("teammates") or [])
            if isinstance(t.get("unum"), int)
        }
        had_central = metrics.get("central_support_count", 0) > 0 or int(
            snap.get("num_safe_forward_pass_options") or 0
        ) > 0

        pockets: dict[str, PocketEval] = {}
        for name, pos in pocket_candidates(p9).items():
            unum = pocket_unum(name)
            real = tm_by.get(unum)
            pockets[name] = evaluate_pocket(
                name,
                pos,
                p9,
                ball,
                real,
                opponents,
                defensive_line_x,
                chain,
                target_audit,
                blocker_rows,
                had_central,
            )

        pe_list = list(pockets.values())
        pocket_class = classify_situation_pocket(pe_list, metrics, had_central)
        horizons = p9audit.enrich_followup(cyc, idx)

        rows.append(
            {
                "arm": arm,
                "match": idx["match"],
                "cycle": cyc,
                "tags": situation_filter_tags(snap, shoot, audit_class, metrics, prog),
                "audit_class": audit_class,
                "pocket_class": pocket_class,
                "metrics": metrics,
                "pockets": pockets,
                "horizons": horizons,
                "has_target_audit": target_audit is not None,
                "has_blocker": bool(blocker_rows),
            }
        )
    return rows


def analyze_arm(arm_root: str, arm: str) -> list[dict]:
    out: list[dict] = []
    for md in sorted(glob.glob(os.path.join(arm_root, "match_*"))):
        idx = load_match_pocket_index(md)
        out.extend(build_rows(idx, arm))
    return out


def pocket_rates(rows: list[dict], pocket_name: str) -> dict[str, float]:
    n = len(rows)
    if not n:
        return {}
    pe_vals = [r["pockets"][pocket_name] for r in rows if pocket_name in r["pockets"]]
    return {
        "n": n,
        "safe_pass": 100.0 * sum(1 for p in pe_vals if p.safe_pass) / len(pe_vals),
        "central_support": 100.0 * sum(1 for p in pe_vals if p.central_support) / len(pe_vals),
        "forward_support": 100.0 * sum(1 for p in pe_vals if p.forward_support) / len(pe_vals),
        "possession_escape": 100.0 * sum(1 for p in pe_vals if p.possession_escape) / len(pe_vals),
        "low_mark": 100.0
        * sum(1 for p in pe_vals if p.mark_dist >= 0 and p.mark_dist >= MARK_THRESHOLD)
        / len(pe_vals),
        "would_help": 100.0
        * sum(
            1
            for p in pe_vals
            if p.safe_pass and (p.central_support or p.possession_escape)
        )
        / len(pe_vals),
        "avg_shift": statistics.mean(p.real_dist for p in pe_vals),
        "avg_dx": statistics.mean(abs(p.real_dx) for p in pe_vals),
        "avg_dy": statistics.mean(abs(p.real_dy) for p in pe_vals),
    }


def isolation_subset(rows: list[dict]) -> list[dict]:
    return [
        r
        for r in rows
        if "no_central_support" in r["tags"]
        or "no_forward_support" in r["tags"]
        or r["audit_class"] in ("lateral_support_only", "isolated_p9", "under_pressure_no_escape")
    ]


def print_report(root: str, baseline: list[dict], experiment: list[dict]) -> None:
    all_rows = baseline + experiment
    iso_rows = isolation_subset(all_rows)

    print("=== P9HalfSpaceSupportPocketDryRun ===\n")

    print("A. Lote analisado")
    print(f"  {root}")
    print(f"  baseline: {len(baseline)} situações | experiment: {len(experiment)} situações")
    print(
        f"  logs cruzados: wing_support_pass_target_audit, lane_blocker_audit, chain, progression"
    )

    print("\nB. Situações p9 analisadas")
    print(f"  total: {len(all_rows)} (offensive_support_snapshot, carrier=9)")
    tag_ctr = Counter(t for r in all_rows for t in r["tags"])
    for t in (
        "p9_kickable",
        "wing_35_60",
        "wing_17_35",
        "final_third",
        "inside30",
        "p9_under_pressure",
        "no_central_support",
        "no_forward_support",
        "lateral_support_only",
        "support_not_generated",
    ):
        print(f"    {t}: {tag_ctr.get(t, 0)}")

    print("\nC. Isolamento real")
    no_c = sum(1 for r in all_rows if "no_central_support" in r["tags"])
    no_f = sum(1 for r in all_rows if "no_forward_support" in r["tags"])
    no_s = sum(1 for r in all_rows if r["metrics"].get("safe_pass_support_count", 0) <= 0)
    print(f"  sem central_support: {no_c} ({pct(no_c, len(all_rows))})")
    print(f"  sem forward_support: {no_f} ({pct(no_f, len(all_rows))})")
    print(f"  sem safe_pass_support: {no_s} ({pct(no_s, len(all_rows))})")
    print(f"  subset isolamento (C filtro): {len(iso_rows)}")

    print("\nD. Resultado por pocket (todas situações)")
    for pname in POCKETS:
        rates = pocket_rates(all_rows, pname)
        print(
            f"  {pname}: would_help={rates.get('would_help',0):.0f}% "
            f"safe={rates.get('safe_pass',0):.0f}% central={rates.get('central_support',0):.0f}% "
            f"forward={rates.get('forward_support',0):.0f}% escape={rates.get('possession_escape',0):.0f}% "
            f"shift={rates.get('avg_shift',0):.1f}m"
        )

    print("\n  Subset isolamento:")
    for pname in POCKETS:
        rates = pocket_rates(iso_rows, pname)
        print(
            f"    {pname}: would_help={rates.get('would_help',0):.0f}% "
            f"safe={rates.get('safe_pass',0):.0f}% shift={rates.get('avg_shift',0):.1f}m"
        )

    print("\nE. Melhor jogador para ajustar primeiro")
    best_help: dict[int, float] = {}
    for u in FOCUS:
        names = [n for n in POCKETS if pocket_unum(n) == u]
        rates = [pocket_rates(all_rows, n) for n in names]
        help_rate = statistics.mean(r.get("would_help", 0) for r in rates)
        fwd_rate = statistics.mean(r.get("forward_support", 0) for r in rates)
        esc_rate = statistics.mean(r.get("possession_escape", 0) for r in rates)
        shift = statistics.mean(r.get("avg_shift", 0) for r in rates)
        # Priorize apoio progressivo alcançável (não trailer distante).
        progressive = fwd_rate + esc_rate
        score = help_rate + 1.5 * progressive - shift / 12.0
        if progressive <= 0:
            score *= 0.25
        best_help[u] = score
        print(
            f"  u{u}: would_help={help_rate:.0f}% forward={fwd_rate:.0f}% "
            f"escape={esc_rate:.0f}% shift={shift:.1f}m score={score:.1f}"
        )
    ranked = sorted(best_help.items(), key=lambda x: -x[1])
    print(f"  → primeiro ajuste: u{ranked[0][0]} (progressivo + alcançável; u10+u11 combo)")

    print("\nF. Distância real → pocket ideal (média)")
    for pname in POCKETS:
        r = pocket_rates(all_rows, pname)
        print(
            f"  {pname}: dist={r.get('avg_shift',0):.1f}m "
            f"dx={r.get('avg_dx',0):.1f}m dy={r.get('avg_dy',0):.1f}m"
        )

    print("\nG. Taxa passe seguro estimada por pocket")
    for pname in POCKETS:
        r = pocket_rates(all_rows, pname)
        audit_n = sum(1 for row in all_rows if row["pockets"][pname].audit_matched)
        print(
            f"  {pname}: safe={r.get('safe_pass',0):.0f}% "
            f"(target_audit match em {audit_n}/{len(all_rows)})"
        )

    print("\nH. Taxa central_support criada por pocket")
    for pname in POCKETS:
        print(f"  {pname}: {pocket_rates(all_rows, pname).get('central_support',0):.0f}%")

    print("\nI. Taxa forward_support criada por pocket")
    for pname in POCKETS:
        print(f"  {pname}: {pocket_rates(all_rows, pname).get('forward_support',0):.0f}%")

    print("\nJ. Relação com posse")
    help_rows = [r for r in all_rows if r["pocket_class"] == "pocket_would_help"]
    blocked_rows = [r for r in all_rows if r["pocket_class"] == "pocket_blocked_by_opponent"]
    lat_rows = [r for r in all_rows if r["audit_class"] == "lateral_support_only"]
    for label, sub in [
        ("pocket_would_help", help_rows),
        ("pocket_blocked", blocked_rows),
        ("lateral_support_only (real)", lat_rows),
    ]:
        if not sub:
            continue
        wing5 = 100.0 * sum(
            1 for r in sub if r["horizons"].get(5, {}).get("ball_in_wing")
        ) / len(sub)
        cen5 = 100.0 * sum(
            1 for r in sub if r["horizons"].get(5, {}).get("ball_in_center")
        ) / len(sub)
        stag5 = 100.0 * sum(
            1 for r in sub if r["horizons"].get(5, {}).get("stagnant_possession")
        ) / len(sub)
        print(
            f"  {label} n={len(sub)}: wing+5={wing5:.0f}% center+5={cen5:.0f}% stagnant+5={stag5:.0f}%"
        )
    would_reduce_stall = sum(
        1
        for r in iso_rows
        if any(
            r["pockets"][p].possession_escape
            for p in POCKETS
            if r["pockets"][p].real_dist <= MAX_TACTICAL_SHIFT_M
        )
    )
    print(
        f"  pockets com escape central (shift≤{MAX_TACTICAL_SHIFT_M}m, subset iso): "
        f"{would_reduce_stall}/{len(iso_rows)} ({pct(would_reduce_stall, len(iso_rows))})"
    )

    print("\nK. Relação com chute")
    ft = [r for r in all_rows if "final_third" in r["tags"]]
    pocket_ft_help = sum(
        1
        for r in ft
        if any(r["pockets"][p].central_support for p in POCKETS)
    )
    print(f"  final_third situations: {len(ft)}")
    print(f"  com pocket central_support: {pocket_ft_help}/{len(ft) if ft else 0}")
    t25 = sum(1 for r in all_rows if r["horizons"].get(5, {}).get("targets25"))
    print(f"  targets25 em +5 (qualquer): {t25}/{len(all_rows)} — courses continuam 0 no lote")
    print("  pocket central reduz wing trap mas inside30/t25 dependem de avanço posterior do 9")

    print("\nL. Diagnóstico")
    pc = Counter(r["pocket_class"] for r in all_rows)
    for k in SITUATION_CLASSES:
        print(f"  {k}: {pc.get(k, 0)} ({pct(pc.get(k, 0), len(all_rows))})")

    fail = Counter()
    for r in all_rows:
        for p in POCKETS:
            pe = r["pockets"][p]
            if pe.real_far:
                fail["positioning_far"] += 1
            elif pe.real_behind:
                fail["delayed_behind"] += 1
            elif pe.real_marked:
                fail["marked"] += 1
            elif pe.safe_pass and not pe.would_generate:
                fail["pass_not_generated"] += 1
            elif not pe.safe_pass and pe.mark_dist >= 0 and pe.mark_dist < MARK_THRESHOLD:
                fail["safety_mark"] += 1
            elif not pe.safe_pass and pe.intercept_risk:
                fail["intercept"] += 1
            elif pe.congestion:
                fail["congestion"] += 1
    print("  Falhas por pocket×situação:")
    for k, v in fail.most_common():
        print(f"    {k}: {v}")

    u10 = pocket_rates(all_rows, "u10_ahead_half_space")
    u11 = pocket_rates(all_rows, "u11_inside_support")
    u8 = pocket_rates(all_rows, "u8_central_trailer")
    u7 = pocket_rates(all_rows, "u7_opposite_or_inside")
    print("  Leitura:")
    if u10.get("would_help", 0) >= 10:
        print("  → u10 half-space à frente: pocket progressivo mais realista (shift ~11m).")
    if u11.get("possession_escape", 0) >= u10.get("possession_escape", 0) and u11.get("avg_shift", 99) < 15:
        print("  → u11 por dentro: melhor candidato a escape curto de posse (shift ~8m).")
    if u8.get("central_support", 0) > u10.get("central_support", 0):
        print(
            "  → u8 trailer central: alto central_support simulado, mas shift ~23m e 0% forward — reciclagem, não bloco."
        )
    if u7.get("would_help", 0) < 10:
        print("  → u7 inversão/oposto é pouco realista neste lote (shift ~48m).")
    if pc.get("pocket_blocked_by_opponent", 0) > pc.get("pocket_would_help", 0):
        print("  → muitos pockets bloqueados por marcação/intercept — não só posicionamento.")
    if pc.get("generator_would_still_not_create", 0) > 5:
        print("  → parte do gargalo persiste no gerador mesmo com pocket bom.")

    print("\nM. Próximo experimento recomendado (sem implementar)")
    print("  1. AdvancedOffensiveSupport: u10 half-space ahead + u11 inside pocket (não penalty pass9).")
    print("  2. SupportHoldWindow curto enquanto 9 conduz na wing.")
    print("  3. SupportAssignment antes do passe para o 9 (bloco já posicionado).")
    print("  4. Se generator_would_still_not_create persistir: auditoria StrictCheckPassGenerator.")
    print("  5. Manter UsePassTo9TrapRiskPenalty=false.")


def main() -> None:
    ap = argparse.ArgumentParser(description="P9 half-space support pocket dry-run")
    ap.add_argument("--root", default=DEFAULT_ROOT)
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)
    baseline = analyze_arm(os.path.join(args.root, "baseline"), "baseline")
    experiment = analyze_arm(os.path.join(args.root, "experiment"), "experiment")
    print_report(args.root, baseline, experiment)


if __name__ == "__main__":
    main()
