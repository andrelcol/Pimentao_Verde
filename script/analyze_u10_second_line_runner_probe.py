#!/usr/bin/env python3
"""Summarize u10_second_line_runner_probe logs from game-analysis archives."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    build_possessions,
    discover_matches,
    load_match_bundle,
    pct_f,
)
from analyze_half_space_attack_route_design_dryrun import load_jsonl  # noqa: E402

DEFAULT_OUTPUT = "/tmp/pv_debug/u10_second_line_runner_probe.txt"
PROBE_TYPE = "u10_second_line_runner_probe"


def load_probes(batch_root: str) -> list[dict]:
    rows: list[dict] = []
    for md in discover_matches(batch_root):
        mk = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != PROBE_TYPE:
                    continue
                r["_match"] = mk
                rows.append(r)
    return rows


def build_poss_map(batch_root: str) -> dict[str, str]:
    pmap: dict[str, str] = {}
    for md in discover_matches(batch_root):
        mk = os.path.basename(md)
        bundle = load_match_bundle(md)
        for p in build_possessions(bundle, batch_root):
            for c in range(p.start_cycle, p.end_cycle + 1):
                pmap[f"{mk}:{c}"] = f"{mk}:{p.start_cycle}"
    return pmap


def poss_key(row: dict, pmap: dict[str, str]) -> str:
    mk = row["_match"]
    c = int(row.get("cycle") or 0)
    return pmap.get(f"{mk}:{c}", f"{mk}:{c // 50 * 50}")


def flatten_policies(probes: list[dict]) -> list[dict]:
    out: list[dict] = []
    for p in probes:
        for pol in p.get("policies") or []:
            row = dict(pol)
            row["_match"] = p["_match"]
            row["cycle"] = p.get("cycle")
            row["context"] = p.get("context")
            row["trap_context"] = p.get("trap_context")
            out.append(row)
    return out


def audit_runtime_flags(batch_root: str) -> dict:
    smart = ga = probe = center = 0
    n = 0
    for md in discover_matches(batch_root):
        rt = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if not os.path.isfile(rt):
            continue
        n += 1
        with open(rt, encoding="utf-8") as f:
            data = json.load(f)
        chain = data.get("ChainAction") or {}
        ga_s = data.get("GameAnalysis") or {}
        if chain.get("UseSmartShoot") is True:
            smart += 1
        if ga_s.get("EnableGameAnalysisLog") is True:
            ga += 1
        if ga_s.get("EnableU10SecondLineRunnerProbe") is True:
            probe += 1
        if chain.get("UseCenterInsideSelectionPreference") is True:
            center += 1
    return {
        "checked": n,
        "use_smart_shoot": smart,
        "enable_game_analysis_log": ga,
        "enable_probe": probe,
        "center_inside_true": center,
    }


def verdict(data: dict) -> tuple[str, list[str]]:
    notes: list[str] = []
    poss = data["poss_total"]
    cand_poss = data["candidate_possessions"]
    trap_pct = pct_f(data["trap_context"], data["probe_count"] or 1)
    marked = pct_f(data["marked_bad"], data["policy_rows"] or 1)
    blocked = pct_f(data["path_blocked"], data["policy_rows"] or 1)
    inside = pct_f(data["inside_created"], data["policy_rows"] or 1)
    notes.append(
        f"candidate_poss={cand_poss} trap_context={trap_pct:.1f}% "
        f"marked_bad={marked:.1f}% inside={inside:.1f}%"
    )

    if cand_poss >= 15 and trap_pct < 55 and marked < 40 and inside >= 20:
        return "PASS", notes
    if cand_poss >= 8 or data["probe_count"] >= 20:
        return "MARGINAL", notes
    if data["probe_count"] == 0:
        return "FAIL", notes
    return "FAIL", notes


def run_summary(batch_root: str) -> dict:
    probes = load_probes(batch_root)
    pmap = build_poss_map(batch_root)
    policies = flatten_policies(probes)
    poss_total = len({v for v in pmap.values()})

    contexts = Counter(str(p.get("context") or "unknown") for p in probes)
    rejects = Counter(str(p.get("reject_reason") or "unknown") for p in policies)
    risk = Counter(str(p.get("risk_class") or "unknown") for p in policies)
    b2 = [p for p in policies if p.get("policy_name") == "B2"]
    b4 = [p for p in policies if p.get("policy_name") == "B4"]
    candidates = [p for p in policies if p.get("would_log_candidate")]
    cand_poss = {poss_key({"_match": p["_match"], "cycle": p["cycle"]}, pmap) for p in candidates}
    probe_poss = {poss_key(p, pmap) for p in probes}

    marks = [float(p["mark_dist_real"]) for p in policies if isinstance(p.get("mark_dist_real"), (int, float))]
    nearest = [
        float(p["nearest_opp_to_target"])
        for p in policies
        if isinstance(p.get("nearest_opp_to_target"), (int, float))
    ]
    u10_p9 = [
        float(p["u10_to_p9_after"])
        for p in policies
        if isinstance(p.get("u10_to_p9_after"), (int, float))
    ]
    u10_car = [
        float(p["u10_to_carrier_after"])
        for p in policies
        if isinstance(p.get("u10_to_carrier_after"), (int, float))
    ]

    def reach_stats(rows: list[dict], key: str) -> int:
        return sum(1 for p in rows if p.get(key) is True)

    trap_by_ctx: dict[str, int] = defaultdict(int)
    for p in probes:
        if p.get("trap_context"):
            trap_by_ctx[str(p.get("context") or "unknown")] += 1

    return {
        "batch_root": batch_root,
        "valid_matches": len(discover_matches(batch_root)),
        "poss_total": poss_total,
        "probes": probes,
        "probe_count": len(probes),
        "probe_possessions": len(probe_poss),
        "policy_rows": len(policies),
        "b2_count": len(b2),
        "b4_count": len(b4),
        "candidate_count": len(candidates),
        "candidate_possessions": len(cand_poss),
        "contexts": contexts,
        "rejects": rejects,
        "risk": risk,
        "reach_T15": reach_stats(policies, "reach_T15"),
        "reach_T10": reach_stats(policies, "reach_T10"),
        "reach_T8": reach_stats(policies, "reach_T8"),
        "reach_T5": reach_stats(policies, "reach_T5"),
        "marked_bad": sum(1 for p in policies if p.get("marked_bad")),
        "path_blocked": sum(1 for p in policies if p.get("path_blocked")),
        "inside_created": sum(1 for p in policies if p.get("inside_option_created")),
        "triangle_improved": sum(1 for p in policies if p.get("triangle_improved")),
        "trap_context": sum(1 for p in probes if p.get("trap_context")),
        "trap_prone": sum(1 for p in policies if p.get("risk_class") == "trap_prone"),
        "trap_by_ctx": dict(trap_by_ctx),
        "marks": marks,
        "nearest": nearest,
        "u10_p9": u10_p9,
        "u10_car": u10_car,
        "flags": audit_runtime_flags(batch_root),
    }


def format_report(data: dict, vrd: str, vnotes: list[str]) -> str:
    lines: list[str] = []

    def w(s: str = "") -> None:
        lines.append(s)

    w("=" * 72)
    w("U10SecondLineRunnerProbe summary")
    w("=" * 72)
    w("")
    w("## A. Dados")
    w(f"  batch: {data['batch_root']}")
    w(f"  valid matches: {data['valid_matches']}")
    w(f"  possessions: {data['poss_total']}")
    w(f"  probe events: {data['probe_count']}")
    w("")
    w("## B. Emissão")
    w(f"  unique possessions (probe): {data['probe_possessions']}")
    w(f"  context distribution:")
    for k, v in data["contexts"].most_common():
        w(f"    {k}: {v}")
    w("")
    w("## C. Policies")
    w(f"  B2 rows: {data['b2_count']}")
    w(f"  B4 rows: {data['b4_count']}")
    w(f"  would_log_candidate: {data['candidate_count']} ({data['candidate_possessions']} poss)")
    w("  reject reasons:")
    for k, v in data["rejects"].most_common(12):
        w(f"    {k}: {v}")
    w("  risk_class:")
    for k, v in data["risk"].most_common():
        w(f"    {k}: {v}")
    w("")
    w("## D. Timing")
    den = data["policy_rows"] or 1
    w(f"  T15: {data['reach_T15']}/{den} ({pct_f(data['reach_T15'], den):.1f}%)")
    w(f"  T10: {data['reach_T10']}/{den} ({pct_f(data['reach_T10'], den):.1f}%)")
    w(f"  T8: {data['reach_T8']}/{den} ({pct_f(data['reach_T8'], den):.1f}%)")
    w(f"  T5: {data['reach_T5']}/{den} ({pct_f(data['reach_T5'], den):.1f}%)")
    w("")
    w("## E. Safety/mark")
    marks = data["marks"]
    if marks:
        w(f"  mark_dist med={statistics.median(marks):.2f} avg={statistics.mean(marks):.2f}")
    w(f"  marked_bad: {data['marked_bad']}")
    w(f"  path_blocked: {data['path_blocked']}")
    nearest = data["nearest"]
    if nearest:
        w(f"  nearest_opp_to_target med={statistics.median(nearest):.2f}")
    w("")
    w("## F. Trap")
    w(f"  trap_context events: {data['trap_context']}/{data['probe_count'] or 1}")
    w(f"  trap_prone policy rows: {data['trap_prone']}")
    for k, v in sorted(data["trap_by_ctx"].items(), key=lambda x: -x[1]):
        w(f"    {k}: {v}")
    w("")
    w("## G. Shape")
    w(f"  inside_option_created: {data['inside_created']}")
    w(f"  triangle_improved: {data['triangle_improved']}")
    u10_p9 = data["u10_p9"]
    u10_car = data["u10_car"]
    if u10_p9:
        w(f"  u10_to_p9_after med={statistics.median(u10_p9):.2f}")
    if u10_car:
        w(f"  u10_to_carrier_after med={statistics.median(u10_car):.2f}")
    w("")
    w("## H. Runtime flags")
    fl = data["flags"]
    w(f"  matches checked: {fl['checked']}")
    w(f"  UseSmartShoot=true: {fl['use_smart_shoot']}")
    w(f"  EnableGameAnalysisLog=true: {fl['enable_game_analysis_log']}")
    w(f"  EnableU10SecondLineRunnerProbe=true: {fl['enable_probe']}")
    w(f"  UseCenterInsideSelectionPreference=true: {fl['center_inside_true']}")
    w("")
    w("## I. Verdict")
    w(f"  {vrd}")
    for n in vnotes:
        w(f"    {n}")
    w("")
    w("## J. Próximo passo")
    if vrd == "PASS":
        w("  Propor log-only extendido ou sanity movement extremamente gated")
    elif vrd == "MARGINAL":
        w("  Ajustar probe/gates; instrumentação adicional; não behavior")
    else:
        w("  Descartar U10 runner ou corrigir hook/emissão; voltar CenterInsideSelectionPreference")
    w("")
    w("=" * 72)
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-root", required=True)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    batch_root = os.path.abspath(args.batch_root)
    data = run_summary(batch_root)
    vrd, vnotes = verdict(data)
    report = format_report(data, vrd, vnotes)

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"Wrote {args.output} (verdict={vrd}, probes={data['probe_count']})")
    return {"PASS": 0, "MARGINAL": 2, "FAIL": 1}.get(vrd, 1)


if __name__ == "__main__":
    raise SystemExit(main())
