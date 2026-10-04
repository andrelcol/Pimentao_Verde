#!/usr/bin/env python3
"""Confirmatory A/B analyzer for frozen Advanced Support V2.2.2.

Preregistered decision criteria must not be changed after observing results.
No algorithm/parameter retuning.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import analyze_advanced_support_assignments as aos

NO = "not_observable"
V222 = "v2_2_2_region_aware_pocket"


def _mean(xs: List[float]) -> Any:
    return statistics.mean(xs) if xs else NO


def _median(xs: List[float]) -> Any:
    return statistics.median(xs) if xs else NO


def _wilson_ci(successes: int, n: int, z: float = 1.96) -> Any:
    if n <= 0:
        return NO
    p = successes / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return {
        "point": p,
        "low": max(0.0, (centre - margin) / denom),
        "high": min(1.0, (centre + margin) / denom),
        "n": n,
        "successes": successes,
    }


def is_v222_search(r: Dict[str, Any]) -> bool:
    if not r.get("pocket_search_attempted"):
        return False
    ver = r.get("search_version") or r.get("pocket_search_version") or r.get("support_version")
    return ver == V222


def primary_rejected(r: Dict[str, Any]) -> bool:
    """Counterfactual-capable: primary pocket attempted and rejected (or search ran after reject)."""
    if not r.get("pocket_attempted"):
        return False
    if r.get("primary_pocket_rejected_reason"):
        return True
    if r.get("pocket_search_attempted"):
        return True
    if r.get("pocket_rejected_reason") and not r.get("pocket_selected"):
        return True
    return False


def support_eval(r: Dict[str, Any]) -> bool:
    if r.get("skip_reason") == "runner_too_far_from_carrier":
        return False
    return bool(
        r.get("assignment_created")
        or r.get("skip_reason") == "no_reachable_slot"
        or r.get("pocket_attempted")
        or r.get("applied")
        or r.get("ideal_slot")
    )


def first_intervention_cycle(support_ev: List[Dict[str, Any]]) -> Optional[int]:
    cyc = []
    for r in support_ev:
        if r.get("assignment_created") or (
            is_v222_search(r)
            and isinstance(r.get("pocket_search_selected_index"), int)
            and r["pocket_search_selected_index"] >= 0
        ):
            if isinstance(r.get("cycle"), int):
                cyc.append(r["cycle"])
    return min(cyc) if cyc else None


def analyze_arm(match_dir: Path, arm: str, pair_id: int) -> Dict[str, Any]:
    assigns_map, summary = aos.build_assignments(match_dir)
    assigns = [asdict(a) for a in assigns_map.values()]
    meta_rows, _ = aos.load_jsonl(match_dir / "match_meta.jsonl")
    meta = next((r for r in meta_rows if r.get("type") == "match_meta"), {})
    support, _ = aos.load_jsonl(match_dir / "support_analysis.jsonl")
    support_ev = [r for r in support if r.get("type") == "advanced_offensive_support"]
    snaps, _ = aos.load_jsonl(match_dir / "cycle_snapshot.jsonl")
    seed_info = aos.read_seed_score_side(match_dir)
    quality = summary.get("quality") or aos.classify_match_quality(match_dir, snaps)

    # Exposure ladder
    play_on = sum(1 for r in snaps if r.get("play_mode") == "play_on")
    evals = [r for r in support_ev if support_eval(r)]
    nrs = [r for r in support_ev if r.get("skip_reason") == "no_reachable_slot"]
    primary_rej = [r for r in support_ev if primary_rejected(r)]
    # v222 eligible (counterfactual on control): primary rejected
    eligible = primary_rej
    searches = [r for r in support_ev if is_v222_search(r)]
    selected = [
        r
        for r in searches
        if r.get("pocket_selected")
        or (
            isinstance(r.get("pocket_search_selected_index"), int)
            and r["pocket_search_selected_index"] >= 0
        )
        or r.get("pocket_search_result") == "selected"
    ]
    created = [r for r in support_ev if r.get("assignment_created")]

    # Pre-intervention slice
    cut = first_intervention_cycle(support_ev)
    pre_ev = [r for r in support_ev if cut is None or (isinstance(r.get("cycle"), int) and r["cycle"] < cut)]
    post_ev = [r for r in support_ev if cut is not None and isinstance(r.get("cycle"), int) and r["cycle"] >= cut]

    def funnel(rows: List[Dict[str, Any]]) -> Dict[str, int]:
        return {
            "support_evaluations": sum(1 for r in rows if support_eval(r)),
            "primary_pocket_rejected": sum(1 for r in rows if primary_rejected(r)),
            "v222_search_eligible": sum(1 for r in rows if primary_rejected(r)),
            "v222_search_executed": sum(1 for r in rows if is_v222_search(r)),
            "candidate_selected": sum(
                1
                for r in rows
                if is_v222_search(r)
                and (
                    r.get("pocket_selected")
                    or (
                        isinstance(r.get("pocket_search_selected_index"), int)
                        and r["pocket_search_selected_index"] >= 0
                    )
                )
            ),
            "assignment_created": sum(1 for r in rows if r.get("assignment_created")),
            "nrs": sum(1 for r in rows if r.get("skip_reason") == "no_reachable_slot"),
        }

    outcomes = Counter(a.get("outcome_class") for a in assigns)
    release = Counter(a.get("release_reason") for a in assigns)

    def occ(h: int) -> Dict[str, Any]:
        key = {3: "min_dist_3", 7: "min_dist_7", 15: "min_dist_15"}[h]
        n = len(assigns)
        if n == 0:
            return {"count": 0, "n": 0, "rate": NO}
        c = sum(1 for a in assigns if isinstance(a.get(key), float) and a[key] <= 3.0)
        return {"count": c, "n": n, "rate": c / n}

    useful_n = outcomes.get("slot_reached_and_useful", 0) + outcomes.get("approached_and_useful", 0)
    useful_rate = (useful_n / len(assigns)) if assigns else NO

    # Candidate geometry from search logs
    selected_idx, selected_radial, selected_ang, tested = [], [], [], []
    fail_first: Counter = Counter()
    by_runner: Counter = Counter()
    by_carrier: Counter = Counter()
    by_slot: Counter = Counter()
    for r in searches:
        by_runner[r.get("player_unum")] += 1
        by_carrier[r.get("carrier_unum")] += 1
        by_slot[r.get("ideal_slot") or r.get("pocket_origin_slot") or "?"] += 1
        if isinstance(r.get("pocket_search_candidates_tested_until_selection"), int):
            tested.append(r["pocket_search_candidates_tested_until_selection"])
        elif isinstance(r.get("pocket_search_candidates_generated"), int):
            tested.append(r["pocket_search_candidates_generated"])
        if isinstance(r.get("pocket_search_selected_index"), int) and r["pocket_search_selected_index"] >= 0:
            selected_idx.append(r["pocket_search_selected_index"])
            if isinstance(r.get("pocket_search_selected_radial"), (int, float)):
                selected_radial.append(float(r["pocket_search_selected_radial"]))
            if isinstance(r.get("pocket_search_selected_angle_deg"), (int, float)):
                selected_ang.append(float(r["pocket_search_selected_angle_deg"]))
        for c in r.get("pocket_search_candidates") or []:
            if c.get("valid"):
                continue
            reason = c.get("first_failure") or c.get("reject_reason")
            if reason:
                fail_first[reason] += 1

    # Guardrails: selected candidates must not have forbidden reject reasons as accepted
    unsafe_accept = 0
    for r in selected:
        for c in r.get("pocket_search_candidates") or []:
            if not c.get("valid"):
                continue
            # valid selected — check distances if present
            if isinstance(c.get("nearest_opp"), (int, float)) and c["nearest_opp"] < 3.0 - 1e-9:
                unsafe_accept += 1
            # semantics: reject_reason should be empty
            if c.get("reject_reason") in (
                "opponent_too_close",
                "slot_semantics_violation",
                "runner_target_too_far",
            ):
                unsafe_accept += 1

    dists = [a["dist_initial"] for a in assigns if isinstance(a.get("dist_initial"), float)]
    reds = [a["reduction_active"] for a in assigns if isinstance(a.get("reduction_active"), float)]
    durs = [a["duration_cycles"] for a in assigns if isinstance(a.get("duration_cycles"), (int, float))]

    n_eval = len(evals)
    n_elig = len(eligible)
    n_search = len(searches)
    n_sel = len(selected)

    return {
        "arm": arm,
        "pair_id": pair_id,
        "match_dir": str(match_dir),
        "seed": seed_info.get("seed", NO),
        "score": seed_info.get("score", NO),
        "side": seed_info.get("side", NO),
        "meta_v22": meta.get("use_advanced_offensive_support_v22"),
        "meta_v221": meta.get("use_advanced_offensive_support_v221_pocket_search"),
        "meta_v222": meta.get("use_advanced_offensive_support_v222_region_pocket"),
        "quality": quality,
        "valid": bool(quality.get("valid_for_exposure_stats", True)),
        "play_on_snaps": play_on,
        "first_intervention_cycle": cut,
        "exposure": {
            "play_on_snaps": play_on,
            "support_evaluations": n_eval,
            "primary_pocket_rejected": len(primary_rej),
            "v222_search_eligible": n_elig,
            "v222_search_executed": n_search,
            "candidate_selected": n_sel,
            "assignment_created_events": len(created),
            "unique_assignments": len(assigns),
            "nrs": len(nrs),
        },
        "pre_intervention": funnel(pre_ev),
        "post_intervention": funnel(post_ev),
        "primary": {
            "search_selection_rate": (n_sel / n_search) if n_search else NO,
            "assignment_conversion": (len(assigns) / n_elig) if n_elig else NO,
            "nrs_rate": (len(nrs) / n_eval) if n_eval else NO,
            "useful_assignment_rate": useful_rate,
            "occupancy_3m_15": occ(15),
            "has_selection": n_sel > 0,
            "has_eligible": n_elig > 0,
        },
        "secondary": {
            "occupancy_3m_3": occ(3),
            "occupancy_3m_7": occ(7),
            "dist_initial": aos._stats(dists),
            "reduction_active": aos._stats(reds),
            "duration": aos._stats(durs),
            "releases": dict(release),
            "outcomes": dict(outcomes),
            "invalidated_before_arrival": outcomes.get("invalidated_before_arrival", 0),
            "mean_candidates_tested": _mean([float(x) for x in tested]),
            "selected_index_median": _median([float(x) for x in selected_idx]),
            "selected_radial_median": _median(selected_radial),
            "selected_angle_median": _median(selected_ang),
            "fail_first": dict(fail_first),
            "by_runner": dict(by_runner),
            "by_carrier": dict(by_carrier),
            "by_slot": dict(by_slot),
        },
        "p9": summary.get("player9") or {},
        "guardrails": {
            "unsafe_accept_count": unsafe_accept,
            "offside_releases": release.get("offside_risk", 0),
            "target_unsafe_releases": release.get("target_unsafe", 0),
        },
    }


def find_pairs(root: Path) -> List[Tuple[int, Path, Path, Dict[str, Any]]]:
    out = []
    for p in sorted(root.glob("pair_*")):
        m = re.match(r"pair_(\d+)$", p.name)
        if not m:
            continue
        pid = int(m.group(1))
        meta = {}
        mp = p / "pair_meta.json"
        if mp.exists():
            meta = json.loads(mp.read_text())
        c = aos.find_match_dirs(p / "control")
        e = aos.find_match_dirs(p / "experiment")
        if c and e:
            out.append((pid, c[0], e[0], meta))
    return out


def pre_exposure_balance(c: Dict[str, Any], e: Dict[str, Any]) -> Dict[str, Any]:
    """Compare pre-intervention funnels (causal-ish only before first intervention)."""
    cp, ep = c["pre_intervention"], e["pre_intervention"]
    return {
        "pair_id": c["pair_id"],
        "control_pre_eligible": cp["v222_search_eligible"],
        "experiment_pre_eligible": ep["v222_search_eligible"],
        "control_pre_evals": cp["support_evaluations"],
        "experiment_pre_evals": ep["support_evaluations"],
        "control_play_on": c["play_on_snaps"],
        "experiment_play_on": e["play_on_snaps"],
        "note": "pre-intervention only; post-intervention exposure may diverge",
    }


def classify(manifest: Dict[str, Any], pairs: List[Dict[str, Any]], arms: Dict[str, List]) -> Dict[str, Any]:
    crit = manifest["decision_criteria_preregistered"]["CONFIRMED_PROMISING"]
    exp_rows = arms["experiment"]
    total_searches = sum(r["exposure"]["v222_search_executed"] for r in exp_rows)
    total_sel = sum(r["exposure"]["candidate_selected"] for r in exp_rows)
    seeds_with_sel = sum(1 for r in exp_rows if r["primary"]["has_selection"])
    seeds_with_elig = sum(1 for r in exp_rows if r["primary"]["has_eligible"])
    sel_rate = (total_sel / total_searches) if total_searches else NO

    exposed = [p for p in pairs if p["control"]["primary"]["has_eligible"] or p["experiment"]["primary"]["has_eligible"]]
    nrs_drops = []
    for p in exposed:
        cr = p["control"]["primary"]["nrs_rate"]
        er = p["experiment"]["primary"]["nrs_rate"]
        if isinstance(cr, float) and isinstance(er, float) and cr > 0:
            nrs_drops.append((cr - er) / cr)
    median_nrs_drop = _median(nrs_drops)

    occ_deltas = []
    useful_deltas = []
    for p in exposed:
        co = p["control"]["primary"]["occupancy_3m_15"].get("rate")
        eo = p["experiment"]["primary"]["occupancy_3m_15"].get("rate")
        if isinstance(co, float) and isinstance(eo, float):
            occ_deltas.append((eo - co) * 100.0)
        cu = p["control"]["primary"]["useful_assignment_rate"]
        eu = p["experiment"]["primary"]["useful_assignment_rate"]
        if isinstance(cu, float) and isinstance(eu, float):
            useful_deltas.append(eu - cu)

    occ_ok = all(d >= -crit["max_occ15_worsen_pp"] for d in occ_deltas) if occ_deltas else True
    useful_ok = all(d >= -1e-9 for d in useful_deltas) if useful_deltas else True
    unsafe = sum(r["guardrails"]["unsafe_accept_count"] for r in exp_rows)

    low_exposure = total_searches < crit["min_v222_searches_total"] or seeds_with_elig < 3

    promising = (
        total_searches >= crit["min_v222_searches_total"]
        and seeds_with_sel >= crit["min_independent_seeds_with_selection"]
        and isinstance(sel_rate, float)
        and sel_rate > crit["min_search_selection_rate"]
        and isinstance(median_nrs_drop, float)
        and median_nrs_drop >= crit["min_rel_nrs_drop_exposed_pairs"]
        and occ_ok
        and useful_ok
        and unsafe == 0
    )

    if unsafe > 0:
        verdict, reason = "REJECT", "safety_guardrail_violated"
    elif promising:
        verdict, reason = "CONFIRMED_PROMISING", "all_preregistered_bars_met"
    elif low_exposure:
        # Preregistered: <40 searches OR <3 eligible seeds → INCONCLUSIVE
        # (unless a REJECT-level regression already fired above).
        verdict, reason = (
            "INCONCLUSIVE_LOW_EXPOSURE",
            "below_exposure_bars_searches_or_eligible_seeds",
        )
    elif total_sel == 0 and total_searches >= crit["min_v222_searches_total"]:
        verdict, reason = "REJECT", "zero_selections_despite_exposure"
    elif seeds_with_sel >= 2 and (
        not (
            isinstance(median_nrs_drop, float)
            and median_nrs_drop >= crit["min_rel_nrs_drop_exposed_pairs"]
        )
        or not occ_ok
        or not useful_ok
    ):
        verdict, reason = "CONFIRMED_MARGINAL", "selections_in_ge2_seeds_but_promising_bars_not_met"
    elif seeds_with_sel >= 2:
        verdict, reason = "CONFIRMED_MARGINAL", "selections_replicated_but_other_bars_incomplete"
    elif total_sel > 0:
        verdict, reason = "CONFIRMED_MARGINAL", "selections_present_but_not_replicated"
    else:
        verdict, reason = "REJECT", "no_material_replication_or_nrs_gain"

    return {
        "verdict": verdict,
        "reason": reason,
        "total_v222_searches": total_searches,
        "total_selections": total_sel,
        "search_selection_rate": sel_rate,
        "search_selection_ci": _wilson_ci(total_sel, total_searches) if total_searches else NO,
        "seeds_with_selection": seeds_with_sel,
        "seeds_with_eligible": seeds_with_elig,
        "median_rel_nrs_drop_exposed": median_nrs_drop,
        "nrs_drops_exposed": nrs_drops,
        "occ15_delta_pp_exposed": occ_deltas,
        "useful_deltas_exposed": useful_deltas,
        "unsafe_accept_total": unsafe,
        "n_pairs_itt": len(pairs),
        "n_exposed_pairs": len(exposed),
        "criteria_used": crit,
    }


def write_md(report: Dict[str, Any], path: Path) -> None:
    v = report["verdict_block"]
    lines = [
        "# Advanced Support V2.2.2 Confirmatory A/B",
        "",
        f"**Verdict: {v['verdict']}** — {v['reason']}",
        "",
        f"Archive: `{report['persist']}`",
        "",
        "Algorithm/parameters: **frozen F15** (no retune).",
        "",
        "## 1. Pre-experiment manifest",
        "",
        f"- Written before first match: `{report['manifest_path']}`",
        f"- git hash: `{report['manifest']['git_hash']}`",
        f"- F15 sha256: `{report['manifest']['f15_params_sha256']}`",
        f"- Limitations: server cannot set `random_seed`; side fixed Rinobot=RIGHT.",
        "",
        "## 2. Frozen parameters",
        "",
        "```json",
        json.dumps(report["manifest"]["frozen_f15"], indent=2),
        "```",
        "",
        "## 3. Operational validity",
        "",
        f"- Accepted pairs (ITT): **{v['n_pairs_itt']}** / 10",
        f"- Substitutions: {report.get('substitutions') or '(none)'}",
        "",
        "## 4. Exposure by pair",
        "",
        "| pair | c_seed | e_seed | c_elig | e_elig | e_searches | e_sel | c_nrs_rate | e_nrs_rate |",
        "|------|--------|--------|--------|--------|------------|-------|------------|------------|",
    ]
    for p in report["pairs"]:
        c, e = p["control"], p["experiment"]
        lines.append(
            f"| {p['pair_id']} | {c['seed']} | {e['seed']} | "
            f"{c['exposure']['v222_search_eligible']} | {e['exposure']['v222_search_eligible']} | "
            f"{e['exposure']['v222_search_executed']} | {e['exposure']['candidate_selected']} | "
            f"{c['primary']['nrs_rate']} | {e['primary']['nrs_rate']} |"
        )
    lines += [
        "",
        "## 5. Primary metrics",
        "",
        f"- Total V2.2.2 searches: **{v['total_v222_searches']}**",
        f"- Total selections: **{v['total_selections']}**",
        f"- Search selection rate: **{v['search_selection_rate']}** (Wilson CI: `{v['search_selection_ci']}`)",
        f"- Independent seeds with selection: **{v['seeds_with_selection']}**",
        f"- Seeds with eligible exposure: **{v['seeds_with_eligible']}**",
        f"- Median rel NRS drop (exposed): **{v['median_rel_nrs_drop_exposed']}**",
        "",
        "## 6–8. Secondary / P9 / Guardrails",
        "",
        f"- Unsafe accepts: **{v['unsafe_accept_total']}** (must be 0)",
        f"- Exposed pairs: {v['n_exposed_pairs']}",
        "",
        "Per-arm aggregates are in `confirmatory_report.json`.",
        "",
        "## 9. ITT (all valid pairs)",
        "",
        "Includes pairs with zero eligible exposure.",
        "",
        "## 10. Exposed-pairs",
        "",
        "Pairs with ≥1 `v222_search_eligible` on either arm.",
        "",
        "## 11. Pre-intervention matched",
        "",
        "Compare funnels only before first selection/assignment; post-intervention trajectories may diverge.",
        "",
        "## 12. Seed concentration",
        "",
    ]
    conc = report.get("concentration") or {}
    lines.append(f"```json\n{json.dumps(conc, indent=2)}\n```")
    lines += [
        "",
        "## 13. Scores",
        "",
    ]
    for p in report["pairs"]:
        lines.append(
            f"- pair {p['pair_id']}: control {p['control']['score']} | experiment {p['experiment']['score']}"
        )
    lines += [
        "",
        "## 14. Limitations",
        "",
        "- rcssserver-19.0.0: no `server::random_seed` → cannot share seed within pair.",
        "- Side fixed Rinobot RIGHT / HELIOS LEFT.",
        "- 300 s matches; low offensive exposure possible without invalidating pairs.",
        "- Counterfactual eligibility on control uses primary-pocket rejection signals.",
        "",
        "## 15. Verdict",
        "",
        f"**{v['verdict']}** — {v['reason']}",
        "",
        "Preregistered criteria applied without post-hoc threshold changes.",
        "",
        "## 16. Recommendation",
        "",
    ]
    if v["verdict"] == "CONFIRMED_PROMISING":
        lines.append("Keep V2.2.2 frozen; consider longer production bake with flag still default-false.")
    elif v["verdict"] == "CONFIRMED_MARGINAL":
        lines.append("Do not promote; keep flag default-false; optional longer exposure-only collection without retuning.")
    elif v["verdict"] == "INCONCLUSIVE_LOW_EXPOSURE":
        lines.append("Do not retune; if needed, re-run confirmatory with longer duration only.")
    else:
        lines.append("Do not enable V2.2.2; keep default false; investigate only if guardrail/CPU issues indicated.")
    lines += ["", "No commit. Defaults remain false.", ""]
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out-json", type=Path, required=True)
    ap.add_argument("--out-md", type=Path, required=True)
    args = ap.parse_args()

    manifest = json.loads(args.manifest.read_text())
    pairs_raw = find_pairs(args.root)
    pair_rows = []
    arms: Dict[str, List] = {"control": [], "experiment": []}
    for pid, cdir, edir, meta in pairs_raw:
        c = analyze_arm(cdir, "control", pid)
        e = analyze_arm(edir, "experiment", pid)
        arms["control"].append(c)
        arms["experiment"].append(e)
        pair_rows.append(
            {
                "pair_id": pid,
                "planned_label": meta.get("planned_label"),
                "accepted": meta.get("accepted", True),
                "control": c,
                "experiment": e,
                "pre_balance": pre_exposure_balance(c, e),
                "analysis_types": {
                    "itt": "causal_paired_all_valid",
                    "exposed": "descriptive_on_eligible",
                    "pre_intervention": "matched_until_first_intervention",
                    "post_intervention": "trajectory_diverged",
                },
            }
        )

    verdict = classify(manifest, pair_rows, arms)
    concentration = {
        "selections_by_pair": {
            str(p["pair_id"]): p["experiment"]["exposure"]["candidate_selected"] for p in pair_rows
        },
        "searches_by_pair": {
            str(p["pair_id"]): p["experiment"]["exposure"]["v222_search_executed"] for p in pair_rows
        },
    }
    subs = ""
    sp = args.root / "substitutions.txt"
    if sp.exists():
        subs = sp.read_text().strip()

    report = {
        "manifest_path": str(args.manifest),
        "manifest": manifest,
        "persist": manifest["paths"]["persist_archive"],
        "root": str(args.root),
        "pairs": pair_rows,
        "arms": arms,
        "verdict_block": verdict,
        "concentration": concentration,
        "substitutions": subs,
    }
    args.out_json.write_text(json.dumps(report, indent=2, default=str) + "\n")
    write_md(report, args.out_md)
    print(json.dumps(verdict, indent=2, default=str))
    print("wrote", args.out_json, args.out_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
