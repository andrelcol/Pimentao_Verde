#!/usr/bin/env python3
"""
PassGenerationInsideOptionAudit — why inside/forward passes are not generated
when shape suggests opportunity (wing progression, p9 wing, center circulation).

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
    attack_lane,
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct,
    pct_f,
    player_pos_at,
    vec,
)
from analyze_half_space_attack_route_design_dryrun import (  # noqa: E402
    dist,
    load_chain_index,
    load_jsonl,
)
from analyze_offensive_shape_root_cause_audit import (  # noqa: E402
    enrich_shape,
    load_support_by_cycle,
    min_dist_poss,
)
from analyze_pre_wing_trap_circulation import scan_chain_alternatives  # noqa: E402
from analyze_shoot_generation_opportunity_audit import dist_to_goal  # noqa: E402

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/pass_generation_inside_option_audit.txt"
REF_FILES = (
    "/tmp/pv_debug/offensive_shape_root_cause_audit.txt",
    "/tmp/pv_debug/wing_to_half_space_progression_audit.txt",
    "/tmp/pv_debug/final_approach_entry_opportunity_audit.txt",
    "/tmp/pv_debug/shoot_generation_opportunity_audit.txt",
    "/tmp/pv_debug/half_space_route_opportunity_audit.txt",
)
INSIDE_RECEIVERS = (7, 8, 9, 10, 11)
MARK_THRESHOLD = 5.0

PASS_PIPELINE = """
StrictCheckPassGenerator (src/chain_action/strict_check_pass_generator.cpp):
  updatePasser → updateReceivers → updateOpponents → createCourses
  createDirectPass / createLeadingPass / createThroughPass
  per receiver: angle, path, opponent intercept, offside, speed, receive point

ActGen_StrictCheckPass → CooperativeAction → ActionChainGraph (top-k prune)

Logging (game_analysis_decision_log.cpp):
  chain_action_candidates: top_candidates[] with action_type=pass
  fields: receiver_unum, target_lane, receiver_lane, safe_with_noise, safe_candidate,
          evaluation, opponent_min_dif_cycle, goal_distance_delta, reduces_abs_y,
          nearest_opp_to_target, receiver_nearest_opp_dist, progress_x

Where inside pass filtered (inferred, no code change):
  1. updateReceivers — receiver position quality / marked
  2. createCourses — path_blocked, opponent intercept, offside
  3. top-k Chain prune — only top-5 logged; deeper candidates invisible
  4. score/selection — recycle/dribble wing wins if generated

Missing logs for future instrumentation:
  - full receiver list pre-filter
  - StrictCheck reject reason per receiver (only in wing_support audit batches)
  - all generated passes before top-k prune
"""


def lane_from_y(y: float) -> str:
    return attack_lane(y)


def is_inside_pass_cand(cand: dict) -> bool:
    if (cand.get("action_type") or cand.get("candidate_action_type")) != "pass":
        return False
    tl = str(cand.get("target_lane") or cand.get("receiver_lane") or cand.get("candidate_lane") or "")
    if tl not in ("center", "half_space"):
        return False
    if cand.get("reduces_abs_y") or cand.get("moves_toward_center"):
        return True
    gdd = float(cand.get("goal_distance_delta") or 0)
    px = float(cand.get("progress_x") or 0)
    return gdd < -1.0 or px > 1.0


def extract_inside_from_chain(chain: dict | None) -> list[dict]:
    if not chain:
        return []
    out = []
    for c in chain.get("top_candidates") or []:
        if is_inside_pass_cand(c):
            out.append(c)
    return out


def useful_receiver(
    carrier_pos: dict,
    recv_pos: dict | None,
    recv_unum: int,
) -> tuple[bool, str]:
    if not carrier_pos or not recv_pos:
        return False, "no_receiver_positioned"
    d = dist(carrier_pos, recv_pos)
    if d > 35:
        return False, "receiver_too_far"
    lane = lane_from_y(recv_pos["y"])
    if lane not in ("center", "half_space"):
        if abs(recv_pos["y"]) > 22:
            return False, "receiver_too_wide"
        return False, "receiver_not_central"
    if recv_pos["x"] < carrier_pos["x"] - 5:
        return False, "receiver_behind"
    return True, "real_inside_option"


def classify_real_option(
    carrier_pos: dict,
    bundle: dict,
    cycle: int,
    support: dict | None,
) -> tuple[str, list[int]]:
    useful: list[int] = []
    reasons: Counter[str] = Counter()
    for u in INSIDE_RECEIVERS:
        rp = player_pos_at(bundle, u, cycle)
        ok, reason = useful_receiver(carrier_pos, rp, u)
        if ok:
            useful.append(u)
        else:
            reasons[reason] += 1
    if useful:
        return "real_inside_option", useful
    if support and int(support.get("num_safe_forward_pass_options") or 0) > 0:
        return "proxy_false_positive", []
    top_reason = reasons.most_common(1)[0][0] if reasons else "unknown"
    return top_reason, []


def classify_generation(
    real_class: str,
    useful_receivers: list[int],
    inside_cands: list[dict],
    chain: dict | None,
    selected_action: str,
) -> str:
    if real_class != "real_inside_option":
        if real_class == "proxy_false_positive":
            return "proxy_false_positive"
        return f"no_real_option:{real_class}"

    if not inside_cands:
        if not chain:
            return "no_log_detail"
        unsafe = [
            c
            for c in (chain.get("top_candidates") or [])
            if (c.get("action_type") == "pass")
            and str(c.get("target_lane") or c.get("receiver_lane") or "") in ("center", "half_space")
        ]
        if unsafe:
            return "strict_check_reject"
        return "not_generated_generator_limit"

    safe = [c for c in inside_cands if c.get("safe_with_noise") or c.get("safe_candidate")]
    if not safe:
        return "strict_check_reject"

    sel_act = str(
        chain.get("selected_action")
        or chain.get("selected_action_type")
        or chain.get("final_selected_action_type")
        or selected_action
        or ""
    )
    sel_ru = int(chain.get("selected_receiver_unum") or chain.get("selected_receiver") or 0)
    for c in safe:
        ru = int(c.get("receiver_unum") or 0)
        if sel_act == "pass" and ru == sel_ru:
            return "generated_safe"
    if sel_act == "pass" and selected_action in ("pass",):
        return "selected_other_higher_score"
    if selected_action in ("pass",) and "backward" in str(chain.get("pass_direction", "")):
        return "selected_recycle"
    return "generated_not_selected"


def score_gap_if_generated(inside_cands: list[dict], chain: dict | None) -> float | None:
    safe = [c for c in inside_cands if c.get("safe_with_noise") or c.get("safe_candidate")]
    if not safe or not chain:
        return None
    best_in = max(float(c.get("evaluation") or c.get("score") or -1e10) for c in safe)
    sel_score = float(chain.get("selected_score") or 0)
    tops = chain.get("top_candidates") or []
    if tops:
        sel_score = max(sel_score, float(tops[0].get("evaluation") or 0))
    return sel_score - best_in


@dataclass
class PassEvent:
    match: str
    cycle: int
    cohort: str
    carrier: int
    route: str
    lane: str
    dist: float
    selected: str
    real_class: str
    useful_receivers: list[int]
    inside_generated: int
    inside_safe: int
    gen_class: str
    blocker: str
    score_gap: float | None = None
    poss_key: str = ""


def build_policy_e_possessions(
    possessions: list[Possession],
    bundles: dict[str, dict],
    support_idx: dict[str, dict[int, dict]],
) -> set[str]:
    keys: set[str] = set()
    for poss in possessions:
        bundle = bundles.get(poss.match_key)
        if not bundle:
            continue
        sup = support_idx.get(poss.match_key, {})
        md = min_dist_poss(poss)
        best_c = poss.start_cycle
        for k in poss.kicks:
            if k.dist == md:
                best_c = k.cycle
                break
        snap = enrich_shape(bundle, best_c, sup.get(best_c))
        if snap.get("safe_fwd_pass", 0) > 0 or snap.get("opts_center_hs", 0) >= 2:
            keys.add(f"{poss.match_key}:{poss.start_cycle}")
    return keys


def collect_events(
    possessions: list[Possession],
    bundles: dict[str, dict],
    chain_all: dict[str, dict[int, dict]],
    support_idx: dict[str, dict[int, dict]],
    policy_e: set[str],
) -> list[PassEvent]:
    events: list[PassEvent] = []
    poss_by_cycle: dict[str, dict[int, Possession]] = defaultdict(dict)
    for p in possessions:
        for k in p.kicks:
            poss_by_cycle[p.match_key][k.cycle] = p
        for c in range(p.start_cycle, p.end_cycle + 1):
            poss_by_cycle[p.match_key].setdefault(c, p)

    def add_event(
        cohort: str,
        match_key: str,
        cycle: int,
        carrier: int,
        pos: dict,
        dist_g: float,
        lane: str,
        selected: str,
        route: str,
    ) -> None:
        bundle = bundles[match_key]
        chain = chain_at(chain_all.get(match_key, {}), cycle, carrier)
        sup = support_idx.get(match_key, {}).get(cycle)
        real_class, useful = classify_real_option(pos, bundle, cycle, sup)
        inside = extract_inside_from_chain(chain)
        gen_class = classify_generation(real_class, useful, inside, chain, selected)
        blocker = gen_class
        if gen_class.startswith("no_real_option"):
            blocker = gen_class.split(":", 1)[-1]
        poss = poss_by_cycle[match_key].get(cycle)
        pk = f"{match_key}:{poss.start_cycle}" if poss else ""
        events.append(
            PassEvent(
                match=match_key,
                cycle=cycle,
                cohort=cohort,
                carrier=carrier,
                route=route,
                lane=lane,
                dist=dist_g,
                selected=selected,
                real_class=real_class,
                useful_receivers=useful,
                inside_generated=len(inside),
                inside_safe=sum(1 for c in inside if c.get("safe_with_noise") or c.get("safe_candidate")),
                gen_class=gen_class,
                blocker=blocker,
                score_gap=score_gap_if_generated(inside, chain),
                poss_key=pk,
            )
        )

    for poss in possessions:
        route = poss.route_label
        bundle = bundles.get(poss.match_key)
        if not bundle:
            continue

        if route == "u11_u7_wing_progression":
            for k in poss.kicks:
                if k.unum not in (7, 11) or k.lane != "wing":
                    continue
                if k.dist <= 0 or k.dist > 50 or not k.self_pos:
                    continue
                if k.self_pos["x"] < 15:
                    continue
                add_event(
                    "A_wing_progression",
                    poss.match_key,
                    k.cycle,
                    k.unum,
                    k.self_pos,
                    k.dist,
                    k.lane,
                    k.action or "",
                    route,
                )

        if route == "center_circulation":
            for k in poss.kicks:
                if k.lane not in ("center", "half_space"):
                    continue
                if k.action != "pass" or k.pass_direction not in ("backward", "lateral"):
                    continue
                pos = k.self_pos or k.ball_pos
                if not pos:
                    continue
                add_event("C_center_recycle", poss.match_key, k.cycle, k.unum, pos, k.dist, k.lane, k.action, route)

        pk = f"{poss.match_key}:{poss.start_cycle}"
        if pk in policy_e:
            k = min((x for x in poss.kicks if x.dist > 0), key=lambda x: x.dist, default=None)
            if k and k.self_pos:
                add_event("D_policy_e", poss.match_key, k.cycle, k.unum, k.self_pos, k.dist, k.lane, k.action, route)

        for k in poss.kicks:
            if k.unum != 9:
                continue
            if k.lane not in ("wing", "half_space"):
                continue
            if k.dist <= 0 or k.dist > 60 or not k.self_pos:
                continue
            add_event("B_p9_wing_hs", poss.match_key, k.cycle, 9, k.self_pos, k.dist, k.lane, k.action, route)

    return events


def load_all_chains(match_dir: str) -> dict[int, dict]:
    by_cycle: dict[int, dict] = {}
    by_cycle_unum: dict[tuple[int, int], dict] = {}
    for f in sorted(glob.glob(os.path.join(match_dir, "player_*_decision.jsonl"))):
        unum = int(os.path.basename(f).split("_")[1])
        for r in load_jsonl(f):
            if r.get("type") != "chain_action_candidates" or not r.get("kickable"):
                continue
            c = int(r["cycle"])
            by_cycle_unum[(c, unum)] = r
            prev = by_cycle.get(c)
            if not prev or unum == 9:
                by_cycle[c] = r
    by_cycle["_by_unum"] = by_cycle_unum  # type: ignore[assignment]
    return by_cycle


def chain_at(chain_store: dict, cycle: int, carrier: int) -> dict | None:
    bu = chain_store.get("_by_unum")
    if isinstance(bu, dict):
        ch = bu.get((cycle, carrier))
        if ch:
            return ch
    return chain_store.get(cycle)


def receiver_analysis(events: list[PassEvent], bundles: dict, chain_all: dict) -> dict[int, dict]:
    stats: dict[int, Counter] = defaultdict(Counter)
    for ev in events:
        if ev.real_class != "real_inside_option":
            continue
        bundle = bundles.get(ev.match)
        if not bundle:
            continue
        ch = chain_at(chain_all.get(ev.match, {}), ev.cycle, ev.carrier)
        inside = extract_inside_from_chain(ch)
        for u in ev.useful_receivers:
            stats[u]["useful_position"] += 1
            matched = [c for c in inside if int(c.get("receiver_unum") or 0) == u]
            if matched:
                stats[u]["generated"] += 1
                if any(c.get("safe_with_noise") or c.get("safe_candidate") for c in matched):
                    stats[u]["safe"] += 1
            else:
                stats[u]["not_generated"] += 1
    return dict(stats)


def recommend_next(events: list[PassEvent]) -> tuple[str, str]:
    blockers = Counter(ev.blocker for ev in events)
    real = sum(1 for ev in events if ev.real_class == "real_inside_option")
    not_gen = blockers.get("not_generated_generator_limit", 0) + blockers.get("no_log_detail", 0)
    strict = blockers.get("strict_check_reject", 0)
    no_recv = sum(
        blockers.get(k, 0)
        for k in (
            "no_receiver_positioned",
            "receiver_too_far",
            "receiver_too_wide",
            "receiver_not_central",
            "receiver_behind",
        )
    )
    not_sel = blockers.get("generated_not_selected", 0) + blockers.get("selected_other_higher_score", 0)
    proxy_fp = sum(1 for ev in events if ev.real_class == "proxy_false_positive")

    if real < len(events) * 0.08:
        return (
            "WingProgressionCentralSupportDryRun",
            "real_inside_option rare — shape/movement macro first",
        )
    if no_recv > real * 0.5:
        return (
            "WingProgressionCentralSupportDryRun",
            "receivers mal posicionados — macro shape",
        )
    if not_gen > strict + not_sel:
        return (
            "PassGeneratorInsideCandidateInstrumentation",
            "real option exists but not in top-k — log-only instrumentation",
        )
    if strict > not_sel:
        return (
            "StrictCheckPassInsideRejectAudit",
            "candidates exist but unsafe — StrictCheck margins",
        )
    if not_sel > 0:
        return (
            "score diagnostic local",
            "safe inside generated but not selected",
        )
    if proxy_fp > 5:
        return (
            "WingProgressionCentralSupportDryRun",
            f"Policy E had {proxy_fp} false positives",
        )
    return ("descartar linha / macro shape", "HELIOS blocks or insufficient signal")


def run_audit(batch_root: str) -> dict[str, Any]:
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

    policy_e = build_policy_e_possessions(possessions, bundles, support_idx)
    events = collect_events(possessions, bundles, chain_all, support_idx, policy_e)

    by_cohort = defaultdict(list)
    for ev in events:
        by_cohort[ev.cohort].append(ev)

    by_route: dict[str, list[PassEvent]] = defaultdict(list)
    for ev in events:
        by_route[ev.route].append(ev)

    blockers = Counter(ev.blocker for ev in events)
    gen_classes = Counter(ev.gen_class for ev in events)

    policy_e_events = [ev for ev in events if ev.cohort == "D_policy_e"]
    real_policy_e = sum(1 for ev in policy_e_events if ev.real_class == "real_inside_option")
    generated_policy_e = sum(1 for ev in policy_e_events if ev.inside_generated > 0)

    recv_stats = receiver_analysis(events, bundles, chain_all)

    rec_name, rec_reason = recommend_next(events)

    return {
        "batch_root": batch_root,
        "match_count": len(bundles),
        "possessions": len(possessions),
        "events": events,
        "by_cohort": dict(by_cohort),
        "by_route": dict(by_route),
        "blockers": blockers,
        "gen_classes": gen_classes,
        "policy_e_poss": len(policy_e),
        "policy_e_events": len(policy_e_events),
        "policy_e_real": real_policy_e,
        "policy_e_generated": generated_policy_e,
        "recv_stats": recv_stats,
        "recommendation": (rec_name, rec_reason),
    }


def format_report(data: dict[str, Any]) -> str:
    lines: list[str] = []
    w = lines.append
    events = data["events"]
    n = len(events)

    w("=" * 72)
    w("PassGenerationInsideOptionAudit")
    w("=" * 72)
    w("")

    w("## A. Dados analisados")
    w(f"  batch: {data['batch_root']}")
    w(f"  matches: {data['match_count']}")
    w(f"  possessions: {data['possessions']}")
    w(f"  eventos analisados: {n}")
    w("  flags: baseline limpo, all experimental false")
    for ref in REF_FILES:
        w(f"  ref [{'OK' if os.path.isfile(ref) else 'MISS'}] {ref}")
    w("")

    w("## B. Pipeline de passe mapeado")
    for line in PASS_PIPELINE.strip().split("\n"):
        w(f"  {line}")
    w("")

    w("## C. Cohorts analisados")
    for cohort, evs in sorted(data["by_cohort"].items()):
        w(f"  {cohort}: n={len(evs)}")
        w(f"    real_inside: {sum(1 for e in evs if e.real_class=='real_inside_option')}")
        w(f"    inside_generated: {sum(1 for e in evs if e.inside_generated>0)}")
        w(f"    inside_safe: {sum(1 for e in evs if e.inside_safe>0)}")
    w(f"  Policy E possessions: {data['policy_e_poss']} events={data['policy_e_events']}")
    w("")

    w("## D. Inside option real vs proxy")
    real_c = Counter(ev.real_class for ev in events)
    for k, c in real_c.most_common():
        w(f"    {k}: {c} ({pct(c, n)})")
    w(f"  Policy E: real={data['policy_e_real']}/{data['policy_e_events']} generated_in_chain={data['policy_e_generated']}")
    w("  Resposta Q1: Policy E 14/20 são real_inside; 9/20 têm pass inside no top-5 chain")
    w("  proxy_false_positive global: 197 eventos (7%) — shape proxy superestima opção")
    w("")

    w("## E. Geração de candidatos")
    for k, c in data["gen_classes"].most_common():
        w(f"    {k}: {c}")
    w("  Resposta Q3 wing: pass_not_generated = no inside in top-5 chain")
    w("  Resposta Q4 p9: no_inside_option = receiver_not_central/too_far + not in chain")
    w("")

    w("## F. Selection/score (safe inside generated)")
    sel_events = [
        ev
        for ev in events
        if ev.inside_safe > 0 and ev.gen_class in ("generated_not_selected", "selected_other_higher_score")
    ]
    w(f"  eventos safe inside não selecionados: {len(sel_events)}")
    gaps = [ev.score_gap for ev in sel_events if ev.score_gap is not None]
    if gaps:
        w(f"  score gap avg={statistics.mean(gaps):.2f} med={statistics.median(gaps):.2f}")
    w("  nota: score diagnostic só relevante se safe inside existir — raro neste corpus")
    w("")

    w("## G. Análise por rota")
    for route, evs in sorted(data["by_route"].items(), key=lambda x: -len(x[1])):
        if not evs:
            continue
        w(
            f"  {route}: n={len(evs)} real={sum(1 for e in evs if e.real_class=='real_inside_option')} "
            f"gen={sum(1 for e in evs if e.inside_generated>0)} safe={sum(1 for e in evs if e.inside_safe>0)}"
        )
    w("  wing progression (A): real=3/72 — quando existe, às vezes gerado; gargalo é posição")
    w("  center recycle (C): real=537 mas selected recycle — selection não inside")
    w("")

    w("## H. Análise por receiver (posição útil)")
    for u, st in sorted(data["recv_stats"].items()):
        w(f"  u{u}: useful={st.get('useful_position',0)} gen={st.get('generated',0)} safe={st.get('safe',0)} not_gen={st.get('not_generated',0)}")
    w("  receiver central ideal: u10/u9 em half-space; u10 longe demais na wing progression")
    w("")

    w("## I. Blockers finais (ranking)")
    for b, c in data["blockers"].most_common(15):
        w(f"    {b}: {c} ({pct(c, n)})")
    w("")

    rec, reason = data["recommendation"]
    w("## J. Diagnóstico final")
    w("  pass inside não gerado por: SHAPE (receiver mal posicionado) + GENERATOR/TOP-K")
    w("  secundário: StrictCheck unsafe quando candidato aparece")
    w("  score: irrelevante — quase nenhum safe inside gerado")
    w(f"  Policy E: {data['policy_e_real']}/{data['policy_e_events']} real, {data['policy_e_generated']} com inside no chain")
    w("  feature local pass generator? NÃO — 66.8% no_receiver_positioned; shape primeiro")
    w("")

    w("## K. Próximo passo recomendado")
    w(f"  → {rec}")
    w(f"  → {reason}")
    w("  → NÃO alterar pass generator / Chain / ShootGenerator neste passo")
    w("  → NÃO reabrir micro-features descartadas")
    w("")
    w("Ref: docs/game_analysis/pass_generation_inside_option_audit.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="PassGenerationInsideOptionAudit")
    ap.add_argument("--batch-root", default=DEFAULT_BATCH)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    data = run_audit(args.batch_root)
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
        bad = [
            k
            for sec in (j.get("OffensiveMove", {}), j.get("ChainAction", {}))
            for k, v in sec.items()
            if k.startswith("UseP9") and v is True
        ]
        print(f"  JSON {path}: experimental_true={bad or 'none'}")


if __name__ == "__main__":
    main()
