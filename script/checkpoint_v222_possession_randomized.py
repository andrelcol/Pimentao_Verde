#!/usr/bin/env python3
"""Per-match checkpoint + stopping-rule evaluation for V2.2.2 possession RCT.

No propensity matching. Does not alter frozen design.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from v222_possession_trial_ledger import (  # noqa: E402
    MANIFEST_PLAN_SHA256,
    TrialLedger,
    load_plan,
)
import analyze_advanced_support_v222_p9_behavior as p9b  # noqa: E402
import analyze_advanced_support_feasible_region as fr  # noqa: E402
from preflight_referee_validity import evaluate_match  # noqa: E402

Vec = Tuple[float, float]


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def find_rcg(match_dir: Path) -> Optional[Path]:
    cands = sorted(match_dir.rglob("*.rcg")) + sorted(match_dir.rglob("*.rcg.gz"))
    # Prefer complete over incomplete
    complete = [p for p in cands if "incomplete" not in p.name]
    pool = complete or cands
    return pool[0] if pool else None


def find_support(match_dir: Path) -> Optional[Path]:
    hits = list(match_dir.rglob("support_analysis.jsonl"))
    return hits[0] if hits else None


def resolve_match_dir(acquire_root: Path, enroll: dict) -> Optional[Path]:
    """Map ledger enroll row to on-disk match archive.

    Prefer block_id (stable across runner), then match_id substring, then
    possession_id / trial_id presence in support logs.
    """
    block = enroll.get("block_id") or ""
    if block:
        bd = acquire_root / block
        if bd.is_dir():
            cands = sorted(
                [p for p in bd.glob("match_*") if p.is_dir() and find_rcg(p)],
                key=lambda p: p.stat().st_mtime,
            )
            if cands:
                return cands[-1]
    mid = enroll.get("match_id") or ""
    if mid:
        for p in acquire_root.rglob("match_*"):
            if p.is_dir() and mid in str(p) and find_rcg(p):
                return p
    pid = enroll.get("possession_id") or ""
    tid = enroll.get("trial_id") or ""
    if pid or tid:
        for sp in acquire_root.rglob("support_analysis.jsonl"):
            try:
                txt = sp.read_text(errors="replace")
            except OSError:
                continue
            if (pid and pid in txt) or (tid and tid in txt):
                cur = sp.parent
                for _ in range(6):
                    if find_rcg(cur):
                        return cur
                    if cur.parent == cur:
                        break
                    cur = cur.parent
    return None


def side_from_trial_logs(match_dir: Path) -> str:
    sp = find_support(match_dir)
    if not sp:
        return "right"
    for line in sp.read_text(errors="replace").splitlines():
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        if o.get("type") == "v222_possession_trial" and o.get("side"):
            return o["side"]
        if "side" in o:
            return o["side"]
    return "right"


def frame_at(rcg: fr.RcgIndex, cycle: int, side: str) -> Optional[dict]:
    return p9b.rcg_frame(rcg, cycle, side)


def build_episode_from_enroll(
    enroll: dict,
    match_dir: Path,
    analysis_manifest: dict,
) -> Optional[dict]:
    rcg_path = find_rcg(match_dir)
    if not rcg_path:
        return None
    side = side_from_trial_logs(match_dir)
    rcg = fr.RcgIndex(rcg_path)
    cyc = int(enroll["eligible_cycle"])
    frame = frame_at(rcg, cyc, side)
    target = enroll.get("target") or {}
    tx, ty = float(target.get("x", 0.0)), float(target.get("y", 0.0))
    runner_u = int(enroll.get("runner_unum", -1))
    if not frame or not frame.get("ball") or 9 not in frame.get("teammates", {}):
        return {
            "trial_index": enroll["trial_index"],
            "assigned_arm": enroll["assigned_arm"],
            "possession_id": enroll["possession_id"],
            "index_cycle": cyc,
            "runner_unum": runner_u,
            "target": [tx, ty],
            "carrier_pos": [0.0, 0.0],
            "opponents": {},
            "offside_line_x": 0.0,
            "side": side,
            "rcg": str(rcg_path),
            "post15_ok": False,
            "possession_ok": False,
            "match_dir": str(match_dir),
            "build_error": "missing_index_frame",
        }
    carrier = frame["teammates"][9]
    opponents = {int(k): list(v) for k, v in frame.get("opponents", {}).items()}
    post_ok = all(frame_at(rcg, cyc + d, side) is not None for d in range(0, 16))
    return {
        "trial_index": enroll["trial_index"],
        "assigned_arm": enroll["assigned_arm"],
        "possession_id": enroll["possession_id"],
        "trial_id": enroll.get("trial_id"),
        "match_id": enroll.get("match_id"),
        "index_cycle": cyc,
        "runner_unum": runner_u,
        "target": [tx, ty],
        "carrier_pos": list(carrier),
        "opponents": opponents,
        "offside_line_x": float(frame.get("offside_line_x", 0.0)),
        "side": side,
        "rcg": str(rcg_path),
        "post15_ok": post_ok,
        "possession_ok": True,
        "match_dir": str(match_dir),
        "key": f"{enroll.get('match_id')}|{enroll['possession_id']}|{enroll['trial_index']}",
    }


def audit_control_contamination(match_dir: Path) -> List[dict]:
    bad = []
    sp = find_support(match_dir)
    if not sp:
        return bad
    for line in sp.read_text(errors="replace").splitlines():
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        if o.get("type") == "v222_possession_trial":
            if o.get("assigned_arm") == "CONTROL_SHADOW" and o.get("assignment_created"):
                bad.append({"kind": "trial_log_assignment", "trial_id": o.get("trial_id")})
        if o.get("type") == "v222_worldmodel_shadow" and o.get("mode") == "control_shadow":
            d = o.get("decision") or {}
            if d.get("assignment_created") or d.get("behavior_applied") or d.get("hold_state_created"):
                bad.append({"kind": "shadow_dump_mutation", "cycle": o.get("cycle")})
    return bad


def washout_gaps(enrolled: List[dict]) -> List[dict]:
    viol = []
    by_match: Dict[str, List[dict]] = defaultdict(list)
    for e in enrolled:
        by_match[e.get("match_id", "")].append(e)
    for mid, rows in by_match.items():
        rows = sorted(rows, key=lambda x: int(x.get("eligible_cycle", -1)))
        for a, b in zip(rows, rows[1:]):
            gap = int(b["eligible_cycle"]) - int(a["eligible_cycle"])
            if gap <= 30:
                viol.append(
                    {
                        "match_id": mid,
                        "a": a["trial_index"],
                        "b": b["trial_index"],
                        "gap": gap,
                    }
                )
    return viol


def newcombe_rd_ci(x1: int, n1: int, x2: int, n2: int, z: float = 1.96) -> Tuple[float, float, float]:
    """Risk difference p1-p2 with simple Wald CI (small-sample caveat noted in report)."""
    if n1 <= 0 or n2 <= 0:
        return (float("nan"), float("nan"), float("nan"))
    p1, p2 = x1 / n1, x2 / n2
    rd = p1 - p2
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    return (rd, rd - z * se, rd + z * se)


def permutation_p(outcomes_t: List[bool], outcomes_c: List[bool], sequence_arms: List[str], n_perm: int = 2000) -> float:
    """Permutation test reassigning arms along frozen enrollment order under random reshuffles of the used prefix."""
    import random

    y = outcomes_t + outcomes_c
    n_t = len(outcomes_t)
    n = len(y)
    if n_t == 0 or len(outcomes_c) == 0 or n < 2:
        return float("nan")
    # Observed RD using assigned split sizes from sequence
    obs = (sum(outcomes_t) / n_t) - (sum(outcomes_c) / len(outcomes_c))
    # Build arm multiset from observed sequence prefix
    arms = list(sequence_arms[:n])
    if len(arms) != n:
        arms = ["TREATMENT_APPLY"] * n_t + ["CONTROL_SHADOW"] * (n - n_t)
    rng = random.Random(20260928)
    extreme = 0
    for _ in range(n_perm):
        shuffled = arms[:]
        rng.shuffle(shuffled)
        yt = [yi for yi, a in zip(y, shuffled) if a == "TREATMENT_APPLY"]
        yc = [yi for yi, a in zip(y, shuffled) if a == "CONTROL_SHADOW"]
        if not yt or not yc:
            continue
        rd = (sum(yt) / len(yt)) - (sum(yc) / len(yc))
        if abs(rd) >= abs(obs) - 1e-15:
            extreme += 1
    return extreme / n_perm


def checkpoint(
    *,
    acquire_root: Path,
    ledger_dir: Path,
    plan_path: Path,
    manifest_path: Path,
    run_id: str,
    match_index: int,
    match_dir: Path,
    port: int,
    out_dir: Path,
) -> Dict[str, Any]:
    manifest = load_json(manifest_path)
    analysis_m = load_json(
        Path("docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json")
    )
    plan = load_plan(plan_path)
    led = TrialLedger(ledger_dir, plan, run_id)
    enrolled = led.enrolled_events()
    audit = led.audit_integrity()

    # Referee
    ref = evaluate_match(
        match_dir,
        port=port,
        check_port_residue=False,
        require_complete_lifecycle=True,
        expected_start_count=2,
    )

    # Integrity hard stops
    violations: List[Any] = list(audit.get("violations") or [])
    wash = washout_gaps(enrolled)
    if wash:
        violations.append({"washout_gap": wash})
    contam = audit_control_contamination(match_dir)
    if contam:
        violations.append({"control_contamination": contam})

    observed = [e["assigned_arm"] for e in enrolled]
    expected = [plan.arm_at(int(e["trial_index"])) for e in enrolled]
    seq_ok = observed == expected
    if not seq_ok:
        violations.append({"sequence_mismatch": {"observed": observed, "expected": expected}})

    # Reconstruct outcomes for all enrolled so far
    # Map match_id -> match_dir under acquire_root
    match_dirs = {p.name: p for p in acquire_root.rglob("match_*") if p.is_dir()}
    # Also index by parent block
    episodes = []
    outcomes = []
    for e in enrolled:
        md = resolve_match_dir(acquire_root, e)
        if md is None and match_dir and find_rcg(match_dir):
            # last resort: only for enrollments of the just-finished match
            sidecar = out_dir / "current_match_id.txt"
            if sidecar.is_file() and sidecar.read_text().strip() == e.get("match_id"):
                md = match_dir
        if md is None:
            outcomes.append(
                {
                    "trial_index": e["trial_index"],
                    "assigned_arm": e["assigned_arm"],
                    "match_id": e.get("match_id"),
                    "possession_id": e.get("possession_id"),
                    "primary_observable": False,
                    "REAL_OPTION_PERSISTED_GE_2": None,
                    "class": "H_NOT_OBSERVABLE",
                    "missing": True,
                    "missing_reason": "match_dir_not_resolved",
                }
            )
            continue
        ep = build_episode_from_enroll(e, md, analysis_m)
        if not ep:
            continue
        episodes.append(ep)
        if ep.get("build_error"):
            outcomes.append(
                {
                    "trial_index": e["trial_index"],
                    "assigned_arm": e["assigned_arm"],
                    "primary_observable": False,
                    "REAL_OPTION_PERSISTED_GE_2": False,
                    "class": "H_NOT_OBSERVABLE",
                    "missing": True,
                }
            )
            continue
        sim = p9b.simulate_episode(ep, analysis_m, is_shadow=(e["assigned_arm"] == "CONTROL_SHADOW"))
        # Manifest primary: ANY_REAL_PASS_OPTION_CREATED with lifetime>=2
        # In p9b, ANY_REAL_PASS_OPTION_CREATED already requires persist2
        primary = bool(sim.get("ANY_REAL_PASS_OPTION_CREATED"))
        observable = bool(ep.get("post15_ok")) and sim.get("class") != "H_NOT_OBSERVABLE"
        min_d = sim.get("min_runner_target_dist")
        approached = isinstance(min_d, (int, float)) and min_d <= 5.0
        outcomes.append(
            {
                "trial_index": e["trial_index"],
                "assigned_arm": e["assigned_arm"],
                "match_id": e.get("match_id"),
                "possession_id": e.get("possession_id"),
                "primary_observable": observable,
                "REAL_OPTION_PERSISTED_GE_2": primary if observable else None,
                "class": sim.get("class"),
                "approached": approached,
                "RUNNER_REACHED_USEFUL_REGION": sim.get("RUNNER_REACHED_USEFUL_REGION"),
                "ANY_REAL_PASS_OPTION_CREATED": sim.get("ANY_REAL_PASS_OPTION_CREATED"),
                "OPTION_LIFETIME": sim.get("OPTION_LIFETIME"),
                "passed_to_runner": sim.get("passed_to_runner"),
                "POSSESSION_PROGRESSION": sim.get("POSSESSION_PROGRESSION")
                if "POSSESSION_PROGRESSION" in sim
                else sim.get("progression"),
                "missing": not observable,
                "censored": sim.get("censor_reason"),
                "simulate": {k: sim[k] for k in sim if k not in ("lanes", "runner_dists", "option_flags", "lanes_sample")},
            }
        )

    # Per-arm observable primary rates (ITT complete-case)
    by_arm = {"TREATMENT_APPLY": [], "CONTROL_SHADOW": []}
    for o in outcomes:
        if o.get("primary_observable") and o.get("REAL_OPTION_PERSISTED_GE_2") is not None:
            by_arm[o["assigned_arm"]].append(bool(o["REAL_OPTION_PERSISTED_GE_2"]))

    n_t_obs = len(by_arm["TREATMENT_APPLY"])
    n_c_obs = len(by_arm["CONTROL_SHADOW"])
    s_t = sum(by_arm["TREATMENT_APPLY"])
    s_c = sum(by_arm["CONTROL_SHADOW"])
    rate_t = (s_t / n_t_obs) if n_t_obs else None
    rate_c = (s_c / n_c_obs) if n_c_obs else None
    rd = (rate_t - rate_c) if (rate_t is not None and rate_c is not None) else None

    n_t_enroll = sum(1 for e in enrolled if e["assigned_arm"] == "TREATMENT_APPLY")
    n_c_enroll = sum(1 for e in enrolled if e["assigned_arm"] == "CONTROL_SHADOW")

    matches_with_both = 0
    dry_matches = 0
    match_counts = Counter(e.get("match_id") for e in enrolled)
    # estimate matches run from acquire_root smoke_block / acquire_block dirs
    block_dirs = sorted(
        [
            p
            for p in acquire_root.iterdir()
            if p.is_dir() and (p.name.startswith("acquire_block_") or p.name.startswith("smoke_block_") or p.name.startswith("block_"))
        ]
    )
    n_matches_run = match_index  # caller passes current completed count

    # matches with both arms
    arms_by_match: Dict[str, set] = defaultdict(set)
    for e in enrolled:
        arms_by_match[e.get("match_id", "")].add(e["assigned_arm"])
    matches_with_both = sum(
        1
        for arms in arms_by_match.values()
        if "TREATMENT_APPLY" in arms and "CONTROL_SHADOW" in arms
    )

    stop = manifest["analysis"]["stopping_rule"]
    min_obs = int(manifest["analysis"]["min_episodes_per_arm"])
    min_both = int(manifest["analysis"]["min_matches_with_both_arms"])
    max_matches = int(manifest["analysis"]["max_matches"])

    stop_met = (n_t_obs >= min_obs and n_c_obs >= min_obs and matches_with_both >= min_both) or (
        n_matches_run >= max_matches
    )
    stop_reason = None
    if n_t_obs >= min_obs and n_c_obs >= min_obs and matches_with_both >= min_both:
        stop_reason = "targets_met_observable_primaries"
    elif n_matches_run >= max_matches:
        stop_reason = "max_matches"

    hard_fail = None
    if not ref.get("valid_complete_match") or not ref.get("valid_for_behavioral_analysis"):
        hard_fail = "REFEREE_VALIDITY_FAILED"
    if contam:
        hard_fail = "CONTROL_CONTAMINATION_DETECTED"
    if not seq_ok or wash or any("reuse" in str(v) or "skip" in str(v).lower() for v in violations):
        hard_fail = "RANDOMIZATION_INTEGRITY_FAILED"

    # New trials this match
    new_trials = [e for e in enrolled if e.get("match_id") and match_dir and e.get("match_id") in str(match_dir) or False]
    # Better: match_id env
    # Use exact match_id from enrollments that belong to this match folder name
    this_match_id = None
    for e in enrolled:
        if find_rcg(match_dir) and e.get("match_id"):
            # pick enrollments whose match_id appears in checkpoint sidecar written by runner
            pass
    sidecar = out_dir / "current_match_id.txt"
    if sidecar.is_file():
        this_match_id = sidecar.read_text().strip()
    new_trials = [e for e in enrolled if e.get("match_id") == this_match_id] if this_match_id else []

    result = {
        "match_index": match_index,
        "match_dir": str(match_dir),
        "port": port,
        "referee": {
            "valid_complete_match": ref.get("valid_complete_match"),
            "valid_for_behavioral_analysis": ref.get("valid_for_behavioral_analysis"),
            "force_play_on_count": ref.get("force_play_on_count"),
            "start_command_count": ref.get("start_command_count"),
            "time_extended": ref.get("time_extended"),
            "invalid_reasons": ref.get("invalid_reasons"),
            "score": ref.get("score") or ref.get("final_score"),
        },
        "ledger_audit_ok": bool(audit.get("ok") or audit.get("sequence_parity")),
        "sequence_parity_100": seq_ok,
        "observed_arms_prefix": observed,
        "n_enrolled_total": len(enrolled),
        "n_treatment_enrolled": n_t_enroll,
        "n_control_enrolled": n_c_enroll,
        "n_treatment_observable_primary": n_t_obs,
        "n_control_observable_primary": n_c_obs,
        "primary_success_t": s_t,
        "primary_success_c": s_c,
        "primary_rate_t": rate_t,
        "primary_rate_c": rate_c,
        "primary_rd": rd,
        "matches_with_both_arms": matches_with_both,
        "new_trials_this_match": [
            {"trial_index": e["trial_index"], "arm": e["assigned_arm"]} for e in new_trials
        ],
        "violations": violations,
        "control_contamination": contam,
        "washout_violations": wash,
        "stop_met": stop_met,
        "stop_reason": stop_reason,
        "hard_fail": hard_fail,
        "stopping_rule": stop,
        "targets": {
            "min_observable_per_arm": min_obs,
            "min_matches_with_both_arms": min_both,
            "max_matches": max_matches,
        },
        "outcomes": outcomes,
        "episodes": episodes,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"checkpoint_match_{match_index:02d}.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n"
    )
    # markdown brief
    md = [
        f"# Checkpoint match {match_index}",
        "",
        f"- port: {port}",
        f"- enrolled total: {len(enrolled)} (T={n_t_enroll}, C={n_c_enroll})",
        f"- observable primaries: T={n_t_obs} C={n_c_obs}",
        f"- primary successes: T={s_t} C={s_c}",
        f"- RD: {rd}",
        f"- matches with both arms: {matches_with_both}",
        f"- sequence parity: {seq_ok}",
        f"- referee valid_complete_match: {ref.get('valid_complete_match')}",
        f"- stop_met: {stop_met} ({stop_reason})",
        f"- hard_fail: {hard_fail}",
        f"- violations: {len(violations)}",
        "",
    ]
    (out_dir / f"checkpoint_match_{match_index:02d}.md").write_text("\n".join(md))
    # cumulative state for runner
    (out_dir / "latest_checkpoint.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n"
    )
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--acquire-root", type=Path, required=True)
    ap.add_argument("--ledger", type=Path, required=True)
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--match-index", type=int, required=True)
    ap.add_argument("--match-dir", type=Path, required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--match-id", default="")
    args = ap.parse_args()
    if args.match_id:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "current_match_id.txt").write_text(args.match_id + "\n")
    result = checkpoint(
        acquire_root=args.acquire_root,
        ledger_dir=args.ledger,
        plan_path=args.plan,
        manifest_path=args.manifest,
        run_id=args.run_id,
        match_index=args.match_index,
        match_dir=args.match_dir,
        port=args.port,
        out_dir=args.out_dir,
    )
    print(
        json.dumps(
            {
                "match_index": result["match_index"],
                "stop_met": result["stop_met"],
                "hard_fail": result["hard_fail"],
                "n_enrolled_total": result["n_enrolled_total"],
                "obs_T": result["n_treatment_observable_primary"],
                "obs_C": result["n_control_observable_primary"],
                "succ_T": result["primary_success_t"],
                "succ_C": result["primary_success_c"],
                "RD": result["primary_rd"],
                "both_arm_matches": result["matches_with_both_arms"],
                "seq_ok": result["sequence_parity_100"],
            },
            indent=2,
        )
    )
    if result["hard_fail"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
