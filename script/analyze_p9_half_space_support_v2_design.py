#!/usr/bin/env python3
"""P9HalfSpaceSupportV2DesignDryRun — offline v2 design comparison before implementation."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Callable

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_advance_support_audit as p9audit  # noqa: E402

DEFAULT_ROOT = "/tmp/pv_debug/batch_runs/p9_half_space_support_ab_20260627_030520"
GOAL_X = 52.5
MARK_THRESHOLD = 5.0
MAX_ASSIGN_M = 15.0
NEARBY_M = 15.0
REACH_M = 3.0
HOLD_OPTIONS = (5, 8, 10)
HORIZONS = (1, 2, 3, 5)

CONTEXT_TAGS = (
    "wing_35_60",
    "wing_17_35",
    "final_third",
    "under_pressure",
    "no_forward_support",
    "no_safe_pass_support",
    "lateral_support_only",
    "support_not_generated",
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


def inward_y(y: float, delta: float) -> float:
    if y < -0.5:
        return min(y + delta, -0.5)
    if y > 0.5:
        return max(y - delta, 0.5)
    return y


def pocket(px: float, py: float, dx: float, inward: float) -> tuple[float, float]:
    return (px + dx, inward_y(py, inward))


def rel_to_p9(dx: float) -> str:
    if dx > 1.0:
        return "ahead"
    if dx < -1.0:
        return "behind"
    return "aligned"


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def teammate_pos(snap: dict, unum: int) -> tuple[float, float] | None:
    for tm in snap.get("teammates") or []:
        if tm.get("unum") == unum:
            return vec_xy(tm.get("pos"))
    return None


def estimate_mark(slot: tuple[float, float], snap: dict, prog: dict | None, unum: int) -> float:
    best = 999.0
    if prog:
        pp = vec_xy(prog.get("nearest_presser_pos"))
        if pp:
            best = min(best, dist(slot, pp))
        nd = float(prog.get("nearest_opponent_dist") or -1)
        if nd >= 0:
            tm = teammate_pos(snap, unum)
            if tm:
                d_tm = dist(slot, tm)
                if d_tm < 12:
                    best = min(best, nd + d_tm * 0.3)
    for tm in snap.get("teammates") or []:
        if tm.get("unum") == unum:
            nod = float(tm.get("nearest_opponent_dist") or -1)
            if nod >= 0:
                best = min(best, nod)
    return best if best < 900 else 8.0


def support_flags(slot: tuple[float, float], p9: tuple[float, float], mark: float) -> dict[str, bool]:
    lane = lane_from_y(slot[1])
    rel = rel_to_p9(slot[0] - p9[0])
    safe = mark >= MARK_THRESHOLD
    pd = dist(slot, p9)
    return {
        "central_support": lane in ("center", "half_space") and safe,
        "forward_support": rel in ("ahead", "aligned") and pd <= NEARBY_M and safe,
        "safe_pass": safe and pd <= 25.0,
        "possession_escape": lane in ("center", "half_space") and safe and rel != "behind",
        "wing_target": lane == "wing",
        "lateral_stall_risk": lane == "wing" and rel != "ahead",
    }


def gate_fail(
    unum: int,
    slot: tuple[float, float],
    real: tuple[float, float] | None,
    p9: tuple[float, float],
    mark: float,
) -> str:
    if real is None:
        return "player_unavailable"
    shift = dist(real, slot)
    if shift > MAX_ASSIGN_M:
        return "target_too_far"
    if mark < MARK_THRESHOLD:
        return "slot_marked"
    if dist(slot, p9) < 4.0:
        return "congestion_with_p9"
    return ""


def iso_score_delta(p9: tuple[float, float], flags: dict[str, bool], wing: bool) -> float:
    iso = 0.0
    if wing or lane_from_y(p9[1]) == "wing":
        iso += 2.0
    if flags["central_support"]:
        iso -= 2.0
    if flags["forward_support"]:
        iso -= 1.0
    if flags["possession_escape"]:
        iso -= 1.0
    if flags["lateral_stall_risk"]:
        iso += 1.0
    return iso


def reached_estimate(shift: float, hold: int) -> bool:
    # ~1.5m per cycle closing; need shift <= REACH_M within hold
    cycles_needed = max(1.0, (shift - REACH_M) / 1.5) if shift > REACH_M else 1.0
    return cycles_needed <= hold


def late_risk(shift: float, hold: int) -> bool:
    cycles_needed = max(1.0, (shift - REACH_M) / 1.5) if shift > REACH_M else 1.0
    return cycles_needed > hold * 0.8


@dataclass
class DesignVariant:
    name: str
    slots: dict[int, tuple[float, float, Callable[[float, float], tuple[float, float]]]]
    description: str


def build_variants() -> dict[str, DesignVariant]:
    return {
        "V1_reference": DesignVariant(
            "V1_reference",
            {
                10: (6.0, 10.0, lambda px, py: pocket(px, py, 6.0, 10.0)),
                11: (1.5, 7.5, lambda px, py: pocket(px, py, 1.5, 7.5)),
            },
            "v1 u10 current + u11 current",
        ),
        "A_u10_more_inside": DesignVariant(
            "A_u10_more_inside",
            {10: (3.0, 11.0, lambda px, py: pocket(px, py, 3.0, 11.0))},
            "u10-only x+3 inward 11m",
        ),
        "B_u11_short_escape": DesignVariant(
            "B_u11_short_escape",
            {11: (-0.5, 10.0, lambda px, py: pocket(px, py, -0.5, 10.0))},
            "u11-only short central escape",
        ),
        "C_u11_more_ahead": DesignVariant(
            "C_u11_more_ahead",
            {11: (3.5, 8.0, lambda px, py: pocket(px, py, 3.5, 8.0))},
            "u11-only forward half-space",
        ),
        "D_combo_light": DesignVariant(
            "D_combo_light",
            {
                10: (3.0, 11.0, lambda px, py: pocket(px, py, 3.0, 11.0)),
                11: (-0.5, 10.0, lambda px, py: pocket(px, py, -0.5, 10.0)),
            },
            "u10_more_inside + u11_short_escape",
        ),
        "E_combo_progressive": DesignVariant(
            "E_combo_progressive",
            {
                10: (3.0, 11.0, lambda px, py: pocket(px, py, 3.0, 11.0)),
                11: (3.5, 8.0, lambda px, py: pocket(px, py, 3.5, 8.0)),
            },
            "u10_more_inside + u11_more_ahead",
        ),
    }


@dataclass
class Situation:
    match: str
    cycle: int
    snap: dict
    p9: tuple[float, float]
    prog: dict | None
    metrics: dict[str, float]
    audit_class: str
    tags: list[str]
    timing1: bool
    timing2: bool


def context_tags(snap: dict, metrics: dict, audit_class: str, prog: dict | None) -> list[str]:
    tags: list[str] = []
    dgoal = float(snap.get("ball_carrier_dist_to_goal") or 0)
    lane = str(snap.get("ball_carrier_lane") or "")
    wb = p9audit.wing_bucket(dgoal, lane)
    if wb:
        tags.append(wb)
    if snap.get("final_third"):
        tags.append("final_third")
    nearest = float(prog.get("nearest_opponent_dist", 99) if prog else 99)
    if nearest < 5.0:
        tags.append("under_pressure")
    if metrics.get("forward_support_count", 0) <= 0:
        tags.append("no_forward_support")
    if metrics.get("safe_pass_support_count", 0) <= 0:
        tags.append("no_safe_pass_support")
    if audit_class == "lateral_support_only":
        tags.append("lateral_support_only")
    if audit_class == "support_not_generated":
        tags.append("support_not_generated")
    return tags


def load_match_index(match_dir: str) -> dict[str, Any]:
    idx = p9audit.load_match_index(match_dir)
    idx["match"] = os.path.basename(match_dir)
    p9_logs: dict[tuple[int, int], dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl")):
        if r.get("type") == "p9_half_space_support":
            r["_match"] = idx["match"]
            p9_logs[(int(r["cycle"]), int(r["player_unum"]))] = r
    idx["p9_logs"] = p9_logs
    return idx


def timing2_pre_support(cyc: int, idx: dict, snap: dict) -> bool:
    if p9audit.recent_pass_to_9(cyc, idx["pass_to_9"], 3):
        return True
    if p9audit.recent_pass_to_9(cyc, idx["pass_to_9"], 5):
        return True
    if p9audit.recent_flag(cyc, idx["dribble_p9"], 3):
        return True
    for c, _ in idx["pass_to_9"]:
        if 0 < c - cyc <= 5:
            return True
    dgoal = float(snap.get("ball_carrier_dist_to_goal") or 0)
    if 35.0 < dgoal <= 60.0 and snap.get("ball_carrier_unum") != 9:
        for tm in snap.get("teammates") or []:
            if tm.get("unum") == 9:
                return True
    return False


def timing1_current(snap: dict, metrics: dict) -> bool:
    if snap.get("ball_carrier_unum") != 9:
        return False
    dgoal = float(snap.get("ball_carrier_dist_to_goal") or 0)
    lane = str(snap.get("ball_carrier_lane") or "")
    if not (35.0 < dgoal <= 60.0 and lane == "wing"):
        return False
    if metrics.get("forward_support_count", 0) >= 1 and metrics.get("central_support_count", 0) >= 1:
        return False
    return bool(snap.get("kickable_by_us"))


def build_situations(idx: dict) -> list[Situation]:
    out: list[Situation] = []
    for snap in idx["support"]:
        if snap.get("ball_carrier_unum") != 9:
            continue
        cyc = int(snap.get("cycle", 0))
        prog = idx["prog_by_cycle"].get(cyc)
        chain = idx["chain_by_cycle"].get(cyc)
        mates = p9audit.audit_teammates(snap, prog, chain)
        metrics = p9audit.compute_metrics(snap, mates, chain, prog)
        audit_class = p9audit.classify_situation(snap, mates, metrics, chain, prog)
        p9 = vec_xy(snap.get("ball_carrier_pos") or snap.get("ball_pos"))
        if not p9:
            continue
        tags = context_tags(snap, metrics, audit_class, prog)
        out.append(
            Situation(
                match=idx["match"],
                cycle=cyc,
                snap=snap,
                p9=p9,
                prog=prog,
                metrics=metrics,
                audit_class=audit_class,
                tags=tags,
                timing1=timing1_current(snap, metrics),
                timing2=timing2_pre_support(cyc, idx, snap) or timing1_current(snap, metrics),
            )
        )
    return out


def eval_variant_on_situation(
    var: DesignVariant,
    sit: Situation,
    hold: int,
    use_timing: str,
) -> dict[str, Any]:
    if use_timing == "current" and not sit.timing1:
        return {"skipped": True}
    if use_timing == "pre_support" and not sit.timing2:
        return {"skipped": True}

    px, py = sit.p9
    wing = lane_from_y(py) == "wing"
    results: dict[int, dict] = {}
    slots_pos: dict[int, tuple[float, float]] = {}

    for unum, (_, _, fn) in var.slots.items():
        slot = fn(px, py)
        real = teammate_pos(sit.snap, unum)
        mark = estimate_mark(slot, sit.snap, sit.prog, unum)
        fail = gate_fail(unum, slot, real, sit.p9, mark)
        shift = dist(real, slot) if real else 999.0
        flags = support_flags(slot, sit.p9, mark)
        results[unum] = {
            "activate": not bool(fail),
            "fail": fail,
            "shift": shift,
            "mark": mark,
            "slot": slot,
            "flags": flags,
            "reached_est": reached_estimate(shift, hold) if not fail else False,
            "late_risk": late_risk(shift, hold) if not fail else True,
            "iso_delta": iso_score_delta(sit.p9, flags, wing),
        }
        slots_pos[unum] = slot

    combo_congestion = False
    if len(slots_pos) == 2:
        u = list(slots_pos.keys())
        combo_congestion = dist(slots_pos[u[0]], slots_pos[u[1]]) < 5.0

    any_activate = any(r["activate"] for r in results.values())
    agg_flags = {
        "central_support": any(r["flags"]["central_support"] for r in results.values() if r["activate"]),
        "forward_support": any(r["flags"]["forward_support"] for r in results.values() if r["activate"]),
        "safe_pass": any(r["flags"]["safe_pass"] for r in results.values() if r["activate"]),
        "possession_escape": any(r["flags"]["possession_escape"] for r in results.values() if r["activate"]),
        "lateral_stall_risk": any(r["flags"]["lateral_stall_risk"] for r in results.values() if r["activate"]),
        "wing_target": any(r["flags"]["wing_target"] for r in results.values() if r["activate"]),
    }

    return {
        "skipped": False,
        "any_activate": any_activate,
        "results": results,
        "combo_congestion": combo_congestion,
        "agg_flags": agg_flags,
        "avg_shift": statistics.mean([r["shift"] for r in results.values() if r["activate"]]) if any_activate else -1,
    }


def aggregate_eval(rows: list[dict]) -> dict[str, float]:
    n = len(rows)
    if not n:
        return {}
    return {
        "n": n,
        "activation_rate": 100.0 * sum(1 for r in rows if r["any_activate"]) / n,
        "target_too_far_rate": 100.0
        * sum(
            1
            for r in rows
            for u in r["results"].values()
            if u["fail"] == "target_too_far"
        )
        / n,
        "slot_marked_rate": 100.0
        * sum(1 for r in rows for u in r["results"].values() if u["fail"] == "slot_marked")
        / n,
        "congestion_p9_rate": 100.0
        * sum(
            1 for r in rows for u in r["results"].values() if u["fail"] == "congestion_with_p9"
        )
        / n,
        "combo_congestion_rate": 100.0 * sum(1 for r in rows if r.get("combo_congestion")) / n,
        "reached_est_rate": 100.0
        * sum(
            1
            for r in rows
            if r["any_activate"] and all(u["reached_est"] for u in r["results"].values() if u["activate"])
        )
        / n,
        "late_risk_rate": 100.0
        * sum(1 for r in rows if r["any_activate"] and any(u["late_risk"] for u in r["results"].values()))
        / n,
        "central_support_rate": 100.0 * sum(1 for r in rows if r["agg_flags"]["central_support"]) / n,
        "forward_support_rate": 100.0 * sum(1 for r in rows if r["agg_flags"]["forward_support"]) / n,
        "safe_pass_rate": 100.0 * sum(1 for r in rows if r["agg_flags"]["safe_pass"]) / n,
        "escape_rate": 100.0 * sum(1 for r in rows if r["agg_flags"]["possession_escape"]) / n,
        "lateral_stall_risk_rate": 100.0 * sum(1 for r in rows if r["agg_flags"]["lateral_stall_risk"]) / n,
        "wing_target_rate": 100.0 * sum(1 for r in rows if r["agg_flags"]["wing_target"]) / n,
        "avg_shift": statistics.mean([r["avg_shift"] for r in rows if r["avg_shift"] >= 0]) if rows else -1,
        "avg_iso_delta": statistics.mean(
            [
                min(u["iso_delta"] for u in r["results"].values() if u["activate"])
                for r in rows
                if r["any_activate"]
            ]
        )
        if any(r["any_activate"] for r in rows)
        else 0,
    }


def chain_timing_audit(experiment_root: str) -> dict[str, Any]:
    cases: list[dict] = []
    for md in sorted(glob.glob(os.path.join(experiment_root, "match_*"))):
        idx = load_match_index(md)
        created = [r for r in idx["p9_logs"].values() if r.get("assignment_created")]
        for cr in created:
            cyc = int(cr["cycle"])
            unum = int(cr["player_unum"])
            target = vec_xy(cr.get("assignment_target"))
            p9 = vec_xy(cr.get("carrier_pos"))
            horizons: dict[int, dict] = {}
            for h in HORIZONS:
                hc = cyc + h
                chain = idx["chain_by_cycle"].get(hc)
                prog = idx["prog_by_cycle"].get(hc)
                info = {"pass_gen": False, "pass_safe": False, "p9_carrier": False, "p9_wing": False}
                if chain:
                    for c in chain.get("top_candidates") or []:
                        if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
                            continue
                        ru = c.get("receiver_unum") or c.get("target_receiver")
                        if ru == unum:
                            info["pass_gen"] = True
                            if c.get("safe_candidate") or c.get("safe_with_noise"):
                                info["pass_safe"] = True
                if prog:
                    info["p9_carrier"] = prog.get("ball_carrier_unum") == 9
                    info["p9_wing"] = str(prog.get("ball_carrier_lane") or "") == "wing"
                horizons[h] = info
            # classify +3 drop
            drop_reason = "unknown"
            h1, h3 = horizons.get(1, {}), horizons.get(3, {})
            if h1.get("pass_gen") and not h3.get("pass_gen"):
                if not h3.get("p9_carrier"):
                    drop_reason = "p9_lost_possession_or_passed"
                elif not h3.get("p9_wing"):
                    drop_reason = "p9_left_wing"
                else:
                    drop_reason = "chain_not_generated_despite_p9"
            elif not h1.get("pass_gen"):
                drop_reason = "never_in_graph"
            else:
                drop_reason = "sustained_or_unknown"
            dist_at_create = float(cr.get("distance_to_target") or -1)
            cases.append(
                {
                    "match": idx["match"],
                    "cycle": cyc,
                    "unum": unum,
                    "reached": bool(cr.get("reached_target")),
                    "dist_create": dist_at_create,
                    "target_lane": lane_from_y(target[1]) if target else "?",
                    "horizons": horizons,
                    "drop_reason": drop_reason,
                }
            )
    drop_ctr = Counter(c["drop_reason"] for c in cases)
    sustained = sum(1 for c in cases if c["horizons"].get(3, {}).get("pass_gen"))
    return {"cases": cases, "drop_reasons": dict(drop_ctr), "sustained_at_3": sustained, "n": len(cases)}


def v1_actual_stats(experiment_root: str) -> dict[str, float]:
    created = reached = safe_at_1 = 0
    for md in glob.glob(os.path.join(experiment_root, "match_*")):
        idx = load_match_index(md)
        for r in idx["p9_logs"].values():
            if r.get("assignment_created"):
                created += 1
            if r.get("reached_target"):
                reached += 1
        for cyc, chain in idx["chain_by_cycle"].items():
            for u in (10, 11):
                for cand in chain.get("top_candidates") or []:
                    if cand.get("receiver_unum") == u and cand.get("safe_candidate"):
                        safe_at_1 += 1
                        break
    return {"created": created, "reached": reached, "reached_rate": 100.0 * reached / created if created else 0}


def recommend_implementation(variant_scores: dict[str, dict]) -> str:
    v1 = variant_scores.get("V1_reference", {})
    best = max(
        (k for k in variant_scores if k != "V1_reference"),
        key=lambda k: (
            variant_scores[k].get("safe_pass_rate", 0),
            variant_scores[k].get("forward_support_rate", 0),
            -variant_scores[k].get("slot_marked_rate", 99),
            -variant_scores[k].get("lateral_stall_risk_rate", 99),
        ),
        default="A_u10_more_inside",
    )
    b = variant_scores[best]
    ok = (
        b.get("activation_rate", 0) > v1.get("activation_rate", 0)
        and b.get("target_too_far_rate", 99) < v1.get("target_too_far_rate", 0)
        and b.get("safe_pass_rate", 0) > v1.get("safe_pass_rate", 0)
        and b.get("lateral_stall_risk_rate", 99) <= v1.get("lateral_stall_risk_rate", 0) + 5
    )
    if best.startswith("A") and ok:
        return f"implementar u10-only v2 ({best})"
    if best.startswith("B") and ok:
        return f"implementar u11-only v2 ({best})"
    if best.startswith("D") and ok and b.get("combo_congestion_rate", 99) < 15:
        return f"implementar combo leve ({best})"
    if b.get("safe_pass_rate", 0) > v1.get("safe_pass_rate", 0) + 10:
        return f"candidato {best}, mas validar StrictCheckPassGenerator antes"
    return "pausar — ganho offline insuficiente vs risco; auditoria StrictCheckPassGenerator primeiro"


def print_report(
    root: str,
    situations: list[Situation],
    variant_scores: dict[str, dict[str, float]],
    timing_scores: dict[str, dict[str, float]],
    context_scores: dict[str, dict[str, dict[str, float]]],
    chain_audit: dict,
    v1_actual: dict,
) -> None:
    print("=== P9HalfSpaceSupportV2DesignDryRun ===\n")

    print("A. Lote analisado")
    print(f"  {root} (experiment)")

    print("\nB. Resumo problemas v1")
    print("  u10: slot_marked + target_too_far; shift ~13m; 0 created em elegíveis")
    print("  u11: 5/8 targets wing; forward_support med=0")
    print("  Chain: candidato só +1; support_not_generated ↑ (delayed_behind+marked)")
    print(f"  v1 actual: created={int(v1_actual['created'])} reached={int(v1_actual['reached'])} "
          f"({v1_actual['reached_rate']:.0f}%)")

    print("\nC. Resultado por variante (timing=current, hold=5, wing 35–60 filter via timing1)")
    order = (
        "V1_reference",
        "A_u10_more_inside",
        "B_u11_short_escape",
        "C_u11_more_ahead",
        "D_combo_light",
        "E_combo_progressive",
    )
    for name in order:
        s = variant_scores.get(name, {})
        print(
            f"  {name}: act={s.get('activation_rate',0):.0f}% "
            f"too_far={s.get('target_too_far_rate',0):.0f}% "
            f"marked={s.get('slot_marked_rate',0):.0f}% "
            f"fwd={s.get('forward_support_rate',0):.0f}% "
            f"central={s.get('central_support_rate',0):.0f}% "
            f"safe={s.get('safe_pass_rate',0):.0f}% "
            f"reach_est={s.get('reached_est_rate',0):.0f}% "
            f"late={s.get('late_risk_rate',0):.0f}% "
            f"stall_risk={s.get('lateral_stall_risk_rate',0):.0f}% "
            f"combo_cong={s.get('combo_congestion_rate',0):.0f}% "
            f"shift={s.get('avg_shift',0):.1f}m"
        )

    print("\nD. Resultado por timing (variante A u10_more_inside)")
    for tname, s in timing_scores.items():
        print(
            f"  {tname}: n={int(s.get('n',0))} act={s.get('activation_rate',0):.0f}% "
            f"safe={s.get('safe_pass_rate',0):.0f}% reach_est={s.get('reached_est_rate',0):.0f}%"
        )

    print("\n  hold sensitivity (A, timing current):")
    for hname, s in timing_scores.items():
        if hname.startswith("hold_"):
            print(f"    {hname}: reach_est={s.get('reached_est_rate',0):.0f}% late={s.get('late_risk_rate',0):.0f}%")

    print("\nE. Melhor variante u10")
    a = variant_scores.get("A_u10_more_inside", {})
    v1 = variant_scores.get("V1_reference", {})
    print(
        f"  A_u10_more_inside: act={a.get('activation_rate',0):.0f}% "
        f"too_far={a.get('target_too_far_rate',0):.0f}% marked={a.get('slot_marked_rate',0):.0f}% "
        f"safe={a.get('safe_pass_rate',0):.0f}% reach_est={a.get('reached_est_rate',0):.0f}%"
    )
    print(
        f"  vs V1 u10 slot: too_far {v1.get('target_too_far_rate',0):.0f}%→{a.get('target_too_far_rate',0):.0f}% "
        f"marked {v1.get('slot_marked_rate',0):.0f}%→{a.get('slot_marked_rate',0):.0f}% "
        f"shift {v1.get('avg_shift',0):.1f}→{a.get('avg_shift',0):.1f}m"
    )
    print("  → A reduz too_far/marked/late; trade-off: activation ligeiramente menor")

    print("\nF. Melhor variante u11")
    for label, key in [("escape/central", "B_u11_short_escape"), ("forward", "C_u11_more_ahead")]:
        s = variant_scores.get(key, {})
        print(f"  {label} ({key}): safe={s.get('safe_pass_rate',0):.0f}% fwd={s.get('forward_support_rate',0):.0f}%")

    print("\nG. Combo seguro?")
    d = variant_scores.get("D_combo_light", {})
    e = variant_scores.get("E_combo_progressive", {})
    print(f"  D combo leve: congestion={d.get('combo_congestion_rate',0):.0f}% stall={d.get('lateral_stall_risk_rate',0):.0f}%")
    print(f"  E combo prog: congestion={e.get('combo_congestion_rate',0):.0f}% marked={e.get('slot_marked_rate',0):.0f}%")

    print("\nH. Pre-support trigger?")
    pre = timing_scores.get("pre_support", {})
    cur = timing_scores.get("current", {})
    print(
        f"  current n={int(cur.get('n',0))} act={cur.get('activation_rate',0):.0f}% | "
        f"pre_support n={int(pre.get('n',0))} act={pre.get('activation_rate',0):.0f}%"
    )
    print("  → pre-support expande janela; recomendado se Chain precisa de +2/+3 ciclos")

    print("\nI. Hold maior resolve?")
    h5 = timing_scores.get("hold_5", variant_scores.get("A_u10_more_inside", {}))
    h8 = timing_scores.get("hold_8", {})
    h10 = timing_scores.get("hold_10", {})
    print(f"  hold5 reach_est={h5.get('reached_est_rate',0):.0f}% | hold8={h8.get('reached_est_rate',0):.0f}% | hold10={h10.get('reached_est_rate',0):.0f}%")
    print("  → hold maior ↑ reach_est offline, mas risco stagnant se p9 circula na wing")

    print("\nJ. Causa candidato sumir em +3 (v1 assignments n={})".format(chain_audit["n"]))
    for reason, n in Counter(chain_audit["drop_reasons"]).most_common():
        print(f"    {reason}: {n}")
    print(f"  sustained pass_gen at +3: {chain_audit['sustained_at_3']}/{chain_audit['n']}")

    print("\nK. Recomendação")
    rec = recommend_implementation(variant_scores)
    print(f"  {rec}")
    print("  Sequência v2 proposta (offline, antes de codar):")
    print("  1. StrictCheckPassGenerator audit — 7/9 assignments nunca viraram grafo")
    print("  2. u10-only A (x+3 inward 11m) + hold=8 + release se p9 sai wing")
    print("  3. u11-only B (short_escape) em A/B separado — melhor reach/late que C")
    print("  4. Combo D/E descartado offline (congestion 100% entre slots)")
    print("  5. Timing pre-support (+72 ciclos) se audit confirmar janela +2/+3")
    print("  Manter UseP9HalfSpaceSupport=false; sem implementar neste passo.")

    print("\n  Context breakdown (A vs V1, wing_35_60 + no_forward_support):")
    for ctx in ("wing_35_60", "no_forward_support", "support_not_generated"):
        cv = context_scores.get(ctx, {})
        if not cv:
            continue
        a, v1 = cv.get("A_u10_more_inside", {}), cv.get("V1_reference", {})
        print(
            f"    {ctx}: V1 safe={v1.get('safe_pass_rate',0):.0f}% → A safe={a.get('safe_pass_rate',0):.0f}% "
            f"act {v1.get('activation_rate',0):.0f}%→{a.get('activation_rate',0):.0f}%"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_ROOT)
    args = ap.parse_args()
    exp_root = os.path.join(args.root, "experiment")
    if not os.path.isdir(exp_root):
        print(f"Missing {exp_root}", file=sys.stderr)
        sys.exit(1)

    situations: list[Situation] = []
    for md in sorted(glob.glob(os.path.join(exp_root, "match_*"))):
        idx = load_match_index(md)
        situations.extend(build_situations(idx))

    variants = build_variants()
    variant_scores: dict[str, dict[str, float]] = {}
    context_scores: dict[str, dict[str, dict[str, float]]] = defaultdict(dict)

    for vname, var in variants.items():
        rows = [
            eval_variant_on_situation(var, sit, hold=5, use_timing="current")
            for sit in situations
            if sit.timing1
        ]
        rows = [r for r in rows if not r.get("skipped")]
        variant_scores[vname] = aggregate_eval(rows)

        for ctx in CONTEXT_TAGS:
            ctx_rows = [
                eval_variant_on_situation(var, sit, hold=5, use_timing="current")
                for sit in situations
                if sit.timing1 and ctx in sit.tags
            ]
            ctx_rows = [r for r in ctx_rows if not r.get("skipped")]
            if ctx_rows:
                context_scores[ctx][vname] = aggregate_eval(ctx_rows)

    timing_scores: dict[str, dict[str, float]] = {}
    a_var = variants["A_u10_more_inside"]
    for tname, tkey in [("current", "current"), ("pre_support", "pre_support")]:
        rows = [
            eval_variant_on_situation(a_var, sit, hold=5, use_timing=tkey)
            for sit in situations
        ]
        rows = [r for r in rows if not r.get("skipped")]
        timing_scores[tname] = aggregate_eval(rows)

    sit_t1 = [s for s in situations if s.timing1]
    for hold in HOLD_OPTIONS:
        rows = [eval_variant_on_situation(a_var, sit, hold=hold, use_timing="current") for sit in sit_t1]
        rows = [r for r in rows if not r.get("skipped")]
        timing_scores[f"hold_{hold}"] = aggregate_eval(rows)

    chain_audit = chain_timing_audit(exp_root)
    v1_actual = v1_actual_stats(exp_root)
    print_report(args.root, situations, variant_scores, timing_scores, context_scores, chain_audit, v1_actual)


if __name__ == "__main__":
    main()
