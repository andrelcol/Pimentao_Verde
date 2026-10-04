#!/usr/bin/env python3
"""P9ToU10PassGeneratorFocusedAudit — why p9→u10 sometimes appears in chain graph."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_advance_support_audit as p9audit  # noqa: E402
import analyze_strict_check_pass_generator_audit as scaudit  # noqa: E402

DEFAULT_ROOTS = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_relaxed_mark_sanity_20260627_084744",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_sanity_20260627_083527",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_sanity_followup_fix",
)
GOAL_X = 52.5
REACH_M = 3.0
HORIZONS = (0, 1, 2, 3, 5)
PRESUPPORT_TYPES = {
    "p9_presupport_u10_trigger",
    "p9_presupport_u10_assignment_created",
    "p9_presupport_u10_assignment_executed",
    "p9_presupport_u10_assignment_reached",
    "p9_presupport_u10_handoff_extended",
    "p9_presupport_u10_assignment_released",
    "p9_presupport_u10_assignment_expired",
    "p9_presupport_u10_chain_followup",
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


def dist_to_goal(x: float) -> float:
    return GOAL_X - x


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


def angle_deg(p9: tuple[float, float], u10: tuple[float, float]) -> float:
    return math.degrees(math.atan2(u10[1] - p9[1], u10[0] - p9[0]))


def pocket_slot(p9: tuple[float, float]) -> tuple[float, float]:
    x = p9[0] + 3.0
    y = p9[1]
    if y < -0.5:
        y = min(y + 11.0, -0.5)
    elif y > 0.5:
        y = max(y - 11.0, 0.5)
    if abs(y) > 18.0:
        y = (14.0 if y > 0 else -14.0)
    return x, y


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def mean_field(rows: list[dict], key: str) -> float:
    vals = [float(r[key]) for r in rows if r.get(key) is not None and float(r[key]) >= 0]
    return statistics.mean(vals) if vals else -1.0


@dataclass
class FocusedRow:
    batch: str
    match: str
    cycle: int
    assignment_id: int
    p9_carrier_cycle: int
    horizon: int
    handoff_window_active: bool
    ball_pos: tuple[float, float] | None = None
    p9_pos: tuple[float, float] | None = None
    p9_lane: str = ""
    p9_action: str = ""
    p9_dist_goal: float = -1.0
    u10_pos: tuple[float, float] | None = None
    u10_lane: str = ""
    target_pos: tuple[float, float] | None = None
    target_lane: str = ""
    distance_to_p9: float = -1.0
    distance_to_target: float = -1.0
    in_pocket: bool = False
    target_mark_dist: float = -1.0
    u10_mark_dist: float = -1.0
    rel_to_p9: str = ""
    angle_p9_u10: float = -1.0
    dx_p9_u10: float = 0.0
    dy_p9_u10: float = 0.0
    pass_generated: bool = False
    pass_safe: bool = False
    pass_selected: bool = False
    added_to_chain: bool = False
    pass_score: float | None = None
    pass_rank: int = -1
    wing_audit_generated: bool = False
    wing_audit_safe: bool = False
    wing_classification: str = ""
    reject_reason: str = ""
    reject_detail: str = ""
    p9_selected_chain: str = ""
    possession_kept: bool = False
    group: str = ""


def load_presupport_match_index(match_dir: str, batch: str) -> dict[str, Any]:
    idx = scaudit.load_match_audit_index(match_dir)
    idx["batch"] = batch
    presupport: list[dict] = []
    followups: list[dict] = []
    for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl")):
        t = r.get("type", "")
        if t in PRESUPPORT_TYPES:
            r["_match"] = idx["match"]
            r["_batch"] = batch
            presupport.append(r)
            if t == "p9_presupport_u10_chain_followup":
                followups.append(r)
    idx["presupport"] = presupport
    idx["followups"] = followups
    idx["followup_by_cycle"] = {int(r.get("cycle", 0)): r for r in followups}
    return idx


def enrich_from_wing_audit(row: FocusedRow, ta: dict | None, ra: dict | None, chain: dict | None) -> None:
    if not ta:
        row.reject_reason = row.reject_reason or "not_considered_by_generator"
        row.reject_detail = "no_wing_support_pass_target_audit"
        return
    recv = scaudit.recv_from_target_audit(ta, 10)
    reject_recv = scaudit.recv_from_reject_audit(ra, 10) if ra else None
    if not recv:
        row.reject_reason = "not_considered_by_generator"
        row.reject_detail = "u10_not_in_target_audit_receivers"
        return

    rpos = vec_xy(recv.get("receiver_pos"))
    if rpos:
        row.u10_pos = rpos
        row.u10_lane = str(recv.get("receiver_lane") or lane_from_y(rpos[1]))
        row.u10_mark_dist = float(recv.get("receiver_mark_dist") or -1)
    row.wing_audit_generated = bool(recv.get("has_generated_pass"))
    row.wing_classification = str(recv.get("classification") or "")
    gen = recv.get("best_generated_pass") or {}
    row.wing_audit_safe = bool(
        gen.get("safe_with_noise") or gen.get("safe_with_noise_proxy")
    )
    cp = scaudit.chain_pass_detail(chain, 10)
    row.pass_generated = bool(row.pass_generated or cp["pass_generated"] or row.wing_audit_generated)
    row.pass_safe = bool(row.pass_safe or cp["pass_safe"] or row.wing_audit_safe)
    row.pass_selected = bool(row.pass_selected or cp["pass_selected"])
    row.added_to_chain = row.pass_generated
    if cp["rank"] > 0:
        row.pass_rank = cp["rank"]
    if cp["score"] is not None:
        row.pass_score = float(cp["score"])

    if row.pass_generated and row.pass_safe:
        row.reject_reason = ""
        row.reject_detail = ""
    elif row.pass_generated and not row.pass_safe:
        row.reject_reason = scaudit.map_reject_reason(
            gen.get("simple_reject_reason") or gen.get("strict_reject_reason") or "strict_check_failed"
        )
        row.reject_detail = str(recv.get("classification") or "generated_unsafe")
    else:
        row.reject_reason = scaudit.primary_no_pass_reason(recv, reject_recv)
        row.reject_detail = row.wing_classification or row.reject_reason
        if reject_recv:
            alts = reject_recv.get("alternative_rejects") or []
            half = [a for a in alts if a.get("alt_kind") == "half_space_ahead_of_9"]
            if half:
                row.reject_detail = f"{row.reject_detail};half_space_alt={half[0].get('reject_reason')}"


def build_focused_row(fu: dict, idx: dict) -> FocusedRow:
    batch = fu.get("_batch", idx.get("batch", ""))
    match = fu.get("_match", idx.get("match", ""))
    cyc = int(fu.get("cycle", 0))
    p9_carrier = int(fu.get("p9_carrier_cycle", fu.get("followup_base_cycle", -1)))
    horizon = int(fu.get("horizon", 0))
    p9_pos = vec_xy(fu.get("p9_pos"))
    u10_pos = vec_xy(fu.get("u10_pos"))
    target = vec_xy(fu.get("target_pos"))
    ball = vec_xy(fu.get("ball_pos"))

    row = FocusedRow(
        batch=batch,
        match=match,
        cycle=cyc,
        assignment_id=int(fu.get("anchor_cycle", 0)),
        p9_carrier_cycle=p9_carrier,
        horizon=horizon,
        handoff_window_active=bool(
            fu.get("handoff_extended") or fu.get("horizon_from_p9_carrier")
        )
        and horizon <= 3,
        ball_pos=ball,
        p9_pos=p9_pos,
        p9_lane=lane_from_y(p9_pos[1]) if p9_pos else "",
        p9_action=str(fu.get("p9_selected_action") or ""),
        p9_dist_goal=float(fu.get("p9_dist_to_goal") or -1),
        u10_pos=u10_pos,
        u10_lane=lane_from_y(u10_pos[1]) if u10_pos else "",
        target_pos=target,
        target_lane=lane_from_y(target[1]) if target else "",
        distance_to_target=float(fu.get("u10_distance_to_target") or -1),
        in_pocket=bool(fu.get("u10_in_pocket")),
        target_mark_dist=float(fu.get("target_mark_dist") or -1),
        u10_mark_dist=float(fu.get("u10_mark_dist") or -1),
        pass_generated=bool(fu.get("pass_generated")),
        pass_safe=bool(fu.get("pass_safe")),
        pass_selected=bool(fu.get("pass_selected")),
        added_to_chain=bool(fu.get("added_to_chain")),
        pass_score=float(fu["pass_score"]) if fu.get("pass_score") is not None else None,
        possession_kept=bool(fu.get("possession_kept")),
    )
    if p9_pos and u10_pos:
        row.distance_to_p9 = dist(p9_pos, u10_pos)
        row.dx_p9_u10 = u10_pos[0] - p9_pos[0]
        row.dy_p9_u10 = u10_pos[1] - p9_pos[1]
        row.rel_to_p9 = rel_to_p9(row.dx_p9_u10)
        row.angle_p9_u10 = angle_deg(p9_pos, u10_pos)

    ta = idx["target_audit"].get(cyc)
    ra = idx["reject_audit"].get(cyc)
    chain = idx["chain_by_cycle"].get(cyc)
    enrich_from_wing_audit(row, ta, ra, chain)
    if chain:
        sel = chain.get("selected_action") or chain.get("final_selected_action_type")
        row.p9_selected_chain = str(sel or "")

    if row.pass_generated and row.pass_safe:
        row.group = "A_good"
    elif row.pass_generated:
        row.group = "A_generated"
    elif row.in_pocket and row.p9_lane == "wing" and row.possession_kept:
        row.group = "B_pocket_no_gen"
    elif row.reject_reason == "not_considered_by_generator":
        row.group = "C_not_considered"
    else:
        row.group = "other"
    return row


def sustained_sequences(rows: list[FocusedRow]) -> list[dict]:
    by_key: dict[tuple[str, int], list[FocusedRow]] = defaultdict(list)
    for r in rows:
        by_key[(r.match, r.assignment_id or r.p9_carrier_cycle)].append(r)
    out: list[dict] = []
    for key, seq in by_key.items():
        by_h = {r.horizon: r for r in seq}
        gen_h = [h for h in HORIZONS if by_h.get(h) and by_h[h].pass_generated]
        safe_h = [h for h in HORIZONS if by_h.get(h) and by_h[h].pass_safe]
        sel_h = [h for h in HORIZONS if by_h.get(h) and by_h[h].pass_selected]
        sustained = 1 in gen_h and 3 in gen_h
        out.append(
            {
                "match": key[0],
                "assignment_id": key[1],
                "gen_horizons": gen_h,
                "safe_horizons": safe_h,
                "sel_horizons": sel_h,
                "sustained_plus1_plus3": sustained,
                "drop_reason": infer_drop(by_h) if 1 in gen_h and 3 not in gen_h else "",
            }
        )
    return out


def infer_drop(by_h: dict[int, FocusedRow]) -> str:
    r3 = by_h.get(3)
    if not r3:
        return "no_followup_at_plus3"
    if not r3.in_pocket:
        return "u10_left_pocket"
    if r3.reject_reason == "not_considered_by_generator":
        return "generator_did_not_consider"
    if r3.reject_reason == "opponent_can_intercept":
        return "became_unsafe"
    if not r3.possession_kept:
        return "possession_lost"
    return r3.reject_reason or "unknown"


def analyze_roots(roots: list[str]) -> dict[str, Any]:
    all_rows: list[FocusedRow] = []
    batch_stats: dict[str, int] = {}
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root)
        for md in sorted(glob.glob(os.path.join(root, "match_*"))):
            idx = load_presupport_match_index(md, batch)
            for fu in idx["followups"]:
                if not fu.get("p9_kickable") and not fu.get("p9_wing"):
                    continue
                all_rows.append(build_focused_row(fu, idx))
        batch_stats[batch] = sum(1 for r in all_rows if r.batch == batch)

    handoff_windows = [r for r in all_rows if r.handoff_window_active or r.p9_carrier_cycle >= 0]
    group_a_gen = [r for r in all_rows if r.pass_generated]
    group_a_safe = [r for r in all_rows if r.pass_generated and r.pass_safe]
    group_a_sel = [r for r in all_rows if r.pass_selected]
    group_b = [r for r in all_rows if r.group == "B_pocket_no_gen"]
    group_c = [r for r in all_rows if r.group == "C_not_considered"]
    sustained = sustained_sequences(all_rows)

    pocket_no_gen = sorted(group_b, key=lambda r: r.distance_to_target)[:20]
    not_considered = sorted(
        [r for r in group_c if r.handoff_window_active],
        key=lambda r: (r.horizon, r.distance_to_p9),
    )[:20]

    return {
        "roots": roots,
        "rows": all_rows,
        "batch_stats": batch_stats,
        "handoff_windows": len(handoff_windows),
        "group_a_gen": group_a_gen,
        "group_a_safe": group_a_safe,
        "group_a_sel": group_a_sel,
        "group_b": group_b,
        "group_c": group_c,
        "sustained": sustained,
        "pocket_no_gen_top": pocket_no_gen,
        "not_considered_top": not_considered,
        "reject_ctr": Counter(r.reject_reason for r in all_rows if r.reject_reason),
        "class_ctr": Counter(r.wing_classification for r in all_rows if r.wing_classification),
    }


def compare_groups(rep: dict) -> dict[str, Any]:
    def stats(rows: list[FocusedRow]) -> dict[str, float]:
        if not rows:
            return {}
        return {
            "n": len(rows),
            "dist_p9": mean_field([asdict(r) for r in rows], "distance_to_p9"),
            "angle": mean_field([asdict(r) for r in rows], "angle_p9_u10"),
            "u10_mark": mean_field([asdict(r) for r in rows], "u10_mark_dist"),
            "target_mark": mean_field([asdict(r) for r in rows], "target_mark_dist"),
            "pocket_dist": mean_field([asdict(r) for r in rows], "distance_to_target"),
            "center_lane_pct": 100.0 * sum(1 for r in rows if r.u10_lane == "center") / len(rows),
            "half_space_lane_pct": 100.0 * sum(1 for r in rows if r.u10_lane == "half_space") / len(rows),
            "ahead_pct": 100.0 * sum(1 for r in rows if r.rel_to_p9 == "ahead") / len(rows),
        }

    a = stats(rep["group_a_gen"])
    b = stats(rep["group_b"])
    c = stats(rep["group_c"])
    return {"A_generated": a, "B_pocket_no_gen": b, "C_not_considered": c}


def pocket_vs_generated(rep: dict) -> list[str]:
    lines: list[str] = []
    both = [r for r in rep["rows"] if r.in_pocket and r.pass_generated]
    pocket_only = [r for r in rep["rows"] if r.in_pocket and not r.pass_generated]
    gen_only = [r for r in rep["rows"] if r.pass_generated and not r.in_pocket]
    lines.append(f"Pocket+generated: {len(both)}; pocket sem gen: {len(pocket_only)}; gen sem pocket: {len(gen_only)}")
    if gen_only:
        lines.append(
            f"Gen sem pocket: dist_target med={statistics.median([r.distance_to_target for r in gen_only if r.distance_to_target>=0]):.1f}m "
            f"u10_lane center={sum(1 for r in gen_only if r.u10_lane=='center')}/{len(gen_only)}"
        )
    if pocket_only:
        lines.append(
            f"Pocket sem gen: class top={Counter(r.wing_classification for r in pocket_only).most_common(3)} "
            f"reject top={Counter(r.reject_reason for r in pocket_only).most_common(3)}"
        )
    return lines


def slot_diagnosis(rep: dict) -> tuple[str, list[str]]:
    lines: list[str] = []
    good = rep["group_a_gen"]
    bad = rep["group_b"] + rep["group_c"]
    if good:
        g_angles = [r.angle_p9_u10 for r in good if r.angle_p9_u10 >= -180]
        lines.append(f"Grupo A angle med={statistics.median(g_angles):.0f}° dist_p9 med={statistics.median([r.distance_to_p9 for r in good if r.distance_to_p9>=0]):.1f}m")
    if bad:
        b_angles = [r.angle_p9_u10 for r in bad if r.angle_p9_u10 >= -180]
        lines.append(f"Grupo B/C angle med={statistics.median(b_angles):.0f}° dist_p9 med={statistics.median([r.distance_to_p9 for r in bad if r.distance_to_p9>=0]):.1f}m")

    gen_not_pocket = [r for r in rep["group_a_gen"] if not r.in_pocket]
    if gen_not_pocket:
        lines.append(
            "Generated usa posição real u10 (often center/ahead), não pocket exato — "
            f"{sum(1 for r in gen_not_pocket if r.u10_lane=='center')}/{len(gen_not_pocket)} center lane."
        )

    root = "generator_and_slot_geometry"
    if rep["reject_ctr"].get("not_considered_by_generator", 0) > len(rep["rows"]) * 0.5:
        root = "generator_does_not_consider_presupport_geometry"
    if len(rep["group_a_safe"]) > 0 and len(rep["group_a_sel"]) == 0:
        lines.append("Safe passes exist but Chain never selects p9→u10 — score/selection not generator-only.")

    return root, lines


def diagnose(rep: dict) -> tuple[str, list[str], list[str]]:
    lines: list[str] = []
    rec: list[str] = []
    n = len(rep["rows"])
    if n == 0:
        return "no_data", ["Sem followups/handoff nos lotes."], ["Verificar lotes."]

    sust = sum(1 for s in rep["sustained"] if s["sustained_plus1_plus3"])
    lines.extend(pocket_vs_generated(rep))
    lines.append(
        f"Generated={len(rep['group_a_gen'])} safe={len(rep['group_a_safe'])} "
        f"selected={len(rep['group_a_sel'])} sustained+1/+3={sust}"
    )
    top_rej = rep["reject_ctr"].most_common(5)
    lines.append(f"Reject breakdown: {top_rej}")

    cmp = compare_groups(rep)
    if cmp["A_generated"].get("n") and cmp["C_not_considered"].get("n"):
        lines.append(
            f"A vs C: dist_p9 {cmp['A_generated']['dist_p9']:.1f} vs {cmp['C_not_considered']['dist_p9']:.1f}m; "
            f"ahead {cmp['A_generated']['ahead_pct']:.0f}% vs {cmp['C_not_considered']['ahead_pct']:.0f}%"
        )

    root, slot_lines = slot_diagnosis(rep)
    lines.extend(slot_lines)

    if sust >= 1 and len(rep["group_a_safe"]) >= 2:
        rec.append("Amostra pequena mas sustained existe — pass generator audit C++ nos casos A antes de slot A/B.")
    elif len(rep["group_a_gen"]) >= 3:
        rec.append("Gerador considera p9→u10 pontualmente; sanity slot ajustado (menos inward / mais aligned).")
    else:
        rec.append("Amostra pequena + not_considered domina — mais logs C++ no StrictCheckPassGenerator.")

    rec.append("A/B u10-only v2 ainda não recomendado.")
    rec.append("Manter flags false; sem alteração de comportamento neste passo.")
    return root, lines, rec


def print_report(rep: dict) -> None:
    print("=== P9ToU10PassGeneratorFocusedAudit ===\n")

    print("A. Lotes analisados")
    for root in rep["roots"]:
        bn = os.path.basename(root)
        print(f"  {root} ({rep['batch_stats'].get(bn, 0)} followup rows)")

    print("\nB. Janelas p9 carrier/handoff")
    print(f"  followup rows total: {len(rep['rows'])}")
    print(f"  handoff/carrier anchored: {rep['handoff_windows']}")

    print("\nC. p9→u10 generated/safe/selected/sustained")
    print(f"  generated: {len(rep['group_a_gen'])}")
    print(f"  safe: {len(rep['group_a_safe'])}")
    print(f"  selected: {len(rep['group_a_sel'])}")
    sust = sum(1 for s in rep["sustained"] if s["sustained_plus1_plus3"])
    print(f"  sustained +1/+3 assignments: {sust}")

    print("\nD. Comparação Grupo A vs B/C")
    cmp = compare_groups(rep)
    for g, st in cmp.items():
        if st:
            print(f"  {g}: n={st['n']} dist_p9={st.get('dist_p9',-1):.1f} angle={st.get('angle',-1):.0f} "
                  f"u10_mark={st.get('u10_mark',-1):.1f} ahead={st.get('ahead_pct',0):.0f}%")

    print("\nE. Rejection breakdown")
    print(f"  {dict(rep['reject_ctr'])}")
    print(f"  wing classifications: {dict(rep['class_ctr'].most_common(8))}")

    print("\nF. Por que pocket ≠ generated")
    for line in pocket_vs_generated(rep):
        print(f"  - {line}")

    print("\nG. Geometria casos bons (A generated)")
    for r in rep["group_a_gen"][:10]:
        print(
            f"  {r.match} cyc={r.cycle} h={r.horizon} dist_p9={r.distance_to_p9:.1f} "
            f"angle={r.angle_p9_u10:.0f} lane={r.u10_lane} rel={r.rel_to_p9} "
            f"pocket={r.in_pocket} safe={r.pass_safe} cls={r.wing_classification}"
        )

    print("\nH. Geometria not_considered (handoff window, sample)")
    for r in rep["not_considered_top"][:10]:
        print(
            f"  {r.match} cyc={r.cycle} h={r.horizon} "
            f"dist_p9={r.distance_to_p9:.1f} lane={r.u10_lane} rel={r.rel_to_p9} "
            f"cls={r.wing_classification} detail={r.reject_detail[:60]}"
        )

    print("\nI. Slot u10_more_inside")
    _, slot_lines = slot_diagnosis(rep)
    for line in slot_lines:
        print(f"  - {line}")

    root, diag, rec = diagnose(rep)
    print("\nJ. Problema principal")
    print(f"  root: {root}")

    print("\nK. Próximo passo")
    for line in rec:
        print(f"  - {line}")

    print("\n--- Top lists ---")
    print(f"  generated all ({len(rep['group_a_gen'])}):")
    for r in rep["group_a_gen"]:
        print(f"    {r.batch} {r.match} c={r.cycle} h={r.horizon} safe={r.pass_safe} sel={r.pass_selected}")
    print(f"  safe ({len(rep['group_a_safe'])}):")
    for r in rep["group_a_safe"]:
        print(f"    {r.batch} {r.match} c={r.cycle} h={r.horizon}")
    print(f"  sustained +1/+3:")
    for s in rep["sustained"]:
        if s["sustained_plus1_plus3"]:
            print(f"    {s['match']} a={s['assignment_id']} gen={s['gen_horizons']} safe={s['safe_horizons']}")
    print(f"  pocket sem gen (top {min(20,len(rep['pocket_no_gen_top']))}):")
    for r in rep["pocket_no_gen_top"][:5]:
        print(f"    {r.match} c={r.cycle} h={r.horizon} dist_tgt={r.distance_to_target:.1f} reject={r.reject_reason}")


def main() -> None:
    ap = argparse.ArgumentParser(description="P9ToU10PassGeneratorFocusedAudit")
    ap.add_argument("--roots", nargs="*", default=list(DEFAULT_ROOTS))
    args = ap.parse_args()
    rep = analyze_roots(args.roots)
    print_report(rep)


if __name__ == "__main__":
    main()
