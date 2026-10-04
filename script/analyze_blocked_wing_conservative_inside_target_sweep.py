#!/usr/bin/env python3
"""BlockedWingConservativeInsideTargetSweep — dry-run target formula diagnosis.

Reads blocked_wing_inside_dribble_safety_audit events (valid archives only),
sweeps conservative inside/cut-in target formulas, and aggregates safety proxies
aligned with BlockedWingInsideDribbleSafetyAudit micro-variations.

Does not change gameplay or run matches.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

GOAL_X = 52.5
GOAL_Y = 0.0
PITCH_HALF_LENGTH = 52.5
PITCH_HALF_WIDTH = 34.0
PATH_OPP_CLOSE = 2.5
TARGET_OPP_CLOSE = 1.0
DANGER_HIGH = 3.0

CENTER_FACTORS = (0.25, 0.50, 0.75, 1.00)
GOAL_FACTORS = (0.0, 0.5, 1.0, 1.5, 2.0)

CANDIDATE_CRITERIA = {
    "safe_rate_min": 0.30,
    "median_delta_abs_y_min": 0.75,
    "median_delta_dist_worsen_max": 1.0,
    "median_nearest_opp_target_min": 3.0,
    "median_intercept_margin_min": 1.0,
}

DEFAULT_ROOTS = [
    "/tmp/pv_debug/batch_runs/blocked_wing_inside_safety_collect_20260528_232047",
]

CONSERVATIVE_MICRO_LABELS = (
    "center_step_50pct",
    "lateral_center_half",
)


def load_jsonl(path: str):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def list_matches(root: str) -> list[str]:
    return sorted(glob.glob(os.path.join(root, "match_*")))


def read_validation(match_dir: str) -> bool:
    path = os.path.join(match_dir, "archive_validation.json")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as f:
        return bool(json.load(f).get("valid"))


def vec(row: dict, key: str) -> dict[str, float] | None:
    v = row.get(key)
    if isinstance(v, dict) and isinstance(v.get("x"), (int, float)) and isinstance(
        v.get("y"), (int, float)
    ):
        return {"x": float(v["x"]), "y": float(v["y"])}
    return None


def dist_to_goal(pos: dict[str, float]) -> float:
    return math.hypot(pos["x"] - GOAL_X, pos["y"] - GOAL_Y)


def attack_lane(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def attack_sign_x(self_x: float) -> float:
    return 1.0 if GOAL_X > self_x else -1.0


def bucket_change(dist_before: float, dist_after: float) -> str:
    def bucket(d: float) -> str:
        if d <= 35.0:
            return "inside35"
        if d <= 45.0:
            return "35_45"
        if d <= 60.0:
            return "45_60"
        return "beyond60"

    b0, b1 = bucket(dist_before), bucket(dist_after)
    if b0 == b1:
        return "same"
    return f"{b0}->{b1}"


def is_line_dribble_disguised(
    self_pos: dict[str, float],
    target: dict[str, float],
    inside_target: dict[str, float],
) -> bool:
    """Heuristic: still on wing lane with little abs_y reduction vs inside."""
    if attack_lane(target["y"]) != "wing":
        return False
    dy = self_pos["y"] - target["y"]
    inside_dy = self_pos["y"] - inside_target["y"]
    if inside_dy < 0.5:
        return False
    return abs(dy) < 0.4 or abs(dy) < 0.35 * abs(inside_dy)


def load_safety_events(roots: list[str]) -> list[dict]:
    rows: list[dict] = []
    seen: set[tuple[str, str, int]] = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root.rstrip("/"))
        for match_dir in list_matches(root):
            if not read_validation(match_dir):
                continue
            match = os.path.basename(match_dir)
            p9 = os.path.join(match_dir, "player_09_decision.jsonl")
            for r in load_jsonl(p9):
                if r.get("type") != "blocked_wing_inside_dribble_safety_audit":
                    continue
                if not vec(r, "inside_target") or not vec(r, "self_pos"):
                    continue
                key = (batch, match, int(r.get("cycle", -1)))
                if key in seen:
                    continue
                seen.add(key)
                r = dict(r)
                r["_batch"] = batch
                r["_match"] = match
                r["_root"] = root
                rows.append(r)
    return rows


def build_choice_index(roots: list[str]) -> dict[tuple[str, str, int], dict]:
    idx: dict[tuple[str, str, int], dict] = {}
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root.rstrip("/"))
        for match_dir in list_matches(root):
            if not read_validation(match_dir):
                continue
            match = os.path.basename(match_dir)
            p9 = os.path.join(match_dir, "player_09_decision.jsonl")
            for r in load_jsonl(p9):
                if r.get("type") != "wing_blocked_corridor_exit_choice_score":
                    continue
                c = int(r.get("anchor_cycle", r.get("cycle", -1)))
                idx[(batch, match, c)] = r
    return idx


def formula_label(center_factor: float, goal_factor: float) -> str:
    return f"cf{center_factor:.2f}_gf{goal_factor:.1f}"


def make_target(
    self_pos: dict[str, float],
    inside_target: dict[str, float],
    center_factor: float,
    goal_factor: float,
) -> dict[str, float]:
    ty = self_pos["y"] + (inside_target["y"] - self_pos["y"]) * center_factor
    sign = attack_sign_x(self_pos["x"])
    tx_base = inside_target["x"]
    fwd = {"x": tx_base + sign * 0.5, "y": inside_target["y"]}
    if dist_to_goal(fwd) > dist_to_goal(inside_target):
        tx = tx_base - sign * goal_factor
    else:
        tx = tx_base + sign * goal_factor
    return {"x": tx, "y": ty}


def build_formulas() -> list[tuple[str, float, float, str | None]]:
    """(label, center_factor, goal_factor, micro_alias)."""
    formulas: list[tuple[str, float, float, str | None]] = []
    for cf in CENTER_FACTORS:
        for gf in GOAL_FACTORS:
            alias = None
            if abs(cf - 1.0) < 1e-6 and abs(gf - 0.0) < 1e-6:
                alias = "base"
            formulas.append((formula_label(cf, gf), cf, gf, alias))
    formulas.extend(
        [
            ("center_step_50pct", 0.50, 0.0, "center_step_50pct"),
            ("lateral_center_half", 0.50, 0.0, "lateral_center_half"),
            ("conservative_inside_no_forward", 0.50, 0.0, None),
            ("conservative_inside_small_forward", 0.50, 0.5, None),
            ("conservative_inside_center_only", 0.50, 0.0, None),
            ("conservative_inside_goal_0_5_center_0_5", 0.50, 0.5, None),
            ("conservative_inside_goal_1_0_center_0_5", 0.50, 1.0, None),
        ]
    )
    return formulas


def micro_by_label(event: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for m in event.get("micro_variations") or []:
        lab = m.get("label")
        if lab:
            out[str(lab)] = m
    return out


def target_distance(a: dict[str, float], b: dict[str, float]) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def nearest_micro(
    target: dict[str, float], micro_list: list[dict], max_dist: float = 0.35
) -> dict | None:
    best: dict | None = None
    best_d = max_dist
    for m in micro_list:
        t = vec(m, "target")
        if not t:
            continue
        d = target_distance(target, t)
        if d < best_d:
            best_d = d
            best = m
    return best


def blend_micro(
    a: dict | None, b: dict | None, w: float
) -> dict[str, float | bool]:
    """Blend numeric micro metrics; w=0 -> a, w=1 -> b. Booleans: prefer safer side."""
    keys_float = (
        "nearest_opponent_to_target",
        "nearest_opponent_to_path",
        "danger_eval_proxy",
    )
    out: dict[str, float | bool] = {}
    for k in keys_float:
        va = float(a.get(k, 0) if a else 0)
        vb = float(b.get(k, 0) if b else 0)
        out[k] = va * (1.0 - w) + vb * w
    act_a = bool(a.get("actgen_reach_safe")) if a else False
    act_b = bool(b.get("actgen_reach_safe")) if b else False
    safe_a = bool(a.get("safe_proxy") or a.get("would_be_safe")) if a else False
    safe_b = bool(b.get("safe_proxy") or b.get("would_be_safe")) if b else False
    out["actgen_reach_safe"] = act_b if w >= 0.5 else act_a
    out["safe_proxy"] = safe_b if w >= 0.5 else safe_a
    return out


def classify_proxy_failure(
    actgen: bool,
    opp_tgt: float,
    opp_path: float,
    danger: float,
) -> str:
    if not actgen:
        return "target_not_reachable"
    if opp_tgt >= 0 and opp_tgt < TARGET_OPP_CLOSE:
        return "opponent_too_close_to_target"
    if opp_path >= 0 and opp_path < PATH_OPP_CLOSE:
        return "opponent_too_close_to_path"
    if danger > DANGER_HIGH:
        return "danger_eval_high"
    return ""


def proxy_safe(actgen: bool, opp_tgt: float, opp_path: float, danger: float) -> bool:
    return not classify_proxy_failure(actgen, opp_tgt, opp_path, danger)


def estimate_metrics(
    event: dict,
    self_pos: dict[str, float],
    inside_target: dict[str, float],
    target: dict[str, float],
    center_factor: float,
    goal_factor: float,
    micro_map: dict[str, dict],
    micro_list: list[dict],
    inside_intercept_margin: int,
) -> dict[str, Any]:
    anchor_dist = float(event.get("dist_to_goal", dist_to_goal(self_pos)))
    anchor_abs_y = float(event.get("abs_y", abs(self_pos["y"])))

    delta_abs_y = anchor_abs_y - abs(target["y"])
    delta_dist = dist_to_goal(self_pos) - dist_to_goal(target)
    lane = attack_lane(target["y"])

    logged = nearest_micro(target, micro_list)
    if logged:
        opp_tgt = float(logged.get("nearest_opponent_to_target", -1))
        opp_path = float(logged.get("nearest_opponent_to_path", -1))
        danger = float(logged.get("danger_eval_proxy", 0))
        actgen = bool(logged.get("actgen_reach_safe"))
        safe_proxy = bool(logged.get("safe_proxy") or logged.get("would_be_safe"))
        source = "logged_micro"
    else:
        base = micro_map.get("base")
        mid = micro_map.get("center_step_50pct") or micro_map.get("lateral_center_half")
        w = min(1.0, max(0.0, (1.0 - center_factor) / 0.5)) if center_factor < 1.0 else 0.0
        blended = blend_micro(base, mid, w)
        shift = target_distance(target, inside_target)
        opp_tgt = float(blended.get("nearest_opponent_to_target", 5.0)) + 0.12 * shift
        opp_path = float(blended.get("nearest_opponent_to_path", 5.0)) + 0.08 * shift
        danger = float(blended.get("danger_eval_proxy", 0))
        actgen = bool(blended.get("actgen_reach_safe"))
        safe_proxy = proxy_safe(actgen, opp_tgt, opp_path, danger)
        source = "interpolated"

    fail = classify_proxy_failure(actgen, opp_tgt, opp_path, danger)
    would_be_safe = safe_proxy and not fail

    action_intercept_risk = False
    if (
        would_be_safe
        and bool(event.get("inside_intercept_or_tackle_risk"))
        and center_factor >= 0.99
        and goal_factor <= 0.0
    ):
        action_intercept_risk = True
        would_be_safe = False
        fail = "intercept_or_tackle_risk"

    # Action-level intercept (CooperativeAction) — reported separately from geometry proxy.
    intercept_margin = inside_intercept_margin
    if would_be_safe:
        intercept_margin = max(intercept_margin, 1)
    elif fail == "intercept_or_tackle_risk" or action_intercept_risk:
        intercept_margin = min(intercept_margin, 0)
    opp_minus_ball_step = intercept_margin
    would_escape_wing = lane != "wing"
    would_still_be_wing = lane == "wing"
    line_disguised = is_line_dribble_disguised(self_pos, target, inside_target)

    return {
        "target": target,
        "delta_abs_y": delta_abs_y,
        "delta_dist_to_goal": delta_dist,
        "target_lane": lane,
        "nearest_opponent_to_target": opp_tgt,
        "nearest_opponent_to_path": opp_path,
        "danger_eval_proxy": danger,
        "safe_proxy": safe_proxy,
        "actgen_reachable": actgen,
        "intercept_margin": intercept_margin,
        "opp_minus_ball_step": opp_minus_ball_step,
        "would_be_safe": would_be_safe,
        "would_escape_wing": would_escape_wing,
        "would_still_be_wing": would_still_be_wing,
        "expected_bucket_change": bucket_change(anchor_dist, dist_to_goal(target)),
        "failure_reason": fail,
        "action_intercept_risk": action_intercept_risk,
        "metrics_source": source,
        "is_line_dribble_disguised": line_disguised,
    }


@dataclass
class FormulaAgg:
    label: str
    center_factor: float
    goal_factor: float
    tested: int = 0
    safe_count: int = 0
    delta_abs_y: list[float] = field(default_factory=list)
    delta_dist: list[float] = field(default_factory=list)
    intercept_margin: list[float] = field(default_factory=list)
    nearest_opp_target: list[float] = field(default_factory=list)
    leave_wing: int = 0
    still_wing: int = 0
    line_disguised: int = 0
    fail_reasons: Counter = field(default_factory=Counter)
    count_not_reachable: int = 0
    count_intercept: int = 0
    count_danger_high: int = 0

    def record(self, m: dict[str, Any]) -> None:
        self.tested += 1
        if m["would_be_safe"]:
            self.safe_count += 1
        self.delta_abs_y.append(float(m["delta_abs_y"]))
        self.delta_dist.append(float(m["delta_dist_to_goal"]))
        self.intercept_margin.append(float(m["intercept_margin"]))
        self.nearest_opp_target.append(float(m["nearest_opponent_to_target"]))
        if m["would_escape_wing"]:
            self.leave_wing += 1
        if m["would_still_be_wing"]:
            self.still_wing += 1
        if m["is_line_dribble_disguised"]:
            self.line_disguised += 1
        if not m["would_be_safe"]:
            fr = m.get("failure_reason") or "unknown"
            self.fail_reasons[fr] += 1
            if fr == "target_not_reachable":
                self.count_not_reachable += 1
            elif fr == "intercept_or_tackle_risk":
                self.count_intercept += 1
            elif fr == "danger_eval_high":
                self.count_danger_high += 1


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def score_formula(agg: FormulaAgg) -> float:
    if agg.tested == 0:
        return -1.0
    sr = agg.safe_count / agg.tested
    dy = median(agg.delta_abs_y) or 0.0
    dd = median(agg.delta_dist) or 0.0
    opp = median(agg.nearest_opp_target) or 0.0
    im = median(agg.intercept_margin) or 0.0
    wing_penalty = agg.leave_wing / agg.tested
    line_penalty = agg.line_disguised / agg.tested
    dist_penalty = max(0.0, abs(dd) - 1.0) if dd < 0 else max(0.0, dd - 1.0)
    return (
        sr * 4.0
        + min(dy, 2.0) * 1.5
        - dist_penalty * 1.2
        + min(opp, 10.0) * 0.05
        + min(im, 3.0) * 0.3
        - wing_penalty * 2.0
        - line_penalty * 2.5
    )


def meets_candidate(agg: FormulaAgg) -> bool:
    if agg.tested == 0:
        return False
    sr = agg.safe_count / agg.tested
    dy = median(agg.delta_abs_y) or 0.0
    dd = median(agg.delta_dist) or 0.0
    opp = median(agg.nearest_opp_target) or 0.0
    im = median(agg.intercept_margin) or 0.0
    dist_worsen = -dd if dd < 0 else 0.0
    return (
        sr >= CANDIDATE_CRITERIA["safe_rate_min"]
        and dy >= CANDIDATE_CRITERIA["median_delta_abs_y_min"]
        and dist_worsen <= CANDIDATE_CRITERIA["median_delta_dist_worsen_max"]
        and opp >= CANDIDATE_CRITERIA["median_nearest_opp_target_min"]
        and im >= CANDIDATE_CRITERIA["median_intercept_margin_min"]
        and agg.line_disguised / agg.tested < 0.5
    )


def print_report(roots: list[str], events: list[dict], choice_idx: dict) -> None:
    formulas = build_formulas()
    aggs: dict[str, FormulaAgg] = {}
    for lab, cf, gf, _ in formulas:
        aggs[lab] = FormulaAgg(lab, cf, gf)

    per_event_results: list[tuple[dict, dict[str, dict]]] = []
    original_safe = 0
    original_unsafe = 0

    for ev in events:
        self_pos = vec(ev, "self_pos")
        inside = vec(ev, "inside_target")
        if not self_pos or not inside:
            continue
        micro_map = micro_by_label(ev)
        micro_list = list(ev.get("micro_variations") or [])

        choice = choice_idx.get(
            (ev["_batch"], ev["_match"], int(ev.get("cycle", -1))), {}
        )
        inside_row = (choice.get("best_dribble_inside") or {}) if choice else {}
        inside_intercept = int(inside_row.get("normalized_intercept_margin", 0))
        if ev.get("inside_intercept_or_tackle_risk"):
            inside_intercept = min(inside_intercept, 0)

        if ev.get("inside_safe"):
            original_safe += 1
        else:
            original_unsafe += 1

        ev_out: dict[str, dict] = {}
        for lab, cf, gf, alias in formulas:
            target = make_target(self_pos, inside, cf, gf)
            m = estimate_metrics(
                ev, self_pos, inside, target, cf, gf, micro_map, micro_list, inside_intercept
            )
            if alias and alias in micro_map:
                mm = micro_map[alias]
                m["metrics_source"] = "micro_alias"
                m["nearest_opponent_to_target"] = float(
                    mm.get("nearest_opponent_to_target", m["nearest_opponent_to_target"])
                )
                m["nearest_opponent_to_path"] = float(
                    mm.get("nearest_opponent_to_path", m["nearest_opponent_to_path"])
                )
                m["danger_eval_proxy"] = float(mm.get("danger_eval_proxy", 0))
                m["actgen_reachable"] = bool(mm.get("actgen_reach_safe"))
                m["safe_proxy"] = bool(mm.get("safe_proxy") or mm.get("would_be_safe"))
                m["failure_reason"] = classify_proxy_failure(
                    m["actgen_reachable"],
                    m["nearest_opponent_to_target"],
                    m["nearest_opponent_to_path"],
                    m["danger_eval_proxy"],
                )
                m["would_be_safe"] = m["safe_proxy"] and not m["failure_reason"]
                if m["would_be_safe"]:
                    m["intercept_margin"] = max(int(m["intercept_margin"]), 1)
            ev_out[lab] = m
            aggs[lab].record(m)

        per_event_results.append((ev, ev_out))

    valid_roots = [r for r in roots if os.path.isdir(r)]

    print("=== BlockedWingConservativeInsideTargetSweep ===\n")

    print("A. Lote analisado")
    for r in valid_roots:
        n_valid = sum(1 for d in list_matches(r) if read_validation(d))
        print(f"  {r}")
        print(f"    valid_matches={n_valid}")
    if not events:
        print("  (nenhum safety_audit — verificar lote com binário BlockedWingInsideDribbleSafetyAudit)")

    print("\nB. Eventos inside auditados")
    print(f"  total={len(events)}  (deduped blocked_wing_inside_dribble_safety_audit)")

    print("\nC. Safety do inside original")
    print(f"  inside_safe={original_safe}  inside_unsafe={original_unsafe}")
    unsafe_reasons = Counter(
        ev.get("unsafe_reason") or "unknown"
        for ev in events
        if not ev.get("inside_safe")
    )
    for reason, n in unsafe_reasons.most_common():
        print(f"    {str(reason).encode('ascii', 'replace').decode()}: {n}")

    # Micro proxy at 50% center (logged in safety audit).
    micro50_safe = 0
    micro_conservative_union = 0
    for ev in events:
        mmap = micro_by_label(ev)
        if (mmap.get("center_step_50pct") or {}).get("safe_proxy") or (
            mmap.get("center_step_50pct") or {}
        ).get("would_be_safe"):
            micro50_safe += 1
        if any(
            (mmap.get(lab) or {}).get("safe_proxy")
            or (mmap.get(lab) or {}).get("would_be_safe")
            for lab in CONSERVATIVE_MICRO_LABELS
        ):
            micro_conservative_union += 1
    print(
        f"  micro center_step_50pct safe_proxy={micro50_safe}/{len(events)} "
        f"(actgen+opp+danger; sem M_generator_opp_minus_ball)"
    )
    print(
        f"  micro conservador (50pct|lateral_half) safe em >=1 variante="
        f"{micro_conservative_union}/{len(events)}"
    )
    micro_any_safe = sum(
        1
        for ev in events
        if any(
            (m.get("safe_proxy") or m.get("would_be_safe"))
            for m in (ev.get("micro_variations") or [])
        )
    )
    print(f"  qualquer micro_variation safe_proxy={micro_any_safe}/{len(events)}")
    action_intercept = int(unsafe_reasons.get("intercept_or_tackle_risk", 0))
    print(
        f"  unsafe_reason intercept_or_tackle_risk={action_intercept}/{len(events)}"
    )

    print("\nD. Tabela por fórmula de alvo")
    print(
        "  formula | tested | safe | rate | med_dY | med_dDist | med_opp | med_int | wing_out | "
        "not_reach | intercept | danger_hi | line_disg"
    )
    for lab, agg in sorted(aggs.items(), key=lambda x: -x[1].safe_count / max(1, x[1].tested)):
        sr = agg.safe_count / agg.tested if agg.tested else 0.0
        print(
            f"  {lab:36s} {agg.tested:5d} {agg.safe_count:4d} {sr:5.1%} "
            f"{median(agg.delta_abs_y) or 0:6.2f} {median(agg.delta_dist) or 0:7.2f} "
            f"{median(agg.nearest_opp_target) or 0:6.2f} {median(agg.intercept_margin) or 0:5.1f} "
            f"{agg.leave_wing:4d} {agg.count_not_reachable:5d} {agg.count_intercept:5d} "
            f"{agg.count_danger_high:5d} {agg.line_disguised:4d}"
        )

    ranked = sorted(aggs.values(), key=score_formula, reverse=True)
    best_rate = max(aggs.values(), key=lambda a: a.safe_count / max(1, a.tested))
    best_balance = ranked[0] if ranked else None

    print("\nE. Melhor fórmula por safe_rate")
    sr = best_rate.safe_count / best_rate.tested if best_rate.tested else 0
    print(
        f"  {best_rate.label}  safe_rate={sr:.1%}  safe={best_rate.safe_count}/{best_rate.tested}"
    )

    print("\nF. Melhor fórmula por equilíbrio safe + centralização")
    if best_balance:
        print(
            f"  {best_balance.label}  score={score_formula(best_balance):.2f}  "
            f"safe_rate={best_balance.safe_count / max(1, best_balance.tested):.1%}  "
            f"med_dY={median(best_balance.delta_abs_y) or 0:.2f}m  "
            f"med_dDist={median(best_balance.delta_dist) or 0:.2f}m"
        )

    candidates = [a for a in aggs.values() if meets_candidate(a)]
    print("\nG. Oportunidades reais estimadas (critérios dry-run)")
    print(
        f"  critérios: safe_rate>={CANDIDATE_CRITERIA['safe_rate_min']:.0%}, "
        f"med_dY>={CANDIDATE_CRITERIA['median_delta_abs_y_min']}m, "
        f"worsen<={CANDIDATE_CRITERIA['median_delta_dist_worsen_max']}m, "
        f"opp_tgt>={CANDIDATE_CRITERIA['median_nearest_opp_target_min']}m"
    )
    if candidates:
        for a in sorted(candidates, key=score_formula, reverse=True)[:8]:
            per_ev = sum(
                1
                for _, ev_out in per_event_results
                if ev_out.get(a.label, {}).get("would_be_safe")
            )
            print(
                f"    {a.label}: {per_ev}/{len(events)} eventos safe "
                f"(rate={a.safe_count / max(1, a.tested):.1%})"
            )
    else:
        print("    nenhuma fórmula atende todos os critérios simultaneamente")

    base_agg = aggs.get("cf1.00_gf0.0") or aggs.get("base")
    cf50 = aggs.get("cf0.50_gf0.0") or aggs.get("center_step_50pct")
    if base_agg and cf50:
        print(
            f"  referência: original(base) safe {base_agg.safe_count}/{base_agg.tested} "
            f"vs cf0.50_gf0.0 {cf50.safe_count}/{cf50.tested}"
        )

    # Top lists
    def ev_key(item: tuple[dict, dict[str, dict]]) -> tuple:
        ev, _ = item
        return (ev["_match"], int(ev.get("cycle", -1)))

    print("\n--- Top lists ---")

    best_conservative = "cf0.50_gf0.0"

    print(f"\n  Top 20: inside unsafe → conservador safe ({best_conservative})")
    rescued = []
    for ev, ev_out in per_event_results:
        if ev.get("inside_safe"):
            continue
        m = ev_out.get(best_conservative) or ev_out.get("cf0.50_gf0.0") or ev_out.get(
            "center_step_50pct"
        )
        if m and m.get("would_be_safe"):
            rescued.append(
                (
                    -float(m.get("delta_abs_y", 0)),
                    ev,
                    m,
                )
            )
    rescued.sort()
    for i, (_, ev, m) in enumerate(rescued[:20], 1):
        print(
            f"    {i}. {ev['_match']} c{ev.get('cycle')} reason={ev.get('unsafe_reason')} "
            f"dY={m['delta_abs_y']:.2f} dDist={m['delta_dist_to_goal']:.2f} lane={m['target_lane']}"
        )

    print("\n  Top 20: nenhuma variação safe (todas fórmulas)")
    none_safe = []
    for ev, ev_out in per_event_results:
        if any(m.get("would_be_safe") for m in ev_out.values()):
            continue
        none_safe.append(ev)
    for i, ev in enumerate(none_safe[:20], 1):
        print(f"    {i}. {ev['_match']} c{ev.get('cycle')} reason={ev.get('unsafe_reason')}")

    print("\n  Top 20: variação safe mas sai da wing")
    leave = []
    for ev, ev_out in per_event_results:
        for lab, m in ev_out.items():
            if m.get("would_be_safe") and m.get("would_escape_wing"):
                leave.append((lab, ev, m))
    for i, (lab, ev, m) in enumerate(leave[:20], 1):
        print(
            f"    {i}. {ev['_match']} c{ev.get('cycle')} formula={lab} lane={m['target_lane']} "
            f"dY={m['delta_abs_y']:.2f}"
        )

    print("\n  Top 20: safe mas melhora pouco (dY < 0.75m, não line disguised)")
    weak = []
    for ev, ev_out in per_event_results:
        for lab, m in ev_out.items():
            if (
                m.get("would_be_safe")
                and float(m.get("delta_abs_y", 0)) < 0.75
                and not m.get("is_line_dribble_disguised")
            ):
                weak.append((float(m["delta_abs_y"]), lab, ev, m))
    weak.sort()
    for i, (_, lab, ev, m) in enumerate(weak[:20], 1):
        print(
            f"    {i}. {ev['_match']} c{ev.get('cycle')} formula={lab} dY={m['delta_abs_y']:.2f} "
            f"dDist={m['delta_dist_to_goal']:.2f}"
        )

    print("\nH. Diagnóstico")
    orig_unsafe = original_unsafe
    cf50_safe_events = sum(
        1
        for _, ev_out in per_event_results
        if (ev_out.get("cf0.50_gf0.0") or {}).get("would_be_safe")
    )
    any_safe_events = sum(
        1
        for _, ev_out in per_event_results
        if any(m.get("would_be_safe") for m in ev_out.values())
    )

    if orig_unsafe >= len(events) * 0.7:
        print("  - Alvo inside original (gerador) é agressivo: maioria unsafe no 1º passo.")
    if unsafe_reasons.get("intercept_or_tackle_risk", 0) >= orig_unsafe * 0.5:
        print(
            "  - Gargalo principal: intercept/step budget (M_generator_opp_minus_ball), "
            "não só proximidade ao alvo."
        )
    if micro50_safe >= len(events) * 0.3:
        print(
            f"  - Versão conservadora (center 50%, goal 0) passa safe_proxy em "
            f"{micro50_safe}/{len(events)} eventos, mas a ação original falha "
            f"intercept/step em {action_intercept} casos (unsafe_reason)."
        )
    if cf50_safe_events >= orig_unsafe * 0.5:
        print(
            f"  - Sweep cf0.50_gf0.0: {cf50_safe_events}/{orig_unsafe} unsafe→proxy safe."
        )
    elif any_safe_events > 0:
        print(
            f"  - Apenas {any_safe_events}/{len(events)} eventos têm alguma fórmula safe; "
            "ajuste pequeno ajuda parcialmente."
        )
    else:
        print("  - Nenhuma fórmula pequena passa safe_proxy: cut-in deve ser pausado neste contexto.")

    if candidates:
        print(f"  - {len(candidates)} fórmula(s) atendem critérios candidatos para próximo estudo de gerador.")
    if best_balance and best_balance.line_disguised > best_balance.tested * 0.4:
        print("  - Cuidado: fórmulas top podem ser wing-line disfarçadas (pouca redução abs_y).")

    print("\nI. Próximo experimento recomendado (sem implementar comportamento)")
    print("  1) Não A/B BlockedWingInsideDribblePreference.")
    if candidates:
        top = sorted(candidates, key=score_formula, reverse=True)[0]
        print(
            f"  2) Prototipar alvo gerador dry-run: {top.label} "
            f"(cf={top.center_factor}, gf={top.goal_factor}) em simulador/offline."
        )
    else:
        print(
            "  2) Coletar 3–5 partidas válidas adicionais; revalidar sweep antes de mexer no gerador."
        )
    print(
        "  3) Se implementar alvo: priorizar center_factor~0.5, goal_factor<=1.0; "
        "validar intercept_margin>=1 em logs, não só nearest_opp>=5m."
    )
    print("  4) Manter progressive_pass / suporte como frentes separadas do cut-in.")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="BlockedWingConservativeInsideTargetSweep dry-run analysis"
    )
    ap.add_argument(
        "--roots",
        nargs="+",
        default=DEFAULT_ROOTS,
        help="batch archive roots (default: safety_collect lote)",
    )
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]
    if not roots:
        raise SystemExit("no valid --roots directories")
    events = load_safety_events(roots)
    choice_idx = build_choice_index(roots)
    print_report(roots, events, choice_idx)


if __name__ == "__main__":
    main()
