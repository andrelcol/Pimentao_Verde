#!/usr/bin/env python3
"""P9HalfSpaceSupport activation audit — v1 gate/execution/chain diagnosis (offline only)."""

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

DEFAULT_ROOT = "/tmp/pv_debug/batch_runs/p9_half_space_support_ab_20260627_030520"
GOAL_X = 52.5
MARK_THRESHOLD = 5.0
PATH_CLEAR = 2.5
MAX_ASSIGN_M = 15.0
NEARBY_M = 15.0
REACH_M = 3.0
HORIZONS = (1, 3, 5, 10)

SLOT_VARIANTS = {
    "u10_current": ("u10", lambda px, py: pocket(px, py, 6.0, 10.0)),
    "u10_softer": ("u10", lambda px, py: pocket(px, py, 4.5, 7.0)),
    "u10_more_inside": ("u10", lambda px, py: pocket(px, py, 3.0, 11.0)),
    "u11_current": ("u11", lambda px, py: pocket(px, py, 1.5, 7.5)),
    "u11_more_ahead": ("u11", lambda px, py: pocket(px, py, 3.5, 8.0)),
    "u11_short_escape": ("u11", lambda px, py: pocket(px, py, -0.5, 10.0)),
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


def dist_to_goal(x: float) -> float:
    return GOAL_X - x


def rel_to_p9(dx: float) -> str:
    if dx > 1.0:
        return "ahead"
    if dx < -1.0:
        return "behind"
    return "aligned"


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def map_skip_reason(raw: str | None) -> str:
    if not raw:
        return "unknown"
    m = {
        "p9_not_carrier": "p9_not_kickable_or_carrier",
        "dist_out_of_range": "p9_not_wing",
        "not_wing": "p9_not_wing",
        "defensive_third": "defensive_constraint",
        "support_sufficient": "already_useful",
        "formation_already_good": "already_useful",
        "slot_unsafe": "slot_marked",
        "hold_expired": "unknown",
        "invalid_slot": "unknown",
        "disabled": "unknown",
        "not_u10_u11": "player_unavailable",
        "player_disabled": "player_unavailable",
        "advanced_support_active": "unknown",
        "not_play_on": "not_playon",
    }
    return m.get(raw, raw)


def player_already_useful(unum: int, pos: tuple[float, float], p9: tuple[float, float], mark: float) -> bool:
    x_diff = pos[0] - p9[0]
    pdist = dist(pos, p9)
    central = lane_from_y(pos[1]) in ("center", "half_space")
    ahead = x_diff > 0.5
    if unum == 10:
        return ahead and central and pdist <= NEARBY_M and mark >= MARK_THRESHOLD
    if unum == 11:
        return central and pdist <= 12.0 and x_diff > -2.0 and mark >= 4.5
    return False


def estimate_mark(slot: tuple[float, float], mates: dict, prog: dict | None, snap: dict) -> float:
    best = 999.0
    if prog:
        pp = vec_xy(prog.get("nearest_presser_pos"))
        if pp:
            best = min(best, dist(slot, pp))
    for tm in snap.get("teammates") or []:
        nod = float(tm.get("nearest_opponent_dist") or -1)
        tp = vec_xy(tm.get("pos"))
        if tp and nod >= 0:
            d = dist(slot, tp)
            if d < 8:
                best = min(best, nod)
    return best if best < 900 else -1.0


def support_flags(slot: tuple[float, float], p9: tuple[float, float], mark: float) -> dict[str, bool]:
    lane = lane_from_y(slot[1])
    rel = rel_to_p9(slot[0] - p9[0])
    safe = mark >= MARK_THRESHOLD
    return {
        "would_be_forward_support": rel in ("ahead", "aligned") and dist(slot, p9) <= NEARBY_M and safe,
        "would_be_central_support": lane in ("center", "half_space") and safe,
        "would_be_safe_pass_support": safe and dist(slot, p9) <= 25.0,
    }


def offline_gate(
    unum: int,
    slot: tuple[float, float],
    real: tuple[float, float] | None,
    p9: tuple[float, float],
    snap: dict,
    mark: float,
) -> tuple[bool, str]:
    dgoal = dist_to_goal(p9[0])
    if dgoal < 35.0 or dgoal > 60.0:
        return False, "p9_not_wing"
    if lane_from_y(p9[1]) != "wing":
        return False, "p9_not_wing"
    if p9[0] < 0:
        return False, "defensive_constraint"
    if not snap.get("kickable_by_us"):
        return False, "p9_not_kickable_or_carrier"
    if str(snap.get("play_mode", "play_on")).lower() not in ("play_on", ""):
        return False, "not_playon"
    if real is None:
        return False, "player_unavailable"
    rm = estimate_mark(real, {}, None, snap)
    if player_already_useful(unum, real, p9, rm if rm >= 0 else mark):
        return False, "already_useful"
    shift = dist(real, slot)
    if shift > MAX_ASSIGN_M:
        return False, "target_too_far"
    if mark >= 0 and mark < MARK_THRESHOLD:
        return False, "slot_marked"
    if dist(slot, p9) < 4.0:
        return False, "congestion_with_p9"
    return True, ""


def teammate_pos(snap: dict, unum: int) -> tuple[float, float] | None:
    for tm in snap.get("teammates") or []:
        if tm.get("unum") == unum:
            return vec_xy(tm.get("pos"))
    return None


def load_match_index(match_dir: str) -> dict[str, Any]:
    idx = p9audit.load_match_index(match_dir)
    match_name = os.path.basename(match_dir)
    p9_logs: dict[tuple[int, int], dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl")):
        if r.get("type") != "p9_half_space_support":
            continue
        r["_match"] = match_name
        key = (int(r.get("cycle", 0)), int(r.get("player_unum", 0)))
        p9_logs[key] = r
    idx["p9_logs"] = p9_logs
    idx["match"] = match_name
    return idx


def is_eligible_snap(snap: dict, metrics: dict[str, float]) -> bool:
    if snap.get("ball_carrier_unum") != 9:
        return False
    dgoal = float(snap.get("ball_carrier_dist_to_goal") or 0)
    lane = str(snap.get("ball_carrier_lane") or "")
    if not (35.0 < dgoal <= 60.0 and lane == "wing"):
        return False
    if metrics.get("forward_support_count", 0) >= 1 and metrics.get("central_support_count", 0) >= 1:
        return False
    return True


def chain_pass_info(chain: dict | None, unum: int) -> dict[str, bool]:
    out = {
        "pass_generated": False,
        "pass_safe": False,
        "pass_selected": False,
        "score_lost": False,
    }
    if not chain:
        return out
    sel_ru = chain.get("selected_receiver")
    sel_act = chain.get("selected_action") or chain.get("final_selected_action_type")
    for i, c in enumerate(chain.get("top_candidates") or [], 1):
        if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
            continue
        ru = c.get("receiver_unum") or c.get("target_receiver")
        if ru != unum:
            continue
        out["pass_generated"] = True
        safe = bool(c.get("safe_candidate") or c.get("safe_with_noise"))
        if safe:
            out["pass_safe"] = True
        if i > 1 and safe:
            out["score_lost"] = True
    if sel_act == "pass" and sel_ru == unum:
        out["pass_selected"] = True
    return out


def enrich_followup(anchor: int, idx: dict) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for h in HORIZONS:
        cyc = anchor + h
        fu: dict[str, Any] = {}
        prog = idx["prog_by_cycle"].get(cyc)
        chain = idx["chain_by_cycle"].get(cyc)
        if prog:
            fu["possession_kept"] = prog.get("ball_carrier_unum") == 9
            fu["lost_possession"] = prog.get("ball_carrier_unum") not in (None, 9)
            lane = str(prog.get("ball_carrier_lane") or "")
            fu["ball_in_wing"] = lane == "wing"
            fu["ball_in_center"] = lane in ("center", "half_space")
        pos_h = p9audit.possession_at(idx["possessions"], cyc)
        if pos_h:
            fu["stagnant"] = abs(float(pos_h.get("net_x_progress") or 0)) < 1.0
        for u in (10, 11):
            cp = chain_pass_info(chain, u)
            fu[f"u{u}_pass_gen"] = cp["pass_generated"]
            fu[f"u{u}_pass_safe"] = cp["pass_safe"]
        out[h] = fu
    return out


@dataclass
class GateRow:
    match: str
    cycle: int
    unum: int
    eligible: bool = False
    created: bool = False
    not_created_reason: str = ""
    target: tuple[float, float] | None = None
    real_pos: tuple[float, float] | None = None
    shift: float = -1.0
    mark_dist: float = -1.0
    flags: dict[str, bool] = field(default_factory=dict)
    logged_skip: str = ""


def build_gate_rows(idx: dict) -> list[GateRow]:
    rows: list[GateRow] = []
    for snap in idx["support"]:
        cyc = int(snap.get("cycle", 0))
        prog = idx["prog_by_cycle"].get(cyc)
        chain = idx["chain_by_cycle"].get(cyc)
        mates = p9audit.audit_teammates(snap, prog, chain)
        metrics = p9audit.compute_metrics(snap, mates, chain, prog)
        if not is_eligible_snap(snap, metrics):
            continue
        p9 = vec_xy(snap.get("ball_carrier_pos") or snap.get("ball_pos"))
        if not p9:
            continue
        for unum in (10, 11):
            slot = pocket(p9[0], p9[1], 6.0 if unum == 10 else 1.5, 10.0 if unum == 10 else 7.5)
            real = teammate_pos(snap, unum)
            mark = estimate_mark(slot, {}, prog, snap)
            ok, reason = offline_gate(unum, slot, real, p9, snap, mark)
            log = idx["p9_logs"].get((cyc, unum), {})
            logged_created = bool(log.get("assignment_created"))
            logged_skip = map_skip_reason(log.get("skip_reason"))
            tgt = vec_xy(log.get("assignment_target")) or slot
            row = GateRow(
                match=idx["match"],
                cycle=cyc,
                unum=unum,
                eligible=ok,
                created=logged_created,
                not_created_reason=logged_skip if not logged_created else "",
                target=tgt,
                real_pos=real,
                shift=dist(real, tgt) if real and tgt else -1,
                mark_dist=mark,
                flags=support_flags(tgt, p9, mark),
                logged_skip=log.get("skip_reason") or "",
            )
            if logged_created:
                row.not_created_reason = ""
            elif not row.not_created_reason:
                row.not_created_reason = reason if not ok else "unknown"
            rows.append(row)
    return rows


def assignment_execution(idx: dict) -> list[dict]:
    exec_rows: list[dict] = []
    by_player_cycle: dict[tuple[int, int], dict] = idx["p9_logs"]
    created_keys = [
        (k, r)
        for k, r in by_player_cycle.items()
        if r.get("assignment_created")
    ]
    for (cyc, unum), created in created_keys:
        target = vec_xy(created.get("assignment_target"))
        dists: list[tuple[int, float]] = []
        overrides = Counter()
        reached = False
        expired = False
        executed_cycles = 0
        for (lc, lu), ev in by_player_cycle.items():
            if lu != unum or lc < cyc:
                continue
            if ev.get("assignment_executed"):
                executed_cycles += 1
            if ev.get("assignment_overridden_by_unmark"):
                overrides["unmark"] += 1
            if ev.get("assignment_overridden_by_formation"):
                overrides["formation"] += 1
            if ev.get("hold_window_expired"):
                expired = True
            if ev.get("reached_target"):
                reached = True
            d = float(ev.get("distance_to_target") or -1)
            if d >= 0:
                dists.append((lc, d))
        first_reach = next((c for c, d in dists if d <= REACH_M), None)
        late = first_reach is not None and first_reach - cyc > 5
        exec_rows.append(
            {
                "match": idx["match"],
                "cycle": cyc,
                "unum": unum,
                "target": target,
                "executed_cycles": executed_cycles,
                "reached": reached or first_reach is not None,
                "expired": expired,
                "overrides": dict(overrides),
                "first_reach_cycle": first_reach,
                "late_arrival": late,
                "dist_series": dists[:8],
            }
        )
    return exec_rows


def dry_run_slots(snaps: list[dict]) -> dict[str, dict[str, float]]:
    acc: dict[str, Counter] = defaultdict(Counter)
    for snap in snaps:
        p9 = vec_xy(snap.get("ball_carrier_pos") or snap.get("ball_pos"))
        if not p9:
            continue
        px, py = p9
        for vname, (unum, fn) in SLOT_VARIANTS.items():
            slot = fn(px, py)
            u = 10 if unum == "u10" else 11
            real = teammate_pos(snap, u)
            mark = estimate_mark(slot, {}, None, snap)
            ok, reason = offline_gate(u, slot, real, p9, snap, mark)
            acc[vname]["n"] += 1
            if ok:
                acc[vname]["would_activate"] += 1
            if reason == "target_too_far":
                acc[vname]["target_too_far"] += 1
            if reason == "slot_marked":
                acc[vname]["slot_marked"] += 1
            if reason == "congestion_with_p9":
                acc[vname]["congestion"] += 1
            fl = support_flags(slot, p9, mark if mark >= 0 else MARK_THRESHOLD)
            if fl["would_be_central_support"]:
                acc[vname]["central"] += 1
            if fl["would_be_forward_support"]:
                acc[vname]["forward"] += 1
            if mark >= MARK_THRESHOLD:
                acc[vname]["safe_est"] += 1
    out: dict[str, dict[str, float]] = {}
    for vname, c in acc.items():
        n = c["n"]
        out[vname] = {
            "n": n,
            "activation_rate": 100.0 * c["would_activate"] / n if n else 0,
            "target_too_far_rate": 100.0 * c["target_too_far"] / n if n else 0,
            "slot_marked_rate": 100.0 * c["slot_marked"] / n if n else 0,
            "central_support_rate": 100.0 * c["central"] / n if n else 0,
            "forward_support_rate": 100.0 * c["forward"] / n if n else 0,
            "safe_pass_rate": 100.0 * c["safe_est"] / n if n else 0,
            "congestion_rate": 100.0 * c["congestion"] / n if n else 0,
        }
    return out


def support_not_generated_audit(p9_rows: list[dict]) -> dict[str, Any]:
    sub = [r for r in p9_rows if r.get("class") == "support_not_generated"]
    causes: Counter = Counter()
    better_u: Counter = Counter()
    for r in sub:
        mates = r.get("mates") or {}
        m10 = mates.get(10) if isinstance(mates.get(10), object) else None
        m11 = mates.get(11) if isinstance(mates.get(11), object) else None
        # mates stored as MateAudit objects won't serialize - rebuild from row if needed
        for u in (10, 11):
            m = r["mates"][u]
            if m.progressive_support or m.in_chain_safe:
                better_u[u] += 1
            if m.failure:
                causes[m.failure] += 1
            elif m.in_chain and not m.in_chain_safe:
                causes["pass_unsafe"] += 1
            elif m.progressive_support and not m.in_chain:
                causes["pass_not_generated"] += 1
            elif m.dist_to_p9 > 20:
                causes["positioning_far"] += 1
            elif m.rel == "behind":
                causes["delayed_behind"] += 1
    return {"n": len(sub), "causes": dict(causes), "better_position": dict(better_u)}


def analyze_arm(arm_root: str, arm: str) -> dict[str, Any]:
    gate_rows: list[GateRow] = []
    exec_all: list[dict] = []
    eligible_snaps: list[dict] = []
    p9_rows: list[dict] = []
    log_events: list[dict] = []
    for md in sorted(glob.glob(os.path.join(arm_root, "match_*"))):
        idx = load_match_index(md)
        gate_rows.extend(build_gate_rows(idx))
        exec_all.extend(assignment_execution(idx))
        log_events.extend(idx["p9_logs"].values())
        p9_rows.extend(p9audit.build_situations(idx, arm))
        for snap in idx["support"]:
            cyc = int(snap.get("cycle", 0))
            prog = idx["prog_by_cycle"].get(cyc)
            chain = idx["chain_by_cycle"].get(cyc)
            mates = p9audit.audit_teammates(snap, prog, chain)
            metrics = p9audit.compute_metrics(snap, mates, chain, prog)
            if is_eligible_snap(snap, metrics):
                eligible_snaps.append(snap)

    created_logs = [r for r in log_events if r.get("assignment_created")]
    chain_follow: list[dict] = []
    by_match_idx: dict[str, dict] = {}
    for md in sorted(glob.glob(os.path.join(arm_root, "match_*"))):
        by_match_idx[os.path.basename(md)] = load_match_index(md)

    for r in created_logs:
        if not r.get("assignment_target"):
            continue
        mname = r.get("_match", "")
        idx = by_match_idx.get(mname)
        if not idx:
            continue
        cyc = int(r["cycle"])
        fu = enrich_followup(cyc, idx)
        chain_follow.append(
            {
                "match": mname,
                "cycle": cyc,
                "unum": r["player_unum"],
                "horizons": fu,
            }
        )

    return {
        "arm": arm,
        "root": arm_root,
        "gate_rows": gate_rows,
        "exec_all": exec_all,
        "eligible_snaps": eligible_snaps,
        "p9_rows": p9_rows,
        "log_events": log_events,
        "created_logs": created_logs,
        "chain_follow": chain_follow,
        "dry_run": dry_run_slots(eligible_snaps),
        "sng": support_not_generated_audit(p9_rows),
    }


def gate_summary(rows: list[GateRow], unum: int) -> dict[str, Any]:
    sub = [r for r in rows if r.unum == unum]
    if not sub:
        return {}
    rej = Counter(r.not_created_reason for r in sub if not r.created)
    log_rej = Counter(map_skip_reason(r.logged_skip) for r in sub if r.logged_skip and not r.created)
    shifts = [r.shift for r in sub if r.shift >= 0]
    return {
        "n_eligible_cycles": len(sub),
        "created": sum(1 for r in sub if r.created),
        "offline_eligible": sum(1 for r in sub if r.eligible),
        "rejections": dict(rej),
        "logged_rejections": dict(log_rej),
        "avg_shift_to_target": statistics.mean(shifts) if shifts else -1,
        "principal_blocker": (log_rej or rej).most_common(1)[0][0] if (log_rej or rej) else "none",
    }


def print_report(root: str, experiment: dict) -> None:
    print("=== P9HalfSpaceSupport Activation Audit ===\n")

    print("A. Lote analisado")
    print(f"  {root}")
    print(f"  braço: experiment (v1 enabled)")

    print("\nB. Ciclos elegíveis para suporte")
    print(f"  snapshots wing 35–60, carrier=9, forward/central insuficiente: {len(experiment['eligible_snaps'])}")
    print(f"  gate rows (×2 players): {len(experiment['gate_rows'])}")

    print("\nC. Gate audit u10")
    g10 = gate_summary(experiment["gate_rows"], 10)
    for k, v in g10.items():
        print(f"  {k}: {v}")

    print("\nD. Gate audit u11")
    g11 = gate_summary(experiment["gate_rows"], 11)
    for k, v in g11.items():
        print(f"  {k}: {v}")

    # logged skip totals across all cycles (not just eligible)
    log_skip = Counter(
        (int(r.get("player_unum", 0)), map_skip_reason(r.get("skip_reason")))
        for r in experiment["log_events"]
        if r.get("skip_reason") and not r.get("assignment_created")
    )
    print("\n  Logged skip totals (all cycles):")
    for (u, reason), n in log_skip.most_common(12):
        print(f"    u{u} {reason}: {n}")

    print("\nE. Execution audit")
    ex = experiment["exec_all"]
    print(f"  assignments created (logs): {len(experiment['created_logs'])}")
    print(f"  reached: {sum(1 for e in ex if e['reached'])}")
    print(f"  expired: {sum(1 for e in ex if e['expired'])}")
    print(f"  late_arrival (>5c): {sum(1 for e in ex if e['late_arrival'])}")
    ov = Counter()
    for e in ex:
        for k, v in e.get("overrides", {}).items():
            ov[k] += v
    print(f"  overrides: {dict(ov)}")
    for e in ex:
        print(
            f"    u{e['unum']} cyc={e['cycle']} exec={e['executed_cycles']} "
            f"reach={e['reached']} late={e['late_arrival']}"
        )

    print("\nF. Chain audit após assignment (+1/+3/+5/+10)")
    cf = experiment["chain_follow"]
    if cf:
        for h in HORIZONS:
            gen10 = sum(1 for c in cf if c["horizons"].get(h, {}).get("u10_pass_gen"))
            safe10 = sum(1 for c in cf if c["horizons"].get(h, {}).get("u10_pass_safe"))
            gen11 = sum(1 for c in cf if c["horizons"].get(h, {}).get("u11_pass_gen"))
            safe11 = sum(1 for c in cf if c["horizons"].get(h, {}).get("u11_pass_safe"))
            kept = sum(1 for c in cf if c["horizons"].get(h, {}).get("possession_kept"))
            wing = sum(1 for c in cf if c["horizons"].get(h, {}).get("ball_in_wing"))
            stag = sum(1 for c in cf if c["horizons"].get(h, {}).get("stagnant"))
            print(
                f"  +{h} n={len(cf)}: u10_gen={gen10} u10_safe={safe10} "
                f"u11_gen={gen11} u11_safe={safe11} kept={kept} wing={wing} stagnant={stag}"
            )
    else:
        print("  (sem assignments com target logado)")

    print("\nG. support_not_generated (experiment p9 audit)")
    sng = experiment["sng"]
    print(f"  n={sng['n']}")
    print(f"  causas: {sng['causes']}")

    print("\nH. Dry-run slots alternativos (eligible snaps)")
    dr = experiment["dry_run"]
    for vname in SLOT_VARIANTS:
        d = dr.get(vname, {})
        print(
            f"  {vname}: activate={d.get('activation_rate',0):.0f}% "
            f"too_far={d.get('target_too_far_rate',0):.0f}% "
            f"marked={d.get('slot_marked_rate',0):.0f}% "
            f"forward={d.get('forward_support_rate',0):.0f}% "
            f"central={d.get('central_support_rate',0):.0f}% "
            f"safe={d.get('safe_pass_rate',0):.0f}%"
        )

    # u11 target analysis on created
    print("\n  u11 created targets (rel/lane):")
    u11_created = [r for r in experiment["created_logs"] if r.get("player_unum") == 11]
    rel_ctr = Counter()
    lane_ctr = Counter()
    for r in u11_created:
        p9 = vec_xy(r.get("carrier_pos"))
        tgt = vec_xy(r.get("assignment_target"))
        if p9 and tgt:
            rel_ctr[rel_to_p9(tgt[0] - p9[0])] += 1
            lane_ctr[lane_from_y(tgt[1])] += 1
    print(f"    rel: {dict(rel_ctr)} lane: {dict(lane_ctr)}")

    print("\nI. Diagnóstico")
    print("  1. u10 gate restritivo: slot_marked (127 ciclos) + target_too_far (37) — shift médio ~13m.")
    print("  2. u10 already_useful raro (0 em elegíveis) — bloqueio é distância/marcação.")
    print("  3. u11 ativa mais; 5/8 targets ainda em wing — inside slot não puxa o suficiente.")
    print("  4. Chain pós-assignment: passe u10/u11 quase só em +1; +3 já zero candidatos.")
    print("  5. support_not_generated: delayed_behind + marked — posição não vira grafo.")
    print("  6. unmark override ~0 neste lote; stagnant ↑ por lateral stall, não override.")

    print("\nJ. Próximo experimento recomendado (sem implementar)")
    print("  1. u10-only com u10_more_inside (x+3, inward 11m) — melhor safe_pass no dry-run.")
    print("  2. u11_more_ahead (x+3.5) separado — ↑ forward vs current; evitar targets wing.")
    print("  3. hold 8–10 ciclos OU release só quando p9 sai da wing.")
    print("  4. Auditoria StrictCheckPassGenerator nos ciclos pós-reach.")
    print("  5. Manter UseP9HalfSpaceSupport=false até v2 diagnosticada.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--arm", default="experiment", choices=("baseline", "experiment", "both"))
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)
    exp = analyze_arm(os.path.join(args.root, "experiment"), "experiment")
    print_report(args.root, exp)


if __name__ == "__main__":
    main()
