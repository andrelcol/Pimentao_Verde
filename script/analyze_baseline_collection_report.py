#!/usr/bin/env python3
"""Synthesize baseline collection report sections A–K."""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    build_possessions,
    discover_matches,
    load_match_bundle,
)
from analyze_u10_half_space_connector_route_dryrun import run_dryrun  # noqa: E402
from find_helios_baseline_archives import scan_roots  # noqa: E402


def read_tail(path: str, n: int = 40) -> str:
    if not os.path.isfile(path):
        return "(missing)"
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    return "".join(lines[-n:])


def format_report(collection_root: str, min_poss: int) -> str:
    lines: list[str] = []
    w = lines.append

    w("=" * 72)
    w("HELIOS Baseline Corpus Collection Report")
    w("=" * 72)
    w("")

    build_log = os.path.join(collection_root, "build.log")
    w("## A. Build result")
    w(f"  log: {build_log}")
    w(f"  exists: {os.path.isfile(build_log)}")
    if os.path.isfile(build_log):
        w(f"  tail: {read_tail(build_log, 3).strip()}")
    w("")

    w("## B. Baseline collection folder")
    w(f"  root: {collection_root}")
    w("")

    arm = os.path.join(collection_root, "arm_meta.json")
    w("## C. Runtime flag audit")
    if os.path.isfile(arm):
        with open(arm, encoding="utf-8") as f:
            w(f"  {json.dumps(json.load(f), indent=2)}")
    w("")

    w("## D. Match validation")
    val_path = os.path.join(collection_root, "batch_validation_summary.json")
    valid_n = 0
    if os.path.isfile(val_path):
        with open(val_path, encoding="utf-8") as f:
            summary = json.load(f)
        valid_n = summary.get("valid_matches", 0)
        w(f"  valid={valid_n} invalid={summary.get('invalid_matches', 0)}")
        for m in summary.get("matches", [])[:10]:
            w(f"    {os.path.basename(m.get('match_dir', '?'))[:50]} valid={m.get('valid')}")
        if len(summary.get("matches", [])) > 10:
            w(f"    ... +{len(summary['matches']) - 10} more")
    else:
        w("  batch_validation_summary.json missing")
    w("")

    all_poss = []
    for md in discover_matches(collection_root):
        b = load_match_bundle(md)
        if b["kicks"]:
            all_poss.extend(build_possessions(b, collection_root))

    w("## E. Total de partidas válidas")
    w(f"  {valid_n}")
    w("")
    w("## F. Total de possessions reconstruídas")
    w(f"  {len(all_poss)}")
    w("")
    w("## G. Atingiu ≥{0} possessions?".format(min_poss))
    w(f"  {'SIM' if len(all_poss) >= min_poss else 'NAO'} ({len(all_poss)}/{min_poss})")
    w("")

    from collections import Counter

    routes = Counter(p.route_label for p in all_poss)
    w("## H. Distribuição de rotas")
    for route in (
        "p9_wing_carrier",
        "pass_to_p9_wing",
        "p9_central_half_space",
        "u10_central_half_space",
        "center_circulation",
        "other_unknown",
    ):
        w(f"  {route:28s} n={routes.get(route, 0)}")
    w("")

    u10_data = run_dryrun("/tmp/pv_debug/batch_runs")
    conn = u10_data.get("connector_stats", {})
    roles = u10_data.get("role_stats", {})
    policies = u10_data.get("policy_summary", {})

    w("## I. U10 connector cohort")
    w(f"  connector n={conn.get('n', 0)}")
    if conn.get("n"):
        w(f"  dangerous={conn.get('danger_rate', 0):.1f}% productive={conn.get('productive_rate', 0):.1f}% "
          f"sterile={conn.get('sterile_rate', 0):.1f}% bad={conn.get('bad_rate', 0):.1f}%")
        w(f"  center={conn.get('center_lane_pct', 0):.1f}% half_space={conn.get('half_space_lane_pct', 0):.1f}%")
        w(f"  u10→p9 avg={conn.get('u10_dist_p9_avg', -1):.1f}m mark={conn.get('u10_mark_avg', -1):.1f}m")
        w(f"  inside30={conn.get('inside30', 0)} shoot={conn.get('shoot', 0)} courses={conn.get('courses', 0)}")
    if roles:
        w("  roles:")
        for role, st in sorted(roles.items(), key=lambda kv: -kv[1].get("n", 0)):
            w(f"    {role}: n={st.get('n', 0)} danger={st.get('danger_rate', 0):.1f}%")
    w("")

    w("## J. Policies A–E")
    if policies:
        for pol, ps in policies.items():
            if not ps.get("n"):
                w(f"  {pol}: n=0")
            else:
                w(
                    f"  {pol}: n={ps['n']} reach10={ps.get('reach_t10_pct', 0):.1f}% "
                    f"safe={ps.get('safe_proxy_pct', 0):.1f}% danger={ps.get('danger_when_near_slot', 0):.1f}%"
                )
    else:
        w("  (no policy data)")
    best_pol = max(
        ((k, v) for k, v in policies.items() if v.get("n")),
        key=lambda x: x[1].get("coverage_pct", 0),
        default=("", {}),
    )
    w(f"  best candidate: {best_pol[0] or 'none'}")
    w("")

    w("## K. Decisão")
    poss_ok = len(all_poss) >= min_poss
    conn_n = conn.get("n", 0)
    pol_cov = max((v.get("coverage_pct", 0) for v in policies.values()), default=0)
    if poss_ok and conn_n >= 5 and pol_cov >= 20:
        w("  → Recomendar sanity movement-only U10HalfSpaceConnector (Policy B/C)")
    elif poss_ok and conn_n == 0:
        w("  → Descartar hipótese u10 connector por falta de ocorrência replicável")
        w("  → Voltar ao ranking geral de rotas half-space")
    elif not poss_ok:
        w("  → Dados ainda insuficientes — aumentar coleta baseline")
    else:
        w("  → Corpus ok mas cohort u10 baixo — hipótese fraca; avaliar rotas half-space sem u10 causal")
    w("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("collection_root")
    ap.add_argument("--min-possessions", type=int, default=150)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()
    report = format_report(args.collection_root, args.min_possessions)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")
    print(report)
    print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
