#!/usr/bin/env python3
"""P9 u11 short escape slot_geometry_v3 forward/body-aware sanity analysis."""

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
import analyze_p9_u11_short_escape_slot_geometry_v2_sanity as v2mod  # noqa: E402

V2_PRIOR_DEFAULT = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038"
)
V1_PRIOR_DEFAULT = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613"
)
BASE_PRIOR_DEFAULT = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210"
)

V2_SUMMARY = {
    "reached": 24,
    "pocket_p0": 12,
    "pocket_p1": 8,
    "pocket_p3": 4,
    "gen_pct": 22.7,
    "safe_pct": 11.4,
    "selected": 5,
    "selected_useful": 0,
    "selected_harmful_backward": 5,
    "selected_physical_gate": 0,
    "backward_rate": 100.0,
    "retarget": 106,
    "handoff_retarget": 9,
    "freeze_block": 0,
    "stability_block": 0,
    "trap3": 0,
    "wing3": 0,
    "inward_ge12": 0,
}


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def delta_str(new: float, old: float, higher_better: bool = True) -> str:
    d = new - old
    arrow = "↑" if (d > 0) == higher_better else ("↓" if d != 0 else "=")
    return f"{arrow} {d:+.1f}"


def scan_v3(root: str) -> dict[str, Any]:
    data = v2mod.scan_v2(root)
    st = data["st"]
    fu = data["fu"]

    v3_used = v3_enabled = 0
    families = Counter()
    v3_before_after = 0
    sel_at = []
    sel_handoff = []
    v3_rejects = Counter()
    inward_ge12 = inward_ge12_pick = 0
    continue_run = fallback = fixed = 0
    body_forward = body_reach = shallow = 0
    n_body = 0

    selected_rows = [
        r
        for r in st["followups"]
        if r.get("horizon") == 0 and r.get("pass_selected_natural")
    ]
    useful = harmful = sel_phys = 0
    for r in selected_rows:
        pdx = float(r.get("pass_dx") or 0)
        pdy = float(r.get("pass_dy") or 0)
        pdc = str(r.get("pass_direction_class") or "")
        lateral_bad = abs(pdy) > abs(pdx) + 1.0 and pdx < 1.5
        backward = pdc == "backward" or pdx < -0.5
        if backward or lateral_bad:
            harmful += 1
        elif pdx >= 1.0 and not lateral_bad:
            useful += 1
        if r.get("physical_gate_passed"):
            sel_phys += 1

    safe_fwd = safe_bl = 0
    for r in st["followups"]:
        if not r.get("pass_safe"):
            continue
        pdc = str(r.get("pass_direction_class") or "")
        pdx = float(r.get("pass_dx") or 0)
        pdy = float(r.get("pass_dy") or 0)
        lateral_bad = abs(pdy) > abs(pdx) + 1.0 and pdx < 1.5
        if pdc == "forward" and pdx >= 1.0 and not lateral_bad:
            safe_fwd += 1
        elif pdc in ("backward", "lateral") or lateral_bad or pdx < 0:
            safe_bl += 1

    for md in glob.glob(os.path.join(root, "match_*")):
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            for r in base.load_jsonl(f):
                t = r.get("type", "")
                if not t.startswith("p9_u11_short_escape"):
                    continue
                if r.get("slot_geometry_v3_enabled"):
                    v3_enabled += 1
                if r.get("slot_geometry_v3_used"):
                    v3_used += 1
                    fam = str(r.get("v3_selected_family") or "fixed_dx_inward")
                    families[fam] += 1
                    if fam == "continue_run":
                        continue_run += 1
                    elif fam == "fallback_current":
                        fallback += 1
                    else:
                        fixed += 1
                    n_body += 1
                    body_forward += float(r.get("v3_forward_body_score") or 0)
                    body_reach += float(r.get("v3_body_reach_score") or 0)
                    shallow += float(r.get("v3_shallow_halfspace_score") or 0)
                bdx = r.get("v3_chosen_candidate_before_dx")
                adx = r.get("v3_chosen_candidate_after_dx")
                if bdx is not None and adx is not None and abs(float(bdx) - float(adx)) > 0.1:
                    v3_before_after += 1
                if r.get("u11_distance_to_target_at_selection") is not None:
                    sel_at.append(float(r["u11_distance_to_target_at_selection"]))
                if r.get("u11_distance_to_target_est_handoff") is not None:
                    sel_handoff.append(float(r["u11_distance_to_target_est_handoff"]))
                rej = r.get("candidate_rejected_by_v3_reason")
                if rej:
                    v3_rejects[str(rej)] += 1
                inn = r.get("chosen_candidate_inward")
                if inn is None:
                    inn = r.get("v3_chosen_candidate_after_inward")
                if inn is not None and float(inn) >= 12:
                    inward_ge12_pick += 1
                for cell in r.get("candidate_reject_reasons") or []:
                    if cell and str(cell).startswith("v3_"):
                        v3_rejects[str(cell)] += 1

    dx3_in8 = data["slot_keys"].get("dx=3/in=8", 0)
    dx3_in10 = data["slot_keys"].get("dx=3/in=10", 0)
    dx4_in8 = data["slot_keys"].get("dx=4/in=8", 0)
    dx4_in10 = data["slot_keys"].get("dx=4/in=10", 0)
    for k, v in data["slot_keys"].items():
        if "/in=12" in k or "/in=14" in k or "/in=16" in k:
            inward_ge12 += v

    forward_rate = sum(
        1
        for r in st["followups"]
        if r.get("pass_direction_class") == "forward"
        and float(r.get("pass_dx") or 0) >= 1.0
    )
    n_fu = fu["n"] or 1

    data.update(
        {
            "v3_used": v3_used,
            "v3_enabled": v3_enabled,
            "families": families,
            "v3_before_after": v3_before_after,
            "sel_at": sel_at,
            "sel_handoff": sel_handoff,
            "v3_rejects": v3_rejects,
            "inward_ge12_pick": inward_ge12_pick,
            "inward_ge12": inward_ge12,
            "continue_run": continue_run,
            "fallback": fallback,
            "fixed": fixed,
            "body_forward_avg": body_forward / n_body if n_body else 0,
            "body_reach_avg": body_reach / n_body if n_body else 0,
            "shallow_avg": shallow / n_body if n_body else 0,
            "selected_useful": useful,
            "selected_harmful": harmful,
            "selected_phys": sel_phys,
            "safe_fwd": safe_fwd,
            "safe_bl": safe_bl,
            "forward_rate": forward_rate,
            "dx3_in8": dx3_in8,
            "dx3_in10": dx3_in10,
            "dx4_in8": dx4_in8,
            "dx4_in10": dx4_in10,
            "n_fu": n_fu,
        }
    )
    return data


def print_report(
    root: str, v2_prior: str, v1_prior: str, base_prior: str
) -> None:
    print("=" * 72)
    print("P9U11ShortEscapeSlotGeometryV3Sanity")
    print("=" * 72)
    v2 = V2_SUMMARY

    print("\nA. Build result")
    build_ok = os.path.isfile(os.path.join(root, "build.log"))
    print(f"  {'OK' if build_ok else 'FAILED'}")

    print("\nB. Sanity folders")
    print(f"  current: {root}")
    print(f"  v2 prior: {v2_prior}")
    print(f"  v1 prior: {v1_prior}")
    print(f"  base prior: {base_prior}")

    print("\nC. Runtime flag audit")
    flags = base.load_runtime_flags(root)
    n = len(flags) or 1
    checks = {
        "escape": "UseP9U11ShortEscapeSupport",
        "unmark": "UseP9U11ShortEscapeUnmarkAssist",
        "v1": "UseP9U11ShortEscapeSlotGeometryV1",
        "v2": "UseP9U11ShortEscapeSlotGeometryV2",
        "v3": "UseP9U11ShortEscapeSlotGeometryV3",
    }
    off_vals: dict[str, bool] = {}
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
                off = json.load(f).get("OffensiveMove", {})
            for k, key in checks.items():
                off_vals[k] = bool(off.get(key))
            break
    parts = " | ".join(
        f"{k}: {'on' if off_vals.get(k) else 'off'}" for k in checks
    )
    print(f"  matches: {len(flags)} | {parts}")

    print("\nD. Match validation")
    vals = base.load_validation(root)
    valid = sum(1 for v in vals if v.get("valid", v.get("is_valid")))
    print(f"  valid: {valid}/{len(vals)}")

    data = scan_v3(root)
    st = data["st"]
    fu = data["fu"]
    ev = st["events"]
    hp = st["horizon_pocket"]

    print("\nE. Assignment stats")
    rows = [
        ("triggers", ev.get("p9_u11_short_escape_trigger", 0)),
        ("created", ev.get("p9_u11_short_escape_assignment_created", 0)),
        ("executed", ev.get("p9_u11_short_escape_assignment_executed", 0)),
        ("reached", ev.get("p9_u11_short_escape_assignment_reached", 0)),
        ("handoff_extended", ev.get("p9_u11_short_escape_handoff_extended", 0)),
        ("released", ev.get("p9_u11_short_escape_assignment_released", 0)),
        ("expired", ev.get("p9_u11_short_escape_assignment_expired", 0)),
        ("mark_escape_retargeted", data["retarget"]),
        ("slot_geometry_v3_used", data["v3_used"]),
    ]
    for name, cur in rows:
        v2v = v2.get(name.replace("slot_geometry_v3_used", "reached"), 0)
        if name == "slot_geometry_v3_used":
            v2v = 0
        elif name == "reached":
            v2v = v2["reached"]
        print(f"  {name}: {cur} (v2 ref {v2v})")

    print("\nF. Candidate selection V3")
    print(f"  top slots: {dict(data['slot_keys'].most_common(10))}")
    print(f"  dx=3/in=8: {data['dx3_in8']} | dx=3/in=10: {data['dx3_in10']}")
    print(f"  dx=4/in=8: {data['dx4_in8']} | dx=4/in=10: {data['dx4_in10']}")
    print(f"  inward>=12 picks: {data['inward_ge12_pick']} (v2 est {v2['inward_ge12']})")
    print(f"  families: {dict(data['families'])}")
    print(f"  continue_run: {data['continue_run']} | fallback_current: {data['fallback']}")
    print(f"  v3 changed vs before: {data['v3_before_after']} events")
    print(f"  v3 reject reasons: {dict(data['v3_rejects'].most_common(8))}")
    if data["v3_used"]:
        print(
            f"  avg scores: forward_body={data['body_forward_avg']:.2f} "
            f"body_reach={data['body_reach_avg']:.2f} "
            f"shallow={data['shallow_avg']:.2f}"
        )

    print("\nG. Body-aware timing")
    reached = ev.get("p9_u11_short_escape_assignment_reached", 0)
    p0, p1, p3 = hp.get(0, 0), hp.get(1, 0), hp.get(3, 0)
    print(f"  reached: {reached} (v2 {v2['reached']})")
    if data["sel_at"]:
        print(f"  u11 dist @selection median: {statistics.median(data['sel_at']):.1f}m")
    if data["sel_handoff"]:
        print(f"  u11 dist @est handoff median: {statistics.median(data['sel_handoff']):.1f}m")
    for h in (0, 1, 3):
        dists = st["horizon_dist"].get(h, [])
        if dists:
            print(f"  u11 dist @+{h} median: {statistics.median(dists):.1f}m")
    print(f"  pocket@+0/+1/+3: {p0}/{p1}/{p3} (v2 {v2['pocket_p0']}/{v2['pocket_p1']}/{v2['pocket_p3']})")
    print(f"  retarget handoff: {data['handoff_retarget']} (v2 {v2['handoff_retarget']})")
    print(f"  freeze blocks: {data['freeze_block']} | stability blocks: {data['stability_block']}")

    print("\nH. Geometria real do passe")
    n_fu = data["n_fu"]
    print(f"  forward/aligned rate: {pct(data['forward_rate'], n_fu)}")
    print(f"  backward_rate: {pct(data['backward'], n_fu)} (v2 sel ~100%)")
    print(f"  lateral_bad_rate: {pct(data['lateral_bad'], n_fu)}")
    print(f"  physical_gate followup: {fu['phys_pct']:.1f}%")
    print(f"  selected physical_gate: {data['selected_phys']}/{fu['sel']}")

    print("\nI. Chain natural")
    print(
        f"  generated: {fu['gen_pct']:.1f}% (v2 {v2['gen_pct']:.1f}%) "
        f"{delta_str(fu['gen_pct'], v2['gen_pct'])}"
    )
    print(
        f"  safe: {fu['safe_pct']:.1f}% (v2 {v2['safe_pct']:.1f}%) "
        f"{delta_str(fu['safe_pct'], v2['safe_pct'])}"
    )
    print(f"  safe forward/aligned: {data['safe_fwd']} | safe backward/lateral: {data['safe_bl']}")
    print(f"  selected natural: {fu['sel']} (v2 {v2['selected']})")
    print(f"  selected useful: {data['selected_useful']} (v2 {v2['selected_useful']})")
    print(
        f"  selected harmful_backward: {data['selected_harmful']} "
        f"(v2 {v2['selected_harmful_backward']})"
    )
    print(f"  rejection: {dict(st['reject'].most_common(6))}")

    print("\nJ. Resultado da posse")
    kept = sum(
        1 for r in st["followups"] if r.get("horizon") == 10 and r.get("possession_kept")
    )
    trap = sum(1 for r in st["followups"] if r.get("trap_proxy"))
    wing = sum(1 for r in st["followups"] if r.get("ball_wing"))
    print(f"  possession_kept@+10: {kept} | trap: {trap}/{n_fu} | ball_wing: {wing}/{n_fu}")
    print(f"  trap@+3: {data['trap3']} (v2 {v2['trap3']}) | wing@+3: {data['wing3']}")

    print("\nK. Comparação com V2")
    print(
        f"  backward nos selected: V3 {data['selected_harmful']} vs V2 {v2['selected_harmful_backward']} "
        f"{delta_str(data['selected_harmful'], v2['selected_harmful_backward'], False)}"
    )
    print(
        f"  selected useful: V3 {data['selected_useful']} vs V2 {v2['selected_useful']} "
        f"{delta_str(data['selected_useful'], v2['selected_useful'])}"
    )
    print(
        f"  safe: V3 {fu['safe_pct']:.1f}% vs V2 {v2['safe_pct']:.1f}% "
        f"{delta_str(fu['safe_pct'], v2['safe_pct'])}"
    )
    print(f"  reached/pocket: {reached}/{p3} vs v2 {v2['reached']}/{v2['pocket_p3']}")
    print(
        f"  selected phys gate: V3 {data['selected_phys']} vs V2 {v2['selected_physical_gate']}"
    )

    print("\nL. Critérios mínimos")
    checks_min = [
        ("safe não cai >5pp vs V2", fu["safe_pct"] >= v2["safe_pct"] - 5),
        ("selected natural >= 2", fu["sel"] >= 2),
        (">=1 selected useful", data["selected_useful"] >= 1),
        ("physical_gate selected > 0", data["selected_phys"] > 0),
        ("backward selected < V2", data["selected_harmful"] < v2["selected_harmful_backward"]),
        ("pocket@+3 >= 3", p3 >= 3),
        ("generated não colapsou", fu["gen_pct"] >= v2["gen_pct"] - 10),
        ("trap@+3 não subiu claro", data["trap3"] <= v2["trap3"] + 2),
    ]
    passed = 0
    for label, ok in checks_min:
        print(f"  {'PASS' if ok else 'FAIL'}: {label}")
        passed += int(ok)

    print("\nM. Diagnóstico")
    geom_ok = data["forward_rate"] > n_fu * 0.3
    print(f"  V3 resolveu geometria forward/aligned? {'parcial' if geom_ok else 'não'}")
    print(
        f"  body-aware ajudou? "
        f"{'sim' if data['sel_handoff'] and statistics.median(data['sel_handoff']) < 5 else 'pouco'}"
    )
    print(f"  continue-run ajudou? {'sim' if data['continue_run'] > 0 else 'não usado'}")
    if p3 < v2["pocket_p3"]:
        print("  ainda é problema de timing? provável")
    else:
        print("  timing: pocket mantido/melhorou")
    if data["selected_useful"] >= 1:
        print("  u11 ainda vale continuar? sim (selected useful)")
    elif fu["safe_pct"] >= v2["safe_pct"] - 2:
        print("  u11 ainda vale continuar? sim (safe ok, olhar Chain)")
    else:
        print("  u11 ainda vale continuar? incerto — considerar pausar u11")

    print("\nN. Próximo passo")
    if data["selected_useful"] >= 1:
        print("  - Sanity maior ou A/B posicional pequeno (sem preference).")
    elif data["forward_rate"] > data["backward"] and fu["sel"] < 2:
        print("  - Analisar safe-not-selected; ainda sem preference.")
    elif p3 <= v2["pocket_p3"] and data["selected_useful"] == 0:
        print("  - Pausar u11; abrir linha u8/coletiva.")
    elif data["trap3"] > v2["trap3"]:
        print("  - Auditar incentivo ao drible lateral do p9.")
    elif passed >= 5:
        print("  - Iterar pesos V3 (shallow/body-reach) antes de expandir batch.")
    else:
        print("  - Revisar logs V3 e rejeições antes de próximo experimento.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("sanity_root")
    parser.add_argument("--v2-prior", default=V2_PRIOR_DEFAULT)
    parser.add_argument("--v1-prior", default=V1_PRIOR_DEFAULT)
    parser.add_argument("--base-prior", default=BASE_PRIOR_DEFAULT)
    args = parser.parse_args()
    print_report(args.sanity_root, args.v2_prior, args.v1_prior, args.base_prior)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
