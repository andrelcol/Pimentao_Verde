#!/usr/bin/env python3
"""Compare selected dribble/pass score vs best safe pass to 10/11 on p9 wing 35-60."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any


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


def dist_bucket(dist: float) -> str:
    if dist > 60:
        return ">60"
    if dist > 45:
        return "45-60"
    if dist > 35:
        return "35-45"
    if dist > 30:
        return "30-35"
    if dist > 25:
        return "25-30"
    if dist > 17:
        return "17-25"
    return "<=17"


BUCKET_ORDER = [">60", "45-60", "35-45", "30-35", "25-30", "17-25", "<=17"]


def dist_bucket_index(b: str) -> int:
    try:
        return BUCKET_ORDER.index(b)
    except ValueError:
        return 99


def load_match_data(match_dir: str) -> dict[str, Any]:
    mid = os.path.basename(match_dir)
    choice = []
    wing_support = []
    kick: dict[int, dict] = {}
    chain: dict[int, dict] = {}

    for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type")
            r["_match"] = mid
            c = int(r.get("cycle", -1))
            if t == "wing_progression_choice_score":
                choice.append(r)
            elif t == "wing_progression_pass_support":
                wing_support.append(r)
            elif t == "kick_decision" and int(r.get("unum", -1)) == 9:
                kick[c] = r
            elif t == "chain_action_candidates" and int(r.get("unum", -1)) == 9:
                chain[c] = r

    return {
        "match_id": mid,
        "choice": choice,
        "wing_support": wing_support,
        "kick": kick,
        "chain": chain,
    }


def best_safe_pass_from_support(row: dict) -> dict | None:
    best = None
    for pc in row.get("pass_candidates", []):
        if int(pc.get("receiver_unum", -1)) not in (10, 11):
            continue
        if not (pc.get("safe_with_noise") and pc.get("safe_candidate")):
            continue
        sc = float(pc.get("score", -1e10) or -1e10)
        if best is None or sc > float(best.get("score", -1e10) or -1e10):
            best = pc
    return best


def best_safe_pass_from_chain(ch: dict) -> dict | None:
    best = None
    for c in ch.get("top_candidates", []):
        if c.get("action_type") != "pass":
            continue
        if int(c.get("receiver_unum", -1)) not in (10, 11):
            continue
        if not (c.get("safe_with_noise") and c.get("safe_candidate")):
            continue
        sc = float(c.get("evaluation", -1e10) or -1e10)
        if best is None or sc > float(best.get("evaluation", -1e10) or -1e10):
            best = c
    return best


def selected_from_chain(ch: dict, kick: dict) -> dict | None:
    sel_type = kick.get("selected_action", "")
    for c in ch.get("top_candidates", []):
        if c.get("action_type") != sel_type:
            continue
        if sel_type == "pass" and int(c.get("receiver_unum", -1)) != int(
            kick.get("receiver_unum", -1) or 0
        ):
            continue
        return c
    return ch.get("top_candidates", [{}])[0] if ch.get("top_candidates") else None


def build_fallback_rows(md: dict) -> list[dict]:
    rows = []
    wing_by_cycle = {int(r["cycle"]): r for r in md["wing_support"]}
    for cycle, ws in wing_by_cycle.items():
        if not ws.get("pass_candidates"):
            continue
        kick = md["kick"].get(cycle, {})
        ch = md["chain"].get(cycle, {})
        sel_action = ws.get("selected_action", kick.get("selected_action", ""))
        if sel_action not in ("dribble", "pass", "hold"):
            continue
        has_any_pass = any(
            int(pc.get("receiver_unum", -1)) in (10, 11) for pc in ws.get("pass_candidates", [])
        )
        if not has_any_pass:
            continue
        best_pass = best_safe_pass_from_support(ws)
        if not best_pass and ch:
            best_pass = best_safe_pass_from_chain(ch)
        has_safe = best_pass is not None
        sel_cand = selected_from_chain(ch, kick) if ch else {}
        sel_score = float(
            ws.get("selected_score")
            or kick.get("chain_score")
            or (sel_cand.get("evaluation") if sel_cand else -1e10)
            or -1e10
        )
        pass_score = (
            float(best_pass.get("score", best_pass.get("evaluation", -1e10)) or -1e10)
            if best_pass
            else None
        )
        row = {
            "_match": md["match_id"],
            "cycle": cycle,
            "dist_to_goal": ws.get("dist_to_goal"),
            "selected_action": sel_action,
            "has_safe_pass_to_10_11": has_safe,
            "_source": "fallback",
            "selected": {
                "action_type": sel_action,
                "score": sel_score,
                "base_field_score": sel_cand.get("base_field_score") if sel_cand else None,
            },
            "dribble_diag": ws.get("dribble"),
            "probable_loss_reason": "unknown",
            "counterfactuals": {},
        }
        if has_safe and pass_score is not None:
            row["best_safe_pass_10_11"] = {
                "receiver_unum": best_pass.get("receiver_unum"),
                "score": pass_score,
                "base_field_score": best_pass.get("base_field_score"),
                "target_lane": best_pass.get("target_lane"),
            }
            row["deltas"] = {"score_gap": sel_score - pass_score}
            if sel_action == "dribble" and pass_score < sel_score:
                row["probable_loss_reason"] = "lower_base_field_score"
        rows.append(row)
    return rows


def classify_dribble_followup(rows: list[dict], timelines: dict) -> Counter:
    out = Counter()
    for r in rows:
        if r.get("selected_action") != "dribble":
            continue
        dd = r.get("dribble_diag") or {}
        if dd.get("dribble_class"):
            out[dd["dribble_class"]] += 1
            continue
        if dd.get("lateral_no_gain"):
            out["lateral_no_gain"] += 1
            continue
        if "expected_dist_improvement" in dd:
            dist_imp = float(dd.get("expected_dist_improvement", 0))
            abs_y_imp = float(dd.get("expected_abs_y_improvement", 0))
            if dist_imp < 0.3 and abs(abs_y_imp) < 1.0:
                out["lateral_no_gain"] += 1
                continue
            if dist_imp > 0.5:
                out["useful_progressive_dribble"] += 1
                continue
            out["keeps_wing"] += 1
            continue
        cycle = int(r["cycle"])
        dist0 = float(r.get("dist_to_goal", 999))
        tl = timelines.get((r.get("_match", ""), 9), {})
        st3 = tl.get(cycle + 3)
        if not st3:
            out["unknown"] += 1
            continue
        b0 = dist_bucket(dist0)
        b3 = dist_bucket(st3["dist"])
        if dist_bucket_index(b3) < dist_bucket_index(b0):
            out["useful_progressive_dribble"] += 1
        elif st3.get("lane") == "wing" and st3["dist"] >= dist0 - 0.2:
            out["lateral_no_gain"] += 1
        elif st3.get("lane") == "wing":
            out["keeps_wing"] += 1
        elif r.get("has_safe_pass_to_10_11") and float(r.get("deltas", {}).get("score_gap", 0)) > 0.5:
            out["loses_opportunity"] += 1
        else:
            out["unknown"] += 1
    return out


def build_timelines(md_list: list[dict]) -> dict[tuple[str, int], dict[int, dict]]:
    tl: dict[tuple[str, int], dict[int, dict]] = defaultdict(dict)
    for md in md_list:
        for cycle, kick in md["kick"].items():
            if int(kick.get("unum", -1)) != 9:
                continue
            tl[(md["match_id"], 9)][cycle] = {
                "dist": float(kick.get("self_dist_to_goal", 999)),
                "lane": kick.get("self_lane", "unknown"),
            }
    return tl


def analyze_root(root: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(root, "match_*")))
    md_list = [load_match_data(d) for d in match_dirs]
    rows = []
    for md in md_list:
        if md["choice"]:
            rows.extend(md["choice"])
        else:
            rows.extend(build_fallback_rows(md))

    p9_rows = [
        r
        for r in rows
        if float(r.get("dist_to_goal", 999)) > 35 and float(r.get("dist_to_goal", 999)) <= 60
    ]

    with_safe = [r for r in p9_rows if r.get("has_safe_pass_to_10_11")]
    dribble_over_safe = [
        r
        for r in with_safe
        if r.get("selected_action") == "dribble"
        and float(r.get("deltas", {}).get("score_gap", 0)) > 0.01
    ]

    gaps = [float(r["deltas"]["score_gap"]) for r in dribble_over_safe if r.get("deltas")]
    loss_reasons = Counter(r.get("probable_loss_reason", "unknown") for r in dribble_over_safe)

    base_deltas = []
    danger_deltas = []
    spend_deltas = []
    for r in dribble_over_safe:
        d = r.get("deltas", {})
        if "base_score_delta" in d:
            base_deltas.append(float(d["base_score_delta"]))
        if "danger_delta" in d:
            danger_deltas.append(float(d["danger_delta"]))
        if "spend_time_delta" in d:
            spend_deltas.append(int(d["spend_time_delta"]))

    cf = Counter()
    for r in with_safe:
        cfx = r.get("counterfactuals", {})
        for k, v in cfx.items():
            if v:
                cf[k] += 1

    timelines = build_timelines(md_list)
    dribble_class = classify_dribble_followup(p9_rows, timelines)

    top_cases = sorted(
        dribble_over_safe,
        key=lambda r: float(r.get("deltas", {}).get("score_gap", 0)),
        reverse=True,
    )[:20]

    return {
        "root": root,
        "matches": len(match_dirs),
        "dedicated_rows": sum(len(md["choice"]) for md in md_list),
        "rows": len(p9_rows),
        "with_pass_candidate_91011": len(p9_rows),
        "with_safe_pass": len(with_safe),
        "dribble_despite_safe": len(dribble_over_safe),
        "score_gaps": gaps,
        "loss_reasons": dict(loss_reasons),
        "base_deltas": base_deltas,
        "danger_deltas": danger_deltas,
        "spend_deltas": spend_deltas,
        "counterfactual_hits": dict(cf),
        "dribble_class": dict(dribble_class),
        "top_cases": top_cases,
    }


def diagnose(rep: dict) -> list[str]:
    lines = []
    if rep["dribble_despite_safe"] == 0 and rep["with_safe_pass"] == 0:
        lines.append("Sem eventos choice_score; rodar lote com binário atualizado.")
        return lines
    gaps = rep.get("score_gaps", [])
    if gaps and statistics.mean(gaps) > 2.0:
        lines.append("Score da Chain favorece drible: gap médio positivo vs melhor passe seguro 10/11.")
    lr = rep.get("loss_reasons", {})
    top_reason = max(lr, key=lr.get) if lr else "unknown"
    if top_reason == "lower_base_field_score":
        lines.append("Passe perde principalmente por base field score (posição alvo menos valiosa).")
    elif top_reason in ("higher_danger", "lower_safety_margin"):
        lines.append("Passe perde por componentes de safety/danger, não só score bruto.")
    elif top_reason == "pass_not_central_enough":
        lines.append("Melhor passe seguro ainda não centraliza o suficiente vs drible na asa.")
    dc = rep.get("dribble_class", {})
    if dc.get("lateral_no_gain", 0) + dc.get("keeps_wing", 0) > dc.get("useful_progressive_dribble", 0):
        lines.append("Dribles escolhidos mantêm geometria lateral/asa.")
    cf = rep.get("counterfactual_hits", {})
    if cf.get("would_choose_pass_if_penalize_lateral_dribble_no_gain_minus_1", 0) > 0:
        lines.append(
            f"Contrafactual: {cf['would_choose_pass_if_penalize_lateral_dribble_no_gain_minus_1']} ciclos "
            "virariam passe com penalidade -1 no drible lateral."
        )
    if cf.get("would_choose_pass_if_bonus_safe_forward_10_11_plus_1", 0) > 0:
        lines.append(
            f"Contrafactual: +1 no passe seguro forward mudaria {cf['would_choose_pass_if_bonus_safe_forward_10_11_plus_1']} escolhas."
        )
    if not lines:
        lines.append("Ampliar amostra com log wing_progression_choice_score dedicado.")
    return lines


def print_report(rep: dict):
    print(f"\n## {rep['root']}")
    print(f"- matches: {rep['matches']}")
    print(f"- dedicated choice_score rows: {rep['dedicated_rows']}")
    print(f"- p9 wing 35-60 with pass cand 10/11: {rep['rows']}")
    print(f"- with safe pass 10/11: {rep['with_safe_pass']}")
    print(f"- dribble despite safe pass: {rep['dribble_despite_safe']}")
    gaps = rep.get("score_gaps", [])
    if gaps:
        print(
            f"- score gap (dribble - pass): mean={statistics.mean(gaps):.2f} "
            f"median={statistics.median(gaps):.2f} max={max(gaps):.2f}"
        )
    print(f"- probable loss reasons: {rep.get('loss_reasons')}")
    if rep.get("base_deltas"):
        print(f"- base_score_delta mean: {statistics.mean(rep['base_deltas']):.2f}")
    if rep.get("danger_deltas"):
        print(f"- danger_delta mean: {statistics.mean(rep['danger_deltas']):.2f}")
    if rep.get("spend_deltas"):
        print(f"- spend_time_delta mean: {statistics.mean(rep['spend_deltas']):.2f}")
    print(f"- counterfactual hits: {rep.get('counterfactual_hits')}")
    print(f"- dribble classification: {rep.get('dribble_class')}")
    print("- top dribble vs safe pass cases:")
    for x in rep.get("top_cases", [])[:20]:
        sel = x.get("selected", {})
        bp = x.get("best_safe_pass_10_11", {})
        print(
            f"  match={x.get('_match')} cycle={x.get('cycle')} "
            f"gap={x.get('deltas', {}).get('score_gap')} "
            f"sel={sel.get('score')} pass={bp.get('score')} recv={bp.get('receiver_unum')} "
            f"reason={x.get('probable_loss_reason')}"
        )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# Wing Progression Choice Score Analysis")
    print("## A. Lotes analisados")
    reps = []
    for label, root in args.batch:
        print(f"- {label}: {root}")
        if os.path.isdir(root):
            rep = analyze_root(root)
            rep["label"] = label
            reps.append(rep)
            print_report(rep)

    print("\n## J. Diagnóstico")
    for rep in reps:
        print(f"\n### {rep['label']}")
        for line in diagnose(rep):
            print(f"- {line}")

    print("\n## K. Próximo experimento (sem mudar gameplay)")
    print("- Rodar 3×300s HELIOS com log wing_progression_choice_score (binário atual).")
    print("- Amostrar cycle 742 e correlacionar base_field_score vs chain_length no drible.")
    print("- Cruzar com unsafe_reason do wing_progression_pass_support no mesmo ciclo.")


if __name__ == "__main__":
    main()
