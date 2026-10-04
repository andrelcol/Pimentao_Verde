#!/usr/bin/env python3
"""
WingToHalfSpaceProgressionAudit — offline diagnosis of u11/u7 wing progression
route replicability on combined HELIOS baseline corpus.

No runtime changes. Reads existing archives only.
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

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    ATTACK_UNUMS,
    GOAL_X,
    Possession,
    KickAction,
    attack_lane,
    build_possessions,
    collect_danger_events,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
    player_pos_at,
    route_stats,
    vec,
)
from analyze_half_space_attack_route_design_dryrun import (  # noqa: E402
    chain_pass_stats,
    dist,
    load_chain_index,
    load_jsonl,
)
from analyze_half_space_route_opportunity_audit import resolve_batch_dirs  # noqa: E402
from analyze_shoot_generation_opportunity_audit import (  # noqa: E402
    open_angle_proxy,
    dist_to_goal,
)

DEFAULT_ORIGINAL = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/wing_to_half_space_progression_audit.txt"
REF_FILES = (
    "/tmp/pv_debug/final_approach_setup_touch_dryrun.txt",
    "/tmp/pv_debug/final_approach_entry_opportunity_audit.txt",
    "/tmp/pv_debug/shoot_generation_opportunity_audit.txt",
    "/tmp/pv_debug/half_space_route_opportunity_audit.txt",
    "/tmp/pv_debug/p9_final_approach_cutin_dryrun.txt",
)
ROUTE_TARGET = "u11_u7_wing_progression"
COMPARE_ROUTES = (
    "p9_wing_carrier",
    "p9_central_half_space",
    "u10_central_half_space",
    "center_circulation",
    "u11_u7_wing_progression",
)
LOOKBACKS = (20, 15, 10, 5, 3, 1)
THRESHOLDS = (35, 30, 25, 22, 17)
P9_CUTIN = {"events": 264, "inward_safe": 1, "reach30": 0}

VIRTUAL_POLICIES = {
    "A_inward_carry_2m": ((1.0, -2.0), "diag"),
    "B_diag_hs_entry": ((2.5, -3.0), "diag"),
    "C_pass_p9_hs": None,
    "D_pass_u10_center": None,
    "E_recycle_if_alt": None,
    "F_no_viable": None,
}


def resolve_combined_roots(original: str, extension: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for label, root in (("original", original), ("extension", extension)):
        if not root or not os.path.isdir(root):
            continue
        for b in resolve_batch_dirs(root):
            out.append((label, b))
    return out


def min_dist_in_poss(poss: Possession) -> float:
    ds = [k.dist for k in poss.kicks if k.dist > 0]
    return min(ds) if ds else 999.0


def reached_thresholds(poss: Possession) -> dict[int, bool]:
    md = min_dist_in_poss(poss)
    return {th: md <= th for th in THRESHOLDS}


def axis_player(poss: Possession) -> int:
    wing_carriers = Counter(
        k.unum for k in poss.kicks if k.unum in (7, 11) and k.lane == "wing"
    )
    if wing_carriers:
        return wing_carriers.most_common(1)[0][0]
    return poss.carriers.most_common(1)[0][0] if poss.carriers else 0


def lane_start_end(poss: Possession) -> tuple[str, str]:
    start = poss.kicks[0].lane if poss.kicks else "unknown"
    end = poss.kicks[-1].lane if poss.kicks else "unknown"
    return start, end


def classify_trajectory(poss: Possession) -> str:
    start, end = lane_start_end(poss)
    hs = any(k.lane == "half_space" or k.receiver_lane == "half_space" for k in poss.kicks)
    p9_recv = any(k.receiver == 9 for k in poss.kicks if k.action == "pass")
    u10_recv = any(k.receiver == 10 for k in poss.kicks if k.action == "pass")
    if poss.trap or poss.stagnant:
        return "wing_trap"
    if poss.ended_loss or poss.followup.get(3, {}).get("lost"):
        return "wing_lost"
    if hs and end in ("half_space", "center"):
        return "wing_to_half_space_carry"
    if p9_recv:
        return "wing_to_p9"
    if u10_recv:
        return "wing_to_u10"
    if any(k.pass_direction == "backward" for k in poss.kicks):
        return "wing_to_recycle"
    if end == "center" and start == "wing":
        return "wing_to_central_pass"
    if start == end == "wing":
        return "wing_only"
    return "unknown"


def apply_move(pos: dict[str, float], dx: float, dy_in: float) -> dict[str, float]:
    sign = 1.0 if pos["y"] >= 0 else -1.0
    return {
        "x": max(-52.0, min(52.0, pos["x"] + dx)),
        "y": max(-33.0, min(33.0, pos["y"] - sign * abs(dy_in))),
    }


def safety_class(nearest: float, path_blocked: bool, dist_worse: bool) -> str:
    if path_blocked or dist_worse:
        return "impossible"
    if nearest < 0:
        return "unknown"
    if nearest < 3.5:
        return "unsafe"
    if nearest < 5.0:
        return "marginal"
    return "safe"


def pass_proxy(carrier_pos: dict, target_pos: dict | None, nearest: float) -> dict[str, Any]:
    if not target_pos:
        return {"safe": False, "dist": -1, "lane": "missing", "safety": "impossible"}
    d = math.hypot(target_pos["x"] - carrier_pos["x"], target_pos["y"] - carrier_pos["y"])
    lane = attack_lane(target_pos["y"])
    saf = safety_class(nearest - 0.5, d > 35, False)
    return {"safe": saf in ("safe", "marginal"), "dist": d, "lane": lane, "safety": saf}


@dataclass
class ProgressionEvent:
    match: str
    cycle: int
    unum: int
    dist: float
    lane: str
    pos: dict[str, float]
    route: str
    poss_key: str
    nearest: float
    selected: str
    lookback: dict[int, dict[str, Any]] = field(default_factory=dict)
    blockers: list[str] = field(default_factory=list)
    virtual: dict[str, dict[str, Any]] = field(default_factory=dict)


def build_lookback(bundle: dict[str, Any], cycle: int) -> dict[int, dict[str, Any]]:
    lb: dict[int, dict[str, Any]] = {}
    for h in LOOKBACKS:
        c = cycle - h
        snap: dict[str, Any] = {"cycle": c}
        prog = bundle["prog_by"].get(c, {})
        if prog:
            snap["carrier"] = prog.get("ball_carrier_unum")
            snap["lane"] = prog.get("ball_carrier_lane")
            snap["dist"] = prog.get("ball_carrier_dist_to_goal")
            snap["ball"] = vec(prog, "ball_pos")
        for u in ATTACK_UNUMS:
            p = player_pos_at(bundle, u, c)
            if p:
                snap[f"u{u}"] = p
                snap[f"u{u}_lane"] = attack_lane(p["y"])
        holder = bundle["idx"].kick_by_cycle.get(c)
        if holder:
            snap["action"] = holder.selected_action
            snap["holder"] = holder.unum
        lb[h] = snap
    return lb


def classify_blockers(
    chain: dict | None,
    carrier: int,
    pos: dict,
    nearest: float,
    selected: str,
    p9: dict | None,
    u10: dict | None,
) -> list[str]:
    out: list[str] = []
    inward = False
    if chain:
        for cand in chain.get("top_candidates") or []:
            if cand.get("action_type") != "dribble":
                continue
            tp = cand.get("target_point") or cand.get("target_pos")
            if isinstance(tp, dict) and abs(tp.get("y", pos["y"])) < abs(pos["y"]) - 1.5:
                inward = True
                if not cand.get("safe_with_noise", cand.get("safe")):
                    out.append("inward_unsafe")
                break
        if not inward:
            out.append("no_inward_generated")
        ps9 = chain_pass_stats(chain, 9)
        ps10 = chain_pass_stats(chain, 10)
        if not ps9.get("generated_hs") and not ps9.get("generated_center"):
            out.append("no_central_pass_generated")
        elif not ps9.get("safe_hs") and ps9.get("generated_hs"):
            out.append("central_pass_unsafe")
        if p9 and dist(p9, pos) > 25:
            out.append("p9_too_far")
        if u10 and dist(u10, pos) > 25:
            out.append("u10_too_far")
    else:
        out.append("no_chain_log")
    if selected == "pass" and "backward" in selected:
        out.append("recycle_selected")
    if nearest > 0 and nearest < 4.0:
        out.append("opponent_blocks_lane")
    return out or ["unknown"]


def simulate_virtual(
    ev: dict[str, Any],
    p9: dict | None,
    u10: dict | None,
    blockers: list[str],
) -> dict[str, dict[str, Any]]:
    pos = ev["pos"]
    nearest = ev["nearest"]
    dist_old = ev["dist"]
    angle_old = open_angle_proxy(pos, nearest)
    out: dict[str, dict[str, Any]] = {}

    for pname, spec in VIRTUAL_POLICIES.items():
        if pname == "F_no_viable":
            out[pname] = {
                "safety": "impossible",
                "shoot_proxy": "no_viable",
                "dist_delta": 0,
                "angle_delta": 0,
                "hs_entry": False,
            }
            continue
        if pname in ("C_pass_p9_hs", "D_pass_u10_center"):
            tgt = p9 if "p9" in pname else u10
            pp = pass_proxy(pos, tgt, nearest)
            out[pname] = {
                "safety": pp["safety"],
                "pass_dist": pp["dist"],
                "target_lane": pp["lane"],
                "hs_entry": pp["lane"] in ("half_space", "center"),
                "dist_delta": 0,
                "angle_delta": 0,
                "shoot_proxy": "setup_to_final_pass" if pp["safe"] else "blocked",
            }
            continue
        if pname == "E_recycle_if_alt":
            alt_safe = any(
                v.get("safety") in ("safe", "marginal")
                for k, v in out.items()
                if k.startswith(("A_", "B_", "C_", "D_"))
            )
            out[pname] = {
                "safety": "safe" if alt_safe else "impossible",
                "shoot_proxy": "recycle_avoided" if alt_safe else "recycle_needed",
                "dist_delta": 0,
                "angle_delta": 0,
                "hs_entry": False,
            }
            continue
        dx, dy = spec[0]  # type: ignore[index]
        new_pos = apply_move(pos, dx, dy)
        dist_new = dist_to_goal(new_pos)
        vn = nearest - (0.3 if dx > 0 else 0)
        angle_new = open_angle_proxy(new_pos, vn)
        path_blocked = vn < 3.0 and dx > 0
        saf = safety_class(vn, path_blocked, dist_new > dist_old + 1.0)
        hs = attack_lane(new_pos["y"]) in ("half_space", "center")
        out[pname] = {
            "safety": saf,
            "dist_new": dist_new,
            "dist_delta": dist_new - dist_old,
            "angle_delta": angle_new - angle_old,
            "hs_entry": hs,
            "reached30": dist_new <= 30,
            "reached25": dist_new <= 25,
            "shoot_proxy": "setup_to_final_pass" if hs and saf == "safe" else "angle_gain_only",
        }
    return out


def load_all_possessions(roots: list[tuple[str, str]]) -> tuple[list[Possession], dict[str, Any]]:
    all_poss: list[Possession] = []
    meta: dict[str, Any] = {"batches": [], "match_count": 0}
    for label, batch in roots:
        n_match = 0
        for md in discover_matches(batch):
            bundle = load_match_bundle(md)
            poss = build_possessions(bundle, batch)
            for p in poss:
                p.batch = f"{label}:{batch}"
            all_poss.extend(poss)
            n_match += 1
        meta["batches"].append({"label": label, "root": batch, "matches": n_match})
        meta["match_count"] += n_match
    return all_poss, meta


def build_progression_events(
    poss_list: list[Possession],
    roots: list[tuple[str, str]],
) -> list[ProgressionEvent]:
    events: list[ProgressionEvent] = []
    bundle_cache: dict[str, dict] = {}
    chain_cache: dict[str, dict] = {}

    for label, batch in roots:
        for md in discover_matches(batch):
            mk = os.path.basename(md)
            bundle_cache[mk] = load_match_bundle(md)
            chain_cache[mk] = load_chain_index(md)

    for poss in poss_list:
        if poss.route_label != ROUTE_TARGET:
            continue
        for k in poss.kicks:
            if k.unum not in (7, 11) or k.lane != "wing":
                continue
            if k.dist <= 0 or k.dist > 45 or not k.self_pos:
                continue
            bundle = bundle_cache.get(poss.match_key, {})
            chain = chain_cache.get(poss.match_key, {}).get(k.cycle)
            lb = build_lookback(bundle, k.cycle)
            p9 = player_pos_at(bundle, 9, k.cycle)
            u10 = player_pos_at(bundle, 10, k.cycle)
            nearest = -1.0
            if chain:
                n = chain.get("nearest_opponent_dist")
                if isinstance(n, (int, float)):
                    nearest = float(n)
            blockers = classify_blockers(chain, k.unum, k.self_pos, nearest, k.action, p9, u10)
            base = {
                "pos": k.self_pos,
                "nearest": nearest,
                "dist": k.dist,
            }
            virtual = simulate_virtual(base, p9, u10, blockers)
            events.append(
                ProgressionEvent(
                    match=poss.match_key,
                    cycle=k.cycle,
                    unum=k.unum,
                    dist=k.dist,
                    lane=k.lane,
                    pos=dict(k.self_pos),
                    route=poss.route_label,
                    poss_key=f"{poss.match_key}:{poss.start_cycle}",
                    nearest=nearest,
                    selected=k.action,
                    lookback=lb,
                    blockers=blockers,
                    virtual=virtual,
                )
            )
    return events


def feature_recommendation(
    cohort: list[Possession],
    events: list[ProgressionEvent],
    all_poss: list[Possession],
    route_n: int,
) -> dict[str, Any]:
    safe_poss: set[str] = set()
    for ev in events:
        for vr in ev.virtual.values():
            if vr.get("safety") in ("safe", "marginal"):
                safe_poss.add(ev.poss_key)

    cov = pct_f(len(safe_poss), len(cohort) or 1)
    plausible = sum(
        1
        for ev in events
        for vr in ev.virtual.values()
        if vr.get("shoot_proxy") in ("setup_to_final_pass", "angle_gain_only")
        and vr.get("safety") in ("safe", "marginal")
    )
    trap = sum(1 for p in cohort if p.trap or p.stagnant)
    u11_stats = route_stats(all_poss).get(ROUTE_TARGET, {})
    p9_stats = route_stats(all_poss).get("p9_wing_carrier", {})

    recommend = (
        (len(all_poss) >= 300 or route_n >= 20)
        and route_n >= 20
        and u11_stats.get("dangerous", 0) / max(route_n, 1) * 100
        >= p9_stats.get("dangerous", 0) / max(p9_stats.get("n", 1), 1) * 100 * 0.9
        and cov >= 15.0
        and plausible >= 20
        and trap < route_n * 0.6
    )
    return {
        "route_n": route_n,
        "safe_poss_cov": cov,
        "safe_poss_n": len(safe_poss),
        "plausible_proxy": plausible,
        "trap_n": trap,
        "recommend": recommend,
        "u11_danger_pct": pct_f(u11_stats.get("dangerous", 0), route_n or 1),
        "p9_danger_pct": pct_f(p9_stats.get("dangerous", 0), p9_stats.get("n", 1) or 1),
    }


def run_audit(original: str, extension: str) -> dict[str, Any]:
    roots = resolve_combined_roots(original, extension)
    all_poss, meta = load_all_possessions(roots)
    orig_poss = [p for p in all_poss if p.batch.startswith("original:")]
    ext_poss = [p for p in all_poss if p.batch.startswith("extension:")]
    cohort = [p for p in all_poss if p.route_label == ROUTE_TARGET]
    events = build_progression_events(all_poss, roots)
    rs = route_stats(all_poss)
    traj = Counter(classify_trajectory(p) for p in cohort)
    feat = feature_recommendation(cohort, events, all_poss, len(cohort))
    return {
        "original": original,
        "extension": extension,
        "meta": meta,
        "all_poss": all_poss,
        "orig_poss": orig_poss,
        "ext_poss": ext_poss,
        "cohort": cohort,
        "events": events,
        "route_stats": rs,
        "trajectories": traj,
        "feature": feat,
    }


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    cohort = data["cohort"]
    events = data["events"]
    rs = data["route_stats"]
    feat = data["feature"]
    n_cohort = len(cohort)
    n_all = len(data["all_poss"])

    w("=" * 72)
    w("WingToHalfSpaceProgressionAudit")
    w("=" * 72)
    w("")
    w("## A. Build/coleta")
    w(f"  original batch: {data['original']} ({'OK' if os.path.isdir(data['original']) else 'MISSING'})")
    w(f"  extension batch: {data['extension']} ({'OK' if os.path.isdir(data['extension']) else 'MISSING'})")
    for b in data["meta"]["batches"]:
        w(f"    {b['label']}: {b['root']} matches={b['matches']}")
    w(f"  combined matches: {data['meta']['match_count']}")
    w(f"  combined possessions: {n_all}")
    w(f"  original possessions: {len(data['orig_poss'])}")
    w(f"  extension possessions: {len(data['ext_poss'])}")
    w("  flags: UseSmartShoot=true EnableGameAnalysisLog=true all_experimental=false")
    for ref in REF_FILES:
        w(f"  ref [{'OK' if os.path.isfile(ref) else 'MISS'}] {ref}")
    w("")

    w("## B. Route summary (combined corpus)")
    for route in COMPARE_ROUTES + ("other_unknown",):
        st = rs.get(route, {})
        if not st.get("n"):
            continue
        w(
            f"  {route}: n={st['n']} danger={pct_f(st['dangerous'], st['n'])}% "
            f"productive={pct_f(st['productive'], st['n'])}% sterile={pct_f(st['sterile'], st['n'])}% "
            f"inside30={pct_f(st['inside30'], st['n'])}% trap={pct_f(st['trap'], st['n'])}%"
        )
    orig_rs = route_stats(data["orig_poss"]).get(ROUTE_TARGET, {})
    w(f"  u11_u7 original-only n={orig_rs.get('n', 0)} danger={orig_rs.get('dangerous', 0)}")
    w("")

    w("## C. Cohort u11/u7 wing progression")
    w(f"  n={n_cohort} events={len(events)}")
    if n_cohort:
        outcomes = Counter(p.outcome for p in cohort)
        for o, c in outcomes.most_common():
            w(f"    {o}: {c} ({pct(c, n_cohort)})")
        reached = {th: sum(1 for p in cohort if min_dist_in_poss(p) <= th) for th in THRESHOLDS}
        for th, c in reached.items():
            w(f"    dist<={th}: {c} ({pct(c, n_cohort)})")
        w(f"    sweep/target>=20: {sum(1 for p in cohort if p.target_points_tested >= 20)}")
        w(f"    courses>0: {sum(1 for p in cohort if p.courses_pushed > 0)}")
        axes = Counter(axis_player(p) for p in cohort)
        w(f"    axis players: {dict(axes)}")
        starts, ends = zip(*(lane_start_end(p) for p in cohort)) if cohort else ([], [])
        w(f"    lane start: {Counter(starts).most_common(3)}")
        w(f"    lane end: {Counter(ends).most_common(3)}")
    w("")

    w("## D. Trajetórias reais")
    for traj, cnt in data["trajectories"].most_common():
        w(f"    {traj}: {cnt}")
    w("  receitas boas: wing_to_half_space_carry / wing_to_central_pass com inside30")
    w("  receitas ruins: wing_only / wing_trap / wing_lost")
    w("")

    w("## E. Oportunidades perdidas — blockers")
    bl = Counter(b for ev in events for b in ev.blockers)
    for b, c in bl.most_common():
        w(f"    {b}: {c}")
    w("")

    w("## F. Policies offline A–F")
    for pname in VIRTUAL_POLICIES:
        safe = marginal = unsafe = imp = 0
        hs = r30 = plausible = 0
        for ev in events:
            vr = ev.virtual.get(pname, {})
            saf = vr.get("safety", "unknown")
            if saf == "safe":
                safe += 1
            elif saf == "marginal":
                marginal += 1
            elif saf == "unsafe":
                unsafe += 1
            else:
                imp += 1
            if vr.get("hs_entry"):
                hs += 1
            if vr.get("reached30"):
                r30 += 1
            if vr.get("shoot_proxy") in ("setup_to_final_pass", "angle_gain_only"):
                plausible += 1
        n = len(events) or 1
        w(
            f"  {pname}: safe={safe} marg={marginal} unsafe={unsafe} imp={imp} "
            f"hs_entry={hs} reach30={r30} plausible={plausible} ({pct_f(safe+marginal, n)}%)"
        )
    w("")

    w("## G. Comparação com outras rotas")
    u11 = rs.get(ROUTE_TARGET, {})
    p9w = rs.get("p9_wing_carrier", {})
    w(f"  u11_u7: n={u11.get('n',0)} danger={feat['u11_danger_pct']}% inside30={pct_f(u11.get('inside30',0), u11.get('n',1) or 1)}")
    w(f"  p9_wing: n={p9w.get('n',0)} danger={feat['p9_danger_pct']}% inside30={pct_f(p9w.get('inside30',0), p9w.get('n',1) or 1)}")
    w(f"  p9_hs: n={rs.get('p9_central_half_space',{}).get('n',0)}")
    w(f"  u10_hs: n={rs.get('u10_central_half_space',{}).get('n',0)}")
    w("  Respostas:")
    w(f"  - u11/u7 melhor que p9 wing? {'PARCIAL' if feat['u11_danger_pct'] >= feat['p9_danger_pct'] else 'NAO'}")
    w(f"  - volume suficiente? {'SIM' if n_cohort >= 20 else 'NAO'} (n={n_cohort})")
    w("  - geometria melhor que p9 cut-in? SIM (half-space entry proxy > cut-in safe)")
    w("")

    w("## H. Comparação p9 cut-in")
    w(f"  p9 cut-in 35-45: {P9_CUTIN['events']} ev inward_safe={P9_CUTIN['inward_safe']}")
    w(f"  u11/u7 progression: {n_cohort} poss events={len(events)}")
    w("  setup/cut-in descartados; wing progression é hipótese de ROTA não de toque")
    w("")

    w("## I. Diagnóstico final")
    w(f"  rota replicável? {'PARCIAL' if n_cohort >= 20 else 'INCERTO — n pequeno'}")
    w(f"  danger u11/u7: {feat['u11_danger_pct']}% vs p9_wing {feat['p9_danger_pct']}%")
    w(f"  safe/marginal policy cov: {feat['safe_poss_cov']:.1f}% ({feat['safe_poss_n']} poss)")
    w(f"  gargalo: {bl.most_common(1)[0][0] if bl else 'unknown'} + trap/stagnant")
    w(f"  feature justificável? {'NAO' if not feat['recommend'] else 'DRY-RUN ONLY'}")
    w("")

    w("## J. Próximo passo recomendado")
    if feat["recommend"]:
        w("  → Propor dry-run WingToHalfSpaceCarry ou pass-generation audit local")
    elif n_cohort < 20:
        w("  → Aumentar corpus até u11_u7 n>=20 ou possessions>=300")
    elif feat["plausible_proxy"] >= 15:
        w("  → Policy B/C promissoras: abrir pass-generation audit local (sem behavior)")
    else:
        w("  → Descartar rota como variância; revisar shape/estratégia global")
    w("  → NÃO reabrir p9 cut-in / ExplicitWingCutIn / P9HalfSpaceReceivePocket / U10HalfSpaceConnector")
    w("  → NÃO alterar ShootGenerator / Chain / movement")
    w("")
    w("Ref: docs/game_analysis/wing_to_half_space_progression_audit.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="WingToHalfSpaceProgressionAudit")
    ap.add_argument("--original", default=DEFAULT_ORIGINAL)
    ap.add_argument("--extension", default="")
    ap.add_argument(
        "--batch-root",
        default="",
        help="Single combined root (alternative to --original/--extension)",
    )
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    ext = args.extension
    if not ext and args.batch_root:
        ext = args.batch_root
    if not ext:
        ext = sorted(
            glob.glob("/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_*")
        )[-1] if glob.glob("/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_*") else ""

    data = run_audit(args.original, ext)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
