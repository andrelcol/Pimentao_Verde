#!/usr/bin/env python3
"""P9 u11 short escape slot_geometry_v2 reach/stability sanity analysis."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_u11_short_escape_sanity as base  # noqa: E402

V1_PRIOR_DEFAULT = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613"
)
BASE_PRIOR_DEFAULT = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210"
)

V1_SUMMARY = {
    "triggers": 176,
    "created": 154,
    "executed": 108,
    "reached": 14,
    "handoff_extended": 33,
    "released": 119,
    "expired": 32,
    "mark_escape_retargeted": 106,
    "slot_geometry_v1_used": 154,
    "slot_geometry_v2_used": 0,
    "retarget_handoff": 61,
    "retarget_blocked_freeze": 0,
    "retarget_blocked_stability": 0,
    "v2_kept": 0,
    "v2_changed": 0,
    "pocket_p0": 8,
    "pocket_p1": 5,
    "pocket_p3": 0,
    "gen_pct": 22.7,
    "safe_pct": 11.4,
    "selected": 9,
    "phys_pct": 8.0,
    "receiver_marked": 60,
    "dx4_in10": 55,
    "target_marked_rel": 0,
}

BASE_SUMMARY = {
    "reached": 5,
    "pocket_p3": 0,
    "gen_pct": 41.3,
    "safe_pct": 11.5,
    "selected": 5,
    "receiver_marked": 41,
}


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def delta_str(new: float, old: float, higher_better: bool = True) -> str:
    d = new - old
    arrow = "↑" if (d > 0) == higher_better else ("↓" if d != 0 else "=")
    return f"{arrow} {d:+.1f}"


def scan_v2(root: str) -> dict[str, Any]:
    st = base.scan_batch(root)
    fu = base.followup_agg(st["followups"])
    chosen_by = Counter()
    slot_keys = Counter()
    reject_cell = Counter()
    reach_est: list[float] = []
    reach_real: list[tuple[float, float]] = []
    scores: list[float] = []
    target_marks: list[float] = []
    u11_marks: list[float] = []
    v1_used = v2_used = retarget = mark_adjust = 0
    freeze_block = stability_block = v2_kept = v2_changed = 0
    handoff_retarget = 0
    move_dists: list[float] = []
    score_deltas: list[float] = []
    reach_pen_count = dx4_pen_count = 0
    assignment_retargets: Counter[int] = Counter()
    assignment_changes: Counter[int] = Counter()
    high_churn = 0
    no_unmark = 0

    for md in glob.glob(os.path.join(root, "match_*")):
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in base.load_jsonl(f):
                t = r.get("type", "")
                if not t.startswith("p9_u11_short_escape"):
                    continue
                aid = int(r.get("assignment_id", r.get("created_cycle", -1)))
                if r.get("slot_geometry_v1_used"):
                    v1_used += 1
                if r.get("slot_geometry_v2_used"):
                    v2_used += 1
                if r.get("mark_escape_retargeted"):
                    retarget += 1
                    if aid >= 0:
                        assignment_retargets[aid] += 1
                        assignment_changes[aid] += 1
                if r.get("retarget_blocked_by_handoff_freeze"):
                    freeze_block += 1
                if r.get("retarget_blocked_by_stability"):
                    stability_block += 1
                if r.get("v2_kept_previous_target"):
                    v2_kept += 1
                if r.get("v2_changed_target"):
                    v2_changed += 1
                if r.get("mark_adjustment_applied"):
                    mark_adjust += 1
                if r.get("reach_penalty") and float(r["reach_penalty"]) > 0:
                    reach_pen_count += 1
                if r.get("dx4_in10_penalty_applied"):
                    dx4_pen_count += 1
                if r.get("handoff_freeze_active") and r.get("mark_escape_retargeted"):
                    handoff_retarget += 1
                if r.get("target_move_distance") is not None and r["target_move_distance"] >= 0:
                    move_dists.append(float(r["target_move_distance"]))
                if r.get("score_delta") is not None and r["score_delta"] > -900:
                    score_deltas.append(float(r["score_delta"]))
                if t == "p9_u11_short_escape_assignment_released":
                    if r.get("release_reason") == "no_unmark_candidate":
                        no_unmark += 1
                cb = r.get("chosen_by")
                if cb:
                    chosen_by[str(cb)] += 1
                dx = r.get("chosen_candidate_dx")
                inn = r.get("chosen_candidate_inward")
                if dx is None and r.get("chosen_candidate_after_v2_dx") is not None:
                    dx = r["chosen_candidate_after_v2_dx"]
                if inn is None and r.get("chosen_candidate_after_v2_inward") is not None:
                    inn = r["chosen_candidate_after_v2_inward"]
                if dx is not None and inn is not None:
                    slot_keys[f"dx={dx:.0f}/in={inn:.0f}"] += 1
                if r.get("chosen_candidate_score") is not None:
                    scores.append(float(r["chosen_candidate_score"]))
                est = r.get("chosen_candidate_reach_cycle_estimate")
                if est is not None:
                    reach_est.append(float(est))
                if r.get("cycles_to_reach") is not None and est is not None:
                    reach_real.append((float(est), float(r["cycles_to_reach"])))
                if r.get("target_mark_dist") is not None and r["target_mark_dist"] >= 0:
                    target_marks.append(float(r["target_mark_dist"]))
                if r.get("u11_mark_dist") is not None and r["u11_mark_dist"] >= 0:
                    u11_marks.append(float(r["u11_mark_dist"]))
                for rej in r.get("candidate_reject_reasons") or []:
                    if rej:
                        reject_cell[str(rej)] += 1

    for aid, n in assignment_retargets.items():
        if n >= 3:
            high_churn += 1

    backward = sum(
        1 for r in st["followups"] if r.get("pass_direction_class") == "backward"
    )
    lateral_bad = sum(
        1
        for r in st["followups"]
        if r.get("pass_direction_class") == "lateral"
        and not r.get("physical_gate_passed")
    )
    marked_fu = sum(
        1 for r in st["followups"] if r.get("reject_reason") == "receiver_marked"
    )
    marked_far = sum(
        1
        for r in st["followups"]
        if r.get("reject_reason") == "receiver_marked"
        and r.get("u11_distance_to_target") is not None
        and float(r["u11_distance_to_target"]) > 4.0
    )
    trap3 = sum(
        1 for r in st["followups"] if r.get("horizon") == 3 and r.get("trap_proxy")
    )
    wing3 = sum(
        1 for r in st["followups"] if r.get("horizon") == 3 and r.get("ball_wing")
    )
    alive_carrier = sum(
        1 for r in st["followups"] if r.get("horizon") == 0 and r.get("assignment_alive")
    )
    alive_p3 = sum(
        1 for r in st["followups"] if r.get("horizon") == 3 and r.get("assignment_alive")
    )

    return {
        "st": st,
        "fu": fu,
        "chosen_by": chosen_by,
        "slot_keys": slot_keys,
        "reject_cell": reject_cell,
        "reach_med": statistics.median(reach_est) if reach_est else None,
        "score_med": statistics.median(scores) if scores else None,
        "move_med": statistics.median(move_dists) if move_dists else None,
        "target_mark_med": statistics.median(target_marks) if target_marks else None,
        "u11_mark_med": statistics.median(u11_marks) if u11_marks else None,
        "v1_used": v1_used,
        "v2_used": v2_used,
        "retarget": retarget,
        "mark_adjust": mark_adjust,
        "no_unmark": no_unmark,
        "freeze_block": freeze_block,
        "stability_block": stability_block,
        "v2_kept": v2_kept,
        "v2_changed": v2_changed,
        "handoff_retarget": handoff_retarget,
        "reach_pen_count": reach_pen_count,
        "dx4_pen_count": dx4_pen_count,
        "score_deltas": score_deltas,
        "reach_real": reach_real,
        "assignment_retargets": assignment_retargets,
        "high_churn": high_churn,
        "backward": backward,
        "lateral_bad": lateral_bad,
        "marked_fu": marked_fu,
        "marked_far": marked_far,
        "trap3": trap3,
        "wing3": wing3,
        "alive_carrier": alive_carrier,
        "alive_p3": alive_p3,
    }


def print_report(root: str, v1_prior: str, base_prior: str) -> None:
    print("=" * 72)
    print("P9U11ShortEscapeSlotGeometryV2Sanity")
    print("=" * 72)
    v1 = V1_SUMMARY

    print("\nA. Build result")
    build_ok = os.path.isfile(os.path.join(root, "build.log"))
    print(f"  {'OK' if build_ok else 'FAILED'}")

    print("\nB. Sanity folders")
    print(f"  current: {root}")
    print(f"  v1 prior: {v1_prior}")
    print(f"  base prior: {base_prior}")

    print("\nC. Runtime flag audit")
    flags = base.load_runtime_flags(root)
    n = len(flags) or 1
    v2_on = unmark_on = escape_on = v1_on = 0
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
                off = json.load(f).get("OffensiveMove", {})
            escape_on = sum(1 for _ in flags if off.get("UseP9U11ShortEscapeSupport"))
            unmark_on = sum(1 for _ in flags if off.get("UseP9U11ShortEscapeUnmarkAssist"))
            v1_on = sum(1 for _ in flags if off.get("UseP9U11ShortEscapeSlotGeometryV1"))
            v2_on = sum(1 for _ in flags if off.get("UseP9U11ShortEscapeSlotGeometryV2"))
            break
    print(
        f"  matches: {len(flags)} | escape: {escape_on}/{n} | unmark: {unmark_on}/{n} "
        f"| v1: {v1_on}/{n} | v2: {v2_on}/{n}"
    )

    print("\nD. Match validation")
    vals = base.load_validation(root)
    valid = sum(1 for v in vals if v.get("valid", v.get("is_valid")))
    print(f"  valid: {valid}/{len(vals)}")

    data = scan_v2(root)
    st = data["st"]
    fu = data["fu"]
    ev = st["events"]
    rel = st["release"]
    hp = st["horizon_pocket"]

    print("\nE. Assignment stats")
    rows = [
        ("triggers", ev.get("p9_u11_short_escape_trigger", 0), v1["triggers"]),
        ("created", ev.get("p9_u11_short_escape_assignment_created", 0), v1["created"]),
        ("executed", ev.get("p9_u11_short_escape_assignment_executed", 0), v1["executed"]),
        ("reached", ev.get("p9_u11_short_escape_assignment_reached", 0), v1["reached"]),
        ("handoff_extended", ev.get("p9_u11_short_escape_handoff_extended", 0), v1["handoff_extended"]),
        ("released", ev.get("p9_u11_short_escape_assignment_released", 0), v1["released"]),
        ("expired", ev.get("p9_u11_short_escape_assignment_expired", 0), v1["expired"]),
        ("mark_escape_retargeted", data["retarget"], v1["mark_escape_retargeted"]),
        ("slot_geometry_v1_used", data["v1_used"], v1["slot_geometry_v1_used"]),
        ("slot_geometry_v2_used", data["v2_used"], v1["slot_geometry_v2_used"]),
    ]
    for name, cur, old in rows:
        hb = name not in ("released", "mark_escape_retargeted")
        print(f"  {name}: {cur} (v1 {old}) {delta_str(cur, old, hb)}")

    print("\nF. Stability")
    rt_assign = len(data["assignment_retargets"])
    print(f"  retargets total: {data['retarget']} (v1 {v1['mark_escape_retargeted']})")
    print(f"  assignments with retarget: {rt_assign}")
    print(f"  target changes per assignment (max): {max(data['assignment_retargets'].values()) if data['assignment_retargets'] else 0}")
    if data["move_med"] is not None:
        print(f"  target_move_distance median: {data['move_med']:.2f}m")
    print(f"  high-churn assignments (>=3 retargets): {data['high_churn']}")
    print(f"  retargets during handoff freeze: {data['handoff_retarget']} (v1 est {v1['retarget_handoff']})")
    print(f"  retarget_blocked_by_handoff_freeze: {data['freeze_block']}")
    print(f"  retarget_blocked_by_stability: {data['stability_block']}")
    print(f"  v2_kept_previous_target: {data['v2_kept']}")
    print(f"  v2_changed_target: {data['v2_changed']}")

    print("\nG. Reach/pocket")
    reached = ev.get("p9_u11_short_escape_assignment_reached", 0)
    p0, p1, p3 = hp.get(0, 0), hp.get(1, 0), hp.get(3, 0)
    print(f"  reached: {reached} (v1 {v1['reached']})")
    if data["reach_med"] is not None:
        print(f"  reach_cycle_estimate median: {data['reach_med']:.1f}")
    if data["reach_real"]:
        errs = [abs(a - b) for a, b in data["reach_real"]]
        print(f"  reach est vs real |err| median: {statistics.median(errs):.1f}")
    print(f"  pocket@+0/+1/+3: {p0}/{p1}/{p3} (v1 {v1['pocket_p0']}/{v1['pocket_p1']}/{v1['pocket_p3']})")
    print(f"  alive_to_carrier: {data['alive_carrier']} | alive_to_p9+3: {data['alive_p3']}")
    for h in (0, 1, 3):
        dists = st["horizon_dist"].get(h, [])
        if dists:
            print(f"  u11 distance_to_target @+{h} median: {statistics.median(dists):.1f}m")

    print("\nH. Candidate selection")
    print(f"  chosen_by: {dict(data['chosen_by'])}")
    print(f"  top slots: {dict(data['slot_keys'].most_common(10))}")
    dx4 = data["slot_keys"].get("dx=4/in=10", 0)
    print(f"  dx=4/in=10 picks: {dx4} (v1 {v1['dx4_in10']}) {delta_str(dx4, v1['dx4_in10'], False)}")
    for alt in ("dx=4/in=8", "dx=3/in=10", "dx=3/in=8", "dx=4/in=6"):
        print(f"  {alt}: {data['slot_keys'].get(alt, 0)}")
    print(f"  reach_penalty applied events: {data['reach_pen_count']}")
    print(f"  dx4_in10_penalty applied events: {data['dx4_pen_count']}")
    if data["score_deltas"]:
        blocked = [d for d in data["score_deltas"] if d > 0]
        if blocked:
            print(f"  score_delta when retarget considered median: {statistics.median(blocked):.2f}")

    print("\nI. Marcação")
    tm = rel.get("target_marked", 0)
    print(f"  receiver_marked followup: {data['marked_fu']} (v1 {v1['receiver_marked']})")
    print(f"  receiver_marked u11>4m: {data['marked_far']}")
    if data["target_mark_med"] is not None:
        print(f"  target mark_dist median: {data['target_mark_med']:.1f}m")
    if data["u11_mark_med"] is not None:
        print(f"  u11 body mark_dist median: {data['u11_mark_med']:.1f}m")
    print(f"  target_marked releases: {tm} (v1 {v1['target_marked_rel']})")

    print("\nJ. Chain natural")
    print(
        f"  generated: {fu['gen_pct']:.1f}% (v1 {v1['gen_pct']:.1f}%) "
        f"{delta_str(fu['gen_pct'], v1['gen_pct'])}"
    )
    print(
        f"  safe: {fu['safe_pct']:.1f}% (v1 {v1['safe_pct']:.1f}%) "
        f"{delta_str(fu['safe_pct'], v1['safe_pct'])}"
    )
    print(f"  selected natural: {fu['sel']} (v1 {v1['selected']})")
    print(f"  rejection: {dict(st['reject'].most_common(6))}")

    print("\nK. Física")
    n_fu = fu["n"] or 1
    print(f"  physical_gate_passed: {fu['phys_pct']:.1f}% (v1 {v1['phys_pct']:.1f}%)")
    print(f"  backward_rate: {pct(data['backward'], n_fu)}")
    print(f"  lateral_bad_rate: {pct(data['lateral_bad'], n_fu)}")

    print("\nL. Posse")
    kept = sum(
        1 for r in st["followups"] if r.get("horizon") == 10 and r.get("possession_kept")
    )
    trap = sum(1 for r in st["followups"] if r.get("trap_proxy"))
    wing = sum(1 for r in st["followups"] if r.get("ball_wing"))
    print(f"  possession_kept@+10: {kept} | trap_proxy: {trap}/{n_fu} | ball_wing: {wing}/{n_fu}")
    print(f"  trap@+3: {data['trap3']} | wing@+3: {data['wing3']}")

    print("\nM. Critérios")
    checks = [
        (f"reached > V1 ({reached} > {v1['reached']})", reached > v1["reached"]),
        (f"pocket@+3 >= 3 (now {p3})", p3 >= 3),
        (
            f"receiver_marked caiu (now {data['marked_fu']})",
            data["marked_fu"] < v1["receiver_marked"],
        ),
        (
            f"safe manteve (now {fu['safe_pct']:.1f}%)",
            fu["safe_pct"] >= v1["safe_pct"] - 2,
        ),
        (f"selected >= 2 (now {fu['sel']})", fu["sel"] >= 2),
        (
            f"target churn caiu (retarget {data['retarget']} < {v1['mark_escape_retargeted']})",
            data["retarget"] < v1["mark_escape_retargeted"],
        ),
        (
            f"handoff retarget caiu ({data['handoff_retarget']} < {v1['retarget_handoff']})",
            data["handoff_retarget"] < v1["retarget_handoff"],
        ),
    ]
    for label, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}: {label}")

    print("\nN. Diagnóstico")
    churn_down = data["retarget"] < v1["mark_escape_retargeted"]
    print(f"  V2 resolveu churn? {'provável' if churn_down else 'não'} (blocks freeze={data['freeze_block']} stability={data['stability_block']})")
    print(f"  handoff freeze ajudou? {'sim' if data['freeze_block'] > 0 or data['handoff_retarget'] < v1['retarget_handoff'] else 'pouco'}")
    print(f"  stability penalty ajudou? {'sim' if data['stability_block'] > 0 else 'pouco'}")
    print(f"  reach soft gate ajudou? {'sim' if data['reach_pen_count'] > 0 else 'pouco'}")
    print(f"  dx=4/in=10 ainda domina? {'sim' if dx4 >= max(data['slot_keys'].values() or [0]) else 'não'}")
    if p3 >= 3 and fu["safe_pct"] >= v1["safe_pct"] - 2:
        bottleneck = "pocket ok — olhar Chain/gen"
    elif data["marked_fu"] >= v1["receiver_marked"]:
        bottleneck = "marcação/movimento u11"
    elif data["trap3"] > 0:
        bottleneck = "trap do 9"
    else:
        bottleneck = "reach/churn ainda"
    print(f"  gargalo provável agora: {bottleneck}")

    print("\nO. Próximo passo recomendado")
    passed = sum(1 for _, ok in checks if ok)
    if p3 >= 3 and fu["safe_pct"] >= v1["safe_pct"] - 2 and fu["sel"] >= 2:
        print("  - Rodar sanity maior ou A/B posicional pequeno (sem preference/scoring).")
    elif p3 > v1["pocket_p3"] and fu["gen_pct"] < v1["gen_pct"] - 5:
        print("  - Ajustar passability/reach pesos V2.")
    elif p3 <= v1["pocket_p3"]:
        print("  - Pausar u11; olhar u8/linha coletiva.")
    elif data["trap3"] > 0:
        print("  - Auditar incentivo ao drible lateral do 9.")
    elif passed >= 5:
        print("  - Iterar parâmetros V2 (freeze/stability/reach).")
    else:
        print("  - Revisar logs V2 e pesos antes de expandir batch.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("sanity_root")
    parser.add_argument("--v1-prior", default=V1_PRIOR_DEFAULT)
    parser.add_argument("--base-prior", default=BASE_PRIOR_DEFAULT)
    args = parser.parse_args()
    print_report(args.sanity_root, args.v1_prior, args.base_prior)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
