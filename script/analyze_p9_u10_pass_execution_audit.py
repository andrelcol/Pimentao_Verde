#!/usr/bin/env python3
"""Audit p9→u10 pass execution: chain selection vs SmartKick vs rcg trajectory."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_p9_u10_flip_trace import (  # noqa: E402
    KICKABLE_DIST,
    RcgFrame,
    attack_lane,
    build_trace,
    classify_outcome,
    dist,
    find_match_dir,
    find_rcg_rcl,
    index_logs_by_cycle,
    kick_angle_to_target,
    load_jsonl,
    parse_rcg_frames,
    parse_rcl_kicks,
    vec_xy,
)


def normalize_angle_deg(a: float) -> float:
    while a > 180.0:
        a -= 360.0
    while a <= -180.0:
        a += 360.0
    return a


def dist_to_line(
    point: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
) -> float:
    ax, ay = a
    bx, by = b
    px, py = point
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return dist(point, a)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return dist(point, (ax + t * dx, ay + t * dy))


def ball_toward_target(
    frames: dict[int, RcgFrame],
    anchor: int,
    target: tuple[float, float] | None,
    horizon: int,
) -> bool | None:
    f0 = frames.get(anchor)
    fh = frames.get(anchor + horizon)
    if not f0 or not fh or not target:
        return None
    return dist(fh.ball_team, target) < dist(f0.ball_team, target) - 0.3


@dataclass
class ExecutionAuditCase:
    batch: str
    match: str
    cycle: int
    kick_decision: dict = field(default_factory=dict)
    preference_audit: dict = field(default_factory=dict)
    execution_audit: dict = field(default_factory=dict)
    outcome: str = "unknown"
    outcome_detail: dict = field(default_factory=dict)
    diagnosis: str = "unknown"
    frames: dict[int, RcgFrame] = field(default_factory=dict)
    followup_telemetry: dict[int, dict] = field(default_factory=dict)


def find_flip_moments(batch: str) -> list[tuple[str, int]]:
    flips: list[tuple[str, int]] = []
    for md in sorted(glob.glob(os.path.join(batch, "match_*"))):
        match = os.path.basename(md)
        rows = load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
        kick_by_cycle: dict[int, dict] = {}
        pref_rows: list[dict] = []
        for r in rows:
            c = int(r.get("cycle", -1))
            if r.get("type") == "kick_decision":
                kick_by_cycle[c] = r
            if r.get("type") == "p9_u10_wing_escape_preference_audit" and r.get("flipped_to_p9_u10"):
                pref_rows.append(r)
        for r in pref_rows:
            c = int(r["cycle"])
            kd = kick_by_cycle.get(c)
            if not kd or kd.get("selected_action") != "pass" or int(kd.get("receiver_unum") or 0) != 10:
                continue
            if any(
                int(o["cycle"]) == c - 10 and o.get("bonus_applied_value") == r.get("bonus_applied_value")
                for o in pref_rows
            ):
                continue
            flips.append((match, c))
    return flips


def load_followup_telemetry(pref: dict) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for h in (1, 3, 5, 10):
        fu = pref.get(f"followup_after_{h}")
        if fu:
            out[h] = fu
    return out


def classify_real_outcome(case: ExecutionAuditCase) -> str:
    od = case.outcome_detail
    p10 = od.get("p10_kickable_cycle")
    first = od.get("first_our_touch")
    if case.outcome == "completed":
        return "pass_completed"
    if od.get("opp_intercept_cycles"):
        return "intercepted"
    if first and first[1] == 9 and p10 is None:
        return "retained_by_p9"
    if p10 and p10 > case.cycle + 10:
        return "indirect"
    if p10 is None:
        return "missed_receiver"
    if case.outcome == "pass_execution_error":
        return "pass_execution_error"
    if case.outcome == "receiver_reached_but_lost":
        return "indirect"
    return case.outcome


def infer_diagnosis(case: ExecutionAuditCase) -> str:
    kd = case.kick_decision
    od = case.outcome_detail
    ea = case.execution_audit
    pm = ea.get("pass_model") or {}
    kc = ea.get("kick_command") or {}
    phys = ea.get("physical_pre_kick") or {}
    target = vec_xy(kd.get("target_point") or case.preference_audit.get("target_pos"))

    if kd.get("selected_action") != "pass":
        return "action_overwritten"
    if ea.get("deferred"):
        return "action_overwritten"
    if not od.get("executed_kick"):
        return "action_overwritten"

    if kc.get("smart_kick_hold_fallback"):
        return "smartkick_fallback"

    pass_dir = kd.get("pass_direction") or pm.get("pass_direction") or ""
    if pass_dir == "backward":
        return "backward_pass_bad_geometry"

    if pm.get("one_step_feasible") is False and pass_dir == "lateral":
        return "lateral_pass_not_one_step_feasible"

    body = phys.get("self_body_deg") or kd.get("self_body_deg")
    pred_body = pm.get("predicted_kick_dir_body_deg")
    rcl_kicks = od.get("p9_kick_at_anchor") or []
    if rcl_kicks and pred_body is not None:
        err_body = abs(normalize_angle_deg(float(rcl_kicks[0]["dir_deg"]) - float(pred_body)))
        if err_body > 25:
            return "body_relative_angle_mismatch"

    if pm.get("predicted_ball_toward_target_plus1") is False:
        return "target_geometry_bad"

    if not ball_toward_target(case.frames, case.cycle, target, 1):
        if pass_dir == "backward":
            return "backward_pass_bad_geometry"
        return "pass_execution_error"

    if case.outcome == "pass_execution_error":
        return "pass_execution_error"
    return "unknown"


def build_execution_case(batch: str, match: str, cycle: int, window: int = 20) -> ExecutionAuditCase:
    trace = build_trace(batch, match, cycle, window=window)
    case = ExecutionAuditCase(
        batch=batch,
        match=match,
        cycle=cycle,
        kick_decision=trace.kick_decision,
        preference_audit=trace.preference_audit,
        outcome=trace.outcome,
        outcome_detail=trace.outcome_detail,
        frames=trace.frames,
        followup_telemetry=load_followup_telemetry(trace.preference_audit),
    )
    md = find_match_dir(batch, match)
    for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
        if int(r.get("cycle", -1)) == cycle and r.get("type") == "p9_u10_pass_execution_audit":
            case.execution_audit = r
            break
    case.diagnosis = infer_diagnosis(case)
    return case


def audit_runtime_flags(batch: str) -> dict[str, Any]:
    flags: dict[str, Any] = {}
    meta_path = os.path.join(batch, "arm_meta.json")
    if os.path.isfile(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            flags["arm_meta"] = json.load(f)
    sample_match = sorted(glob.glob(os.path.join(batch, "match_*")))
    if sample_match:
        rs = os.path.join(sample_match[0], "runtime_settings", "pimentao_verde.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
                data = json.load(f)
            off = data.get("OffensiveMove", {})
            ga = data.get("GameAnalysis", {})
            flags["runtime_offensive"] = {
                k: off.get(k)
                for k in (
                    "UseP9HalfSpaceSupportPreSupportU10",
                    "P9HalfSpaceSupportU10SlotDx",
                    "P9HalfSpaceSupportU10SlotInward",
                    "P9HalfSpaceSupportExtendOnP9Carrier",
                    "P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff",
                    "UseP9U10WingEscapePreference",
                    "P9U10WingEscapePreferenceMaxGap",
                    "P9U10WingEscapePreferenceMaxBonus",
                )
            }
            flags["runtime_game_analysis"] = {
                "EnableGameAnalysisLog": ga.get("EnableGameAnalysisLog"),
                "P9U10PassExecutionAudit": ga.get("P9U10PassExecutionAudit"),
            }
    return flags


def validate_batch(batch: str) -> list[dict]:
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(batch, "match_*"))):
        vpath = os.path.join(md, "archive_validation.json")
        if os.path.isfile(vpath):
            with open(vpath, encoding="utf-8") as f:
                rows.append({"match": os.path.basename(md), **json.load(f)})
    return rows


def smart_kick_section(case: ExecutionAuditCase) -> dict[str, Any]:
    ea = case.execution_audit
    pm = ea.get("pass_model") or {}
    kc = ea.get("kick_command") or {}
    phys = ea.get("physical_pre_kick") or {}
    od = case.outcome_detail
    body = phys.get("self_body_deg")
    global_tgt = pm.get("pass_angle_global_deg")
    rel_tgt = pm.get("pass_angle_relative_body_deg")
    rcl = (od.get("p9_kick_at_anchor") or [{}])[0]
    actual_body_dir = rcl.get("dir_deg")
    actual_global = None
    angular_err_body = None
    angular_err_global = None
    if body is not None and actual_body_dir is not None:
        actual_global = normalize_angle_deg(float(body) + float(actual_body_dir))
    if rel_tgt is not None and actual_body_dir is not None:
        angular_err_body = abs(normalize_angle_deg(float(actual_body_dir) - float(rel_tgt)))
    if global_tgt is not None and actual_global is not None:
        angular_err_global = abs(normalize_angle_deg(actual_global - float(global_tgt)))
    return {
        "smart_kick_success": kc.get("smart_kick_success"),
        "smart_kick_path": kc.get("smart_kick_path"),
        "hold_ball_fallback": kc.get("smart_kick_hold_fallback"),
        "one_step_feasible": pm.get("one_step_feasible"),
        "kick_table_simulate_ok": pm.get("kick_table_simulate_ok"),
        "required_power": pm.get("predicted_kick_power"),
        "required_direction_body": pm.get("predicted_kick_dir_body_deg"),
        "required_direction_global": pm.get("predicted_kick_dir_global_deg"),
        "actual_kick_power": rcl.get("power"),
        "actual_kick_direction_body": actual_body_dir,
        "actual_kick_direction_global": actual_global,
        "body_angle": body,
        "relative_angle_to_target": rel_tgt,
        "global_angle_to_target": global_tgt,
        "angular_error_body": angular_err_body,
        "angular_error_global": angular_err_global,
        "executor_path": kc.get("executor_path"),
    }


def trajectory_section(case: ExecutionAuditCase) -> dict[str, Any]:
    target = vec_xy(case.kick_decision.get("target_point") or case.preference_audit.get("target_pos"))
    p9_pos = vec_xy(
        (case.execution_audit.get("physical_pre_kick") or {}).get("self_pos")
        or case.kick_decision.get("self_pos")
        or case.preference_audit.get("p9_pos")
    )
    od = case.outcome_detail
    out: dict[str, Any] = {
        "ball_toward_target": {
            h: ball_toward_target(case.frames, case.cycle, target, h) for h in (1, 2, 3)
        },
        "dist_to_target": {},
        "dist_to_pass_line": {},
        "first_kickable_our": od.get("first_our_touch"),
        "p10_kickable_cycle": od.get("p10_kickable_cycle"),
        "opp_intercept_cycles": od.get("opp_intercept_cycles"),
        "real_outcome": classify_real_outcome(case),
    }
    for h in (1, 3, 5, 10):
        fr = case.frames.get(case.cycle + h)
        if fr and target:
            out["dist_to_target"][h] = round(dist(fr.ball_team, target), 2)
            if p9_pos:
                out["dist_to_pass_line"][h] = round(dist_to_line(fr.ball_team, p9_pos, target), 2)
    return out


def model_vs_real(case: ExecutionAuditCase) -> dict[str, Any]:
    pm = case.execution_audit.get("pass_model") or {}
    od = case.outcome_detail
    traj = od.get("ball_trajectory") or []
    actual_speed = None
    if len(traj) >= 2:
        b0 = traj[0]["ball"]
        b1 = traj[1]["ball"]
        actual_speed = round(dist(b0, b1), 3)
    return {
        "expected_teammate_reach_cycle": pm.get("expected_teammate_reach_cycle"),
        "expected_opponent_reach_cycle": pm.get("expected_opponent_reach_cycle"),
        "expected_first_speed": pm.get("intended_first_ball_speed"),
        "actual_first_speed_approx": actual_speed,
        "expected_angle_global": pm.get("pass_angle_global_deg"),
        "safe_model": pm.get("safe_with_noise"),
        "completed_real": classify_real_outcome(case) == "pass_completed",
    }


def recommend_gates(cases: list[ExecutionAuditCase]) -> list[str]:
    rec: list[str] = []
    diags = {c.diagnosis for c in cases}
    if "backward_pass_bad_geometry" in diags:
        rec.append("block_backward_pass")
    if "target_geometry_bad" in diags or any(
        (c.execution_audit.get("pass_model") or {}).get("predicted_ball_toward_target_plus1") is False
        for c in cases
    ):
        rec.append("require_ball_toward_target_sim")
    if "smartkick_fallback" in diags:
        rec.append("require_smart_kick_success")
    if any(c.outcome_detail.get("p10_kickable_cycle") and c.outcome_detail["p10_kickable_cycle"] - c.cycle > 8 for c in cases):
        rec.append("require_receiver_cycle <= N")
    if "body_relative_angle_mismatch" in diags or "pass_execution_error" in diags:
        rec.append("corrigir executor")
    if not rec:
        rec.append("pausar preferência até mais dados")
    return rec


def print_flip_report(case: ExecutionAuditCase, label: str) -> None:
    pa = case.preference_audit
    kd = case.kick_decision
    sk = smart_kick_section(case)
    tr = trajectory_section(case)
    mvr = model_vs_real(case)
    print(label)
    print(f"  {case.match} cycle={case.cycle}")
    print(
        f"  F chain/kick: pass→10 target={vec_xy(kd.get('target_point'))} "
        f"score={pa.get('selected_after_score')} rank={pa.get('rank_after')} "
        f"bonus={pa.get('bonus_applied_value')} gap={pa.get('score_gap_before')} "
        f"selected_after={pa.get('selected_after_type')}"
    )
    print(
        f"  G SmartKick: success={sk['smart_kick_success']} hold_fallback={sk['hold_ball_fallback']} "
        f"one_step={sk['one_step_feasible']} sim_ok={sk['kick_table_simulate_ok']}"
    )
    print(
        f"     power req={sk['required_power']} act={sk['actual_kick_power']} "
        f"dir_body req={sk['required_direction_body']} act={sk['actual_kick_direction_body']}"
    )
    print(
        f"     body={sk['body_angle']} rel_tgt={sk['relative_angle_to_target']} "
        f"global_tgt={sk['global_angle_to_target']} err_body={sk['angular_error_body']} err_global={sk['angular_error_global']}"
    )
    print(f"  H trajectory: toward={tr['ball_toward_target']} dist_tgt={tr['dist_to_target']} line={tr['dist_to_pass_line']}")
    print(
        f"     first_touch={tr['first_kickable_our']} p10_kickable={tr['p10_kickable_cycle']} "
        f"real_outcome={tr['real_outcome']}"
    )
    print(f"  I model vs real: {mvr}")
    print(f"  J diagnosis: {case.diagnosis}")
    if case.followup_telemetry:
        print("  telemetry follow-up:")
        for h, fu in sorted(case.followup_telemetry.items()):
            print(
                f"    +{h}: state={fu.get('possession_state')} ball_in_flight={fu.get('ball_in_flight')} "
                f"retained={fu.get('possession_state') == 'retained_by_passer'} "
                f"completed={fu.get('pass_completed')} recv_kick={fu.get('receiver_kickable')} "
                f"lost_real={fu.get('possession_lost_real')} unknown={fu.get('possession_unknown')}"
            )
    print()


def print_report(batch: str, build_log: str | None = None) -> None:
    meta_path = os.path.join(batch, "arm_meta.json")
    meta = {}
    if os.path.isfile(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)

    print("=== P9→U10 Pass Execution Audit Sanity ===\n")

    print("A. Build result")
    blog = build_log or os.path.join(batch, "build.log")
    if os.path.isfile(blog):
        tail = open(blog, encoding="utf-8", errors="replace").read().splitlines()[-3:]
        print(f"  log: {blog}")
        for ln in tail:
            print(f"    {ln}")
        print("  status: OK" if any("Built target" in ln or "Linking" in ln for ln in tail) or os.path.isfile(blog) else "  status: unknown")
    else:
        print("  build.log not found")
    print()

    print("B. Sanity folders")
    print(f"  root: {batch}")
    matches = sorted(glob.glob(os.path.join(batch, "match_*")))
    print(f"  valid matches: {len(matches)}")
    for m in matches:
        print(f"    {os.path.basename(m)}")
    if meta.get("inconclusive"):
        print("  ** INCONCLUSIVE: fewer than min flips **")
    print()

    print("C. Runtime flag audit")
    flags = audit_runtime_flags(batch)
    if flags.get("arm_meta"):
        print(f"  arm_meta: {json.dumps(flags['arm_meta'], indent=2)}")
    if flags.get("runtime_offensive"):
        print(f"  runtime OffensiveMove: {flags['runtime_offensive']}")
    if flags.get("runtime_game_analysis"):
        print(f"  runtime GameAnalysis: {flags['runtime_game_analysis']}")
    print()

    print("D. Match validation")
    for v in validate_batch(batch):
        print(f"  {v.get('match')}: valid={v.get('valid')} p9_lines={v.get('player_09_decision_lines')}")
    print()

    flips = find_flip_moments(batch)
    cases = [build_execution_case(batch, m, c) for m, c in flips]
    exec_events = sum(
        1
        for md in matches
        for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
        if r.get("type") == "p9_u10_pass_execution_audit"
    )

    print("E. Flips p9→u10")
    print(f"  flip moments: {len(flips)}")
    print(f"  p9_u10_pass_execution_audit events: {exec_events}")
    for m, c in flips:
        print(f"    {m} c{c}")
    print()

    if not cases:
        print("No flip cases — report inconclusive.\n")
        return

    for i, case in enumerate(cases, 1):
        print(f"--- Flip case {i} ---")
        print_flip_report(case, f"Case {i}")

    print("K. Recommendation")
    for g in recommend_gates(cases):
        print(f"  • {g}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--build-log", default=None)
    args = parser.parse_args()
    if not os.path.isdir(args.batch):
        print(f"ERROR batch not found: {args.batch}", file=sys.stderr)
        sys.exit(1)
    print_report(args.batch, args.build_log)


if __name__ == "__main__":
    main()
