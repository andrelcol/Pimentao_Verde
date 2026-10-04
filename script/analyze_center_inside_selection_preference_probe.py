#!/usr/bin/env python3
"""
Summarize center_inside_selection_preference_probe logs from game-analysis archives.

No runtime changes. Reads existing archives only.
"""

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

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129"
)
DEFAULT_OUTPUT = "/tmp/pv_debug/center_inside_selection_preference_probe.txt"
REF_AUDIT = "/tmp/pv_debug/center_recycle_inside_selection_audit.txt"
PROBE_TYPE = "center_inside_selection_preference_probe"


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
            pk = f"{mk}:{p.start_cycle}"
            for c in range(p.start_cycle, p.end_cycle + 1):
                pmap[f"{mk}:{c}"] = pk
    return pmap


def poss_key(row: dict, pmap: dict[str, str] | None = None) -> str:
    mk = row["_match"]
    c = int(row.get("cycle") or 0)
    if pmap:
        return pmap.get(f"{mk}:{c}", f"{mk}:{c // 50 * 50}")
    return f"{mk}:{c // 50 * 50}"


def run_summary(batch_root: str) -> dict:
    probes = load_probes(batch_root)
    pmap = build_poss_map(batch_root)
    override = [p for p in probes if p.get("would_override")]
    reject = Counter(p.get("reject_reason") or "unknown" for p in probes if not p.get("would_override"))
    gaps = [float(p.get("inside_score_gap") or 0) for p in probes]
    ov_gaps = [float(p.get("inside_score_gap") or 0) for p in override]
    ov_ranks = [int(p.get("inside_rank") or 0) for p in override if int(p.get("inside_rank") or 0) > 0]
    ov_marked = sum(1 for p in override if str(p.get("inside_quality") or "") == "receiver_marked")
    ranks = [int(p.get("inside_rank") or 0) for p in probes if int(p.get("inside_rank") or 0) > 0]
    sel_eval = [float(p.get("selected_eval") or 0) for p in probes]
    in_eval = [float(p.get("inside_eval") or 0) for p in probes]
    recv = Counter(int(p.get("inside_receiver") or 0) for p in probes if int(p.get("inside_receiver") or 0) > 0)
    qual = Counter(str(p.get("inside_quality") or "unknown") for p in probes)
    lanes = Counter(str(p.get("lane") or "unknown") for p in probes)
    sel_actions = Counter(str(p.get("selected_action") or "") for p in probes)
    poss_all = {poss_key(p, pmap) for p in probes}
    poss_override = {poss_key(p, pmap) for p in override}
    poss_total = len({v for v in pmap.values()})
    marked = sum(
        1 for p in probes
        if str(p.get("inside_quality") or "") == "receiver_marked"
    )
    return {
        "batch_root": batch_root,
        "match_count": len(set(p["_match"] for p in probes)),
        "valid_matches": len(discover_matches(batch_root)),
        "poss_total": poss_total,
        "probes": probes,
        "probe_count": len(probes),
        "override_count": len(override),
        "poss_all": len(poss_all),
        "poss_override": len(poss_override),
        "gaps": gaps,
        "ov_gaps": ov_gaps,
        "ov_ranks": ov_ranks,
        "ov_marked": ov_marked,
        "ranks": ranks,
        "sel_eval": sel_eval,
        "in_eval": in_eval,
        "recv": recv,
        "qual": qual,
        "lanes": lanes,
        "sel_actions": sel_actions,
        "reject": reject,
        "marked": marked,
    }


def format_report(data: dict) -> str:
    lines: list[str] = []
    w = lines.append
    n = data["probe_count"]

    w("=" * 72)
    w("CenterInsideSelectionPreferenceProbe summary")
    w("=" * 72)
    w("")
    w("## A. Dados")
    w(f"  batch: {data['batch_root']}")
    w(f"  matches with probes: {data['match_count']} / {data['valid_matches']} valid")
    w(f"  possessions total: {data['poss_total']}")
    w(f"  probe events: {n}")
    w(f"  ref audit [{'OK' if os.path.isfile(REF_AUDIT) else 'MISS'}] {REF_AUDIT}")
    w("")

    w("## B. Respostas")
    w(f"  1. gate log-only disparou: {n} eventos")
    w(f"  2. posses únicas (proxy): {data['poss_all']}")
    w("  3. receivers:")
    for u, c in data["recv"].most_common():
        w(f"      u{u}: {c}")
    gaps = data["gaps"]
    if gaps:
        w(f"  4. score gap avg={statistics.mean(gaps):.2f} med={statistics.median(gaps):.2f}")
    ranks = data["ranks"]
    if ranks:
        w(f"  5. inside rank avg={statistics.mean(ranks):.1f} med={statistics.median(ranks):.1f}")
    w(f"  6. would_override=true: {data['override_count']} ({pct_f(data['override_count'], n or 1):.1f}%)")
    w(f"     poss override: {data['poss_override']}")
    w("  7. rejeitados por motivo:")
    for k, c in data["reject"].most_common():
        w(f"      {k}: {c}")
    w("  8. qualidade inside:")
    for k, c in data["qual"].most_common():
        w(f"      {k}: {c}")
    w("  selected actions:")
    for k, c in data["sel_actions"].most_common():
        w(f"      {k}: {c}")
    w("  lanes:")
    for k, c in data["lanes"].most_common():
        w(f"      {k}: {c}")
    if data["sel_eval"]:
        w(f"  selected_eval avg={statistics.mean(data['sel_eval']):.2f}")
    if data["in_eval"]:
        w(f"  inside_eval avg={statistics.mean(data['in_eval']):.2f}")
    w(f"  receiver_marked events: {data['marked']}")
    w("")

    w("## C. Comparação audit anterior")
    w("  CenterRecycleInsideSelectionAudit: safe NS ~82 ev / 43 poss, gap med ~0.22")
    if n == 0:
        w("  corpus atual: 0 probes — requer nova coleta com binário instrumentado")
    elif data["poss_override"] >= 15:
        w(f"  volume override poss={data['poss_override']} confirma audit (≥15)")
    else:
        w(f"  volume override poss={data['poss_override']} abaixo do critério 15–20")
    w("")

    w("## D. Critérios PASS/MARGINAL/FAIL")
    gap_med = statistics.median(gaps) if gaps else None
    rank_med = statistics.median(ranks) if ranks else None
    ov_gap_med = statistics.median(data["ov_gaps"]) if data["ov_gaps"] else None
    ov_rank_med = statistics.median(data["ov_ranks"]) if data["ov_ranks"] else None
    po = data["poss_override"]
    w(f"  all probes: gap_med={gap_med} rank_med={rank_med}")
    w(f"  would_override subset: n={data['override_count']} poss={po} gap_med={ov_gap_med} rank_med={ov_rank_med} marked={data['ov_marked']}")
    if n == 0:
        verdict = "FAIL (no probes)"
    elif (
        po >= 15
        and ov_gap_med is not None
        and ov_gap_med <= 8
        and ov_rank_med is not None
        and ov_rank_med <= 3
        and data["ov_marked"] <= max(1, data["override_count"] * 0.1)
    ):
        verdict = "PASS"
    elif 8 <= po < 15 and ov_gap_med is not None and ov_gap_med <= 8:
        verdict = "MARGINAL"
    else:
        verdict = "FAIL"
    w(f"  verdict: {verdict}")
    w("")

    w("## E. Conclusão / próximo passo")
    recommend = verdict == "PASS"
    marginal = verdict == "MARGINAL"
    if n == 0:
        w("  → Coletar partidas com game analysis + binário novo antes de decidir")
        w("  → NÃO abrir versão comportamental sem probes reais")
    elif recommend:
        w("  → Abrir sanity comportamental gated (UseCenterInsideSelectionPreference=true)")
        w("  → Manter gates: rank≤3, gap≤8, forward_inside_marginal+")
    elif marginal:
        w("  → Ajustar instrumentação/análise; NÃO behavior ainda")
        w("  → Considerar +10 partidas ou revisar gates")
    else:
        w("  → Manter log-only; revisar gates ou aguardar mais volume")
        w("  → NÃO abrir versão comportamental ainda")
    w("")
    w("Ref: docs/game_analysis/center_inside_selection_preference_probe.md")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="CenterInsideSelectionPreference probe summary")
    ap.add_argument("--batch-root", default=DEFAULT_BATCH)
    ap.add_argument("--output", default=DEFAULT_OUTPUT)
    args = ap.parse_args()

    data = run_summary(args.batch_root)
    report = format_report(data)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
