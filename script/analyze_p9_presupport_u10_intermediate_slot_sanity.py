#!/usr/bin/env python3
"""P9 pre-support u10 intermediate slot sanity — Arm A dx=+3/in=5 vs Arm B dx=+3/in=6."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_presupport_u10_physical_slot_sanity as phys  # noqa: E402
import analyze_p9_presupport_u10_slot_escape_sanity as slot_esc  # noqa: E402

DEFAULT_PRIOR_DX4 = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_physical_slot_sanity_20260629_111206"
)
DEFAULT_PRIOR_PG = (
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213"
)
DEFAULT_PRIOR_ARM_A = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_slot_escape_sanity_20260627_091600"
    "/arm_a_aligned_dx0_in8"
)

REJECT_KEYS = (
    "not_considered_by_generator",
    "receiver_marked",
    "receiver_too_far",
    "bad_angle",
    "opponent_can_intercept",
    "congestion",
)


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def load_match_validation(root: str) -> list[dict]:
    out: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        vpath = os.path.join(md, "archive_validation.json")
        if os.path.isfile(vpath):
            with open(vpath, encoding="utf-8") as f:
                v = json.load(f)
            v["_match"] = os.path.basename(md)
            out.append(v)
    return out


def load_runtime_flags(root: str) -> list[dict]:
    flags: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
                off = json.load(f).get("OffensiveMove", {})
            flags.append(
                {
                    "dx": off.get("P9HalfSpaceSupportU10SlotDx"),
                    "inward": off.get("P9HalfSpaceSupportU10SlotInward"),
                    "presupport": off.get("UseP9HalfSpaceSupportPreSupportU10"),
                    "half_space": off.get("UseP9HalfSpaceSupport"),
                    "extend": off.get("P9HalfSpaceSupportExtendOnP9Carrier"),
                    "relax_mark": off.get("P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff"),
                    "wing_escape": off.get("UseP9U10WingEscapePreference"),
                }
            )
    return flags


def target_lane_stats(events: list[dict]) -> Counter:
    ctr: Counter = Counter()
    for e in events:
        if e.get("type") == "p9_presupport_u10_assignment_created":
            ctr[str(e.get("target_lane") or e.get("slot_lane") or "unknown")] += 1
    return ctr


def followup_rejects(events: list[dict]) -> Counter:
    ctr: Counter = Counter()
    for e in events:
        if e.get("type") != "p9_presupport_u10_chain_followup":
            continue
        if not e.get("pass_generated") and e.get("reject_reason"):
            ctr[e["reject_reason"]] += 1
    return ctr


def load_score_audit_physical(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        support = slot_esc.load_jsonl(os.path.join(md, "support_analysis.jsonl"))
        snap_by: dict[int, dict] = {}
        for r in support:
            if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9:
                snap_by[int(r["cycle"])] = r

        for r in slot_esc.load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") != "p9_to_u10_escape_chain_score_audit":
                continue
            if not r.get("pass_generated"):
                continue
            p9 = phys.vec_xy(r.get("p9_pos"))
            ball = phys.vec_xy(r.get("ball_pos")) or p9
            tgt = phys.vec_xy(r.get("target_pos") or r.get("pass_target_pos"))
            if not tgt and isinstance(r.get("p9_to_u10"), dict):
                tgt = phys.vec_xy(r["p9_to_u10"].get("target"))
            snap = snap_by.get(int(r["cycle"]))
            carrier_opp = -1.0
            if snap:
                for tm in snap.get("teammates") or []:
                    if tm.get("unum") == 9:
                        carrier_opp = float(tm.get("nearest_opponent_dist") or -1)
            recv_cycle = int(r.get("receiver_cycle") or -1)
            gate = phys.physical_gate_dry_run(ball, p9, tgt, carrier_opp, recv_cycle)
            rows.append(
                {
                    "_match": match,
                    "cycle": int(r["cycle"]),
                    "safe": bool(r.get("pass_safe")),
                    "score_gap": r.get("score_gap"),
                    "ball_x_gap": r.get("ball_x_gap"),
                    "pass_rank": r.get("pass_rank"),
                    "has_target": tgt is not None,
                    **gate,
                }
            )
    return rows


def score_diag(root: str) -> dict[str, Any]:
    gaps: list[float] = []
    ball_gaps: list[float] = []
    ranks: list[int] = []
    cap5 = cap6 = cap7 = 0
    n = 0
    for md in glob.glob(os.path.join(root, "match_*")):
        for r in slot_esc.load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") != "p9_to_u10_escape_chain_score_audit":
                continue
            if not r.get("pass_generated"):
                continue
            n += 1
            if r.get("score_gap") is not None:
                g = float(r["score_gap"])
                gaps.append(g)
                if g > 4.0:
                    cap5 += 1
                if g > 5.0:
                    cap6 += 1
                if g > 6.0:
                    cap7 += 1
            if r.get("ball_x_gap") is not None:
                ball_gaps.append(float(r["ball_x_gap"]))
            if r.get("pass_rank") is not None:
                ranks.append(int(r["pass_rank"]))
    return {
        "n": n,
        "gap_median": statistics.median(gaps) if gaps else None,
        "gap_mean": statistics.mean(gaps) if gaps else None,
        "ball_x_gap_median": statistics.median(ball_gaps) if ball_gaps else None,
        "rank_median": statistics.median(ranks) if ranks else None,
        "would_need_cap5": cap5,
        "would_need_cap6": cap6,
        "would_need_cap7": cap7,
    }


def physical_summary(rows: list[dict]) -> dict[str, Any]:
    with_target = [r for r in rows if r.get("has_target")]
    n = len(with_target)
    if not n:
        return {"n": 0, "with_target": 0}
    safe = [r for r in with_target if r.get("safe")]
    return {
        "n": n,
        "with_target": n,
        "safe_n": len(safe),
        "physical_pass_n": sum(1 for r in with_target if r.get("physical_gate_passed")),
        "physical_pass_rate": sum(1 for r in with_target if r.get("physical_gate_passed")) / n,
        "backward_rate": sum(1 for r in with_target if r.get("blocked_backward_pass")) / n,
        "ball_not_toward_rate": sum(1 for r in with_target if r.get("blocked_ball_not_toward_target")) / n,
        "recv_cycle_block_rate": sum(1 for r in with_target if r.get("blocked_receiver_cycle")) / n,
        "pressure_block_rate": sum(1 for r in with_target if r.get("blocked_carrier_pressure")) / n,
        "direction": Counter(r.get("pass_direction_class") for r in with_target),
        "ball_toward_1_rate": sum(1 for r in with_target if r.get("ball_toward_1")) / n,
        "ball_toward_2_rate": sum(1 for r in with_target if r.get("ball_toward_2")) / n,
        "recv_cycle_mean": statistics.mean(
            [r["expected_receiver_cycle"] for r in with_target if r.get("expected_receiver_cycle", -1) >= 0]
            or [0]
        ),
        "safe_physical_pass_rate": (
            sum(1 for r in safe if r.get("physical_gate_passed")) / len(safe) if safe else 0.0
        ),
    }


def summarize_arm(root: str) -> dict[str, Any]:
    if not os.path.isdir(root):
        return {"exists": False, "root": root}
    cur = slot_esc.summarize(root)
    events = cur.pop("_events", [])
    meta_path = os.path.join(root, "arm_meta.json")
    meta = {}
    if os.path.isfile(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
    phys_rows = load_score_audit_physical(root)
    return {
        "exists": True,
        "root": root,
        "meta": meta,
        "matches": cur["matches"],
        "assignment": cur,
        "events": events,
        "lanes": target_lane_stats(events),
        "rejects": followup_rejects(events),
        "phys_rows": phys_rows,
        "phys": physical_summary(phys_rows),
        "score": score_diag(root),
    }


def prior_snapshot(root: str, label: str, dx: float | None, inward: float | None) -> dict[str, Any]:
    if not os.path.isdir(root):
        return {"label": label, "exists": False, "dx": dx, "inward": inward}
    s = summarize_arm(root)
    return {
        "label": label,
        "exists": True,
        "dx": dx,
        "inward": inward,
        "matches": s["matches"],
        "gen_total": s["assignment"]["gen_total"],
        "safe_total": s["assignment"]["safe_total"],
        "sel_total": s["assignment"]["sel_total"],
        "phys": s["phys"],
        "score": s["score"],
    }


def print_arm_block(title: str, s: dict[str, Any]) -> None:
    if not s.get("exists"):
        print(f"\n--- {title}: MISSING ---")
        return
    a = s["assignment"]
    p = s["phys"]
    sc = s["score"]
    m = s.get("meta", {})
    print(f"\n--- {title} ---")
    print(f"  slot dx={m.get('u10_slot_dx')} inward={m.get('u10_slot_inward')} matches={s['matches']}")
    print(
        f"  E triggers={a['triggers']} created={a['created']} reached={a['reached']} "
        f"handoff_extended={a['handoff_extended']} released={a['released']} expired={a['expired']}"
    )
    print(
        f"  F alive={a['alive_to_carrier']} pocket@+0/+1/+3={a['pocket_p0']}/{a['pocket_p1']}/{a['pocket_p3']} "
        f"dist={slot_esc.med_str(a['dist_p0_med'])}/{slot_esc.med_str(a['dist_p1_med'])}/{slot_esc.med_str(a['dist_p3_med'])}"
    )
    if s["lanes"]:
        print(f"     lanes: {dict(s['lanes'])}")
    print(slot_esc.chain_line("G", a))
    rej = ", ".join(f"{k}={s['rejects'].get(k,0)}" for k in REJECT_KEYS)
    print(f"     rejects: {rej}")
    print(f"  H score_audit w/target={p.get('with_target',0)} phys_pass={pct(p.get('physical_pass_n',0), p.get('n') or 0)}")
    if p.get("n"):
        print(
            f"     backward={pct(int(p['backward_rate']*p['n']), p['n'])} "
            f"ball_toward+1={pct(int(p['ball_toward_1_rate']*p['n']), p['n'])} "
            f"direction={dict(p.get('direction', {}))}"
        )
    print(
        f"  I gap_med={sc['gap_median']} cap5/6/7={sc['would_need_cap5']}/{sc['would_need_cap6']}/{sc['would_need_cap7']} "
        f"(n={sc['n']})"
    )
    print(
        f"  J poss+1={a['poss_kept_p1']:.0f}% lost+3={a['lost_p3']:.0f}% "
        f"wing_exit+3={a['ball_left_wing_p3']:.0f}% center/hs+3={a['ball_center_hs_p3']:.0f}% "
        f"inside30={a['inside30']}"
    )


def pick_winner(arms: list[dict[str, Any]]) -> str:
    best = None
    best_score = -1e9
    for s in arms:
        if not s.get("exists"):
            continue
        a = s["assignment"]
        p = s["phys"]
        score = (
            a["safe_total"] * 3
            + a["gen_total"] * 1.5
            + p.get("physical_pass_n", 0) * 4
            - p.get("backward_rate", 0) * p.get("n", 0) * 5
            - s["rejects"].get("not_considered_by_generator", 0) * 0.5
        )
        if score > best_score:
            best_score = score
            best = s
    if not best:
        return "none"
    m = best.get("meta", {})
    return f"dx={m.get('u10_slot_dx')}/in={m.get('u10_slot_inward')}"


def diagnose(arms: list[dict[str, Any]], priors: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    by_slot = {f"dx={p.get('dx')}/in={p.get('inward')}": p for p in priors if p.get("exists")}
    for s in arms:
        if not s.get("exists"):
            continue
        m = s["meta"]
        key = f"dx={m.get('u10_slot_dx')}/in={m.get('u10_slot_inward')}"
        a = s["assignment"]
        p = s["phys"]
        lines.append(
            f"{key}: gen={a['gen_total']} safe={a['safe_total']} "
            f"phys_pass={pct(p.get('physical_pass_n',0), p.get('n') or 0)} "
            f"backward={pct(int(p.get('backward_rate',0)*(p.get('n') or 0)), p.get('n') or 0)}"
        )
    pg = by_slot.get("dx=0.0/in=8.0") or by_slot.get("dx=0/in=8")
    d4 = by_slot.get("dx=4.0/in=3.0") or by_slot.get("dx=4/in=3")
    if pg and pg.get("exists"):
        lines.append(
            f"vs dx=0/in8: geração alta (gen={pg['gen_total']}) mas física fraca no histórico"
        )
    if d4 and d4.get("exists"):
        lines.append(f"vs dx=+4/in3: geração baixa (gen={d4['gen_total']}) no sanity anterior")
    winner = pick_winner(arms)
    lines.append(f"Melhor equilíbrio neste sanity: {winner}")
    any_good = any(
        s.get("exists")
        and s["assignment"]["safe_total"] >= 5
        and s["phys"].get("physical_pass_rate", 0) >= 0.5
        and s["phys"].get("backward_rate", 1) <= 0.2
        for s in arms
    )
    lines.append(
        "Justifica preferência+gates: sim"
        if any_good
        else "Justifica preferência+gates: não — pausar linha p9→u10"
    )
    return lines


def recommend(arms: list[dict[str, Any]]) -> list[str]:
    good = [
        s
        for s in arms
        if s.get("exists")
        and s["assignment"]["safe_total"] >= 5
        and s["phys"].get("physical_pass_rate", 0) >= 0.4
        and s["phys"].get("backward_rate", 1) <= 0.25
    ]
    if good:
        m = max(good, key=lambda s: s["assignment"]["safe_total"])["meta"]
        return [
            f"Sanity preferência + gates físicos com dx={m.get('u10_slot_dx')}/inward={m.get('u10_slot_inward')}.",
            "Manter cap atual; sem A/B até validar execução física.",
        ]
    low_gen = all(s.get("exists") and s["assignment"]["safe_total"] < 5 for s in arms)
    if low_gen:
        return [
            "Pausar p9→u10; geração/safe insuficiente nos slots intermediários.",
            "Investigar u8 ou outro receptor.",
        ]
    return [
        "Geração ok mas física ainda ruim — pausar preferência/scoring.",
        "Revisar pass targets com pass execution audit.",
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--prior-dx4-in3", default=DEFAULT_PRIOR_DX4)
    parser.add_argument("--prior-physical-gate", default=DEFAULT_PRIOR_PG)
    parser.add_argument("--prior-arm-a", default=DEFAULT_PRIOR_ARM_A)
    args = parser.parse_args()

    root = args.root
    arm_a = summarize_arm(os.path.join(root, "arm_a_dx3_in5"))
    arm_b = summarize_arm(os.path.join(root, "arm_b_dx3_in6"))

    build_log = os.path.join(root, "build.log")
    print("=" * 72)
    print("P9PreSupportU10IntermediateSlotSanity")
    print("=" * 72)

    print("\nA. Build result")
    if os.path.isfile(build_log):
        ok = "error" not in open(build_log, errors="replace").read().lower()[-3000:]
        print(f"  {build_log}: {'OK' if ok else 'CHECK LOG'}")
    else:
        print("  (build.log ausente)")

    print("\nB. Sanity folders")
    print(f"  root: {root}")
    for arm, path in (
        ("arm_a_dx3_in5", os.path.join(root, "arm_a_dx3_in5")),
        ("arm_b_dx3_in6", os.path.join(root, "arm_b_dx3_in6")),
    ):
        ex = os.path.isdir(path)
        print(f"  {arm}: {'OK' if ex else 'MISSING'} {path}")

    print("\nC. Runtime flag audit")
    for label, s in (("Arm A", arm_a), ("Arm B", arm_b)):
        if not s.get("exists"):
            continue
        flags = load_runtime_flags(s["root"])
        if flags:
            f = flags[0]
            print(
                f"  {label}: presupport={f['presupport']} half_space={f['half_space']} "
                f"dx={f['dx']} inward={f['inward']} extend={f['extend']} "
                f"relax_mark={f['relax_mark']} wing_escape={f['wing_escape']}"
            )

    print("\nD. Match validation")
    for label, s in (("Arm A", arm_a), ("Arm B", arm_b)):
        if not s.get("exists"):
            continue
        vals = load_match_validation(s["root"])
        vn = sum(1 for v in vals if v.get("valid"))
        print(f"  {label}: {len(vals)} archives, {vn} valid")

    print("\nE–J. Per arm")
    print_arm_block("Arm A — dx=+3 inward=5", arm_a)
    print_arm_block("Arm B — dx=+3 inward=6", arm_b)

    print("\nK. Comparação histórica")
    priors = [
        prior_snapshot(args.prior_arm_a, "dx=0/in8", 0, 8),
        prior_snapshot(args.prior_physical_gate, "dx=0/in8 (physical_gate)", 0, 8),
        prior_snapshot(args.prior_dx4_in3, "dx=+4/in3", 4, 3),
    ]
    for p in priors:
        if not p.get("exists"):
            print(f"  {p['label']}: MISSING")
            continue
        ph = p["phys"]
        print(
            f"  {p['label']}: matches={p['matches']} gen={p['gen_total']} safe={p['safe_total']} "
            f"phys_pass={pct(ph.get('physical_pass_n',0), ph.get('n') or 0)} "
            f"backward={pct(int(ph.get('backward_rate',0)*(ph.get('n') or 0)), ph.get('n') or 0)} "
            f"gap_med={p['score'].get('gap_median')}"
        )

    print("\nL. Diagnóstico")
    for line in diagnose([arm_a, arm_b], priors):
        print(f"  {line}")

    print("\nM. Próximo passo recomendado")
    for line in recommend([arm_a, arm_b]):
        print(f"  - {line}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
