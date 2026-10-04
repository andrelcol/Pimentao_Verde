#!/usr/bin/env python3
"""Analyze inside30 shoot blockers; prefers target_block_details when present."""

from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter, defaultdict
from statistics import mean

DEFAULT_BATCHES = [
    (
        "collect_20260527",
        "/tmp/pv_debug/batch_runs/inside30_blocker_collect_20260527",
    ),
]


def load_jsonl(path):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def match_dirs(root):
    out = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        if os.path.isfile(os.path.join(md, "match_meta.jsonl")):
            out.append(md)
            continue
        for sub in glob.glob(os.path.join(md, "match_*")):
            if os.path.isfile(os.path.join(sub, "match_meta.jsonl")):
                out.append(sub)
    return out


def dedupe_kf(rows):
    best = {}
    for r in rows:
        if r.get("type") != "shoot_generator_summary" or not (
            r.get("kickable") and r.get("final_third")
        ):
            continue
        key = (r.get("_match"), r.get("cycle"), r.get("unum"))
        score = (
            1 if isinstance(r.get("target_block_details"), list) and r["target_block_details"] else 0,
            1 if r.get("gate_failed") == "none" else 0,
            int(r.get("target_points_tested") or 0),
            int(r.get("courses_pushed") or 0),
        )
        if key not in best or score > best[key][0]:
            best[key] = (score, r)
    return [v[1] for v in best.values()]


def load_decision_index(md):
    idx = {}
    for f in glob.glob(md + "/player_*_decision.jsonl"):
        for r in load_jsonl(f):
            if r.get("type") == "kick_decision" and r.get("kickable"):
                idx[(int(r.get("cycle", -1)), int(r.get("unum", -1)))] = r
            elif r.get("type") == "chain_action_candidates" and r.get("kickable"):
                idx[(int(r.get("cycle", -1)), int(r.get("unum", -1)), "chain")] = r
    return idx


def carrier_lane_from_y(y):
    if y is None:
        return "unknown"
    ay = abs(float(y))
    if ay < 10:
        return "center"
    if ay < 20:
        return "half_space"
    return "wing"


def target_height_band(y) -> str:
    if y is None:
        return "unknown"
    ay = abs(float(y))
    if ay <= 1.5:
        return "centro"
    if ay < 6.0:
        return "meia_altura"
    return "cantos"


def analyze_batch(label, root):
    summaries = []
    chain_reasons = Counter()
    chain_absence_reasons = Counter()
    chain_no_shoot = 0
    chain_inside = 0
    trainer_case = ""
    for md in match_dirs(root):
        didx = load_decision_index(md)
        for f in glob.glob(md + "/player_*_shoot.jsonl"):
            for r in load_jsonl(f):
                if r.get("type") != "shoot_generator_summary":
                    continue
                r = dict(r)
                r["_match"] = md
                key = (int(r.get("cycle", -1)), int(r.get("unum", -1)))
                d = didx.get(key)
                c = didx.get((key[0], key[1], "chain"))
                if d:
                    r["_selected_action"] = d.get("selected_action")
                    r["_pass_direction"] = d.get("pass_direction")
                    r["_nearest_opp"] = d.get("nearest_opponent_dist")
                if not trainer_case:
                    trainer_case = r.get("trainer_case") or r.get("scenario_name") or label
                if c and c.get("inside30_context"):
                    chain_inside += 1
                    reason = c.get("shoot_not_selected_reason") or "unknown"
                    chain_reasons[reason] += 1
                    if c.get("chain_shoot_absence_reason"):
                        chain_absence_reasons[c["chain_shoot_absence_reason"]] += 1
                    if int(c.get("shoot_candidate_count") or 0) <= 0:
                        chain_no_shoot += 1
                elif c:
                    sd = c.get("self_dist_to_goal")
                    if isinstance(sd, (int, float)) and sd <= 30.0:
                        chain_inside += 1
                        reason = c.get("shoot_not_selected_reason")
                        if not reason:
                            if int(c.get("shoot_candidate_count") or 0) <= 0:
                                reason = "not_generated"
                            elif c.get("selected_action") == "shoot":
                                reason = "selected_shoot"
                            else:
                                reason = "generated_but_lower_score_or_filtered"
                        chain_reasons[reason] += 1
                        if c.get("chain_shoot_absence_reason"):
                            chain_absence_reasons[c["chain_shoot_absence_reason"]] += 1
                        if int(c.get("shoot_candidate_count") or 0) <= 0:
                            chain_no_shoot += 1
                summaries.append(r)

    do_shoot_success = 0
    for md in match_dirs(root):
        for f in glob.glob(md + "/player_*_shoot.jsonl"):
            for r in load_jsonl(f):
                if r.get("type") == "smart_shoot_path" and r.get("do_shoot_success"):
                    do_shoot_success += 1

    kf = dedupe_kf(summaries)
    inside = [r for r in kf if (r.get("self_dist_to_goal") or 999) <= 30]
    inside_t25 = [r for r in inside if int(r.get("target_points_tested") or 0) == 25]
    inside_t25_zero = [
        r
        for r in inside_t25
        if int(r.get("courses_pushed") or 0) == 0 and r.get("gate_failed") == "none"
    ]
    detailed = [
        r
        for r in inside_t25_zero
        if isinstance(r.get("target_block_details"), list) and r["target_block_details"]
    ]
    legacy = [r for r in inside_t25_zero if r not in detailed]
    courses_pushed_gt0 = [
        r
        for r in inside_t25
        if int(r.get("courses_pushed") or 0) > 0 and r.get("gate_failed") == "none"
    ]

    blockers = Counter()
    fallback_blockers = Counter()
    target_band = Counter()
    events_full_mouth = 0
    events_single_blocker = 0
    events_multi_blocker = 0
    goalie_blocks = 0
    field_blocks = 0
    block_reason = Counter()
    carrier_lane = Counter()
    opp_margin: list[float] = []
    per_event_blockers: list[int] = []

    top = []
    for r in detailed:
        details = r["target_block_details"]
        ys = []
        per_opp = Counter()
        per_event_goalie = 0
        per_event_field = 0
        event_margins: list[float] = []
        for d in details:
            u = int(d.get("blocking_opponent_unum") or 0)
            if u > 0:
                blockers[u] += 1
                per_opp[u] += 1
            ty = d.get("target_y")
            ys.append(float(ty if ty is not None else 0.0))
            target_band[target_height_band(ty)] += 1
            br = d.get("first_fail_reason") or "unknown"
            block_reason[br] += 1
            m = d.get("opponent_reach_margin")
            if isinstance(m, (int, float)):
                v = float(m)
                opp_margin.append(v)
                event_margins.append(v)
            if d.get("blocker_is_goalie"):
                goalie_blocks += 1
                per_event_goalie += 1
            else:
                field_blocks += 1
                per_event_field += 1
        n_blockers = len(per_opp)
        per_event_blockers.append(n_blockers)
        if n_blockers == 1:
            events_single_blocker += 1
        elif n_blockers > 1:
            events_multi_blocker += 1
        if ys and min(ys) <= -6 and max(ys) >= 6:
            events_full_mouth += 1
        sy = (r.get("self_pos") or {}).get("y")
        cl = carrier_lane_from_y(sy)
        carrier_lane[cl] += 1
        top.append(
            {
                "match": os.path.basename(r["_match"]),
                "cycle": r.get("cycle"),
                "unum": r.get("unum"),
                "dist": round(float(r.get("self_dist_to_goal") or 0), 2),
                "self_lane": cl,
                "selected_action": r.get("_selected_action"),
                "pass_direction": r.get("_pass_direction"),
                "nearest_opp": r.get("_nearest_opp"),
                "blockers_distinct": n_blockers,
                "top_blocker": per_opp.most_common(1)[0][0] if per_opp else None,
                "targets_blocked": len(details),
                "goalie_blocks": per_event_goalie,
                "field_blocks": per_event_field,
                "min_margin": round(min(event_margins), 3) if event_margins else None,
                "rej_opp": r.get("rejected_opponent_reach"),
            }
        )

    for r in legacy:
        mf = r.get("most_frequent_blocking_opponent_unum")
        ff = r.get("first_blocking_opponent_unum")
        if isinstance(mf, int) and mf > 0:
            fallback_blockers[mf] += 1
        elif isinstance(ff, int) and ff > 0:
            fallback_blockers[ff] += 1
        sy = (r.get("self_pos") or {}).get("y")
        carrier_lane[carrier_lane_from_y(sy)] += 1

    top = sorted(top, key=lambda x: (x["dist"], -x["targets_blocked"]))[:20]

    margin_min = round(min(opp_margin), 3) if opp_margin else None
    margin_max = round(max(opp_margin), 3) if opp_margin else None
    margin_avg = round(mean(opp_margin), 3) if opp_margin else None

    return {
        "label": label,
        "trainer_case": trainer_case or label,
        "root": root,
        "matches": len(match_dirs(root)),
        "kf": len(kf),
        "inside30": len(inside),
        "inside30_t25": len(inside_t25),
        "inside30_t25_zero": len(inside_t25_zero),
        "detailed_events": len(detailed),
        "legacy_events": len(legacy),
        "courses_pushed_gt0": len(courses_pushed_gt0),
        "do_shoot_success": do_shoot_success,
        "chain_absence_reasons": chain_absence_reasons,
        "blockers": blockers,
        "fallback_blockers": fallback_blockers,
        "target_band": target_band,
        "block_reason": block_reason,
        "events_full_mouth": events_full_mouth,
        "events_single_blocker": events_single_blocker,
        "events_multi_blocker": events_multi_blocker,
        "goalie_blocks": goalie_blocks,
        "field_blocks": field_blocks,
        "carrier_lane": carrier_lane,
        "chain_reasons": chain_reasons,
        "chain_inside": chain_inside,
        "chain_no_shoot": chain_no_shoot,
        "margin_min": margin_min,
        "margin_avg": margin_avg,
        "margin_max": margin_max,
        "top": top,
    }


def diagnose(r: dict) -> list[str]:
    lines = []
    n = r["detailed_events"]
    if n == 0:
        lines.append(
            "Amostra insuficiente com target_block_details — não inferir bloqueio físico vs filtro."
        )
        if r["inside30_t25_zero"] > 0 and r["legacy_events"] > 0:
            lines.append(
                f"Há {r['legacy_events']} eventos t25_zero só com campos summary (log antigo ou courses_pushed=0 sem detalhe)."
            )
        return lines

    br = dict(r["block_reason"].most_common(5))
    if r["chain_absence_reasons"].get("actgen_dist_beyond_17m", 0) > 0:
        lines.append(
            "Chain ActGen_Shoot usa distância máx ~17m; portador a ~27m gera shoot_candidate_count=0 por design."
        )
    if any(
        k in br
        for k in ("opponent_reach_no_dash", "opponent_reach_cut_ball", "opponent_reach")
    ):
        lines.append(
            "Dominância de opponent_reach_* sugere filtro opponentCanReach conservador, não só geometria de alvo."
        )
    if r["courses_pushed_gt0"] > 0:
        lines.append(
            f"ShootGenerator empurrou curso em {r['courses_pushed_gt0']} ciclos t25 — gerador funciona neste caso."
        )
    elif r["inside30_t25"] > 0:
        lines.append("ShootGenerator testou 25 alvos mas courses_pushed=0 em todos os ciclos dedup.")
    if r["goalie_blocks"] > r["field_blocks"] * 2:
        lines.append("Goleiro aparece como bloqueador principal em muitos alvos.")
    elif r["field_blocks"] > r["goalie_blocks"] * 2:
        lines.append("Jogadores de linha dominam bloqueios por alvo.")
    if r["events_multi_blocker"] > r["events_single_blocker"]:
        lines.append("Vários adversários distintos bloqueiam alvos no mesmo ciclo — não é um único bloqueador.")
    elif r["events_single_blocker"] > 0:
        lines.append(
            f"Em {r['events_single_blocker']}/{n} eventos um único unum bloqueia todos os alvos testados."
        )
    cl = dict(r["carrier_lane"])
    if cl.get("wing", 0) + cl.get("half_space", 0) > cl.get("center", 0):
        lines.append("Portador frequentemente em wing/half_space — ângulo ruim pode amplificar bloqueios.")
    if r["margin_min"] is not None and r["margin_min"] >= 0:
        lines.append(
            f"Margens de reach não negativas (min={r['margin_min']}) — revisar se filtro é conservador demais."
        )
    if r["chain_no_shoot"] > r["chain_inside"] * 0.5 and r["chain_inside"] > 0:
        lines.append(
            "Chain frequentemente sem candidato de chute (not_generated) mesmo em inside30."
        )
    if not lines:
        lines.append("Padrão misto; ver distribuição de alvos e top 20.")
    return lines


def report(results):
    print("## A. Caso trainer / lote")
    for r in results:
        print(
            f"- [{r['label']}] trainer_case={r['trainer_case']} "
            f"{r['root']} matches={r['matches']}"
        )

    print("\n## B. inside30 + gate_failed=none + t25 (+ zero courses)")
    for r in results:
        print(
            f"[{r['label']}] kf={r['kf']} inside30={r['inside30']} "
            f"t25={r['inside30_t25']} t25_zero={r['inside30_t25_zero']} "
            f"com target_block_details={r['detailed_events']} legacy_summary_only={r['legacy_events']}"
        )

    print("\n## C. courses_pushed>0 e do_shoot_success")
    for r in results:
        print(
            f"[{r['label']}] courses_pushed_gt0={r['courses_pushed_gt0']} "
            f"do_shoot_success={r['do_shoot_success']}"
        )

    print("\n## D. Bloqueadores (target_block_details)")
    for r in results:
        top = dict(r["blockers"].most_common(10))
        if not top and r["fallback_blockers"]:
            top = dict(r["fallback_blockers"].most_common(10))
            print(f"[{r['label']}] (fallback summary) blockers_top={top}")
        else:
            print(f"[{r['label']}] blockers_top={top}")

    print("\n## E. Distribuição por alvo (altura)")
    for r in results:
        print(f"[{r['label']}] target_band={dict(r['target_band'])} full_mouth_events={r['events_full_mouth']}")

    print("\n## F. Um vs vários bloqueadores por evento")
    for r in results:
        print(
            f"[{r['label']}] single_blocker_events={r['events_single_blocker']} "
            f"multi_blocker_events={r['events_multi_blocker']}"
        )

    print("\n## G. Margens opponent_reach_margin (min/avg/max)")
    for r in results:
        print(
            f"[{r['label']}] min={r['margin_min']} avg={r['margin_avg']} max={r['margin_max']}"
        )

    print("\n## H. Lane do portador")
    for r in results:
        print(f"[{r['label']}] carrier_lane={dict(r['carrier_lane'])}")

    print("\n## I. Goleiro vs linha (contagem por alvo bloqueado)")
    for r in results:
        print(f"[{r['label']}] goalie_blocks={r['goalie_blocks']} field_blocks={r['field_blocks']}")

    print("\n## J. Motivos de bloqueio (first_fail_reason)")
    for r in results:
        print(f"[{r['label']}] block_reason={dict(r['block_reason'].most_common(8))}")

    print("\n## K. Chain inside30 (shoot_candidate_count / motivos)")
    for r in results:
        print(
            f"[{r['label']}] chain_inside={r['chain_inside']} no_shoot={r['chain_no_shoot']} "
            f"reasons={dict(r['chain_reasons'])} absence={dict(r['chain_absence_reasons'])}"
        )

    print("\n## L. Top 20 eventos bloqueados (detailed)")
    for r in results:
        print(f"[{r['label']}] n_top={len(r['top'])}")
        for row in r["top"]:
            print(" ", row)

    print("\n## M. Diagnóstico por caso")
    for r in results:
        print(f"[{r['label']}]")
        for line in diagnose(r):
            print(f"  - {line}")

    print("\n## N. Próximo experimento (observabilidade apenas, sem mudar gameplay)")
    for r in results:
        if r["detailed_events"] < 20:
            print(
                f"[{r['label']}] Baixa frequência ({r['detailed_events']} eventos detalhados). "
                "Sugerir cenário controlado no trainer: portador a ~25m centro, 1–2 adversários fixos, "
                "EnableGameAnalysisLog=true, repetir até 25 alvos bloqueados com log."
            )
        else:
            print(
                f"[{r['label']}] Amostra OK. Próximo: correlacionar margin por lane/alvo e "
                "comparar goalie vs linha em replay .rcg — ainda sem relaxar opponentCanReach."
            )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "PATH"))
    args = ap.parse_args()
    batches = args.batch if args.batch else DEFAULT_BATCHES
    results = []
    for label, path in batches:
        if os.path.isdir(path):
            results.append(analyze_batch(label, path))
    if not results:
        print("Nenhum lote encontrado.")
        return
    report(results)


if __name__ == "__main__":
    main()
