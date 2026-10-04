#!/usr/bin/env python3
"""Audit generated pass targets vs hypothetical alternatives for 10/11."""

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
    audit: dict[int, dict] = {}
    choice: dict[int, dict] = {}

    for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type")
            r["_match"] = mid
            c = int(r.get("cycle", -1))
            if t == "wing_support_pass_target_audit":
                audit[c] = r
            elif t == "wing_progression_choice_score":
                choice[c] = r

    return {"match_id": mid, "audit": audit, "choice": choice}


def best_generated(recv: dict) -> dict | None:
    if recv.get("best_generated_pass"):
        return recv["best_generated_pass"]
    gen_list = recv.get("generated_passes") or []
    best = None
    for p in gen_list:
        sc = float(p.get("score", p.get("chain_score", -1e10)) or -1e10)
        if best is None or sc > float(best.get("score", best.get("chain_score", -1e10)) or -1e10):
            best = p
    return best


def pick_best_alt(alts: list[dict], *, safe_only: bool = False) -> dict | None:
    best = None
    for a in alts:
        if not a.get("target_valid_in_field"):
            continue
        if safe_only and not a.get("safe_with_noise_proxy"):
            continue
        bx = float(a.get("expected_base_field_score", -1e10))
        if best is None or bx > float(best.get("expected_base_field_score", -1e10)):
            best = a
    return best


def analyze_root(root: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(root, "match_*")))
    receiver_rows: list[dict] = []
    cycle_rows: list[dict] = []
    choice_with_pass = 0
    audit_overlaps_choice = 0

    for d in match_dirs:
        md = load_match_data(d)
        for cycle, row in md["audit"].items():
            row = dict(row)
            row["_match"] = md["match_id"]
            row["_cycle"] = cycle
            cycle_rows.append(row)
            if cycle in md["choice"]:
                audit_overlaps_choice += 1
            for recv in row.get("receivers", []):
                recv = dict(recv)
                recv["_match"] = md["match_id"]
                recv["_cycle"] = cycle
                receiver_rows.append(recv)
        for cyc, ch in md["choice"].items():
            if ch.get("has_safe_pass_to_10_11") or ch.get("pass_to_10_11_candidate_count", 0) > 0:
                choice_with_pass += 1

    gen_behind = 0
    gen_wing = 0
    gen_with_pass = 0
    alt_improve_x = 0
    alt_improve_central = 0
    alt_safe_better = 0
    classifications = Counter()
    safe_and_better: list[dict] = []
    better_unsafe: list[dict] = []
    no_gen_but_safe_alt: list[dict] = []

    for recv in receiver_rows:
        cls = recv.get("classification", "unknown")
        classifications[cls] += 1
        best_gen = best_generated(recv)
        alts = recv.get("alternative_targets", [])
        best_alt = pick_best_alt(alts)
        best_alt_safe = pick_best_alt(alts, safe_only=True)

        if best_gen and best_gen.get("target_valid_in_field"):
            gen_with_pass += 1
            gx = float(best_gen.get("predicted_ball_x", best_gen.get("target_x", 0)) or 0)
            glane = best_gen.get("target_lane", "")
            if glane == "wing":
                gen_wing += 1
            recv_x = float((recv.get("receiver_pos") or {}).get("x", 0))
            if gx < recv_x + 1.0:
                gen_behind += 1
        else:
            gx = 0.0
            glane = ""

        if best_alt and best_gen:
            if float(best_alt.get("predicted_ball_x", 0)) > gx + 0.5:
                alt_improve_x += 1
            if best_alt.get("target_lane") in ("center", "half_space") and glane == "wing":
                alt_improve_central += 1

        if best_alt_safe:
            gen_base = float(
                (best_gen or {}).get(
                    "expected_base_field_score",
                    (best_gen or {}).get("base_field_score", 0),
                )
                or 0
            )
            gap = float(best_alt_safe.get("expected_base_field_score", 0)) - gen_base
            if gap > 0.25:
                alt_safe_better += 1
            if cls == "better_target_exists_and_safe":
                safe_and_better.append(
                    {
                        "match": recv["_match"],
                        "cycle": recv["_cycle"],
                        "recv": recv.get("receiver_unum"),
                        "has_gen": bool(best_gen),
                        "gen_kind": (best_gen or {}).get("kind"),
                        "gen_x": gx,
                        "gen_lane": glane,
                        "alt_kind": best_alt_safe.get("kind"),
                        "alt_x": best_alt_safe.get("predicted_ball_x"),
                        "alt_lane": best_alt_safe.get("target_lane"),
                        "base_gap": gap,
                    }
                )
            if cls == "no_generated_pass_to_receiver" and best_alt_safe.get("safe_with_noise_proxy"):
                no_gen_but_safe_alt.append(
                    {
                        "match": recv["_match"],
                        "cycle": recv["_cycle"],
                        "recv": recv.get("receiver_unum"),
                        "alt_kind": best_alt_safe.get("kind"),
                        "alt_base": best_alt_safe.get("expected_base_field_score"),
                    }
                )

        if cls == "better_target_exists_but_unsafe" and best_alt:
            better_unsafe.append(
                {
                    "match": recv["_match"],
                    "cycle": recv["_cycle"],
                    "recv": recv.get("receiver_unum"),
                    "gen_x": gx,
                    "alt_kind": best_alt.get("kind"),
                    "alt_x": best_alt.get("predicted_ball_x"),
                    "pass_check": best_alt.get("simple_pass_check_ok"),
                    "safe_proxy": best_alt.get("safe_with_noise_proxy"),
                    "opp_path": best_alt.get("nearest_opp_to_path"),
                }
            )

    n_recv = len(receiver_rows)
    return {
        "root": root,
        "matches": len(match_dirs),
        "dedicated_cycles": len(cycle_rows),
        "receiver_slots": n_recv,
        "slots_with_generated_pass": gen_with_pass,
        "choice_cycles_with_pass_10_11": choice_with_pass,
        "audit_choice_overlap": audit_overlaps_choice,
        "classifications": dict(classifications),
        "gen_wing": gen_wing,
        "gen_behind_receiver": gen_behind,
        "alt_improve_x": alt_improve_x,
        "alt_improve_central": alt_improve_central,
        "alt_safe_better_base": alt_safe_better,
        "safe_and_better": sorted(safe_and_better, key=lambda x: -x["base_gap"])[:20],
        "better_unsafe": sorted(
            better_unsafe,
            key=lambda x: float(x.get("alt_x", 0) or 0) - float(x.get("gen_x", 0) or 0),
            reverse=True,
        )[:20],
        "no_gen_safe_alt": no_gen_but_safe_alt[:10],
        "critical_cycles_found": sum(1 for r in cycle_rows if int(r.get("_cycle", -1)) in CRITICAL_CYCLES),
    }


def diagnose(rep: dict) -> list[str]:
    lines: list[str] = []
    if rep["dedicated_cycles"] == 0:
        lines.append("Sem eventos wing_support_pass_target_audit; rodar lote com binário atualizado.")
        return lines

    c = rep["classifications"]
    n = max(1, rep["receiver_slots"])

    if c.get("no_generated_pass_to_receiver", 0) > n // 4:
        lines.append(
            "Gerador não produz passe para 10/11 em muitos ciclos elegíveis — "
            "problema de geração/filtro antes de alvo conservador."
        )
    if c.get("better_target_exists_and_safe", 0) > 0:
        lines.append(
            f"{c['better_target_exists_and_safe']} slots com alvo alternativo melhor em base_field "
            "e seguro (proxy) vs o gerado."
        )
    if c.get("better_target_exists_but_unsafe", 0) >= max(1, c.get("generated_target_already_best", 0)):
        lines.append(
            "Alvo hipotético melhor em X/centralidade existe, mas SimplePassChecker/proxy marca inseguro — "
            "gerador conservador + path safety."
        )
    if c.get("generated_target_already_best", 0) > n // 3:
        lines.append(
            "Entre passes gerados, o alvo escolhido já é competitivo em expected_base_field (dry-run)."
        )
    if rep["gen_wing"] > max(1, rep["slots_with_generated_pass"]) // 2:
        lines.append("Alvos gerados frequentemente prevêem bola ainda em lane wing.")
    if rep["alt_improve_x"] > n // 2:
        lines.append(
            "Hipóteses com maior ball_x existem — o field evaluator favoreceria se fossem candidatos reais."
        )
    if c.get("receiver_too_marked", 0) + c.get("receiver_position_not_good_enough", 0) > n // 3:
        lines.append("Receptor 10/11 mal posicionado ou marcado — suporte/off-ball limita antes do alvo.")
    if c.get("path_blocked", 0) > 0:
        lines.append("Caminho bloqueado em hipóteses forward — strict_check / oponentes no segmento.")

    if rep["slots_with_generated_pass"] == 0 and rep["receiver_slots"] > 0:
        lines.append(
            "Nenhum passe gerado para 10/11 nos ciclos auditados — correlacionar com wing_progression_choice_score."
        )
    if rep.get("no_gen_safe_alt"):
        lines.append(
            f"{len(rep['no_gen_safe_alt'])} casos sem passe gerado mas com alvo alternativo seguro (proxy)."
        )

    return lines or ["Ver métricas nas seções C–H."]


def recommend(rep: dict) -> list[str]:
    c = rep["classifications"]
    if c.get("better_target_exists_and_safe", 0) > 3:
        return [
            "Próximo: log dry-run no StrictCheckPassGenerator — por que lead/through não emitem "
            "alvos half_space_ahead / +4m forward (sem inserir candidato).",
            "Não alterar evaluator global antes de confirmar passes geráveis.",
        ]
    if c.get("no_generated_pass_to_receiver", 0) > c.get("generated_target_already_best", 0):
        return [
            "Próximo: auditar filtros do gerador (receiver reach, offside, danger) nos ciclos sem candidato.",
            "Correlacionar com AdvancedOffensiveSupport — 10/11 fora de zona progressiva.",
        ]
    if c.get("better_target_exists_but_unsafe", 0) > c.get("better_target_exists_and_safe", 0):
        return [
            "Próximo: log opponent-to-path e intercept nos alvos forward (+4m, half_space_ahead).",
            "Problema parece safety/path, não só ball_x no evaluator.",
        ]
    return [
        "Próximo: ampliar lote até cobrir ciclos críticos (328, 337, 341) com passes gerados.",
        "Correlacionar generated_target_already_best com pass_type (lead vs direct).",
    ]


def print_report(rep: dict, label: str):
    n = max(1, rep["receiver_slots"])
    print(f"\n## {label}")
    print(f"- matches: {rep['matches']}")
    print(f"- ciclos audit (p9 wing 35–60): {rep['dedicated_cycles']}")
    print(f"- slots receiver 10/11: {rep['receiver_slots']}")
    print(f"- slots com passe gerado: {rep['slots_with_generated_pass']}")
    print(f"- ciclos choice_score com passe 10/11 (mesmo lote): {rep['choice_cycles_with_pass_10_11']}")
    print(f"- classificações: {rep['classifications']}")
    if rep["slots_with_generated_pass"]:
        print(
            f"- alvos gerados wing: {rep['gen_wing']}/{rep['slots_with_generated_pass']} "
            f"({100 * rep['gen_wing'] / rep['slots_with_generated_pass']:.0f}%)"
        )
        print(f"- alvos gerados atrás do receptor (x < recv+1): {rep['gen_behind_receiver']}")
    print(f"- alternativas com ball_x maior (+0.5): {rep['alt_improve_x']}/{n}")
    print(f"- alternativas mais centrais (half/center vs gen wing): {rep['alt_improve_central']}/{n}")
    print(f"- alternativas safe com base melhor (+0.25): {rep['alt_safe_better_base']}/{n}")
    print("- top 20 better_target_exists_and_safe:")
    for x in rep["safe_and_better"]:
        print(f"  {x}")
    print("- top 20 better_target_exists_but_unsafe:")
    for x in rep["better_unsafe"]:
        print(f"  {x}")
    if rep.get("no_gen_safe_alt"):
        print("- amostra no_generated_pass mas alt seguro:")
        for x in rep["no_gen_safe_alt"]:
            print(f"  {x}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# Wing Support Pass Target Audit")
    print("## A. Lotes analisados")
    reps = []
    for label, root in args.batch:
        print(f"- {label}: {root}")
        if os.path.isdir(root):
            rep = analyze_root(root)
            rep["label"] = label
            reps.append(rep)
            print_report(rep, label)

    if len(reps) > 1:
        merged = {
            "label": "merged",
            "matches": sum(r["matches"] for r in reps),
            "dedicated_cycles": sum(r["dedicated_cycles"] for r in reps),
            "receiver_slots": sum(r["receiver_slots"] for r in reps),
            "slots_with_generated_pass": sum(r["slots_with_generated_pass"] for r in reps),
            "choice_cycles_with_pass_10_11": sum(r["choice_cycles_with_pass_10_11"] for r in reps),
            "classifications": dict(
                sum((Counter(r["classifications"]) for r in reps), Counter())
            ),
            "gen_wing": sum(r["gen_wing"] for r in reps),
            "gen_behind_receiver": sum(r["gen_behind_receiver"] for r in reps),
            "alt_improve_x": sum(r["alt_improve_x"] for r in reps),
            "alt_improve_central": sum(r["alt_improve_central"] for r in reps),
            "alt_safe_better_base": sum(r["alt_safe_better_base"] for r in reps),
            "safe_and_better": sorted(
                [x for r in reps for x in r["safe_and_better"]],
                key=lambda x: -x["base_gap"],
            )[:20],
            "better_unsafe": sorted(
                [x for r in reps for x in r["better_unsafe"]],
                key=lambda x: float(x.get("alt_x", 0) or 0) - float(x.get("gen_x", 0) or 0),
                reverse=True,
            )[:20],
            "no_gen_safe_alt": [x for r in reps for x in r.get("no_gen_safe_alt", [])][:10],
            "critical_cycles_found": sum(r["critical_cycles_found"] for r in reps),
        }
        print_report(merged, "merged (todos os lotes)")

    print("\n## I. Diagnóstico")
    for rep in reps:
        print(f"\n### {rep['label']}")
        for line in diagnose(rep):
            print(f"- {line}")

    print("\n## J. Próximo experimento (sem mudar comportamento)")
    if reps:
        for line in recommend(reps[0] if len(reps) == 1 else merged):
            print(f"- {line}")


if __name__ == "__main__":
    main()
