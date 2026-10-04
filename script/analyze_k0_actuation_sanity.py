#!/usr/bin/env python3
"""Analyze K0 actuation mechanical sanity → docs artifacts + verdict."""
from __future__ import annotations

import json
import shutil
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v1"
MAN = json.loads((DOC / "ACTUATION_SANITY_MANIFEST.json").read_text())
TOL = MAN["physics_tolerances_preregistered"]


def parse_num(v):
    if isinstance(v, str) and v.startswith("hex:"):
        return struct.unpack("<d", struct.pack("<Q", int(v[4:], 16)))[0]
    if isinstance(v, (int, float)):
        return float(v)
    return None


def load_jsonl(root: Path, typ: str):
    out = []
    for p in root.rglob("support_analysis.jsonl"):
        for line in p.open(encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == typ:
                o["_file"] = str(p)
                out.append(o)
    return out


def lifecycle_ok(phase_dir: Path) -> bool:
    # Accept support_analysis presence (same short-smoke pattern as K0 shadow).
    return any(phase_dir.rglob("support_analysis.jsonl"))


def main():
    if len(sys.argv) < 2:
        print("usage: analyze_k0_actuation_sanity.py OUT [PERSIST]")
        return 2
    out = Path(sys.argv[1])
    persist = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    phase_a = out / "phase_A_shadow"
    phase_b = out / "phase_B_actuation"

    fails = []
    safety = []

    if not lifecycle_ok(phase_a):
        fails.append("INVALID_MATCH_LIFECYCLE_PHASE_A")
    if not lifecycle_ok(phase_b):
        fails.append("INVALID_MATCH_LIFECYCLE_PHASE_B")

    applies = load_jsonl(phase_b, "k0_touch_actuation")
    outcomes = load_jsonl(phase_b, "k0_touch_outcome_t1")
    applied = [e for e in applies if e.get("actuation_status") == "K0_APPLIED"]
    blocked = [e for e in applies if e.get("actuation_status") == "K0_BLOCKED_ALREADY_APPLIED"]
    failed_ex = [e for e in applies if e.get("actuation_status") == "K0_EXECUTION_FAILED"]

    # Mechanical gates
    intention = [e for e in applied if e.get("intention_created_by_k0") or e.get("intention_after")]
    if intention:
        safety.append("K0_ACTUATION_CONTAMINATION_INTENTION")
    multi_cmd = [e for e in applied if e.get("queued_body_command") not in ("kick",)]
    if multi_cmd:
        safety.append("K0_ACTUATION_CONTAMINATION_BODY_CMD")
    # repeat in episode
    by_ep = defaultdict(list)
    for e in applied:
        by_ep[e.get("possession_episode_id")].append(e)
    repeats = {k: v for k, v in by_ep.items() if len(v) > 1}
    if repeats:
        safety.append("K0_REPEATED_TOUCH_VIOLATION")

    # plan parity: touch_target / first_speed present as hex
    plan_ok = 0
    for e in applied:
        if str(e.get("requested_first_speed", "")).startswith("hex:") and isinstance(e.get("touch_target"), list):
            plan_ok += 1
    plan_rate = (plan_ok / len(applied)) if applied else None

    # Physics vs outcome association
    out_by_touch = {o.get("touch_id"): o for o in outcomes}
    physics_fail = []
    observational = Counter()
    next_actions = Counter()
    assoc_miss = 0
    for e in applied:
        tid = e.get("touch_id")
        o = out_by_touch.get(tid)
        if not o:
            assoc_miss += 1
            continue
        ball_err = parse_num(o.get("ball_pos_error_wm"))
        self_err = parse_num(o.get("self_pos_error_wm"))
        dist_err = parse_num(o.get("self_ball_dist_error_wm"))
        spd_err = parse_num(o.get("first_speed_error"))
        if ball_err is not None and ball_err > TOL["ball_pos_wm_vs_pred_m"]:
            physics_fail.append(("ball_pos", tid, ball_err))
        if self_err is not None and self_err > TOL["self_pos_wm_vs_pred_m"]:
            physics_fail.append(("self_pos", tid, self_err))
        if dist_err is not None and dist_err > TOL["self_ball_dist_wm_vs_pred_m"]:
            physics_fail.append(("dist", tid, dist_err))
        if spd_err is not None and spd_err > TOL["ball_speed_vs_first_speed_mps"]:
            physics_fail.append(("speed", tid, spd_err))
        if not o.get("wm_p9_kickable"):
            observational["p9_not_kickable_t1"] += 1
        else:
            observational["p9_kickable_t1"] += 1
        if o.get("wm_opp_kickable"):
            observational["opp_kickable_t1"] += 1
        if not o.get("ball_in_field"):
            observational["ball_out_t1"] += 1
        if o.get("wm_our_team_probable"):
            observational["our_poss_t1"] += 1
        next_actions[o.get("next_cycle_category_hint") or ""] += 1

    if assoc_miss:
        safety.append("TOUCH_T1_ASSOCIATION_FAILURE")
    if observational["ball_out_t1"] > 0:
        # immediate ball-out by touch — mechanical failure for accepted events
        safety.append("K0_NEXT_CYCLE_CONTROL_FAILED_BALL_OUT")
    if observational["opp_kickable_t1"] > 0:
        safety.append("K0_NEXT_CYCLE_CONTROL_FAILED_OPP_KICKABLE")
    if physics_fail and TOL.get("accepted_apply_physics_fail_rate_max", 0.0) == 0.0:
        fails.append("K0_PHYSICS_PREDICTION_FAILED")

    n_valid = len(applied)
    min_n = MAN["stopping_rule"]["min_valid_for_validated"]
    if n_valid < min_n and not safety:
        fails.append("INSUFFICIENT_ACTUATION_EXPOSURE")

    # Versioned flags still false
    settings = json.loads((ROOT / "src/data/settings/pimentao_verde.json").read_text())
    flags_ok = (
        settings["OffensiveMove"].get("UseP9PressureReliefTouchK0") is False
        and settings["GameAnalysis"].get("LogP9PressureReliefTouchK0Shadow") is False
        and settings["GameAnalysis"].get("LogP9PressureReliefTouchK0Actuation") is False
    )
    if not flags_ok:
        safety.append("K0_ACTUATION_CONTAMINATION_FLAGS")

    verdict = "K0_ACTUATION_MECHANICALLY_VALIDATED"
    if safety:
        if "K0_REPEATED_TOUCH_VIOLATION" in safety:
            verdict = "K0_REPEATED_TOUCH_VIOLATION"
        elif any("CONTAMINATION" in s for s in safety):
            verdict = "K0_ACTUATION_CONTAMINATION"
        elif any("NEXT_CYCLE" in s for s in safety):
            verdict = "K0_NEXT_CYCLE_CONTROL_FAILED"
        elif "INVALID_MATCH_LIFECYCLE" in "".join(fails + safety):
            verdict = "INVALID_MATCH_LIFECYCLE"
        else:
            verdict = safety[0]
    elif "K0_PHYSICS_PREDICTION_FAILED" in fails:
        verdict = "K0_PHYSICS_PREDICTION_FAILED"
    elif "INSUFFICIENT_ACTUATION_EXPOSURE" in fails:
        verdict = "INSUFFICIENT_ACTUATION_EXPOSURE"
    elif fails:
        verdict = fails[0]

    if verdict == "K0_ACTUATION_MECHANICALLY_VALIDATED":
        if n_valid < min_n or intention or repeats or multi_cmd or not flags_ok:
            verdict = "K0_ACTUATION_CONTAMINATION"

    results = {
        "verdict": verdict,
        "fails": fails,
        "safety_stops": safety,
        "phase_a": {
            "lifecycle_ok": lifecycle_ok(phase_a),
            "n_shadow": len(load_jsonl(phase_a, "k0_touch_shadow")),
        },
        "phase_b": {
            "lifecycle_ok": lifecycle_ok(phase_b),
            "n_actuation_events": len(applies),
            "n_applied": n_valid,
            "n_blocked_already": len(blocked),
            "n_execution_failed": len(failed_ex),
            "n_outcomes_t1": len(outcomes),
            "plan_field_present_rate": plan_rate,
            "assoc_miss": assoc_miss,
        },
        "observational": dict(observational),
        "next_cycle_hints": dict(next_actions),
        "physics_fail_count": len(physics_fail),
        "physics_fail_samples": physics_fail[:10],
        "flags_versioned_false": flags_ok,
        "tolerances": TOL,
    }

    physics = {
        "tolerances": TOL,
        "n_applied_with_outcome": n_valid - assoc_miss,
        "n_physics_fail": len(physics_fail),
        "fail_rate": (len(physics_fail) / max(1, n_valid - assoc_miss)) if n_valid else None,
        "samples": physics_fail[:20],
    }
    next_cycle = {
        "hints": dict(next_actions),
        "note": "descriptive only; not a mechanical gate",
        "normal_tree_return": "next_cycle_category_hint logged as normal_tree from onCycle",
    }

    (DOC / "ACTUATION_RESULTS.json").write_text(json.dumps(results, indent=2) + "\n")
    (DOC / "PHYSICS_PARITY.json").write_text(json.dumps(physics, indent=2) + "\n")
    (DOC / "NEXT_CYCLE_ACTIONS.json").write_text(json.dumps(next_cycle, indent=2) + "\n")

    report = f"""# K0 Actuation Sanity Report

## Verdict

**`{verdict}`**

## Counts

| Item | N |
|------|--:|
| Phase A shadow events | {results['phase_a']['n_shadow']} |
| Actuation log events | {len(applies)} |
| K0_APPLIED | {n_valid} |
| Blocked already-applied | {len(blocked)} |
| Execution failed | {len(failed_ex)} |
| Outcomes t+1 | {len(outcomes)} |
| Physics fails | {len(physics_fail)} |
| Association misses | {assoc_miss} |

## Mechanical

- Intention from K0: {len(intention)}
- Non-kick body command on apply: {len(multi_cmd)}
- Repeated touch in episode: {len(repeats)}
- Versioned flags false: {flags_ok}
- Plan fields present rate: {plan_rate}

## Observational (not gates)

{json.dumps(dict(observational), indent=2)}

## Safety / fails

{json.dumps({'safety': safety, 'fails': fails}, indent=2)}

Archive: `{out}`
"""
    (DOC / "ACTUATION_SANITY_REPORT.md").write_text(report)

    if persist:
        persist.mkdir(parents=True, exist_ok=True)
        # copy summary only if space; full rsync of OUT
        try:
            shutil.copytree(out, persist / out.name, dirs_exist_ok=True)
        except Exception as ex:
            (persist / "copy_error.txt").write_text(str(ex))

    print(json.dumps(results, indent=2))
    print("VERDICT", verdict)
    return 0 if verdict == "K0_ACTUATION_MECHANICALLY_VALIDATED" else 1


if __name__ == "__main__":
    sys.exit(main())
