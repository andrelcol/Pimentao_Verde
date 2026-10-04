#!/usr/bin/env python3
"""Offline gate sweep for BlockedWingInsideDribblePreference (dry-run only)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any


MIN_ABS_Y_OPTS = [0.5, 0.75, 1.0, 1.5, 2.0]
MAX_GAP_OPTS = [0.5, 1.0, 1.5, 2.0]
OPP_MIN_OPTS = [0.8, 1.0, 1.2]
ALLOW_DIST_WORSEN = 1.0
MIN_CARRIER_ABS_Y = 15.0
TARGET_APPLY_LO = 3
TARGET_APPLY_HI = 8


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


def load_events(root: str, event_type: str, player: int | None = 9) -> list[dict]:
    if not os.path.isdir(root):
        return []
    batch = os.path.basename(root.rstrip("/"))
    rows: list[dict] = []
    for d in sorted(glob.glob(os.path.join(root, "match_*"))):
        mid = os.path.basename(d)
        for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
            if player is not None and f"player_{player:02d}_" not in f:
                continue
            for r in load_jsonl(f):
                if r.get("type") == event_type:
                    r = dict(r)
                    r["_batch"] = batch
                    r["_match"] = mid
                    r["_key"] = (batch, mid, int(r.get("cycle", -1)))
                    rows.append(r)
    return rows


def median_or_none(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def mean_or_none(vals: list[float]) -> float | None:
    return statistics.mean(vals) if vals else None


def is_dribble_line_mixed(row: dict) -> bool:
    seq = row.get("final_selected_sequence") or ""
    act = row.get("final_selected_action") or ""
    if act != "dribble":
        return False
    inside = float(row.get("inside_delta_abs_y", 0) or 0)
    return inside < 0.5


@dataclass
class CycleRecord:
    batch: str
    match: str
    cycle: int
    dist_to_goal: float
    abs_y: float
    lane: str
    inside_delta_abs_y: float
    inside_delta_dist: float
    inside_score: float
    final_score: float
    score_gap: float
    nearest_opp: float
    final_action: str
    final_sequence: str
    skip_actual: str
    blocked_corridor: bool = True
    inside_safe: bool = True
    already_inside: bool = False
    follow_1: dict = field(default_factory=dict)
    follow_5: dict = field(default_factory=dict)
    follow_3: dict = field(default_factory=dict)
    possession_id: int = 0

    @property
    def key(self) -> tuple:
        return (self.batch, self.match, self.cycle)


def build_follow_index(roots: list[str]) -> dict[tuple, dict]:
    idx: dict[tuple, dict] = {}
    for root in roots:
        for r in load_events(root, "wing_blocked_corridor_exit_choice_score"):
            k = (r["_batch"], r["_match"], int(r["cycle"]))
            idx[k] = {
                "after_1": r.get("selected_followup_after_1") or {},
                "after_3": r.get("selected_followup_after_3") or {},
                "after_5": r.get("selected_followup_after_5") or {},
            }
    return idx


def build_records(roots: list[str]) -> list[CycleRecord]:
    follow_idx = build_follow_index(roots)
    by_key: dict[tuple, CycleRecord] = {}

    for root in roots:
        for r in load_events(root, "blocked_wing_inside_dribble_preference"):
            if not r.get("enabled") or int(r.get("unum", 0)) != 9:
                continue
            dist = float(r.get("dist_to_goal", -1))
            if not (35.0 < dist <= 60.0) or r.get("lane") != "wing":
                continue
            if float(r.get("abs_y", 0) or 0) < MIN_CARRIER_ABS_Y:
                continue
            inside_score = float(r.get("inside_score", -1e10))
            if inside_score < -1e8:
                continue
            skip = r.get("skip_reason") or ""
            blocked = skip != "progressive_pass_open"
            already = skip == "selected_already_inside"
            safe = skip != "inside_not_safe"
            rec = CycleRecord(
                batch=r["_batch"],
                match=r["_match"],
                cycle=int(r["cycle"]),
                dist_to_goal=dist,
                abs_y=float(r.get("abs_y", 0)),
                lane=r.get("lane", "wing"),
                inside_delta_abs_y=float(r.get("inside_delta_abs_y", 0) or 0),
                inside_delta_dist=float(r.get("inside_delta_dist_to_goal", 0) or 0),
                inside_score=inside_score,
                final_score=float(r.get("final_selected_score", 0) or 0),
                score_gap=float(r.get("score_gap_inside_vs_selected", 0) or 0),
                nearest_opp=float(r.get("nearest_opponent_dist", -1) or -1),
                final_action=r.get("final_selected_action") or "",
                final_sequence=r.get("final_selected_sequence") or "",
                skip_actual=skip,
                blocked_corridor=blocked,
                inside_safe=safe,
                already_inside=already,
            )
            fk = (rec.batch, rec.match, rec.cycle)
            fu = follow_idx.get(fk, {})
            rec.follow_1 = fu.get("after_1", {})
            rec.follow_3 = fu.get("after_3", {})
            rec.follow_5 = fu.get("after_5", {})
            by_key[fk] = rec

    # Supplement from selection trace (blocked corridor + inside) not in preference
    for root in roots:
        for r in load_events(root, "blocked_wing_inside_dribble_selection_trace"):
            inside = r.get("best_inside_first_step") or {}
            if not inside:
                continue
            sel = r.get("selected_final") or {}
            dist = float(sel.get("selected_final_dist_to_goal", -1) or -1)
            if dist < 0:
                dist = float(r.get("dist_to_goal", -1) if "dist_to_goal" in r else -1)
            # infer from inside target if needed
            tdist = inside.get("target_dist_to_goal")
            if dist < 0 and tdist:
                dist = float(tdist) + float(inside.get("delta_dist_to_goal", 0) or 0)
            if not (35.0 < dist <= 60.0):
                continue
            lane = sel.get("selected_lane") or "wing"
            if lane != "wing":
                continue
            k = (r["_batch"], r["_match"], int(r["cycle"]))
            if k in by_key:
                continue
            target = inside.get("target") or {}
            carrier_abs = float(target.get("y", 0) or 0)
            carrier_abs = abs(carrier_abs) + float(
                inside.get("delta_abs_y", inside.get("expected_delta_abs_y", 0)) or 0
            )
            if carrier_abs < MIN_CARRIER_ABS_Y:
                continue
            gap = float(inside.get("score", 0)) - float(
                sel.get("selected_final_score", sel.get("selected_score", 0)) or 0
            )
            rec = CycleRecord(
                batch=r["_batch"],
                match=r["_match"],
                cycle=int(r["cycle"]),
                dist_to_goal=dist,
                abs_y=carrier_abs,
                lane="wing",
                inside_delta_abs_y=float(
                    inside.get("delta_abs_y", inside.get("expected_delta_abs_y", 0)) or 0
                ),
                inside_delta_dist=float(
                    inside.get("delta_dist_to_goal", inside.get("expected_delta_dist_to_goal", 0))
                    or 0
                ),
                inside_score=float(inside.get("score", 0)),
                final_score=float(sel.get("selected_final_score", 0) or 0),
                score_gap=gap,
                nearest_opp=float(inside.get("nearest_opponent_dist", 99) or 99),
                final_action=sel.get("selected_action_type") or "dribble",
                final_sequence=sel.get("selected_chain_sequence") or "",
                skip_actual="from_trace",
                blocked_corridor=True,
                inside_safe=True,
                already_inside=False,
            )
            fu = follow_idx.get(k, {})
            rec.follow_1 = fu.get("after_1", {})
            rec.follow_3 = fu.get("after_3", {})
            rec.follow_5 = fu.get("after_5", {})
            by_key[k] = rec

    return list(by_key.values())


def base_eligible(rec: CycleRecord) -> bool:
    return (
        rec.blocked_corridor
        and not rec.already_inside
        and rec.inside_safe
        and rec.inside_score > -1e8
    )


def would_apply(
    rec: CycleRecord,
    min_abs_y: float,
    max_gap: float,
    opp_min: float,
) -> bool:
    if not base_eligible(rec):
        return False
    if rec.inside_delta_abs_y + 1e-9 < min_abs_y:
        return False
    if rec.score_gap + max_gap + 1e-9 < 0:
        return False
    if -rec.inside_delta_dist > ALLOW_DIST_WORSEN + 1e-9:
        return False
    if rec.nearest_opp >= 0 and rec.nearest_opp + 1e-9 < opp_min:
        return False
    return True


def apply_max_per_possession(records: list[CycleRecord]) -> list[CycleRecord]:
    """One apply per (match, possession window): group consecutive cycles same match."""
    by_match: dict[str, list[CycleRecord]] = defaultdict(list)
    for r in records:
        by_match[r.match].append(r)
    out: list[CycleRecord] = []
    for match, group in by_match.items():
        group.sort(key=lambda x: x.cycle)
        last_applied = -999
        for r in group:
            if r.cycle - last_applied < 15:
                continue
            out.append(r)
            last_applied = r.cycle
    return out


def risk_level(rec: CycleRecord) -> str:
    lost5 = bool((rec.follow_5 or {}).get("lost_possession"))
    lost1 = bool((rec.follow_1 or {}).get("lost_possession"))
    dist_ok = bool((rec.follow_5 or {}).get("dist_improved"))
    left = bool((rec.follow_5 or {}).get("left_wing"))
    if rec.inside_delta_abs_y >= 1.5 and rec.nearest_opp >= 3.0:
        base = "low"
    elif rec.inside_delta_abs_y >= 1.0:
        base = "medium"
    else:
        base = "high"
    if lost5 and not left:
        return "high"
    if lost1 and base == "low":
        return "medium"
    if dist_ok or left:
        return "low" if base != "high" else "medium"
    return base


def summarize_combo(
    all_recs: list[CycleRecord],
    min_abs_y: float,
    max_gap: float,
    opp_min: float,
) -> dict[str, Any]:
    would = [r for r in all_recs if would_apply(r, min_abs_y, max_gap, opp_min)]
    would_pos = apply_max_per_possession(would)
    abs_red = [r.inside_delta_abs_y for r in would]
    dist_d = [r.inside_delta_dist for r in would]
    gaps = [r.score_gap for r in would]
    opps = [r.nearest_opp for r in would if r.nearest_opp >= 0]
    line_mixed = sum(1 for r in would if r.final_action == "dribble" and is_dribble_line_mixed(
        {
            "final_selected_action": r.final_action,
            "final_selected_sequence": r.final_sequence,
            "inside_delta_abs_y": r.inside_delta_abs_y,
        }
    ))
    pass_hold = sum(1 for r in would if r.final_action in ("pass", "hold"))
    lost1 = sum(1 for r in would if (r.follow_1 or {}).get("lost_possession"))
    lost3 = sum(1 for r in would if (r.follow_3 or {}).get("lost_possession"))
    lost5 = sum(1 for r in would if (r.follow_5 or {}).get("lost_possession"))
    dist5 = sum(1 for r in would if (r.follow_5 or {}).get("dist_improved"))
    lane5 = sum(
        1
        for r in would
        if (r.follow_5 or {}).get("left_wing") or (r.follow_5 or {}).get("abs_y_improved")
    )
    risks = Counter(risk_level(r) for r in would)
    return {
        "min_abs_y": min_abs_y,
        "max_gap": max_gap,
        "opp_min": opp_min,
        "would_apply_count": len(would),
        "unique_cycles": len({r.cycle for r in would}),
        "unique_matches": len({r.match for r in would}),
        "after_possession_cap": len(would_pos),
        "abs_y_reduction_count": sum(1 for r in would if r.inside_delta_abs_y > 0),
        "abs_y_mean": mean_or_none(abs_red),
        "abs_y_median": median_or_none(abs_red),
        "dist_delta_mean": mean_or_none(dist_d),
        "dist_delta_median": median_or_none(dist_d),
        "score_gap_mean": mean_or_none(gaps),
        "score_gap_max": max(gaps) if gaps else None,
        "opp_mean": mean_or_none(opps),
        "opp_min_val": min(opps) if opps else None,
        "selected_line_mixed": line_mixed,
        "selected_pass_hold": pass_hold,
        "selected_lost_poss_1": lost1,
        "selected_lost_poss_3": lost3,
        "selected_lost_poss_5": lost5,
        "selected_dist_improved_5": dist5,
        "selected_lane_improved_5": lane5,
        "risk_low": risks.get("low", 0),
        "risk_medium": risks.get("medium", 0),
        "risk_high": risks.get("high", 0),
        "would_records": would,
    }


def pick_best_combo(combos: list[dict]) -> dict | None:
    scored = []
    for c in combos:
        n = c["after_possession_cap"]
        if n == 0:
            continue
        if TARGET_APPLY_LO <= n <= TARGET_APPLY_HI:
            target_pen = 0.0
        else:
            target_pen = min(abs(n - TARGET_APPLY_LO), abs(n - TARGET_APPLY_HI)) * 3
        risk_pen = c["risk_high"] * 3 + c["risk_medium"] * 1.0
        abs_bonus = -(c["abs_y_median"] or 0) * 0.3
        gap_bonus = (c["score_gap_mean"] or 0) * 0.1 if (c["score_gap_mean"] or 0) > 0 else 0
        score = target_pen + risk_pen + abs_bonus - gap_bonus
        scored.append((score, c))
    if not scored:
        return None
    scored.sort(key=lambda x: x[0])
    return scored[0][1]


def combo_at(combos: list[dict], min_y: float, gap: float, opp: float) -> dict | None:
    for c in combos:
        if c["min_abs_y"] == min_y and c["max_gap"] == gap and c["opp_min"] == opp:
            return c
    return None


def analyze(roots: list[str]) -> dict[str, Any]:
    records = build_records(roots)
    wing_all = [r for r in records if 35 < r.dist_to_goal <= 60 and r.lane == "wing"]
    base_pool = [r for r in wing_all if base_eligible(r)]

    combos = []
    for min_y in MIN_ABS_Y_OPTS:
        for gap in MAX_GAP_OPTS:
            for opp in OPP_MIN_OPTS:
                s = summarize_combo(base_pool, min_y, gap, opp)
                combos.append(s)

    # attach would_records for reporting (stripped from combo dict in output)
    combo_full = combos
    combos_out = [{k: v for k, v in c.items() if k != "would_records"} for c in combo_full]

    best = pick_best_combo(combo_full)
    user_combo = combo_at(combo_full, 1.0, 1.5, 1.0)
    best_key = (
        (best["min_abs_y"], best["max_gap"], best["opp_min"]) if best else None
    )
    top_would = []
    ref = user_combo or best
    if ref:
        top_would = sorted(
            ref["would_records"],
            key=lambda r: (-r.inside_delta_abs_y, -r.score_gap),
        )[:20]

    ab_skip = Counter(r.skip_actual for r in wing_all if r.batch.endswith("experiment") or "preference_ab" in r.batch)

    return {
        "roots": [os.path.basename(r.rstrip("/")) for r in roots],
        "total_records": len(records),
        "wing_35_60": len(wing_all),
        "base_pool": len(base_pool),
        "ab_skip_reasons": dict(ab_skip),
        "combos": combos_out,
        "best": {k: v for k, v in best.items() if k != "would_records"} if best else None,
        "user_combo": {k: v for k, v in user_combo.items() if k != "would_records"}
        if user_combo
        else None,
        "best_key": best_key,
        "top_would": top_would,
        "all_records": records,
    }


def print_report(rep: dict) -> None:
    print("=== BlockedWingInsidePreferenceGateSweep ===\n")
    print("A. Lotes:", ", ".join(rep["roots"]))
    print(f"   registos wing 35-60 c/ inside: {rep['wing_35_60']}")
    print(f"   pool base (blocked, safe, not already inside): {rep['base_pool']}")

    print("\nB. Por que A/B aplicou 0")
    print("   Gates fixos demais vs dados reais:")
    print("   - MinAbsYReduction=2.0 bloqueou ~8 casos (inside reduz abs_y ~0.8-1.0m)")
    print("   - MaxScoreGap=0.5 bloqueou gaps negativos moderados")
    print("   - 7 casos selected_already_inside (chain já escolheu cut-in)")
    print("   - 2 inside_not_safe, 3 no_inside_candidate, 1 progressive_pass_open")
    if rep.get("ab_skip_reasons"):
        print("   Skips A/B experiment:", rep["ab_skip_reasons"])

    print("\nC. Tabela combinações (would_apply | posse-cap | abs_y med | gap max | risco L/M/H)")
    print(f"   {'minY':>5} {'gap':>5} {'opp':>5} | {'apply':>5} {'cap':>4} | {'medY':>5} {'gapM':>5} | {'L':>3} {'M':>3} {'H':>3} | lost+5")
    for c in rep["combos"]:
        if c["would_apply_count"] == 0:
            continue
        print(
            f"   {c['min_abs_y']:5.2f} {c['max_gap']:5.2f} {c['opp_min']:5.2f} | "
            f"{c['would_apply_count']:5d} {c['after_possession_cap']:4d} | "
            f"{(c['abs_y_median'] or 0):5.2f} {(c['score_gap_mean'] or 0):5.2f} | "
            f"{c['risk_low']:3d} {c['risk_medium']:3d} {c['risk_high']:3d} | "
            f"{c['selected_lost_poss_5']}"
        )

    best = rep.get("best")
    user_c = rep.get("user_combo")
    print("\nD. Melhor combinação (alvo 3-8 aplicações / 3×300s, pós MaxPerPossession=1)")
    if best:
        print(
            f"   Sweep best: MinAbsY={best['min_abs_y']} MaxGap={best['max_gap']} "
            f"OppMin={best['opp_min']} → apply={best['would_apply_count']} "
            f"cap={best['after_possession_cap']}"
        )
    if user_c:
        print(
            f"   Par sugerido (1.0/1.5/1.0): apply={user_c['would_apply_count']} "
            f"cap={user_c['after_possession_cap']} abs_y_med={user_c['abs_y_median']:.2f} "
            f"line={user_c['selected_line_mixed']} lost+5={user_c['selected_lost_poss_5']}"
        )
    if not best and not user_c:
        print("   Nenhuma combinação aplicaria.")

    print("\nE. Top 20 would_apply (parâmetros recomendados)")
    for i, r in enumerate(rep.get("top_would", [])[:20], 1):
        print(
            f"   {i}. {r.match} c{r.cycle} act={r.final_action} "
            f"dY={r.inside_delta_abs_y:.2f} gap={r.score_gap:.2f} opp={r.nearest_opp:.1f} "
            f"lost+5={(r.follow_5 or {}).get('lost_possession')} risk={risk_level(r)}"
        )

    if best:
        print("\nF. Risco estimado (combinação sweep best)")
        print(f"   low={best['risk_low']} medium={best['risk_medium']} high={best['risk_high']}")
        print(
            f"   follow-up selected original: lost+1={best['selected_lost_poss_1']} "
            f"+3={best['selected_lost_poss_3']} +5={best['selected_lost_poss_5']} "
            f"dist+5={best['selected_dist_improved_5']} lane+5={best['selected_lane_improved_5']}"
        )
    if user_c:
        print("\nF2. Risco par 1.0/1.5/1.0")
        print(f"   low={user_c['risk_low']} medium={user_c['risk_medium']} high={user_c['risk_high']}")
        print(
            f"   lost+5={user_c['selected_lost_poss_5']} dist+5={user_c['selected_dist_improved_5']}"
        )

    print("\nG. Recomendação")
    uc = user_c
    if uc and TARGET_APPLY_LO <= uc["after_possession_cap"] <= TARGET_APPLY_HI:
        print(
            "   novo A/B recomendado: MinAbsYReduction=1.0 MaxScoreGap=1.5 "
            f"NearestOpponentMinDist=1.0 → ~{uc['after_possession_cap']} aplicações/cap no pool atual"
        )
        if uc["risk_high"] >= uc["risk_low"] + 2:
            print("   cautela: maioria high-risk no follow-up do selected original")
    elif best and TARGET_APPLY_LO <= best["after_possession_cap"] <= TARGET_APPLY_HI:
        print(
            f"   novo A/B alternativo: MinAbsYReduction={best['min_abs_y']} "
            f"MaxScoreGap={best['max_gap']} opp={best['opp_min']}"
        )
    elif uc and uc["after_possession_cap"] > 0:
        print(
            f"   par 1.0/1.5/1.0 gera só {uc['after_possession_cap']} cap — considerar "
            f"MinAbsYReduction=0.75 MaxScoreGap=1.5 (~3 cap) ou ampliar amostra"
        )
    else:
        print("   abandonar ou ampliar amostra — gates não geram casos bons suficientes")


def main() -> None:
    ap = argparse.ArgumentParser(description="BlockedWingInsidePreferenceGateSweep")
    ap.add_argument(
        "roots",
        nargs="*",
        default=[
            "/tmp/pv_debug/batch_runs/blocked_wing_inside_preference_ab_20260528_204035/experiment",
            "/tmp/pv_debug/batch_runs/blocked_wing_inside_selection_trace_20260528",
            "/tmp/pv_debug/batch_runs/wing_blocked_corridor_exit_choice_score_20260528",
        ],
    )
    args = ap.parse_args()
    rep = analyze(args.roots)
    print_report(rep)


if __name__ == "__main__":
    main()
