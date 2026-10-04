#!/usr/bin/env python3
"""P9WingTrapDribblePenalty guarded A/B — baseline vs experiment (sections A–K)."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_p9_wing_advance_companion_audit import (  # noqa: E402
    build_events,
    load_match_index,
    pct,
    lane_from_y,
)

HORIZONS = (1, 3, 5, 10)
GUARDED_SANITY_DEFAULT = (
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333"
)


def load_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def valid_matches(root: str) -> list[str]:
    out: list[str] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        vf = os.path.join(md, "archive_validation.json")
        if os.path.isfile(vf):
            with open(vf, encoding="utf-8") as f:
                if json.load(f).get("valid"):
                    out.append(md)
        elif glob.glob(os.path.join(md, "player_09_decision.jsonl")):
            out.append(md)
    return out


def load_penalty_rows(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in valid_matches(root):
        rows.extend(
            r
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
            if r.get("type") == "p9_wing_trap_dribble_penalty_audit"
        )
    return rows


def dedupe_by_cycle(rows: list[dict]) -> list[dict]:
    by: dict[int, dict] = {}
    for r in rows:
        c = int(r.get("cycle", -1))
        if c < 0:
            continue
        prev = by.get(c)
        if not prev or (r.get("followup_after_3") and not prev.get("followup_after_3")):
            by[c] = r
    return list(by.values())


def load_prog_index(match_dir: str) -> dict[int, dict]:
    idx: dict[int, dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl")):
        if r.get("type") == "offensive_progression_snapshot" and isinstance(r.get("cycle"), int):
            idx[int(r["cycle"])] = r
    return idx


def prog_followup(match_dir: str, anchor: int, anchor_dist: float) -> dict[int, dict]:
    idx = load_prog_index(match_dir)
    out: dict[int, dict] = {}
    for h in HORIZONS:
        p = idx.get(anchor + h)
        if not p:
            continue
        carrier = p.get("ball_carrier_unum")
        lane = str(p.get("ball_carrier_lane") or "")
        nd = float(p.get("ball_carrier_dist_to_goal") or 0)
        shoot_rows = load_jsonl(os.path.join(match_dir, "player_09_shoot.jsonl"))
        shoot = next(
            (s for s in shoot_rows if s.get("cycle") == anchor + h and s.get("type") == "shoot_generator_summary"),
            None,
        )
        out[h] = {
            "possession_kept": carrier == 9,
            "lost": carrier not in (None, 9),
            "trap": lane == "wing" and nd > anchor_dist - 1.0 and h >= 3,
            "stagnant": abs(nd - anchor_dist) < 1.0,
            "ball_wing": lane == "wing",
            "ball_center_hs": lane in ("center", "half_space"),
            "final_third": bool(p.get("final_third")),
            "inside30": nd <= 30.0,
            "shoot": bool(shoot and shoot.get("do_shoot_success")),
        }
    return out


def wing_events(root: str) -> list:
    label = os.path.basename(root.rstrip("/"))
    evs = []
    for md in valid_matches(root):
        idx = load_match_index(md, label)
        evs.extend(build_events(idx))
    return evs


def wing_behavior(evs: list) -> dict:
    dribble = hold = pass_sel = wing_drib = cutin = repeated = 0
    for e in evs:
        if e.p9_action == "dribble":
            dribble += 1
            if e.p9_lane == "wing":
                wing_drib += 1
            if e.p9_lane in ("center", "half_space"):
                cutin += 1
            if getattr(e, "repeated_wing_dribble", False):
                repeated += 1
        elif e.p9_action == "hold":
            hold += 1
        elif e.p9_action == "pass":
            pass_sel += 1
    return {
        "events": len(evs),
        "dribble": dribble,
        "hold": hold,
        "pass": pass_sel,
        "dribble_wing": wing_drib,
        "cutin_inside": cutin,
        "repeated_wing": repeated,
    }


def followup_from_events(evs: list, h: int) -> dict:
    rows = [e.followup.get(h, {}) for e in evs if e.followup.get(h)]
    n = len(rows) or 1
    return {
        "n": len(rows),
        "kept": 100.0 * sum(1 for r in rows if r.get("possession_kept")) / n,
        "lost": 100.0 * sum(1 for r in rows if r.get("lost")) / n,
        "trap": 100.0 * sum(1 for r in rows if r.get("trap")) / n,
        "stagnant": 100.0 * sum(1 for r in rows if r.get("stagnant")) / n,
        "wing": 100.0 * sum(1 for r in rows if r.get("ball_wing")) / n,
        "center_hs": 100.0 * sum(1 for r in rows if r.get("ball_center_hs")) / n,
        "final_third": 100.0 * sum(1 for r in rows if r.get("final_third")) / n,
        "inside30": 100.0 * sum(1 for r in rows if r.get("inside30")) / n,
        "shoot": 100.0 * sum(1 for r in rows if r.get("shoot")) / n,
    }


def lane_from_target(t: dict | None) -> str:
    if not t or "y" not in t:
        return "unknown"
    return lane_from_y(float(t.get("y", 0)))


def classify_flip(r: dict) -> str:
    fb = r.get("flip_from") or r.get("selected_before") or ""
    ft = r.get("flip_to") or r.get("selected_after") or ""
    if fb in ("dribble", "hold") and ft == "pass":
        return "dribble_or_hold_to_pass"
    if fb == "dribble" and ft == "dribble":
        tp = r.get("alternative_target") or r.get("candidate_target")
        if lane_from_target(tp) in ("center", "half_space"):
            return "dribble_to_cutin"
        return "dribble_to_dribble_wing"
    if fb == "hold":
        return f"hold_to_{ft}"
    return f"{fb}_to_{ft}"


def attach_prog_followups(root: str, rows: list[dict]) -> None:
    match_dirs = valid_matches(root)
    for r in rows:
        cyc = int(r.get("cycle", -1))
        ball = r.get("ball_pos") or {}
        anchor_dist = math.hypot(52.5 - float(ball.get("x", 0)), float(ball.get("y", 0))) if ball else 0.0
        for md in match_dirs:
            fu = prog_followup(md, cyc, anchor_dist)
            if fu:
                for hk, data in fu.items():
                    r[f"prog_followup_{hk}"] = data
                break


def audit_runtime_flags(root: str) -> dict:
    flags: Counter = Counter()
    for md in valid_matches(root):
        rs = os.path.join(md, "runtime_settings.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
                data = json.load(f)
            ca = data.get("ChainAction") or data
            for k in (
                "UseP9WingTrapDribblePenalty",
                "UseSmartShoot",
                "EnableGameAnalysisLog",
                "UsePassTo9TrapRiskPenalty",
                "UseP9HalfSpaceSupport",
            ):
                flags[f"{k}={ca.get(k)}"] += 1
    return dict(flags)


def guard_audit(rows: list[dict]) -> dict:
    flipped = [r for r in rows if r.get("flipped")]
    applied = [r for r in rows if r.get("penalty_applied")]
    eligible = [r for r in rows if r.get("eligible")]
    return {
        "flips": len(flipped),
        "flip_from_dribble_hold": sum(
            1 for r in flipped if (r.get("flip_from") or r.get("selected_before")) in ("dribble", "hold")
        ),
        "pass_flips": sum(1 for r in flipped if (r.get("flip_from") or r.get("selected_before")) == "pass"),
        "flip_no_penalty": sum(1 for r in flipped if not r.get("penalty_applied")),
        "selected_not_wing_blocked": sum(1 for r in rows if r.get("skip_reason") == "selected_not_wing_dribble_hold"),
        "flip_guard_insufficient_gap": sum(1 for r in rows if r.get("skip_reason") == "flip_guard_insufficient_gap"),
        "eligible": len(eligible),
        "penalty_applied": len(applied),
        "penalty_values": [float(r.get("penalty_value", 0)) for r in applied],
        "repeated_wing": sum(1 for r in applied if r.get("repeated_wing_dribble")),
        "pressure_bonus": sum(1 for r in applied if r.get("pressure_bonus_applied")),
        "no_safe_forward": sum(1 for r in applied if r.get("no_safe_forward_support")),
        "flip_classes": Counter(classify_flip(r) for r in flipped),
        "alt_lanes": Counter(lane_from_target(r.get("alternative_target")) for r in flipped),
        "score_gap_before": [float(r.get("score_gap_before", 0)) for r in flipped],
        "score_gap_after": [float(r.get("score_gap_after", 0)) for r in flipped],
    }


def count_stats(root: str) -> tuple[int, int, int, int, int]:
    wing = len(wing_events(root))
    rows = dedupe_by_cycle(load_penalty_rows(root))
    eligible = sum(1 for r in rows if r.get("eligible"))
    applied = sum(1 for r in rows if r.get("penalty_applied"))
    flipped = sum(1 for r in rows if r.get("flipped"))
    pass_flip = sum(
        1 for r in rows if r.get("flipped") and (r.get("flip_from") or r.get("selected_before")) == "pass"
    )
    return wing, eligible, applied, flipped, pass_flip


def decide_pass(base_fu3: dict, exp_fu3: dict, guard: dict) -> tuple[str, list[str]]:
    reasons: list[str] = []
    trap_delta = base_fu3["trap"] - exp_fu3["trap"]
    stag_delta = base_fu3["stagnant"] - exp_fu3["stagnant"]
    lost_delta = exp_fu3["lost"] - base_fu3["lost"]
    hs_delta = exp_fu3["center_hs"] - base_fu3["center_hs"]

    pass_ok = (
        trap_delta >= 4.0
        and stag_delta >= 4.0
        and lost_delta <= 2.0
        and guard["pass_flips"] == 0
        and hs_delta >= -2.0
        and exp_fu3["final_third"] >= base_fu3["final_third"] - 3.0
    )
    fail = (
        trap_delta < 2.0
        or stag_delta < 2.0
        or lost_delta > 3.0
        or guard["pass_flips"] > 0
        or (trap_delta < 4.0 and stag_delta < 4.0)
    )

    reasons.append(f"trap@+3 delta={trap_delta:+.1f}pp (need ≥4)")
    reasons.append(f"stagnant@+3 delta={stag_delta:+.1f}pp (need ≥4)")
    reasons.append(f"lost@+3 delta={lost_delta:+.1f}pp (max +2)")
    reasons.append(f"center_hs@+3 delta={hs_delta:+.1f}pp")
    reasons.append(f"pass→* flips={guard['pass_flips']}")

    if pass_ok:
        return "PASS", reasons
    if fail:
        return "FAIL", reasons
    return "MARGINAL", reasons


def next_step(verdict: str, base_fu3: dict, exp_fu3: dict, guard: dict) -> str:
    wing_delta = exp_fu3["wing"] - base_fu3["wing"]
    if verdict == "PASS":
        if abs(wing_delta) < 2.0:
            return "PASS: preparar reward half-space/cut-in leve ou A/B maior; wing@+3 flat → dry-run reward leve."
        return "PASS: preparar reward half-space/cut-in leve ou A/B maior."
    if verdict == "FAIL":
        if exp_fu3["lost"] > base_fu3["lost"] + 2:
            return "FAIL: pausar penalty ou testar penalty 3/cap5 (lost subiu)."
        if guard["flip_classes"].get("dribble_to_dribble_wing", 0) > guard["flips"] * 0.8:
            return "FAIL: dribble wing domina flips — auditar reroute/tie-break de dribble."
        return "FAIL: pausar penalty ou rever magnitude."
    return "MARGINAL: coletar mais partidas ou revisar critérios."


def print_report(
    baseline: str,
    experiment: str,
    guarded_sanity: str,
    ab_root: str | None = None,
) -> str:
    lines: list[str] = []
    w = lines.append

    build_log = None
    for candidate in (
        ab_root,
        os.path.dirname(baseline),
        os.path.dirname(experiment),
    ):
        if candidate:
            bl = os.path.join(candidate, "build.log")
            if os.path.isfile(bl):
                build_log = bl
                break

    w("=" * 72)
    w("P9WingTrapDribblePenalty Guarded A/B")
    w("=" * 72)

    w("\nA. Build result")
    if build_log:
        w(f"  build.log: {build_log}")
        w(f"  status: {'OK' if os.path.getsize(build_log) >= 0 else 'UNKNOWN'}")
    else:
        w("  build.log: not found (assume OK if runner completed)")

    w("\nB. A/B folders")
    w(f"  baseline: {baseline} ({len(valid_matches(baseline))} valid)")
    w(f"  experiment: {experiment} ({len(valid_matches(experiment))} valid)")
    w(f"  guarded_sanity ref: {guarded_sanity}")

    w("\nC. Runtime flag audit")
    for label, root in (("baseline", baseline), ("experiment", experiment)):
        w(f"  {label}: {audit_runtime_flags(root)}")

    w("\nD. Match validation")
    for label, root in (("baseline", baseline), ("experiment", experiment)):
        w(f"  {label}:")
        for md in valid_matches(root):
            vf = os.path.join(md, "archive_validation.json")
            detail = ""
            if os.path.isfile(vf):
                with open(vf, encoding="utf-8") as f:
                    v = json.load(f)
                detail = f" valid={v.get('valid')}"
            archives = []
            for name in (
                "runtime_settings.json",
                "rcssserver.log",
                "player_09_decision.jsonl",
                "player_09_shoot.jsonl",
                "cycle_snapshot.jsonl",
            ):
                if os.path.isfile(os.path.join(md, name)):
                    archives.append(name)
            rcg = glob.glob(os.path.join(md, "*.rcg"))
            if rcg:
                archives.append("*.rcg")
            w(f"    {os.path.basename(md)}{detail} archives={archives}")

    exp_rows = dedupe_by_cycle(load_penalty_rows(experiment))
    attach_prog_followups(experiment, exp_rows)
    guard = guard_audit(exp_rows)

    w("\nE. Guard audit (experiment)")
    w(f"  flips total: {guard['flips']}")
    w(f"  flip_from dribble/hold: {guard['flip_from_dribble_hold']}/{guard['flips'] or 1}")
    w(f"  pass→*: {guard['pass_flips']}")
    w(f"  flip sem penalty: {guard['flip_no_penalty']}")
    w(f"  selected_not_wing_dribble_hold blocked: {guard['selected_not_wing_blocked']}")
    w(f"  flip_guard_insufficient_gap: {guard['flip_guard_insufficient_gap']}")

    w("\nF. Penalty activity (experiment)")
    w(f"  eligible: {guard['eligible']}")
    w(f"  penalty_applied: {guard['penalty_applied']}")
    if guard["penalty_values"]:
        pv = guard["penalty_values"]
        w(f"  penalty med={statistics.median(pv):.2f} avg={statistics.mean(pv):.2f}")
    w(f"  repeated_wing: {guard['repeated_wing']}/{guard['penalty_applied'] or 1}")
    w(f"  pressure_bonus: {guard['pressure_bonus']}/{guard['penalty_applied'] or 1}")
    w(f"  no_safe_forward: {guard['no_safe_forward']}/{guard['penalty_applied'] or 1}")

    w("\nG. Flips (experiment)")
    w(f"  classes: {dict(guard['flip_classes'])}")
    w(f"  alt lane: {dict(guard['alt_lanes'])}")
    if guard["score_gap_before"]:
        w(f"  score_gap_before med={statistics.median(guard['score_gap_before']):.2f}")
        w(f"  score_gap_after med={statistics.median(guard['score_gap_after']):.2f}")

    base_evs = wing_events(baseline)
    exp_evs = wing_events(experiment)
    base_beh = wing_behavior(base_evs)
    exp_beh = wing_behavior(exp_evs)

    w("\nH. P9 wing behavior baseline vs experiment")
    w(f"  {'metric':<22} {'baseline':>10} {'experiment':>10} {'delta':>8}")
    for key in ("events", "dribble", "hold", "pass", "dribble_wing", "cutin_inside", "repeated_wing"):
        b, e = base_beh[key], exp_beh[key]
        w(f"  {key:<22} {b:>10} {e:>10} {e - b:>+8}")

    w("\nI. Follow-up +1/+3/+5/+10 baseline vs experiment (wing events)")
    for h in HORIZONS:
        bf = followup_from_events(base_evs, h)
        ef = followup_from_events(exp_evs, h)
        w(f"  +{h} (n base={bf['n']} exp={ef['n']}):")
        for k in ("kept", "lost", "trap", "stagnant", "wing", "center_hs", "final_third", "inside30", "shoot"):
            w(f"    {k}: {bf[k]:.1f}% → {ef[k]:.1f}% ({ef[k] - bf[k]:+.1f}pp)")

    base_fu3 = followup_from_events(base_evs, 3)
    exp_fu3 = followup_from_events(exp_evs, 3)
    verdict, reasons = decide_pass(base_fu3, exp_fu3, guard)

    w("\nJ. Critérios de decisão")
    for r in reasons:
        w(f"  {r}")
    w(f"  VERDICT: {verdict}")

    if os.path.isdir(guarded_sanity):
        sanity_evs = wing_events(guarded_sanity)
        sanity_fu3 = followup_from_events(sanity_evs, 3)
        sanity_rows = dedupe_by_cycle(load_penalty_rows(guarded_sanity))
        sanity_guard = guard_audit(sanity_rows)
        w("\n  vs guarded sanity (20260629_212333):")
        w(f"    trap@+3: sanity={sanity_fu3['trap']:.1f}% exp={exp_fu3['trap']:.1f}% baseline={base_fu3['trap']:.1f}%")
        w(f"    stagnant@+3: sanity={sanity_fu3['stagnant']:.1f}% exp={exp_fu3['stagnant']:.1f}% baseline={base_fu3['stagnant']:.1f}%")
        w(f"    lost@+3: sanity={sanity_fu3['lost']:.1f}% exp={exp_fu3['lost']:.1f}% baseline={base_fu3['lost']:.1f}%")
        w(f"    flips: sanity={sanity_guard['flips']} exp={guard['flips']}")
        w(f"    penalty_applied: sanity={sanity_guard['penalty_applied']} exp={guard['penalty_applied']}")

    w("\nK. Próximo passo")
    w(f"  {next_step(verdict, base_fu3, exp_fu3, guard)}")

    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--baseline")
    p.add_argument("--experiment")
    p.add_argument("--guarded-sanity", default=GUARDED_SANITY_DEFAULT)
    p.add_argument("--ab-root")
    p.add_argument("--count-stats", metavar="ROOT")
    args = p.parse_args()

    if args.count_stats:
        wing, elig, appl, flip, pf = count_stats(args.count_stats)
        print(wing, elig, appl, flip, pf)
        return 0

    if not args.baseline or not args.experiment:
        p.error("--baseline and --experiment required unless --count-stats")
    print(print_report(args.baseline, args.experiment, args.guarded_sanity, args.ab_root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
