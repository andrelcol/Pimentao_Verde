#!/usr/bin/env python3
"""
Find HELIOS baseline / analysis archives for offline dry-runs.

Scans common roots, validates match folders, estimates possessions,
classifies baseline vs experiment batches, and reports corpus quality.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from collections import Counter
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_attack_route_and_shape_selection_audit import (  # noqa: E402
    build_possessions,
    discover_batches,
    discover_matches,
    load_match_bundle,
)
from validate_match_archive import validate_match  # noqa: E402

DEFAULT_ROOTS = [
    "/tmp/pv_debug/batch_runs",
    "/tmp/pv_debug",
    "/tmp/pv_parallel_debug",
    os.path.expanduser("~/pv_debug/batch_runs"),
    os.path.expanduser("~/Desktop/pv_debug/batch_runs"),
    os.path.join(_SCRIPT_DIR, "..", "batch_runs"),
]

DOC_CITED_BATCHES = [
    "/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_sanity_20260630_155036",
    "/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301",
    "/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_lead_pocket_sanity_20260630_215228",
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349",
    "/tmp/pv_debug/batch_runs/p9_half_space_receive_pocket_sanity_20260701_201734",
    "/tmp/pv_debug/batch_runs/p9_half_space_receive_pocket_v11_sanity_20260701_204450",
]

EXPERIMENT_MARKERS = (
    "sanity",
    "ab_",
    "_ab",
    "experiment",
    "p9_u10",
    "p9_u11",
    "p9_wing",
    "p9_half_space",
    "p9_presupport",
    "pass_to_9",
    "blocked_wing",
    "goal_terminal",
    "chain_planned",
    "progressive_pass",
    "line_break",
    "centrality",
    "centralizing",
    "approach_central",
    "tiebreak",
    "side_aware",
    "final_approach",
    "advanced_offensive",
)

EXPERIMENTAL_FLAGS = (
    "UseP9HalfSpaceReceivePocket",
    "UseP9WingTrapDribblePenalty",
    "UseP9ExplicitWingCutInDribbleCandidates",
    "UseP9U10MacroHalfSpaceSupport",
    "UseP9U10MacroHalfSpaceSupportReachStable",
    "UseP9U10MacroHalfSpaceSupportLeadPocket",
    "UseP9U10MacroHalfSpaceSupportTimingSync",
    "UseP9U10MacroHalfSpaceSupportStageLock",
    "UseP9U10WingEscapePreference",
    "UseP9U11ShortEscapeSupport",
    "UseP9U11ShortEscapeUnmarkAssist",
    "UseP9U11ShortEscapeSlotGeometryV1",
    "UseP9U11ShortEscapeSlotGeometryV2",
    "UseP9U11ShortEscapeSlotGeometryV3",
    "UseP9HalfSpaceSupportPreSupportU10",
    "UseP9HalfSpaceSupport",
    "UsePassTo9TrapRiskPenalty",
    "UseAdvancedOffensiveSupport",
    "UseAdvancedOffensiveSupportV2",
    "UseAdvancedOffensiveSupportV22",
    "UseBlockedWingInsideDribblePreference",
    "UseGoalTerminalRescore",
    "UseChainPlannedSecondStepShoot",
    "UseProgressivePassTierBonus",
    "UseLineBreakPassPreference",
    "UseCentralizingChainDribble",
    "UseCentralityRewardEvaluator",
    "UseApproachCentralLaneReward",
    "UseCentralLaneRawBestTieBreak",
    "UseSideAwareShootGoal",
)

REQUIRED_FILES = (
    "cycle_snapshot.jsonl",
    "player_09_decision.jsonl",
    "player_09_shoot.jsonl",
    "player_10_decision.jsonl",
    "progression_analysis.jsonl",
)


def classify_batch(name: str, arm_meta: dict | None, flags_on: list[str]) -> str:
    if flags_on:
        return "experiment"
    base = name.lower()
    if "/baseline" in name or base.endswith("baseline") or base.startswith("baseline"):
        return "baseline"
    if any(m in base for m in EXPERIMENT_MARKERS):
        return "experiment"
    if arm_meta:
        exp = arm_meta.get("experiment") or arm_meta.get("arm")
        if exp and str(exp).lower() not in ("baseline", "control", "none"):
            return "experiment"
    if "real_match" in base or "helios" in base:
        return "baseline_candidate"
    return "unknown"


def load_arm_meta(batch_dir: str) -> dict | None:
    for name in ("arm_meta.json", "batch_meta.json"):
        path = os.path.join(batch_dir, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    return None


def read_runtime_flags(match_dir: str) -> dict[str, Any]:
    rt = os.path.join(match_dir, "runtime_settings", "pimentao_verde.json")
    if not os.path.isfile(rt):
        return {}
    with open(rt, encoding="utf-8") as f:
        data = json.load(f)
    om = data.get("OffensiveMove") or {}
    ga = data.get("GameAnalysis") or {}
    on = [k for k in EXPERIMENTAL_FLAGS if om.get(k)]
    return {
        "experimental_on": on,
        "UseSmartShoot": om.get("UseSmartShoot"),
        "EnableGameAnalysisLog": ga.get("EnableGameAnalysisLog"),
    }


def file_presence(match_dir: str) -> dict[str, bool]:
    return {rel: os.path.isfile(os.path.join(match_dir, rel)) for rel in REQUIRED_FILES}


def find_match_dirs(root: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    patterns = (
        os.path.join(root, "match_*"),
        os.path.join(root, "*", "match_*"),
        os.path.join(root, "*", "*", "match_*"),
    )
    for pat in patterns:
        for md in glob.glob(pat):
            if not os.path.isdir(md):
                continue
            key = os.path.normpath(md)
            if key in seen:
                continue
            seen.add(key)
            out.append(md)
    return sorted(out)


def scan_roots(roots: list[str]) -> dict[str, Any]:
    batches: list[dict[str, Any]] = []
    all_valid_matches: list[dict[str, Any]] = []
    roots_status: list[dict[str, Any]] = []

    for root in roots:
        root = os.path.normpath(root)
        exists = os.path.isdir(root)
        roots_status.append({"root": root, "exists": exists})
        if not exists:
            continue

        batch_dirs: set[str] = set()
        for b in discover_batches(root):
            batch_dirs.add(b)
        for md in find_match_dirs(root):
            batch_dirs.add(os.path.dirname(md))

        for batch_dir in sorted(batch_dirs):
            arm = load_arm_meta(batch_dir)
            matches_info: list[dict[str, Any]] = []
            poss_total = 0
            flags_counter: Counter[str] = Counter()

            for md in discover_matches(batch_dir) or find_match_dirs(batch_dir):
                if not os.path.isdir(md):
                    continue
                val = validate_match(md, min_p9_decision_lines=50)
                rt_flags = read_runtime_flags(md)
                for f in rt_flags.get("experimental_on") or []:
                    flags_counter[f] += 1
                poss_n = 0
                if val["valid"]:
                    bundle = load_match_bundle(md)
                    if bundle["kicks"]:
                        poss_n = len(build_possessions(bundle, batch_dir))
                        poss_total += poss_n
                matches_info.append(
                    {
                        "match": os.path.basename(md),
                        "valid": val["valid"],
                        "missing": val.get("missing", []),
                        "files": file_presence(md),
                        "possessions": poss_n,
                        "flags": rt_flags,
                        "line_counts": val.get("line_counts", {}),
                    }
                )

            valid_matches = [m for m in matches_info if m["valid"]]
            if not matches_info:
                continue

            flags_on = sorted(flags_counter.keys())
            kind = classify_batch(batch_dir, arm, flags_on)
            batches.append(
                {
                    "batch": batch_dir,
                    "name": os.path.basename(batch_dir.rstrip("/")),
                    "kind": kind,
                    "matches_total": len(matches_info),
                    "matches_valid": len(valid_matches),
                    "possessions_est": poss_total,
                    "experimental_flags_seen": flags_on,
                    "arm_meta": arm,
                    "matches": matches_info,
                }
            )
            all_valid_matches.extend(valid_matches)

    # dedupe batches by path
    deduped: dict[str, dict] = {}
    for b in batches:
        deduped[b["batch"]] = b
    batches = list(deduped.values())

    baseline_batches = [b for b in batches if b["kind"] in ("baseline", "baseline_candidate")]
    clean_baseline = [
        b for b in baseline_batches if not b["experimental_flags_seen"] and b["matches_valid"] > 0
    ]
    total_poss = sum(b["possessions_est"] for b in batches)
    baseline_poss = sum(b["possessions_est"] for b in clean_baseline)

    return {
        "roots_status": roots_status,
        "batches": batches,
        "batch_count": len(batches),
        "valid_matches": sum(b["matches_valid"] for b in batches),
        "total_possessions": total_poss,
        "baseline_batches": len(clean_baseline),
        "baseline_possessions": baseline_poss,
        "clean_baseline_batches": clean_baseline,
        "doc_cited_status": [
            {"path": p, "exists": os.path.isdir(p)} for p in DOC_CITED_BATCHES
        ],
    }


def format_recovery_report(data: dict[str, Any], min_poss: int = 150) -> str:
    lines: list[str] = []
    w = lines.append
    w("=" * 72)
    w("U10HalfSpaceConnectorCorpusRecovery")
    w("=" * 72)
    w("")

    w("## A. Archive recovery")
    w("  roots scanned:")
    for rs in data["roots_status"]:
        w(f"    {rs['root']}: {'EXISTS' if rs['exists'] else 'MISSING'}")
    w("")
    w(f"  batches found: {data['batch_count']}")
    w(f"  valid matches: {data['valid_matches']}")
    w(f"  possessions estimated: {data['total_possessions']}")
    w(f"  clean baseline batches: {data['baseline_batches']}")
    w(f"  clean baseline possessions: {data['baseline_possessions']}")
    w("")

    if data["batches"]:
        w("  batches:")
        for b in sorted(data["batches"], key=lambda x: -x["possessions_est"]):
            w(
                f"    [{b['kind']:18s}] valid={b['matches_valid']:3d}/{b['matches_total']:3d} "
                f"poss≈{b['possessions_est']:4d}  {b['name']}"
            )
            if b["experimental_flags_seen"]:
                w(f"      flags_on: {', '.join(b['experimental_flags_seen'][:6])}")
            missing_files = Counter()
            for m in b["matches"]:
                for rel, ok in m.get("files", {}).items():
                    if not ok:
                        missing_files[rel] += 1
            if missing_files:
                w(f"      common missing: {dict(missing_files.most_common(3))}")
    else:
        w("  batches: NONE")
    w("")

    w("  doc-cited paths:")
    for item in data["doc_cited_status"]:
        w(f"    {'OK' if item['exists'] else 'MISSING':7s} {item['path']}")
    w("")

    sufficient = data["baseline_possessions"] >= min_poss or data["total_possessions"] >= min_poss
    w("  corpus quality:")
    if sufficient:
        w(f"    SUFFICIENT (≥{min_poss} possessions)")
    elif data["total_possessions"] > 0:
        w(f"    INSUFFICIENT ({data['total_possessions']} < {min_poss})")
    else:
        w("    EMPTY — no recoverable archives")
    w("")

    w("## B. Re-run result")
    if sufficient:
        w("  dry-run rerun: PENDING — run analyze_u10_half_space_connector_route_dryrun.py")
        w("  output: /tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt")
    else:
        w("  dry-run rerun: SKIPPED (corpus < minimum)")
        w("  prior dry-run (pocket-sanity only): 33 matches, 74 poss, connector cohort=0")
        w("  anchor reference: AttackRouteAndShapeSelectionAudit 185 matches / 488 poss")
    w("")

    w("## C. Decisão")
    if sufficient:
        w("  → Reexecutar U10HalfSpaceConnectorRouteDryRun com corpus recuperado")
        w("  → Avaliar cohort u10 connector e policies B/C antes de qualquer implementação")
    elif data["total_possessions"] == 0:
        w("  → Archive recovery FALHOU — /tmp/pv_debug ausente; batches citados em docs não existem")
        w("  → PAUSAR implementação U10HalfSpaceConnector até reconstruir corpus")
        w("  → Executar coleta baseline limpa (plano abaixo); NÃO implementar feature")
    else:
        w("  → Corpus parcial recuperado mas insuficiente para validar hipótese")
        w("  → PAUSAR implementação; completar coleta baseline")
    w("")

    w("## D. Plano de coleta baseline limpa (não executar automaticamente)")
    w("  objetivo: ≥150 possessions (ideal 300+) para U10HalfSpaceConnectorRouteDryRun")
    w("  flags:")
    w("    todas experimentais OffensiveMove = false")
    w("    UseSmartShoot = true")
    w("    EnableGameAnalysisLog = true")
    w("  oponente: HELIOS2025")
    w("  modo: experimento único, sem A/B, sem feature nova")
    w("  estimativa: ~2.6 poss/match (audit anchor) → mínimo ~60 matches × 120s")
    w("              ou ~30 matches × 300s se poss/match subir")
    w("  comando sugerido:")
    w("    export PV_OPPONENT=helios2025")
    w("    export PV_BATCH_REQUIRE_VALID=1")
    w("    export PV_ENABLE_GAME_ANALYSIS_LOG=true")
    w("    export PV_USE_SMART_SHOOT=true")
    w("  # todas PV_* experimentais = false (ver run_p9_half_space_receive_pocket_sanity.sh export_flags_off)")
    w("    export PV_ARCHIVE_DIR=/tmp/pv_debug/batch_runs/helios_baseline_corpus_$(date +%Y%m%d_%H%M%S)")
    w("    ./script/run_real_match_batch.sh 60 120")
    w("  pós-coleta:")
    w("    python3 script/find_helios_baseline_archives.py")
    w("    python3 script/analyze_u10_half_space_connector_route_dryrun.py \\")
    w("      --batch-root /tmp/pv_debug/batch_runs \\")
    w("      --output /tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt")
    w("")
    w("  critérios para liberar implementação futura:")
    w("    corpus ≥150 poss; cohort u10 connector >0; policy B/C cobertura ≥20%; safe/reach plausível")
    w("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Find HELIOS baseline archives")
    ap.add_argument(
        "--roots",
        nargs="*",
        default=DEFAULT_ROOTS,
        help="Roots to scan for batch_runs / match_*",
    )
    ap.add_argument("--min-possessions", type=int, default=150)
    ap.add_argument(
        "--json-out",
        default="/tmp/pv_debug/helios_baseline_archives_scan.json",
    )
    ap.add_argument(
        "--report-out",
        default="/tmp/pv_debug/u10_half_space_connector_corpus_recovery.txt",
    )
    ap.add_argument(
        "--rerun-dryrun",
        action="store_true",
        help="Re-run u10 connector dry-run if corpus sufficient",
    )
    args = ap.parse_args()

    data = scan_roots(args.roots)
    report = format_recovery_report(data, min_poss=args.min_possessions)

    os.makedirs(os.path.dirname(args.json_out) or ".", exist_ok=True)
    with open(args.json_out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

    os.makedirs(os.path.dirname(args.report_out) or ".", exist_ok=True)
    with open(args.report_out, "w", encoding="utf-8") as f:
        f.write(report)
        f.write("\n")

    print(report)
    print(f"\nWrote {args.json_out}")
    print(f"Wrote {args.report_out}")

    sufficient = data["total_possessions"] >= args.min_possessions
    if args.rerun_dryrun and sufficient:
        import subprocess

        out = "/tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt"
        root = "/tmp/pv_debug/batch_runs"
        subprocess.run(
            [
                sys.executable,
                os.path.join(_SCRIPT_DIR, "analyze_u10_half_space_connector_route_dryrun.py"),
                "--batch-root",
                root,
                "--output",
                out,
            ],
            check=False,
        )
        print(f"Re-run dry-run → {out}")
    elif args.rerun_dryrun:
        print("Re-run skipped: insufficient corpus")


if __name__ == "__main__":
    main()
