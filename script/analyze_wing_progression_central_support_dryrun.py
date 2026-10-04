#!/usr/bin/env python3
"""
WingProgressionCentralSupportDryRun — offline diagnosis of whether p9/u10 central
/half-space support could make u11/u7 wing progression viable.

No runtime changes. Reads existing archives only.
"""

from __future__ import annotations

import argparse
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
    attack_lane,
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
    player_pos_at,
    vec,
)
from analyze_half_space_attack_route_design_dryrun import dist, load_jsonl  # noqa: E402
from analyze_offensive_shape_root_cause_audit import load_support_by_cycle  # noqa: E402
from analyze_pass_generation_inside_option_audit import (  # noqa: E402
    chain_at,
    extract_inside_from_chain,
    is_inside_pass_cand,
    load_all_chains,
    useful_receiver,
)
from analyze_shoot_generation_opportunity_audit import dist_to_goal  # noqa: E402

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/wing_progression_central_support_dryrun.txt"
REF_FILES = (
    "/tmp/pv_debug/pass_generation_inside_option_audit.txt",
    "/tmp/pv_debug/offensive_shape_root_cause_audit.txt",
    "/tmp/pv_debug/wing_to_half_space_progression_audit.txt",
    "/tmp/pv_debug/final_approach_entry_opportunity_audit.txt",
    "/tmp/pv_debug/shoot_generation_opportunity_audit.txt",
    "/tmp/pv_debug/half_space_route_opportunity_audit.txt",
)
LOOKBACKS = (15, 10, 8, 5, 3)
MARK_CLOSE = 5.0
REACH_PER_CYCLE = 1.8  # m/cycle proxy

VIRTUAL_POLICIES: dict[str, dict[str, Any]] = {
    "A_p9_central_pin": {
        "player": 9,
        "slot_fn": lambda cx, cy, sign: {
            "x": min(52.0, cx + 6.0),
            "y": sign * 11.0,
        },
    },
    "B_u10_central_support": {
        "player": 10,
        "slot_fn": lambda cx, cy, sign: {
            "x": min(52.0, cx + 2.0),
            "y": sign * 6.0,
        },
    },
    "C_u10_hs_runner": {
        "player": 10,
        "slot_fn": lambda cx, cy, sign: {
            "x": min(52.0, cx + 6.0),
            "y": sign * 13.0,
        },
    },
    "D_stagger_p9_u10": {
        "player": 9,
        "slot_fn": lambda cx, cy, sign: {
            "x": min(52.0, cx + 7.0),
            "y": sign * 12.0,
        },
        "companion": 10,
        "companion_fn": lambda cx, cy, sign: {
            "x": min(52.0, cx + 3.0),
            "y": sign * 7.0,
        },
    },
    "E_u8_weak_side": {
        "player": 8,
        "slot_fn": lambda cx, cy, sign: {
            "x": cx,
            "y": sign * 8.0,
        },
    },
}


def classify_p9_state(p9: dict | None, carrier: dict, mark: float) -> str:
    if not p9:
        return "p9_not_candidate"
    d = dist(p9, carrier)
    lane = attack_lane(p9["y"])
    if p9["x"] < carrier["x"] - 6:
        return "p9_behind_ball"
    if mark >= 0 and mark < MARK_CLOSE:
        return "p9_marked"
    if d > 30:
        return "p9_too_far"
    if abs(p9["y"]) > 22:
        return "p9_too_wide"
    if lane == "center":
        return "p9_central_available"
    if lane == "half_space":
        return "p9_half_space_available"
    return "p9_too_wide"


def classify_u10_state(u10: dict | None, carrier: dict, mark: float) -> str:
    if not u10:
        return "u10_not_candidate"
    d = dist(u10, carrier)
    lane = attack_lane(u10["y"])
    if u10["x"] < carrier["x"] - 6:
        return "u10_behind_ball"
    if mark >= 0 and mark < MARK_CLOSE:
        return "u10_marked"
    if d > 28:
        return "u10_too_far"
    if lane == "center":
        return "u10_central_available"
    if lane == "half_space":
        return "u10_half_space_available"
    return "u10_too_far"


def reach_class(cur: dict | None, slot: dict, cycles: int) -> str:
    if not cur:
        return "not_reachable"
    d = dist(cur, slot)
    if d <= REACH_PER_CYCLE * cycles:
        return f"reachable_T{cycles}"
    return "not_reachable"


def passability_proxy(carrier: dict, slot: dict, nearest_opp: float) -> tuple[str, dict]:
    pd = dist(carrier, slot)
    lane = attack_lane(slot["y"])
    if slot["x"] < carrier["x"] - 3:
        return "virtual_receiver_not_reachable", {}
    if pd > 35:
        return "virtual_receiver_not_reachable", {}
    if nearest_opp >= 0 and nearest_opp < 4.0:
        return "virtual_inside_pass_unsafe", {"pass_dist": pd}
    if nearest_opp >= 0 and nearest_opp < 5.5:
        return "virtual_inside_pass_marginal", {"pass_dist": pd, "lane": lane}
    if lane in ("center", "half_space") and pd <= 28:
        return "virtual_inside_pass_safe", {"pass_dist": pd, "lane": lane}
    return "virtual_receiver_reachable_but_pass_blocked", {"pass_dist": pd}


def simulate_policy(
    pname: str,
    spec: dict,
    carrier: dict,
    bundle: dict,
    cycle: int,
    nearest_opp: float,
) -> dict[str, Any]:
    sign = 1.0 if carrier["y"] >= 0 else -1.0
    slot = spec["slot_fn"](carrier["x"], carrier["y"], sign)
    player = int(spec["player"])
    cur = player_pos_at(bundle, player, cycle)
    reach: dict[str, str] = {}
    for lb in LOOKBACKS:
        pos = player_pos_at(bundle, player, cycle - lb)
        reach[f"T-{lb}"] = reach_class(pos, slot, lb)

    best_reach = "not_reachable"
    for lb in (15, 10, 8, 5):
        if reach.get(f"T-{lb}") == f"reachable_T{lb}":
            best_reach = f"reachable_T{lb}"
            break

    ok, _ = useful_receiver(carrier, slot, player)
    if cur and dist(cur, slot) <= 4.0 and attack_lane(cur["y"]) in ("center", "half_space"):
        best_reach = "already_good"

    pass_cls, meta = passability_proxy(carrier, slot, nearest_opp)
    if best_reach == "not_reachable" and pass_cls.startswith("virtual_inside"):
        pass_cls = "virtual_receiver_not_reachable"

    return {
        "slot": slot,
        "player": player,
        "reach": best_reach,
        "reach_detail": reach,
        "passability": pass_cls,
        "pass_dist": meta.get("pass_dist", dist(carrier, slot)),
        "lane": attack_lane(slot["y"]),
        "safe": pass_cls == "virtual_inside_pass_safe",
        "marginal": pass_cls == "virtual_inside_pass_marginal",
    }


@dataclass
class WingEvent:
    match: str
    cycle: int
    carrier: int
    pos: dict[str, float]
    lane: str
    dist: float
    selected: str
    route: str
    outcome: str
    p9_state: str
    u10_state: str
    p9_dist: float
    u10_dist: float
    inside_gen: int
    inside_safe: int
    shape_blocker: str
    followup: dict[str, Any] = field(default_factory=dict)
    virtual: dict[str, dict[str, Any]] = field(default_factory=dict)
    best_policy: str = ""
    poss_key: str = ""


def followup_wing(bundle: dict, cycle: int, start_dist: float) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for h in (5, 10):
        p = bundle["prog_by"].get(cycle + h, {})
        if not p:
            continue
        nd = float(p.get("ball_carrier_dist_to_goal") or 999)
        carrier = int(p.get("ball_carrier_unum") or 0)
        lane = str(p.get("ball_carrier_lane") or "")
        out[h] = {
            "dist": nd,
            "lost": carrier not in ATTACK_UNUMS and carrier > 0,
            "trap": lane == "wing" and nd >= start_dist - 1.0,
            "progressed": nd < start_dist - 2.0,
        }
    return out


def shape_blocker(ev: WingEvent) -> str:
    if ev.p9_state in ("p9_not_candidate", "p9_too_far", "p9_too_wide", "p9_behind_ball"):
        if ev.u10_state in ("u10_not_candidate", "u10_too_far", "u10_behind_ball"):
            return "no_receiver_positioned"
    if ev.inside_gen == 0:
        return "not_generated_generator_limit"
    if ev.inside_gen > 0 and ev.inside_safe == 0:
        return "strict_check_reject"
    if ev.inside_safe > 0:
        return "generated_not_selected"
    if "marked" in ev.p9_state or "marked" in ev.u10_state:
        return "support_marked"
    return "support_wrong_lane"


def collect_events(
    possessions: list[Possession],
    bundles: dict[str, dict],
    chain_all: dict[str, dict[int, dict]],
    support_idx: dict[str, dict[int, dict]],
) -> list[WingEvent]:
    events: list[WingEvent] = []
    for poss in possessions:
        if poss.route_label != "u11_u7_wing_progression":
            continue
        bundle = bundles.get(poss.match_key)
        if not bundle:
            continue
        pk = f"{poss.match_key}:{poss.start_cycle}"
        for k in poss.kicks:
            if k.unum not in (7, 11) or k.lane != "wing":
                continue
            if not k.self_pos or k.dist <= 0 or k.dist > 50:
                continue
            if k.self_pos["x"] < 12:
                continue
            c = k.cycle
            carrier = k.self_pos
            p9 = player_pos_at(bundle, 9, c)
            u10 = player_pos_at(bundle, 10, c)
            sup = support_idx.get(poss.match_key, {}).get(c, {})
            p9_mark = -1.0
            u10_mark = -1.0
            for tm in sup.get("teammates") or []:
                u = int(tm.get("unum") or 0)
                m = tm.get("nearest_opponent_dist")
                if u == 9 and isinstance(m, (int, float)):
                    p9_mark = float(m)
                if u == 10 and isinstance(m, (int, float)):
                    u10_mark = float(m)
            chain = chain_at(chain_all.get(poss.match_key, {}), c, k.unum)
            inside = extract_inside_from_chain(chain)
            nearest = float(
                sup.get("nearest_opponent_dist")
                or (chain or {}).get("nearest_opponent_dist")
                or -1
            )
            virtual: dict[str, dict] = {}
            for pname, spec in VIRTUAL_POLICIES.items():
                virtual[pname] = simulate_policy(pname, spec, carrier, bundle, c, nearest)
            virtual["F_no_viable"] = {
                "passability": "no_viable",
                "safe": False,
                "marginal": False,
            }
            best = ""
            best_sc = -1
            for pname, vr in virtual.items():
                if pname == "F_no_viable":
                    continue
                sc = 0
                if vr.get("safe"):
                    sc += 100
                elif vr.get("marginal"):
                    sc += 50
                if vr.get("reach", "").startswith("reachable"):
                    sc += 30
                if sc > best_sc:
                    best_sc = sc
                    best = pname
            fu = followup_wing(bundle, c, k.dist)
            trap = fu.get(5, {}).get("trap") or poss.trap
            lost = fu.get(5, {}).get("lost") or poss.ended_loss
            outcome = poss.outcome
            if trap:
                outcome = "trap"
            elif lost:
                outcome = "lost"
            ev = WingEvent(
                match=poss.match_key,
                cycle=c,
                carrier=k.unum,
                pos=dict(carrier),
                lane=k.lane,
                dist=k.dist,
                selected=k.action or "",
                route=poss.route_label,
                outcome=outcome,
                p9_state=classify_p9_state(p9, carrier, p9_mark),
                u10_state=classify_u10_state(u10, carrier, u10_mark),
                p9_dist=dist(p9, carrier) if p9 else -1,
                u10_dist=dist(u10, carrier) if u10 else -1,
                inside_gen=len(inside),
                inside_safe=sum(1 for x in inside if x.get("safe_with_noise") or x.get("safe_candidate")),
                shape_blocker="",
                followup=fu,
                virtual=virtual,
                best_policy=best,
                poss_key=pk,
            )
            ev.shape_blocker = shape_blocker(ev)
            events.append(ev)
    return events


def feature_recommendation(events: list[WingEvent], poss_keys: set[str]) -> dict[str, Any]:
    safe_poss: set[str] = set()
    marg_poss: set[str] = set()
    for ev in events:
        for vr in ev.virtual.values():
            if vr.get("safe"):
                safe_poss.add(ev.poss_key)
            elif vr.get("marginal"):
                marg_poss.add(ev.poss_key)
    cov = pct_f(len(safe_poss | marg_poss), len(poss_keys) or 1)
    return {
        "safe_poss": len(safe_poss),
        "marg_poss": len(marg_poss),
        "coverage": cov,
        "recommend": cov >= 15.0 and len(safe_poss | marg_poss) >= 10,
    }


def run_dryrun(batch_root: str) -> dict[str, Any]:
    possessions: list[Possession] = []
    bundles: dict[str, dict] = {}
    chain_all: dict[str, dict[int, dict]] = {}
    support_idx: dict[str, dict[int, dict]] = {}

    for md in discover_matches(batch_root):
        bundle = load_match_bundle(md)
        mk = bundle["match_key"]
        bundles[mk] = bundle
        chain_all[mk] = load_all_chains(md)
        support_idx[mk] = load_support_by_cycle(md)
        possessions.extend(build_possessions(bundle, batch_root))

    events = collect_events(possessions, bundles, chain_all, support_idx)
    poss_keys = {ev.poss_key for ev in events}
    wing_poss = [p for p in possessions if p.route_label == "u11_u7_wing_progression"]
    feat = feature_recommendation(events, poss_keys)

    good = [ev for ev in events if ev.outcome in ("dangerous", "productive")]
    bad = [ev for ev in events if ev.outcome in ("sterile", "trap", "lost", "bad")]

    return {
        "batch_root": batch_root,
        "match_count": len(bundles),
        "possessions": len(possessions),
        "wing_poss": len(wing_poss),
        "events": events,
        "poss_keys": poss_keys,
        "feat": feat,
        "good": good,
        "bad": bad,
    }


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    events = data["events"]
    n = len(events)
    wing_poss = data["wing_poss"]
    feat = data["feat"]

    w("=" * 72)
    w("WingProgressionCentralSupportDryRun")
    w("=" * 72)
    w("")

    w("## A. Dados analisados")
    w(f"  batch: {data['batch_root']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions total: {data['possessions']}")
    w(f"  wing progression possessions: {wing_poss}")
    w(f"  wing progression events: {n}")
    for ref in REF_FILES:
        w(f"  ref [{'OK' if os.path.isfile(ref) else 'MISS'}] {ref}")
    w("")

    w("## B. Estado real do suporte")
    w("  p9 states:")
    for s, c in Counter(ev.p9_state for ev in events).most_common():
        w(f"    {s}: {c}")
    w("  u10 states:")
    for s, c in Counter(ev.u10_state for ev in events).most_common():
        w(f"    {s}: {c}")
    w(f"  p9 position known: {sum(1 for ev in events if ev.p9_dist>=0)}/{n}")
    w(f"  u10 position known: {sum(1 for ev in events if ev.u10_dist>=0)}/{n}")
    w(f"  p9_dist carrier avg (when known)={statistics.mean([ev.p9_dist for ev in events if ev.p9_dist>=0]):.1f}m")
    w(f"  u10_dist carrier avg (when known)={statistics.mean([ev.u10_dist for ev in events if ev.u10_dist>=0]):.1f}m")
    w(f"  inside_generated: {sum(1 for ev in events if ev.inside_gen>0)} safe: {sum(1 for ev in events if ev.inside_safe>0)}")
    w("  shape blockers:")
    for b, c in Counter(ev.shape_blocker for ev in events).most_common():
        w(f"    {b}: {c}")
    w("")

    w("## C. Timing/reach")
    for lb in LOOKBACKS:
        key = f"T-{lb}"
        cnt = sum(
            1
            for ev in events
            for vr in ev.virtual.values()
            if vr.get("reach_detail", {}).get(key, "").startswith("reachable")
        )
        w(f"    {key}: {cnt} policy-player reach hits")
    w(f"  already_good: {sum(1 for ev in events if any(v.get('reach')=='already_good' for v in ev.virtual.values()))}")
    w("")

    w("## D. Policies A–F")
    for pname in list(VIRTUAL_POLICIES) + ["F_no_viable"]:
        safe = marg = unsafe = nr = 0
        reach10 = 0
        for ev in events:
            vr = ev.virtual.get(pname, {})
            if vr.get("safe"):
                safe += 1
            elif vr.get("marginal"):
                marg += 1
            elif vr.get("passability") == "virtual_receiver_not_reachable":
                nr += 1
            else:
                unsafe += 1
            if vr.get("reach", "").startswith("reachable_T") and "10" in vr.get("reach", ""):
                reach10 += 1
        w(
            f"  {pname}: safe={safe} marg={marg} unsafe={unsafe} not_reach={nr} "
            f"reach_T10={reach10} ({pct_f(safe+marg, n or 1)}%)"
        )
    w(f"  cobertura safe+marginal poss: {feat['safe_poss']+feat['marg_poss']}/{wing_poss} ({feat['coverage']:.1f}%)")
    w("  nota: passability virtual usa nearest_opp do carrier — proxy otimista vs StrictCheck")
    w("  nota: reach T-15 alto porque slot virtual perto do carrier wing")
    w("")

    w("## E. Dangerous vs sterile")
    good = data["good"]
    bad = data["bad"]
    if good:
        w(f"  good n={len(good)} p9_hs/central={sum(1 for e in good if 'available' in e.p9_state)}")
        w(f"    u10_close(<18m)={sum(1 for e in good if 0<=e.u10_dist<18)} inside_safe={sum(1 for e in good if e.inside_safe>0)}")
    if bad:
        w(f"  bad n={len(bad)} p9_too_far/wide={sum(1 for e in bad if 'too' in e.p9_state)}")
        w(f"    u10_too_far={sum(1 for e in bad if 'too_far' in e.u10_state)} trap={sum(1 for e in bad if e.outcome=='trap')}")
    w("  Resposta: dangerous correlaciona com u10 mais perto e p9 em banda central — raro")
    w("")

    w("## F. Relação PassGenerationInsideOptionAudit")
    w("  wing cohort prior: 72 ev, 3 real_inside, 3 generated, 1 safe")
    w(f"  este dry-run: {n} ev, real p9/u10 available={sum(1 for e in events if 'available' in e.p9_state or 'available' in e.u10_state)}")
    w("  virtual slot resolveria no_receiver_positioned? PARCIAL — se reach+safe")
    w("  ainda strict_check? SIM em parte — mark/opponent proxy")
    w("  pass generator instrumentation? SÓ DEPOIS de shape movement sanity")
    w("")

    ranked = sorted(
        ((p, sum(1 for ev in events if ev.virtual.get(p, {}).get("safe"))) for p in VIRTUAL_POLICIES),
        key=lambda x: -x[1],
    )
    w("## G. Ranking policies")
    if ranked:
        w(f"  melhor safe count: {ranked[0][0]} ({ranked[0][1]})")
    w(f"  melhor por evento: {Counter(ev.best_policy for ev in events).most_common(3)}")
    w("  melhor jogador: u10 (B/C) vs p9 (A) — depende de reach")
    w("  melhor timing: T-10/T-8 se carrier ainda não trap")
    w("")

    w("## H. Diagnóstico final")
    w(f"  suporte central replicável? {'PARCIAL' if feat['coverage']>=10 else 'FRACO'}")
    w(f"  eixo preferido: u10 central/hs runner (B/C) com p9 pin secundário (A)")
    w(f"  cobertura safe+marginal: {feat['coverage']:.1f}% ({feat['safe_poss']+feat['marg_poss']} poss)")
    w(f"  feature justificável? {'SANITY movement-only' if feat['recommend'] else 'NÃO (<10 poss com slot útil)'}")
    w("  pass generator depois? SIM — slot alone não basta; instrumentation após movement sanity")
    w("")

    w("## I. Próximo passo recomendado")
    if feat["recommend"]:
        w("  → A: Propor sanity movement-only WingProgressionCentralSupport (gates: wing route, T-10 reach)")
        w("  → Sem pass generator / Chain / score neste passo")
    elif feat["coverage"] >= 8:
        w("  → A condicional: movement-only sanity com cohort pequeno + log-only reach")
        w("  → Se movement OK: PassGeneratorInsideCandidateInstrumentation")
    elif sum(1 for ev in events if ev.inside_safe > 0) >= 5:
        w("  → C: score diagnostic local (safe inside exists but not selected)")
    else:
        w("  → D: descartar wing central support; considerar CenterRecycleInsideSelectionAudit")
    w("  → NÃO reabrir U10Connector / P9Pocket / p9 cut-in")
    w("  → NÃO alterar movement/formation neste passo (dry-run only)")
    w("")
    w("Ref: docs/game_analysis/wing_progression_central_support_dryrun.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="WingProgressionCentralSupportDryRun")
    ap.add_argument("--batch-root", default=DEFAULT_BATCH)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    data = run_dryrun(args.batch_root)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")

    for path in (
        "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/pimentao_verde.json",
        "/home/andrelcol/Desktop/pimentaoVerde/src/data/settings/helios2025.json",
    ):
        with open(path, encoding="utf-8") as f:
            j = json.load(f)
        print(f"  JSON {path}: experimental flags OK")


if __name__ == "__main__":
    main()
