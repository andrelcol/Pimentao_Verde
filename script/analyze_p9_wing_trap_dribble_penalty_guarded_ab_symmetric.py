#!/usr/bin/env python3
"""P9WingTrapDribblePenalty guarded symmetric A/B — sections A–L."""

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
    lane_from_y,
)

HORIZONS = (1, 3, 5, 10)
PRIOR_AB_DEFAULT = (
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237"
)
GUARDED_SANITY_DEFAULT = (
    "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333"
)
_ANALYSIS_MAX_SLOT: int | None = None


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


def _slot_index(match_dir: str) -> int:
    base = os.path.basename(match_dir)
    parts = base.split("_")
    if len(parts) >= 2 and parts[0] == "match" and parts[1].isdigit():
        return int(parts[1])
    return -1


def valid_matches(root: str, max_slot: int | None = None, dedupe_slot: bool = True) -> list[str]:
    by_slot: dict[int, str] = {}
    loose: list[str] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        vf = os.path.join(md, "archive_validation.json")
        ok = False
        if os.path.isfile(vf):
            with open(vf, encoding="utf-8") as f:
                ok = bool(json.load(f).get("valid"))
        elif glob.glob(os.path.join(md, "player_09_decision.jsonl")):
            ok = True
        if not ok:
            continue
        slot = _slot_index(md)
        if slot > 0 and dedupe_slot:
            prev = by_slot.get(slot)
            if not prev or os.path.basename(md) < os.path.basename(prev):
                by_slot[slot] = md
        else:
            loose.append(md)
    out = [by_slot[k] for k in sorted(by_slot)]
    out.extend(loose)
    if max_slot is not None:
        out = [md for md in out if 0 < _slot_index(md) <= max_slot]
    elif _ANALYSIS_MAX_SLOT is not None:
        out = [md for md in out if 0 < _slot_index(md) <= _ANALYSIS_MAX_SLOT]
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
    if fb in ("dribble", "hold") and ft == "hold":
        return "dribble_or_hold_to_hold"
    if fb == "dribble" and ft == "dribble":
        tp = r.get("alternative_target") or r.get("candidate_target")
        if lane_from_target(tp) in ("center", "half_space"):
            return "dribble_to_cutin"
        return "dribble_to_dribble_wing"
    if fb == "hold":
        return f"hold_to_{ft}"
    return f"{fb}_to_{ft}"


def audit_runtime_flags(root: str) -> dict:
    flags: Counter = Counter()
    for md in valid_matches(root):
        for rs_path in (
            os.path.join(md, "runtime_settings", "pimentao_verde.json"),
            os.path.join(md, "runtime_settings.json"),
        ):
            if not os.path.isfile(rs_path):
                continue
            with open(rs_path, encoding="utf-8") as f:
                data = json.load(f)
            ca = data.get("ChainAction") or data
            ga = data.get("GameAnalysis") or {}
            for k, v in (
                ("UseP9WingTrapDribblePenalty", ca.get("UseP9WingTrapDribblePenalty")),
                ("UseSmartShoot", ca.get("UseSmartShoot")),
                ("EnableGameAnalysisLog", ga.get("EnableGameAnalysisLog", data.get("EnableGameAnalysisLog"))),
                ("UsePassTo9TrapRiskPenalty", ca.get("UsePassTo9TrapRiskPenalty")),
                ("UseP9HalfSpaceSupport", ca.get("UseP9HalfSpaceSupport")),
            ):
                flags[f"{k}={v}"] += 1
            break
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


def decide_verdict(base_fu3: dict, exp_fu3: dict, guard: dict) -> tuple[str, list[str]]:
    reasons: list[str] = []
    trap_delta = base_fu3["trap"] - exp_fu3["trap"]
    stag_delta = base_fu3["stagnant"] - exp_fu3["stagnant"]
    lost_delta = exp_fu3["lost"] - base_fu3["lost"]
    hs_delta = exp_fu3["center_hs"] - base_fu3["center_hs"]
    kept_delta = exp_fu3["kept"] - base_fu3["kept"]
    wing_delta = exp_fu3["wing"] - base_fu3["wing"]
    ft_delta = exp_fu3["final_third"] - base_fu3["final_third"]

    pass_ok = (
        trap_delta >= 4.0
        and stag_delta >= 4.0
        and lost_delta <= 2.0
        and guard["pass_flips"] == 0
        and hs_delta >= -2.0
        and kept_delta >= -5.0
        and ft_delta >= -3.0
    )
    marginal = (
        2.0 <= trap_delta < 4.0
        and stag_delta >= 4.0
        and 2.0 < lost_delta <= 4.0
        and abs(wing_delta) < 3.0
        and guard["pass_flips"] == 0
    ) or (
        trap_delta >= 4.0
        and stag_delta >= 4.0
        and 2.0 < lost_delta <= 4.0
        and guard["pass_flips"] == 0
    )
    fail = (
        trap_delta < 2.0
        or stag_delta < 2.0
        or lost_delta > 4.0
        or guard["pass_flips"] > 0
        or (trap_delta < 4.0 and stag_delta < 4.0 and lost_delta > 2.0)
        or (kept_delta < -8.0 and trap_delta < 2.0)
    )

    reasons.append(f"trap@+3 delta={trap_delta:+.1f}pp (PASS≥4, MARGINAL 2–4)")
    reasons.append(f"stagnant@+3 delta={stag_delta:+.1f}pp (PASS≥4)")
    reasons.append(f"lost@+3 delta={lost_delta:+.1f}pp (PASS≤+2, MARGINAL +2–+4)")
    reasons.append(f"kept@+3 delta={kept_delta:+.1f}pp")
    reasons.append(f"wing@+3 delta={wing_delta:+.1f}pp")
    reasons.append(f"center_hs@+3 delta={hs_delta:+.1f}pp")
    reasons.append(f"pass→* flips={guard['pass_flips']}")

    if pass_ok:
        return "PASS", reasons
    if fail:
        return "FAIL", reasons
    if marginal or (trap_delta >= 2.0 and stag_delta >= 4.0):
        return "MARGINAL", reasons
    return "MARGINAL", reasons


def diagnose(base_fu3: dict, exp_fu3: dict, guard: dict) -> list[str]:
    trap_delta = base_fu3["trap"] - exp_fu3["trap"]
    stag_delta = base_fu3["stagnant"] - exp_fu3["stagnant"]
    lost_delta = exp_fu3["lost"] - base_fu3["lost"]
    wing_delta = exp_fu3["wing"] - base_fu3["wing"]
    wing_flip = guard["flip_classes"].get("dribble_to_dribble_wing", 0)
    flip_total = guard["flips"] or 1
    wing_flip_pct = 100.0 * wing_flip / flip_total

    lines = []
    lines.append(f"stagnant confirma? {'sim' if stag_delta >= 4.0 else 'não/inconclusivo'} ({stag_delta:+.1f}pp)")
    lines.append(f"trap passa limiar? {'sim' if trap_delta >= 4.0 else 'quase' if trap_delta >= 2.0 else 'não'} ({trap_delta:+.1f}pp)")
    lines.append(f"lost estabiliza? {'sim' if lost_delta <= 2.0 else 'marginal' if lost_delta <= 4.0 else 'não'} ({lost_delta:+.1f}pp)")
    lines.append(f"só reroute wing→wing? {'sim' if wing_flip_pct >= 80 else 'parcial'} ({wing_flip}/{flip_total} = {wing_flip_pct:.0f}%)")
    lines.append(f"wing@+3 flat? {'sim' if abs(wing_delta) < 3.0 else 'não'} ({wing_delta:+.1f}pp)")
    lines.append(f"precisa reward half-space? {'ainda não' if trap_delta >= 2.0 and wing_flip_pct >= 70 else 'avaliar'}")
    lines.append(f"precisa penalty 3/cap5? {'sim' if lost_delta > 4.0 else 'não ainda' if lost_delta <= 2.0 else 'talvez'}")
    lines.append(f"pausar? {'sim' if trap_delta < 2.0 and stag_delta < 2.0 else 'não'}")
    return lines


def next_step(verdict: str, base_fu3: dict, exp_fu3: dict, guard: dict) -> str:
    lost_delta = exp_fu3["lost"] - base_fu3["lost"]
    wing_delta = exp_fu3["wing"] - base_fu3["wing"]
    wing_flip_pct = 100.0 * guard["flip_classes"].get("dribble_to_dribble_wing", 0) / (guard["flips"] or 1)

    if verdict == "PASS":
        if abs(wing_delta) < 3.0:
            return "PASS: dry-run reward half-space/cut-in leve ou A/B maior (wing@+3 flat)."
        return "PASS: preparar dry-run reward half-space/cut-in leve ou A/B maior."
    if verdict == "MARGINAL":
        if lost_delta <= 2.0:
            return "MARGINAL + lost estável: testar reward half-space leve, sem aumentar penalty."
        if lost_delta <= 4.0:
            return "MARGINAL + lost alto: testar penalty 3.0/cap 5.0 antes de half-space."
        return "MARGINAL: coletar mais dados ou auditar reroute dribble."
    if wing_flip_pct >= 80:
        return "FAIL: pausar penalty; auditar reroute/tie-break — faltam alternativas reais além de wing."
    return "FAIL: pausar penalty e documentar que alternativas reais são insuficientes."


def match_archives(md: str) -> list[str]:
    archives = []
    for name in (
        "runtime_settings/pimentao_verde.json",
        "logs/rcssserver.log",
        "player_09_decision.jsonl",
        "player_09_shoot.jsonl",
        "cycle_snapshot.jsonl",
    ):
        if os.path.isfile(os.path.join(md, name)):
            archives.append(name)
    if glob.glob(os.path.join(md, "raw_match", "*.rcg")) or glob.glob(os.path.join(md, "logs", "*.rcg")):
        archives.append("*.rcg/.rcl")
    return archives


def print_report(
    baseline: str,
    experiment: str,
    prior_ab: str,
    guarded_sanity: str,
    ab_root: str | None = None,
) -> str:
    lines: list[str] = []
    w = lines.append

    build_log = None
    for candidate in (ab_root, os.path.dirname(baseline)):
        if candidate:
            bl = os.path.join(candidate, "build.log")
            if os.path.isfile(bl):
                build_log = bl
                break

    w("=" * 72)
    w("P9WingTrapDribblePenalty Guarded Symmetric A/B")
    w("=" * 72)

    w("\nA. Build result")
    w(f"  build.log: {build_log or 'not found'}")
    w(f"  status: {'OK' if build_log and os.path.isfile(build_log) else 'UNKNOWN'}")

    w("\nB. A/B folders")
    n_base = len(valid_matches(baseline))
    n_exp = len(valid_matches(experiment))
    wing_b = len(wing_events(baseline))
    wing_e = len(wing_events(experiment))
    w(f"  baseline: {baseline} ({n_base} valid, {wing_b} wing events)")
    w(f"  experiment: {experiment} ({n_exp} valid, {wing_e} wing events)")
    w(f"  prior_ab: {prior_ab}")
    w(f"  guarded_sanity: {guarded_sanity}")

    w("\nC. Runtime flag audit")
    for label, root in (("baseline", baseline), ("experiment", experiment)):
        w(f"  {label}: {audit_runtime_flags(root)}")

    w("\nD. Match validation")
    for label, root in (("baseline", baseline), ("experiment", experiment)):
        w(f"  {label} ({len(valid_matches(root))} valid):")
        for md in valid_matches(root):
            w(f"    {os.path.basename(md)} archives={match_archives(md)}")

    exp_rows = dedupe_by_cycle(load_penalty_rows(experiment))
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
    w(f"  dribble→dribble wing: {guard['flip_classes'].get('dribble_to_dribble_wing', 0)}")
    w(f"  dribble→pass: {guard['flip_classes'].get('dribble_or_hold_to_pass', 0)}")
    w(f"  dribble→hold: {guard['flip_classes'].get('dribble_or_hold_to_hold', 0)}")
    w(f"  dribble→cut-in/inside: {guard['flip_classes'].get('dribble_to_cutin', 0)}")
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
    verdict, reasons = decide_verdict(base_fu3, exp_fu3, guard)

    w("\nJ. Critérios principais")
    for r in reasons:
        w(f"  {r}")
    w(f"  VERDICT: {verdict}")

    w("\n  Comparação histórica:")
    for label, root in (
        ("prior_ab baseline", os.path.join(prior_ab, "baseline") if prior_ab else ""),
        ("prior_ab experiment", os.path.join(prior_ab, "experiment") if prior_ab else ""),
        ("guarded_sanity", guarded_sanity),
    ):
        if root and os.path.isdir(root):
            evs = wing_events(root)
            fu3 = followup_from_events(evs, 3)
            g = guard_audit(dedupe_by_cycle(load_penalty_rows(root))) if "baseline" not in label else {}
            w(f"    {label}: wing_events={len(evs)} trap@+3={fu3['trap']:.1f}% stagnant@+3={fu3['stagnant']:.1f}% "
              f"lost@+3={fu3['lost']:.1f}% flips={g.get('flips', '—')}")

    w("\nK. Diagnóstico")
    for line in diagnose(base_fu3, exp_fu3, guard):
        w(f"  {line}")

    w("\nL. Próximo passo")
    w(f"  {next_step(verdict, base_fu3, exp_fu3, guard)}")

    return "\n".join(lines)


def main() -> int:
    global _ANALYSIS_MAX_SLOT  # noqa: PLW0603
    p = argparse.ArgumentParser()
    p.add_argument("--baseline")
    p.add_argument("--experiment")
    p.add_argument("--prior-ab", default=PRIOR_AB_DEFAULT)
    p.add_argument("--guarded-sanity", default=GUARDED_SANITY_DEFAULT)
    p.add_argument("--ab-root")
    p.add_argument("--count-stats", metavar="ROOT")
    p.add_argument("--max-slot", type=int, default=None, help="limit to slot indices 1..N (deduped)")
    args = p.parse_args()
    _ANALYSIS_MAX_SLOT = args.max_slot

    if args.count_stats:
        wing, elig, appl, flip, pf = count_stats(args.count_stats)
        print(wing, elig, appl, flip, pf)
        return 0

    if not args.baseline or not args.experiment:
        p.error("--baseline and --experiment required unless --count-stats")
    print(print_report(args.baseline, args.experiment, args.prior_ab, args.guarded_sanity, args.ab_root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
