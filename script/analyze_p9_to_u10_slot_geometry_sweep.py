#!/usr/bin/env python3
"""P9ToU10SlotGeometrySweepDryRun — offline virtual slot sweep for u10 pass geometry."""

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
from typing import Any, Callable

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_half_space_support_activation_audit as actaudit  # noqa: E402
import analyze_strict_check_pass_generator_audit as scaudit  # noqa: E402

DEFAULT_ROOTS = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_relaxed_mark_sanity_20260627_084744",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_sanity_20260627_083527",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_sanity_followup_fix",
    "/tmp/pv_debug/batch_runs/p9_half_space_support_ab_20260627_030520",
)
GOAL_X = 52.5
REACH_M = 3.0
MARK_THRESHOLD = 5.0
HORIZONS = (0, 1, 2, 3, 5)

BASELINE_SLOTS = {
    "u10_current_v1": (6.0, 10.0),
    "u10_more_inside_current": (3.0, 11.0),
    "u10_softer_v1": (4.5, 7.0),
}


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
    return actaudit.lane_from_y(y)


def rel_to_p9(dx: float) -> str:
    return actaudit.rel_to_p9(dx)


def angle_deg(p9: tuple[float, float], pt: tuple[float, float]) -> float:
    return math.degrees(math.atan2(pt[1] - p9[1], pt[0] - p9[0]))


def slot_pos(p9: tuple[float, float], dx: float, inward: float) -> tuple[float, float]:
    x = p9[0] + dx
    y = actaudit.inward_y(p9[1], inward)
    if abs(y) > 18.0:
        y = actaudit.inward_y(p9[1], inward + 3.0)
    if abs(y) > 17.0:
        y = 14.0 if y > 0 else -14.0
    x = max(-52.0, min(52.0, x))
    y = max(-33.0, min(33.0, y))
    return x, y


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def build_sweep_families() -> dict[str, list[tuple[str, float, float]]]:
    fam: dict[str, list[tuple[str, float, float]]] = {
        "A_less_inward": [],
        "B_current_ish": [],
        "C_more_forward": [],
        "D_aligned_escape": [],
    }
    for dx in (3, 4, 5, 6):
        for inward in (5, 7, 9):
            fam["A_less_inward"].append((f"A_dx{dx}_in{inward}", dx, inward))
    for inward in (10, 11, 12):
        fam["B_current_ish"].append((f"B_dx3_in{inward}", 3.0, float(inward)))
    for dx in (5, 6, 7):
        for inward in (7, 9, 11):
            fam["C_more_forward"].append((f"C_dx{dx}_in{inward}", float(dx), float(inward)))
    for dx in (-1, 0, 1, 2):
        for inward in (8, 10, 12):
            fam["D_aligned_escape"].append((f"D_dx{dx}_in{inward}", float(dx), float(inward)))
    return fam


@dataclass
class EvalWindow:
    batch: str
    match: str
    cycle: int
    p9_pos: tuple[float, float]
    u10_real: tuple[float, float] | None
    presupport_target: tuple[float, float] | None
    group: str
    handoff_active: bool
    recv: dict | None
    reject_recv: dict | None
    chain: dict | None
    classification: str = ""
    has_generated: bool = False
    has_safe: bool = False
    has_selected: bool = False
    in_pocket: bool = False
    u10_mark: float = -1.0
    target_mark: float = -1.0
    p9_action: str = ""
    assignment_id: int = -1
    horizon: int = -1


def discover_match_dirs(root: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    batch = os.path.basename(root)
    direct = sorted(glob.glob(os.path.join(root, "match_*")))
    if direct:
        for md in direct:
            out.append((batch, md))
        return out
    for arm in ("experiment", "baseline"):
        arm_root = os.path.join(root, arm)
        if os.path.isdir(arm_root):
            arm_batch = f"{batch}/{arm}"
            for md in sorted(glob.glob(os.path.join(arm_root, "match_*"))):
                out.append((arm_batch, md))
    return out


def load_match_context(match_dir: str, batch: str) -> dict[str, Any]:
    idx = scaudit.load_match_audit_index(match_dir)
    idx["batch"] = batch
    followups = {
        int(r.get("cycle", 0)): r
        for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))
        if r.get("type") == "p9_presupport_u10_chain_followup"
    }
    idx["followups"] = followups
    return idx


def is_p9_wing_carrier(ta: dict) -> bool:
    dgoal = float(ta.get("carrier_dist_to_goal") or 0)
    lane = str(ta.get("lane") or "")
    return 35.0 < dgoal <= 60.0 and lane == "wing"


def classify_window(
    recv: dict | None,
    cp: dict[str, Any],
    fu: dict | None,
    in_pocket: bool,
) -> str:
    if not recv:
        return "no_receiver_audit"
    if cp.get("pass_selected") or (recv.get("has_generated_pass") and cp.get("pass_selected")):
        return "selected"
    if recv.get("has_generated_pass") and (
        cp.get("pass_safe")
        or (recv.get("best_generated_pass") or {}).get("safe_with_noise_proxy")
    ):
        return "generated_safe"
    if recv.get("has_generated_pass"):
        return "generated"
    if in_pocket:
        return "pocket_no_gen"
    cls = str(recv.get("classification") or "")
    if cls == "receiver_position_not_good_enough":
        return "not_considered"
    if fu and not recv.get("has_generated_pass"):
        return "not_considered"
    return "other"


def collect_windows(idx: dict) -> list[EvalWindow]:
    windows: list[EvalWindow] = []
    seen: set[tuple[str, int]] = set()
    batch = idx["batch"]
    match = idx["match"]

    for cyc, ta in sorted(idx["target_audit"].items()):
        if not is_p9_wing_carrier(ta):
            continue
        p9 = vec_xy(ta.get("carrier_pos"))
        if not p9:
            continue
        key = (match, cyc)
        if key in seen:
            continue
        seen.add(key)

        recv = scaudit.recv_from_target_audit(ta, 10)
        ra = idx["reject_audit"].get(cyc)
        reject_recv = scaudit.recv_from_reject_audit(ra, 10) if ra else None
        chain = idx["chain_by_cycle"].get(cyc)
        fu = idx["followups"].get(cyc)
        cp = scaudit.chain_pass_detail(chain, 10)

        u10_real = vec_xy(recv.get("receiver_pos")) if recv else None
        if not u10_real and fu:
            u10_real = vec_xy(fu.get("u10_pos"))
        presupport_target = vec_xy(fu.get("target_pos")) if fu else None
        in_pocket = bool(fu.get("u10_in_pocket")) if fu else False
        if not in_pocket and presupport_target and u10_real:
            in_pocket = dist(u10_real, presupport_target) <= REACH_M

        gen = recv.get("best_generated_pass") if recv else None
        has_safe = bool(
            cp.get("pass_safe")
            or (gen or {}).get("safe_with_noise")
            or (gen or {}).get("safe_with_noise_proxy")
        )

        windows.append(
            EvalWindow(
                batch=batch,
                match=match,
                cycle=cyc,
                p9_pos=p9,
                u10_real=u10_real,
                presupport_target=presupport_target,
                group=classify_window(recv, cp, fu, in_pocket),
                handoff_active=bool(fu and (fu.get("handoff_extended") or fu.get("horizon_from_p9_carrier"))),
                recv=recv,
                reject_recv=reject_recv,
                chain=chain,
                classification=str(recv.get("classification") or "") if recv else "",
                has_generated=bool(recv and recv.get("has_generated_pass")),
                has_safe=has_safe,
                has_selected=bool(cp.get("pass_selected")),
                in_pocket=in_pocket,
                u10_mark=float(recv.get("receiver_mark_dist") or -1) if recv else -1,
                target_mark=float(fu.get("target_mark_dist") or -1) if fu else -1,
                p9_action=str(fu.get("p9_selected_action") or "") if fu else "",
                assignment_id=int(fu.get("anchor_cycle", -1)) if fu else -1,
                horizon=int(fu.get("horizon", -1)) if fu else -1,
            )
        )
    return windows


def all_alts(recv: dict | None, reject_recv: dict | None) -> list[dict]:
    alts: list[dict] = []
    if recv:
        alts.extend(recv.get("alternative_targets") or [])
        if recv.get("best_generated_pass"):
            g = dict(recv["best_generated_pass"])
            g.setdefault("kind", g.get("kind", "best_generated_pass"))
            alts.append(g)
    if reject_recv:
        alts.extend(reject_recv.get("alternative_rejects") or [])
    return alts


def pick_nearest_alt(
    alts: list[dict], slot: tuple[float, float], max_d: float = 8.0
) -> tuple[dict | None, float]:
    best: dict | None = None
    best_d = 1e9
    for a in alts:
        tp = vec_xy(a.get("target"))
        if not tp:
            continue
        d = dist(tp, slot)
        if d < best_d:
            best_d = d
            best = a
    if best is None or best_d > max_d:
        return None, best_d
    return best, best_d


def geometric_proxy(
    slot: tuple[float, float],
    p9: tuple[float, float],
    u10_real: tuple[float, float] | None,
    recv: dict | None,
) -> str:
    dx = slot[0] - p9[0]
    lane = lane_from_y(slot[1])
    ang = abs(angle_deg(p9, slot))
    rel = rel_to_p9(dx)
    if recv:
        cls = str(recv.get("classification") or "")
        if cls == "receiver_position_not_good_enough":
            if u10_real and dist(slot, u10_real) <= 3.0:
                return "not_considered_by_generator"
            if rel == "behind" and lane == "center":
                return "not_considered_by_generator"
        if cls == "path_blocked":
            return "bad_angle" if ang > 80 else "congestion"
    if ang > 88:
        return "bad_angle"
    if rel == "behind" and lane == "center" and dx < 0:
        return "not_considered_by_generator"
    if lane == "wing" and abs(slot[1]) > 18:
        return "congestion"
    return "not_considered_by_generator"


def evaluate_slot_on_window(
    slot: tuple[float, float],
    w: EvalWindow,
) -> dict[str, Any]:
    p9 = w.p9_pos
    dx = slot[0] - p9[0]
    dy = slot[1] - p9[1]
    lane = lane_from_y(slot[1])
    rel = rel_to_p9(dx)
    ang = angle_deg(p9, slot)
    same_wing = lane == "wing" and abs(slot[1]) > 18 and abs(p9[1]) > 18
    shift = dist(slot, w.u10_real) if w.u10_real else -1.0

    alts = all_alts(w.recv, w.reject_recv)
    alt, alt_d = pick_nearest_alt(alts, slot)

    out: dict[str, Any] = {
        "slot_x": slot[0],
        "slot_y": slot[1],
        "dx": dx,
        "inward_delta": abs(slot[1] - p9[1]) if abs(p9[1]) > 0.5 else abs(slot[1]),
        "lane": lane,
        "rel": rel,
        "angle": ang,
        "same_wing": same_wing,
        "half_space": lane == "half_space",
        "center": lane == "center",
        "shift_required": shift,
        "alt_match_dist": alt_d if alt else -1.0,
        "receiver_position_good_enough_proxy": False,
        "not_considered": True,
        "bad_angle": False,
        "opponent_intercept": False,
        "congestion": False,
        "receiver_marked": False,
        "pass_speed_invalid": False,
        "strict_pass_proxy": False,
        "safe_candidate_proxy": False,
        "generated_like": False,
        "reject": "not_considered_by_generator",
    }

    if w.recv and w.recv.get("has_generated_pass"):
        gen = w.recv.get("best_generated_pass") or {}
        gt = vec_xy(gen.get("target"))
        if gt and dist(gt, slot) <= 5.0:
            out["generated_like"] = True
            out["strict_pass_proxy"] = bool(
                gen.get("safe_with_noise") or gen.get("safe_with_noise_proxy")
            )
            out["safe_candidate_proxy"] = out["strict_pass_proxy"]
            out["not_considered"] = False
            out["receiver_position_good_enough_proxy"] = True
            out["reject"] = "" if out["strict_pass_proxy"] else scaudit.map_reject_reason(
                gen.get("simple_reject_reason") or "strict_check_failed"
            )
            return out

    if alt:
        rr = scaudit.map_reject_reason(alt.get("reject_reason") or alt.get("simple_reject_reason"))
        out["reject"] = rr
        out["not_considered"] = rr == "not_considered_by_generator"
        out["bad_angle"] = rr == "bad_angle"
        out["opponent_intercept"] = rr == "opponent_can_intercept"
        out["congestion"] = rr in ("congestion", "pass_course_blocked")
        out["receiver_marked"] = rr == "receiver_marked"
        out["pass_speed_invalid"] = rr == "pass_speed_invalid"
        out["strict_pass_proxy"] = bool(alt.get("safe_with_noise_proxy") or alt.get("safe_with_noise"))
        out["safe_candidate_proxy"] = out["strict_pass_proxy"]
        out["generated_like"] = bool(
            alt.get("found_in_generated_courses")
            or alt.get("simple_pass_check_ok")
            or w.has_generated
        )
        out["receiver_position_good_enough_proxy"] = out["generated_like"] or (
            rr not in ("not_considered_by_generator", "receiver_too_far")
        )
        mark = float(alt.get("nearest_opponent_to_target") or alt.get("receiver_mark_dist") or -1)
        if mark >= 0 and mark < MARK_THRESHOLD:
            out["receiver_marked"] = True
        if float(alt.get("pass_distance") or 0) > 25:
            out["reject"] = "receiver_too_far"
        return out

    rr = geometric_proxy(slot, p9, w.u10_real, w.recv)
    out["reject"] = rr
    out["not_considered"] = rr == "not_considered_by_generator"
    out["bad_angle"] = rr == "bad_angle"
    out["opponent_intercept"] = rr == "opponent_can_intercept"
    out["congestion"] = rr == "congestion"
    if w.u10_mark >= 0 and w.u10_mark < MARK_THRESHOLD:
        out["receiver_marked"] = True
    return out


def generated_like_score(agg: dict[str, Any]) -> float:
    n = max(1, agg["n"])
    return (
        3.0 * agg["strict_pass_proxy"] / n
        + 2.0 * agg["generated_like"] / n
        + 1.5 * agg["receiver_position_good_enough_proxy"] / n
        - 2.0 * agg["not_considered"] / n
        - 1.0 * agg["bad_angle"] / n
        - 1.5 * agg["opponent_intercept"] / n
        - 0.5 * agg["same_wing"] / n
        + 0.3 * agg["half_space"] / n
    )


def aggregate_slot_evals(evals: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(evals)
    if n == 0:
        return {"n": 0}
    agg: dict[str, Any] = {"n": n}
    for k in (
        "not_considered",
        "bad_angle",
        "opponent_intercept",
        "congestion",
        "receiver_marked",
        "pass_speed_invalid",
        "strict_pass_proxy",
        "safe_candidate_proxy",
        "generated_like",
        "receiver_position_good_enough_proxy",
        "same_wing",
        "half_space",
        "center",
    ):
        agg[k] = sum(1 for e in evals if e.get(k))
    shifts = [e["shift_required"] for e in evals if e.get("shift_required", -1) >= 0]
    agg["mean_shift"] = statistics.mean(shifts) if shifts else -1.0
    ahead = sum(1 for e in evals if e.get("rel") == "ahead")
    agg["ahead_pct"] = 100.0 * ahead / n
    agg["generated_like_score"] = generated_like_score(agg)
    agg["strict_pass_rate"] = agg["strict_pass_proxy"] / n
    agg["not_considered_rate"] = agg["not_considered"] / n
    return agg


def build_empirical_family(windows: list[EvalWindow]) -> list[tuple[str, float, float]]:
    gen = [w for w in windows if w.group in ("generated", "generated_safe", "selected")]
    pts: list[tuple[float, float, float]] = []
    for w in gen:
        if not w.u10_real:
            continue
        dx = w.u10_real[0] - w.p9_pos[0]
        inward = abs(w.u10_real[1] - w.p9_pos[1])
        if abs(w.p9_pos[1]) > 0.5:
            inward = abs(w.u10_real[1] - actaudit.inward_y(w.p9_pos[1], 0))
        pts.append((dx, inward, w.u10_real[1]))
    if len(pts) < 2:
        return [
            ("E_emp_mean", 4.0, 8.0),
            ("E_emp_fwd", 5.0, 7.0),
            ("E_emp_center", 2.0, 10.0),
        ]
    dxs = [p[0] for p in pts]
    ins = [p[1] for p in pts]
    med_dx = statistics.median(dxs)
    med_in = statistics.median(ins)
    mean_dx = statistics.mean(dxs)
    mean_in = statistics.mean(ins)
    return [
        ("E_emp_mean", round(mean_dx, 1), round(mean_in, 1)),
        ("E_emp_median", round(med_dx, 1), round(med_in, 1)),
        ("E_emp_fwd", round(mean_dx + 1.0, 1), round(max(5.0, mean_in - 2.0), 1)),
    ]


def sustained_proxy(
    slot_name: str,
    dx: float,
    inward: float,
    windows: list[EvalWindow],
) -> float:
    by_assign: dict[tuple[str, int], list[EvalWindow]] = defaultdict(list)
    for w in windows:
        if w.assignment_id >= 0 and w.horizon >= 0:
            by_assign[(w.match, w.assignment_id)].append(w)
    ok = 0
    total = 0
    for seq in by_assign.values():
        by_h = {w.horizon: w for w in seq}
        if 1 not in by_h or 3 not in by_h:
            continue
        total += 1
        e1 = evaluate_slot_on_window(slot_pos(by_h[1].p9_pos, dx, inward), by_h[1])
        e3 = evaluate_slot_on_window(slot_pos(by_h[3].p9_pos, dx, inward), by_h[3])
        if e1.get("generated_like") and e3.get("generated_like"):
            ok += 1
    return ok / total if total else 0.0


def analyze_roots(roots: list[str]) -> dict[str, Any]:
    all_windows: list[EvalWindow] = []
    batch_counts: Counter = Counter()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for batch, md in discover_match_dirs(root):
            idx = load_match_context(md, batch)
            ws = collect_windows(idx)
            all_windows.extend(ws)
            batch_counts[batch] += len(ws)

    families = build_sweep_families()
    families["E_empirical"] = build_empirical_family(all_windows)

    all_slots: list[tuple[str, str, float, float]] = []
    for fam, slots in families.items():
        for name, dx, inward in slots:
            all_slots.append((fam, name, dx, inward))
    for name, (dx, inward) in BASELINE_SLOTS.items():
        all_slots.append(("baseline", name, dx, inward))

    slot_aggs: dict[str, dict[str, Any]] = {}
    family_aggs: dict[str, list[float]] = defaultdict(list)
    for fam, name, dx, inward in all_slots:
        evals = [evaluate_slot_on_window(slot_pos(w.p9_pos, dx, inward), w) for w in all_windows]
        agg = aggregate_slot_evals(evals)
        agg["family"] = fam
        agg["dx"] = dx
        agg["inward"] = inward
        agg["sustained_proxy"] = sustained_proxy(name, dx, inward, all_windows)
        slot_aggs[name] = agg
        family_aggs[fam].append(agg["generated_like_score"])

    groups = Counter(w.group for w in all_windows)
    gen_geom = []
    for w in all_windows:
        if w.group not in ("generated", "generated_safe", "selected") or not w.u10_real:
            continue
        gen_geom.append(
            {
                "dx": w.u10_real[0] - w.p9_pos[0],
                "inward": abs(w.u10_real[1] - actaudit.inward_y(w.p9_pos[1], 0)),
                "lane": lane_from_y(w.u10_real[1]),
                "rel": rel_to_p9(w.u10_real[0] - w.p9_pos[0]),
                "angle": angle_deg(w.p9_pos, w.u10_real),
                "mark": w.u10_mark,
            }
        )

    safe_not_sel = [
        w
        for w in all_windows
        if w.has_safe and not w.has_selected
    ]

    return {
        "roots": [r for r in roots if os.path.isdir(r)],
        "batch_counts": dict(batch_counts),
        "windows": all_windows,
        "groups": dict(groups),
        "gen_geom": gen_geom,
        "slot_aggs": slot_aggs,
        "family_aggs": {k: statistics.mean(v) if v else 0 for k, v in family_aggs.items()},
        "safe_not_sel": safe_not_sel,
        "families": families,
    }


def best_slots(slot_aggs: dict[str, dict], key: str, n: int = 10, reverse: bool = True) -> list[tuple[str, dict]]:
    items = [(k, v) for k, v in slot_aggs.items() if v.get("n", 0) > 0]
    if key == "not_considered_rate":
        items.sort(key=lambda x: x[1].get("not_considered_rate", 1))
        return items[:n]
    items.sort(key=lambda x: x[1].get(key, 0), reverse=reverse)
    return items[:n]


def diagnose(rep: dict) -> tuple[str, list[str], list[str], dict[str, Any]]:
    lines: list[str] = []
    rec: list[str] = []
    aggs = rep["slot_aggs"]
    if not aggs:
        return "no_data", ["Sem janelas."], ["Verificar lotes."], {}

    by_gen = best_slots(aggs, "generated_like_score", 1)
    by_strict = best_slots(aggs, "strict_pass_rate", 1)
    by_nc = best_slots(aggs, "not_considered_rate", 1)

    best_name, best = by_gen[0]
    cur = aggs.get("u10_more_inside_current", {})
    lines.append(
        f"Melhor generated_like: {best_name} dx={best['dx']} inward={best['inward']} "
        f"score={best['generated_like_score']:.2f} strict={pct(best['strict_pass_proxy'], best['n'])}"
    )
    if cur:
        lines.append(
            f"Atual u10_more_inside: strict={pct(cur.get('strict_pass_proxy',0), cur['n'])} "
            f"not_considered={pct(cur.get('not_considered',0), cur['n'])} score={cur.get('generated_like_score',0):.2f}"
        )

    root = "slot_too_inward_and_behind"
    if best["dx"] >= 4 and best["inward"] <= 9:
        root = "pocket_needs_more_forward_less_inward"
    elif best["dx"] <= 2:
        root = "pocket_needs_more_aligned_center_escape"
    elif best["not_considered_rate"] > 0.6:
        root = "generator_rejects_geometry_needs_cpp_logging"

    rec.append(
        f"Sanity u10 slot ajustado: dx={best['dx']}, inward={best['inward']} "
        f"(lane esperada half_space/center, rel ahead/aligned)."
    )
    if root == "generator_rejects_geometry_needs_cpp_logging":
        rec.append("Adicionar logging C++ do threshold receiver_position_not_good_enough antes de sanity.")
    else:
        rec.append("Dry-run offline suficiente para próximo sanity slot — sem alterar pass generator ainda.")
    rec.append("A/B u10-only v2 ainda não recomendado.")
    return root, lines, rec, best


def print_report(rep: dict) -> None:
    print("=== P9ToU10SlotGeometrySweepDryRun ===\n")

    print("A. Lotes analisados")
    for root in rep["roots"]:
        print(f"  {root}")
    for batch, n in rep["batch_counts"].items():
        print(f"    {batch}: {n} windows")

    n = len(rep["windows"])
    print(f"\nB. Janelas p9→u10 avaliadas: {n}")
    print(f"  groups: {rep['groups']}")
    print(f"  handoff active: {sum(1 for w in rep['windows'] if w.handoff_active)}")

    print("\nC. Geometria generated/safe/selected")
    if rep["gen_geom"]:
        print(
            f"  dx med={statistics.median([g['dx'] for g in rep['gen_geom']]):.1f} "
            f"inward med={statistics.median([g['inward'] for g in rep['gen_geom']]):.1f} "
            f"angle med={statistics.median([g['angle'] for g in rep['gen_geom']]):.0f}°"
        )
        print(f"  lanes: {Counter(g['lane'] for g in rep['gen_geom'])}")
        print(f"  rel: {Counter(g['rel'] for g in rep['gen_geom'])}")
    else:
        print("  (poucos casos generated com u10_pos)")

    nc = [w for w in rep["windows"] if w.group == "not_considered"]
    print("\nD. Geometria not_considered")
    if nc and any(w.u10_real for w in nc):
        reals = [w for w in nc if w.u10_real]
        print(
            f"  dx med={statistics.median([w.u10_real[0]-w.p9_pos[0] for w in reals]):.1f} "
            f"lane={Counter(lane_from_y(w.u10_real[1]) for w in reals).most_common(2)}"
        )

    pocket_ng = [w for w in rep["windows"] if w.group == "pocket_no_gen"]
    print(f"\nE. pocket sem generated: {len(pocket_ng)}")

    print("\nF. Sweep por família (mean generated_like_score)")
    for fam, score in sorted(rep["family_aggs"].items(), key=lambda x: -x[1]):
        print(f"  {fam}: {score:.2f}")

    aggs = rep["slot_aggs"]
    print("\nG. Top 10 generated_like_score")
    for name, a in best_slots(aggs, "generated_like_score", 10):
        print(
            f"  {name} dx={a['dx']} in={a['inward']} score={a['generated_like_score']:.2f} "
            f"strict={pct(a['strict_pass_proxy'], a['n'])} nc={pct(a['not_considered'], a['n'])}"
        )

    print("\nH. Top 10 strict_pass_proxy")
    for name, a in best_slots(aggs, "strict_pass_rate", 10):
        print(
            f"  {name} dx={a['dx']} in={a['inward']} strict={pct(a['strict_pass_proxy'], a['n'])} "
            f"gen_like={pct(a['generated_like'], a['n'])}"
        )

    print("\nI. Top 10 menor not_considered_rate")
    for name, a in best_slots(aggs, "not_considered_rate", 10):
        print(
            f"  {name} dx={a['dx']} in={a['inward']} nc={pct(a['not_considered'], a['n'])} "
            f"strict={pct(a['strict_pass_proxy'], a['n'])}"
        )

    print("\nJ. Trade-off")
    best_gen = best_slots(aggs, "generated_like_score", 1)[0][1]
    best_strict = best_slots(aggs, "strict_pass_rate", 1)[0][1]
    low_int = min(
        ((n, a) for n, a in aggs.items() if a.get("n", 0) > 0),
        key=lambda x: x[1].get("opponent_intercept", 0) / x[1]["n"],
    )
    print(f"  mais passe: {best_gen['dx']}/{best_gen['inward']} score={best_gen['generated_like_score']:.2f}")
    print(f"  mais strict: {best_strict['dx']}/{best_strict['inward']} strict={pct(best_strict['strict_pass_proxy'], best_strict['n'])}")
    print(f"  menos intercept: {low_int[0]} rate={pct(low_int[1]['opponent_intercept'], low_int[1]['n'])}")

    root, diag, rec, best = diagnose(rep)
    print("\nK. Melhor candidato sanity")
    print(f"  dx={best['dx']}, inward={best['inward']}, lane=half_space/center, rel=ahead/aligned")
    print(f"  strict={pct(best['strict_pass_proxy'], best['n'])} sustained_proxy={best.get('sustained_proxy',0):.2f}")

    print("\nL. Diagnóstico")
    print(f"  root: {root}")
    for line in diag:
        print(f"  - {line}")

    print("\nM. Próximo passo")
    for line in rec:
        print(f"  - {line}")

    if rep["safe_not_sel"]:
        print("\n--- Grupo D: safe mas não selected (amostra) ---")
        for w in rep["safe_not_sel"][:5]:
            sel = (w.chain or {}).get("selected_action") or (w.chain or {}).get("final_selected_action_type")
            print(f"  {w.match} c={w.cycle} p9_action={w.p9_action} chain_sel={sel}")


def main() -> None:
    ap = argparse.ArgumentParser(description="P9ToU10SlotGeometrySweepDryRun")
    ap.add_argument("--roots", nargs="*", default=list(DEFAULT_ROOTS))
    args = ap.parse_args()
    rep = analyze_roots(args.roots)
    print_report(rep)


if __name__ == "__main__":
    main()
