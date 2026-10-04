#!/usr/bin/env python3
"""P9WingTrapDribblePenalty sanity analysis — sections A–K."""

from __future__ import annotations

import argparse
import glob
import json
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
)
from analyze_p9_wing_dribble_incentive_audit import load_all_enriched  # noqa: E402

PRIOR_BATCHES = [
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250",
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210",
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213",
]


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


def load_penalty_events(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in valid_matches(root):
        rows.extend(
            r
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
            if r.get("type") == "p9_wing_trap_dribble_penalty_audit"
        )
    return rows


def followup_stats(rows: list[dict], key: str) -> dict[str, float]:
    vals: list[dict] = []
    for r in rows:
        fu = r.get(key) or {}
        if isinstance(fu, dict) and fu.get("cycle"):
            vals.append(fu)
    n = len(vals) or 1
    return {
        "n": len(vals),
        "kept": 100.0 * sum(1 for v in vals if v.get("possession_kept")) / n,
        "lost": 100.0 * sum(1 for v in vals if v.get("lost")) / n,
        "trap": 100.0 * sum(1 for v in vals if v.get("trap")) / n,
        "stagnant": 100.0 * sum(1 for v in vals if v.get("stagnant")) / n,
        "wing": 100.0 * sum(1 for v in vals if v.get("ball_wing")) / n,
        "center_hs": 100.0 * sum(1 for v in vals if v.get("ball_half_space_or_center")) / n,
        "inside30": 100.0 * sum(1 for v in vals if v.get("inside30")) / n,
        "shoot": 100.0 * sum(1 for v in vals if v.get("shoot")) / n,
    }


def wing_events_from_batch(root: str) -> list:
    label = os.path.basename(root.rstrip("/"))
    events = []
    for md in valid_matches(root):
        idx = load_match_index(md, label)
        events.extend(build_events(idx))
    return events


def print_report(root: str, prior_audit_path: str, build_ok: bool) -> str:
    lines: list[str] = []
    w = lines.append
    penalty = load_penalty_events(root)
    matches = valid_matches(root)

    w("=" * 72)
    w("P9WingTrapDribblePenalty Sanity")
    w("=" * 72)

    w("\nA. Build result")
    w(f"  sample_player build: {'OK' if build_ok else 'UNKNOWN'}")
    bl = os.path.join(root, "build.log")
    w(f"  build log: {bl if os.path.isfile(bl) else 'n/a'}")

    w("\nB. Sanity folders")
    w(f"  root: {root}")
    w(f"  valid matches: {len(matches)}")

    w("\nC. Runtime flag audit")
    flags = Counter()
    for r in penalty:
        rf = r.get("runtime_flags") or {}
        if rf.get("UseP9WingTrapDribblePenalty"):
            flags["UseP9WingTrapDribblePenalty=true"] += 1
    w(f"  audit rows: {len(penalty)}")
    w(f"  runtime: {dict(flags) or {'none logged': len(penalty)}}")

    w("\nD. Match validation")
    for md in matches:
        vf = os.path.join(md, "archive_validation.json")
        status = "valid"
        if os.path.isfile(vf):
            status = "valid" if json.load(open(vf)).get("valid") else "invalid"
        w(f"  {os.path.basename(md)}: {status}")

    eligible = [r for r in penalty if r.get("eligible")]
    applied = [r for r in penalty if r.get("penalty_applied")]
    flipped = [r for r in penalty if r.get("flipped")]

    w("\nE. Penalty activity")
    w(f"  eligible: {len(eligible)}")
    w(f"  penalty_applied: {len(applied)}")
    if applied:
        w(f"  penalty_value med={statistics.median(r.get('penalty_value', 0) for r in applied):.2f}")
    w(f"  repeated_wing_dribble: {sum(1 for r in applied if r.get('repeated_wing_dribble'))}/{len(applied) or 1}")
    w(f"  pressure_bonus: {sum(1 for r in applied if r.get('pressure_bonus_applied'))}/{len(applied) or 1}")
    w(f"  no_safe_forward_support: {sum(1 for r in applied if r.get('no_safe_forward_support'))}/{len(applied) or 1}")
    w(f"  no_terminal_shoot: {sum(1 for r in applied if r.get('no_terminal_shoot'))}/{len(applied) or 1}")

    w("\nF. Flips")
    w(f"  total flips: {len(flipped)}")
    w(f"  flip_from: {dict(Counter(r.get('flip_from') for r in flipped))}")
    w(f"  flip_to: {dict(Counter(r.get('flip_to') for r in flipped))}")
    if flipped:
        gaps_b = [float(r.get("score_gap_before", 0)) for r in flipped]
        gaps_a = [float(r.get("score_gap_after", 0)) for r in flipped]
        w(f"  score_gap_before med={statistics.median(gaps_b):.2f}")
        w(f"  score_gap_after med={statistics.median(gaps_a):.2f}")

    w("\nG. Selected actions (wing events in sanity batch)")
    evs = wing_events_from_batch(root)
    w(f"  wing carrier events: {len(evs)}")
    w(f"  p9 actions: {dict(Counter(e.p9_action for e in evs))}")

    w("\nH. Follow-up (penalty_applied cohort)")
    for h in ("followup_after_1", "followup_after_3", "followup_after_5", "followup_after_10"):
        st = followup_stats(applied, h)
        if st["n"]:
            w(
                f"  {h}: kept={st['kept']:.1f}% lost={st['lost']:.1f}% "
                f"trap={st['trap']:.1f}% stagnant={st['stagnant']:.1f}% "
                f"wing={st['wing']:.1f}% center_hs={st['center_hs']:.1f}% inside30={st['inside30']:.1f}%"
            )

    w("\nI. Compare vs prior incentive audit (baseline batches)")
    if os.path.isfile(prior_audit_path):
        w(f"  prior report: {prior_audit_path}")
    prior_evs = []
    for b in PRIOR_BATCHES:
        if os.path.isdir(b):
            prior_evs.extend(wing_events_from_batch(b))
    if prior_evs and evs:
        def metrics(evs_list):
            fu3 = [e.followup.get(3, {}) for e in evs_list if e.followup.get(3)]
            n = len(fu3) or 1
            drib = sum(1 for e in evs_list if e.p9_action == "dribble")
            return {
                "events": len(evs_list),
                "dribble": drib,
                "trap3": 100.0 * sum(1 for r in fu3 if r.get("trap")) / n,
                "stag3": 100.0 * sum(1 for r in fu3 if r.get("stagnant")) / n,
                "wing3": 100.0 * sum(1 for r in fu3 if r.get("ball_wing")) / n,
                "hs3": 100.0 * sum(1 for r in fu3 if r.get("ball_center_hs")) / n,
                "lost3": 100.0 * sum(1 for r in fu3 if r.get("lost")) / n,
            }

        base = metrics(prior_evs)
        now = metrics(evs)
        w(f"  baseline events={base['events']} trap@+3={base['trap3']:.1f}% wing@+3={base['wing3']:.1f}%")
        w(f"  sanity   events={now['events']} trap@+3={now['trap3']:.1f}% wing@+3={now['wing3']:.1f}%")
        w(f"  delta trap@+3={now['trap3']-base['trap3']:+.1f}pp wing@+3={now['wing3']-base['wing3']:+.1f}pp lost@+3={now['lost3']-base['lost3']:+.1f}pp")

    w("\nJ. Diagnóstico")
    if len(applied) < 20:
        w("  → Poucos eventos penalty_applied; amostra limitada.")
    if flipped:
        w(f"  → Penalty produziu {len(flipped)} flips; verificar follow-up lost/trap.")
    else:
        w("  → Nenhum flip: penalty insuficiente ou tie-break dribble domina.")
    if evs:
        fu3 = [e.followup.get(3, {}) for e in evs if e.followup.get(3)]
        trap3 = sum(1 for r in fu3 if r.get("trap"))
        w(f"  → trap@+3 sanity={pct(trap3, len(fu3))} vs baseline ~58.8%")

    w("\nK. Próximo passo")
    if len(applied) >= 20 and flipped and evs:
        fu3 = [e.followup.get(3, {}) for e in evs if e.followup.get(3)]
        lost3 = sum(1 for r in fu3 if r.get("lost"))
        trap3 = sum(1 for r in fu3 if r.get("trap"))
        wing3 = sum(1 for r in fu3 if r.get("ball_wing"))
        if trap3 / max(len(fu3), 1) < 0.45 and lost3 / max(len(fu3), 1) < 0.25:
            w("  → trap/wing caiu sem lost alto: considerar sanity maior ou A/B pequeno.")
        elif lost3 > trap3:
            w("  → lost subiu: reduzir penalty ou pausar.")
        elif wing3 / max(len(fu3), 1) > 0.7:
            w("  → wing persiste: testar center/half-space reward leve junto.")
        else:
            w("  → efeito misto: revisar flip targets e tie-break.")
    elif not flipped:
        w("  → Sem flips: aumentar penalty ou auditar choose_better_action dribble tie-break.")
    else:
        w("  → Coletar mais partidas antes de A/B.")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("sanity_root")
    parser.add_argument("--prior-audit", default="/tmp/pv_debug/p9_wing_dribble_incentive_audit.txt")
    args = parser.parse_args()
    build_ok = os.path.isfile(os.path.join(args.sanity_root, "build.log"))
    report = print_report(args.sanity_root, args.prior_audit, build_ok)
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
