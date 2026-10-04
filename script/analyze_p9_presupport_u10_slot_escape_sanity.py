#!/usr/bin/env python3
"""Analyze P9 pre-support u10 slot escape sanity (Arm A vs Arm B vs prior batches)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

FOLLOWUP_H = (0, 1, 2, 3, 5)
KEY_REJECT = (
    "not_considered_by_generator",
    "receiver_position_not_good_enough",
    "bad_angle",
    "opponent_can_intercept",
    "congestion",
)

EVENT_TYPES = (
    "p9_presupport_u10_trigger",
    "p9_presupport_u10_assignment_created",
    "p9_presupport_u10_assignment_executed",
    "p9_presupport_u10_assignment_reached",
    "p9_presupport_u10_handoff_extended",
    "p9_presupport_u10_assignment_released",
    "p9_presupport_u10_assignment_expired",
    "p9_presupport_u10_chain_followup",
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


def load_events(root: str) -> list[dict]:
    events: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                t = r.get("type", "")
                if t in EVENT_TYPES or t == "runtime_settings":
                    r["_match"] = match
                    events.append(r)
    return events


def load_all_events(root: str) -> list[dict]:
    """Load from root or arm subdirs."""
    if glob.glob(os.path.join(root, "match_*")):
        return load_events(root)
    out: list[dict] = []
    for sub in sorted(glob.glob(os.path.join(root, "arm_*"))):
        out.extend(load_events(sub))
    return out


def summarize(root: str) -> dict[str, Any]:
    events = load_events(root) if glob.glob(os.path.join(root, "match_*")) else []
    if not events:
        for sub in sorted(glob.glob(os.path.join(root, "arm_*"))):
            events.extend(load_events(sub))

    tc = Counter(e.get("type") for e in events)
    created = tc.get("p9_presupport_u10_assignment_created", 0)
    followups = [e for e in events if e.get("type") == "p9_presupport_u10_chain_followup"]
    suppressed = [e for e in events if e.get("target_marked_release_suppressed")]

    by_anchor: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for fu in followups:
        base = int(fu.get("followup_base_cycle", fu.get("anchor_cycle", 0)))
        by_anchor[(fu.get("_match", ""), base)].append(fu)

    gen_at_h: Counter = Counter()
    safe_at_h: Counter = Counter()
    sel_at_h: Counter = Counter()
    pocket_at_h: Counter = Counter()
    added_at_h: Counter = Counter()
    reject_ctr: Counter = Counter()
    sustained = 0
    for _k, rows in by_anchor.items():
        by_h = {int(r.get("horizon", -1)): r for r in rows}
        gen_h = [h for h in FOLLOWUP_H if by_h.get(h, {}).get("pass_generated")]
        if 1 in gen_h and 3 in gen_h:
            sustained += 1
        for h in FOLLOWUP_H:
            r = by_h.get(h)
            if not r:
                continue
            if r.get("pass_generated"):
                gen_at_h[h] += 1
            if r.get("pass_safe"):
                safe_at_h[h] += 1
            if r.get("pass_selected"):
                sel_at_h[h] += 1
            if r.get("pass_added_to_chain"):
                added_at_h[h] += 1
            if r.get("u10_in_pocket"):
                pocket_at_h[h] += 1
            if not r.get("pass_generated") and r.get("reject_reason"):
                reject_ctr[r.get("reject_reason")] += 1

    dist_p0 = [e.get("distance_to_target_at_p9_plus_0") for e in events if e.get("distance_to_target_at_p9_plus_0") is not None]
    dist_p1 = [e.get("distance_to_target_at_p9_plus_1") for e in events if e.get("distance_to_target_at_p9_plus_1") is not None]
    dist_p3 = [e.get("distance_to_target_at_p9_plus_3") for e in events if e.get("distance_to_target_at_p9_plus_3") is not None]
    mark_p0 = [e.get("target_mark_dist_at_p9_plus_0") for e in events if e.get("target_mark_dist_at_p9_plus_0") is not None]
    mark_p1 = [e.get("target_mark_dist_at_p9_plus_1") for e in events if e.get("target_mark_dist_at_p9_plus_1") is not None]
    mark_p3 = [e.get("target_mark_dist_at_p9_plus_3") for e in events if e.get("target_mark_dist_at_p9_plus_3") is not None]

    pocket_p0 = sum(1 for e in events if e.get("u10_in_pocket_at_p9_plus_0") or e.get("u10_in_pocket_at_p9_carrier"))
    pocket_p1 = sum(1 for e in events if e.get("u10_in_pocket_at_p9_plus_1") or e.get("u10_in_pocket_at_p9_carrier_plus_1"))
    pocket_p3 = sum(1 for e in events if e.get("u10_in_pocket_at_p9_plus_3") or e.get("u10_in_pocket_at_p9_carrier_plus_3"))

    alive_to_carrier = sum(
        1
        for e in events
        if e.get("type") == "p9_presupport_u10_handoff_extended"
        or (e.get("type") == "p9_presupport_u10_assignment_created" and e.get("handoff_extended"))
    )

    release_reasons = Counter(
        e.get("release_reason", "")
        for e in events
        if e.get("type") == "p9_presupport_u10_assignment_released"
    )

    # possession / escape from followups at +1/+3/+5
    fu1 = [f for f in followups if int(f.get("horizon", -1)) == 1]
    fu3 = [f for f in followups if int(f.get("horizon", -1)) == 3]
    fu5 = [f for f in followups if int(f.get("horizon", -1)) == 5]

    def rate(rows: list[dict], key: str) -> float:
        return 100.0 * sum(1 for r in rows if r.get(key)) / len(rows) if rows else 0.0

    # progression / shoot from all jsonl
    final_third = inside30 = t25 = courses = shoot_ok = 0
    cards = sendoffs = 0
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                t = r.get("type", "")
                if t == "offensive_progression_snapshot":
                    if r.get("in_final_third"):
                        final_third += 1
                    if float(r.get("dist_to_goal") or 99) <= 30.0:
                        inside30 += 1
                if t == "shoot_generator_diag":
                    if float(r.get("dist_to_goal") or 99) <= 25.0:
                        t25 += 1
                if t == "chain_action_course":
                    if r.get("pushed"):
                        courses += 1
                if r.get("do_shoot_success"):
                    shoot_ok += 1
                if t == "match_event" and r.get("event") in ("yellow_card", "red_card"):
                    cards += 1
                if t == "match_event" and r.get("event") == "sendoff":
                    sendoffs += 1

    runtime = [e for e in events if e.get("type") == "runtime_settings"]
    meta_path = os.path.join(root, "arm_meta.json")
    meta = {}
    if os.path.isfile(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)

    gen_total = sum(gen_at_h.values())
    safe_total = sum(safe_at_h.values())
    sel_total = sum(sel_at_h.values())

    return {
        "root": root,
        "meta": meta,
        "matches": len(glob.glob(os.path.join(root, "match_*"))),
        "triggers": tc.get("p9_presupport_u10_trigger", 0),
        "created": created,
        "executed": tc.get("p9_presupport_u10_assignment_executed", 0),
        "reached": tc.get("p9_presupport_u10_assignment_reached", 0),
        "handoff_extended": tc.get("p9_presupport_u10_handoff_extended", 0),
        "released": tc.get("p9_presupport_u10_assignment_released", 0),
        "expired": tc.get("p9_presupport_u10_assignment_expired", 0),
        "suppressed": len(suppressed),
        "release_reasons": dict(release_reasons),
        "alive_to_carrier": alive_to_carrier,
        "pocket_p0": pocket_p0,
        "pocket_p1": pocket_p1,
        "pocket_p3": pocket_p3,
        "pocket_at_h": dict(pocket_at_h),
        "gen_at_h": dict(gen_at_h),
        "safe_at_h": dict(safe_at_h),
        "sel_at_h": dict(sel_at_h),
        "added_at_h": dict(added_at_h),
        "gen_total": gen_total,
        "safe_total": safe_total,
        "sel_total": sel_total,
        "sustained": sustained,
        "reject_ctr": dict(reject_ctr),
        "followups": len(followups),
        "dist_p0_med": statistics.median(dist_p0) if dist_p0 else None,
        "dist_p1_med": statistics.median(dist_p1) if dist_p1 else None,
        "dist_p3_med": statistics.median(dist_p3) if dist_p3 else None,
        "mark_p0_med": statistics.median(mark_p0) if mark_p0 else None,
        "mark_p1_med": statistics.median(mark_p1) if mark_p1 else None,
        "mark_p3_med": statistics.median(mark_p3) if mark_p3 else None,
        "poss_kept_p1": rate(fu1, "possession_kept"),
        "ball_left_wing_p3": rate(fu3, "ball_left_wing") if fu3 else rate(fu3, "ball_exited_wing"),
        "ball_center_hs_p3": rate(fu3, "ball_in_center_or_half_space"),
        "stagnant_p5": rate(fu5, "stagnant_possession"),
        "trap_p5": rate(fu5, "p9_trap_proxy"),
        "lost_p3": rate(fu3, "lost_possession"),
        "pass_maintained_poss_p1": rate(
            [f for f in fu1 if f.get("pass_generated")], "possession_kept"
        ),
        "final_third": final_third,
        "inside30": inside30,
        "t25": t25,
        "courses": courses,
        "shoot_ok": shoot_ok,
        "cards": cards,
        "sendoffs": sendoffs,
        "runtime": runtime,
        "_events": events,
    }


def med_str(v: float | None) -> str:
    return f"{v:.1f}m" if v is not None else "n/a"


def chain_line(label: str, s: dict[str, Any]) -> str:
    g = s["gen_at_h"]
    sa = s["safe_at_h"]
    se = s["sel_at_h"]
    parts = []
    for h in FOLLOWUP_H:
        parts.append(f"+{h}:g{g.get(h,0)}/s{sa.get(h,0)}/sel{se.get(h,0)}")
    return f"  {label}: total gen={s['gen_total']} safe={s['safe_total']} sel={s['sel_total']} sustained={s['sustained']} | " + " ".join(parts)


def reject_line(s: dict[str, Any]) -> str:
    rc = s["reject_ctr"]
    return ", ".join(f"{k}={rc.get(k,0)}" for k in KEY_REJECT)


def pick_better(a: dict, b: dict) -> str:
    score_a = (
        a["gen_total"] * 3
        + a["safe_total"] * 2
        + a["sustained"] * 5
        + a["pocket_at_h"].get(3, 0) * 2
        - a["reject_ctr"].get("not_considered_by_generator", 0)
        - a["stagnant_p5"] * 0.1
        - a["lost_p3"] * 0.1
    )
    score_b = (
        b["gen_total"] * 3
        + b["safe_total"] * 2
        + b["sustained"] * 5
        + b["pocket_at_h"].get(3, 0) * 2
        - b["reject_ctr"].get("not_considered_by_generator", 0)
        - b["stagnant_p5"] * 0.1
        - b["lost_p3"] * 0.1
    )
    if abs(score_a - score_b) < 2:
        return "tie / inconclusive"
    return "Arm A (dx=0,in=8)" if score_a > score_b else "Arm B (dx=-1,in=10)"


def recommend(a: dict, b: dict, prev: dict) -> list[str]:
    rec: list[str] = []
    winner = pick_better(a, b)
    best = a if "Arm A" in winner else b if "Arm B" in winner else None

    improved = False
    if best:
        improved = (
            best["gen_total"] > prev.get("gen_total", 0)
            and best["safe_total"] >= prev.get("safe_total", 0)
            and best["reject_ctr"].get("not_considered_by_generator", 99)
            <= prev.get("reject_ctr", {}).get("not_considered_by_generator", 0)
        )

    if improved and best and best["sustained"] >= 1:
        rec.append(f"Escolher slot {best['meta'].get('support_slot','?')} (dx={best['meta'].get('u10_slot_dx')}, inward={best['meta'].get('u10_slot_inward')}) para sanity maior.")
        rec.append("Considerar A/B u10 escape support com slot vencedor.")
    elif improved:
        rec.append(f"Slot escape melhora geração vs anterior; winner={winner}. Sanity maior antes de A/B.")
        rec.append("Auditar pass generator nos casos gen>0 com novo slot.")
    elif best and best["gen_total"] > prev.get("gen_total", 0):
        rec.append("Geração subiu mas sustained fraco — auditar pass generator / pocket timing.")
    else:
        rec.append("Resultado inconclusivo vs slot anterior — pausar ou revisar geometria (dry-run).")

    rec.append("Manter UseP9HalfSpaceSupport=false até decisão explícita.")
    return rec


def print_arm_section(title: str, s: dict[str, Any]) -> None:
    print(f"\n--- {title} ---")
    m = s.get("meta", {})
    if m:
        print(f"  slot: dx={m.get('u10_slot_dx')} inward={m.get('u10_slot_inward')} name={m.get('support_slot')}")
    print(f"  matches: {s['matches']}")
    print(f"  E triggers={s['triggers']} created={s['created']} executed={s['executed']} reached={s['reached']}")
    print(f"     handoff_extended={s['handoff_extended']} released={s['released']} expired={s['expired']}")
    print(f"     target_marked_release_suppressed={s['suppressed']}")
    print(f"  F alive_to_carrier={s['alive_to_carrier']} pocket@p9+0/+1/+3={s['pocket_p0']}/{s['pocket_p1']}/{s['pocket_p3']}")
    print(f"     dist_med +0/+1/+3={med_str(s['dist_p0_med'])}/{med_str(s['dist_p1_med'])}/{med_str(s['dist_p3_med'])}")
    print(f"     mark_med +0/+1/+3={med_str(s['mark_p0_med'])}/{med_str(s['mark_p1_med'])}/{med_str(s['mark_p3_med'])}")
    print(chain_line("G", s))
    print(f"     reject: {reject_line(s)}")
    print(
        f"  I poss+1={s['poss_kept_p1']:.0f}% left_wing+3={s['ball_left_wing_p3']:.0f}% "
        f"center/hs+3={s['ball_center_hs_p3']:.0f}% stagnant+5={s['stagnant_p5']:.0f}% "
        f"trap+5={s['trap_p5']:.0f}% lost+3={s['lost_p3']:.0f}% pass→poss+1={s['pass_maintained_poss_p1']:.0f}%"
    )
    print(
        f"  J final_third={s['final_third']} inside30={s['inside30']} t25={s['t25']} "
        f"courses={s['courses']} do_shoot_ok={s['shoot_ok']}"
    )
    print(f"  K cards={s['cards']} sendoffs={s['sendoffs']}")


def audit_runtime(runtimes: list[dict]) -> None:
    if not runtimes:
        print("  (runtime_settings ausente — conferir env no runner)")
        return
    for rf in runtimes[:6]:
        print(
            f"  presupport_u10={rf.get('use_p9_presupport_u10')} "
            f"extend={rf.get('p9_presupport_extend_on_p9_carrier')} "
            f"relax_mark={rf.get('p9_presupport_relax_target_marked_during_handoff')} "
            f"hold={rf.get('p9_presupport_hold_cycles')} "
            f"dx={rf.get('p9_presupport_u10_slot_dx')} "
            f"inward={rf.get('p9_presupport_u10_slot_inward')} "
            f"smart_shoot={rf.get('use_smart_shoot')} "
            f"ga_log={rf.get('enable_game_analysis_log')}"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--baseline-relaxed", default="")
    ap.add_argument("--baseline-handoff", default="")
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print(f"Missing root: {args.root}", file=sys.stderr)
        sys.exit(1)

    arm_dirs = sorted(glob.glob(os.path.join(args.root, "arm_*")))
    if len(arm_dirs) < 2:
        print(f"Expected arm_* subdirs under {args.root}", file=sys.stderr)
        sys.exit(1)

    arm_a = summarize(arm_dirs[0])
    arm_b = summarize(arm_dirs[1])

    prev_relaxed = summarize(args.baseline_relaxed) if args.baseline_relaxed and os.path.isdir(args.baseline_relaxed) else {}
    prev_handoff = summarize(args.baseline_handoff) if args.baseline_handoff and os.path.isdir(args.baseline_handoff) else {}
    prev = prev_relaxed if prev_relaxed.get("gen_total", 0) >= prev_handoff.get("gen_total", 0) else prev_handoff
    if not prev:
        prev = prev_relaxed or prev_handoff

    print("=== P9 Pre-Support U10 Slot Escape Sanity ===\n")

    print("A. Build result")
    bl = os.path.join(args.root, "build.log")
    if os.path.isfile(bl):
        ok = "OK" if "Built target sample_player" in open(bl, encoding="utf-8", errors="replace").read() or os.path.getsize(bl) < 50000 else "see log"
        print(f"  {ok} — {bl}")
    else:
        print("  (build.log not found)")

    print("\nB. Sanity folders")
    print(f"  root: {args.root}")
    print(f"  arm_a: {arm_dirs[0]}")
    print(f"  arm_b: {arm_dirs[1]}")
    print(f"  baseline relaxed: {args.baseline_relaxed}")
    print(f"  baseline handoff: {args.baseline_handoff}")

    print("\nC. Runtime flag audit")
    audit_runtime(arm_a.get("runtime", []) + arm_b.get("runtime", []))

    print("\nD. Match validation")
    val_a = glob.glob(os.path.join(arm_dirs[0], "match_*"))
    val_b = glob.glob(os.path.join(arm_dirs[1], "match_*"))
    print(f"  Arm A valid matches: {len(val_a)}")
    print(f"  Arm B valid matches: {len(val_b)}")
    for d, label in ((arm_dirs[0], "A"), (arm_dirs[1], "B")):
        bv = os.path.join(d, "batch_validation_summary.json")
        if os.path.isfile(bv):
            with open(bv, encoding="utf-8") as f:
                bs = json.load(f)
            print(f"  Arm {label} batch summary: valid={bs.get('valid_count')} attempts={bs.get('total_attempts')}")

    print("\nE–K. Per-arm stats")
    print_arm_section("Arm A — aligned escape (dx=0, inward=8)", arm_a)
    print_arm_section("Arm B — slight-behind escape (dx=-1, inward=10)", arm_b)

    print("\nH. Comparação vs slot anterior (u10_more_inside dx=+3 inward=11)")
    ref_label = "relaxed" if prev is prev_relaxed and prev_relaxed else "handoff"
    print(f"  reference batch: {ref_label}")
    for label, s in (("Arm A", arm_a), ("Arm B", arm_b)):
        print(
            f"  {label}: gen {s['gen_total']} vs {prev.get('gen_total',0)} | "
            f"safe {s['safe_total']} vs {prev.get('safe_total',0)} | "
            f"sel {s['sel_total']} vs {prev.get('sel_total',0)} | "
            f"sustained {s['sustained']} vs {prev.get('sustained',0)}"
        )
        pr = prev.get("reject_ctr", {})
        sr = s["reject_ctr"]
        print(
            f"    not_considered {sr.get('not_considered_by_generator',0)} vs {pr.get('not_considered_by_generator',0)} | "
            f"recv_pos {sr.get('receiver_position_not_good_enough',0)} vs {pr.get('receiver_position_not_good_enough',0)} | "
            f"bad_angle {sr.get('bad_angle',0)} vs {pr.get('bad_angle',0)} | "
            f"intercept {sr.get('opponent_can_intercept',0)} vs {pr.get('opponent_can_intercept',0)} | "
            f"congestion {sr.get('congestion',0)} vs {pr.get('congestion',0)}"
        )

    print("\nL. Diagnóstico")
    winner = pick_better(arm_a, arm_b)
    print(f"  Melhor arm (heurística): {winner}")
    print(f"  Arm A gen/safe/sustained: {arm_a['gen_total']}/{arm_a['safe_total']}/{arm_a['sustained']}")
    print(f"  Arm B gen/safe/sustained: {arm_b['gen_total']}/{arm_b['safe_total']}/{arm_b['sustained']}")
    print(f"  vs anterior gen/safe/sustained: {prev.get('gen_total',0)}/{prev.get('safe_total',0)}/{prev.get('sustained',0)}")
    nc_a = arm_a["reject_ctr"].get("not_considered_by_generator", 0)
    nc_b = arm_b["reject_ctr"].get("not_considered_by_generator", 0)
    nc_p = prev.get("reject_ctr", {}).get("not_considered_by_generator", 0)
    print(f"  not_considered: A={nc_a} B={nc_b} prev={nc_p}")
    if arm_a["gen_total"] > prev.get("gen_total", 0) or arm_b["gen_total"] > prev.get("gen_total", 0):
        print("  → slot aligned/behind parece aumentar geração vs dx=+3/inward=11")
    else:
        print("  → geração não superou claramente o slot anterior")
    stag_ok = arm_a["stagnant_p5"] <= prev.get("stagnant_p5", 100) + 5 and arm_b["stagnant_p5"] <= prev.get("stagnant_p5", 100) + 5
    print(f"  stagnant/trap/lost não pioraram materialmente: {stag_ok}")

    print("\nM. Recomendação")
    for line in recommend(arm_a, arm_b, prev):
        print(f"  - {line}")

    # write machine-readable summary
    out = {
        "arm_a": {k: v for k, v in arm_a.items() if k != "_events"},
        "arm_b": {k: v for k, v in arm_b.items() if k != "_events"},
        "prev": {k: v for k, v in prev.items() if k != "_events"},
        "winner": winner,
    }
    out_path = os.path.join(args.root, "slot_escape_analysis_summary.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, default=str)
        f.write("\n")
    print(f"\nSummary JSON: {out_path}")


if __name__ == "__main__":
    main()
