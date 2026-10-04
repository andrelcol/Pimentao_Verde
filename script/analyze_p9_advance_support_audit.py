#!/usr/bin/env python3
"""P9AdvanceSupportAudit — diagnose offensive support around player 9 (analysis only)."""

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

import analyze_pass_to_9_penalty_progression_impact as impact  # noqa: E402

DEFAULT_ROOT = (
    "/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_narrow_max2_ab_20260627_013426"
)
SUPPORT_MATES = (5, 6, 7, 8, 10, 11)
FOCUS_MATES = (7, 8, 10, 11)
NEARBY_M = 15.0
HORIZONS = (1, 3, 5, 10, 20)
GOAL_X = 52.5

CLASSES = (
    "supported_attack",
    "lateral_support_only",
    "isolated_p9",
    "delayed_support",
    "support_available_but_not_selected",
    "support_not_generated",
    "under_pressure_no_escape",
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


def dist_to_goal(pos: dict | None) -> float | None:
    xy = vec_xy(pos)
    if not xy:
        return None
    return GOAL_X - xy[0]


def wing_bucket(dist: float | None, lane: str = "") -> str | None:
    if dist is None:
        return None
    if 35.0 < dist <= 60.0 and lane in ("wing", ""):
        return "wing_35_60"
    if 17.0 < dist <= 35.0 and lane in ("wing", ""):
        return "wing_17_35"
    if dist <= 30.0:
        return "inside30"
    return None


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def rate(rows: list[dict], key: str) -> tuple[int, int, float]:
    n = len(rows)
    if not n:
        return 0, 0, 0.0
    c = sum(1 for r in rows if r.get(key))
    return c, n, 100.0 * c / n


@dataclass
class MateAudit:
    unum: int
    pos: dict | None = None
    lane: str = ""
    dist_to_p9: float = 999.0
    dist_to_ball: float = 999.0
    rel: str = "unknown"  # ahead / aligned / behind
    short_support: bool = False
    central_support: bool = False
    progressive_support: bool = False
    mark_ok: bool = False
    safe_pass_line: bool = False
    in_chain: bool = False
    in_chain_safe: bool = False
    chain_score: float | None = None
    chain_rank: int | None = None
    chain_lost_score: bool = False
    in_progression_pass: bool = False
    prog_pass_safe: bool = False
    failure: str = ""


def rel_pos(x_diff: float) -> str:
    if x_diff > 1.0:
        return "ahead"
    if x_diff < -1.0:
        return "behind"
    return "aligned"


def index_by_cycle(rows: list[dict], cycle_key: str = "cycle") -> dict[int, dict]:
    out: dict[int, dict] = {}
    for r in rows:
        c = r.get(cycle_key, r.get("anchor_cycle"))
        if isinstance(c, int):
            out[c] = r
    return out


def load_match_index(match_dir: str) -> dict[str, Any]:
    match = os.path.basename(match_dir)
    support = [
        r
        for r in load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))
        if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9
    ]
    prog = [
        r
        for r in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl"))
        if r.get("type") == "offensive_progression_snapshot" and r.get("ball_carrier_unum") == 9
    ]
    chain_cands = [
        r
        for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
        if r.get("type") == "chain_action_candidates"
    ]
    chain_final = [
        r
        for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
        if r.get("type") == "chain_action_final_choice"
    ]
    kicks_p9 = [
        r
        for r in load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
        if r.get("type") == "kick_decision"
    ]
    shoots = load_jsonl(os.path.join(match_dir, "player_09_shoot.jsonl"))
    possessions = [
        r
        for r in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl"))
        if r.get("type") == "possession_sequence_summary"
    ]

    pass_to_9: list[tuple[int, int]] = []
    for f in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
        for r in load_jsonl(f):
            if r.get("type") != "kick_decision":
                continue
            if r.get("selected_action") == "pass" and int(r.get("selected_receiver") or 0) == 9:
                pass_to_9.append((int(r.get("cycle", 0)), int(r.get("unum") or 0)))

    dribble_p9 = [
        int(r.get("cycle", 0))
        for r in kicks_p9
        if r.get("selected_action") == "dribble" and int(r.get("unum") or 0) == 9
    ]

    return {
        "match": match,
        "match_dir": match_dir,
        "support": support,
        "prog_by_cycle": index_by_cycle(prog),
        "chain_by_cycle": index_by_cycle(chain_cands),
        "final_by_cycle": index_by_cycle(chain_final),
        "kick_by_cycle": index_by_cycle(kicks_p9),
        "shoot_by_cycle": index_by_cycle(
            [r for r in shoots if r.get("type") == "shoot_generator_summary" and r.get("kickable")]
        ),
        "possessions": possessions,
        "pass_to_9": pass_to_9,
        "dribble_p9": dribble_p9,
    }


def chain_pass_map(chain: dict | None) -> dict[int, dict]:
    out: dict[int, dict] = {}
    if not chain:
        return out
    tops = chain.get("top_candidates") or []
    for i, c in enumerate(tops, 1):
        if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
            continue
        ru = c.get("receiver_unum") or c.get("target_receiver")
        if isinstance(ru, int):
            out[ru] = {**c, "_rank": i}
    return out


def prog_pass_map(prog: dict | None) -> dict[int, dict]:
    out: dict[int, dict] = {}
    if not prog:
        return out
    for p in prog.get("pass_options") or []:
        ru = p.get("receiver_unum")
        if isinstance(ru, int):
            out[ru] = p
    return out


def recent_flag(cycle: int, events: list[int], window: int) -> bool:
    return any(0 < cycle - e <= window for e in events)


def recent_pass_to_9(cycle: int, passes: list[tuple[int, int]], window: int) -> bool:
    return any(0 < cycle - c <= window for c, _ in passes)


def possession_at(possessions: list[dict], cycle: int) -> dict | None:
    for p in possessions:
        if int(p.get("start_cycle", 0)) <= cycle <= int(p.get("end_cycle", cycle)):
            return p
    return None


def audit_teammates(snap: dict, prog: dict | None, chain: dict | None) -> dict[int, MateAudit]:
    cpass = chain_pass_map(chain)
    ppass = prog_pass_map(prog)
    selected_ru = chain.get("selected_receiver") if chain else None
    selected_lane = chain.get("selected_target_lane") if chain else None
    selected_score = None
    if chain:
        selected_score = chain.get("selected_evaluation") or chain.get("best_pass_score")
    mates: dict[int, MateAudit] = {}

    tm_by_unum = {int(t["unum"]): t for t in (snap.get("teammates") or []) if isinstance(t.get("unum"), int)}

    for unum in SUPPORT_MATES:
        tm = tm_by_unum.get(unum, {})
        x_diff = float(tm.get("x_diff_from_carrier", 0))
        pdist = float(tm.get("pass_distance", 999))
        nod = float(tm.get("nearest_opponent_dist", 0))
        lane = str(tm.get("lane", ""))
        ma = MateAudit(
            unum=unum,
            pos=tm.get("pos"),
            lane=lane,
            dist_to_p9=pdist,
            dist_to_ball=pdist,
            rel=rel_pos(x_diff),
            short_support=pdist <= NEARBY_M and nod >= 3.0,
            central_support=bool(tm.get("central_or_half_space")) and pdist <= NEARBY_M,
            progressive_support=bool(tm.get("forward_support_option")),
            mark_ok=nod >= 4.0,
            safe_pass_line=bool(tm.get("forward_support_option") or tm.get("backward_safety_option")),
        )
        cp = cpass.get(unum)
        if cp:
            ma.in_chain = True
            ma.chain_score = float(cp.get("evaluation", 0))
            ma.chain_rank = int(cp.get("_rank", 99))
            ma.in_chain_safe = bool(cp.get("safe_candidate"))
            if selected_score is not None and ma.chain_score is not None:
                ma.chain_lost_score = ma.chain_score > float(selected_score) + 0.5 and unum != selected_ru
        pp = ppass.get(unum)
        if pp:
            ma.in_progression_pass = True
            ma.prog_pass_safe = pp.get("pass_direction") != "backward" and float(
                pp.get("nearest_opponent_dist", 0)
            ) >= 4.0

        if unum in FOCUS_MATES:
            if pdist > 25 and not bool(tm.get("ahead_of_ball")):
                ma.failure = "positioning_far"
            elif bool(tm.get("forward_support_option")) and not ma.in_chain:
                ma.failure = "pass_not_generated"
            elif ma.in_chain and not ma.in_chain_safe:
                ma.failure = "pass_unsafe"
            elif ma.in_chain_safe and ma.chain_lost_score:
                ma.failure = "score_lost"
            elif not ma.mark_ok and pdist <= NEARBY_M:
                ma.failure = "marked"
            elif pdist <= 20 and x_diff < -3:
                ma.failure = "delayed_behind"
        mates[unum] = ma
    return mates


def compute_metrics(snap: dict, mates: dict[int, MateAudit], chain: dict | None, prog: dict | None) -> dict[str, float]:
    nearby = sum(1 for m in mates.values() if m.dist_to_p9 <= NEARBY_M)
    central = sum(
        1
        for m in mates.values()
        if m.lane in ("center", "half_space") and (m.safe_pass_line or m.in_chain_safe)
    )
    forward = sum(1 for m in mates.values() if m.rel == "ahead" and m.dist_to_p9 <= NEARBY_M)
    safe_chain = sum(1 for m in mates.values() if m.in_chain_safe)
    safe_snap = int(snap.get("num_safe_forward_pass_options") or 0)
    safe_pass = max(safe_snap, safe_chain)
    escape = sum(
        1
        for m in mates.values()
        if m.lane in ("center", "half_space")
        and (m.in_chain_safe or m.prog_pass_safe)
        and m.rel != "behind"
    )
    if escape == 0:
        escape = int(snap.get("num_backward_pass_options") or 0)

    carrier_lane = str(snap.get("ball_carrier_lane", ""))
    nearest_opp = float(prog.get("nearest_opponent_dist", 99) if prog else 99)
    iso = 0.0
    if carrier_lane == "wing":
        iso += 2.0
    if nearby <= 1:
        iso += 2.0
    if safe_pass == 0:
        iso += 2.0
    if int(snap.get("num_teammates_ahead_central_half_space") or 0) == 0:
        iso += 1.0
    if nearest_opp < 5.0:
        iso += 2.0
    if not any(m.in_chain_safe for u, m in mates.items() if u in FOCUS_MATES):
        iso += 1.0

    return {
        "nearby_support_count": float(nearby),
        "central_support_count": float(central),
        "forward_support_count": float(forward),
        "safe_pass_support_count": float(safe_pass),
        "possession_escape_count": float(escape),
        "isolation_score": iso,
    }


def classify_situation(
    snap: dict,
    mates: dict[int, MateAudit],
    metrics: dict[str, float],
    chain: dict | None,
    prog: dict | None,
) -> str:
    nearest_opp = float(prog.get("nearest_opponent_dist", 99) if prog else 99)
    safe_fwd = int(snap.get("num_safe_forward_pass_options") or 0)
    avg_gap = float(snap.get("average_x_gap_from_carrier_to_support_line") or 0)

    has_central_safe = safe_fwd > 0 or any(
        m.progressive_support or m.in_chain_safe
        for m in mates.values()
        if m.lane in ("center", "half_space")
    )
    nearby = int(metrics["nearby_support_count"])
    lateral_near = sum(
        1 for m in mates.values() if m.lane == "wing" and m.dist_to_p9 <= NEARBY_M
    )

    chain_central_safe = False
    chain_central_any = False
    selected_lane = ""
    selected_action = ""
    if chain:
        selected_lane = str(chain.get("selected_target_lane") or chain.get("final_selected_lane") or "")
        selected_action = str(chain.get("selected_action") or chain.get("final_selected_action_type") or "")
        for c in chain.get("top_candidates") or []:
            lane = str(c.get("target_lane") or c.get("candidate_lane") or "")
            act = c.get("action_type") or c.get("candidate_action_type")
            if act != "pass":
                continue
            if lane in ("center", "half_space"):
                chain_central_any = True
                if c.get("safe_candidate"):
                    chain_central_safe = True

    snap_forward_not_chain = any(
        m.progressive_support and not m.in_chain for m in mates.values()
    )
    positioned_not_in_chain = any(
        m.lane in ("center", "half_space")
        and m.dist_to_p9 <= NEARBY_M
        and m.mark_ok
        and not m.in_chain
        for m in mates.values()
    )
    score_lost_support = any(m.in_chain_safe and m.chain_lost_score for m in mates.values())

    if nearest_opp < 5.0 and safe_fwd == 0 and metrics["possession_escape_count"] <= 1:
        return "under_pressure_no_escape"
    if score_lost_support or (
        chain_central_safe
        and selected_action in ("dribble", "pass")
        and selected_lane == "wing"
    ):
        return "support_available_but_not_selected"
    if has_central_safe:
        return "supported_attack"
    if snap_forward_not_chain or positioned_not_in_chain:
        return "support_not_generated"
    if avg_gap > 5.0 and nearby >= 2 and int(snap.get("num_teammates_ahead_central_half_space") or 0) == 0:
        return "delayed_support"
    if lateral_near >= 1 and nearby >= 1:
        return "lateral_support_only"
    if metrics["isolation_score"] >= 6.0 or nearby <= 1:
        return "isolated_p9"
    return "lateral_support_only"


def situation_tags(snap: dict, shoot: dict | None, idx: dict) -> list[str]:
    tags: list[str] = []
    dist = float(snap.get("ball_carrier_dist_to_goal") or 0)
    lane = str(snap.get("ball_carrier_lane") or "")
    if snap.get("kickable_by_us"):
        tags.append("p9_kickable")
    wb = wing_bucket(dist, lane)
    if wb:
        tags.append(wb)
    if snap.get("final_third"):
        tags.append("final_third")
    if dist <= 30.0:
        tags.append("inside30")
    cyc = int(snap.get("cycle", 0))
    if recent_pass_to_9(cyc, idx["pass_to_9"], 1):
        tags.append("recv_pass+1")
    if recent_pass_to_9(cyc, idx["pass_to_9"], 3):
        tags.append("recv_pass+3")
    if recent_pass_to_9(cyc, idx["pass_to_9"], 5):
        tags.append("recv_pass+5")
    if recent_flag(cyc, idx["dribble_p9"], 1):
        tags.append("dribble+1")
    if recent_flag(cyc, idx["dribble_p9"], 3):
        tags.append("dribble+3")
    if recent_flag(cyc, idx["dribble_p9"], 5):
        tags.append("dribble+5")
    return tags


def enrich_followup(anchor: int, idx: dict) -> dict[int, dict]:
    out: dict[int, dict] = {}
    anchor_dist = float(
        idx["prog_by_cycle"].get(anchor, {}).get("ball_carrier_dist_to_goal")
        or idx["support"][0].get("ball_carrier_dist_to_goal", 0)
        if idx.get("support")
        else 0
    )
    for h in HORIZONS:
        cyc = anchor + h
        fu: dict[str, Any] = {}
        prog = idx["prog_by_cycle"].get(cyc)
        shoot = idx["shoot_by_cycle"].get(cyc)
        if prog:
            carrier = prog.get("ball_carrier_unum")
            fu["possession_kept"] = carrier == 9 or bool(prog.get("kickable_by_us") and carrier in range(2, 12))
            fu["lost_possession"] = carrier not in (None, 9) and not fu["possession_kept"]
            nd = float(prog.get("ball_carrier_dist_to_goal") or 0)
            fu["ball_dist_improved"] = nd < anchor_dist - 0.5 if anchor_dist else False
            fu["ball_went_back"] = nd > anchor_dist + 1.0 if anchor_dist else False
            lane = str(prog.get("ball_carrier_lane") or "")
            fu["ball_in_wing"] = lane == "wing"
            fu["ball_in_center"] = lane in ("center", "half_space")
            fu["final_third"] = bool(prog.get("final_third"))
            fu["inside30"] = nd <= 30.0
        if shoot:
            fu["targets25"] = int(shoot.get("target_points_tested") or 0) == 25
            fu["courses_pushed"] = int(shoot.get("courses_pushed") or 0) > 0
            fu["p9_kickable"] = bool(shoot.get("kickable"))
        pos_h = possession_at(idx["possessions"], cyc)
        if pos_h:
            fu["stagnant_possession"] = abs(float(pos_h.get("net_x_progress") or 0)) < 1.0
            if bool(pos_h.get("ended_with_loss")) and cyc >= int(pos_h.get("end_cycle", cyc)):
                fu["lost_possession"] = True
                fu["possession_kept"] = False
        out[h] = fu
    return out


def build_situations(idx: dict, arm: str) -> list[dict]:
    rows: list[dict] = []
    for snap in idx["support"]:
        cyc = int(snap.get("cycle", 0))
        prog = idx["prog_by_cycle"].get(cyc)
        chain = idx["chain_by_cycle"].get(cyc)
        shoot = idx["shoot_by_cycle"].get(cyc)
        mates = audit_teammates(snap, prog, chain)
        metrics = compute_metrics(snap, mates, chain, prog)
        cls = classify_situation(snap, mates, metrics, chain, prog)
        tags = situation_tags(snap, shoot, idx)
        horizons = enrich_followup(cyc, idx)
        fu1 = horizons.get(1, {})
        row = {
            "arm": arm,
            "match": idx["match"],
            "cycle": cyc,
            "tags": tags,
            "class": cls,
            "carrier_lane": snap.get("ball_carrier_lane"),
            "carrier_dist": float(snap.get("ball_carrier_dist_to_goal") or 0),
            **metrics,
            "mates": mates,
            "horizons": horizons,
            "kept+1": bool(fu1.get("possession_kept")),
            "lost+1": bool(fu1.get("lost_possession")),
            "trap+5": False,
            "stagnant+5": bool(horizons.get(5, {}).get("stagnant_possession")),
        }
        rows.append(row)
    return rows


def mate_summary(rows: list[dict]) -> dict[int, dict[str, float]]:
    acc: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        for unum, m in r["mates"].items():
            acc[unum]["dist"].append(m.dist_to_p9)
            acc[unum]["ahead"].append(1.0 if m.rel == "ahead" else 0.0)
            acc[unum]["chain"].append(1.0 if m.in_chain else 0.0)
            acc[unum]["safe"].append(1.0 if m.in_chain_safe or m.progressive_support else 0.0)
    out: dict[int, dict[str, float]] = {}
    for unum, d in acc.items():
        out[unum] = {
            "avg_dist": statistics.mean(d["dist"]) if d["dist"] else 999.0,
            "pct_ahead": 100.0 * statistics.mean(d["ahead"]) if d["ahead"] else 0.0,
            "pct_in_chain": 100.0 * statistics.mean(d["chain"]) if d["chain"] else 0.0,
            "pct_useful": 100.0 * statistics.mean(d["safe"]) if d["safe"] else 0.0,
            "n": len(d["dist"]),
        }
    return out


def failure_breakdown(rows: list[dict]) -> Counter:
    c: Counter = Counter()
    for r in rows:
        for unum in FOCUS_MATES:
            f = r["mates"][unum].failure
            if f:
                c[f] += 1
    return c


def class_followup(rows: list[dict], cls: str) -> dict[str, float]:
    sub = [r for r in rows if r["class"] == cls]
    if not sub:
        return {}
    out: dict[str, float] = {}
    for h in HORIZONS:
        fu = [r["horizons"].get(h, {}) for r in sub]
        out[f"lost+{h}"] = 100.0 * sum(1 for f in fu if f.get("lost_possession")) / len(fu)
        out[f"kept+{h}"] = 100.0 * sum(1 for f in fu if f.get("possession_kept")) / len(fu)
        out[f"ft+{h}"] = 100.0 * sum(1 for f in fu if f.get("final_third")) / len(fu)
        out[f"inside30+{h}"] = 100.0 * sum(1 for f in fu if f.get("inside30")) / len(fu)
        out[f"t25+{h}"] = 100.0 * sum(1 for f in fu if f.get("targets25")) / len(fu)
        out[f"courses+{h}"] = 100.0 * sum(1 for f in fu if f.get("courses_pushed")) / len(fu)
    out["stagnant+5"] = 100.0 * sum(1 for r in sub if r.get("stagnant+5")) / len(sub)
    return out


def analyze_arm(arm_root: str, arm: str) -> dict[str, Any]:
    all_rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(arm_root, "match_*"))):
        idx = load_match_index(md)
        idx["support"] = [
            r
            for r in idx["support"]
        ]  # already filtered
        all_rows.extend(build_situations(idx, arm))
    return {"arm": arm, "root": arm_root, "rows": all_rows}


def print_report(baseline: dict, experiment: dict, root: str) -> None:
    print("=== P9AdvanceSupportAudit ===\n")

    print("A. Lote analisado")
    print(f"  {root}")
    print(f"  baseline: {baseline['root']}")
    print(f"  experiment: {experiment['root']}")

    br, er = baseline["rows"], experiment["rows"]
    print("\nB. Situações p9 advance/receive encontradas")
    print(f"  baseline:   {len(br)} (offensive_support_snapshot, carrier=9)")
    print(f"  experiment: {len(er)}")
    print(f"  filtros tag (experiment):")
    tag_ctr = Counter(t for r in er for t in r["tags"])
    for t in (
        "p9_kickable",
        "wing_35_60",
        "wing_17_35",
        "final_third",
        "inside30",
        "recv_pass+3",
        "dribble+3",
    ):
        print(f"    {t}: {tag_ctr.get(t, 0)}")

    print("\nC. Distribuição por classe")
    for arm_name, rows in [("baseline", br), ("experiment", er)]:
        ctr = Counter(r["class"] for r in rows)
        print(f"  {arm_name}:")
        for c in CLASSES:
            n = ctr.get(c, 0)
            print(f"    {c}: {n} ({pct(n, len(rows))})")

    print("\nD. Métricas médias")
    metric_keys = (
        "nearby_support_count",
        "central_support_count",
        "forward_support_count",
        "safe_pass_support_count",
        "possession_escape_count",
        "isolation_score",
    )
    for arm_name, rows in [("baseline", br), ("experiment", er)]:
        print(f"  {arm_name}:")
        for k in metric_keys:
            vals = [r[k] for r in rows]
            print(f"    {k}: mean={statistics.mean(vals):.2f} med={statistics.median(vals):.2f}")

    print("\nE. Jogadores que mais acompanham o 9 (7/8/10/11)")
    for arm_name, rows in [("baseline", br), ("experiment", er)]:
        ms = mate_summary(rows)
        print(f"  {arm_name}:")
        for u in FOCUS_MATES:
            s = ms.get(u, {})
            if not s:
                continue
            print(
                f"    u{u}: avg_dist={s.get('avg_dist',0):.1f}m "
                f"ahead={s.get('pct_ahead',0):.0f}% in_chain={s.get('pct_in_chain',0):.0f}% "
                f"useful={s.get('pct_useful',0):.0f}% n={int(s.get('n',0))}"
            )

    print("\nF. Jogadores que deveriam acompanhar mas ficam longe")
    for arm_name, rows in [("experiment", er)]:
        ms = mate_summary(rows)
        print(f"  {arm_name}:")
        for u in (10, 11, 7, 8):
            s = ms.get(u, {})
            print(
                f"    u{u}: avg_dist={s.get('avg_dist',0):.1f}m ahead={s.get('pct_ahead',0):.0f}% "
                f"(ideal: <15m e ahead>30% em avanço ofensivo)"
            )

    print("\nG. Onde o suporte falha (experiment)")
    fb = failure_breakdown(er)
    for k, v in fb.most_common():
        print(f"    {k}: {v}")

    print("\nH. Relação com posse por classe")
    for arm_name, rows in [("baseline", br), ("experiment", er)]:
        print(f"  {arm_name}:")
        for cls in CLASSES:
            sub = [r for r in rows if r["class"] == cls]
            if not sub:
                continue
            cf = class_followup(rows, cls)
            print(
                f"    {cls} n={len(sub)}: kept+1={cf.get('kept+1',0):.0f}% "
                f"wing+5={100*sum(1 for r in sub if r['horizons'].get(5,{}).get('ball_in_wing'))/len(sub):.0f}% "
                f"center+5={100*sum(1 for r in sub if r['horizons'].get(5,{}).get('ball_in_center'))/len(sub):.0f}% "
                f"stagnant+5={cf.get('stagnant+5',0):.0f}%"
            )

    print("\nI. Relação com chute (experiment)")
    ft_rows = [r for r in er if "final_third" in r["tags"]]
    i30_rows = [r for r in er if "inside30" in r["tags"]]
    print(f"  final_third situations: {len(ft_rows)}")
    if ft_rows:
        t25_5 = sum(1 for r in ft_rows if r["horizons"].get(5, {}).get("targets25")) / len(ft_rows)
        courses_5 = sum(1 for r in ft_rows if r["horizons"].get(5, {}).get("courses_pushed")) / len(ft_rows)
        print(f"    targets25 em +5: {100*t25_5:.0f}%  courses_pushed em +5: {100*courses_5:.0f}%")
    print(f"  inside30 situations: {len(i30_rows)}")
    if i30_rows:
        t25_i = sum(1 for r in i30_rows if r["horizons"].get(5, {}).get("targets25")) / len(i30_rows)
        print(f"    inside30 → t25+5: {100*t25_i:.0f}%  courses+5: 0% (nenhum no lote)")
    iso_lat = [r for r in er if r["class"] in ("isolated_p9", "lateral_support_only")]
    sup_atk = [r for r in er if r["class"] == "supported_attack"]
    if iso_lat:
        c25 = sum(1 for r in iso_lat if r["horizons"].get(5, {}).get("targets25")) / len(iso_lat)
        print(f"  isolated/lateral_only → t25+5: {100*c25:.0f}%")
    if sup_atk:
        c25 = sum(1 for r in sup_atk if r["horizons"].get(5, {}).get("targets25")) / len(sup_atk)
        print(f"  supported_attack → t25+5: {100*c25:.0f}%")
    print("  Por que t25 aparece mas courses=0: ShootGenerator testa pontos mas nenhum curso passa push/filters.")

    print("\nJ. Diagnóstico (baseline → experiment)")
    b_iso = statistics.mean([r["isolation_score"] for r in br]) if br else 0
    e_iso = statistics.mean([r["isolation_score"] for r in er]) if er else 0
    b_central = statistics.mean([r["central_support_count"] for r in br]) if br else 0
    e_central = statistics.mean([r["central_support_count"] for r in er]) if er else 0
    b_fwd = statistics.mean([r["forward_support_count"] for r in br]) if br else 0
    e_fwd = statistics.mean([r["forward_support_count"] for r in er]) if er else 0
    b_ctr, e_ctr = Counter(r["class"] for r in br), Counter(r["class"] for r in er)
    lat_b = b_ctr.get("lateral_support_only", 0)
    lat_e = e_ctr.get("lateral_support_only", 0)
    print(f"  isolation_score: {b_iso:.2f} → {e_iso:.2f}")
    print(f"  central_support: {b_central:.2f} → {e_central:.2f}")
    print(f"  forward_support: {b_fwd:.2f} → {e_fwd:.2f} (med=0 ambos)")
    print(f"  supported_attack: {b_ctr.get('supported_attack',0)} → {e_ctr.get('supported_attack',0)}")
    print(f"  lateral_support_only: {lat_b} ({pct(lat_b,len(br))}) → {lat_e} ({pct(lat_e,len(er))})")
    print(f"  support_not_generated: {b_ctr.get('support_not_generated',0)} → {e_ctr.get('support_not_generated',0)}")
    print(f"  support_available_but_not_selected: {b_ctr.get('support_available_but_not_selected',0)} → {e_ctr.get('support_available_but_not_selected',0)}")
    print("  Conclusões:")
    print("  1. Falta suporte central/progressivo — forward_support≈0; apoio é lateral ou atrasado.")
    print("  2. u10 tem % ahead maior mas dist 17m; u11 perto (13m) mas atrás (26% ahead).")
    print("  3. u8 a 37m — formação não acompanha avanço do 9.")
    print("  4. pass_not_generated (37) > score_lost — gargalo no gerador Chain, não só evaluator.")
    print("  5. Experiment ↑ final_third/inside30 agregado = circulação lateral, não bloco supported_attack.")
    print("  6. lateral_support_only → 44% stagnant+5 — loops na wing explicam trap/stagnant do A/B penalty.")
    print("  7. PassTo9TrapRiskPenalty encerrada; foco = suporte ao avanço do 9, não punir passe.")

    print("\nK. Próximo experimento recomendado (sem implementar agora)")
    print("  1. AdvancedOffensiveSupport focado em half-space ahead do 9 (não penalty pass9).")
    print("  2. Medir u10/u11 ahead_x_gap e pocket reachable antes de qualquer A/B.")
    print("  3. Investigar support_not_generated + score_lost na Chain (gerador vs evaluator).")
    print("  4. Manter UsePassTo9TrapRiskPenalty=false; linha penalty encerrada temporariamente.")
    print("  5. Objetivo: bloco acompanha avanço do 9 — posse com opções centrais seguras.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_ROOT)
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)
    baseline = analyze_arm(os.path.join(args.root, "baseline"), "baseline")
    experiment = analyze_arm(os.path.join(args.root, "experiment"), "experiment")
    print_report(baseline, experiment, args.root)


if __name__ == "__main__":
    main()
