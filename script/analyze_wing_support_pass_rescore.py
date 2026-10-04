#!/usr/bin/env python3
"""Offline dry-run rescore: minimal bonus for safe 10/11 pass vs wing dribble/pass."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any

MARK_THRESHOLD = 5.0
BONUSES = [0.25, 0.50, 0.75, 1.00]
VARIANTS = {
    "A": "any_safe_forward_10_11",
    "B": "receiver_half_space_or_center",
    "C": "dist_improve_ge_3m",
    "D": "selected_is_dribble",
    "E": "selected_pass_non_progressive",
}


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
    dryrun: dict[int, dict] = {}
    choice: dict[int, dict] = {}
    support: dict[int, dict] = {}

    for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type")
            r["_match"] = mid
            c = int(r.get("cycle", -1))
            if t == "wing_support_pass_rescore_dryrun":
                dryrun[c] = r
            elif t == "wing_progression_choice_score":
                choice[c] = r
            elif t == "wing_progression_pass_support":
                support[c] = r

    return {"match_id": mid, "dryrun": dryrun, "choice": choice, "support": support}


def selected_class_from_choice(ch: dict) -> str:
    if ch.get("selected_class"):
        return ch["selected_class"]
    act = ch.get("selected_action", "")
    sel = ch.get("selected", {})
    if act == "dribble":
        return "selected_dribble"
    if act != "pass":
        return "selected_other"
    recv = int(sel.get("receiver_unum", -1))
    if recv not in (10, 11):
        return "selected_pass_not_10_11"
    xg = float(sel.get("target_x_gain", 0))
    if xg < 0.5:
        return "selected_pass_backward"
    if sel.get("target_lane") == "wing":
        return "selected_pass_wing"
    return "selected_pass_progressive_10_11"


def needs_rescore(cls: str) -> bool:
    return cls in (
        "selected_dribble",
        "selected_pass_not_10_11",
        "selected_pass_backward",
        "selected_pass_wing",
    )


def pass_qualifies(pc: dict, carrier_dist: float) -> bool:
    if int(pc.get("receiver_unum", -1)) not in (10, 11):
        return False
    if not pc.get("safe_with_noise"):
        return False
    if int(pc.get("action_danger", pc.get("danger_eval", 0)) or 0) > 0:
        return False
    if int(pc.get("danger_eval", 0) or 0) > 0 and not pc.get("safe_candidate", True):
        pass
    if int(pc.get("normalized_intercept_margin", 0) or 0) < 1:
        return False
    mark = float(pc.get("receiver_mark_dist", -1))
    if mark < MARK_THRESHOLD:
        return False
    tgt_dist = float(pc.get("target_dist_to_goal", 999))
    lane = pc.get("target_lane", "")
    delta = float(pc.get("expected_delta_dist_to_goal", carrier_dist - tgt_dist))
    if delta <= 0 and lane not in ("center", "half_space"):
        return False
    return True


def pick_best_pass(candidates: list[dict], carrier_dist: float) -> dict | None:
    best = None
    for pc in candidates:
        if not pass_qualifies(pc, carrier_dist):
            continue
        sc = float(pc.get("score", -1e10) or -1e10)
        if best is None or sc > float(best.get("score", -1e10) or -1e10):
            best = pc
    return best


def classify_risk(pc: dict) -> str:
    mark = float(pc.get("receiver_mark_dist", 0))
    margin = int(pc.get("normalized_intercept_margin", 0) or 0)
    lane = pc.get("target_lane", "")
    if mark >= 6.0 and margin >= 2 and lane in ("center", "half_space"):
        return "low"
    if mark >= MARK_THRESHOLD and margin >= 1:
        return "medium"
    return "high"


def variant_applies(
    variant: str,
    pc: dict,
    selected_class: str,
    carrier_dist: float,
) -> bool:
    if variant == "A":
        return bool(pc.get("is_forward", float(pc.get("target_x_gain", 0)) > 0.5))
    if variant == "B":
        return bool(
            pc.get("receiver_lane_central")
            or pc.get("target_lane") in ("center", "half_space")
        )
    if variant == "C":
        delta = float(pc.get("expected_delta_dist_to_goal", 0))
        return delta >= 3.0
    if variant == "D":
        return selected_class == "selected_dribble"
    if variant == "E":
        return selected_class in (
            "selected_pass_backward",
            "selected_pass_wing",
            "selected_pass_not_10_11",
        )
    return False


def build_rows(md: dict) -> list[dict]:
    rows = []
    cycles = set(md["dryrun"]) | set(md["choice"])
    for cycle in sorted(cycles):
        dr = md["dryrun"].get(cycle)
        ch = md["choice"].get(cycle)
        sp = md["support"].get(cycle)

        if dr:
            row = dict(dr)
            row["_source"] = "dryrun"
        elif ch and sp:
            dist = float(ch.get("dist_to_goal", sp.get("dist_to_goal", 999)))
            if not (35 < dist <= 60):
                continue
            cls = selected_class_from_choice(ch)
            if not needs_rescore(cls):
                continue
            cands = sp.get("pass_candidates", [])
            best = pick_best_pass(cands, dist)
            if not best:
                best = ch.get("best_safe_pass_10_11")
                if best and not pass_qualifies(best, dist):
                    best = None
            if not best:
                continue
            sel = ch.get("selected", {})
            row = {
                "_match": md["match_id"],
                "cycle": cycle,
                "dist_to_goal": dist,
                "selected_action": ch.get("selected_action"),
                "selected_class": cls,
                "selected_score": float(sel.get("score", ch.get("selected_score", 0)) or 0),
                "best_rescore_pass": best,
                "score_gap_before_bonus": float(ch.get("selected", {}).get("score", 0))
                - float(best.get("score", 0)),
                "_source": "fallback",
            }
        else:
            continue

        if not needs_rescore(row.get("selected_class", selected_class_from_choice(row))):
            continue
        rows.append(row)
    return rows


def analyze_rows(rows: list[dict]) -> dict[str, Any]:
    eligible = [r for r in rows if r.get("best_rescore_pass")]
    results: dict[str, dict[float, dict]] = {v: {} for v in VARIANTS}
    changes_all: list[dict] = []

    for variant in VARIANTS:
        for bonus in BONUSES:
            stats = {
                "changes": 0,
                "dribble_to_pass": 0,
                "pass_to_pass": 0,
                "recv_10": 0,
                "recv_11": 0,
                "gap_before": [],
                "gap_after": [],
                "margin": [],
                "mark": [],
                "dist_delta": [],
                "abs_y_delta": [],
                "risk": Counter(),
            }
            for r in eligible:
                pc = r["best_rescore_pass"]
                if not variant_applies(
                    variant, pc, r.get("selected_class", ""), float(r.get("dist_to_goal", 0))
                ):
                    continue
                sel_score = float(r.get("selected_score", 0))
                pass_score = float(pc.get("score", 0))
                gap_before = sel_score - pass_score
                gap_after = gap_before - bonus
                # Só conta se o passe perde hoje e o bônus o faria vencer.
                if gap_before <= 1e-6:
                    continue
                if pass_score + bonus <= sel_score + 1e-9:
                    continue
                stats["changes"] += 1
                cls = r.get("selected_class", "")
                if cls == "selected_dribble":
                    stats["dribble_to_pass"] += 1
                elif cls.startswith("selected_pass"):
                    stats["pass_to_pass"] += 1
                recv = int(pc.get("receiver_unum", -1))
                if recv == 10:
                    stats["recv_10"] += 1
                elif recv == 11:
                    stats["recv_11"] += 1
                stats["gap_before"].append(gap_before)
                stats["gap_after"].append(gap_after)
                margin = int(pc.get("normalized_intercept_margin", 0) or 0)
                if margin > 20:
                    margin = int(pc.get("opponent_min_dif_cycle", 0) or 0)
                stats["margin"].append(margin)
                stats["mark"].append(float(pc.get("receiver_mark_dist", 0)))
                stats["dist_delta"].append(float(pc.get("expected_delta_dist_to_goal", 0)))
                carrier_abs = float(r.get("abs_y", 0))
                stats["abs_y_delta"].append(
                    carrier_abs - float(pc.get("target_abs_y", carrier_abs))
                )
                risk = classify_risk(pc)
                stats["risk"][risk] += 1
                changes_all.append(
                    {
                        "variant": variant,
                        "bonus": bonus,
                        "match": r.get("_match"),
                        "cycle": r.get("cycle"),
                        "selected_class": cls,
                        "selected_score": sel_score,
                        "pass_score": pass_score,
                        "gap_before": gap_before,
                        "gap_after": gap_after,
                        "receiver": recv,
                        "risk": risk,
                        "target_lane": pc.get("target_lane"),
                    }
                )
            results[variant][bonus] = stats

    bonus_totals = {b: results["A"][b]["changes"] for b in BONUSES}

    dribble_gaps = []
    for r in eligible:
        if r.get("selected_class") != "selected_dribble":
            continue
        pc = r.get("best_rescore_pass")
        if not pc:
            continue
        sel_score = float(r.get("selected_score", 0))
        pass_score = float(pc.get("score", 0))
        gap = sel_score - pass_score
        if gap <= 1e-6:
            continue
        min_bonus = None
        for b in BONUSES:
            if pass_score + b > sel_score:
                min_bonus = b
                break
        dribble_gaps.append(
            {
                "match": r.get("_match"),
                "cycle": r.get("cycle"),
                "gap_before": gap,
                "min_bonus_to_flip": min_bonus,
                "receiver": pc.get("receiver_unum"),
            }
        )

    return {
        "eligible": len(eligible),
        "rows_total": len(rows),
        "results": results,
        "bonus_totals": bonus_totals,
        "changes_all": changes_all,
        "dribble_gaps": dribble_gaps,
    }


def find_min_bonus_for_band(rep: dict, lo: int = 3, hi: int = 8) -> dict[str, Any]:  # noqa: D401
    """Smallest bonus (variant A) that flips between lo and hi decisions."""
    stats_a = rep["results"].get("A", {})
    for bonus in BONUSES:
        n = stats_a.get(bonus, {}).get("changes", 0)
        if lo <= n <= hi:
            return {"bonus": bonus, "variant": "A", "changes": n}
    best = None
    for bonus in BONUSES:
        n = stats_a.get(bonus, {}).get("changes", 0)
        if n > 0 and (best is None or abs(n - 5) < abs(best["changes"] - 5)):
            best = {"bonus": bonus, "variant": "A", "changes": n}
    return best or {}


def diagnose(rep: dict, eligible: int) -> list[str]:
    lines = []
    if eligible == 0:
        lines.append("Sem ciclos elegíveis; rodar lote com wing_support_pass_rescore_dryrun.")
        return lines
    dg = rep.get("dribble_gaps", [])
    if dg:
        mins = [g["min_bonus_to_flip"] for g in dg if g.get("min_bonus_to_flip")]
        if not mins:
            lines.append(
                f"Drible com passe rescoreável: {len(dg)} casos; nenhum vira com bônus ≤1.00 "
                f"(gaps {min(g['gap_before'] for g in dg):.1f}–{max(g['gap_before'] for g in dg):.1f})."
            )
        else:
            lines.append(f"Drible: menor bônus que vira algum caso = +{min(mins):.2f}.")
    min_b = find_min_bonus_for_band(rep)
    if min_b:
        lines.append(
            f"Variante A (passes wing/backward): +{min_b['bonus']:.2f} muda {min_b['changes']} decisões."
        )
    elif rep["bonus_totals"].get(1.0, 0) == 0:
        lines.append("Variante A: nenhuma mudança com bônus ≤1.00 quando o passe já perde no score.")
    a25 = rep["results"]["A"].get(0.25, {}).get("changes", 0)
    if a25 > 0:
        lines.append("+0.25 já altera passes não progressivos (wing/backward), não dribles.")
    if rep["results"]["D"].get(1.0, {}).get("changes", 0) == 0 and dg:
        lines.append("+1.00 na variante D (só drible) não muda nada — gap típico 2.8–5.6.")
    return lines or ["Ver tabela por variante."]


def print_bonus_table(rep: dict):
    print("\n### Por bônus (soma variantes A–E)")
    for bonus in BONUSES:
        print(f"- +{bonus:.2f}: {rep['bonus_totals'].get(bonus, 0)} mudanças (acumulado variantes)")

    print("\n### Variante A — qualquer forward seguro 10/11")
    for bonus in BONUSES:
        s = rep["results"]["A"][bonus]
        if s["changes"] == 0:
            continue
        gb = statistics.mean(s["gap_before"]) if s["gap_before"] else 0
        print(
            f"- +{bonus:.2f}: mudanças={s['changes']} "
            f"drible->pass={s['dribble_to_pass']} pass->pass={s['pass_to_pass']} "
            f"gap_before_mean={gb:.2f} risk={dict(s['risk'])}"
        )


def print_report(rep: dict, label: str, root: str):
    print(f"\n## {label}: {root}")
    print(f"- p9 wing 35-60 (choice_score): {rep.get('wing_cycles', '?')}")
    print(f"- com passe seguro 10/11: {rep.get('safe_pass_cycles', '?')}")
    print(f"- elegíveis para rescore (selected não progressivo 10/11): {rep['eligible']}")
    print_bonus_table(rep)
    for vk, vname in VARIANTS.items():
        print(f"\n### Variante {vk}: {vname}")
        for bonus in BONUSES:
            s = rep["results"][vk][bonus]
            if s["changes"] == 0:
                continue
            gb = statistics.mean(s["gap_before"]) if s["gap_before"] else 0
            ga = statistics.mean(s["gap_after"]) if s["gap_after"] else 0
            print(
                f"- +{bonus:.2f}: n={s['changes']} drible->pass={s['dribble_to_pass']} "
                f"pass->pass={s['pass_to_pass']} recv10={s['recv_10']} recv11={s['recv_11']} "
                f"gap_before={gb:.2f} gap_after={ga:.2f} "
                f"margin_mean={statistics.mean(s['margin']) if s['margin'] else 0:.1f} "
                f"mark_mean={statistics.mean(s['mark']) if s['mark'] else 0:.1f} "
                f"dist_delta_mean={statistics.mean(s['dist_delta']) if s['dist_delta'] else 0:.1f} "
                f"risk={dict(s['risk'])}"
            )
    mb = find_min_bonus_for_band(rep)
    print(f"\n### Menor bônus ~faixa 3–8 (variante A): {mb}")
    if rep.get("dribble_gaps"):
        print("### Drible: gap e menor bônus para virar (variante A)")
        for g in rep["dribble_gaps"]:
            print(f"  {g}")
    print("\n### Top 20 mudanças simuladas (variante A, menor bônus que muda)")
    top = [
        c
        for c in rep["changes_all"]
        if c["variant"] == "A" and c["bonus"] == (mb.get("bonus") or 0.5)
    ]
    top = sorted(top, key=lambda x: x["gap_before"])[:20]
    for t in top:
        print(f"  {t}")


def analyze_root(root: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(root, "match_*")))
    all_rows = []
    safe_pass_cycles = 0
    wing_cycles = 0
    for d in match_dirs:
        md = load_match_data(d)
        all_rows.extend(build_rows(md))
        for ch in md["choice"].values():
            dist = float(ch.get("dist_to_goal", 999))
            if not (35 < dist <= 60):
                continue
            wing_cycles += 1
            if ch.get("has_safe_pass_to_10_11"):
                safe_pass_cycles += 1
    rep = analyze_rows(all_rows)
    rep["wing_cycles"] = wing_cycles
    rep["safe_pass_cycles"] = safe_pass_cycles
    rep["root"] = root
    rep["matches"] = len(match_dirs)
    rep["dedicated"] = sum(1 for r in all_rows if r.get("_source") == "dryrun")
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# Wing Support Pass Rescore Dry-Run")
    print("## A. Lotes analisados")
    reps = []
    for label, root in args.batch:
        print(f"- {label}: {root}")
        if not os.path.isdir(root):
            continue
        rep = analyze_root(root)
        rep["label"] = label
        reps.append(rep)
        print_report(rep, label, root)

    print("\n## G. Diagnóstico")
    for rep in reps:
        print(f"\n### {rep['label']}")
        for line in diagnose(rep, rep["eligible"]):
            print(f"- {line}")

    print("\n## H. Próximo experimento (sem mudar gameplay)")
    print("- Habilitar log wing_support_pass_rescore_dryrun e repetir 3×300s baseline.")
    print("- Se +0.50 variante D mudar 3–8 dribles, testar flag dry-run in-game (não scoring global).")
    print("- Validar manualmente top casos medium/high risk antes de qualquer bônus real.")


if __name__ == "__main__":
    main()
