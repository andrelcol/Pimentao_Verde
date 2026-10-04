#!/usr/bin/env python3
"""Decompose base_field_score: dribble vs safe pass 10/11 on p9 wing 35-60."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any

CRITICAL_CYCLES = {337, 328, 335, 329, 341, 742}


def load_jsonl(path: str):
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


def load_match_data(match_dir: str) -> dict[str, Any]:
    mid = os.path.basename(match_dir)
    rows: dict[int, dict] = {}
    choice: dict[int, dict] = {}
    support: dict[int, dict] = {}

    for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type")
            r["_match"] = mid
            c = int(r.get("cycle", -1))
            if t == "wing_dribble_vs_support_pass_score":
                rows[c] = r
            elif t == "wing_progression_choice_score":
                choice[c] = r
            elif t == "wing_progression_pass_support":
                support[c] = r

    return {"match_id": mid, "rows": rows, "choice": choice, "support": support}


def pick_best_rescore_pass(candidates: list[dict], carrier_dist: float) -> dict | None:
    best = None
    for pc in candidates:
        if int(pc.get("receiver_unum", -1)) not in (10, 11):
            continue
        if not (pc.get("safe_with_noise") and pc.get("safe_candidate")):
            continue
        if int(pc.get("normalized_intercept_margin", 0) or 0) < 1:
            continue
        if float(pc.get("receiver_mark_dist", 0)) < 5.0:
            continue
        tgt_d = float(pc.get("target_dist_to_goal", 999))
        lane = pc.get("target_lane", "")
        delta = carrier_dist - tgt_d
        if delta <= 0 and lane not in ("center", "half_space"):
            continue
        sc = float(pc.get("score", -1e10))
        if best is None or sc > float(best.get("score", -1e10)):
            best = pc
    return best


def fallback_row(ch: dict, sp: dict, mid: str) -> dict | None:
    if ch.get("selected_action") != "dribble":
        return None
    dist = float(ch.get("dist_to_goal", 999))
    if not (35 < dist <= 60):
        return None
    sel = ch.get("selected", {})
    bp = ch.get("best_safe_pass_10_11")
    if sp:
        sp_best = pick_best_rescore_pass(sp.get("pass_candidates", []), dist)
        if sp_best and (not bp or float(sp_best.get("score", -1e10)) > float(bp.get("score", -1e10))):
            bp = {**sp_best, **{k: v for k, v in (bp or {}).items() if k in ("base_field_score", "evaluator", "field_breakdown") and v}}
    if not bp:
        return None
    d_base = float(sel.get("base_field_score", 0) or 0)
    p_base = float(bp.get("base_field_score", 0) or 0)
    gap = d_base - p_base
    win = "unknown"
    if gap > 0.5:
        drib_x = float((sel.get("target") or {}).get("x", sel.get("final_ball_x", 0)) or 0)
        pass_x = float((bp.get("target") or {}).get("x", bp.get("final_ball_x", 0)) or 0)
        if drib_x > pass_x + 0.5:
            win = "dribble_final_x_better"
        elif bp.get("target_lane") == "wing":
            win = "pass_target_base_region_worse"
        elif int(bp.get("receiver_unum", 0)) in (10, 11):
            win = "dribble_keeps_ball_owner"
    return {
        "_match": mid,
        "cycle": ch["cycle"],
        "_source": "fallback",
        "carrier_dist_to_goal": dist,
        "selected_score": float(sel.get("score", 0)),
        "pass_score": float(bp.get("score", 0)),
        "base_field_score_gap": gap,
        "chain_score_gap": float(sel.get("score", 0)) - float(bp.get("score", 0)),
        "win_classification": win,
        "dribble": {
            "base_field_score": d_base,
            "chain_score": float(sel.get("score", 0)),
            "final_ball_x": (sel.get("target") or {}).get("x"),
            "final_abs_y": sel.get("target_abs_y"),
            "final_dist_to_goal": sel.get("target_dist_to_goal"),
            "final_lane": sel.get("target_lane"),
            "evaluator": {
                "ball_x_term": d_base,
            },
        },
        "pass": {
            "receiver_unum": bp.get("receiver_unum"),
            "base_field_score": p_base,
            "chain_score": float(bp.get("score", 0)),
            "final_ball_x": (bp.get("target") or {}).get("x"),
            "final_abs_y": bp.get("target_abs_y"),
            "final_dist_to_goal": bp.get("target_dist_to_goal"),
            "final_lane": bp.get("target_lane"),
            "receiver_mark_dist": bp.get("receiver_mark_dist"),
            "normalized_intercept_margin": bp.get("normalized_intercept_margin"),
            "evaluator": {
                "ball_x_term": p_base if p_base > 0 else None,
            },
        },
        "score_component_gap": {
            "ball_x": (float((sel.get("target") or {}).get("x", 0)) - float((bp.get("target") or {}).get("x", 0)))
            if sel.get("target") and bp.get("target")
            else None,
        },
    }


def summarize_state(st: dict, prefix: str) -> dict[str, Any]:
    ev = st.get("evaluator", {})
    fb = st.get("field_breakdown", {})
    return {
        f"{prefix}_base": st.get("base_field_score"),
        f"{prefix}_chain": st.get("chain_score"),
        f"{prefix}_ball_x": st.get("final_ball_x"),
        f"{prefix}_abs_y": st.get("final_abs_y"),
        f"{prefix}_dist_goal": st.get("final_dist_to_goal"),
        f"{prefix}_lane": st.get("final_lane"),
        f"{prefix}_possession": ev.get("possession_owner_unum", st.get("possession_owner_unum")),
        f"{prefix}_eval_x": ev.get("ball_x_term", fb.get("ball_x")),
        f"{prefix}_eval_dist": ev.get("dist_goal_term", fb.get("goal_distance_bonus")),
        f"{prefix}_eval_out": ev.get("out_channel_bonus", fb.get("out_channel_bonus")),
        f"{prefix}_eval_line": ev.get("goal_line_bonus", fb.get("goal_line_bonus")),
        f"{prefix}_shoot_bonus": ev.get("shoot_bonus", fb.get("shoot_bonus")),
        f"{prefix}_shoot_self": ev.get("shoot_self_bonus", fb.get("self_shoot_bonus")),
        f"{prefix}_can_shoot": ev.get("can_shoot_from"),
    }


def table_row(r: dict) -> dict[str, Any]:
    d = r.get("dribble", {})
    p = r.get("pass", {})
    row = {
        "match": r.get("_match", "")[-30:],
        "cycle": r.get("cycle"),
        "base_gap": r.get("base_field_score_gap"),
        "chain_gap": r.get("chain_score_gap"),
        "class": r.get("win_classification"),
        "recv": p.get("receiver_unum"),
    }
    row.update(summarize_state(d, "drib"))
    row.update(summarize_state(p, "pass"))
    return row


def diagnose(rep: dict) -> list[str]:
    lines = []
    if rep["case_count"] == 0:
        lines.append("Sem casos; rodar lote com log wing_dribble_vs_support_pass_score.")
        return lines
    wc = rep["win_class"]
    top = wc.most_common(1)[0][0] if wc else "unknown"
    lines.append(f"Classificação dominante: {top}.")
    gaps = rep.get("base_gaps", [])
    if gaps and statistics.mean(gaps) > 2:
        lines.append(
            f"Gap médio base_field_score drible−passe: {statistics.mean(gaps):.2f} "
            f"(mediana {statistics.median(gaps):.2f})."
        )
    comp = rep.get("avg_component_gap", {})
    if comp.get("ball_x", 0) > 1:
        lines.append("Evaluator valoriza posição X da bola após drible (ball_x_term).")
    if comp.get("shoot_self_bonus", 0) > 1000:
        lines.append("Diferença relevante em shoot_self_bonus (passe perde posse do 9).")
    if comp.get("out_channel", 0) + comp.get("goal_line", 0) > 1:
        lines.append("Bônus evaluate_state2 (out_channel/goal_line) favorece drible na asa.")
    pass_wide = rep.get("pass_still_wing", 0)
    if pass_wide >= rep["case_count"] // 2:
        lines.append("Passe seguro frequentemente ainda cai em lane wing — zona não melhora o suficiente.")
    if top == "dribble_keeps_ball_owner":
        lines.append("Manter posse no 9 pesa no field score vs entregar para 10/11.")
    lines.append(
        "Micro-bônus (+1) não resolve: gap estrutural no evaluator/estado final, não safety."
    )
    return lines


def recommend_next(rep: dict) -> list[str]:
    wc = rep.get("win_class", Counter())
    if wc.get("pass_target_base_region_worse", 0) + wc.get("pass_receiver_too_wide", 0) > 0:
        return [
            "Diagnóstico: priorizar geração de alvo de passe mais central (dry-run no gerador).",
            "Não alterar evaluator global antes de ver alvos half_space com base_field melhor.",
        ]
    if wc.get("dribble_final_x_better", 0) > 0 or wc.get("dribble_keeps_ball_owner", 0) > 0:
        return [
            "Diagnóstico: mexer no evaluator exigiria valorizar posse no receptor central (alto risco).",
            "Próximo passo: log de pass targets gerados vs field score do estado pós-passe.",
        ]
    return [
        "Ampliar amostra com log dedicado e revisar casos critical_cycles manualmente.",
    ]


def analyze_root(root: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(root, "match_*")))
    all_rows = []
    for d in match_dirs:
        md = load_match_data(d)
        seen = set(md["rows"])
        for c, r in md["rows"].items():
            all_rows.append(r)
        for c, ch in md["choice"].items():
            if c in seen:
                continue
            sp = md["support"].get(c)
            if not sp:
                continue
            fb = fallback_row(ch, sp, md["match_id"])
            if fb:
                all_rows.append(fb)

    comp_gaps: dict[str, list[float]] = defaultdict(list)
    base_gaps = []
    win_class = Counter()
    pass_wing = 0
    tables = []

    for r in all_rows:
        base_gaps.append(float(r.get("base_field_score_gap", 0)))
        win_class[r.get("win_classification", "unknown")] += 1
        if r.get("pass", {}).get("final_lane") == "wing":
            pass_wing += 1
        for k, v in (r.get("score_component_gap") or {}).items():
            comp_gaps[k].append(float(v))
        tables.append(table_row(r))

    avg_comp = {k: statistics.mean(v) for k, v in comp_gaps.items() if v}

    critical = [t for t in tables if int(t["cycle"]) in CRITICAL_CYCLES]

    return {
        "root": root,
        "matches": len(match_dirs),
        "dedicated": sum(1 for r in all_rows if r.get("_source") != "fallback"),
        "case_count": len(all_rows),
        "base_gaps": base_gaps,
        "win_class": win_class,
        "pass_still_wing": pass_wing,
        "avg_component_gap": avg_comp,
        "tables": sorted(tables, key=lambda x: -float(x.get("base_gap") or 0)),
        "critical": critical,
    }


def print_report(rep: dict, label: str):
    print(f"\n## {label}")
    print(f"- matches: {rep['matches']}")
    print(f"- casos dribble vs passe seguro 10/11: {rep['case_count']} (dedicado: {rep['dedicated']})")
    if rep["base_gaps"]:
        print(
            f"- base_field_score gap (drible−passe): mean={statistics.mean(rep['base_gaps']):.2f} "
            f"median={statistics.median(rep['base_gaps']):.2f}"
        )
    print(f"- win_classification: {dict(rep['win_class'])}")
    if rep["avg_component_gap"]:
        print(f"- avg score_component_gap: {rep['avg_component_gap']}")
    print(f"- passe com final_lane=wing: {rep['pass_still_wing']}/{rep['case_count']}")
    print("\n### H. Tabela (top casos)")
    for t in rep["tables"][:20]:
        print(
            f"  c{t['cycle']} base_gap={t.get('base_gap'):.2f} chain_gap={t.get('chain_gap'):.2f} "
            f"class={t['class']} recv={t.get('recv')} "
            f"drib_x={t.get('drib_eval_x')} pass_x={t.get('pass_eval_x')} "
            f"drib_lane={t.get('drib_lane')} pass_lane={t.get('pass_lane')} "
            f"drib_poss={t.get('drib_possession')} pass_poss={t.get('pass_possession')}"
        )
    if rep["critical"]:
        print("\n### Ciclos críticos (337,328,335,329,341,742)")
        for t in rep["critical"]:
            print(f"  {t}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# Wing Dribble vs Support Pass Score Analysis")
    print("## A. Lotes analisados")
    reps = []
    for label, root in args.batch:
        print(f"- {label}: {root}")
        if os.path.isdir(root):
            rep = analyze_root(root)
            rep["label"] = label
            reps.append(rep)
            print_report(rep, label)

    print("\n## I. Diagnóstico")
    for rep in reps:
        print(f"\n### {rep['label']}")
        for line in diagnose(rep):
            print(f"- {line}")
        print("\n### J. Próximo experimento")
        for line in recommend_next(rep):
            print(f"- {line}")


if __name__ == "__main__":
    main()
