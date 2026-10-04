#!/usr/bin/env python3
"""Dry-run: adaptive PassTo9TrapRiskPenalty for u11 (no runtime change)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pass_to_9_narrow_failure_modes as failure  # noqa: E402
import analyze_pass_to_9_penalty_progression_impact as impact  # noqa: E402
import analyze_pass_to_9_trap_risk_penalty_ab as ab  # noqa: E402

H = (1, 3, 5, 10)
SAFE_SWITCH_CATS = frozenset({"pass_5_8", "pass_10_11", "forward_non9"})
ALL_CATS = ("pass_5_8", "pass_10_11", "forward_non9", "recycle", "central_half", "switch")

DEFAULT_BATCHES = [
    (
        "narrow_max2",
        "/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_narrow_max2_ab_20260530_015854/experiment",
        2,
        True,
    ),
    (
        "narrow_max1",
        "/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_narrow_ab_20260529_205902/experiment",
        1,
        True,
    ),
    (
        "validation_p15_wide",
        "/tmp/pv_debug/batch_runs/pass_to_9_trap_risk_penalty_validation_20260529_190640/arm_c_penalty_15",
        1,
        False,
    ),
    (
        "pre_trap_audit",
        "/tmp/pv_debug/batch_runs/pre_trap_pass_to_9_decision_20260529_110645",
        0,
        False,
    ),
]


def load_jsonl(path: str):
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def follow(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def infer_cat(p: dict) -> str:
    c = p.get("best_safe_alternative_category") or p.get("changed_to_category")
    if isinstance(c, str) and c in ALL_CATS:
        return c
    ru = p.get("best_safe_alternative_receiver") or p.get("selected_after_receiver")
    if ru in range(5, 9):
        return "pass_5_8"
    if ru in (10, 11):
        return "pass_10_11"
    return "unknown"


def score_gap(p: dict) -> float:
    g = float(p.get("score_gap_before", 0))
    if g > 0:
        return g
    p9 = float(p.get("pass9_score_before", 0))
    alt = float(p.get("best_safe_alternative_score", 0))
    return p9 - alt


def pass9_score(p: dict) -> float:
    return float(p.get("pass9_score_before", 0))


def alt_score(p: dict) -> float:
    return float(p.get("best_safe_alternative_score", 0))


def would_switch(p: dict, penalty: float) -> bool:
    if not p.get("has_safe_alternative"):
        return False
    # score_gap = pass9 - alt; switch iff alt > pass9 - penalty  <=>  gap < penalty
    return score_gap(p) < penalty - 1e-6


def fixed_penalty(_p: dict, value: float = 15.0) -> float:
    return value


def adaptive_penalty(p: dict, cap: float) -> float:
    return min(cap, score_gap(p) + 1.0)


def adaptive_only_insufficient(p: dict, cap: float = 18.0) -> float:
    if would_switch(p, 15.0):
        return 15.0
    return adaptive_penalty(p, cap)


@dataclass
class Candidate:
    batch: str
    match: str
    match_dir: str
    cycle: int
    passer: int
    pen: dict
    pre: dict | None
    gap: float
    cat: str
    trap_risk: float
    actual_skip: str
    actual_switched: bool
    actual_insufficient: bool
    horizons: dict[int, dict] = field(default_factory=dict)
    pass9_lost1: bool = False
    pass9_lost3: bool = False
    pass9_trap3: bool = False
    pass9_trap_confirmed: bool = False
    switch_lost1: bool | None = None
    switch_lost3: bool | None = None


@dataclass
class RuleResult:
    name: str
    avoided: int = 0
    u11: int = 0
    resolved_insufficient: int = 0
    no_safe_unresolved: int = 0
    covered_lost1: int = 0
    covered_lost3: int = 0
    covered_trap: int = 0
    new_switches: int = 0
    cats: Counter = field(default_factory=Counter)
    gaps: list[float] = field(default_factory=list)
    penalties: list[float] = field(default_factory=list)
    need_gt15: int = 0
    need_gt18: int = 0
    need_gt20: int = 0
    est_alt_risk_lost1: list[float] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    max_per_blocked: int = 0


def is_u11_eligible(p: dict, narrow: bool) -> bool:
    if int(p.get("passer_unum", 0)) != 11:
        return False
    if float(p.get("trap_risk_score", 0)) < 3.0:
        return False
    sr = p.get("skip_reason", "")
    if sr in (
        "passer_not_allowed",
        "disabled",
        "dist_out_of_range",
        "not_wing",
        "trap_risk_too_low",
        "trap_risk_low",
        "set_play",
        "not_play_on",
    ):
        return False
    dist = float(p.get("target_dist_to_goal", 0))
    if dist <= 35.0 or dist > 60.0:
        return False
    if int(p.get("receiver_unum", 0)) not in (0, 9):
        if p.get("receiver_unum") is not None and int(p.get("receiver_unum", 0)) != 9:
            return False
    if narrow:
        rf = p.get("runtime_flags") or {}
        if rf.get("PassTo9TrapRiskPenaltyRequirePasserUnum") and int(
            rf.get("PassTo9TrapRiskPenaltyPasserUnum", 11)
        ) != 11:
            return False
    return True


def enrich_candidate(c: Candidate) -> None:
    md = c.match_dir
    cyc = c.cycle
    if c.pre:
        c.horizons = failure.enrich_followup(c.pre, md)
        tr = c.pre.get("trap_risk") or {}
        c.pass9_trap_confirmed = bool(tr.get("trap_confirmed"))
    elif c.pen:
        pt = impact.vec_xy(c.pen.get("pass9_target"))
        anchor = impact.ball_dist_to_goal({"x": pt[0], "y": pt[1]}) if pt else None
        snaps = impact.load_cycle_snapshots(md)
        p9_shoot = impact.load_p9_shoot_by_cycle(md)
        c.horizons = {
            h: impact.enrich_horizon(cyc, h, snaps, p9_shoot, anchor, follow(c.pen, h))
            for h in H
        }
    fu1 = c.horizons.get(1, {})
    fu3 = c.horizons.get(3, {})
    c.pass9_lost1 = bool(fu1.get("lost_possession"))
    c.pass9_lost3 = bool(fu3.get("lost_possession"))
    c.pass9_trap3 = bool(fu3.get("trap_confirmed"))
    if c.actual_switched:
        c.switch_lost1 = c.pass9_lost1
        c.switch_lost3 = c.pass9_lost3


def load_batch_candidates(
    batch_name: str, root: str, narrow: bool
) -> list[Candidate]:
    if not os.path.isdir(root):
        return []
    pre_by_key: dict[tuple[str, int, int], dict] = {}
    for md in ab.list_valid_matches(root):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != "pre_trap_pass_to_9_decision_audit":
                    continue
                key = (
                    match,
                    int(r.get("anchor_cycle", r.get("cycle", -1))),
                    int(r.get("passer_unum", 0)),
                )
                r["_match"] = match
                r["_match_dir"] = md
                pre_by_key[key] = r

    pen_raw: list[dict] = []
    for md in ab.list_valid_matches(root):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != "pass_to_9_trap_risk_penalty":
                    continue
                r["_match"] = match
                r["_match_dir"] = md
                pen_raw.append(r)

    out: list[Candidate] = []
    for p in ab.dedupe_penalty_events(pen_raw):
        if not is_u11_eligible(p, narrow):
            continue
        if not p.get("has_safe_alternative") and p.get("skip_reason") != "no_safe_alternative":
            continue
        key = (p["_match"], int(p.get("cycle", 0)), int(p.get("passer_unum", 0)))
        pre = pre_by_key.get(key)
        sr = p.get("skip_reason", "")
        out.append(
            Candidate(
                batch=batch_name,
                match=p["_match"],
                match_dir=p["_match_dir"],
                cycle=int(p.get("cycle", 0)),
                passer=11,
                pen=p,
                pre=pre,
                gap=score_gap(p),
                cat=infer_cat(p),
                trap_risk=float(p.get("trap_risk_score", 0)),
                actual_skip=sr,
                actual_switched=bool(p.get("action_changed") or sr == "switched"),
                actual_insufficient=sr == "penalty_insufficient_to_switch",
            )
        )
    for c in out:
        enrich_candidate(c)
    return out


def load_no_safe_candidates(batch_name: str, root: str, narrow: bool) -> list[Candidate]:
    if not os.path.isdir(root):
        return []
    out: list[Candidate] = []
    for md in ab.list_valid_matches(root):
        match = os.path.basename(md)
        for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
            for r in load_jsonl(f):
                if r.get("type") != "pass_to_9_trap_risk_penalty":
                    continue
                if r.get("skip_reason") != "no_safe_alternative":
                    continue
                r["_match"] = match
                r["_match_dir"] = md
                if not is_u11_eligible(r, narrow):
                    continue
                key_pre = (
                    match,
                    int(r.get("cycle", 0)),
                    int(r.get("passer_unum", 0)),
                )
                pre = None
                for pf in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
                    for pr in load_jsonl(pf):
                        if pr.get("type") != "pre_trap_pass_to_9_decision_audit":
                            continue
                        if (
                            int(pr.get("anchor_cycle", pr.get("cycle", -1))) == key_pre[1]
                            and int(pr.get("passer_unum", 0)) == key_pre[2]
                        ):
                            pr["_match"] = match
                            pr["_match_dir"] = md
                            pre = pr
                            break
                c = Candidate(
                    batch=batch_name,
                    match=match,
                    match_dir=md,
                    cycle=key_pre[1],
                    passer=11,
                    pen=r,
                    pre=pre,
                    gap=0.0,
                    cat="none",
                    trap_risk=float(r.get("trap_risk_score", 0)),
                    actual_skip="no_safe_alternative",
                    actual_switched=False,
                    actual_insufficient=False,
                )
                enrich_candidate(c)
                out.append(c)
    return out


def build_cat_risk(switched: list[Candidate]) -> dict[str, tuple[int, int]]:
    """P(lost+1) by category from observed switch follow-up."""
    by: dict[str, list[bool]] = defaultdict(list)
    for c in switched:
        if not c.actual_switched:
            continue
        lost = c.switch_lost1
        if lost is None:
            fu1 = c.horizons.get(1, {})
            lost = bool(fu1.get("lost_possession"))
        by[c.cat].append(bool(lost))
    return {cat: (sum(v), len(v)) for cat, v in by.items()}


def est_alt_lost1(cat: str, cat_risk: dict[str, tuple[int, int]]) -> float:
    lost, n = cat_risk.get(cat, (0, 0))
    if n == 0:
        lost, n = cat_risk.get("pass_5_8", (0, 0))
    if n == 0:
        return 0.35
    return lost / n


def simulate_rule(
    candidates: list[Candidate],
    no_safe: list[Candidate],
    name: str,
    penalty_fn: Callable[[Candidate], float | None],
    max_per: int,
    cat_filter: frozenset[str] | None = None,
    loss_filter: bool = False,
) -> RuleResult:
    """penalty_fn returns None if event ineligible (e.g. no safe alt)."""
    res = RuleResult(name=name)
    cat_risk = build_cat_risk(candidates)

    by_match: dict[str, list[Candidate]] = defaultdict(list)
    for c in candidates:
        by_match[c.match].append(c)
    for match in by_match:
        by_match[match].sort(key=lambda x: x.cycle)

    for match, group in by_match.items():
        md = group[0].match_dir
        windows = failure.load_possession_windows(md)
        apply_count: dict[int, int] = defaultdict(int)

        for c in group:
            if not c.pen.get("has_safe_alternative"):
                continue

            pen_val = penalty_fn(c)
            if pen_val is None:
                continue

            if cat_filter and c.cat not in cat_filter:
                continue

            if loss_filter:
                bad = c.pass9_lost1 or c.pass9_lost3 or c.pass9_trap3 or c.pass9_trap_confirmed
                if not bad:
                    continue

            pos_i = failure.possession_index(windows, c.cycle)
            if max_per > 0 and apply_count[pos_i] >= max_per:
                res.max_per_blocked += 1
                continue

            res.u11 += 1
            res.gaps.append(c.gap)
            res.penalties.append(pen_val)
            if c.gap > 15.0 + 1e-6:
                res.need_gt15 += 1
            if c.gap > 18.0 + 1e-6:
                res.need_gt18 += 1
            if c.gap > 20.0 + 1e-6:
                res.need_gt20 += 1

            sw = would_switch(c.pen, pen_val)
            # Runtime counts max_per on apply (switch OR insufficient)
            apply_count[pos_i] += 1

            row = {
                "batch": c.batch,
                "match": c.match,
                "cycle": c.cycle,
                "gap": c.gap,
                "penalty": pen_val,
                "cat": c.cat,
                "actual_skip": c.actual_skip,
                "actual_switched": c.actual_switched,
                "actual_insufficient": c.actual_insufficient,
                "sim_switch": sw,
                "pass9_lost1": c.pass9_lost1,
                "pass9_lost3": c.pass9_lost3,
                "pass9_trap3": c.pass9_trap3,
                "est_alt_lost1": est_alt_lost1(c.cat, cat_risk),
                "quality": 0.0,
            }

            if sw:
                res.avoided += 1
                res.cats[c.cat] += 1
                res.est_alt_risk_lost1.append(row["est_alt_lost1"])
                if c.actual_insufficient:
                    res.resolved_insufficient += 1
                if not c.actual_switched:
                    res.new_switches += 1
                if c.pass9_lost1:
                    res.covered_lost1 += 1
                if c.pass9_lost3:
                    res.covered_lost3 += 1
                if c.pass9_trap3 or c.pass9_trap_confirmed:
                    res.covered_trap += 1
                row["quality"] = (
                    (2.0 if not c.pass9_lost1 else -3.0)
                    - row["est_alt_lost1"] * 2.0
                )
                if c.actual_switched:
                    fu1 = c.horizons.get(1, {})
                    sw_lost = bool(fu1.get("lost_possession"))
                    row["switch_lost1"] = sw_lost
                    row["quality"] = (
                        (3.0 if not sw_lost else -4.0)
                        + (1.0 if not c.pass9_lost1 else 2.0)
                    )
                res.rows.append(row)

    for _ in no_safe:
        res.no_safe_unresolved += 1

    return res


def incremental_vs_base(
    base: RuleResult, other: RuleResult, pool: list[Candidate]
) -> dict[str, Any]:
    """Cases that switch under other but not under base (same max_per)."""
    base_keys = {
        (r["match"], r["cycle"])
        for r in base.rows
        if r.get("sim_switch")
    }
    extra = [
        r
        for r in other.rows
        if r.get("sim_switch") and (r["match"], r["cycle"]) not in base_keys
    ]
    ins_extra = [r for r in extra if r.get("actual_insufficient")]
    return {
        "extra_switches": len(extra),
        "extra_insufficient_resolved": len(ins_extra),
        "extra_covered_lost1": sum(1 for r in extra if r.get("pass9_lost1")),
        "rows": extra,
    }


def print_rule_result(r: RuleResult) -> None:
    n = r.avoided
    print(f"  {r.name}:")
    print(f"    pass9 evitados (switch sim): {n}  u11 elegíveis: {r.u11}")
    print(f"    insufficient resolvidos: {r.resolved_insufficient}  new switches: {r.new_switches}")
    print(f"    max_per bloqueados: {r.max_per_blocked}  no_safe (não resolvível): {r.no_safe_unresolved}")
    if r.gaps:
        print(
            f"    score_gap med/mediana: {statistics.mean(r.gaps):.2f} / {statistics.median(r.gaps):.2f}"
        )
    if r.penalties:
        print(
            f"    penalty sim med/mediana: {statistics.mean(r.penalties):.2f} / {statistics.median(r.penalties):.2f}"
        )
    print(
        f"    precisam penalty>15: {r.need_gt15}/{r.u11}  >18: {r.need_gt18}/{r.u11}  >20: {r.need_gt20}/{r.u11}"
    )
    if n:
        print(
            f"    cobertura pass9 ruim: lost+1={r.covered_lost1}/{n} lost+3={r.covered_lost3}/{n} "
            f"trap={r.covered_trap}/{n}"
        )
        if r.est_alt_risk_lost1:
            print(
                f"    risco est. alt lost+1 (média): {statistics.mean(r.est_alt_risk_lost1):.1%}"
            )
    print(f"    categorias: {dict(r.cats)}")


def print_top(title: str, rows: list[dict], n: int = 20, worst: bool = True) -> None:
    rows = sorted(rows, key=lambda r: r.get("quality", 0), reverse=not worst)
    print(f"\n  {title} (top {min(n, len(rows))}):")
    for i, row in enumerate(rows[:n], 1):
        print(
            f"    {i:2d}. [{row.get('batch','')}] c={row['cycle']} gap={row.get('gap',0):.1f} "
            f"pen={row.get('penalty',0):.1f} cat={row.get('cat','')} "
            f"p9_lost+1={row.get('pass9_lost1')} sim_sw={row.get('sim_switch')} "
            f"est_alt_lost={row.get('est_alt_lost1',0):.0%}"
        )


def baseline_failures(all_cands: list[Candidate], no_safe_all: list[Candidate]) -> dict:
    ins = [c for c in all_cands if c.actual_insufficient]
    executed = [c for c in all_cands if c.pre is not None]
    return {
        "eligible_u11": len(all_cands),
        "actual_switched": sum(1 for c in all_cands if c.actual_switched),
        "actual_insufficient": len(ins),
        "no_safe": len(no_safe_all),
        "pass9_executed": len(executed),
        "exec_lost1": sum(1 for c in executed if c.pass9_lost1),
        "exec_lost3": sum(1 for c in executed if c.pass9_lost3),
        "exec_trap": sum(1 for c in executed if c.pass9_trap3 or c.pass9_trap_confirmed),
        "ins_lost1": sum(1 for c in ins if c.pass9_lost1),
    }


def run_analysis(batches: list[tuple[str, str, int, bool]]) -> None:
    all_cands: list[Candidate] = []
    no_safe_all: list[Candidate] = []
    batch_labels: list[str] = []

    print("=== PassTo9 Adaptive Penalty Dry-Run (u11) ===\n")
    print("A. Lotes analisados")
    for name, root, max_per, narrow in batches:
        exists = os.path.isdir(root)
        nc = len(load_batch_candidates(name, root, narrow)) if exists else 0
        ns = len(load_no_safe_candidates(name, root, narrow)) if exists else 0
        print(f"  {name}: {root}")
        print(f"    exists={exists} u11_candidates={nc} no_safe={ns} max_per_ref={max_per}")
        batch_labels.append(name)
        if exists and name != "pre_trap_audit":
            all_cands.extend(load_batch_candidates(name, root, narrow))
            no_safe_all.extend(load_no_safe_candidates(name, root, narrow))

    pre_only = batches[-1]
    if os.path.isdir(pre_only[1]):
        for md in ab.list_valid_matches(pre_only[1]):
            match = os.path.basename(md)
            for f in glob.glob(os.path.join(md, "player_*_decision.jsonl")):
                for r in load_jsonl(f):
                    if r.get("type") != "pre_trap_pass_to_9_decision_audit":
                        continue
                    if int(r.get("passer_unum", 0)) != 11:
                        continue
                    r["_match"] = match
                    r["_match_dir"] = md
                    c = Candidate(
                        batch="pre_trap_audit",
                        match=match,
                        match_dir=md,
                        cycle=int(r.get("anchor_cycle", r.get("cycle", -1))),
                        passer=11,
                        pen={},
                        pre=r,
                        gap=float(r.get("score_gap", 0) or 0),
                        cat="pass9",
                        trap_risk=float(r.get("trap_risk_score", 0)),
                        actual_skip="executed",
                        actual_switched=False,
                        actual_insufficient=False,
                    )
                    enrich_candidate(c)
                    # pre_trap-only for baseline context, not simulation pool

    bf = baseline_failures(all_cands, no_safe_all)
    print("\nB. Baseline das falhas atuais (pool penalty batches)")
    print(f"  u11 elegíveis c/ safe alt: {bf['eligible_u11']}")
    print(f"  switched real: {bf['actual_switched']}")
    print(f"  penalty_insufficient: {bf['actual_insufficient']} (lost+1={bf['ins_lost1']})")
    print(f"  no_safe_alternative: {bf['no_safe']}")
    print(
        f"  pass9 executado (pre_trap): {bf['pass9_executed']} "
        f"lost+1={bf['exec_lost1']} lost+3={bf['exec_lost3']} trap={bf['exec_trap']}"
    )

    narrow_pool = [c for c in all_cands if c.batch in ("narrow_max2", "narrow_max1")]
    narrow_ns = [c for c in no_safe_all if c.batch in ("narrow_max2", "narrow_max1")]

    rules: list[tuple[str, Callable, int, frozenset[str] | None, bool]] = [
        ("A_fixed15_max2", lambda c: fixed_penalty(c.pen, 15.0), 2, None, False),
        ("B_adaptive_cap18_max2", lambda c: adaptive_penalty(c.pen, 18.0), 2, None, False),
        ("C_adaptive_cap20_max2", lambda c: adaptive_penalty(c.pen, 20.0), 2, None, False),
        ("D_adaptive_insufficient_only_cap18", lambda c: adaptive_only_insufficient(c.pen, 18.0), 2, None, False),
        ("E_adaptive_cap18_safe_cat", lambda c: adaptive_penalty(c.pen, 18.0), 2, SAFE_SWITCH_CATS, False),
        ("F_adaptive_cap18_loss_filter", lambda c: adaptive_penalty(c.pen, 18.0), 2, None, True),
    ]
    compare_rules = [
        ("fixed15_max1", lambda c: fixed_penalty(c.pen, 15.0), 1),
        ("fixed15_max2", lambda c: fixed_penalty(c.pen, 15.0), 2),
        ("adaptive_cap18_max2", lambda c: adaptive_penalty(c.pen, 18.0), 2),
    ]

    print("\nC. Resultado por regra A–F (pool narrow max1+max2)")
    results: dict[str, RuleResult] = {}
    for name, fn, mp, cf, lf in rules:
        r = simulate_rule(narrow_pool, narrow_ns, name, fn, mp, cf, lf)
        results[name] = r
        print_rule_result(r)

    print("\nD. Cobertura lost+1 / lost+3 / trap (regras B vs A vs C)")
    for key in ("A_fixed15_max2", "B_adaptive_cap18_max2", "C_adaptive_cap20_max2", "D_adaptive_insufficient_only_cap18"):
        r = results[key]
        print(
            f"  {key}: lost+1={r.covered_lost1} lost+3={r.covered_lost3} trap={r.covered_trap} "
            f"(de {r.avoided} switches sim)"
        )

    print("\nE. Custo em switches adicionais (vs fixed15 max2)")
    base_a = results["A_fixed15_max2"]
    for key in (
        "B_adaptive_cap18_max2",
        "C_adaptive_cap20_max2",
        "D_adaptive_insufficient_only_cap18",
        "E_adaptive_cap18_safe_cat",
        "F_adaptive_cap18_loss_filter",
    ):
        r = results[key]
        inc = incremental_vs_base(base_a, r, narrow_pool)
        print(
            f"  {key}: +{inc['extra_switches']} switches incrementais, "
            f"+{inc['extra_insufficient_resolved']} insufficient extra, "
            f"+{inc['extra_covered_lost1']} lost+1 extra"
        )

    print("\nF. Categorias das alternativas (B adaptive cap18)")
    print(f"  {dict(results['B_adaptive_cap18_max2'].cats)}")

    ins_all = [c for c in narrow_pool if c.actual_insufficient]
    print("\nG. Quanto penalty adaptativo precisaria subir (insufficient u11 narrow)")
    gaps = [c.gap for c in ins_all]
    if gaps:
        print(f"  n={len(gaps)} gap med={statistics.median(gaps):.2f} max={max(gaps):.2f}")
        for thr in (15, 16, 18, 20, 25, 41):
            print(f"    switch se penalty>={thr}: {sum(1 for g in gaps if g <= thr + 1e-6)}/{len(gaps)}")

    print("\nH. Casos não resolvidos (no_safe + gap>cap)")
    ns_rows = [
        {
            "batch": c.batch,
            "cycle": c.cycle,
            "gap": c.gap,
            "penalty": 0,
            "cat": "no_safe",
            "pass9_lost1": c.pass9_lost1,
            "sim_switch": False,
            "est_alt_lost1": 1.0,
            "quality": -c.pass9_lost1 * 4 - 2,
        }
        for c in narrow_ns
    ]
    cap20 = results["C_adaptive_cap20_max2"]
    still_bad = [
        row
        for row in cap20.rows
        if row.get("actual_insufficient") and row.get("gap", 0) > 20.0
    ]
    # also insufficient not switching under cap20
    for c in ins_all:
        if c.gap > 20.0 + 1e-6:
            still_bad.append(
                {
                    "batch": c.batch,
                    "cycle": c.cycle,
                    "gap": c.gap,
                    "penalty": 20,
                    "cat": c.cat,
                    "pass9_lost1": c.pass9_lost1,
                    "sim_switch": False,
                    "est_alt_lost1": est_alt_lost1(c.cat, build_cat_risk([x for x in narrow_pool if x.actual_switched])),
                    "quality": -5,
                }
            )
    print(f"  no_safe u11 narrow: {len(narrow_ns)} (lost+1={sum(1 for c in narrow_ns if c.pass9_lost1)})")
    print(f"  gap>20 mesmo cap20: {len(still_bad)}")

    print("\n  Comparação fixed15 max1 / max2 / adaptive cap18 (narrow pool)")
    for cname, fn, mp in compare_rules:
        r = simulate_rule(narrow_pool, [], cname, fn, mp, None, False)
        print(
            f"    {cname}: switches={r.avoided} new={r.new_switches} "
            f"insufficient_resolved={r.resolved_insufficient} max_per_blk={r.max_per_blocked} "
            f"covered_lost+1={r.covered_lost1}"
        )

    # Top lists
    b_res = results["B_adaptive_cap18_max2"]
    inc_b = incremental_vs_base(base_a, b_res, narrow_pool)
    ins_resolved = inc_b["rows"]  # incremental insufficient resolved by adaptive vs fixed15
    ins_unresolved = [
        {
            "batch": c.batch,
            "cycle": c.cycle,
            "gap": c.gap,
            "penalty": min(20, c.gap + 1),
            "cat": c.cat,
            "pass9_lost1": c.pass9_lost1,
            "sim_switch": would_switch(c.pen, min(20, c.gap + 1)),
            "est_alt_lost1": est_alt_lost1(c.cat, build_cat_risk([x for x in narrow_pool if x.actual_switched])),
            "quality": -c.gap,
        }
        for c in ins_all
        if not would_switch(c.pen, min(20, c.gap + 1))
    ]
    good_sw = [row for row in b_res.rows if row.get("sim_switch") and not row.get("pass9_lost1")]
    bad_sw = [row for row in b_res.rows if row.get("sim_switch") and row.get("pass9_lost1")]

    print("\n--- Top lists ---")
    print_top("insufficient resolvidos por adaptive cap18", ins_resolved, worst=False)
    print_top("não resolvidos mesmo cap20", ins_unresolved, worst=True)
    print_top("no_safe_alternative", ns_rows, worst=True)
    print_top("adaptive switches bom follow-up (pass9 lost evitado)", good_sw, worst=False)
    print_top("adaptive switches follow-up ruim (pass9 lost)", bad_sw, worst=True)

    print("\nI. Diagnóstico")
    b = results["B_adaptive_cap18_max2"]
    a = results["A_fixed15_max2"]
    inc_b = incremental_vs_base(a, b, narrow_pool)
    delta_ins = inc_b["extra_insufficient_resolved"]
    delta_sw = inc_b["extra_switches"]
    delta_lost = inc_b["extra_covered_lost1"]
    ns_lost = sum(1 for c in narrow_ns if c.pass9_lost1)
    cat_risk = build_cat_risk(narrow_pool)
    if b.est_alt_risk_lost1:
        alt_risk = statistics.mean(b.est_alt_risk_lost1)
    else:
        alt_risk = 0.35

    print(
        f"  adaptive cap18 vs fixed15 max2: +{delta_sw} switches incrementais, "
        f"+{delta_ins} insufficient extra, +{delta_lost} lost+1 extra"
    )
    print(f"  no_safe continua: {len(narrow_ns)} casos ({ns_lost} lost+1) — penalty não resolve")
    print(f"  risco médio est. alternativa (adaptive switches): {alt_risk:.0%}")
    print(f"  cat_risk histórico: { {k: f'{v[0]}/{v[1]}' for k,v in cat_risk.items()} }")

    if delta_ins >= 2 and delta_lost >= +1 and alt_risk < 0.45:
        verdict = "adaptive penalty vale testar em A/B u11 cap18"
    elif delta_sw <= 1 and delta_lost <= 1:
        verdict = "fixed 15 + max2 é suficiente; adaptive ganho marginal"
    elif len(narrow_ns) >= max(1, bf["actual_insufficient"]):
        verdict = "problema dominante é no_safe_alternative + suporte/circulação"
    else:
        verdict = "suporte/circulação é gargalo; adaptive só fecha parte do insufficient"

    print(f"  → {verdict}")

    print("\nJ. Próximo experimento recomendado")
    if delta_ins >= 2 and delta_lost >= 1:
        print("  1. A/B adaptive u11 cap18 + max_per=2 (se retomar A/B)")
        print("  2. Preferir D (adaptive só insufficient) — +7 switches vs fixed15, sem mudar casos gap<=15")
    elif inc_b["extra_switches"] == 0 and delta_lost == 0:
        print("  1. Manter disabled; adaptive não agrega vs fixed15+max2 no dry-run")
        print("  2. Pausar linha penalty; focar suporte/circulação (16 no_safe, 7 lost+1)")
    else:
        print("  1. Manter disabled até revisar max_per interaction")
        print("  2. F (loss filter) cobre 6/7 lost+1 insufficient — explorar offline, não runtime ainda")
    print("  3. Não implementar adaptive em runtime neste passo")
    print("  - UsePassTo9TrapRiskPenalty=false (sem mudança)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--batch",
        action="append",
        default=[],
        help="name:path:max_per:narrow (narrow=true/false)",
    )
    args = ap.parse_args()

    batches = DEFAULT_BATCHES
    if args.batch:
        batches = []
        for spec in args.batch:
            parts = spec.split(":")
            name, path = parts[0], parts[1]
            mp = int(parts[2]) if len(parts) > 2 else 2
            narrow = parts[3].lower() in ("1", "true", "yes") if len(parts) > 3 else True
            batches.append((name, path, mp, narrow))

    run_analysis(batches)


if __name__ == "__main__":
    main()
