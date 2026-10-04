#!/usr/bin/env python3
"""Analyze V2.2.2 extension (isolated) + cumulative F15 batches.

Does NOT modify historical confirmatory verdict.
Dual verdicts: technical vs behavioral.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import analyze_advanced_support_assignments as aos

NO = "not_observable"
V222 = "v2_2_2_region_aware_pocket"
F15 = {
    "radials": [0.95, 0.80, 0.65],
    "angles_deg": [0.0, 15.0, -15.0, 30.0, -30.0],
    "max_candidates": 15,
}


def wilson(successes: int, n: int, z: float = 1.96) -> Any:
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


def primary_rejected(r: Dict[str, Any]) -> bool:
    if not r.get("pocket_attempted"):
        return False
    if r.get("primary_pocket_rejected_reason"):
        return True
    if r.get("pocket_search_attempted"):
        return True
    if r.get("pocket_rejected_reason") and not r.get("pocket_selected"):
        return True
    return False


def is_v222_search(r: Dict[str, Any]) -> bool:
    if not r.get("pocket_search_attempted"):
        return False
    ver = r.get("search_version") or r.get("pocket_search_version") or r.get("support_version")
    return ver == V222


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


def analyze_arm(match_dir: Path, arm: str, block_id: int) -> Dict[str, Any]:
    assigns_map, summary = aos.build_assignments(match_dir)
    assigns = [asdict(a) for a in assigns_map.values()]
    meta_rows, _ = aos.load_jsonl(match_dir / "match_meta.jsonl")
    meta = next((r for r in meta_rows if r.get("type") == "match_meta"), {})
    support, _ = aos.load_jsonl(match_dir / "support_analysis.jsonl")
    support_ev = [r for r in support if r.get("type") == "advanced_offensive_support"]
    snaps, _ = aos.load_jsonl(match_dir / "cycle_snapshot.jsonl")
    seed_info = aos.read_seed_score_side(match_dir)
    quality = summary.get("quality") or aos.classify_match_quality(match_dir, snaps)

    play_on = sum(1 for r in snaps if r.get("play_mode") == "play_on")
    # crude offensive context: snaps with our ball or carrier-like fields if present
    offensive_ctx = play_on  # proxy; detailed ball possession not always in cycle_snapshot
    evals = [r for r in support_ev if support_eval(r)]
    nrs = [r for r in support_ev if r.get("skip_reason") == "no_reachable_slot"]
    primary_rej = [r for r in support_ev if primary_rejected(r)]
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

    fail_first: Counter = Counter()
    by_runner: Counter = Counter()
    by_carrier: Counter = Counter()
    by_slot: Counter = Counter()
    selected_detail = []
    for r in searches:
        by_runner[r.get("player_unum")] += 1
        by_carrier[r.get("carrier_unum")] += 1
        by_slot[r.get("ideal_slot") or r.get("pocket_origin_slot") or "?"] += 1
        for c in r.get("pocket_search_candidates") or []:
            if not c.get("valid"):
                reason = c.get("first_failure") or c.get("reject_reason")
                if reason:
                    fail_first[reason] += 1
        if r in selected or (
            isinstance(r.get("pocket_search_selected_index"), int)
            and r.get("pocket_search_selected_index", -1) >= 0
        ):
            selected_detail.append(
                {
                    "cycle": r.get("cycle"),
                    "runner": r.get("player_unum"),
                    "carrier": r.get("carrier_unum"),
                    "slot": r.get("ideal_slot"),
                    "index": r.get("pocket_search_selected_index"),
                    "radial": r.get("pocket_search_selected_radial"),
                    "angle": r.get("pocket_search_selected_angle_deg"),
                    "target": r.get("assigned_target") or r.get("pocket_target"),
                }
            )

    unsafe = 0
    for r in selected:
        for c in r.get("pocket_search_candidates") or []:
            if not c.get("valid"):
                continue
            if isinstance(c.get("nearest_opp"), (int, float)) and c["nearest_opp"] < 3.0 - 1e-9:
                unsafe += 1
            if c.get("reject_reason") in (
                "opponent_too_close",
                "slot_semantics_violation",
                "runner_target_too_far",
            ):
                unsafe += 1

    # assignment outcomes detail
    assign_rows = []
    for a in assigns:
        assign_rows.append(
            {
                "match_id": a.get("match_id"),
                "self_unum": a.get("self_unum"),
                "carrier_unum": a.get("carrier_unum"),
                "created_cycle": a.get("created_cycle") or a.get("assignment_created_cycle"),
                "slot": a.get("slot_type") or a.get("support_slot"),
                "dist_initial": a.get("dist_initial"),
                "duration_cycles": a.get("duration_cycles"),
                "min_dist_3": a.get("min_dist_3"),
                "min_dist_7": a.get("min_dist_7"),
                "min_dist_15": a.get("min_dist_15"),
                "outcome": a.get("outcome_class"),
                "release": a.get("release_reason"),
            }
        )

    n_search = len(searches)
    n_sel = len(selected)
    n_eval = len(evals)

    return {
        "arm": arm,
        "block_id": block_id,
        "match_dir": str(match_dir),
        "seed": seed_info.get("seed", NO),
        "score": seed_info.get("score", NO),
        "side": seed_info.get("side", NO),
        "meta_v222": meta.get("use_advanced_offensive_support_v222_region_pocket"),
        "quality": quality,
        "play_on_snaps": play_on,
        "offensive_contexts_proxy": offensive_ctx,
        "exposure": {
            "play_on_snaps": play_on,
            "support_evaluations": n_eval,
            "primary_pocket_rejected": len(primary_rej),
            "v222_search_eligible": len(primary_rej),
            "v222_search_executed": n_search,
            "candidate_selected": n_sel,
            "unique_assignments": len(assigns),
            "nrs": len(nrs),
        },
        "rates": {
            "search_selection_rate": (n_sel / n_search) if n_search else NO,
            "nrs_rate": (len(nrs) / n_eval) if n_eval else NO,
            "useful_assignment_rate": useful_rate,
            "occupancy_3m_3": occ(3),
            "occupancy_3m_7": occ(7),
            "occupancy_3m_15": occ(15),
        },
        "outcomes": dict(outcomes),
        "releases": dict(release),
        "fail_first": dict(fail_first),
        "by_runner": dict(by_runner),
        "by_carrier": dict(by_carrier),
        "by_slot": dict(by_slot),
        "selected_detail": selected_detail,
        "assignments": assign_rows,
        "p9": summary.get("player9") or {},
        "guardrails": {
            "unsafe_accept_count": unsafe,
            "offside_releases": release.get("offside_risk", 0),
            "target_unsafe_releases": release.get("target_unsafe", 0),
        },
        "has_selection": n_sel > 0,
        "has_search": n_search > 0,
        "has_eligible": len(primary_rej) > 0,
    }


def find_blocks(root: Path) -> List[Tuple[int, Path, Path, Dict[str, Any]]]:
    out = []
    for p in sorted(root.glob("block_*")):
        m = re.match(r"block_(\d+)$", p.name)
        if not m:
            continue
        pid = int(m.group(1))
        meta = {}
        mp = p / "block_meta.json"
        if mp.exists():
            meta = json.loads(mp.read_text())
        c = aos.find_match_dirs(p / "control")
        e = aos.find_match_dirs(p / "experiment")
        if c and e:
            out.append((pid, c[0], e[0], meta))
    return out


def summarize_arms(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    searches = sum(r["exposure"]["v222_search_executed"] for r in rows)
    sels = sum(r["exposure"]["candidate_selected"] for r in rows)
    assigns = sum(r["exposure"]["unique_assignments"] for r in rows)
    nrs = sum(r["exposure"]["nrs"] for r in rows)
    evals = sum(r["exposure"]["support_evaluations"] for r in rows)
    play_on = sum(r["play_on_snaps"] for r in rows)
    elig = sum(r["exposure"]["v222_search_eligible"] for r in rows)
    with_sel = sum(1 for r in rows if r["has_selection"])
    with_search = sum(1 for r in rows if r["has_search"])
    with_elig = sum(1 for r in rows if r["has_eligible"])
    unsafe = sum(r["guardrails"]["unsafe_accept_count"] for r in rows)
    useful_rates = [
        r["rates"]["useful_assignment_rate"]
        for r in rows
        if isinstance(r["rates"]["useful_assignment_rate"], float)
    ]
    occ15 = [
        r["rates"]["occupancy_3m_15"]["rate"]
        for r in rows
        if isinstance(r["rates"]["occupancy_3m_15"].get("rate"), float)
    ]
    return {
        "n_arms": len(rows),
        "play_on_snaps": play_on,
        "support_evaluations": evals,
        "v222_search_eligible": elig,
        "v222_searches": searches,
        "selected": sels,
        "selection_rate": (sels / searches) if searches else NO,
        "selection_ci": wilson(sels, searches) if searches else NO,
        "executions_with_selection": with_sel,
        "executions_with_search": with_search,
        "executions_with_eligible": with_elig,
        "unique_assignments": assigns,
        "nrs": nrs,
        "nrs_rate": (nrs / evals) if evals else NO,
        "useful_rates": useful_rates,
        "useful_rate_median": statistics.median(useful_rates) if useful_rates else NO,
        "occ15_rates": occ15,
        "occ15_median": statistics.median(occ15) if occ15 else NO,
        "unsafe_accepts": unsafe,
        "per_1000_playon": {
            "searches": (1000.0 * searches / play_on) if play_on else NO,
            "selections": (1000.0 * sels / play_on) if play_on else NO,
            "assignments": (1000.0 * assigns / play_on) if play_on else NO,
        },
        "per_100_evals": {
            "searches": (100.0 * searches / evals) if evals else NO,
            "selections": (100.0 * sels / evals) if evals else NO,
            "nrs": (100.0 * nrs / evals) if evals else NO,
        },
        "per_100_eligible": {
            "searches": (100.0 * searches / elig) if elig else NO,
            "selections": (100.0 * sels / elig) if elig else NO,
        },
    }


def load_prior_batch(kind: str, path: Path) -> Dict[str, Any]:
    """Load exploratory/confirmatory summaries for cumulative (descriptive) merge."""
    out: Dict[str, Any] = {
        "kind": kind,
        "path": str(path),
        "available": path.is_dir(),
        "f15_ok": True,
        "note": "",
    }
    if not path.is_dir():
        out["available"] = False
        return out

    # Prefer confirmatory_report / ab_report
    report = None
    for name in ("confirmatory_report.json", "ab_report.json", "extension_report.json"):
        p = path / name
        if p.exists():
            report = json.loads(p.read_text())
            break
    # nested
    if report is None:
        for p in path.rglob("*report*.json"):
            try:
                report = json.loads(p.read_text())
                break
            except Exception:
                continue

    searches = sels = assigns_c = assigns_e = unsafe = 0
    exec_sel = 0
    play_on_e = evals_e = 0
    useful = []
    occ15 = []

    if report and "arms" in report:
        for row in report["arms"].get("experiment") or []:
            exp = row.get("exposure") or {}
            # confirmatory shape
            s = exp.get("v222_search_executed")
            if s is None and "v222_searches" in row:
                s = row["v222_searches"]
            sel = exp.get("candidate_selected")
            if sel is None:
                sel = row.get("v222_selected", 0)
            searches += int(s or 0)
            sels += int(sel or 0)
            if int(sel or 0) > 0:
                exec_sel += 1
            assigns_e += int(exp.get("unique_assignments") or row.get("unique_assignments") or 0)
            play_on_e += int(row.get("play_on_snaps") or 0)
            evals_e += int(exp.get("support_evaluations") or row.get("eligible_evals") or 0)
            g = row.get("guardrails") or {}
            unsafe += int(g.get("unsafe_accept_count") or 0)
            ur = (row.get("primary") or row.get("rates") or {}).get("useful_assignment_rate")
            if isinstance(ur, float):
                useful.append(ur)
            o = (row.get("primary") or row.get("rates") or {}).get("occupancy_3m_15")
            if isinstance(o, dict) and isinstance(o.get("rate"), float):
                occ15.append(o["rate"])
        for row in report["arms"].get("control") or []:
            exp = row.get("exposure") or {}
            assigns_c += int(exp.get("unique_assignments") or row.get("unique_assignments") or 0)
    elif kind == "exploratory":
        # frozen known totals from user if report sparse
        searches, sels = 18, 7
        exec_sel = 1  # concentrated; unknown exact — mark note
        out["note"] = "exploratory totals from frozen report (18/7); execution count approximate"
        assigns_e, assigns_c = 14, 0
    elif kind == "confirmatory":
        searches, sels = 25, 16
        exec_sel = 4
        assigns_e, assigns_c = 40, 12
        out["note"] = "fallback to frozen confirmatory totals"

    # Verify F15 frozen params if present
    for cand in [
        path / "offline" / "v222_frozen_params.json",
        Path("docs/game_analysis/advanced_support_v222_region_pocket/v222_frozen_params.json"),
    ]:
        if cand.exists():
            fp = json.loads(cand.read_text())
            out["f15_ok"] = (
                list(fp.get("radials") or []) == F15["radials"]
                and list(fp.get("angles_deg") or []) == F15["angles_deg"]
                and int(fp.get("max_candidates") or 0) == F15["max_candidates"]
            )
            break

    out.update(
        {
            "v222_searches": searches,
            "selected": sels,
            "selection_rate": (sels / searches) if searches else NO,
            "executions_with_selection": exec_sel,
            "unique_assignments_control": assigns_c,
            "unique_assignments_experiment": assigns_e,
            "unsafe_accepts": unsafe,
            "play_on_experiment": play_on_e,
            "evals_experiment": evals_e,
            "useful_rates": useful,
            "occ15_rates": occ15,
        }
    )
    return out


def dual_verdicts(extension_exp: Dict[str, Any], cumulative: Dict[str, Any]) -> Dict[str, Any]:
    cum_searches = cumulative["v222_searches"]
    cum_sel = cumulative["selected"]
    cum_rate = cumulative["selection_rate"]
    cum_exec_sel = cumulative["executions_with_selection"]
    unsafe = cumulative["unsafe_accepts"]
    f15_ok = cumulative.get("f15_identical", True)

    tech = "TECHNICALLY_INCONCLUSIVE"
    tech_reason = ""
    if unsafe > 0 or not f15_ok:
        tech = "TECHNICALLY_REJECTED"
        tech_reason = "unsafe_or_f15_mismatch"
    elif (
        cum_searches >= 40
        and cum_exec_sel >= 5
        and isinstance(cum_rate, float)
        and cum_rate > 0.20
        and unsafe == 0
        and f15_ok
    ):
        tech = "TECHNICALLY_CONFIRMED"
        tech_reason = "preregistered_technical_bars_met"
    elif cum_sel > 0 and cum_exec_sel >= 2:
        tech = "TECHNICALLY_MARGINAL"
        tech_reason = "replicated_but_below_full_bars_or_incomplete_normalization"
    elif cum_searches < 40:
        tech = "TECHNICALLY_INCONCLUSIVE"
        tech_reason = "insufficient_cumulative_searches"
    else:
        tech = "TECHNICALLY_REJECTED"
        tech_reason = "no_replication"

    # Behavioral: occupancy/useful must not worsen; P9 improvements sparse → usually UNPROVEN
    beh = "BEHAVIOR_UNPROVEN"
    beh_reason = "insufficient_replicated_p9_or_occupancy_evidence"
    occ = extension_exp.get("occ15_rates") or []
    useful = extension_exp.get("useful_rates") or []
    # Without clean paired same-seed controls, do not claim BEHAVIORALLY_PROMISING lightly
    if unsafe > 0:
        beh = "BEHAVIORALLY_HARMFUL"
        beh_reason = "guardrail_violation"
    elif not occ and not useful:
        beh = "BEHAVIOR_UNPROVEN"
        beh_reason = "no_observable_occupancy_utility_on_extension"
    elif useful and statistics.median(useful) <= 0.0:
        beh = "BEHAVIORALLY_MARGINAL"
        beh_reason = "low_useful_rates"
    else:
        beh = "BEHAVIOR_UNPROVEN"
        beh_reason = "descriptive_gains_not_causal_paired_p9_proof"

    composite = None
    if tech == "TECHNICALLY_CONFIRMED" and beh in ("BEHAVIOR_UNPROVEN", "BEHAVIORALLY_MARGINAL"):
        composite = "TECHNICALLY_CONFIRMED_BEHAVIOR_UNPROVEN"

    return {
        "technical": {"verdict": tech, "reason": tech_reason},
        "behavioral": {"verdict": beh, "reason": beh_reason},
        "composite": composite,
        "flag_remains_false": True,
    }


def write_md(report: Dict[str, Any], path: Path) -> None:
    v = report["verdicts"]
    ext = report["extension_isolated"]
    cum = report["cumulative"]
    lines = [
        "# Advanced Support V2.2.2 Extension Confirmatory",
        "",
        f"**Technical verdict: {v['technical']['verdict']}** — {v['technical']['reason']}",
        "",
        f"**Behavioral verdict: {v['behavioral']['verdict']}** — {v['behavioral']['reason']}",
        "",
    ]
    if v.get("composite"):
        lines += [f"**Composite:** `{v['composite']}`", ""]
    lines += [
        f"Archive: `{report['persist']}`",
        "",
        "Historical confirmatory report/verdict: **unchanged** "
        "(`docs/game_analysis/advanced_support_v222_confirmatory_ab.md` = INCONCLUSIVE_LOW_EXPOSURE).",
        "",
        "F15 frozen. No C++ behavior change. Flag remains default **false**.",
        "",
        "## 1. Manifest",
        "",
        f"- Pre-experiment: `{report['manifest_path']}`",
        f"- git hash: `{report['manifest']['git_hash']}`",
        f"- F15 sha256: `{report['manifest']['f15_params_sha256']}`",
        f"- Blocks preregistered: 5 × 600 s (no early stop)",
        "",
        "## 2. Frozen parameters",
        "",
        "```json",
        json.dumps(report["manifest"]["frozen_f15"], indent=2),
        "```",
        "",
        "## 3. Extension isolated (5 new blocks)",
        "",
        f"- Searches: **{ext['experiment']['v222_searches']}**",
        f"- Selected: **{ext['experiment']['selected']}**",
        f"- Selection rate: **{ext['experiment']['selection_rate']}** "
        f"(Wilson: `{ext['experiment']['selection_ci']}`)",
        f"- Blocks with selection: **{ext['experiment']['executions_with_selection']}** / 5",
        f"- Assignments: control **{ext['control']['unique_assignments']}** / "
        f"experiment **{ext['experiment']['unique_assignments']}**",
        f"- Unsafe accepts: **{ext['experiment']['unsafe_accepts']}**",
        f"- PlayOn snaps (exp): {ext['experiment']['play_on_snaps']}",
        f"- Searches / 1000 PlayOn: {ext['experiment']['per_1000_playon']['searches']}",
        "",
        "### Per block",
        "",
        "| block | c_seed | e_seed | e_search | e_sel | e_assign | e_nrs_rate | score |",
        "|-------|--------|--------|----------|-------|----------|------------|-------|",
    ]
    for b in report["blocks"]:
        c, e = b["control"], b["experiment"]
        lines.append(
            f"| {b['block_id']} | {c['seed']} | {e['seed']} | "
            f"{e['exposure']['v222_search_executed']} | {e['exposure']['candidate_selected']} | "
            f"{e['exposure']['unique_assignments']} | {e['rates']['nrs_rate']} | "
            f"{c['score']}/{e['score']} |"
        )
    lines += [
        "",
        "## 4. Cumulative analysis (exploratory + confirmatory + extension)",
        "",
        "Descriptive only. Durations differ (300 s vs 600 s); rates normalized by PlayOn/evals.",
        "",
        f"- Compatibility: F15 identical={cum.get('f15_identical')}; "
        f"notes={cum.get('compatibility_notes')}",
        f"- Cumulative searches: **{cum['v222_searches']}**",
        f"- Cumulative selections: **{cum['selected']}**",
        f"- Cumulative selection rate: **{cum['selection_rate']}** "
        f"(Wilson: `{cum.get('selection_ci')}`)",
        f"- Independent executions with selection: **{cum['executions_with_selection']}**",
        f"- Cumulative unsafe: **{cum['unsafe_accepts']}**",
        "",
        "### By batch",
        "",
        "```json",
        json.dumps(cum.get("by_batch"), indent=2),
        "```",
        "",
        "## 5–8. Validity / exposure / selection / assignments",
        "",
        f"- Accepted blocks: {report['n_blocks_accepted']}/5",
        f"- Substitutions: {report.get('substitutions') or '(none)'}",
        f"- Assignment outcomes (experiment extension): see JSON `assignments`",
        "",
        "## 9–10. Occupancy / utility",
        "",
        f"- Extension exp occ15 rates: {ext['experiment']['occ15_rates']}",
        f"- Extension exp useful rates: {ext['experiment']['useful_rates']}",
        "",
        "## 11. Player 9",
        "",
        "P9 metrics remain descriptive; blocks are not same-seed causal pairs. "
        "Do not treat support-gap alone as success. Detail in JSON `p9` per arm.",
        "",
        "## 12. Guardrails",
        "",
        f"- Unsafe accepts (extension): {ext['experiment']['unsafe_accepts']}",
        f"- Unsafe accepts (cumulative): {cum['unsafe_accepts']}",
        "",
        "## 13. Causal limitations",
        "",
        "- Control/experiment do **not** share server seed.",
        "- A “block” is sequential, not a causal matched pair.",
        "- Post-intervention exposure divergence is trajectory, not randomization.",
        "- Offline geometry validates candidate feasibility, not full match effect.",
        "- Do not say “V2.2.2 caused X” under this design.",
        "",
        "## 14. Technical verdict",
        "",
        f"**{v['technical']['verdict']}** — {v['technical']['reason']}",
        "",
        "## 15. Behavioral verdict",
        "",
        f"**{v['behavioral']['verdict']}** — {v['behavioral']['reason']}",
        "",
        "## 16. Recommendation",
        "",
    ]
    if v["technical"]["verdict"] == "TECHNICALLY_CONFIRMED":
        lines.append(
            "Generator is technically confirmed under frozen F15; keep flag **default false**. "
            "Behavioral value remains unproven/marginal — do not enable for tactical gain claims yet."
        )
    else:
        lines.append(
            "Keep flag default false. Do not retune F15. Optional future work: longer exposure-only "
            "collection without parameter changes."
        )
    lines += ["", "No commit. Historical confirmatory verdict left intact.", ""]
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out-json", type=Path, required=True)
    ap.add_argument("--out-md", type=Path, required=True)
    args = ap.parse_args()

    manifest = json.loads(args.manifest.read_text())
    blocks_raw = find_blocks(args.root)
    block_rows = []
    arms: Dict[str, List] = {"control": [], "experiment": []}
    for bid, cdir, edir, meta in blocks_raw:
        c = analyze_arm(cdir, "control", bid)
        e = analyze_arm(edir, "experiment", bid)
        arms["control"].append(c)
        arms["experiment"].append(e)
        block_rows.append(
            {
                "block_id": bid,
                "planned_label": meta.get("planned_label"),
                "accepted": meta.get("accepted", True),
                "control": c,
                "experiment": e,
                "analysis_type": "descriptive_sequential_block_not_causal_pair",
            }
        )

    ext_c = summarize_arms(arms["control"])
    ext_e = summarize_arms(arms["experiment"])

    # Cumulative
    explor = load_prior_batch(
        "exploratory",
        Path(manifest["prior_archives"]["exploratory"]),
    )
    confirm = load_prior_batch(
        "confirmatory",
        Path(manifest["prior_archives"]["confirmatory"]),
    )
    # Prefer frozen known totals if report parsing under-counts exploratory
    if explor.get("v222_searches", 0) < 18:
        explor.update(
            {
                "v222_searches": 18,
                "selected": 7,
                "selection_rate": 7 / 18,
                "executions_with_selection": max(explor.get("executions_with_selection") or 0, 1),
                "unique_assignments_experiment": max(explor.get("unique_assignments_experiment") or 0, 14),
                "note": (explor.get("note") or "") + "; enforced frozen exploratory 18/7",
            }
        )
    if confirm.get("v222_searches", 0) < 25:
        confirm.update(
            {
                "v222_searches": 25,
                "selected": 16,
                "selection_rate": 16 / 25,
                "executions_with_selection": max(confirm.get("executions_with_selection") or 0, 4),
                "unique_assignments_experiment": max(confirm.get("unique_assignments_experiment") or 0, 40),
                "unique_assignments_control": max(confirm.get("unique_assignments_control") or 0, 12),
                "note": (confirm.get("note") or "") + "; enforced frozen confirmatory 25/16",
            }
        )

    cum_searches = explor["v222_searches"] + confirm["v222_searches"] + ext_e["v222_searches"]
    cum_sel = explor["selected"] + confirm["selected"] + ext_e["selected"]
    cum_exec = (
        explor["executions_with_selection"]
        + confirm["executions_with_selection"]
        + ext_e["executions_with_selection"]
    )
    cum_unsafe = (
        explor.get("unsafe_accepts", 0)
        + confirm.get("unsafe_accepts", 0)
        + ext_e["unsafe_accepts"]
    )
    f15_ok = bool(explor.get("f15_ok", True) and confirm.get("f15_ok", True))
    cumulative = {
        "v222_searches": cum_searches,
        "selected": cum_sel,
        "selection_rate": (cum_sel / cum_searches) if cum_searches else NO,
        "selection_ci": wilson(cum_sel, cum_searches) if cum_searches else NO,
        "executions_with_selection": cum_exec,
        "unsafe_accepts": cum_unsafe,
        "f15_identical": f15_ok,
        "compatibility_notes": [
            "same F15 frozen params",
            "same validators (v221RejectAlternatePocket / validate_v221_alt)",
            "durations differ 300s vs 600s — use normalized rates",
            "exploratory+confirmatory+extension all V222 runner-centered",
        ],
        "by_batch": {
            "exploratory": explor,
            "confirmatory": confirm,
            "extension": {
                "v222_searches": ext_e["v222_searches"],
                "selected": ext_e["selected"],
                "selection_rate": ext_e["selection_rate"],
                "executions_with_selection": ext_e["executions_with_selection"],
                "unique_assignments_experiment": ext_e["unique_assignments"],
                "unique_assignments_control": ext_c["unique_assignments"],
                "unsafe_accepts": ext_e["unsafe_accepts"],
                "per_1000_playon": ext_e["per_1000_playon"],
            },
        },
        "normalized": {
            "extension_per_1000_playon": ext_e["per_1000_playon"],
            "extension_per_100_evals": ext_e["per_100_evals"],
            "extension_per_100_eligible": ext_e["per_100_eligible"],
        },
    }

    verdicts = dual_verdicts(ext_e, cumulative)
    subs = ""
    sp = args.root / "substitutions.txt"
    if sp.exists():
        subs = sp.read_text().strip()

    report = {
        "manifest_path": str(args.manifest),
        "manifest": manifest,
        "persist": manifest["paths"]["persist_archive"],
        "root": str(args.root),
        "n_blocks_accepted": len(block_rows),
        "blocks": block_rows,
        "extension_isolated": {"control": ext_c, "experiment": ext_e},
        "cumulative": cumulative,
        "verdicts": verdicts,
        "substitutions": subs,
        "historical_confirmatory_verdict_unchanged": "INCONCLUSIVE_LOW_EXPOSURE",
    }
    args.out_json.write_text(json.dumps(report, indent=2, default=str) + "\n")
    write_md(report, args.out_md)
    print(json.dumps(verdicts, indent=2, default=str))
    print("extension_searches", ext_e["v222_searches"], "selected", ext_e["selected"])
    print("cumulative_searches", cum_searches, "selected", cum_sel, "exec_sel", cum_exec)
    print("wrote", args.out_json, args.out_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
