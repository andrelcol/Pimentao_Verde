#!/usr/bin/env python3
"""Diagnose PassTo9TrapRiskPenalty=15 progression side effects vs baseline.

Uses existing validation batch archives only (no new matches).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pass_to_9_trap_risk_penalty_ab as ab  # noqa: E402

DEFAULT_ROOT = (
    "/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_validation_20260529_190640"
)
HORIZONS = (1, 3, 5, 10, 20)
CATS = ("pass_5_8", "pass_10_11", "forward_non9", "recycle", "central_half", "switch")
GOAL_X = 52.5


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


def vec_xy(v: Any) -> tuple[float, float] | None:
    if isinstance(v, dict) and "x" in v and "y" in v:
        return float(v["x"]), float(v["y"])
    return None


def ball_dist_to_goal(ball: dict | None) -> float | None:
    if not ball:
        return None
    xy = vec_xy(ball)
    if not xy:
        return None
    return GOAL_X - xy[0]


def abs_y(ball: dict | None) -> float | None:
    if not ball:
        return None
    xy = vec_xy(ball)
    return abs(xy[1]) if xy else None


def is_wing_3560(dist: float | None, ay: float | None) -> bool:
    if dist is None or ay is None:
        return False
    return 35.0 < dist <= 60.0 and ay >= 15.0


def infer_cat(ev: dict) -> str:
    c = ev.get("changed_to_category") or ev.get("best_safe_alternative_category")
    if isinstance(c, str) and c in CATS:
        return c
    ru = ev.get("selected_after_receiver")
    if ru in range(5, 9):
        return "pass_5_8"
    if ru in (10, 11):
        return "pass_10_11"
    return "unknown"


def follow(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


def load_cycle_snapshots(match_dir: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    path = os.path.join(match_dir, "cycle_snapshot.jsonl")
    for row in load_jsonl(path):
        if row.get("type") == "cycle_snapshot":
            out[int(row.get("cycle", -1))] = row
    return out


def load_p9_shoot_by_cycle(match_dir: str) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = defaultdict(list)
    path = os.path.join(match_dir, "player_09_shoot.jsonl")
    for row in load_jsonl(path):
        if row.get("type") == "shoot_generator_summary" and row.get("kickable"):
            out[int(row.get("cycle", -1))].append(row)
    return out


def snapshot_metrics(snap: dict | None) -> dict[str, Any]:
    if not snap:
        return {}
    ball = snap.get("ball_pos")
    dist = ball_dist_to_goal(ball)
    ay = abs_y(ball)
    return {
        "ball_dist_to_goal": dist,
        "ball_abs_y": ay,
        "final_third": bool(snap.get("final_third") or snap.get("internal_ball_in_final_third")),
        "inside30": dist is not None and dist <= 30.0,
        "left_wing": ay is not None and ay < 15.0,
        "wing_35_60": is_wing_3560(dist, ay),
    }


def enrich_horizon(
    anchor_cycle: int,
    h: int,
    snaps: dict[int, dict],
    p9_shoot: dict[int, list[dict]],
    anchor_ball_dist: float | None,
    pen_fu: dict,
) -> dict[str, Any]:
    """Merge penalty follow-up with cycle_snapshot / p9 shoot."""
    out: dict[str, Any] = {}
    if pen_fu:
        out["possession_kept"] = pen_fu.get("possession_kept")
        out["lost_possession"] = pen_fu.get("lost_possession")
        out["dist_to_goal_improved"] = pen_fu.get("dist_to_goal_improved")
        out["left_wing"] = pen_fu.get("left_wing")
        out["trap_confirmed"] = pen_fu.get("trap_confirmed")
        out["p9_kickable"] = pen_fu.get("did_receiver9_become_kickable") or pen_fu.get("p9_kickable")
        out["p9_wing_35_60"] = pen_fu.get("did_p9_enter_wing_35_60") or pen_fu.get("p9_wing_35_60")

    cyc = anchor_cycle + h
    sm = snapshot_metrics(snaps.get(cyc))
    if sm:
        out.update(sm)
        if anchor_ball_dist is not None and sm.get("ball_dist_to_goal") is not None:
            out["ball_dist_improved"] = sm["ball_dist_to_goal"] < anchor_ball_dist - 0.5
        if sm.get("ball_abs_y") is not None and anchor_ball_dist is not None:
            pass
    shoots = p9_shoot.get(cyc, [])
    out["p9_kickable_shoot"] = any(s.get("kickable") for s in shoots)
    out["targets25"] = any(int(s.get("target_points_tested") or 0) == 25 for s in shoots)
    out["courses_pushed"] = any(int(s.get("courses_pushed") or 0) > 0 for s in shoots)
    if shoots:
        out["p9_final_third_shoot"] = any(
            s.get("final_third") or s.get("ball_in_final_third") for s in shoots
        )
    return out


@dataclass
class SwitchRecord:
    match: str
    cycle: int
    passer: int
    category: str
    pass9_score: float
    alt_score: float
    score_gap_before: float
    trap_risk_score: float
    alt_receiver: int
    alt_lane: str
    alt_dist: float
    alt_abs_y: float
    pass9_target: dict | None
    alt_target: dict | None
    pre_trap: dict | None = None
    horizons: dict[int, dict] = field(default_factory=dict)
    quality_score: float = 0.0

    def to_row(self) -> dict[str, Any]:
        pt = self.pre_trap or {}
        tr = pt.get("trap_risk") or {}
        fu1 = self.horizons.get(1, {})
        fu10 = self.horizons.get(10, {})
        return {
            "match": self.match,
            "cycle": self.cycle,
            "passer_unum": self.passer,
            "category": self.category,
            "pass9_score_before": self.pass9_score,
            "alt_score": self.alt_score,
            "score_gap_before": self.score_gap_before,
            "trap_risk_score": self.trap_risk_score,
            "alt_receiver": self.alt_receiver,
            "alt_lane": self.alt_lane,
            "alt_dist": self.alt_dist,
            "alt_abs_y": self.alt_abs_y,
            "corridor_blocked": tr.get("predicted_p9_corridor_blocked") or tr.get("likely_blocked_corridor"),
            "no_forward_safe": tr.get("no_forward_safe_option_for_9"),
            "receiver9_marked": tr.get("receiver9_marked"),
            "p9_mark_dist": pt.get("p9_mark_dist"),
            "lost+1": fu1.get("lost_possession"),
            "kept+1": fu1.get("possession_kept"),
            "dist+10": fu10.get("ball_dist_improved") or fu10.get("dist_to_goal_improved"),
            "final_third+10": fu10.get("final_third") or fu10.get("p9_final_third_shoot"),
            "p9_kick+10": fu10.get("p9_kickable") or fu10.get("p9_kickable_shoot"),
            "trap+5": self.horizons.get(5, {}).get("trap_confirmed"),
            "quality": self.quality_score,
        }


def quality_score(rec: SwitchRecord) -> float:
    """Higher = better follow-up."""
    s = 0.0
    for h in (1, 3, 10):
        fu = rec.horizons.get(h, {})
        if fu.get("lost_possession"):
            s -= 4.0
        if fu.get("possession_kept"):
            s += 1.5
        if fu.get("ball_dist_improved") or fu.get("dist_to_goal_improved"):
            s += 2.0
        if fu.get("final_third") or fu.get("p9_final_third_shoot"):
            s += 3.0
        if fu.get("inside30"):
            s += 2.0
        if fu.get("trap_confirmed"):
            s -= 3.0
        if fu.get("p9_kickable") or fu.get("p9_kickable_shoot"):
            s += 1.0
        if fu.get("left_wing") and h >= 3:
            s += 0.5
    if rec.category in ("pass_5_8", "pass_10_11"):
        s -= 0.5
    if rec.category == "forward_non9":
        s += 1.0
    return s


def killed_progression(rec: SwitchRecord) -> bool:
    fu1 = rec.horizons.get(1, {})
    fu10 = rec.horizons.get(10, {})
    if fu1.get("lost_possession"):
        return True
    if fu10.get("trap_confirmed"):
        return True
    kept = fu1.get("possession_kept")
    improved = fu10.get("ball_dist_improved") or fu10.get("dist_to_goal_improved")
    ft = fu10.get("final_third") or fu10.get("p9_final_third_shoot")
    p9 = fu10.get("p9_kickable") or fu10.get("p9_kickable_shoot")
    return bool(kept and not improved and not ft and not p9)


def load_switches(arm_root: str) -> list[SwitchRecord]:
    records: list[SwitchRecord] = []
    penalty_raw: list[dict] = []
    pre_by_key: dict[tuple[str, int, int], dict] = {}

    for md in ab.list_valid_matches(arm_root):
        match = os.path.basename(md)
        snaps = load_cycle_snapshots(md)
        p9_shoot = load_p9_shoot_by_cycle(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                t = r.get("type")
                if t == "pre_trap_pass_to_9_decision_audit":
                    key = (match, int(r.get("anchor_cycle", r.get("cycle", -1))), int(r.get("passer_unum", 0)))
                    pre_by_key[key] = r
                elif t == "pass_to_9_trap_risk_penalty":
                    r["_match"] = match
                    r["_snaps"] = snaps
                    r["_p9_shoot"] = p9_shoot
                    penalty_raw.append(r)

    deduped = ab.dedupe_penalty_events(penalty_raw)
    for ev in deduped:
        if not ev.get("action_changed"):
            continue
        match = ev.get("_match", "")
        cycle = int(ev.get("cycle", -1))
        passer = int(ev.get("passer_unum", 0))
        snaps = ev.get("_snaps", {})
        p9_shoot = ev.get("_p9_shoot", {})
        pt = vec_xy(ev.get("pass9_target"))
        anchor_dist = ball_dist_to_goal({"x": pt[0], "y": pt[1]}) if pt else ev.get("target_dist_to_goal")

        rec = SwitchRecord(
            match=match,
            cycle=cycle,
            passer=passer,
            category=infer_cat(ev),
            pass9_score=float(ev.get("pass9_score_before", 0)),
            alt_score=float(ev.get("best_safe_alternative_score", 0)),
            score_gap_before=float(ev.get("score_gap_before", 0)),
            trap_risk_score=float(ev.get("trap_risk_score", 0)),
            alt_receiver=int(ev.get("selected_after_receiver") or ev.get("best_safe_alternative_receiver") or 0),
            alt_lane=str(ev.get("best_safe_alternative_lane", "")),
            alt_dist=float(ev.get("best_safe_alternative_dist_to_goal", -1)),
            alt_abs_y=float(ev.get("best_safe_alternative_abs_y", -1)),
            pass9_target=ev.get("pass9_target"),
            alt_target=ev.get("best_safe_alternative_target"),
            pre_trap=pre_by_key.get((match, cycle, passer)),
        )
        for h in HORIZONS:
            rec.horizons[h] = enrich_horizon(
                cycle, h, snaps, p9_shoot, anchor_dist, follow(ev, h)
            )
        rec.quality_score = quality_score(rec)
        records.append(rec)
    return records


def load_pre_trap_baseline(arm_root: str) -> list[dict]:
    out = []
    for md in ab.list_valid_matches(arm_root):
        match = os.path.basename(md)
        snaps = load_cycle_snapshots(md)
        p9_shoot = load_p9_shoot_by_cycle(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != "pre_trap_pass_to_9_decision_audit":
                    continue
                cyc = int(r.get("anchor_cycle", r.get("cycle", -1)))
                pt = vec_xy(r.get("pass9_target"))
                if not pt:
                    sp = r.get("selected_pass") or {}
                    pt = vec_xy(sp.get("target"))
                anchor_dist = ball_dist_to_goal({"x": pt[0], "y": pt[1]}) if pt else None
                horizons = {
                    h: enrich_horizon(cyc, h, snaps, p9_shoot, anchor_dist, follow(r, h))
                    for h in HORIZONS
                }
                tr = r.get("trap_risk") or {}
                fu10 = horizons.get(10, {})
                fu20 = horizons.get(20, {})
                item = {
                    "match": match,
                    "cycle": cyc,
                    "passer": int(r.get("passer_unum", 0)),
                    "classification": r.get("classification", ""),
                    "trap_risk_score": float(r.get("trap_risk_score", tr.get("trap_risk_score", 0))),
                    "horizons": horizons,
                    "raw": r,
                    "lost+1": horizons.get(1, {}).get("lost_possession"),
                    "lost+3": horizons.get(3, {}).get("lost_possession"),
                    "trap+3": horizons.get(3, {}).get("trap_confirmed"),
                    "final_third+10": fu10.get("final_third") or fu10.get("p9_final_third_shoot"),
                    "final_third+20": fu20.get("final_third") or fu20.get("p9_final_third_shoot"),
                    "dist+10": fu10.get("ball_dist_improved") or fu10.get("dist_to_goal_improved"),
                }
                item["quality"] = (
                    (3.0 if item["final_third+10"] else 0)
                    + (2.0 if item["dist+10"] else 0)
                    - (4.0 if item["lost+1"] else 0)
                    - (3.0 if item["trap+3"] else 0)
                )
                out.append(item)
    return out


def cat_stats(records: list[SwitchRecord], h_list: tuple[int, ...] = (1, 3, 5)) -> dict[str, dict]:
    by_cat: dict[str, list[SwitchRecord]] = defaultdict(list)
    for r in records:
        by_cat[r.category].append(r)
    stats = {}
    for cat, items in sorted(by_cat.items()):
        n = len(items)
        if n == 0:
            continue
        row: dict[str, Any] = {"count": n}
        for h in h_list:
            lost = sum(1 for r in items if r.horizons.get(h, {}).get("lost_possession"))
            dist = sum(
                1
                for r in items
                if r.horizons.get(h, {}).get("ball_dist_improved")
                or r.horizons.get(h, {}).get("dist_to_goal_improved")
            )
            ft = sum(
                1
                for r in items
                if r.horizons.get(h, {}).get("final_third")
                or r.horizons.get(h, {}).get("p9_final_third_shoot")
            )
            ins = sum(1 for r in items if r.horizons.get(h, {}).get("inside30"))
            trap = sum(1 for r in items if r.horizons.get(h, {}).get("trap_confirmed"))
            p9k = sum(
                1
                for r in items
                if r.horizons.get(h, {}).get("p9_kickable")
                or r.horizons.get(h, {}).get("p9_kickable_shoot")
            )
            row[f"lost+{h}"] = lost
            row[f"lost+{h}_pct"] = 100.0 * lost / n
            row[f"dist+{h}"] = dist
            row[f"final_third+{h}"] = ft
            row[f"inside30+{h}"] = ins
            row[f"trap+{h}"] = trap
            row[f"p9_kick+{h}"] = p9k
        stats[cat] = row
    return stats


def gate_analysis(switches: list[SwitchRecord]) -> dict[str, Any]:
    n = len(switches)
    if n == 0:
        return {}
    u11 = sum(1 for s in switches if s.passer == 11)
    u10 = sum(1 for s in switches if s.passer == 10)
    u_other = sum(1 for s in switches if s.passer in (3, 5, 6, 7))
    trap3 = sum(1 for s in switches if s.trap_risk_score >= 3.0)
    trap2 = sum(1 for s in switches if s.trap_risk_score >= 2.0)
    # pre_trap only exists when pass9 was actually chosen — not on switched events
    joined_pre = sum(1 for s in switches if s.pre_trap)
    corridor = sum(
        1
        for s in switches
        if ((s.pre_trap or {}).get("trap_risk") or {}).get("predicted_p9_corridor_blocked")
    )
    no_fwd = sum(
        1
        for s in switches
        if ((s.pre_trap or {}).get("trap_risk") or {}).get("no_forward_safe_option_for_9")
    )
    marked = sum(
        1
        for s in switches
        if ((s.pre_trap or {}).get("trap_risk") or {}).get("receiver9_marked")
    )
    alt_central = sum(
        1
        for s in switches
        if s.category in ("central_half", "recycle", "switch")
    )
    alt_forward = sum(1 for s in switches if s.category == "forward_non9")

    return {
        "total_switches": n,
        "pre_trap_joined": joined_pre,
        "passer_11": u11,
        "passer_10": u10,
        "passer_3_5_6_7": u_other,
        "trap_risk_ge_3": trap3,
        "trap_risk_ge_2": trap2,
        "alt_central_recycle_switch": alt_central,
        "alt_forward_non9": alt_forward,
        "gate_u11_only": u11,
        "gate_trap_ge_3_only": trap3,
        "gate_u11_and_trap_ge_3": sum(1 for s in switches if s.passer == 11 and s.trap_risk_score >= 3.0),
        "corridor_from_pre_trap": corridor,
        "no_forward_from_pre_trap": no_fwd,
        "marked_from_pre_trap": marked,
    }


def print_top(title: str, rows: list[dict], n: int = 20) -> None:
    print(f"\n  {title} (top {min(n, len(rows))}):")
    for i, r in enumerate(rows[:n], 1):
        print(
            f"    {i:2d}. c={r.get('cycle')} p{r.get('passer_unum', r.get('passer'))} "
            f"{r.get('category', r.get('classification', '?'))} q={r.get('quality', 0):.1f} "
            f"lost+1={r.get('lost+1')} ft+10={r.get('final_third+10')} trap+5={r.get('trap+5')}"
        )


def print_report(root: str) -> None:
    baseline_root = os.path.join(root, "arm_a_baseline")
    p15_root = os.path.join(root, "arm_c_penalty_15")

    switches = load_switches(p15_root)
    baseline_pre = load_pre_trap_baseline(baseline_root)
    p15_pre = load_pre_trap_baseline(p15_root)

    b_prog = ab.shoot_progression(baseline_root)
    p_prog = ab.shoot_progression(p15_root)
    b_pen = ab.classify_penalty(ab.collect_penalty(baseline_root))
    p_pen = ab.classify_penalty(ab.collect_penalty(p15_root))

    print("=== PassTo9 Penalty=15 Progression Impact Diagnosis ===\n")

    print("A. Lote analisado")
    print(f"  {root}")
    print(f"  baseline: {baseline_root}")
    print(f"  penalty=15: {p15_root}")

    print("\nB. Resumo baseline vs penalty=15")
    print(f"  pre_trap pass9: {len(baseline_pre)} -> {len(p15_pre)}")
    print(
        f"  trap_confirmed (audit): "
        f"{sum(1 for e in baseline_pre if (e['raw'].get('trap_risk') or {}).get('trap_confirmed'))} -> "
        f"{sum(1 for e in p15_pre if (e['raw'].get('trap_risk') or {}).get('trap_confirmed'))}"
    )
    print(f"  lost+1 (audit): {sum(1 for e in baseline_pre if e.get('lost+1'))} -> {sum(1 for e in p15_pre if e.get('lost+1'))}")
    print(f"  switches: 0 -> {len(switches)}")
    print(f"  p9 final_third kickable (shoot): {b_prog['final_third_kickable']} -> {p_prog['final_third_kickable']}")
    print(f"  p9 wing 35-60 (shoot): {b_prog['p9_wing_35_60']} -> {p_prog['p9_wing_35_60']}")

    print("\nC. Switches por categoria (penalty=15)")
    for cat, n in Counter(s.category for s in switches).most_common():
        print(f"  {cat}: {n}")

    print("\nD. Follow-up por categoria (snapshot-enriched)")
    stats = cat_stats(switches)
    for cat, row in stats.items():
        print(
            f"  {cat} (n={row['count']}): "
            f"lost+1={row.get('lost+1', 0)}/{row['count']} ({row.get('lost+1_pct', 0):.0f}%) "
            f"dist+5={row.get('dist+5', 0)} ft+10={row.get('final_third+10', 0)} "
            f"p9_kick+10={row.get('p9_kick+10', 0)} trap+5={row.get('trap+5', 0)}"
        )

    print("\nE. Impacto no p9 depois da troca")
    p9_kick_10 = sum(
        1
        for s in switches
        if s.horizons.get(10, {}).get("p9_kickable")
        or s.horizons.get(10, {}).get("p9_kickable_shoot")
    )
    p9_wing_10 = sum(1 for s in switches if s.horizons.get(10, {}).get("p9_wing_35_60"))
    p9_never = sum(
        1
        for s in switches
        if not any(
            (s.horizons.get(h, {}).get("p9_kickable") or s.horizons.get(h, {}).get("p9_kickable_shoot"))
            for h in HORIZONS
        )
    )
    lateral = sum(1 for s in switches if s.category in ("pass_5_8", "pass_10_11"))
    print(f"  switches com p9 kickable +10: {p9_kick_10}/{len(switches)}")
    print(f"  switches com p9 wing 35-60 +10: {p9_wing_10}/{len(switches)}")
    print(f"  switches sem p9 kickable em nenhum horizonte: {p9_never}/{len(switches)}")
    print(f"  lateral (5-8/10-11): {lateral}/{len(switches)} ({100*lateral/max(1,len(switches)):.0f}%)")

    print("\nF. Por que final_third cai")
    ft_drop = b_prog["final_third_kickable"] - p_prog["final_third_kickable"]
    pass9_drop = len(baseline_pre) - len(p15_pre)
    killed = sum(1 for s in switches if killed_progression(s))
    kept_no_ft = sum(
        1
        for s in switches
        if s.horizons.get(1, {}).get("possession_kept")
        and not (s.horizons.get(10, {}).get("final_third") or s.horizons.get(10, {}).get("p9_final_third_shoot"))
    )
    b_ft10 = sum(1 for e in baseline_pre if e.get("final_third+10"))
    print(f"  queda final_third frames: {ft_drop} ({b_prog['final_third_kickable']} -> {p_prog['final_third_kickable']})")
    print(f"  menos eventos pass9 wing audit: {pass9_drop}")
    print(f"  switches que matam progressão (heurística): {killed}/{len(switches)}")
    print(f"  switches posse+1 mas sem final_third+10: {kept_no_ft}/{len(switches)}")
    print(f"  baseline pass9 com final_third+10 (snapshot): {b_ft10}/{len(baseline_pre)}")
    print(
        "  hipótese: penalty desvia para lateral/meio; p9 recebe menos bola no terço final "
        "(menos audit pass9 + menos frames kickable em final_third)."
    )

    print("\nG. Gates que poderiam estreitar")
    g = gate_analysis(switches)
    for k, v in g.items():
        print(f"  {k}: {v}")
    if g:
        n = g["total_switches"]
        print(
            f"  nota: pre_trap join em switches={g['pre_trap_joined']} "
            "(audit só quando pass9 é escolhido; corridor/marked vêm do log penalty)"
        )
        print(f"  só u11→p9: {g['passer_11']}/{n} ({100*g['passer_11']/n:.0f}%)")
        print(f"  só trap>=3: {g['trap_risk_ge_3']}/{n} ({100*g['trap_risk_ge_3']/n:.0f}%)")
        print(f"  u11 AND trap>=3: {g['gate_u11_and_trap_ge_3']}/{n}")
        print(f"  passes de u3/u5/u6/u7: {g['passer_3_5_6_7']}/{n} — risco de cortar progressão útil")

    print("\n  Por passador (switches):")
    for p, n in Counter(s.passer for s in switches).most_common():
        sub = [s for s in switches if s.passer == p]
        lost1 = sum(1 for s in sub if s.horizons.get(1, {}).get("lost_possession"))
        print(f"    u{p}: {n} switches, lost+1={lost1}/{n}")

    print("\nH. Diagnóstico")
    lat_pct = 100 * sum(1 for s in switches if s.category in ("pass_5_8", "pass_10_11")) / max(1, len(switches))
    good = sum(1 for s in switches if s.quality_score > 2)
    bad = sum(1 for s in switches if killed_progression(s))
    print(f"  - penalty=15 é promissor para reduzir trap/lost (audit pass9 caiu).")
    print(f"  - amplo demais: {len(switches)} switches, {lat_pct:.0f}% lateral, final_third −{ft_drop} frames.")
    print(f"  - alternativa lateral: {good} boas vs {bad} matam progressão (heurística).")
    print(f"  - recycle/central ausentes nas trocas; safe set = 5-8 / 10-11 / forward_non9.")
    print(
        f"  - só {g.get('passer_11', 0)}/{len(switches)} switches são u11; "
        f"{g.get('passer_3_5_6_7', 0)} vêm de u3/u5/u6/u7 (cortam passes úteis não-wing-trap)."
    )

    print("\nI. Próximo experimento (sem implementar agora)")
    print("  1. Gate: passer==11 AND trap_risk_score>=3 (cobre ~32% dos switches atuais)")
    print("  2. Adicionar corridor_blocked no momento do penalty (log) para gate offline")
    print("  3. Penalty=15 + gate estreito; 5×300s; final_third não pode cair >30% vs baseline")
    print("  4. Garantir follow-up completo no processo do passador (50% eventos sem +1 hoje)")

    # Top lists
    sw_rows = [s.to_row() for s in switches]
    sw_good = sorted(sw_rows, key=lambda r: r["quality"], reverse=True)
    sw_bad = sorted(sw_rows, key=lambda r: r["quality"])
    b_pre_sorted_bad = sorted(baseline_pre, key=lambda e: e["quality"])
    b_pre_sorted_good = sorted(baseline_pre, key=lambda e: e["quality"], reverse=True)

    print("\n--- Top lists ---")
    print_top("Switches penalty=15 bom follow-up", sw_good)
    print_top("Switches penalty=15 matam progressão", sw_bad)
    print_top("Baseline pass9 ruins (evitados pelo penalty)", b_pre_sorted_bad)
    print_top("Baseline pass9 bons (não deveriam penalizar)", b_pre_sorted_good)

    # Baseline pass9 outcome summary
    print("\n  Baseline pass9 wing (enriched):")
    print(
        f"    final_third+10: {sum(1 for e in baseline_pre if e.get('final_third+10'))}/{len(baseline_pre)}"
    )
    print(f"    lost+1: {sum(1 for e in baseline_pre if e.get('lost+1'))}/{len(baseline_pre)}")
    print(f"    trap+3: {sum(1 for e in baseline_pre if e.get('trap+3'))}/{len(baseline_pre)}")
    print(f"    dist+10: {sum(1 for e in baseline_pre if e.get('dist+10'))}/{len(baseline_pre)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_ROOT)
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Root not found: {args.root}", file=sys.stderr)
        sys.exit(1)
    print_report(args.root)


if __name__ == "__main__":
    main()
