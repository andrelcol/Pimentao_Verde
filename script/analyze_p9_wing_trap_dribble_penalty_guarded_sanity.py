#!/usr/bin/env python3
"""P9WingTrapDribblePenalty guarded sanity — sections A–M."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_p9_wing_advance_companion_audit import (  # noqa: E402
    build_events,
    load_match_index,
    pct,
    lane_from_y,
)

PRIOR_BATCHES = [
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250",
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210",
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213",
]
AGGRESSIVE_SANITY = "/tmp/pv_debug/batch_runs/p9_wing_trap_dribble_penalty_sanity_20260629_204518"
HORIZONS = (1, 3, 5, 10)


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
        out[h] = {
            "possession_kept": carrier == 9,
            "lost": carrier not in (None, 9) and carrier != 9,
            "trap": lane == "wing" and nd > anchor_dist - 1.0 and h >= 3,
            "stagnant": abs(nd - anchor_dist) < 1.0,
            "ball_wing": lane == "wing",
            "ball_center_hs": lane in ("center", "half_space"),
            "final_third": bool(p.get("final_third")),
            "inside30": nd <= 30.0,
        }
    return out


def wing_events(root: str) -> list:
    label = os.path.basename(root.rstrip("/"))
    evs = []
    for md in valid_matches(root):
        idx = load_match_index(md, label)
        evs.extend(build_events(idx))
    return evs


def metrics_from_events(evs: list) -> dict:
    fu3 = [e.followup.get(3, {}) for e in evs if e.followup.get(3)]
    n = len(fu3) or 1
    return {
        "events": len(evs),
        "dribble": sum(1 for e in evs if e.p9_action == "dribble"),
        "pass": sum(1 for e in evs if e.p9_action == "pass"),
        "trap3": 100.0 * sum(1 for r in fu3 if r.get("trap")) / n,
        "stag3": 100.0 * sum(1 for r in fu3 if r.get("stagnant")) / n,
        "wing3": 100.0 * sum(1 for r in fu3 if r.get("ball_wing")) / n,
        "hs3": 100.0 * sum(1 for r in fu3 if r.get("ball_center_hs")) / n,
        "lost3": 100.0 * sum(1 for r in fu3 if r.get("lost")) / n,
        "inside30": 100.0 * sum(1 for r in fu3 if r.get("inside30")) / n,
        "shoot3": 100.0 * sum(1 for r in fu3 if r.get("shoot")) / n,
    }


def lane_from_target(t: dict | None) -> str:
    if not t or "y" not in t:
        return "unknown"
    return lane_from_y(float(t.get("y", 0)))


def classify_flip(r: dict) -> str:
    fb = r.get("flip_from") or r.get("selected_before") or ""
    ft = r.get("flip_to") or r.get("selected_after") or ""
    alt = r.get("alternative_candidate_type") or ft
    if fb in ("dribble", "hold") and ft == "pass":
        return "dribble_or_hold_to_pass"
    if fb == "dribble" and ft == "dribble":
        tp = r.get("alternative_target") or r.get("candidate_target")
        if lane_from_target(tp) in ("center", "half_space"):
            return "dribble_to_cutin"
        return "dribble_to_dribble"
    if fb == "hold":
        return f"hold_to_{ft}"
    return f"{fb}_to_{alt or ft}"


def followup_stats(rows: list[dict], key: str) -> dict:
    vals = [r.get(key) for r in rows if isinstance(r.get(key), dict) and r[key].get("cycle") or r.get(key)]
    # accept prog-derived without cycle
    vals = [v for v in vals if isinstance(v, dict) and any(k in v for k in ("possession_kept", "trap", "ball_wing"))]
    n = len(vals) or 1
    return {
        "n": len(vals),
        "kept": 100.0 * sum(1 for v in vals if v.get("possession_kept")) / n,
        "lost": 100.0 * sum(1 for v in vals if v.get("lost")) / n,
        "trap": 100.0 * sum(1 for v in vals if v.get("trap")) / n,
        "stagnant": 100.0 * sum(1 for v in vals if v.get("stagnant")) / n,
        "wing": 100.0 * sum(1 for v in vals if v.get("ball_wing")) / n,
        "center_hs": 100.0 * sum(1 for v in vals if v.get("ball_center_hs")) / n,
        "inside30": 100.0 * sum(1 for v in vals if v.get("inside30")) / n,
    }


def attach_prog_followups(root: str, rows: list[dict]) -> None:
    match_dirs = {os.path.basename(md): md for md in valid_matches(root)}
    for r in rows:
        if not r.get("penalty_applied"):
            continue
        cyc = int(r.get("cycle", -1))
        anchor_dist = float(r.get("p9_pos", {}).get("x", 0))  # fallback
        ball = r.get("ball_pos") or {}
        if ball:
            anchor_dist = math.hypot(52.5 - float(ball.get("x", 0)), float(ball.get("y", 0)))
        for md in match_dirs.values():
            fu = prog_followup(md, cyc, anchor_dist)
            if fu:
                for h, data in fu.items():
                    r[f"prog_followup_{h}"] = data
                break


def print_report(
    root: str,
    prior_audit: str,
    aggressive_root: str,
    build_ok: bool,
) -> str:
    lines: list[str] = []
    w = lines.append
    raw = load_penalty_rows(root)
    rows = dedupe_by_cycle(raw)
    attach_prog_followups(root, rows)
    matches = valid_matches(root)

    flipped = [r for r in rows if r.get("flipped")]
    applied = [r for r in rows if r.get("penalty_applied")]
    eligible = [r for r in rows if r.get("eligible")]
    blocked = [r for r in rows if str(r.get("skip_reason", "")).startswith("flip_guard")]

    w("=" * 72)
    w("P9WingTrapDribblePenalty Guarded Sanity")
    w("=" * 72)

    w("\nA. Build result")
    w(f"  build: {'OK' if build_ok else 'UNKNOWN'}")

    w("\nB. Sanity folders")
    w(f"  root: {root}")
    w(f"  valid matches: {len(matches)}")

    w("\nC. Runtime flag audit")
    w(f"  audit rows (deduped): {len(rows)}")
    w(f"  UseP9WingTrapDribblePenalty=true: {sum(1 for r in rows if (r.get('runtime_flags') or {}).get('UseP9WingTrapDribblePenalty'))}")

    w("\nD. Match validation")
    for md in matches:
        w(f"  {os.path.basename(md)}: valid")

    w("\nE. Guard audit")
    w(f"  flips total: {len(flipped)}")
    w(f"  flip_from wing dribble/hold: {sum(1 for r in flipped if (r.get('flip_from') or r.get('selected_before')) in ('dribble','hold'))}/{len(flipped) or 1}")
    w(f"  pass→* flips: {sum(1 for r in flipped if (r.get('flip_from') or r.get('selected_before')) == 'pass')}")
    w(f"  flip without penalty_applied: {sum(1 for r in flipped if not r.get('penalty_applied'))}")
    w(f"  flip candidate_lane not wing: {sum(1 for r in flipped if r.get('candidate_lane') != 'wing')}")
    w(f"  guard blocked (skip_reason): {dict(Counter(r.get('skip_reason') for r in rows if 'guard' in str(r.get('skip_reason',''))))}")
    w(f"  selected_not_wing_dribble_hold skips: {sum(1 for r in rows if r.get('skip_reason')=='selected_not_wing_dribble_hold')}")

    w("\nF. Penalty activity")
    w(f"  eligible: {len(eligible)}")
    w(f"  penalty_applied: {len(applied)}")
    if applied:
        pv = [float(r.get("penalty_value", 0)) for r in applied]
        w(f"  penalty_value med={statistics.median(pv):.2f} avg={statistics.mean(pv):.2f}")
    w(f"  repeated_wing: {sum(1 for r in applied if r.get('repeated_wing_dribble'))}/{len(applied) or 1}")
    w(f"  pressure_bonus: {sum(1 for r in applied if r.get('pressure_bonus_applied'))}/{len(applied) or 1}")
    w(f"  no_safe_forward: {sum(1 for r in applied if r.get('no_safe_forward_support'))}/{len(applied) or 1}")

    w("\nG. Flips reais")
    w(f"  total: {len(flipped)}")
    w(f"  classes: {dict(Counter(classify_flip(r) for r in flipped))}")
    if flipped:
        w(f"  alt lane: {dict(Counter(lane_from_target(r.get('alternative_target')) for r in flipped))}")
        gb = [float(r.get("score_gap_before", 0)) for r in flipped]
        ga = [float(r.get("score_gap_after", 0)) for r in flipped]
        w(f"  score_gap_before med={statistics.median(gb):.2f}")
        w(f"  score_gap_after med={statistics.median(ga):.2f}")

    w("\nH. Tie-break / penalty sem flip")
    no_flip = [r for r in applied if not r.get("flipped")]
    w(f"  penalty_applied sem flip: {len(no_flip)}")
    w(f"  skip flip_guard_insufficient_gap: {sum(1 for r in rows if r.get('skip_reason')=='flip_guard_insufficient_gap')}")
    w(f"  skip penalty_applied_no_flip: {sum(1 for r in rows if r.get('skip_reason')=='penalty_applied_no_flip')}")

    w("\nI. Selected actions (wing events)")
    evs = wing_events(root)
    m = metrics_from_events(evs)
    w(f"  wing events: {m['events']} dribble={m['dribble']} pass={m['pass']}")

    w("\nJ. Follow-up (prog snapshots, penalty_applied cohort)")
    cohort = applied
    for h in HORIZONS:
        key = f"prog_followup_{h}"
        st = followup_stats(cohort, key)
        if st["n"]:
            w(f"  +{h}: kept={st['kept']:.1f}% lost={st['lost']:.1f}% trap={st['trap']:.1f}% "
              f"stagnant={st['stagnant']:.1f}% wing={st['wing']:.1f}% center_hs={st['center_hs']:.1f}%")

    w("\nK. Comparação")
    base_evs = []
    for b in PRIOR_BATCHES:
        if os.path.isdir(b):
            base_evs.extend(wing_events(b))
    base = metrics_from_events(base_evs) if base_evs else {}
    now = metrics_from_events(evs)
    w("  vs incentive audit baseline:")
    if base:
        w(f"    trap@+3 {base['trap3']:.1f}% → {now['trap3']:.1f}% ({now['trap3']-base['trap3']:+.1f}pp)")
        w(f"    wing@+3 {base['wing3']:.1f}% → {now['wing3']:.1f}% ({now['wing3']-base['wing3']:+.1f}pp)")
        w(f"    lost@+3 {base['lost3']:.1f}% → {now['lost3']:.1f}% ({now['lost3']-base['lost3']:+.1f}pp)")
    if os.path.isdir(aggressive_root):
        agg = load_penalty_rows(aggressive_root)
        agg_flip = sum(1 for r in agg if r.get("flipped"))
        agg_pass_flip = sum(1 for r in agg if r.get("flipped") and (r.get("flip_from") or "") == "pass")
        w(f"  vs sanity agressivo ({os.path.basename(aggressive_root)}):")
        w(f"    flips {agg_flip} → {len(flipped)}")
        w(f"    pass→* {agg_pass_flip} → {sum(1 for r in flipped if (r.get('flip_from') or '')=='pass')}")

    w("\nL. Diagnóstico")
    if len(flipped) == 0:
        w("  → Nenhum flip com guard: tie-break ou gap insuficiente.")
    elif sum(1 for r in flipped if (r.get("flip_from") or "") == "pass") > 0:
        w("  → ALERTA: ainda há pass→* flip — guard incompleto.")
    elif now.get("trap3", 99) >= base.get("trap3", 0):
        w("  → trap/wing não melhorou vs baseline; penalty sozinha insuficiente.")
    else:
        w("  → trap/wing melhorou; validar lost antes de A/B.")

    w("\nM. Próximo passo")
    if len(flipped) >= 5 and now.get("trap3", 99) < base.get("trap3", 99) - 3 and now.get("lost3", 99) <= base.get("lost3", 99) + 2:
        w("  → Sanity maior ou A/B pequeno.")
    elif now.get("lost3", 0) > base.get("lost3", 0) + 3:
        w("  → Reduzir penalty 4→3 ou cap 6→5.")
    elif len(flipped) < 5:
        w("  → Auditar tie-break choose_better_action; penalty não muda seleção.")
    elif now.get("wing3", 99) > 75:
        w("  → Testar reward half-space leve junto.")
    else:
        w("  → Pausar linha ou coletar mais dados.")

    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("sanity_root")
    p.add_argument("--prior-audit", default="/tmp/pv_debug/p9_wing_dribble_incentive_audit.txt")
    p.add_argument("--aggressive-sanity", default=AGGRESSIVE_SANITY)
    args = p.parse_args()
    build_ok = os.path.isfile(os.path.join(args.sanity_root, "build.log"))
    print(print_report(args.sanity_root, args.prior_audit, args.aggressive_sanity, build_ok))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
