#!/usr/bin/env python3
"""StrictCheckPassGeneratorAudit — why u10/u11 passes fail to appear/sustain in chain graph."""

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
import analyze_p9_half_space_support_activation_audit as actaudit  # noqa: E402

DEFAULT_ROOT = "/tmp/pv_debug/batch_runs/p9_half_space_support_ab_20260627_030520"
GOAL_X = 52.5
MARK_THRESHOLD = 5.0
REACH_M = 3.0
TIMING_HORIZONS = (0, 1, 2, 3, 5)

V2_SLOTS = {
    "u10_more_inside": ("u10", lambda px, py: actaudit.pocket(px, py, 3.0, 11.0)),
    "u11_short_escape": ("u11", lambda px, py: actaudit.pocket(px, py, -0.5, 10.0)),
    "u11_more_ahead": ("u11", lambda px, py: actaudit.pocket(px, py, 3.5, 8.0)),
}

ALT_KIND_FOR_SLOT = {
    "u10_more_inside": (
        "half_space_ahead_of_9",
        "receiver_plus_4m_diag_forward_center",
        "receiver_plus_4m_center",
    ),
    "u11_short_escape": (
        "receiver_plus_4m_center",
        "receiver_plus_2m_center",
        "receiver_plus_4m_diag_forward_center",
    ),
    "u11_more_ahead": (
        "receiver_plus_4m_forward",
        "receiver_plus_2m_forward",
        "receiver_plus_4m_diag_forward_center",
    ),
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


def rel_to_p9(dx: float) -> str:
    if dx > 1.0:
        return "ahead"
    if dx < -1.0:
        return "behind"
    return "aligned"


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def map_reject_reason(raw: str | None) -> str:
    if not raw:
        return "unknown"
    m = {
        "angle_invalid": "bad_angle",
        "path_blocked": "pass_course_blocked",
        "opponent_intercepts_before_receiver": "opponent_can_intercept",
        "opponent_same_cycle": "opponent_can_intercept",
        "opponent_reaches_before_receiver": "opponent_can_intercept",
        "opponent_close_to_path": "opponent_can_intercept",
        "target_congested": "congestion",
        "ball_speed_too_low": "pass_speed_invalid",
        "ball_speed_too_high": "pass_speed_invalid",
        "offside": "offside",
        "invalid_field": "target_outside_pitch",
        "receiver_too_marked": "receiver_marked",
        "receiver_position_not_good_enough": "not_considered_by_generator",
        "no_better_target": "not_considered_by_generator",
        "generated_target_already_best": "duplicate_candidate",
        "better_target_exists_and_safe": "low_priority_pruned",
        "better_target_exists_but_unsafe": "strict_check_failed",
        "path_blocked": "pass_course_blocked",
    }
    return m.get(raw, raw if raw in (
        "receiver_too_far", "receiver_too_close", "target_out_of_range",
        "teammate_can_not_reach", "chain_depth_limit", "duplicate_candidate",
        "low_priority_pruned", "strict_check_failed", "not_considered_by_generator",
    ) else "unknown")


def strict_bucket(raw: str | None) -> str:
    cat = map_reject_reason(raw)
    if cat == "opponent_can_intercept":
        return "opponent_can_intercept"
    if cat in ("receiver_marked", "congestion"):
        return "receiver_marked"
    if cat == "bad_angle":
        return "bad_angle"
    if cat in ("congestion", "pass_course_blocked"):
        return "congestion"
    if cat == "receiver_too_far":
        return "receiver_too_far"
    return "other"


def is_useful_support(unum: int, pos: tuple[float, float], p9: tuple[float, float], mark: float) -> bool:
    lane = lane_from_y(pos[1])
    rel = rel_to_p9(pos[0] - p9[0])
    pd = dist(pos, p9)
    if mark >= 0 and mark < MARK_THRESHOLD:
        return False
    if unum == 10:
        return lane in ("center", "half_space") and rel in ("ahead", "aligned") and pd <= 20.0
    return lane in ("center", "half_space") and rel != "behind" and pd <= 15.0


def in_pocket(pos: tuple[float, float], slot: tuple[float, float], tol: float = REACH_M) -> bool:
    return dist(pos, slot) <= tol


def load_match_audit_index(match_dir: str) -> dict[str, Any]:
    idx = actaudit.load_match_index(match_dir)
    target_audit: dict[int, dict] = {}
    reject_audit: dict[int, dict] = {}
    lane_blocker: dict[int, dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl")):
        t = r.get("type")
        c = int(r.get("cycle", 0))
        if t == "wing_support_pass_target_audit":
            target_audit[c] = r
        elif t == "wing_support_pass_target_reject_audit":
            reject_audit[c] = r
        elif t == "wing_support_pass_lane_blocker_audit":
            lane_blocker[c] = r
    idx["target_audit"] = target_audit
    idx["reject_audit"] = reject_audit
    idx["lane_blocker"] = lane_blocker
    return idx


def recv_from_target_audit(row: dict, unum: int) -> dict | None:
    for recv in row.get("receivers", []):
        if recv.get("receiver_unum") == unum:
            return recv
    return None


def recv_from_reject_audit(row: dict, unum: int) -> dict | None:
    for recv in row.get("receivers", []):
        if recv.get("receiver_unum") == unum:
            return recv
    return None


def chain_pass_detail(chain: dict | None, unum: int) -> dict[str, Any]:
    out = {
        "pass_generated": False,
        "pass_safe": False,
        "pass_selected": False,
        "score_lost": False,
        "rank": -1,
        "score": None,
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
        out["rank"] = i
        out["score"] = c.get("score") or c.get("evaluation")
        safe = bool(c.get("safe_candidate") or c.get("safe_with_noise"))
        if safe:
            out["pass_safe"] = True
        if i > 1 and safe:
            out["score_lost"] = True
    if sel_act == "pass" and sel_ru == unum:
        out["pass_selected"] = True
    return out


def primary_no_pass_reason(recv: dict, reject_recv: dict | None) -> str:
    if recv.get("has_generated_pass"):
        gen = recv.get("best_generated_pass") or {}
        if gen.get("safe_with_noise_proxy") or gen.get("safe_with_noise"):
            return ""
        if gen.get("simple_pass_check_ok") is False:
            return map_reject_reason("path_blocked")
        return "strict_check_failed"
    cls = recv.get("classification", "")
    if cls == "receiver_too_marked":
        return "receiver_marked"
    if cls in ("no_better_target", "receiver_position_not_good_enough"):
        return "not_considered_by_generator"
    if reject_recv:
        alts = reject_recv.get("alternative_rejects") or []
        if alts:
            reasons = Counter(map_reject_reason(a.get("reject_reason")) for a in alts)
            return reasons.most_common(1)[0][0]
    alts = recv.get("alternative_targets") or []
    safe_alts = [a for a in alts if a.get("safe_with_noise_proxy")]
    if safe_alts:
        return "not_considered_by_generator"
    if alts:
        reasons = Counter()
        for a in alts:
            if not a.get("simple_pass_check_ok"):
                if float(a.get("nearest_opp_to_path") or 99) < 2.5:
                    reasons["pass_course_blocked"] += 1
                elif float(a.get("simple_pass_course_cone_deg") or 0) > float(
                    a.get("simple_eval_threshold_deg") or 0
                ):
                    reasons["bad_angle"] += 1
                else:
                    reasons["strict_check_failed"] += 1
            elif not a.get("safe_with_noise_proxy"):
                reasons["opponent_can_intercept"] += 1
        if reasons:
            return reasons.most_common(1)[0][0]
    return "not_considered_by_generator"


def pick_alt_for_slot(alts: list[dict], slot_name: str, slot_pos: tuple[float, float]) -> dict | None:
    preferred = ALT_KIND_FOR_SLOT.get(slot_name, ())
    by_kind = {a.get("kind"): a for a in alts if a.get("kind")}
    for k in preferred:
        if k in by_kind:
            return by_kind[k]
    best = None
    best_d = 1e9
    for a in alts:
        tp = vec_xy(a.get("target"))
        if not tp:
            continue
        d = dist(tp, slot_pos)
        if d < best_d:
            best_d = d
            best = a
    return best if best_d <= 6.0 else None


def eval_v2_slot(
    slot_name: str,
    slot_pos: tuple[float, float],
    recv: dict | None,
    reject_recv: dict | None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "slot": slot_name,
        "pass_would_generate": False,
        "strict_would_pass": False,
        "likely_rejection": "unknown",
        "rejection_bucket": "unknown",
    }
    if not recv:
        out["likely_rejection"] = "not_considered_by_generator"
        out["rejection_bucket"] = "not_considered_by_generator"
        return out

    alt = pick_alt_for_slot(recv.get("alternative_targets") or [], slot_name, slot_pos)
    if alt:
        out["proxy_alt_kind"] = alt.get("kind")
        out["pass_would_generate"] = bool(recv.get("has_generated_pass")) or bool(
            alt.get("simple_pass_check_ok")
        )
        out["strict_would_pass"] = bool(alt.get("safe_with_noise_proxy"))
        if not out["strict_would_pass"]:
            if not alt.get("simple_pass_check_ok"):
                rr = "path_blocked" if float(alt.get("nearest_opp_to_path") or 99) < 2.5 else "angle_invalid"
            else:
                rr = "opponent_intercepts_before_receiver"
            out["likely_rejection"] = map_reject_reason(rr)
            out["rejection_bucket"] = strict_bucket(rr)
        return out

    if reject_recv:
        for a in reject_recv.get("alternative_rejects") or []:
            if a.get("alt_kind") in ALT_KIND_FOR_SLOT.get(slot_name, ()):
                out["proxy_alt_kind"] = a.get("alt_kind")
                out["pass_would_generate"] = bool(a.get("found_in_generated_courses"))
                out["strict_would_pass"] = bool(a.get("safe_with_noise_proxy"))
                rr = a.get("reject_reason")
                out["likely_rejection"] = map_reject_reason(rr)
                out["rejection_bucket"] = strict_bucket(rr)
                return out
    out["likely_rejection"] = primary_no_pass_reason(recv, reject_recv)
    out["rejection_bucket"] = strict_bucket(out["likely_rejection"])
    return out


@dataclass
class ReceiverCycleRow:
    match: str
    cycle: int
    unum: int
    p9_pos: tuple[float, float]
    receiver_pos: tuple[float, float]
    receiver_lane: str
    mark_dist: float
    rel: str
    useful: bool
    has_generated_pass: bool
    pass_safe: bool
    pass_selected: bool
    classification: str
    primary_reject: str
    assignment_active: bool = False
    assignment_reached: bool = False
    in_pocket_v1: bool = False


def build_receiver_cycles(idx: dict) -> list[ReceiverCycleRow]:
    rows: list[ReceiverCycleRow] = []
    match = idx["match"]
    p9_logs = idx["p9_logs"]
    active_assign: dict[int, dict] = {}

    for cyc in sorted(idx["target_audit"].keys()):
        ta = idx["target_audit"][cyc]
        ra = idx["reject_audit"].get(cyc)
        chain = idx["chain_by_cycle"].get(cyc)
        snap = idx["prog_by_cycle"].get(cyc) or {}
        p9 = vec_xy(ta.get("carrier_pos"))
        if not p9:
            continue

        for (lc, lu), ev in p9_logs.items():
            if lc <= cyc and ev.get("assignment_created"):
                active_assign[lu] = ev
            if lc == cyc and ev.get("reached_target"):
                if lu in active_assign:
                    active_assign[lu] = {**active_assign[lu], "reached": True}

        for unum in (10, 11):
            recv = recv_from_target_audit(ta, unum)
            if not recv:
                continue
            rpos = vec_xy(recv.get("receiver_pos"))
            if not rpos:
                continue
            mark = float(recv.get("receiver_mark_dist") or -1)
            cp = chain_pass_detail(chain, unum)
            reject_recv = recv_from_reject_audit(ra, unum) if ra else None
            gen = recv.get("best_generated_pass") or {}
            slot_v1 = actaudit.pocket(p9[0], p9[1], 6.0 if unum == 10 else 1.5, 10.0 if unum == 10 else 7.5)
            aa = active_assign.get(unum, {})
            rows.append(
                ReceiverCycleRow(
                    match=match,
                    cycle=cyc,
                    unum=unum,
                    p9_pos=p9,
                    receiver_pos=rpos,
                    receiver_lane=str(recv.get("receiver_lane") or lane_from_y(rpos[1])),
                    mark_dist=mark,
                    rel=rel_to_p9(rpos[0] - p9[0]),
                    useful=is_useful_support(unum, rpos, p9, mark),
                    has_generated_pass=bool(recv.get("has_generated_pass")),
                    pass_safe=bool(
                        cp["pass_safe"]
                        or gen.get("safe_with_noise")
                        or gen.get("safe_with_noise_proxy")
                    ),
                    pass_selected=cp["pass_selected"],
                    classification=str(recv.get("classification") or ""),
                    primary_reject=primary_no_pass_reason(recv, reject_recv),
                    assignment_active=bool(aa.get("assignment_created")),
                    assignment_reached=bool(aa.get("reached")),
                    in_pocket_v1=in_pocket(rpos, slot_v1),
                )
            )
    return rows


def assignment_reached(idx: dict, start_cyc: int, unum: int, target: tuple[float, float] | None) -> bool:
    for (lc, lu), ev in idx["p9_logs"].items():
        if lu != unum or lc < start_cyc:
            continue
        if ev.get("reached_target"):
            return True
        d = float(ev.get("distance_to_target") or -1)
        if d >= 0 and d <= REACH_M:
            return True
    if target:
        for snap in idx["support"]:
            sc = int(snap.get("cycle", -1))
            if sc < start_cyc:
                continue
            real = actaudit.teammate_pos(snap, unum)
            if real and in_pocket(real, target):
                return True
    return False


def assignment_timing_audit(idx: dict) -> list[dict]:
    out: list[dict] = []
    for (cyc, unum), ev in idx["p9_logs"].items():
        if not ev.get("assignment_created"):
            continue
        target = vec_xy(ev.get("assignment_target"))
        reached = assignment_reached(idx, cyc, unum, target)
        series: dict[int, dict] = {}
        for h in TIMING_HORIZONS:
            hc = cyc + h
            ta = idx["target_audit"].get(hc)
            chain = idx["chain_by_cycle"].get(hc)
            snap = None
            for s in idx["support"]:
                if int(s.get("cycle", -1)) == hc:
                    snap = s
                    break
            real = actaudit.teammate_pos(snap, unum) if snap else None
            recv = recv_from_target_audit(ta, unum) if ta else None
            reject_row = idx["reject_audit"].get(hc)
            reject_recv = recv_from_reject_audit(reject_row, unum) if reject_row else None
            cp = chain_pass_detail(chain, unum)
            series[h] = {
                "in_pocket": in_pocket(real, target) if real and target else False,
                "pass_generated": cp["pass_generated"] or bool(recv and recv.get("has_generated_pass")),
                "pass_safe": cp["pass_safe"],
                "pass_selected": cp["pass_selected"],
                "p9_carrier": (snap or {}).get("ball_carrier_unum") == 9 if snap else None,
                "primary_reject": primary_no_pass_reason(recv, reject_recv)
                if recv
                else "generator_did_not_consider",
            }
        never = not any(series.get(h, {}).get("pass_generated") for h in series)
        out.append(
            {
                "match": idx["match"],
                "cycle": cyc,
                "unum": unum,
                "reached": reached,
                "series": series,
                "sustained_at_plus3": series.get(3, {}).get("pass_generated", False),
                "never_in_graph": never,
                "disappear_reason": infer_disappear_reason(series),
            }
        )
    return out


def infer_disappear_reason(series: dict[int, dict]) -> str:
    g0 = series.get(0, {}).get("pass_generated")
    g1 = series.get(1, {}).get("pass_generated")
    g3 = series.get(3, {}).get("pass_generated")
    if g1 and not g3:
        r3 = series.get(3, {}).get("primary_reject", "")
        if r3 in ("not_considered_by_generator", "generator_did_not_consider"):
            return "generator_did_not_consider"
        if r3 == "opponent_can_intercept":
            return "pass_became_unsafe"
        if not series.get(3, {}).get("in_pocket"):
            return "support_moved_away"
        if series.get(3, {}).get("p9_carrier") is False:
            return "p9_lost_possession"
        return "candidate_pruned"
    if not g0 and not g1:
        r0 = series.get(0, {}).get("primary_reject", "")
        if r0 == "receiver_marked":
            return "receiver_marked"
        if r0 == "not_considered_by_generator":
            return "generator_did_not_consider"
        if r0 == "opponent_can_intercept":
            return "pass_unsafe_from_start"
        if not series.get(0, {}).get("in_pocket"):
            return "support_not_in_pocket"
        return "pass_not_generated"
    if g0 and g1 and g3:
        return "sustained"
    return "unknown"


def flatten_reject_alts(idx_list: list[dict]) -> list[dict]:
    out: list[dict] = []
    for idx in idx_list:
        for cyc, row in idx["reject_audit"].items():
            for recv in row.get("receivers", []):
                for alt in recv.get("alternative_rejects", []):
                    a = dict(alt)
                    a["_match"] = idx["match"]
                    a["_cycle"] = cyc
                    a["_receiver_unum"] = recv.get("receiver_unum")
                    out.append(a)
    return out


def analyze_arm(arm_root: str) -> dict[str, Any]:
    idx_list = [load_match_audit_index(md) for md in sorted(glob.glob(os.path.join(arm_root, "match_*")))]
    receiver_rows: list[ReceiverCycleRow] = []
    assignment_rows: list[dict] = []
    eligible_snaps = 0
    for idx in idx_list:
        receiver_rows.extend(build_receiver_cycles(idx))
        assignment_rows.extend(assignment_timing_audit(idx))
        for snap in idx["support"]:
            prog = idx["prog_by_cycle"].get(int(snap.get("cycle", 0)))
            chain = idx["chain_by_cycle"].get(int(snap.get("cycle", 0)))
            mates = p9audit.audit_teammates(snap, prog, chain)
            metrics = p9audit.compute_metrics(snap, mates, chain, prog)
            if actaudit.is_eligible_snap(snap, metrics):
                eligible_snaps += 1

    audit_cycles = len({(r.match, r.cycle) for r in receiver_rows})
    useful_rows = [r for r in receiver_rows if r.useful]
    useful_gen = [r for r in useful_rows if r.has_generated_pass]
    useful_no_gen = [r for r in useful_rows if not r.has_generated_pass]
    gen_strict_fail = [
        r for r in receiver_rows if r.has_generated_pass and not r.pass_safe
    ]
    gen_safe_score_lost = [
        r
        for r in receiver_rows
        if r.has_generated_pass and r.pass_safe and not r.pass_selected
    ]
    gen_selected = [r for r in receiver_rows if r.pass_selected]

    reject_alts = flatten_reject_alts(idx_list)
    reject_mapped = Counter(map_reject_reason(a.get("reject_reason")) for a in reject_alts)
    strict_mapped = Counter(strict_bucket(a.get("reject_reason")) for a in reject_alts)
    classifications = Counter(r.classification for r in receiver_rows)
    primary_rejects = Counter(r.primary_reject for r in receiver_rows if not r.has_generated_pass)

    reached_assign = [a for a in assignment_rows if a["reached"]]
    never_graph = [a for a in assignment_rows if a["never_in_graph"]]
    sustained3 = [a for a in assignment_rows if a["sustained_at_plus3"]]

    v2_eval: dict[str, Counter] = {k: Counter() for k in V2_SLOTS}
    for idx in idx_list:
        for cyc, ta in idx["target_audit"].items():
            p9 = vec_xy(ta.get("carrier_pos"))
            if not p9:
                continue
            ra = idx["reject_audit"].get(cyc)
            for slot_name, (who, fn) in V2_SLOTS.items():
                unum = 10 if who == "u10" else 11
                recv = recv_from_target_audit(ta, unum)
                if not recv:
                    continue
                rpos = vec_xy(recv.get("receiver_pos"))
                if not rpos or not is_useful_support(unum, rpos, p9, float(recv.get("receiver_mark_dist") or -1)):
                    continue
                slot_pos = fn(p9[0], p9[1])
                ev = eval_v2_slot(slot_name, slot_pos, recv, recv_from_reject_audit(ra, unum) if ra else None)
                v2_eval[slot_name]["useful_cycles"] += 1
                if ev["pass_would_generate"]:
                    v2_eval[slot_name]["would_generate"] += 1
                if ev["strict_would_pass"]:
                    v2_eval[slot_name]["strict_pass"] += 1
                v2_eval[slot_name][ev["rejection_bucket"]] += 1

    return {
        "arm_root": arm_root,
        "matches": len(idx_list),
        "audit_cycles": audit_cycles,
        "receiver_rows": len(receiver_rows),
        "eligible_snaps": eligible_snaps,
        "useful_rows": len(useful_rows),
        "useful_gen": len(useful_gen),
        "useful_no_gen": len(useful_no_gen),
        "gen_strict_fail": len(gen_strict_fail),
        "gen_safe_score_lost": len(gen_safe_score_lost),
        "gen_selected": len(gen_selected),
        "has_gen": sum(1 for r in receiver_rows if r.has_generated_pass),
        "no_gen": sum(1 for r in receiver_rows if not r.has_generated_pass),
        "classifications": dict(classifications),
        "primary_rejects": dict(primary_rejects),
        "reject_mapped": dict(reject_mapped),
        "strict_mapped": dict(strict_mapped),
        "reject_alts": len(reject_alts),
        "assignments": len(assignment_rows),
        "reached_assign": len(reached_assign),
        "never_graph": len(never_graph),
        "sustained3": len(sustained3),
        "assignment_rows": assignment_rows,
        "disappear_reasons": Counter(a["disappear_reason"] for a in assignment_rows),
        "v2_eval": {k: dict(v) for k, v in v2_eval.items()},
        "by_unum": {
            u: {
                "rows": sum(1 for r in receiver_rows if r.unum == u),
                "useful": sum(1 for r in receiver_rows if r.unum == u and r.useful),
                "has_gen": sum(1 for r in receiver_rows if r.unum == u and r.has_generated_pass),
                "no_gen_useful": sum(
                    1 for r in receiver_rows if r.unum == u and r.useful and not r.has_generated_pass
                ),
            }
            for u in (10, 11)
        },
    }


def diagnose(rep: dict) -> tuple[str, list[str]]:
    lines: list[str] = []
    no_gen_rate = rep["no_gen"] / rep["receiver_rows"] if rep["receiver_rows"] else 0
    intercept = rep["strict_mapped"].get("opponent_can_intercept", 0)
    total_strict = rep["reject_alts"] or 1

    if rep["never_graph"] >= rep["assignments"] * 0.5:
        lines.append(
            f"Maioria dos assignments ({rep['never_graph']}/{rep['assignments']}) nunca entra no grafo — "
            "gerador não produz passe ou strict check falha antes da Chain."
        )
    if no_gen_rate > 0.5:
        lines.append(
            f"Em {pct(rep['no_gen'], rep['receiver_rows'])} dos ciclos auditados u10/u11 não têm passe gerado "
            f"(has_generated_pass=false)."
        )
    if intercept > total_strict * 0.5:
        lines.append(
            "StrictCheck: opponent_can_intercept domina rejeições em alvos alternativos melhores."
        )
    u10 = rep["by_unum"][10]
    u11 = rep["by_unum"][11]
    if u10["no_gen_useful"] > u10["has_gen"]:
        lines.append("u10 em posição útil raramente vira candidato — posição/timing + gerador.")
    if u11["has_gen"] > u10["has_gen"]:
        lines.append("u11 aparece mais no grafo que u10; u10 bloqueado antes da geração.")

    timing = rep["disappear_reasons"]
    if timing.get("pass_became_unsafe") or timing.get("generator_did_not_consider"):
        lines.append(
            f"Timing: candidatos somem entre +1 e +3 — {dict(timing)}."
        )

    v2u10 = rep["v2_eval"].get("u10_more_inside", {})
    if v2u10.get("useful_cycles", 0) > 0:
        sp = v2u10.get("strict_pass", 0) / v2u10["useful_cycles"]
        lines.append(
            f"u10_more_inside: strict pass proxy {100*sp:.0f}% em ciclos úteis "
            f"({v2u10.get('strict_pass',0)}/{v2u10['useful_cycles']})."
        )

    primary = Counter(rep["primary_rejects"]).most_common(3)
    if primary:
        lines.append(f"Rejeição primária quando sem passe: {primary}.")

    if intercept > rep["strict_mapped"].get("bad_angle", 0):
        root = "strict_safety"
    elif no_gen_rate > 0.6:
        root = "pass_generator_or_position"
    else:
        root = "mixed_timing_position"

    return root, lines


def recommend(rep: dict, root: str) -> list[str]:
    v2u10 = rep["v2_eval"].get("u10_more_inside", {})
    v2u11s = rep["v2_eval"].get("u11_short_escape", {})
    v2u11a = rep["v2_eval"].get("u11_more_ahead", {})
    u10_strict = (
        v2u10.get("strict_pass", 0) / v2u10["useful_cycles"]
        if v2u10.get("useful_cycles")
        else 0
    )

    rec: list[str] = []
    if root == "strict_safety" and u10_strict < 0.3:
        rec.append(
            "Auditar mais ciclos pós-reach com focus em blocking_opponent_unum — "
            "v2 posição sozinha não resolve intercept."
        )
        rec.append("Não mexer no gerador ainda; testar u10-only v2 + pre-support timing primeiro.")
    elif u10_strict >= 0.35:
        rec.append(
            "Implementar u10-only v2 (u10_more_inside) sem mexer no gerador — "
            "proxy strict pass aceitável em posição útil."
        )
        rec.append("Ajustar timing/pre-support (hold=8) antes de u11 slots.")
    else:
        rec.append("Continuar auditoria offline; problema misto posição + gerador + strict.")

    if v2u11s.get("strict_pass", 0) / max(v2u11s.get("useful_cycles", 1), 1) >= 0.25:
        rec.append("u11_short_escape: viável como A/B separado depois de u10-only.")
    else:
        rec.append("u11_short_escape: strict proxy baixo — não combo com u10.")

    if v2u11a.get("useful_cycles", 0) > 0:
        rate = v2u11a.get("strict_pass", 0) / v2u11a["useful_cycles"]
        if rate < 0.2:
            rec.append("u11_more_ahead: intercept/alvo ahead piora — descartar por ora.")
        else:
            rec.append("u11_more_ahead: marginal — só após u10 estabilizar.")

    if rep["never_graph"] >= rep["reached_assign"]:
        rec.append(
            "Etapa separada futura: pass generator se posição+timing ok mas has_generated_pass permanece false."
        )
    return rec


def print_report(root: str, rep: dict) -> None:
    print("=== StrictCheckPassGenerator Audit ===\n")

    print("A. Lote analisado")
    print(f"  root: {root}")
    print(f"  braço: experiment (v1 logs; diagnóstico offline)")
    print(f"  matches: {rep['matches']}")

    print("\nB. Ciclos carrier=9 / p9 wing / suporte insuficiente")
    print(f"  wing_support_pass_target_audit cycles: {rep['audit_cycles']}")
    print(f"  eligible support snapshots (35–60, suporte insuficiente): {rep['eligible_snaps']}")
    print(f"  receiver rows (u10+u11 por ciclo audit): {rep['receiver_rows']}")

    print("\nC. u10/u11 em posição útil real")
    print(f"  useful support rows: {rep['useful_rows']} ({pct(rep['useful_rows'], rep['receiver_rows'])})")
    for u in (10, 11):
        b = rep["by_unum"][u]
        print(
            f"  u{u}: rows={b['rows']} useful={b['useful']} "
            f"has_gen={b['has_gen']} useful_no_gen={b['no_gen_useful']}"
        )

    print("\nD. Assignments reached")
    print(f"  assignments logged: {rep['assignments']}")
    print(f"  reached: {rep['reached_assign']}")

    print("\nE. Viraram candidato de passe (has_generated_pass / chain)")
    print(f"  has_generated_pass: {rep['has_gen']} ({pct(rep['has_gen'], rep['receiver_rows'])})")
    print(f"  useful + generated: {rep['useful_gen']}")
    print(f"  useful + NOT generated: {rep['useful_no_gen']}")
    print(f"  pass selected: {rep['gen_selected']}")

    print("\nF. Rejeitados antes do grafo / sem candidato")
    print(f"  no has_generated_pass: {rep['no_gen']}")
    print(f"  primary_reject (no gen): {rep['primary_rejects']}")
    print(f"  classification: {rep['classifications']}")

    print("\nG. Rejection reasons principais (alternative_rejects dry-run)")
    print(f"  alt rows: {rep['reject_alts']}")
    print(f"  mapped: {rep['reject_mapped']}")

    print("\nH. StrictCheck failure breakdown")
    print(f"  buckets: {rep['strict_mapped']}")

    print("\nI. Timing (+0/+1/+2/+3/+5) — assignments v1")
    print(f"  never_in_graph: {rep['never_graph']}/{rep['assignments']}")
    print(f"  sustained at +3: {rep['sustained3']}/{rep['assignments']}")
    print(f"  disappear reasons: {dict(rep['disappear_reasons'])}")
    for a in rep["assignment_rows"]:
        s = a["series"]
        fmt = " ".join(
            f"+{h} pocket={s.get(h,{}).get('in_pocket')} gen={s.get(h,{}).get('pass_generated')} "
            f"safe={s.get(h,{}).get('pass_safe')} sel={s.get(h,{}).get('pass_selected')}"
            for h in TIMING_HORIZONS if h in s
        )
        print(
            f"  {a['match']} cyc={a['cycle']} u{a['unum']} reached={a['reached']} "
            f"never={a['never_in_graph']} reason={a['disappear_reason']} | {fmt}"
        )

    print("\nJ. Comparação de cenários")
    print(f"  good pocket + pass generated: {rep['useful_gen']}")
    print(f"  good pocket + pass NOT generated: {rep['useful_no_gen']}")
    print(f"  pass generated but strict fail: {rep['gen_strict_fail']}")
    print(f"  pass safe but score lost (not selected): {rep['gen_safe_score_lost']}")
    print(f"  pass selected: {rep['gen_selected']}")

    print("\nK. v2 slots offline (proxy via alternative_targets / reject_audit)")
    for slot_name, counts in rep["v2_eval"].items():
        n = counts.get("useful_cycles", 0)
        if not n:
            print(f"  {slot_name}: (sem ciclos úteis)")
            continue
        buckets = {
            key: val
            for key, val in counts.items()
            if key not in ("useful_cycles", "would_generate", "strict_pass")
        }
        print(
            f"  {slot_name}: useful={n} would_generate={counts.get('would_generate',0)} "
            f"({pct(counts.get('would_generate',0), n)}) strict_pass={counts.get('strict_pass',0)} "
            f"({pct(counts.get('strict_pass',0), n)}) reject_buckets={buckets}"
        )

    root_cause, diag_lines = diagnose(rep)
    print("\nL. Diagnóstico")
    print(f"  root_cause: {root_cause}")
    for line in diag_lines:
        print(f"  - {line}")

    print("\nM. Próximo passo recomendado")
    for line in recommend(rep, root_cause):
        print(f"  - {line}")


def main() -> None:
    ap = argparse.ArgumentParser(description="StrictCheckPassGenerator audit for u10/u11 wing support passes")
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--arm", default="experiment", choices=("baseline", "experiment"))
    args = ap.parse_args()
    arm_root = os.path.join(args.root, args.arm)
    if not os.path.isdir(arm_root):
        print(f"Missing arm root: {arm_root}", file=sys.stderr)
        sys.exit(1)
    rep = analyze_arm(arm_root)
    print_report(args.root, rep)


if __name__ == "__main__":
    main()
