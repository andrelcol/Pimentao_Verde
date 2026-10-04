#!/usr/bin/env python3
"""Coverage / exposure metrics for Advanced Offensive Support V2.2 (gameplay-neutral).

Differentiates:
  A. offensive_support_snapshot (context)
  B. advanced_offensive_support / summary (evaluation attempts; often absent pre-trigger)
  C. carriers detected in A
  D. assignment_active cycles (actuation / support events)
  E. advanced_support_actuation events

Does NOT treat absence of one type as absence of others.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def find_match_dirs(root: str) -> List[str]:
    out: List[str] = []
    for path in glob.glob(os.path.join(root, "**", "support_analysis.jsonl"), recursive=True):
        out.append(os.path.dirname(path))
    for path in glob.glob(os.path.join(root, "**", "match_meta.jsonl"), recursive=True):
        d = os.path.dirname(path)
        if d not in out:
            out.append(d)
    return sorted(set(out))


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) else None


def _pct(xs: List[float], p: float) -> Optional[float]:
    if not xs:
        return None
    s = sorted(xs)
    i = int(round((p / 100.0) * (len(s) - 1)))
    return s[max(0, min(len(s) - 1, i))]


def carrier_buckets(xs: List[float]) -> Dict[str, int]:
    b = {"<0": 0, "0-<10": 0, "10-<15": 0, "15-<18": 0, "18-<20": 0, ">=20": 0}
    for x in xs:
        if x < 0:
            b["<0"] += 1
        elif x < 10:
            b["0-<10"] += 1
        elif x < 15:
            b["10-<15"] += 1
        elif x < 18:
            b["15-<18"] += 1
        elif x < 20:
            b["18-<20"] += 1
        else:
            b[">=20"] += 1
    return b


def longest_consecutive_snapshot_pred(rows: List[Dict[str, Any]], pred) -> int:
    best = cur = 0
    for o in sorted(rows, key=lambda r: int(r.get("cycle") or 0)):
        if pred(o):
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def read_runtime_flags(match_dir: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "settings_file_meta": None,
        "v22_meta": None,
        "carrier_min_x_meta": None,
        "pocket_meta": None,
        "runtime_pv_v22": None,
        "runtime_hel_v22": None,
        "runtime_carrier_min_x": None,
        "runtime_log_actuation": None,
        "runtime_pocket": None,
        "teams_conf_runtime": None,
    }
    meta_path = os.path.join(match_dir, "match_meta.jsonl")
    for row in load_jsonl(meta_path):
        if row.get("type") == "match_meta":
            out["settings_file_meta"] = row.get("settings_file")
            out["v22_meta"] = row.get("use_advanced_offensive_support_v22")
            out["carrier_min_x_meta"] = row.get("advanced_support_v22_carrier_min_x")
            out["pocket_meta"] = row.get("advanced_support_v22_enable_reachable_pocket")
            out["team"] = row.get("team")
            out["opponent"] = row.get("opponent")
            out["side"] = row.get("side")
            break
    rs = os.path.join(match_dir, "runtime_settings")
    for name, key_v22, key_log, key_pocket, key_minx in [
        ("pimentao_verde.json", "runtime_pv_v22", "runtime_log_actuation", "runtime_pocket", "runtime_carrier_min_x"),
        ("helios2025.json", "runtime_hel_v22", None, None, None),
    ]:
        path = os.path.join(rs, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        off = data.get("OffensiveMove") or {}
        ga = data.get("GameAnalysis") or {}
        out[key_v22] = off.get("UseAdvancedOffensiveSupportV22")
        if key_log:
            out[key_log] = ga.get("LogAdvancedSupportActuation")
        if key_pocket:
            out[key_pocket] = off.get("AdvancedSupportV22EnableReachablePocket")
        if key_minx:
            out[key_minx] = off.get("AdvancedSupportV22CarrierMinX")
    tc = os.path.join(rs, "teams.conf")
    if os.path.isfile(tc):
        with open(tc, encoding="utf-8") as f:
            out["teams_conf_runtime"] = json.load(f)
    return out


def analyze_match(match_dir: str, carrier_min_x: Optional[float] = None) -> Dict[str, Any]:
    flags = read_runtime_flags(match_dir)
    min_x = carrier_min_x
    if min_x is None:
        for cand in (flags.get("carrier_min_x_meta"), flags.get("runtime_carrier_min_x"), 18.0):
            if isinstance(cand, (int, float)):
                min_x = float(cand)
                break
    assert min_x is not None

    cycle_rows = load_jsonl(os.path.join(match_dir, "cycle_snapshot.jsonl"))
    support_rows = load_jsonl(os.path.join(match_dir, "support_analysis.jsonl"))

    types = Counter(r.get("type") for r in support_rows)
    context = [r for r in support_rows if r.get("type") == "offensive_support_snapshot"]
    eval_attempts = [
        r
        for r in support_rows
        if r.get("type") in ("advanced_offensive_support", "advanced_offensive_support_summary")
    ]
    actuation = [r for r in support_rows if r.get("type") == "advanced_support_actuation"]
    adv = [r for r in support_rows if r.get("type") == "advanced_offensive_support"]

    cycles = [int(r["cycle"]) for r in cycle_rows if isinstance(r.get("cycle"), int)]
    play_on_snaps = sum(1 for r in cycle_rows if r.get("play_mode") == "play_on")
    ball_valid = sum(
        1
        for r in cycle_rows
        if isinstance((r.get("ball_pos") or {}).get("x"), (int, float))
    )

    carrier_xs: List[float] = []
    carrier_by_unum: Counter[int] = Counter()
    poss_reasons: Counter[str] = Counter()
    for r in context:
        poss_reasons[str(r.get("likely_possession_reason") or "unknown")] += 1
        unum = r.get("ball_carrier_unum")
        if isinstance(unum, int):
            carrier_by_unum[unum] += 1
        x = _num((r.get("ball_carrier_pos") or {}).get("x"))
        if x is not None:
            carrier_xs.append(x)

    skip_reasons = Counter(
        str(r.get("skip_reason"))
        for r in adv
        if r.get("skip_reason")
    )
    assignments_created = sum(1 for r in adv if r.get("assignment_created"))
    assignments_created += sum(1 for r in actuation if r.get("assignment_created"))
    # unique assignment ids from actuation
    assign_ids = {
        r.get("assignment_id")
        for r in actuation
        if isinstance(r.get("assignment_id"), str)
    }
    active_cycles = sum(
        1
        for r in actuation
        if r.get("selected_movement_module") != "release_before_next_module"
    )
    releases = sum(
        1
        for r in actuation
        if r.get("selected_movement_module") == "release_before_next_module"
    ) + sum(1 for r in adv if r.get("assignment_released"))

    # Gate reconstruction from code (v22CarrierAdvancedOrProgressing):
    #   if carrier_x <= CarrierMinX → fail carrier_not_advanced
    # Pre-trigger skips are NOT logged as advanced_offensive_support.
    # Count *observable* context snapshots that would fail/pass the gate.
    gate_obs = {
        "context_snapshots_with_carrier": len(carrier_xs),
        "would_fail_carrier_not_advanced": sum(1 for x in carrier_xs if x <= min_x),
        "would_pass_carrier_min_x_strict": sum(1 for x in carrier_xs if x > min_x),
        "carrier_min_x_effective": min_x,
        "note": (
            "Exact per-cycle gate evaluation counts are not in the trace: "
            "v22AnalyzeContext returns early with skip_reason but "
            "v22LogSupportEvent only runs when result.candidate==true. "
            "These counts reconstruct the carrier_not_advanced gate from "
            "offensive_support_snapshot carrier positions + runtime CarrierMinX."
        ),
    }

    max_cycle = max(cycles) if cycles else 0
    est_play_on = int(round(play_on_snaps / len(cycle_rows) * max_cycle)) if cycle_rows else 0

    return {
        "match_dir": match_dir,
        "match_id": os.path.basename(match_dir),
        "flags": flags,
        "carrier_min_x_effective": min_x,
        "A_context_snapshots": len(context),
        "B_eval_events": len(eval_attempts),
        "C_carriers_detected": len(carrier_xs),
        "D_active_assignment_cycles": active_cycles,
        "E_actuation_events": len(actuation),
        "support_types": dict(types),
        "cycle_snapshot_count": len(cycle_rows),
        "cycle_min": min(cycles) if cycles else None,
        "cycle_max": max_cycle,
        "cycle_play_on_snapshots": play_on_snaps,
        "cycle_ball_valid": ball_valid,
        "est_play_on_cycles": est_play_on,
        "carrier_by_unum": dict(carrier_by_unum),
        "possession_reasons": dict(poss_reasons),
        "carrier_x_stats": {
            "n": len(carrier_xs),
            "min": min(carrier_xs) if carrier_xs else None,
            "mean": statistics.mean(carrier_xs) if carrier_xs else None,
            "median": statistics.median(carrier_xs) if carrier_xs else None,
            "p75": _pct(carrier_xs, 75),
            "p90": _pct(carrier_xs, 90),
            "max": max(carrier_xs) if carrier_xs else None,
            "buckets": carrier_buckets(carrier_xs),
            "ge10": sum(1 for x in carrier_xs if x >= 10),
            "ge15": sum(1 for x in carrier_xs if x >= 15),
            "ge18": sum(1 for x in carrier_xs if x >= 18),
            "gt_min_x": sum(1 for x in carrier_xs if x > min_x),
            "ge_min_x": sum(1 for x in carrier_xs if x >= min_x),
        },
        "longest_possession_snapshot_streak": longest_consecutive_snapshot_pred(
            context, lambda o: True
        ),
        "longest_carrier_x_ge10_streak": longest_consecutive_snapshot_pred(
            context,
            lambda o: (_num((o.get("ball_carrier_pos") or {}).get("x")) or -1e9) >= 10,
        ),
        "longest_carrier_x_ge15_streak": longest_consecutive_snapshot_pred(
            context,
            lambda o: (_num((o.get("ball_carrier_pos") or {}).get("x")) or -1e9) >= 15,
        ),
        "longest_carrier_x_ge18_streak": longest_consecutive_snapshot_pred(
            context,
            lambda o: (_num((o.get("ball_carrier_pos") or {}).get("x")) or -1e9) >= 18,
        ),
        "skip_reasons_exact": dict(skip_reasons),
        "gate_reconstruction": gate_obs,
        "assignments_created": assignments_created,
        "unique_assignment_ids": len(assign_ids),
        "releases": releases,
        "exposure_class": classify_exposure(
            carrier_xs, min_x, assignments_created, active_cycles, releases, skip_reasons
        ),
    }


def classify_exposure(
    carrier_xs: List[float],
    min_x: float,
    assignments_created: int,
    active_cycles: int,
    releases: int,
    skip_reasons: Counter,
) -> str:
    if assignments_created > 0 or active_cycles > 0:
        if releases > 0:
            return "assignment_released"
        if active_cycles > 0:
            return "assignment_active"
        return "assignment_created"
    if any(x > min_x for x in carrier_xs) or skip_reasons:
        return "exposed_but_rejected"
    if carrier_xs:
        return "no_exposure"  # possession seen but never past CarrierMinX
    return "no_exposure"


def validate_match_infrastructure(match_dir: str) -> Tuple[bool, List[str]]:
    """Smoke validity: build/logs/config/parser — NOT assignment presence."""
    errors: List[str] = []
    if not os.path.isdir(match_dir):
        return False, ["match_dir_missing"]
    if not os.path.isfile(os.path.join(match_dir, "match_meta.jsonl")):
        errors.append("missing_match_meta")
    if not os.path.isfile(os.path.join(match_dir, "support_analysis.jsonl")):
        errors.append("missing_support_analysis")
    if not os.path.isfile(os.path.join(match_dir, "cycle_snapshot.jsonl")):
        errors.append("missing_cycle_snapshot")
    flags = read_runtime_flags(match_dir)
    if flags.get("v22_meta") is not True and flags.get("runtime_pv_v22") is not True:
        errors.append("v22_not_enabled_in_runtime")
    if flags.get("runtime_log_actuation") is not True:
        # also accept if only helios override matters — both should be patched
        hel_path = os.path.join(match_dir, "runtime_settings", "helios2025.json")
        if os.path.isfile(hel_path):
            with open(hel_path, encoding="utf-8") as f:
                hel = json.load(f)
            if not (hel.get("GameAnalysis") or {}).get("LogAdvancedSupportActuation"):
                errors.append("log_actuation_not_enabled")
        else:
            errors.append("log_actuation_not_enabled")
    if flags.get("runtime_carrier_min_x") not in (18, 18.0) and flags.get("carrier_min_x_meta") not in (
        18,
        18.0,
    ):
        # not an error if present with other value — record only if missing
        if flags.get("runtime_carrier_min_x") is None and flags.get("carrier_min_x_meta") is None:
            errors.append("carrier_min_x_missing")
    tc = flags.get("teams_conf_runtime") or {}
    if tc.get("Rinobot-Team") not in (
        "data/settings/pimentao_verde.json",
        "data/settings/pimentao_verde_actuation_sanity.json",
    ):
        if "pimentao_verde" not in str(tc.get("Rinobot-Team") or ""):
            errors.append(f"teams_conf_runtime_wrong:{tc.get('Rinobot-Team')}")
    # analyzer readability
    try:
        analyze_match(match_dir)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"analyzer_failed:{exc}")
    return (len(errors) == 0), errors


def aggregate(matches: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    matches = list(matches)
    def sum_key(k: str) -> int:
        return sum(int(m.get(k) or 0) for m in matches)

    def sum_carrier(stat: str) -> int:
        return sum(int((m.get("carrier_x_stats") or {}).get(stat) or 0) for m in matches)

    return {
        "n_matches": len(matches),
        "PlayOn_est_cycles": sum_key("est_play_on_cycles"),
        "A_context_snapshots": sum_key("A_context_snapshots"),
        "C_carriers_detected": sum_key("C_carriers_detected"),
        "carrier_x_ge10": sum_carrier("ge10"),
        "carrier_x_ge15": sum_carrier("ge15"),
        "carrier_x_ge18": sum_carrier("ge18"),
        "carrier_x_gt_min_x": sum_carrier("gt_min_x"),
        "B_eval_events": sum_key("B_eval_events"),
        "assignments_created": sum_key("assignments_created"),
        "unique_assignment_ids": sum_key("unique_assignment_ids"),
        "D_active_assignment_cycles": sum_key("D_active_assignment_cycles"),
        "releases": sum_key("releases"),
        "per_match": matches,
    }


def print_report(agg: Dict[str, Any]) -> None:
    print("=== ADVANCED SUPPORT EXPOSURE ===")
    print(f"matches={agg['n_matches']}")
    rows = [
        ("Ciclos PlayOn (est.)", "PlayOn_est_cycles"),
        ("Posses/context snapshots (A)", "A_context_snapshots"),
        ("Carriers detectados (C)", "C_carriers_detected"),
        ("Carrier x >=10", "carrier_x_ge10"),
        ("Carrier x >=15", "carrier_x_ge15"),
        ("Carrier x >=18", "carrier_x_ge18"),
        ("Carrier x > CarrierMinX", "carrier_x_gt_min_x"),
        ("Tentativas/eval events (B)", "B_eval_events"),
        ("Assignments criados", "assignments_created"),
        ("Ciclos activos (D)", "D_active_assignment_cycles"),
        ("Releases", "releases"),
    ]
    print("| Métrica | Total | Por partida |")
    print("|---|---:|---|")
    for label, key in rows:
        total = agg[key]
        per = ", ".join(str(m.get(key) if key in m else (m.get("carrier_x_stats") or {}).get(key.replace("carrier_x_", ""), m.get(key))) for m in agg["per_match"])
        # cleaner per-match
        per_vals = []
        for m in agg["per_match"]:
            if key.startswith("carrier_x_"):
                sk = key.replace("carrier_x_", "")
                if sk == "gt_min_x":
                    per_vals.append(str((m.get("carrier_x_stats") or {}).get("gt_min_x", 0)))
                else:
                    per_vals.append(str((m.get("carrier_x_stats") or {}).get(sk, 0)))
            elif key == "PlayOn_est_cycles":
                per_vals.append(str(m.get("est_play_on_cycles", 0)))
            else:
                per_vals.append(str(m.get(key, 0)))
        print(f"| {label} | {total} | {', '.join(per_vals)} |")

    for m in agg["per_match"]:
        print(f"\n--- {m['match_id']} class={m['exposure_class']} ---")
        st = m["carrier_x_stats"]
        print(f"  carrier_x stats: {st}")
        print(f"  by_unum: {m['carrier_by_unum']}")
        print(f"  skip_reasons_exact: {m['skip_reasons_exact']}")
        print(f"  gate_reconstruction: {m['gate_reconstruction']}")
        print(f"  flags: V22_meta={m['flags'].get('v22_meta')} minX={m['carrier_min_x_effective']} "
              f"pocket={m['flags'].get('pocket_meta')} logAct={m['flags'].get('runtime_log_actuation')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json-out", default="")
    ap.add_argument("--validate-only", action="store_true")
    args = ap.parse_args()
    match_dirs = find_match_dirs(args.root)
    if args.validate_only:
        ok_all = True
        for md in match_dirs:
            ok, errs = validate_match_infrastructure(md)
            print(f"VALIDATE {md}: {'OK' if ok else 'FAIL'} {errs}")
            ok_all = ok_all and ok
        return 0 if ok_all and match_dirs else 1
    reports = [analyze_match(md) for md in match_dirs]
    agg = aggregate(reports)
    print_report(agg)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(agg, f, indent=2)
            f.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
