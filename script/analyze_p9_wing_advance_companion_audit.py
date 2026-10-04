#!/usr/bin/env python3
"""
P9WingAdvanceCompanionAudit — collective accompaniment when p9 advances on wing.

Offline only. Does not change runtime behavior.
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

FOCUS = (7, 8, 10, 11)
HORIZONS = (1, 3, 5, 10)
NEARBY_M = 15.0
MARK_OK = 5.0
GOAL_X = 52.5
DEFAULT_ROOT = "/tmp/pv_debug/batch_runs"

EVENT_CLASSES = (
    "p9_supported_effectively",
    "p9_has_visual_but_not_passable_support",
    "p9_isolated",
    "p9_with_only_lateral_support",
    "p9_with_trailer_support",
    "p9_under_pressure_no_escape",
    "formation_lag",
    "support_blocked_by_gate",
    "support_generated_but_not_selected",
    "support_physically_bad",
)

REJECT_KEYS = (
    "not_considered_by_generator",
    "receiver_position_not_good_enough",
    "bad_angle",
    "opponent_can_intercept",
    "receiver_marked",
    "receiver_too_far",
    "congestion",
    "unknown",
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
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def rel_pos(dx: float) -> str:
    if dx > 1.0:
        return "ahead"
    if dx < -1.0:
        return "behind"
    return "aligned"


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def discover_match_dirs(root: str) -> list[tuple[str, str]]:
    """Return (batch_label, match_dir) with offensive_support_snapshot."""
    out: list[tuple[str, str]] = []
    for batch in sorted(glob.glob(os.path.join(root, "*"))):
        if not os.path.isdir(batch):
            continue
        label = os.path.basename(batch.rstrip("/"))
        # arm subdirs
        arms = glob.glob(os.path.join(batch, "arm_*"))
        roots = arms if arms else [batch]
        for r in roots:
            blabel = label if r == batch else f"{label}/{os.path.basename(r)}"
            for md in sorted(glob.glob(os.path.join(r, "match_*"))):
                sup = os.path.join(md, "support_analysis.jsonl")
                if not os.path.isfile(sup):
                    continue
                has = any(
                    row.get("type") == "offensive_support_snapshot"
                    for row in load_jsonl(sup)[:50]
                )
                if has:
                    out.append((blabel, md))
    return out


def index_by_cycle(rows: list[dict], key: str = "cycle") -> dict[int, dict]:
    return {int(r[key]): r for r in rows if isinstance(r.get(key), int)}


@dataclass
class MateCompanion:
    unum: int
    pos: tuple[float, float] | None = None
    formation_target: tuple[float, float] | None = None
    dist_p9: float = 999.0
    dist_ball: float = 999.0
    dist_formation: float = -1.0
    rel: str = "unknown"
    lane: str = "unknown"
    mark_dist: float = -1.0
    free: bool = False
    pass_position: bool = False
    too_far: bool = False
    too_behind: bool = False
    advancing: bool = False

    central_support: bool = False
    forward_support: bool = False
    safe_pass_support: bool = False
    escape_support: bool = False
    trailer_support: bool = False
    opposite_support: bool = False
    visual_not_passable: bool = False

    pass_generated: bool = False
    pass_safe: bool = False
    pass_selected: bool = False
    reject_reason: str = ""

    movement_module: str = ""
    movement_reason: str = ""
    presupport_skip: str = ""
    support_assignment: bool = False
    useful_support_dist: float = -1.0


@dataclass
class WingAdvanceEvent:
    batch: str
    match: str
    cycle: int

    p9_pos: tuple[float, float] | None = None
    ball_pos: tuple[float, float] | None = None
    p9_action: str = ""
    p9_pressure: float = -1.0
    p9_lane: str = ""
    p9_dist_goal: float = 0.0
    final_third: bool = False
    inside30: bool = False

    mates: dict[int, MateCompanion] = field(default_factory=dict)
    event_class: str = ""
    snap_safe_fwd: int = 0
    snap_ahead_central: int = 0
    snap_within_15: int = 0
    avg_x_gap: float = 0.0
    presupport_skip: str = ""

    followup: dict[int, dict] = field(default_factory=dict)


def chain_pass_info(chain: dict | None) -> dict[int, dict]:
    out: dict[int, dict] = {}
    if not chain:
        return out
    for i, c in enumerate(chain.get("top_candidates") or [], 1):
        if str(c.get("action_type", c.get("candidate_action_type", ""))).lower() != "pass":
            continue
        ru = int(c.get("receiver_unum") or c.get("target_receiver") or 0)
        if ru:
            out[ru] = {**c, "_rank": i}
    return out


def target_audit_map(audit: dict | None) -> dict[int, dict]:
    out: dict[int, dict] = {}
    if not audit:
        return out
    for recv in audit.get("receivers") or []:
        ru = int(recv.get("unum") or 0)
        if ru:
            out[ru] = recv
    return out


def presupport_at_cycle(support_rows: list[dict], cycle: int) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in support_rows:
        if int(r.get("cycle", -1)) != cycle:
            continue
        t = r.get("type", "")
        if t.startswith("p9_presupport_u10"):
            out[t] = r
    return out


def useful_support_point(p9: tuple[float, float], p9_lane: str) -> tuple[float, float]:
    """Ideal short escape pocket: slightly ahead + inward from wing."""
    sign = 1.0 if p9[1] > 0 else -1.0
    inward = 6.0 if abs(p9[1]) > 22 else 4.0
    return (p9[0] + 2.0, p9[1] - sign * inward)


def audit_mate(
    unum: int,
    snap_tm: dict,
    p9_pos: tuple[float, float],
    p9_lane: str,
    chain_pass: dict[int, dict],
    target_recv: dict[int, dict],
    selected_ru: int | None,
    presupport: dict[str, dict],
    followup_h1: dict | None,
) -> MateCompanion:
    pos = vec_xy(snap_tm.get("pos"))
    x_diff = float(snap_tm.get("x_diff_from_carrier", 0))
    pdist = float(snap_tm.get("pass_distance", 999))
    nod = float(snap_tm.get("nearest_opponent_dist", -1))
    lane = str(snap_tm.get("lane", lane_from_y(pos[1]) if pos else "unknown"))
    rel = rel_pos(x_diff)

    mc = MateCompanion(unum=unum, pos=pos, dist_p9=pdist, dist_ball=pdist, rel=rel, lane=lane)
    mc.mark_dist = nod
    mc.free = nod < 0 or nod >= MARK_OK
    mc.too_far = pdist > 25.0
    mc.too_behind = x_diff < -3.0
    mc.pass_position = pdist <= 22.0 and nod >= 3.0 and rel != "behind"
    if followup_h1 and pos:
        prev = vec_xy(followup_h1.get("pos"))
        if prev:
            mc.advancing = pos[0] > prev[0] + 0.3 or pos[1] * p9_pos[1] < abs(prev[1] * p9_pos[1] + 0.01)

    mc.central_support = bool(snap_tm.get("central_or_half_space")) and pdist <= NEARBY_M and mc.free
    mc.forward_support = bool(snap_tm.get("forward_support_option"))
    cp = chain_pass.get(unum, {})
    tr = target_recv.get(unum, {})
    bg = tr.get("best_generated_pass") if isinstance(tr.get("best_generated_pass"), dict) else {}
    mc.pass_generated = bool(tr.get("has_generated_pass")) or unum in chain_pass
    mc.pass_safe = bool(bg.get("safe_with_noise") or bg.get("safe_with_noise_proxy")) or bool(
        cp.get("safe_candidate")
    )
    mc.pass_selected = selected_ru == unum
    mc.reject_reason = str(tr.get("reject_reason") or tr.get("primary_reject") or "")
    if mc.pass_generated and not mc.pass_safe and not mc.reject_reason:
        mc.reject_reason = "unsafe_or_unknown"

    mc.safe_pass_support = mc.forward_support or mc.pass_safe or bool(cp.get("safe_candidate"))
    mc.escape_support = mc.central_support and mc.safe_pass_support and rel != "behind"
    mc.trailer_support = rel == "behind" and bool(snap_tm.get("backward_safety_option"))
    if p9_lane == "wing" and lane == "wing" and abs(p9_pos[1]) * pos[1] < 0 if pos else False:
        mc.opposite_support = True
    mc.visual_not_passable = pdist <= NEARBY_M and mc.free and not mc.pass_generated and not mc.safe_pass_support

    if unum == 10:
        trig = presupport.get("p9_presupport_u10_trigger") or presupport.get(
            "p9_presupport_u10_assignment_created"
        )
        if trig:
            mc.formation_target = vec_xy(trig.get("formation_target"))
            mc.presupport_skip = str(trig.get("skip_reason") or "")
            mc.support_assignment = bool(
                trig.get("assignment_created") or trig.get("hold_window_active")
            )
            if trig.get("support_slot"):
                mc.movement_module = "p9_presupport_u10"
                mc.movement_reason = str(trig.get("support_slot"))
            if vec_xy(trig.get("formation_target")) and pos:
                mc.dist_formation = dist(pos, vec_xy(trig.get("formation_target")))

    ideal = useful_support_point(p9_pos, p9_lane)
    if pos:
        mc.useful_support_dist = dist(pos, ideal)

    return mc


def p9_action_ok(chain: dict | None, shoot: dict | None) -> tuple[bool, str]:
    if shoot and (shoot.get("do_shoot_success") or shoot.get("selected_action") == "shoot"):
        return False, "shoot"
    if not chain:
        return False, "no_chain"
    act = str(chain.get("selected_action") or chain.get("selected_candidate_action_type") or "")
    if act == "shoot":
        return False, "shoot"
    if act not in ("dribble", "hold", "pass", "dribble_hold"):
        return False, act or "other"
    lane = str(chain.get("selected_lane") or chain.get("selected_target_lane") or "")
    if act == "pass" and lane not in ("wing", "", "unknown") and lane in ("center", "half_space"):
        return True, act  # progressive pass still ok
    if act in ("dribble", "hold"):
        return True, act
    if act == "pass" and lane in ("wing", ""):
        return True, act
    return True, act


def classify_event(
    snap: dict,
    mates: dict[int, MateCompanion],
    chain: dict | None,
    prog: dict | None,
    presupport_skip: str,
) -> str:
    nearest_opp = float(prog.get("nearest_opponent_dist", 99) if prog else 99)
    safe_fwd = int(snap.get("num_safe_forward_pass_options") or 0)
    nearby = int(snap.get("num_teammates_within_15m_support_radius") or 0)
    lateral = sum(1 for m in mates.values() if m.lane == "wing" and m.dist_p9 <= NEARBY_M)
    central_safe = sum(1 for m in mates.values() if m.escape_support or m.safe_pass_support)
    any_gen_safe = any(m.pass_generated and m.pass_safe for m in mates.values())
    any_gen_not_sel = False
    if chain:
        sel = chain.get("selected_receiver_unum") or chain.get("selected_receiver")
        for m in mates.values():
            if m.pass_safe and m.unum != sel:
                any_gen_not_sel = True

    if presupport_skip == "support_sufficient":
        return "support_blocked_by_gate"
    if nearest_opp < 5.0 and safe_fwd == 0 and not any(m.escape_support for m in mates.values()):
        return "p9_under_pressure_no_escape"
    if any(m.pass_generated and m.pass_safe for m in mates.values()) and any_gen_not_sel:
        return "support_generated_but_not_selected"
    if any(
        m.pass_generated and not m.pass_safe and m.reject_reason in ("bad_angle", "receiver_position_not_good_enough")
        for m in mates.values()
    ):
        return "support_physically_bad"
    if central_safe >= 1 and any_gen_safe:
        return "p9_supported_effectively"
    if any(m.visual_not_passable for m in mates.values()):
        return "p9_has_visual_but_not_passable_support"
    if float(snap.get("average_x_gap_from_carrier_to_support_line") or 0) > 6.0 and nearby >= 2:
        return "formation_lag"
    if lateral >= 1 and central_safe == 0:
        return "p9_with_only_lateral_support"
    if any(m.trailer_support for m in mates.values()) and central_safe == 0:
        return "p9_with_trailer_support"
    if nearby <= 1 or int(snap.get("num_teammates_ahead_central_half_space") or 0) == 0:
        return "p9_isolated"
    return "p9_has_visual_but_not_passable_support"


def enrich_followup(anchor: int, idx: dict) -> dict[int, dict]:
    out: dict[int, dict] = {}
    anchor_dist = float(idx["prog_by"].get(anchor, {}).get("ball_carrier_dist_to_goal") or 0)
    for h in HORIZONS:
        cyc = anchor + h
        fu: dict[str, Any] = {}
        prog = idx["prog_by"].get(cyc)
        shoot = idx["shoot_by"].get(cyc)
        if prog:
            carrier = prog.get("ball_carrier_unum")
            fu["possession_kept"] = carrier == 9
            fu["lost"] = carrier not in (None, 9) and carrier != 9
            nd = float(prog.get("ball_carrier_dist_to_goal") or 0)
            lane = str(prog.get("ball_carrier_lane") or "")
            fu["trap"] = lane == "wing" and nd > anchor_dist - 1.0 and h >= 3
            fu["stagnant"] = abs(nd - anchor_dist) < 1.0
            fu["ball_wing"] = lane == "wing"
            fu["ball_center_hs"] = lane in ("center", "half_space")
            fu["final_third"] = bool(prog.get("final_third"))
            fu["inside30"] = nd <= 30.0
        if shoot:
            fu["targets25"] = int(shoot.get("target_points_tested") or 0) == 25
            fu["courses_pushed"] = int(shoot.get("courses_pushed") or 0) > 0
            fu["shoot"] = bool(shoot.get("do_shoot_success"))
        out[h] = fu
    return out


def load_match_index(match_dir: str, batch: str) -> dict[str, Any]:
    match = os.path.basename(match_dir)
    support = load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))
    prog = load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl"))
    p9_dec = load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
    shoot = load_jsonl(os.path.join(match_dir, "player_09_shoot.jsonl"))

    chain_by = index_by_cycle([r for r in p9_dec if r.get("type") == "chain_action_candidates"])
    shoot_by = index_by_cycle(
        [r for r in shoot if r.get("type") == "shoot_generator_summary" and r.get("kickable")]
    )
    prog_by = index_by_cycle(
        [r for r in prog if r.get("type") == "offensive_progression_snapshot"]
    )
    target_by = index_by_cycle(
        [r for r in p9_dec if r.get("type") == "wing_support_pass_target_audit"]
    )

    snaps = [r for r in support if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9]

    return {
        "batch": batch,
        "match": match,
        "match_dir": match_dir,
        "support": support,
        "snaps": snaps,
        "chain_by": chain_by,
        "shoot_by": shoot_by,
        "prog_by": prog_by,
        "target_by": target_by,
    }


def build_events(idx: dict) -> list[WingAdvanceEvent]:
    events: list[WingAdvanceEvent] = []
    for snap in idx["snaps"]:
        if str(snap.get("play_mode", "PlayOn")) not in ("PlayOn", "play_on", ""):
            continue
        if not snap.get("kickable_by_us"):
            continue
        lane = str(snap.get("ball_carrier_lane") or "")
        dgoal = float(snap.get("ball_carrier_dist_to_goal") or 0)
        if lane != "wing" or not (35.0 < dgoal <= 60.0):
            continue
        cyc = int(snap["cycle"])
        chain = idx["chain_by"].get(cyc)
        shoot = idx["shoot_by"].get(cyc)
        ok, act = p9_action_ok(chain, shoot)
        if not ok:
            continue

        prog = idx["prog_by"].get(cyc)
        p9_pos = vec_xy(snap.get("ball_carrier_pos"))
        ball_pos = vec_xy(snap.get("ball_pos"))
        if not p9_pos:
            continue

        tm_by = {int(t["unum"]): t for t in (snap.get("teammates") or []) if isinstance(t.get("unum"), int)}
        chain_pass = chain_pass_info(chain)
        target_recv = target_audit_map(idx["target_by"].get(cyc))
        sel_ru = None
        if chain:
            sel_ru = chain.get("selected_receiver_unum") or chain.get("selected_receiver")
            if sel_ru is not None:
                sel_ru = int(sel_ru)

        presupport = presupport_at_cycle(idx["support"], cyc)
        prev_snap = None
        for s in idx["snaps"]:
            if int(s.get("cycle", 0)) == cyc - 1:
                prev_snap = s
                break
        followup_h1_tm = {}
        if prev_snap:
            followup_h1_tm = {int(t["unum"]): t for t in (prev_snap.get("teammates") or []) if t.get("unum")}

        mates: dict[int, MateCompanion] = {}
        for unum in FOCUS:
            tm = tm_by.get(unum, {})
            prev_tm = followup_h1_tm.get(unum, {})
            mates[unum] = audit_mate(
                unum, tm, p9_pos, lane, chain_pass, target_recv, sel_ru, presupport, prev_tm
            )

        ps_skip = ""
        trig = presupport.get("p9_presupport_u10_trigger")
        if trig:
            ps_skip = str(trig.get("skip_reason") or "")

        ev = WingAdvanceEvent(
            batch=idx["batch"],
            match=idx["match"],
            cycle=cyc,
            p9_pos=p9_pos,
            ball_pos=ball_pos,
            p9_action=act,
            p9_pressure=float(prog.get("nearest_opponent_dist", -1)) if prog else -1,
            p9_lane=lane,
            p9_dist_goal=dgoal,
            final_third=bool(snap.get("final_third")),
            inside30=dgoal <= 30.0,
            mates=mates,
            snap_safe_fwd=int(snap.get("num_safe_forward_pass_options") or 0),
            snap_ahead_central=int(snap.get("num_teammates_ahead_central_half_space") or 0),
            snap_within_15=int(snap.get("num_teammates_within_15m_support_radius") or 0),
            avg_x_gap=float(snap.get("average_x_gap_from_carrier_to_support_line") or 0),
            presupport_skip=ps_skip,
            followup=enrich_followup(cyc, idx),
        )
        ev.event_class = classify_event(snap, mates, chain, prog, ps_skip)
        events.append(ev)
    return events


def mate_aggregate(events: list[WingAdvanceEvent]) -> dict[int, dict[str, Any]]:
    acc: dict[int, dict[str, Any]] = {}
    for unum in FOCUS:
        acc[unum] = {
            "n": 0,
            "near": 0,
            "half_center": 0,
            "ahead": 0,
            "aligned": 0,
            "behind": 0,
            "gen": 0,
            "safe": 0,
            "sel": 0,
            "reject": Counter(),
            "skip": Counter(),
            "too_far": 0,
            "marked": 0,
            "escape": 0,
            "forward": 0,
            "visual_np": 0,
            "useful_dist": [],
        }
    for ev in events:
        for unum, m in ev.mates.items():
            a = acc[unum]
            a["n"] += 1
            if m.dist_p9 <= NEARBY_M:
                a["near"] += 1
            if m.lane in ("half_space", "center"):
                a["half_center"] += 1
            a[m.rel] = a.get(m.rel, 0) + 1
            if m.pass_generated:
                a["gen"] += 1
            if m.pass_safe:
                a["safe"] += 1
            if m.pass_selected:
                a["sel"] += 1
            if m.reject_reason:
                a["reject"][m.reject_reason] += 1
            if m.presupport_skip:
                a["skip"][m.presupport_skip] += 1
            if m.too_far:
                a["too_far"] += 1
            if m.mark_dist >= 0 and m.mark_dist < MARK_OK:
                a["marked"] += 1
            if m.escape_support:
                a["escape"] += 1
            if m.forward_support:
                a["forward"] += 1
            if m.visual_not_passable:
                a["visual_np"] += 1
            if m.useful_support_dist >= 0:
                a["useful_dist"].append(m.useful_support_dist)
    for unum in FOCUS:
        a = acc[unum]
        n = a["n"] or 1
        a["pct_near"] = 100.0 * a["near"] / n
        a["pct_gen"] = 100.0 * a["gen"] / n
        a["pct_safe"] = 100.0 * a["safe"] / n
        a["med_useful_dist"] = statistics.median(a["useful_dist"]) if a["useful_dist"] else None
    return acc


def rank_support_candidates(acc: dict[int, dict[str, Any]]) -> dict[str, int]:
    def score(key_fn):
        return {u: key_fn(acc[u]) for u in FOCUS}

    central = max(FOCUS, key=lambda u: acc[u]["half_center"] + acc[u]["escape"] * 2)
    escape = max(FOCUS, key=lambda u: acc[u]["escape"] + acc[u]["safe"])
    trailer = max(FOCUS, key=lambda u: acc[u].get("behind", 0) + acc[u]["safe"] * 0.5)
    progressive = max(FOCUS, key=lambda u: acc[u]["forward"] + acc[u]["gen"] * 2 + acc[u]["safe"])
    visual = max(FOCUS, key=lambda u: acc[u]["near"])
    passable = max(FOCUS, key=lambda u: acc[u]["safe"] * 3 + acc[u]["gen"])
    return {
        "best_central": central,
        "best_escape": escape,
        "best_trailer": trailer,
        "best_progressive": progressive,
        "best_visual": visual,
        "best_pass_candidate": passable,
    }


def recommend(acc: dict[int, dict[str, Any]], ranks: dict[str, int], events: list[WingAdvanceEvent]) -> list[str]:
    lines: list[str] = []
    n = len(events)
    iso = sum(1 for e in events if e.event_class in ("p9_isolated", "p9_with_only_lateral_support"))
    gate = sum(1 for e in events if e.event_class == "support_blocked_by_gate")
    u10 = acc[10]
    u8 = acc[8]
    u11 = acc[11]

    if u8["pct_safe"] > u10["pct_safe"] and u8["pct_gen"] >= u10["pct_gen"] * 0.8:
        lines.append("u8 parece melhor candidato de trailer/central support — propor u8 central trailer sem preferência p9→u10.")
    elif u10["pct_gen"] >= u8["pct_gen"] and u10["pct_safe"] > 0:
        lines.append(
            "u10 continua melhor receptor teórico, mas só com novo suporte posicional (sem preferência/scoring p9→u10)."
        )
    elif u11["pct_gen"] > 0:
        lines.append("u11 aparece como candidato ocasional — avaliar short escape u11 apenas se geometria melhorar.")
    else:
        lines.append("Nenhum de u7/u8/u10/u11 é bom candidato consistente — propor mudança coletiva de linha de avanço/formação.")

    if gate > n * 0.1:
        lines.append(
            f"support_sufficient bloqueou presupport em {gate}/{n} eventos — revisar gate (suporte visual ≠ passe útil)."
        )
    if iso > n * 0.4:
        lines.append(
            "Problema principal: formação não acompanha + unmark/scape insuficiente; avanço do 9 é isolado por design default."
        )
    if u10["reject"].get("not_considered_by_generator", 0) > u10["reject"].get("receiver_marked", 0):
        lines.append("Pass generator contribui, mas depois de posicionamento — não é o primeiro gargalo.")
    lines.append("Pausar linha p9→u10 (preferência/scoring) até suporte posicional coletivo funcionar.")
    if ranks["best_pass_candidate"] == ranks["best_visual"]:
        lines.append("Quem acompanha visualmente ≠ quem vira passe real — gap formação/gerador.")
    return lines


def print_report(batches: list[str], events: list[WingAdvanceEvent]) -> None:
    print("=" * 72)
    print("P9WingAdvanceCompanionAudit")
    print("=" * 72)

    print("\nA. Lotes analisados")
    batch_counts = Counter(e.batch for e in events)
    for b in batches:
        print(f"  {b}: {batch_counts.get(os.path.basename(b), 0)} eventos (label={b})")
    for bl, n in sorted(batch_counts.items()):
        print(f"  [{bl}] events={n}")

    print(f"\nB. Eventos p9 wing advance: {len(events)}")
    if not events:
        print("  (nenhum evento — verificar lotes em /tmp/pv_debug/batch_runs)")
        return

    print("\nC. Distribuição ações do p9")
    for act, n in Counter(e.p9_action for e in events).most_common():
        print(f"  {act}: {n} ({pct(n, len(events))})")

    print("\nD. Resultado médio follow-up (+1/+3/+5/+10)")
    for h in HORIZONS:
        rows = [e.followup.get(h, {}) for e in events if e.followup.get(h)]
        if not rows:
            continue
        print(
            f"  +{h}: poss={pct(sum(1 for r in rows if r.get('possession_kept')), len(rows))} "
            f"lost={pct(sum(1 for r in rows if r.get('lost')), len(rows))} "
            f"trap={pct(sum(1 for r in rows if r.get('trap')), len(rows))} "
            f"stagnant={pct(sum(1 for r in rows if r.get('stagnant')), len(rows))} "
            f"wing={pct(sum(1 for r in rows if r.get('ball_wing')), len(rows))} "
            f"center/hs={pct(sum(1 for r in rows if r.get('ball_center_hs')), len(rows))} "
            f"inside30={pct(sum(1 for r in rows if r.get('inside30')), len(rows))} "
            f"shoot={pct(sum(1 for r in rows if r.get('shoot')), len(rows))}"
        )

    print("\nE. Classificação dos eventos")
    for cls, n in Counter(e.event_class for e in events).most_common():
        print(f"  {cls}: {n} ({pct(n, len(events))})")

    acc = mate_aggregate(events)
    ranks = rank_support_candidates(acc)

    print("\nF. Ranking candidatos de apoio")
    print(f"  melhor central: u{ranks['best_central']}")
    print(f"  melhor escape curto: u{ranks['best_escape']}")
    print(f"  melhor trailer: u{ranks['best_trailer']}")
    print(f"  melhor progressivo: u{ranks['best_progressive']}")

    print("\nG. Quem mais acompanha visualmente (≤15m do p9)")
    for u in sorted(FOCUS, key=lambda x: -acc[x]["near"]):
        a = acc[u]
        print(f"  u{u}: near={a['near']}/{a['n']} ({a['pct_near']:.0f}%) half/center={a['half_center']}")

    print("\nH. Quem mais vira candidato real de passe (generated/safe)")
    for u in sorted(FOCUS, key=lambda x: -(acc[x]["safe"] * 2 + acc[x]["gen"])):
        a = acc[u]
        print(
            f"  u{u}: gen={a['gen']} safe={a['safe']} sel={a['sel']} "
            f"({a['pct_gen']:.0f}%/{a['pct_safe']:.0f}%)"
        )

    print("\nI. Falhas por distância / marcação")
    for u in FOCUS:
        a = acc[u]
        print(
            f"  u{u}: too_far={a['too_far']} marked={a['marked']} "
            f"med_dist_useful={a['med_useful_dist']:.1f}m"
            if a["med_useful_dist"] is not None
            else f"  u{u}: too_far={a['too_far']} marked={a['marked']}"
        )

    print("\nJ. support_sufficient e presupport skip (u10)")
    skip_ctr = Counter()
    for e in events:
        if e.presupport_skip:
            skip_ctr[e.presupport_skip] += 1
        for m in e.mates.values():
            if m.presupport_skip:
                skip_ctr[m.presupport_skip] += 1
    for reason, n in skip_ctr.most_common(12):
        print(f"  {reason}: {n}")
    suff = skip_ctr.get("support_sufficient", 0)
    print(
        f"  support_sufficient em {suff}/{len(events)} eventos "
        f"({'bloqueia suporte útil' if suff > len(events) * 0.15 else 'impacto moderado'})"
    )

    print("\nK. Diagnóstico principal")
    reject_all: Counter = Counter()
    for u in FOCUS:
        reject_all.update(acc[u]["reject"])
    top_rej = reject_all.most_common(5)
    print(f"  rejection top: {top_rej}")
    formation_lag = sum(1 for e in events if e.event_class == "formation_lag")
    isolated = sum(1 for e in events if e.event_class == "p9_isolated")
    print(f"  formation_lag events: {formation_lag} isolated: {isolated}")
    print(f"  avg teammates within 15m: {statistics.mean(e.snap_within_15 for e in events):.1f}")
    print(f"  avg safe forward options: {statistics.mean(e.snap_safe_fwd for e in events):.1f}")

    print("\nPer-player summary (u7/u8/u10/u11)")
    for u in FOCUS:
        a = acc[u]
        print(
            f"  u{u}: near={a['pct_near']:.0f}% ahead={pct(a.get('ahead',0),a['n'])} "
            f"behind={pct(a.get('behind',0),a['n'])} gen={a['pct_gen']:.0f}% safe={a['pct_safe']:.0f}% "
            f"reject={dict(a['reject'].most_common(3))}"
        )

    print("\nRecomendação final")
    for line in recommend(acc, ranks, events):
        print(f"  - {line}")


def main() -> int:
    parser = argparse.ArgumentParser(description="P9 wing advance companion audit")
    parser.add_argument(
        "roots",
        nargs="*",
        default=[DEFAULT_ROOT],
        help="Batch roots (default: /tmp/pv_debug/batch_runs)",
    )
    args = parser.parse_args()

    match_dirs: list[tuple[str, str]] = []
    for root in args.roots:
        if os.path.isdir(root) and glob.glob(os.path.join(root, "match_*")):
            label = os.path.basename(root.rstrip("/"))
            for md in sorted(glob.glob(os.path.join(root, "match_*"))):
                match_dirs.append((label, md))
        else:
            match_dirs.extend(discover_match_dirs(root))

    # dedupe
    seen: set[str] = set()
    unique: list[tuple[str, str]] = []
    for bl, md in match_dirs:
        if md not in seen:
            seen.add(md)
            unique.append((bl, md))

    all_events: list[WingAdvanceEvent] = []
    batch_labels: list[str] = []
    for bl, md in unique:
        batch_labels.append(bl)
        idx = load_match_index(md, bl)
        all_events.extend(build_events(idx))

    print_report(list(set(batch_labels)), all_events)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
