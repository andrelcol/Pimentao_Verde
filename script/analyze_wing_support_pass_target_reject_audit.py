#!/usr/bin/env python3
"""Analyze why better wing support pass targets fail checkers."""

from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter, defaultdict
from typing import Any

ALT_KINDS = [
    "receiver_plus_2m_forward",
    "receiver_plus_4m_forward",
    "receiver_plus_2m_center",
    "receiver_plus_4m_center",
    "receiver_plus_2m_diag_forward_center",
    "receiver_plus_4m_diag_forward_center",
    "half_space_ahead_of_9",
]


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


def load_root(root: str) -> list[dict]:
    rows: list[dict] = []
    for d in sorted(glob.glob(os.path.join(root, "match_*"))):
        mid = os.path.basename(d)
        for f in glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                if r.get("type") != "wing_support_pass_target_reject_audit":
                    continue
                r["_match"] = mid
                rows.append(r)
    return rows


def flatten_alts(rows: list[dict]) -> list[dict]:
    out: list[dict] = []
    for row in rows:
        cycle = int(row.get("cycle", -1))
        match = row.get("_match", "")
        for recv in row.get("receivers", []):
            gen = recv.get("best_generated_pass")
            for alt in recv.get("alternative_rejects", []):
                a = dict(alt)
                a["_match"] = match
                a["_cycle"] = cycle
                a["_receiver_unum"] = recv.get("receiver_unum")
                a["_has_generated"] = gen is not None
                if gen:
                    a["_gen_x"] = gen.get("target_x")
                    a["_gen_lane"] = gen.get("target_lane")
                out.append(a)
    return out


def analyze_root(root: str) -> dict[str, Any]:
    rows = load_root(root)
    alts = flatten_alts(rows)
    reasons = Counter(a.get("reject_reason", "unknown") for a in alts)
    simple_reasons = Counter(a.get("simple_reject_reason", "unknown") for a in alts)
    strict_reasons = Counter(a.get("strict_reject_reason", "unknown") for a in alts)
    by_recv = Counter(a["_receiver_unum"] for a in alts)
    by_kind = Counter(a.get("alt_kind", "unknown") for a in alts)
    pass_ok = sum(1 for a in alts if a.get("pass_check_ok"))
    strict_ok = sum(1 for a in alts if a.get("strict_accepted"))
    safe_proxy = sum(1 for a in alts if a.get("safe_with_noise_proxy"))
    on_grid = sum(1 for a in alts if a.get("found_in_generated_courses"))

  # close calls: strict margin -1..1 or simple cone within 3 deg of threshold
    close_fail: list[dict] = []
    clear_intercept: list[dict] = []
    for a in alts:
        margin = float(a.get("safety_margin", -99))
        cone = float(a.get("simple_pass_course_cone_deg", 0))
        thr = float(a.get("simple_eval_threshold_deg", 0))
        gap = float(a.get("base_gap_vs_generated", 0))
        item = {
            "match": a["_match"],
            "cycle": a["_cycle"],
            "recv": a["_receiver_unum"],
            "kind": a.get("alt_kind"),
            "reject": a.get("reject_reason"),
            "margin": margin,
            "cone": cone,
            "thr": thr,
            "base_gap": gap,
            "opp_path": a.get("nearest_opponent_to_path"),
        }
        if a.get("reject_reason") in (
            "opponent_intercepts_before_receiver",
            "opponent_same_cycle",
            "path_blocked",
            "target_congested",
        ):
            clear_intercept.append(item)
        if (
            a.get("reject_reason") == "angle_invalid"
            and thr > 0
            and cone <= thr + 3.0
        ) or (-2 <= margin <= 1):
            close_fail.append(item)

    close_fail.sort(key=lambda x: (-x["base_gap"], x["margin"]))
    clear_intercept.sort(key=lambda x: -x["base_gap"])

    gen_vs_alt: list[dict] = []
    for row in rows:
        for recv in row.get("receivers", []):
            gen = recv.get("best_generated_pass")
            if not gen:
                continue
            for alt in recv.get("alternative_rejects", []):
                gen_vs_alt.append(
                    {
                        "cycle": row.get("cycle"),
                        "recv": recv.get("receiver_unum"),
                        "gen_x": gen.get("target_x"),
                        "gen_safe": gen.get("safe_with_noise"),
                        "gen_margin": gen.get("safety_margin"),
                        "alt_kind": alt.get("alt_kind"),
                        "alt_x": alt.get("target_x"),
                        "alt_reject": alt.get("reject_reason"),
                        "alt_margin": alt.get("safety_margin"),
                    }
                )

    return {
        "root": root,
        "matches": len({r["_match"] for r in rows}),
        "audit_cycles": len(rows),
        "alt_rows": len(alts),
        "pass_check_ok": pass_ok,
        "strict_accepted": strict_ok,
        "safe_with_noise_proxy": safe_proxy,
        "found_in_generated_courses": on_grid,
        "reject_reasons": dict(reasons),
        "simple_reject_reasons": dict(simple_reasons),
        "strict_reject_reasons": dict(strict_reasons),
        "by_receiver": dict(by_recv),
        "by_alt_kind": dict(by_kind),
        "close_fail": close_fail[:20],
        "clear_intercept": clear_intercept[:20],
        "gen_vs_alt": gen_vs_alt[:15],
    }


def diagnose(rep: dict) -> list[str]:
    lines: list[str] = []
    if rep["alt_rows"] == 0:
        lines.append("Sem eventos reject_audit; rodar lote com binário atualizado.")
        return lines
    r = rep["reject_reasons"]
    if r.get("angle_invalid", 0) >= rep["alt_rows"] // 3:
        lines.append("SimplePassChecker: cone de passe estreito (angle_invalid) domina.")
    if r.get("opponent_intercepts_before_receiver", 0) + r.get("opponent_same_cycle", 0) > rep[
        "alt_rows"
    ] // 3:
        lines.append("StrictCheck: interceptação (o_step <= step) é o gargalo principal.")
    if r.get("target_congested", 0) > 0:
        lines.append("Oponente muito perto do alvo (target_congested).")
    if rep["found_in_generated_courses"] == 0 and rep["strict_accepted"] == 0:
        lines.append(
            "Alvos melhores não estão no grid do gerador (lead angles) — dry-run força strictLead."
        )
    if rep["pass_check_ok"] > 0 and rep["safe_with_noise_proxy"] == 0:
        lines.append("Alguns passam SimplePass mas falham safeWithNoise no StrictCheck.")
    if rep["pass_check_ok"] == 0:
        lines.append("Nenhum alvo alternativo passa SimplePassChecker — caminho bloqueado antes do Strict.")
    return lines or ["Ver contagens por motivo."]


def recommend(rep: dict) -> list[str]:
    r = rep["reject_reasons"]
    if r.get("angle_invalid", 0) > r.get("opponent_intercepts_before_receiver", 0):
        return [
            "Próximo: log por oponente no cone (qual unum estreita pass_course_cone) nos ciclos half_space_ahead.",
            "Avaliar se lead grid incluiria o ponto com ângulo mais largo (só log, sem gerar candidato).",
        ]
    if r.get("opponent_intercepts_before_receiver", 0) > 0:
        return [
            "Próximo: log predictOpponentsReachStep para blocking_opponent_unum nos alvos +4m forward.",
            "Correlacionar com posição do marcador no segmento 9→alvo.",
        ]
    return [
        "Próximo: ampliar lote para ciclos críticos 328/337 com reject_audit.",
    ]


def print_report(rep: dict, label: str):
    print(f"\n## {label}")
    print(f"- matches: {rep['matches']}")
    print(f"- ciclos com alvos melhores auditados: {rep['audit_cycles']}")
    print(f"- alvos alternativos testados: {rep['alt_rows']}")
    print(f"- pass_check_ok (Simple): {rep['pass_check_ok']}")
    print(f"- strict_accepted: {rep['strict_accepted']}")
    print(f"- safe_with_noise_proxy: {rep['safe_with_noise_proxy']}")
    print(f"- found_in_generated_courses: {rep['found_in_generated_courses']}")
    print(f"- reject_reasons: {rep['reject_reasons']}")
    print(f"- simple_reject_reasons: {rep['simple_reject_reasons']}")
    print(f"- strict_reject_reasons: {rep['strict_reject_reasons']}")
    print(f"- by_receiver: {rep['by_receiver']}")
    print(f"- by_alt_kind: {rep['by_alt_kind']}")
    print("- top close_fail:")
    for x in rep["close_fail"]:
        print(f"  {x}")
    print("- top clear_intercept:")
    for x in rep["clear_intercept"]:
        print(f"  {x}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# Wing Support Pass Target Reject Audit")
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
        merged_alts = sum(r["alt_rows"] for r in reps)
        merged = {
            "label": "merged",
            "matches": sum(r["matches"] for r in reps),
            "audit_cycles": sum(r["audit_cycles"] for r in reps),
            "alt_rows": merged_alts,
            "pass_check_ok": sum(r["pass_check_ok"] for r in reps),
            "strict_accepted": sum(r["strict_accepted"] for r in reps),
            "safe_with_noise_proxy": sum(r["safe_with_noise_proxy"] for r in reps),
            "found_in_generated_courses": sum(r["found_in_generated_courses"] for r in reps),
            "reject_reasons": dict(
                sum((Counter(r["reject_reasons"]) for r in reps), Counter())
            ),
            "simple_reject_reasons": dict(
                sum((Counter(r["simple_reject_reasons"]) for r in reps), Counter())
            ),
            "strict_reject_reasons": dict(
                sum((Counter(r["strict_reject_reasons"]) for r in reps), Counter())
            ),
            "by_receiver": dict(
                sum((Counter(r["by_receiver"]) for r in reps), Counter())
            ),
            "by_alt_kind": dict(sum((Counter(r["by_alt_kind"]) for r in reps), Counter())),
            "close_fail": sorted(
                [x for r in reps for x in r["close_fail"]],
                key=lambda x: -x["base_gap"],
            )[:20],
            "clear_intercept": sorted(
                [x for r in reps for x in r["clear_intercept"]],
                key=lambda x: -x["base_gap"],
            )[:20],
            "gen_vs_alt": [],
        }
        print_report(merged, "merged")

    print("\n## I. Diagnóstico")
    for rep in reps:
        print(f"\n### {rep['label']}")
        for line in diagnose(rep):
            print(f"- {line}")

    print("\n## J. Próximo experimento")
    if reps:
        target = reps[0] if len(reps) == 1 else merged
        for line in recommend(target):
            print(f"- {line}")


if __name__ == "__main__":
    main()
