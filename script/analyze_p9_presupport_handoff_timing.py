#!/usr/bin/env python3
"""P9PreSupportHandoffTimingAudit — handoff/timing diagnosis for pre-support u10 sanity."""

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

DEFAULT_ROOTS = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_sanity_20260627_080814",
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_sanity_followup_fix",
)
GOAL_X = 52.5
REACH_M = 3.0
MARK_HEAVY = 3.0
MARK_OK = 5.0
HOLD_CURRENT = 8
HOLD_OPTIONS = (8, 10, 12, 15)
CARRIER_HORIZONS = (0, 1, 2, 3, 5)
PRESUPPORT_TYPES = {
    "p9_presupport_u10_trigger",
    "p9_presupport_u10_assignment_created",
    "p9_presupport_u10_assignment_executed",
    "p9_presupport_u10_assignment_reached",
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


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def inward_y(y: float, delta: float) -> float:
    if y < -0.5:
        return min(y + delta, -0.5)
    if y > 0.5:
        return max(y - delta, 0.5)
    return y


def pocket_u10(p9: tuple[float, float]) -> tuple[float, float]:
    px, py = p9
    return (px + 3.0, inward_y(py, 11.0))


def nearest_cycle(cycles: set[int], target: int, max_delta: int = 2) -> int | None:
    best: int | None = None
    best_d = max_delta + 1
    for c in cycles:
        d = abs(c - target)
        if d <= max_delta and d < best_d:
            best_d = d
            best = c
    return best


def u10_pos_from_prog(prog: dict | None) -> tuple[float, float] | None:
    if not prog:
        return None
    for p in prog.get("pass_options") or []:
        if p.get("receiver_unum") == 10:
            return vec_xy(p.get("receiver_pos"))
    return None


def u10_mark_from_prog(prog: dict | None) -> float:
    if not prog:
        return -1.0
    for p in prog.get("pass_options") or []:
        if p.get("receiver_unum") == 10:
            return float(p.get("nearest_opponent_dist") or -1)
    return -1.0


def is_p9_wing_kickable_snap(snap: dict) -> bool:
    if int(snap.get("ball_carrier_unum") or 0) != 9:
        return False
    if not snap.get("kickable_by_us"):
        return False
    d = float(snap.get("ball_carrier_dist_to_goal") or 0)
    lane = str(snap.get("ball_carrier_lane") or "")
    return 35.0 < d <= 60.0 and lane == "wing"


def is_p9_kickable_prog(prog: dict) -> bool:
    return int(prog.get("ball_carrier_unum") or 0) == 9 and bool(prog.get("kickable_by_us"))


def is_p9_wing_kickable_prog(prog: dict) -> bool:
    if not is_p9_kickable_prog(prog):
        return False
    d = float(prog.get("ball_carrier_dist_to_goal") or 0)
    lane = str(prog.get("ball_carrier_lane") or "")
    return 35.0 < d <= 60.0 and lane == "wing"


def chain_u10_pass(chain: dict | None) -> dict[str, Any]:
    out = {"generated": False, "safe": False, "selected": False, "reject": ""}
    if not chain:
        return out
    sel_ru = chain.get("selected_receiver")
    sel_act = chain.get("selected_action") or chain.get("final_selected_action_type")
    for c in chain.get("top_candidates") or []:
        if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
            continue
        ru = c.get("receiver_unum") or c.get("target_receiver")
        if ru != 10:
            continue
        out["generated"] = True
        out["safe"] = bool(c.get("safe_candidate") or c.get("safe_with_noise"))
        break
    if sel_act == "pass" and sel_ru == 10:
        out["selected"] = True
    return out


def wing_audit_u10(audit: dict | None) -> dict[str, Any]:
    out = {"generated": False, "safe": False, "reject": ""}
    if not audit:
        return out
    for recv in audit.get("receivers", []):
        if recv.get("receiver_unum") != 10:
            continue
        out["generated"] = bool(recv.get("has_generated_pass"))
        gen = recv.get("best_generated_pass") or {}
        out["safe"] = bool(gen.get("safe_with_noise") or gen.get("safe_with_noise_proxy"))
        if not out["generated"]:
            out["reject"] = str(recv.get("classification") or "not_considered_by_generator")
        elif not out["safe"]:
            out["reject"] = "opponent_can_intercept"
        return out
    return out


def kick_p9_action(kick: dict | None) -> str:
    if not kick:
        return ""
    return str(kick.get("selected_action") or "")


@dataclass
class AssignmentRow:
    match: str
    batch: str
    anchor: int
    trigger_cycle: int
    trigger_reason: str = ""
    ball_pos: tuple[float, float] | None = None
    p9_pos_create: tuple[float, float] | None = None
    u10_pos_create: tuple[float, float] | None = None
    target_pos: tuple[float, float] | None = None
    distance_to_target: float = -1.0
    target_mark_dist: float = -1.0
    hold_cycles: int = HOLD_CURRENT
    executed_cycles: int = 0
    first_reach_cycle: int | None = None
    cycles_to_reach: int | None = None
    min_distance: float = 999.0
    reached: bool = False
    reached_before_p9_carrier: bool = False
    reached_while_p9_carrier: bool = False
    reached_after_p9_left_wing: bool = False
    first_p9_carrier: int | None = None
    first_p9_wing_carrier: int | None = None
    delay_to_p9_carrier: int | None = None
    delay_to_p9_wing_carrier: int | None = None
    p9_carrier_before_expire: bool = False
    release_cycle: int | None = None
    release_reason: str = ""
    expire_cycle: int | None = None
    release_before_p9_carrier: bool = False
    expire_before_p9_carrier: bool = False
    release_while_close: bool = False
    release_p9_left_wing: bool = False
    release_target_marked: bool = False
    release_possession_lost: bool = False
    end_cycle: int = 0
    carrier_windows: list[dict] = field(default_factory=list)
    followups: list[dict] = field(default_factory=list)


def build_assignments(match_dir: str, batch: str) -> list[AssignmentRow]:
    match = os.path.basename(match_dir)
    presupport: list[dict] = []
    for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl")):
        if r.get("type") in PRESUPPORT_TYPES:
            presupport.append(r)

    presupport.sort(key=lambda r: int(r.get("cycle", 0)))

    prog_all = [
        r
        for r in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl"))
        if r.get("type") == "offensive_progression_snapshot"
    ]
    prog_by = p9audit.index_by_cycle(prog_all)
    prog_cycles = set(prog_by.keys())

    support_p9 = [
        r
        for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))
        if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9
    ]
    support_by = p9audit.index_by_cycle(support_p9)

    chain_by = p9audit.index_by_cycle(
        [
            r
            for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
            if r.get("type") == "chain_action_candidates"
        ]
    )
    kick_by = p9audit.index_by_cycle(
        [
            r
            for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
            if r.get("type") == "kick_decision"
        ]
    )
    wing_audit_by = {}
    for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl")):
        if r.get("type") == "wing_support_pass_target_audit":
            wing_audit_by[int(r["cycle"])] = r

    followups_by_anchor: dict[int, list[dict]] = defaultdict(list)
    for r in presupport:
        if r.get("type") == "p9_presupport_u10_chain_followup":
            followups_by_anchor[int(r.get("anchor_cycle", 0))].append(r)

    p9_carrier_cycles = sorted(c for c, p in prog_by.items() if is_p9_kickable_prog(p))
    p9_wing_carrier_cycles = sorted(c for c, p in prog_by.items() if is_p9_wing_kickable_prog(p))

    rows: list[AssignmentRow] = []
    active: AssignmentRow | None = None

    for ev in presupport:
        t = ev.get("type")
        cyc = int(ev.get("cycle", 0))

        if t == "p9_presupport_u10_assignment_created":
            if active:
                rows.append(active)
            trigger_cyc = cyc
            tr = str(ev.get("trigger_reason") or "ball_wing_progression")
            for prev in reversed(presupport):
                pc = int(prev.get("cycle", 0))
                if pc > cyc:
                    continue
                if prev.get("type") == "p9_presupport_u10_trigger" and cyc - pc <= 2:
                    trigger_cyc = pc
                    tr = str(prev.get("trigger_reason") or tr)
                    break
            active = AssignmentRow(
                match=match,
                batch=batch,
                anchor=cyc,
                trigger_cycle=trigger_cyc,
                trigger_reason=tr,
                ball_pos=vec_xy(ev.get("ball_pos")),
                p9_pos_create=vec_xy(ev.get("p9_pos")),
                u10_pos_create=vec_xy(ev.get("u10_pos")),
                target_pos=vec_xy(ev.get("target_pos")),
                distance_to_target=float(ev.get("distance_to_target") or -1),
                target_mark_dist=float(ev.get("target_mark_dist") or -1),
                hold_cycles=int(ev.get("hold_cycles") or HOLD_CURRENT),
                end_cycle=cyc + int(ev.get("hold_cycles") or HOLD_CURRENT),
            )
            continue

        if not active:
            continue

        if t == "p9_presupport_u10_assignment_executed":
            active.executed_cycles += 1
            d = float(ev.get("distance_to_target") or -1)
            if d >= 0:
                active.min_distance = min(active.min_distance, d)
            if ev.get("reached_target") or d <= REACH_M:
                if active.first_reach_cycle is None:
                    active.first_reach_cycle = cyc
                    active.cycles_to_reach = cyc - active.anchor
                active.reached = True
            active.end_cycle = max(active.end_cycle, cyc)

        elif t == "p9_presupport_u10_assignment_reached":
            active.reached = True
            if active.first_reach_cycle is None:
                active.first_reach_cycle = cyc
                active.cycles_to_reach = int(ev.get("cycles_to_reach") or cyc - active.anchor)
            active.end_cycle = max(active.end_cycle, cyc)

        elif t == "p9_presupport_u10_assignment_released":
            active.release_cycle = cyc
            active.release_reason = str(ev.get("release_reason") or "")
            active.end_cycle = cyc
            d = float(ev.get("distance_to_target") or -1)
            active.release_while_close = d >= 0 and d <= REACH_M + 2.0
            rr = active.release_reason
            active.release_p9_left_wing = rr == "p9_left_wing"
            active.release_target_marked = rr == "target_marked"
            active.release_possession_lost = rr == "possession_lost"
            rows.append(active)
            active = None

        elif t == "p9_presupport_u10_assignment_expired":
            active.expire_cycle = cyc
            active.end_cycle = cyc
            rows.append(active)
            active = None

    if active:
        rows.append(active)

    for row in rows:
        expire_at = row.anchor + row.hold_cycles
        if row.expire_cycle is None:
            row.expire_cycle = expire_at if row.end_cycle >= expire_at - 1 else None

        after = [c for c in p9_carrier_cycles if c >= row.trigger_cycle]
        wing_after = [c for c in p9_wing_carrier_cycles if c >= row.trigger_cycle]

        if after:
            row.first_p9_carrier = after[0]
            row.delay_to_p9_carrier = after[0] - row.trigger_cycle
        if wing_after:
            row.first_p9_wing_carrier = wing_after[0]
            row.delay_to_p9_wing_carrier = wing_after[0] - row.trigger_cycle

        end_bound = row.release_cycle or row.expire_cycle or row.end_cycle
        if row.first_p9_carrier is not None and end_bound is not None:
            row.p9_carrier_before_expire = row.first_p9_carrier <= end_bound
        if row.first_p9_carrier is not None:
            row.release_before_p9_carrier = bool(
                row.release_cycle is not None and row.release_cycle < row.first_p9_carrier
            )
            row.expire_before_p9_carrier = bool(
                (row.expire_cycle is not None and row.expire_cycle < row.first_p9_carrier)
                or (row.expire_cycle is None and end_bound is not None and end_bound < row.first_p9_carrier)
            )

        if row.first_reach_cycle is not None:
            if row.first_p9_carrier is None or row.first_reach_cycle < row.first_p9_carrier:
                row.reached_before_p9_carrier = True
            elif row.first_p9_wing_carrier and row.first_reach_cycle <= row.first_p9_wing_carrier + 2:
                row.reached_while_p9_carrier = True
            elif row.first_p9_wing_carrier and row.first_reach_cycle > row.first_p9_wing_carrier + 5:
                row.reached_after_p9_left_wing = True

        row.followups = followups_by_anchor.get(row.anchor, [])

        anchor_wing = row.first_p9_wing_carrier or row.first_p9_carrier
        if anchor_wing is None:
            continue

        target = row.target_pos
        for h in CARRIER_HORIZONS:
            cyc = anchor_wing + h
            prog = prog_by.get(nearest_cycle(prog_cycles, cyc) or -1)
            snap = support_by.get(nearest_cycle(set(support_by.keys()), cyc) or -1)
            chain = chain_by.get(cyc) or chain_by.get(cyc - 1) or chain_by.get(cyc + 1)
            kick = kick_by.get(cyc)
            wa = wing_audit_by.get(cyc) or wing_audit_by.get(cyc - 1)

            u10p = vec_xy(
                next(
                    (e for e in presupport if int(e.get("cycle", 0)) == cyc and e.get("u10_pos")),
                    {},
                ).get("u10_pos")
            )
            if not u10p:
                u10p = u10_pos_from_prog(prog)
            if not u10p and snap:
                for tm in snap.get("teammates") or []:
                    if tm.get("unum") == 10:
                        u10p = vec_xy(tm.get("pos"))
                        break

            d_tgt = dist(u10p, target) if u10p and target else -1.0
            in_pocket = d_tgt >= 0 and d_tgt <= REACH_M
            mark = u10_mark_from_prog(prog)
            cp = chain_u10_pass(chain)
            wu = wing_audit_u10(wa)
            gen = cp["generated"] or wu["generated"]
            safe = cp["safe"] or wu["safe"]
            reject = wu["reject"] or cp["reject"]
            if not gen and reject:
                pass
            elif not gen:
                reject = "not_considered_by_generator"

            row.carrier_windows.append(
                {
                    "horizon": h,
                    "cycle": cyc,
                    "u10_dist_to_target": d_tgt,
                    "u10_in_pocket": in_pocket,
                    "u10_mark_dist": mark,
                    "pass_generated": gen,
                    "pass_safe": safe,
                    "pass_selected": cp["selected"],
                    "reject_reason": reject if not gen else "",
                    "p9_action": kick_p9_action(kick),
                    "p9_kickable": bool(prog and is_p9_kickable_prog(prog)),
                    "p9_wing": bool(prog and is_p9_wing_kickable_prog(prog)),
                }
            )

    return rows


def simulate_hold_policy(rows: list[AssignmentRow], policy: str) -> dict[str, int]:
    n = len(rows)
    if not n:
        return {"n": 0}
    survive = reach_by_carrier = pocket_p1 = pocket_p3 = expose = stale = 0
    for r in rows:
        if r.first_p9_carrier is None:
            continue
        p9c = r.first_p9_carrier
        if policy == "hold_8":
            end = r.anchor + 8
        elif policy == "hold_10":
            end = r.anchor + 10
        elif policy == "hold_12":
            end = r.anchor + 12
        elif policy == "hold_15":
            end = r.anchor + 15
        elif policy == "hold_until_p9_carrier_once":
            end = p9c
        elif policy == "hold_until_p9_carrier_plus_3":
            end = p9c + 3
        elif policy == "hybrid_extend_on_carrier":
            end = r.anchor + 8
            if r.first_p9_carrier is not None:
                end = max(end, r.first_p9_carrier + 3)
            if r.release_reason in ("possession_lost",) or (
                r.release_reason == "target_marked" and r.target_mark_dist >= 0 and r.target_mark_dist < MARK_HEAVY
            ):
                end = min(end, r.release_cycle or end)
        elif policy == "release_heavy_mark_only":
            end = r.release_cycle or r.expire_cycle or r.anchor + 8
            if r.target_mark_dist >= 0 and r.target_mark_dist < MARK_HEAVY:
                end = min(end, r.anchor)
        else:
            end = r.anchor + 8

        if end >= p9c:
            survive += 1
        reach_cyc = r.first_reach_cycle
        if reach_cyc is not None and reach_cyc <= p9c:
            reach_by_carrier += 1

        w1 = next((w for w in r.carrier_windows if w["horizon"] == 1), None)
        w3 = next((w for w in r.carrier_windows if w["horizon"] == 3), None)
        if end >= p9c + 1 and w1 and w1["u10_in_pocket"]:
            pocket_p1 += 1
        if end >= p9c + 3 and w3 and w3["u10_in_pocket"]:
            pocket_p3 += 1
        if end >= p9c and w1 and w1["pass_generated"]:
            expose += 1
        if end >= p9c + 5 and w3 and not w3["u10_in_pocket"] and r.reached:
            stale += 1

    return {
        "n": n,
        "survive_to_p9_carrier": survive,
        "reached_by_p9_carrier": reach_by_carrier,
        "in_pocket_at_p9_plus_1": pocket_p1,
        "in_pocket_at_p9_plus_3": pocket_p3,
        "expose_candidate_at_carrier": expose,
        "stale_risk": stale,
    }


def simulate_retrigger(rows: list[AssignmentRow], match_dirs: dict[str, str]) -> dict[str, Any]:
    eligible = [
        r
        for r in rows
        if (r.expire_before_p9_carrier or r.release_before_p9_carrier)
        and r.first_p9_wing_carrier is not None
    ]
    if not eligible:
        return {"n": 0}
    too_late = marked = reachable = reactive_like = 0
    shifts: list[float] = []
    for r in eligible:
        cyc = r.first_p9_wing_carrier
        assert cyc is not None
        delay = cyc - r.anchor
        p9 = r.p9_pos_create
        u10 = r.u10_pos_create
        if p9 and u10:
            new_target = pocket_u10(p9)
            shift = dist(u10, new_target)
            shifts.append(shift)
            if shift <= 15.0:
                reachable += 1
            if shift > 15.0 or delay > 10:
                too_late += 1
            if delay <= 3:
                reactive_like += 1
            if r.target_mark_dist >= 0 and r.target_mark_dist < MARK_OK:
                marked += 1
    return {
        "n": len(eligible),
        "reachable_within_15m": reachable,
        "too_late": too_late,
        "reactive_like_delay_le3": reactive_like,
        "target_marked_proxy": marked,
        "avg_shift_m": statistics.mean(shifts) if shifts else -1,
    }


def analyze_roots(roots: list[str]) -> dict[str, Any]:
    all_rows: list[AssignmentRow] = []
    by_batch: dict[str, list[AssignmentRow]] = {}
    for root in roots:
        if not os.path.isdir(root):
            continue
        batch = os.path.basename(root)
        batch_rows: list[AssignmentRow] = []
        for md in sorted(glob.glob(os.path.join(root, "match_*"))):
            batch_rows.extend(build_assignments(md, batch))
        by_batch[batch] = batch_rows
        all_rows.extend(batch_rows)

    delays_carrier = [r.delay_to_p9_carrier for r in all_rows if r.delay_to_p9_carrier is not None]
    delays_wing = [r.delay_to_p9_wing_carrier for r in all_rows if r.delay_to_p9_wing_carrier is not None]

    policies = {
        "hold_8": simulate_hold_policy(all_rows, "hold_8"),
        "hold_10": simulate_hold_policy(all_rows, "hold_10"),
        "hold_12": simulate_hold_policy(all_rows, "hold_12"),
        "hold_15": simulate_hold_policy(all_rows, "hold_15"),
        "hold_until_p9_carrier_plus_3": simulate_hold_policy(all_rows, "hold_until_p9_carrier_plus_3"),
        "hold_until_p9_carrier_once": simulate_hold_policy(all_rows, "hold_until_p9_carrier_once"),
        "hybrid_extend_on_carrier": simulate_hold_policy(all_rows, "hybrid_extend_on_carrier"),
    }

    gen_at_carrier = sum(
        1
        for r in all_rows
        for w in r.carrier_windows
        if w["horizon"] == 0 and w["pass_generated"]
    )
    safe_at_carrier = sum(
        1
        for r in all_rows
        for w in r.carrier_windows
        if w["horizon"] == 0 and w["pass_safe"]
    )
    sel_at_carrier = sum(
        1
        for r in all_rows
        for w in r.carrier_windows
        if w["horizon"] == 0 and w["pass_selected"]
    )

    return {
        "roots": roots,
        "rows": all_rows,
        "by_batch": by_batch,
        "created": len(all_rows),
        "reached": sum(1 for r in all_rows if r.reached),
        "p9_carrier_after": sum(1 for r in all_rows if r.first_p9_carrier is not None),
        "p9_wing_carrier_after": sum(1 for r in all_rows if r.first_p9_wing_carrier is not None),
        "expire_before_carrier": sum(1 for r in all_rows if r.expire_before_p9_carrier),
        "release_before_carrier": sum(1 for r in all_rows if r.release_before_p9_carrier),
        "reached_while_carrier": sum(1 for r in all_rows if r.reached_while_p9_carrier),
        "reached_before_carrier": sum(1 for r in all_rows if r.reached_before_p9_carrier),
        "delays_carrier": delays_carrier,
        "delays_wing": delays_wing,
        "release_reasons": Counter(r.release_reason for r in all_rows if r.release_reason),
        "policies": policies,
        "retrigger": simulate_retrigger(all_rows, {}),
        "gen_at_carrier": gen_at_carrier,
        "safe_at_carrier": safe_at_carrier,
        "sel_at_carrier": sel_at_carrier,
        "horizon_gen": Counter(
            (w["horizon"], w["pass_generated"])
            for r in all_rows
            for w in r.carrier_windows
        ),
    }


def diagnose(rep: dict) -> tuple[str, list[str], list[str]]:
    lines: list[str] = []
    rec: list[str] = []
    n = rep["created"]
    if n == 0:
        return "no_assignments", ["Sem assignments nos lotes."], ["Verificar logs presupport."]

    exp = rep["expire_before_carrier"]
    rel = rep["release_before_carrier"]
    before_window = exp + rel
    lines.append(
        f"{before_window}/{n} assignments terminam antes de p9 carrier "
        f"(expire={exp}, release={rel})."
    )
    lines.append(
        f"Release p9_left_wing: {rep['release_reasons'].get('p9_left_wing', 0)} — "
        "p9 ainda não está na wing quando assignment está ativo."
    )

    pol = rep["policies"]
    best = max(
        pol.items(),
        key=lambda x: (
            x[1].get("in_pocket_at_p9_plus_3", 0),
            x[1].get("survive_to_p9_carrier", 0),
            x[1].get("expose_candidate_at_carrier", 0),
        ),
    )
    hy = pol.get("hybrid_extend_on_carrier", {})
    lines.append(
        f"Melhor hold offline: {best[0]} — survive={best[1].get('survive_to_p9_carrier',0)}/{n}, "
        f"pocket@p9+3={best[1].get('in_pocket_at_p9_plus_3',0)}."
    )
    lines.append(
        f"Hybrid extend-on-carrier: survive={hy.get('survive_to_p9_carrier',0)}/{n}, "
        f"pocket+3={hy.get('in_pocket_at_p9_plus_3',0)}."
    )

    if before_window > n * 0.5 and hy.get("survive_to_p9_carrier", 0) > pol["hold_8"].get("survive_to_p9_carrier", 0):
        root = "trigger_ok_needs_handoff_extension"
    elif rep["gen_at_carrier"] == 0 and rep["reached"] > 0:
        root = "handoff_needed_but_generator_blocks"
    elif before_window > n * 0.5:
        root = "hold_release_too_aggressive"
    else:
        root = "hold_8_too_short"

    if rep["gen_at_carrier"] == 0:
        lines.append("Mesmo na janela p9 carrier, p9->u10 generated=0 — gerador bloqueia após handoff.")

    if root == "hold_release_too_aggressive" or root == "trigger_ok_needs_handoff_extension":
        rec.append("Sanity handoff-extension u10-only (diagnóstico): hybrid extend +3 on p9 carrier.")
        rec.append("Relaxar release p9_left_wing até p9 ser carrier; manter release possession_lost/target_marked.")
    elif root == "handoff_needed_but_generator_blocks":
        rec.append("Handoff extension pode alinhar pocket; auditar pass generator em etapa separada.")
        rec.append("Não A/B v2 até sanity handoff-extension confirmar janela + pocket.")
    else:
        rec.append("Aumentar hold para 12–15 em sanity diagnóstico only.")

    rt = rep["retrigger"]
    if rt.get("n", 0) > 0:
        lines.append(
            f"Re-trigger offline: {rt.get('reachable_within_15m',0)}/{rt['n']} reachable "
            f"(shift med ~{rt.get('avg_shift_m',-1):.1f}m); reactive_like={rt.get('reactive_like_delay_le3',0)}."
        )
        if rt.get("reactive_like_delay_le3", 0) >= rt.get("n", 1) * 0.5:
            rec.append("Re-trigger no p9 carrier ≈ v1 reactive — preferir extension do assignment original.")

    rec.append("Manter flags false; sem A/B.")
    return root, lines, rec


def print_report(rep: dict) -> None:
    print("=== P9PreSupportHandoffTimingAudit ===\n")

    print("A. Lotes analisados")
    for root in rep["roots"]:
        n = len(rep["by_batch"].get(os.path.basename(root), []))
        print(f"  {root} ({n} assignments)")

    n = rep["created"]
    print("\nB. Assignments criados")
    print(f"  total: {n}")

    print("\nC. Reached")
    print(f"  {rep['reached']}/{n} ({pct(rep['reached'], n)})")

    print("\nD. p9 carrier/kickable após trigger")
    print(f"  any carrier: {rep['p9_carrier_after']}/{n}")
    print(f"  wing 35-60: {rep['p9_wing_carrier_after']}/{n}")

    dc = rep["delays_carrier"]
    dw = rep["delays_wing"]
    print("\nE. Delay trigger → p9 carrier")
    if dc:
        print(f"  carrier: med={statistics.median(dc):.0f} mean={statistics.mean(dc):.1f} min={min(dc)} max={max(dc)}")
    if dw:
        print(f"  wing carrier: med={statistics.median(dw):.0f} mean={statistics.mean(dw):.1f} min={min(dw)} max={max(dw)}")

    print("\nF. Expiraram antes da janela de passe")
    print(f"  {rep['expire_before_carrier']}/{n} ({pct(rep['expire_before_carrier'], n)})")

    print("\nG. Releases antes da janela de passe")
    print(f"  {rep['release_before_carrier']}/{n} ({pct(rep['release_before_carrier'], n)})")
    print(f"  reasons: {dict(rep['release_reasons'])}")

    print("\nH. Reached enquanto p9 carrier")
    print(f"  while carrier: {rep['reached_while_carrier']}/{n}")
    print(f"  before carrier: {rep['reached_before_carrier']}/{n}")

    print("\nI. Candidate window (p9 wing/carrier anchor +h)")
    for h in CARRIER_HORIZONS:
        sub = [w for r in rep["rows"] for w in r.carrier_windows if w["horizon"] == h]
        if not sub:
            continue
        gen = sum(1 for w in sub if w["pass_generated"])
        safe = sum(1 for w in sub if w["pass_safe"])
        sel = sum(1 for w in sub if w["pass_selected"])
        pocket = sum(1 for w in sub if w["u10_in_pocket"])
        print(f"  +{h}: n={len(sub)} pocket={pocket} gen={gen} safe={safe} sel={sel}")
    print(f"  @+0 totals: gen={rep['gen_at_carrier']} safe={rep['safe_at_carrier']} sel={rep['sel_at_carrier']}")

    print("\nJ. Required hold (offline policy estimate)")
    for name, stats in rep["policies"].items():
        nn = stats.get("n", n)
        print(
            f"  {name}: survive={stats.get('survive_to_p9_carrier',0)}/{nn} "
            f"reach_by_carrier={stats.get('reached_by_p9_carrier',0)} "
            f"pocket+1={stats.get('in_pocket_at_p9_plus_1',0)} "
            f"pocket+3={stats.get('in_pocket_at_p9_plus_3',0)} "
            f"expose={stats.get('expose_candidate_at_carrier',0)} "
            f"stale_risk={stats.get('stale_risk',0)}"
        )

    rt = rep["retrigger"]
    print("\nK. Re-trigger on p9 carrier (offline)")
    print(
        f"  eligible={rt.get('n',0)} reachable={rt.get('reachable_within_15m',0)} "
        f"too_late={rt.get('too_late',0)} marked_proxy={rt.get('target_marked_proxy',0)} "
        f"avg_shift={rt.get('avg_shift_m',-1):.1f}m"
    )

    print("\nL. Compare policies (high level)")
    p8 = rep["policies"]["hold_8"]
    p12 = rep["policies"]["hold_12"]
    ph = rep["policies"]["hold_until_p9_carrier_plus_3"]
    phy = rep["policies"].get("hybrid_extend_on_carrier", {})
    print(
        f"  hold_8 pocket+3={p8.get('in_pocket_at_p9_plus_3',0)} survive={p8.get('survive_to_p9_carrier',0)} | "
        f"hold_12={p12.get('in_pocket_at_p9_plus_3',0)} survive={p12.get('survive_to_p9_carrier',0)} | "
        f"carrier+3={ph.get('in_pocket_at_p9_plus_3',0)} survive={ph.get('survive_to_p9_carrier',0)} | "
        f"hybrid={phy.get('in_pocket_at_p9_plus_3',0)} survive={phy.get('survive_to_p9_carrier',0)}"
    )

    root, diag, rec = diagnose(rep)
    print("\nM. Diagnóstico")
    print(f"  root_cause: {root}")
    for line in diag:
        print(f"  - {line}")

    print("\nN. Próximo passo recomendado")
    for line in rec:
        print(f"  - {line}")

    print("\n--- Assignment detail (sample) ---")
    for r in rep["rows"][:12]:
        print(
            f"  {r.match} a={r.anchor} trig+{r.delay_to_p9_carrier if r.delay_to_p9_carrier is not None else '?'} "
            f"wing+{r.delay_to_p9_wing_carrier if r.delay_to_p9_wing_carrier is not None else '?'} "
            f"reach={r.reached} cyc={r.cycles_to_reach} rel={r.release_reason or '-'} "
            f"exp={r.expire_cycle} before_carrier={r.expire_before_p9_carrier or r.release_before_p9_carrier}"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="P9 pre-support handoff timing audit")
    ap.add_argument("--root", action="append", dest="roots", default=list(DEFAULT_ROOTS))
    args = ap.parse_args()
    rep = analyze_roots(args.roots)
    print_report(rep)


if __name__ == "__main__":
    main()
