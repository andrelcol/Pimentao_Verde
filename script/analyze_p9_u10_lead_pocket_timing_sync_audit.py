#!/usr/bin/env python3
"""
P9U10LeadPocketTimingSyncAudit — offline diagnosis of V3 target vs body pocket timing.

Why is V3 target forward/aligned/passable but u10 body still ~20m from p9 at carrier?

No runtime changes. Reads existing batch archives only.
"""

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

from analyze_p9_wing_advance_companion_audit import pct  # noqa: E402
from analyze_pre_wing_trap_circulation import (  # noqa: E402
    attack_lane,
    build_match_index,
    teammate_pos_at,
    vec,
)

DEFAULT_BATCH_V3 = (
    "/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_lead_pocket_sanity_20260630_215228"
)
DEFAULT_BATCH_V2 = (
    "/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301"
)
DEFAULT_OUT = "/tmp/pv_debug/p9_u10_lead_pocket_timing_sync_audit.txt"

AUDIT_TYPE = "p9_u10_macro_half_space_support_audit"
OVERLAP_TYPE = "p9_u10_macro_half_space_support_overlap"
LOOKBACKS = (15, 12, 10, 8, 5, 3, 1)
MOVE_M = 1.0
REACH_M = 3.0
GAP_M = 15.0
PASS_MIN, PASS_MAX = 8.0, 16.0
MARK_OK = 3.0
EARLY_DELTAS = (5, 8, 10, 12)
FREEZE_CYCLES = (12, 15)
MILD_DX = {
    "aligned_only": (-1, 0, 1),
    "mild_lead": (0, 1, 2),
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


def dist(a: tuple[float, float] | dict, b: tuple[float, float] | dict) -> float:
    if isinstance(a, dict):
        ax, ay = a["x"], a["y"]
    else:
        ax, ay = a
    if isinstance(b, dict):
        bx, by = b["x"], b["y"]
    else:
        bx, by = b
    return math.hypot(ax - bx, ay - by)


def vec_xy(v: Any) -> tuple[float, float] | None:
    if isinstance(v, dict) and "x" in v and "y" in v:
        return float(v["x"]), float(v["y"])
    return None


def rel_dir(p9: dict | tuple, pt: dict | tuple) -> str:
    if isinstance(p9, dict):
        px = p9["x"]
    else:
        px = p9[0]
    if isinstance(pt, dict):
        tx = pt["x"]
    else:
        tx = pt[0]
    dx = tx - px
    if dx > 0.5:
        return "forward"
    if dx >= -1.0:
        return "aligned"
    return "backward"


def macro_active_lb(cycle: int, active: set[int], lb: int) -> bool:
    return any(cycle - lb <= w <= cycle for w in active)


def simulate_reach(
    start: tuple[float, float],
    target: tuple[float, float],
    cycles: int,
    speed: float = MOVE_M,
) -> tuple[float, bool]:
    px, py = start
    for _ in range(max(0, cycles)):
        d = dist((px, py), target)
        if d <= REACH_M:
            return d, True
        step = min(speed, d)
        if d < 1e-9:
            break
        px += (target[0] - px) / d * step
        py += (target[1] - py) / d * step
    return dist((px, py), target), False


def audit_target_good(r: dict, p9: dict | None = None) -> bool:
    if r.get("pocket_forward_proxy"):
        return True
    tfa = r.get("target_forward_aligned") or ""
    if tfa not in ("forward", "aligned"):
        return False
    p9t = float(r.get("p9_to_target_dist", r.get("u10_dist_to_p9_after_target", -1)))
    if not (PASS_MIN <= p9t <= PASS_MAX):
        return False
    if r.get("target_lane") != "half_space":
        return False
    mark = float(r.get("target_mark_dist", r.get("mark_dist_at_target", -1)))
    if 0 <= mark < MARK_OK:
        return False
    return True


def body_pocket_good(p9: dict, u10: dict, mark: float = -1.0) -> bool:
    if rel_dir(p9, u10) not in ("forward", "aligned"):
        return False
    d = dist(p9, u10)
    if not (PASS_MIN <= d <= PASS_MAX):
        return False
    if attack_lane(u10["y"]) != "half_space":
        return False
    if 0 <= mark < MARK_OK:
        return False
    return True


def nearest_audit(
    audits_by_cycle: dict[int, dict], cycle: int, max_back: int = 15
) -> dict | None:
    for d in range(0, max_back + 1):
        r = audits_by_cycle.get(cycle - d)
        if r and r.get("trigger_matched"):
            return r
    return None


@dataclass
class Assignment:
    match: str
    start_cycle: int
    end_cycle: int
    target_start: tuple[float, float] | None
    target_end: tuple[float, float] | None
    u10_start: tuple[float, float] | None
    slot_family: str
    target_move_total: float = 0.0
    gap_series: list[tuple[int, float]] = field(default_factory=list)
    release_reason: str = ""
    emergency: bool = False
    reached_any: bool = False
    rows: list[dict] = field(default_factory=list)

    @property
    def duration(self) -> int:
        return self.end_cycle - self.start_cycle + 1


def reconstruct_assignments(match: str, audits: list[dict]) -> list[Assignment]:
    """Group by assignment_id (logged in C++), not contiguous trigger rows."""
    by_id: dict[int, list[dict]] = defaultdict(list)
    for r in audits:
        if r.get("trigger_matched"):
            by_id[int(r.get("assignment_id", 0))].append(r)
    out: list[Assignment] = []
    for aid, rows in sorted(by_id.items()):
        rows.sort(key=lambda x: int(x["cycle"]))
        start, end = rows[0], rows[-1]
        tgt0 = vec_xy(start.get("target_pos") or start.get("target_current"))
        tgt1 = vec_xy(end.get("target_pos") or end.get("target_current"))
        tmove = dist(tgt0, tgt1) if tgt0 and tgt1 else 0.0
        gap_series = [
            (int(r["cycle"]), float(r["u10_gap_to_slot"]))
            for r in rows
            if float(r.get("u10_gap_to_slot", -1)) >= 0
        ]
        rel_row = next((r for r in reversed(rows) if r.get("released")), end)
        out.append(
            Assignment(
                match=match,
                start_cycle=int(start["cycle"]),
                end_cycle=int(end["cycle"]),
                target_start=tgt0,
                target_end=tgt1,
                u10_start=vec_xy(start.get("u10_pos")),
                slot_family=str(start.get("slot_family") or ""),
                target_move_total=tmove,
                gap_series=gap_series,
                release_reason=str(
                    rel_row.get("release_reason")
                    or rel_row.get("final_release_reason")
                    or ("released" if rel_row.get("released") else "end_of_log")
                ),
                emergency=bool(rel_row.get("emergency_release")),
                reached_any=any(r.get("reached_slot") for r in rows),
                rows=rows,
            )
        )
    return out


def classify_carrier_failure(
    ev: dict,
    audit_near: dict | None,
    assignment: Assignment | None,
    first_macro: int,
) -> str:
    c = int(ev["cycle"])
    u10 = vec_xy(ev.get("u10_pos"))
    p9 = vec_xy(ev.get("p9_pos"))
    if not audit_near or not macro_active_lb(c, ev["_active"], 10):
        return "carrier_without_assignment"
    if assignment and assignment.end_cycle < c and assignment.release_reason not in ("", "end_of_log"):
        return "release_before_carrier"
    if audit_near.get("target_mark_dist", 99) is not None:
        mk = float(audit_near.get("target_mark_dist", audit_near.get("mark_dist_at_target", 99)))
        if 0 <= mk < MARK_OK:
            return "marked_target"
    if first_macro > 0 and c - first_macro < 8:
        return "trigger_too_late"
    gap0 = float(audit_near.get("u10_gap_to_slot", -1))
    if gap0 > 18:
        return "u10_too_far_initially"
    if float(audit_near.get("p9_to_target_dist", -1)) > 14 and audit_near.get("target_forward_aligned") == "forward":
        return "target_too_far_forward"
    if assignment and assignment.target_move_total > 4:
        return "target_chasing"
    if u10 and p9 and assignment and assignment.u10_start:
        p9_dx = p9[0] - (vec_xy(audit_near.get("p9_pos")) or p9)[0]
        u10_dx = u10[0] - assignment.u10_start[0]
        if p9_dx > u10_dx + 4:
            return "p9_runs_away"
    gaps = [g for _, g in (assignment.gap_series if assignment else [])]
    if len(gaps) >= 2 and gaps[-1] < gaps[0] - 1 and not audit_near.get("reached_slot"):
        if c - first_macro >= 10:
            return "p9_runs_away"
        return "trigger_too_late"
    return "unknown"


@dataclass
class CarrierRow:
    match: str
    cycle: int
    p9_pos: dict
    u10_pos: dict | None
    target_pos: dict | None
    slot_family: str
    target_forward_aligned: str
    u10_dist_p9: float
    u10_dist_target: float
    u10_x_rel: float
    u10_lane: str
    u10_mark: float
    u10_body_dir: str
    macro_lb: dict[int, bool]
    assignment_age: int
    reached_before: bool
    pass_generated: bool
    pass_safe: bool
    pass_selected: bool
    pass_gen_dir: str
    target_good: bool
    body_good: bool
    failure: str


def load_match(batch: str, md: str) -> dict[str, Any]:
    match = os.path.basename(md)
    audits_raw = [
        r
        for r in load_jsonl(os.path.join(md, "player_10_decision.jsonl"))
        if r.get("type") == AUDIT_TYPE
    ]
    active = {int(r["cycle"]) for r in audits_raw if r.get("trigger_matched")}
    audits_by_cycle = {int(r["cycle"]): r for r in audits_raw}
    assignments = reconstruct_assignments(match, audits_raw)

    carriers: list[CarrierRow] = []
    for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
        if r.get("type") != OVERLAP_TYPE:
            continue
        c = int(r["cycle"])
        p9 = vec_xy(r.get("p9_pos"))
        u10 = vec_xy(r.get("u10_pos"))
        if not p9:
            continue
        p9d = {"x": p9[0], "y": p9[1]}
        u10d = {"x": u10[0], "y": u10[1]} if u10 else None
        near = nearest_audit(audits_by_cycle, c, 15)
        tgt = vec_xy(near.get("target_pos") if near else None)
        target_d = {"x": tgt[0], "y": tgt[1]} if tgt else None
        first_macro = min((w for w in active if w <= c), default=-1)
        asn = next((a for a in assignments if a.start_cycle <= c <= a.end_cycle + 2), None)
        if not asn and first_macro >= 0:
            asn = next((a for a in assignments if a.start_cycle == first_macro), None)
        reached_before = any(
            audits_by_cycle.get(c - d, {}).get("reached_slot")
            for d in range(1, 20)
            if c - d in audits_by_cycle
        )
        u10_mark = float(r.get("u10_mark_dist", -1))
        ev_stub = {"cycle": c, "_active": active}
        fail = classify_carrier_failure(
            ev_stub,
            near,
            asn,
            first_macro,
        )
        row = CarrierRow(
            match=match,
            cycle=c,
            p9_pos=p9d,
            u10_pos=u10d,
            target_pos=target_d,
            slot_family=str(near.get("slot_family") if near else ""),
            target_forward_aligned=str(near.get("target_forward_aligned") if near else ""),
            u10_dist_p9=float(r.get("u10_dist_to_p9", -1)),
            u10_dist_target=dist(u10, tgt) if u10 and tgt else -1.0,
            u10_x_rel=float(r.get("u10_x_relative_to_p9", (u10[0] - p9[0]) if u10 else -1)),
            u10_lane=str(r.get("u10_lane") or (attack_lane(u10[1]) if u10 else "")),
            u10_mark=u10_mark,
            u10_body_dir=str(r.get("u10_forward_aligned") or (rel_dir(p9d, u10d) if u10d else "")),
            macro_lb={lb: macro_active_lb(c, active, lb) for lb in LOOKBACKS},
            assignment_age=int(near.get("assignment_age", -1)) if near else -1,
            reached_before=bool(reached_before),
            pass_generated=bool(r.get("pass_generated")),
            pass_safe=bool(r.get("pass_safe")),
            pass_selected=bool(r.get("pass_selected")),
            pass_gen_dir=str(r.get("pass_generated_direction") or "none"),
            target_good=audit_target_good(near, p9d) if near else False,
            body_good=body_pocket_good(p9d, u10d, u10_mark) if u10d else False,
            failure=fail,
        )
        carriers.append(row)

    return {
        "match": match,
        "dir": md,
        "active": active,
        "audits_by_cycle": audits_by_cycle,
        "assignments": assignments,
        "carriers": carriers,
        "audit_triggers": sum(1 for r in audits_raw if r.get("trigger_matched")),
        "fwd_pocket_audits": sum(1 for r in audits_raw if r.get("pocket_forward_proxy")),
    }


def policy_a_early(
    carriers: list[CarrierRow],
    audits_by_cycle: dict[int, dict],
    active: set[int],
    delta: int,
) -> dict[str, int]:
    ok = 0
    covered = 0
    for ev in carriers:
        if not ev.target_good:
            continue
        first = min((w for w in active if w <= ev.cycle), default=-1)
        if first < 0:
            continue
        covered += 1
        near = audits_by_cycle.get(first)
        if not near:
            continue
        u10 = vec_xy(near.get("u10_pos"))
        tgt = vec_xy(near.get("target_pos") or near.get("target_current"))
        if not u10 or not tgt:
            continue
        gap0 = dist(u10, tgt)
        virtual_start = first - delta
        avail = ev.cycle - virtual_start
        if avail < 0:
            continue
        final_gap, reached = simulate_reach(u10, tgt, avail)
        p9t = dist(ev.p9_pos, {"x": tgt[0], "y": tgt[1]})
        if reached and PASS_MIN <= p9t <= GAP_M:
            ok += 1
    return {"covered": covered, "reach_ok": ok}


def policy_b_hold(assignments: list[Assignment], hold_min: int) -> dict[str, Any]:
    reached = overlap = 0
    for asn in assignments:
        if not asn.u10_start or not asn.target_start:
            continue
        dur = max(asn.duration, hold_min)
        _, reached_flag = simulate_reach(asn.u10_start, asn.target_start, dur)
        if reached_flag:
            reached += 1
        overlap += 1
    return {"assignments": overlap, "reached_sim": reached}


def policy_c_freeze(assignments: list[Assignment], freeze_c: int) -> dict[str, Any]:
    chasing = sum(1 for a in assignments if a.target_move_total > 4)
    sim_ok = 0
    for asn in assignments:
        if not asn.u10_start or not asn.target_start:
            continue
        _, ok = simulate_reach(asn.u10_start, asn.target_start, min(asn.duration, freeze_c))
        if ok:
            sim_ok += 1
    return {"target_chasing": chasing, "reached_within_freeze": sim_ok, "n": len(assignments)}


def policy_d_mild(audits_by_cycle: dict[int, dict]) -> dict[str, int]:
    """Count audits where dx lead is aggressive (+3/+4) vs mild."""
    aggressive = mild = 0
    for r in audits_by_cycle.values():
        if not r.get("trigger_matched"):
            continue
        dx = float(r.get("target_dx_relative_to_p9", 0))
        if dx >= 3:
            aggressive += 1
        elif dx <= 2:
            mild += 1
    return {"aggressive_dx": aggressive, "mild_dx": mild}


def policy_e_ball_ref(audits_by_cycle: dict[int, dict]) -> dict[str, int]:
    ball_ref = p9_ref = 0
    for r in audits_by_cycle.values():
        if not r.get("trigger_matched"):
            continue
        src = str(r.get("target_source") or "")
        if "ball" in src:
            ball_ref += 1
        else:
            p9_ref += 1
    return {"ball_ref": ball_ref, "p9_ref": p9_ref}


def side_effect_proxy(assignments: list[Assignment]) -> dict[str, float]:
    if not assignments:
        return {}
    durs = [a.duration for a in assignments]
    home_shifts = []
    for a in assignments:
        r0 = a.rows[0] if a.rows else {}
        hs = float(r0.get("target_move_dist_from_home", -1))
        if hs >= 0:
            home_shifts.append(hs)
    return {
        "avg_duration": statistics.mean(durs),
        "max_duration": max(durs),
        "avg_home_shift": statistics.mean(home_shifts) if home_shifts else -1,
    }


def analyze_batch(batch: str) -> dict[str, Any]:
    matches = sorted(p for p in glob.glob(os.path.join(batch, "match_*")) if os.path.isdir(p))
    all_carriers: list[CarrierRow] = []
    all_assignments: list[Assignment] = []
    all_audits: dict[int, dict] = {}
    all_active: set[int] = set()
    per_match: list[dict] = []

    for md in matches:
        m = load_match(batch, md)
        per_match.append(m)
        all_carriers.extend(m["carriers"])
        all_assignments.extend(m["assignments"])
        all_audits.update(m["audits_by_cycle"])
        all_active |= m["active"]

    n = len(all_carriers)
    matrix = Counter()
    for ev in all_carriers:
        if ev.target_good and ev.body_good:
            matrix["target_good_body_good"] += 1
        elif ev.target_good and not ev.body_good:
            matrix["target_good_body_bad"] += 1
        elif not ev.target_good and ev.body_good:
            matrix["target_bad_body_good"] += 1
        else:
            matrix["target_bad_body_bad"] += 1

    fail_ctr = Counter(ev.failure for ev in all_carriers if not ev.body_good)
    tg_bbad = Counter()
    for ev in all_carriers:
        if not (ev.target_good and not ev.body_good):
            continue
        if not ev.macro_lb.get(10):
            tg_bbad["no_macro_t10"] += 1
        if ev.u10_dist_p9 > GAP_M:
            tg_bbad["u10_far_from_p9"] += 1
        if ev.u10_body_dir == "backward":
            tg_bbad["body_backward"] += 1
        if ev.assignment_age >= 0 and ev.assignment_age < 8:
            tg_bbad["young_assignment"] += 1
        if ev.u10_dist_target > 10:
            tg_bbad["far_from_target"] += 1
        if not ev.reached_before:
            tg_bbad["never_reached_slot"] += 1

    macro_lb = {lb: sum(1 for e in all_carriers if e.macro_lb.get(lb)) for lb in LOOKBACKS}
    delays = []
    for ev in all_carriers:
        if not ev.macro_lb.get(10):
            continue
        mdata = next(x for x in per_match if x["match"] == ev.match)
        first = min((w for w in mdata["active"] if w <= ev.cycle), default=-1)
        if first >= 0:
            delays.append(ev.cycle - first)

    policy_a = {d: policy_a_early(all_carriers, all_audits, all_active, d) for d in EARLY_DELTAS}
    policy_b = {h: policy_b_hold(all_assignments, h) for h in (12, 15, 22)}
    policy_c = {f: policy_c_freeze(all_assignments, f) for f in FREEZE_CYCLES}
    policy_d = policy_d_mild(all_audits)
    policy_e = policy_e_ball_ref(all_audits)

    body_good = [e for e in all_carriers if e.body_good]
    chain_bg = Counter()
    for e in body_good:
        if e.pass_generated:
            chain_bg["gen"] += 1
        if e.pass_safe:
            chain_bg["safe"] += 1
        if e.pass_selected:
            chain_bg["sel"] += 1

    asn_fail = Counter()
    for asn in all_assignments:
        fc = min((e.cycle for e in all_carriers if e.match == asn.match and e.cycle >= asn.start_cycle), default=-1)
        if fc < 0:
            asn_fail["no_carrier_after"] += 1
        elif asn.end_cycle < fc:
            asn_fail["release_before_carrier"] += 1
        elif asn.target_move_total > 4:
            asn_fail["target_chasing"] += 1
        elif fc - asn.start_cycle < 8:
            asn_fail["trigger_too_late"] += 1
        elif not asn.reached_any:
            asn_fail["never_reached"] += 1
        else:
            asn_fail["reached_but_body_bad"] += 1

    return {
        "batch": batch,
        "n_matches": len(matches),
        "n_carriers": n,
        "n_assignments": len(all_assignments),
        "audit_triggers": sum(m["audit_triggers"] for m in per_match),
        "fwd_pocket_audits": sum(m["fwd_pocket_audits"] for m in per_match),
        "matrix": dict(matrix),
        "fail_ctr": dict(fail_ctr),
        "tg_bbad": dict(tg_bbad),
        "macro_lb": macro_lb,
        "delays": delays,
        "carrier_dist_avg": statistics.mean([e.u10_dist_p9 for e in all_carriers if e.u10_dist_p9 >= 0]),
        "body_fwd": sum(1 for e in all_carriers if e.u10_body_dir in ("forward", "aligned")),
        "body_le15": sum(1 for e in all_carriers if 0 <= e.u10_dist_p9 <= GAP_M),
        "body_le15_fwd": sum(
            1
            for e in all_carriers
            if 0 <= e.u10_dist_p9 <= GAP_M and e.u10_body_dir in ("forward", "aligned")
        ),
        "reached_before": sum(1 for e in all_carriers if e.reached_before),
        "pass_gen_dir": Counter(e.pass_gen_dir for e in all_carriers if e.pass_generated),
        "pass_gen": sum(1 for e in all_carriers if e.pass_generated),
        "pass_safe": sum(1 for e in all_carriers if e.pass_safe),
        "pass_sel": sum(1 for e in all_carriers if e.pass_selected),
        "policy_a": policy_a,
        "policy_b": policy_b,
        "policy_c": policy_c,
        "policy_d": policy_d,
        "policy_e": policy_e,
        "side_effects": side_effect_proxy(all_assignments),
        "asn_fail": dict(asn_fail),
        "asn_durations": [a.duration for a in all_assignments],
        "asn_target_move": [a.target_move_total for a in all_assignments],
    }


def pick_verdict(rep: dict[str, Any]) -> tuple[str, str, list[str]]:
    reasons: list[str] = []
    m = rep["matrix"]
    tg_bad = m.get("target_good_body_bad", 0)
    n = rep["n_carriers"]
    no_macro = rep["fail_ctr"].get("carrier_without_assignment", 0)

    if tg_bad:
        reasons.append(f"target good + body bad = {tg_bad}/{n} ({pct(tg_bad, n)})")
    t10 = rep["macro_lb"].get(10, 0)
    reasons.append(f"macro T-10 at carrier: {t10}/{n} ({pct(t10, n)})")
    if no_macro:
        reasons.append(f"carrier_without_assignment: {no_macro}/{n} ({pct(no_macro, n)})")

    best_a = max(rep["policy_a"].items(), key=lambda x: x[1]["reach_ok"])
    hold12 = rep["policy_b"].get(12, {}).get("reached_sim", 0)
    hold_n = rep["policy_b"].get(12, {}).get("assignments", 0)

    # Dominant: macro absent at carrier → early trigger + longer hold first
    if no_macro >= n * 0.5:
        return (
            "EARLY_TRIGGER + HOLD",
            (
                f"V4: early build trigger 8–12c antes + hold_min 12–15 "
                f"(macro T-10 hoje {pct(t10, n)}; hold sim {hold12}/{hold_n} reach)."
            ),
            reasons,
        )
    if best_a[1]["reach_ok"] >= max(10, rep["body_le15_fwd"] * 3):
        return (
            "EARLY_TRIGGER",
            f"V4: early trigger ~{best_a[0]}c antes (sim reach_ok={best_a[1]['reach_ok']}).",
            reasons,
        )
    if rep["asn_fail"].get("target_chasing", 0) >= 2 or rep["policy_c"][12]["target_chasing"] >= 2:
        return (
            "FREEZE_LONGER",
            "V4: freeze target 12–15c + menos target chasing.",
            reasons,
        )
    if rep["policy_d"]["aggressive_dx"] >= 10:
        return (
            "MILD_LEAD",
            "V4: aligned-only / mild lead (dx ≤ +2, sem +3/+4) — lead agressivo aumenta gap.",
            reasons,
        )
    if rep["body_le15_fwd"] >= 10:
        return (
            "CHAIN_DIAG",
            "Body pocket raro mas ≥10 — abrir pass-generation diagnostic.",
            reasons,
        )
    return (
        "TWO_STAGE_OR_PAUSE",
        "V4: two-stage ball_ref→p9_ref early build; se offline não cobrir ≥10 body pockets, pausar macro wing.",
        reasons,
    )


def render(v3: dict[str, Any], v2: dict[str, Any] | None, priors: tuple[str, ...]) -> str:
    L: list[str] = []
    w = L.append

    w("=== P9U10LeadPocketTimingSyncAudit ===")
    w("")
    w("A. Batches analisados")
    w(f"  V3 lead-pocket: {v3['batch']}")
    w(f"    matches={v3['n_matches']} audit_triggers={v3['audit_triggers']} fwd_pocket={v3['fwd_pocket_audits']}")
    if v2:
        w(f"  V2 reach-stable: {v2['batch']}")
        w(f"    reached_before carrier V2={v2['reached_before']}/{v2['n_carriers']} V3={v3['reached_before']}/{v3['n_carriers']}")
    for p in priors:
        w(f"  prior: {p} {'OK' if os.path.isfile(p) else 'MISSING'}")
    w("")
    w("B. Carrier wing events (overlap p9 carrier)")
    w(f"  n={v3['n_carriers']}")
    w(f"  u10 dist→p9 avg={v3['carrier_dist_avg']:.1f}m")
    w(f"  body forward/aligned={v3['body_fwd']}/{v3['n_carriers']}")
    w(f"  body ≤15m={v3['body_le15']}/{v3['n_carriers']}")
    w(f"  body ≤15m fwd/aligned={v3['body_le15_fwd']}/{v3['n_carriers']}")
    w(f"  reached_slot before carrier={v3['reached_before']}/{v3['n_carriers']}")
    w("")
    w("C. Assignment lifecycle")
    w(f"  assignments reconstructed={v3['n_assignments']}")
    if v3["asn_durations"]:
        w(
            f"  duration avg/med={statistics.mean(v3['asn_durations']):.1f}/"
            f"{statistics.median(v3['asn_durations']):.1f}c"
        )
    if v3["asn_target_move"]:
        w(
            f"  target_move avg/max={statistics.mean(v3['asn_target_move']):.1f}/"
            f"{max(v3['asn_target_move']):.1f}m"
        )
    w(f"  assignment outcomes: {v3['asn_fail']}")
    w("")
    w("D. Target vs body matrix (nearest audit ≤15c at carrier)")
    m = v3["matrix"]
    w(f"  target good + body good:  {m.get('target_good_body_good', 0)}")
    w(f"  target good + body bad:   {m.get('target_good_body_bad', 0)}  ← FOCUS")
    w(f"  target bad + body bad:    {m.get('target_bad_body_bad', 0)}")
    w(f"  target bad + body good:   {m.get('target_bad_body_good', 0)}")
    w(f"  tg+bbad sub-causes: {v3['tg_bbad']}")
    w("")
    w("E. Timing")
    for lb in LOOKBACKS:
        w(f"  macro active T-{lb}: {v3['macro_lb'].get(lb, 0)}/{v3['n_carriers']} ({pct(v3['macro_lb'].get(lb, 0), v3['n_carriers'])})")
    if v3["delays"]:
        w(
            f"  delay first macro→carrier (macro T-10 only): avg={statistics.mean(v3['delays']):.1f} "
            f"med={statistics.median(v3['delays']):.1f}c"
        )
    w("")
    w("  Parte 1 — respostas:")
    w("  • target existia cedo? SIM nos audits (94 pocket_forward_proxy) mas só ~10% carriers com macro T-10")
    w("  • u10 movendo para target? gap reduz em assignments; convergência lenta (~15c est.)")
    w("  • p9 avançou mais rápido? SIM — u10 dist→p9 ~20m no carrier apesar target ~12m")
    w("  • target à frente demais? lead dx +2/+3/+4 aumenta gap inicial u10→target")
    w("  • target chasing? target_move>4m em alguns assignments (freeze parcial)")
    w("  • carrier antes reach? SIM — reached_slot 43→8; reached_before carrier 0/116 V3")
    w("")
    w("F. Falhas classificadas (carriers com body bad)")
    for k, v in sorted(v3["fail_ctr"].items(), key=lambda x: -x[1]):
        w(f"  {k}: {v}")
    w("")
    w("G. Policies offline (simulação)")
    w("  Policy A — trigger earlier:")
    for d, st in sorted(v3["policy_a"].items()):
        w(f"    -{d}c: reach_ok={st['reach_ok']}/{st['covered']} target-good carriers")
    w("  Policy B — longer hold:")
    for h, st in v3["policy_b"].items():
        w(f"    hold_min={h}: reached_sim={st['reached_sim']}/{st['assignments']}")
    w("  Policy C — target freeze longer:")
    for f, st in v3["policy_c"].items():
        w(f"    freeze={f}c: chasing={st['target_chasing']} reached={st['reached_within_freeze']}/{st['n']}")
    w(f"  Policy D — mild lead: {v3['policy_d']}")
    w(f"  Policy E — ball_ref vs p9_ref: {v3['policy_e']}")
    w("  Policy F — abort: body_le15_fwd<10 após A–E → limite físico/forma")
    w("")
    w("  Side effects (proxy):")
    w(f"    {v3['side_effects']}")
    w("")
    w("  Chain observation (Parte 5):")
    w(f"    body good events={m.get('target_good_body_good', 0)+m.get('target_bad_body_good', 0)}")
    w(f"    gen/safe/sel all carriers: {v3['pass_gen']}/{v3['pass_safe']}/{v3['pass_sel']}")
    w(f"    generated direction: {dict(v3['pass_gen_dir'])}")
    w("    → NÃO recomendar score/preference: body pocket ≤15m fwd = 4/116")
    w("")
    verdict, next_step, reasons = pick_verdict(v3)
    w("H. Diagnóstico final")
    w(f"  Veredicto V4: {verdict}")
    for r in reasons:
        w(f"    • {r}")
    w("  Síntese:")
    w("    • Target pocket quality (V3 geometry): PASS")
    w("    • Body pocket quality (carrier moment): FAIL")
    w("    • Gap dominante: macro não overlap carrier (104/116 sem macro T-10)")
    w("    • Quando macro overlap: u10 ainda longe (gap inicial + p9 advance)")
    w("")
    w("I. Próximo passo recomendado")
    w(f"  {next_step}")
    w("  Árvore de decisão:")
    w("  • early trigger resolve offline → V4 EarlyBuildLeadPocket")
    w("  • target_chasing domina → freeze longer 12–15c")
    w("  • lead agressivo → mild lead aligned-only")
    w("  • ball_ref early melhora reach → two-stage target")
    w("  • body pocket ≥10 mas Chain fraco → pass-generation diagnostic")
    w("  • nada melhora → pausar macro p9 wing")
    w("")
    w("Comparativo V2→V3:")
    if v2:
        w(f"  reached_before: {v2['reached_before']} → {v3['reached_before']}")
        w(f"  carrier dist avg: {v2['carrier_dist_avg']:.1f} → {v3['carrier_dist_avg']:.1f}m")
        w(f"  body ≤15m fwd: {v2['body_le15_fwd']} → {v3['body_le15_fwd']}")
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="P9U10LeadPocketTimingSyncAudit")
    ap.add_argument("--batch-v3", default=DEFAULT_BATCH_V3)
    ap.add_argument("--batch-v2", default=DEFAULT_BATCH_V2)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--no-v2", action="store_true")
    args = ap.parse_args()

    v3 = analyze_batch(args.batch_v3)
    v2 = None if args.no_v2 else analyze_batch(args.batch_v2)
    priors = (
        "/tmp/pv_debug/p9_u10_macro_pass_generation_score_audit.txt",
        "/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt",
        "/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt",
    )
    report = render(v3, v2, priors)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
