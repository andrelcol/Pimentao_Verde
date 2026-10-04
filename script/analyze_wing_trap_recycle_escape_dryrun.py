#!/usr/bin/env python3
"""WingTrapRecycleEscapeDryRun — offline escape rules vs wing trap recycle audit.

Uses wing_trap_recycle_choice_score_audit archives. Does not change gameplay.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_wing_trap_recycle_choice_score as audit  # noqa: E402

DEFAULT_ROOT = "/tmp/pv_debug/batch_runs/wing_trap_recycle_choice_score_20260529_085040"

NEAREST_OPP_LOW = 8.0
SELECTED_DANGER_HIGH = 2.0
RECYCLE_MARK_DIST_OK = 5.0
RECYCLE_INTERCEPT_MARGIN_OK = 3


@dataclass
class TrapCase:
    record: audit.RecycleRecord
    audit: dict[str, Any] = field(default_factory=dict)
    already_recycle: bool = False
    score_gap: float = 0.0
    sel_score: float = 0.0
    rec_score: float = 0.0
    rules: dict[str, bool] = field(default_factory=dict)

    @property
    def match(self) -> str:
        return self.record.match

    @property
    def cycle(self) -> int:
        return self.record.cycle

    @property
    def selected(self) -> dict[str, Any]:
        return self.record.selected

    @property
    def recycle(self) -> dict[str, Any]:
        return self.record.recycle

    @property
    def follow1(self) -> dict[str, bool]:
        return self.record.follow.get(1, {})

    @property
    def follow5(self) -> dict[str, bool]:
        return self.record.follow.get(5, {})

    @property
    def key(self) -> tuple[str, int]:
        return self.record.key

    def label(self) -> str:
        rec = self.recycle
        return (
            f"{self.match} c{self.cycle} origin={self.record.trap_origin} "
            f"sel={self.selected.get('action_type')}({self.sel_score:.2f}) "
            f"rec={rec.get('pass_direction','?')} u{rec.get('receiver_unum',0)} "
            f"gap={self.score_gap:.2f} lost+1={self.follow1.get('lost_possession')} "
            f"risk={estimate_risk(self)}"
        )


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def mean(vals: list[float]) -> float | None:
    return statistics.mean(vals) if vals else None


def is_wing_lane(lane: str, abs_y: float) -> bool:
    if lane == "wing":
        return True
    return abs_y >= 15.0


def recycle_not_congested(rec: dict[str, Any]) -> bool:
    mark = float(rec.get("receiver_mark_dist", -1))
    margin = int(rec.get("normalized_intercept_margin", 0))
    near = float(rec.get("nearest_opponent_dist", -1))
    if mark >= RECYCLE_MARK_DIST_OK:
        return True
    if margin >= RECYCLE_INTERCEPT_MARGIN_OK:
        return True
    if near >= 0 and near >= NEAREST_OPP_LOW:
        return True
    return False


def corridor_1011_blocked(audit_row: dict[str, Any]) -> bool:
    if not audit_row:
        return True
    cls = str(audit_row.get("classification", ""))
    if cls.startswith("blocked_corridor"):
        return True
    alts = audit_row.get("alternatives") or {}
    if alts.get("safe_recycle"):
        return True
    return False


def nearest_opp_low(ctx: dict[str, Any], sel: dict[str, Any]) -> bool:
    for key in ("nearest_opponent_dist",):
        v = float(ctx.get(key, sel.get(key, -1)))
        if v >= 0 and v < NEAREST_OPP_LOW:
            return True
    v = float(sel.get("nearest_opponent_dist", -1))
    return v >= 0 and v < NEAREST_OPP_LOW


def selected_danger_high(sel: dict[str, Any]) -> bool:
    return float(sel.get("danger_eval", 0)) >= SELECTED_DANGER_HIGH


def estimate_risk(case: TrapCase) -> str:
    sel = case.selected
    rec = case.recycle
    gap = case.score_gap
    lost1 = case.follow1.get("lost_possession", False)
    danger_d = case.record.compare.get("danger_delta", 0)
    near = float(case.record.context.get("nearest_opponent_dist", sel.get("nearest_opponent_dist", 99)))

    high_signals = 0
    if lost1:
        high_signals += 2
    if gap > 12:
        high_signals += 1
    if float(sel.get("danger_eval", 0)) >= 3.0:
        high_signals += 1
    if near >= 0 and near < 6.0:
        high_signals += 1
    if danger_d >= 2.0 and sel.get("action_type") == "dribble":
        high_signals += 1

    low_signals = 0
    if rec.get("safe_with_noise") and float(rec.get("danger_eval", 99)) <= 0:
        low_signals += 1
    if gap <= 4:
        low_signals += 1
    if near >= NEAREST_OPP_LOW:
        low_signals += 1
    if not lost1:
        low_signals += 1

    if high_signals >= 3:
        return "high"
    if high_signals >= 1 and low_signals <= 1:
        return "medium"
    if low_signals >= 3 and not lost1:
        return "low"
    return "medium"


def build_cases(roots: list[str]) -> list[TrapCase]:
    records = audit.load_records(roots)
    audit_by_key: dict[tuple[str, int], dict] = {}
    for root in roots:
        if not os.path.isdir(root):
            continue
        for match_dir in audit.list_matches(root):
            if not audit.read_validation(match_dir):
                continue
            match = os.path.basename(match_dir)
            p9 = os.path.join(match_dir, "player_09_decision.jsonl")
            for r in audit.load_jsonl(p9):
                if r.get("type") != "wing_blocked_corridor_exit_audit":
                    continue
                c = int(r.get("anchor_cycle", r.get("cycle", -1)))
                if c >= 0:
                    audit_by_key[(match, c)] = r

    cases: list[TrapCase] = []
    for rec in records:
        if not rec.recycle.get("valid"):
            continue
        sel = rec.selected
        rec_pass = rec.recycle
        gap = float(rec.compare["score_gap_selected_minus_recycle"])
        sel_score = float(sel.get("score", 0))
        rec_score = float(rec_pass.get("score", 0))
        already = (
            sel.get("action_type") == "pass"
            and int(sel.get("receiver_unum") or 0) == int(rec_pass.get("receiver_unum") or 0)
            and rec_pass.get("valid")
        )
        row = audit_by_key.get((rec.match, rec.cycle), {})
        case = TrapCase(
            record=rec,
            audit=row,
            already_recycle=already,
            score_gap=gap,
            sel_score=sel_score,
            rec_score=rec_score,
        )
        cases.append(case)
    return cases


def eval_rules(case: TrapCase) -> dict[str, bool]:
    sel = case.selected
    rec = case.recycle
    gap = case.score_gap
    sel_score = case.sel_score
    rec_score = case.rec_score
    sel_type = sel.get("action_type", "")
    rec_safe = bool(rec.get("safe_with_noise"))
    rec_valid = rec.get("valid")
    danger_d = float(case.record.compare.get("danger_delta", 0))
    origin = case.record.trap_origin

    def would_switch(rule_ok: bool) -> bool:
        if not rule_ok or not rec_valid or not rec_safe:
            return False
        if case.already_recycle:
            return False
        return True

    rules: dict[str, bool] = {}

    rules["A"] = would_switch(rec_score + 2.0 >= sel_score - 1e-6)
    rules["B"] = would_switch(rec_score + 5.0 >= sel_score - 1e-6)

    rules["C"] = would_switch(
        sel_type == "dribble"
        and rec_safe
        and danger_d >= 1.0
        and gap <= 8.0
    )

    rules["D"] = would_switch(
        sel_type == "dribble"
        and rec_safe
        and gap <= 12.0
        and (nearest_opp_low(case.record.context, sel) or selected_danger_high(sel))
    )

    sel_lane = str(sel.get("target_lane", ""))
    sel_abs_y = float(sel.get("target_abs_y", case.record.context.get("abs_y", -1)))
    rules["E"] = would_switch(
        sel_type == "dribble"
        and rec_valid
        and corridor_1011_blocked(case.audit)
        and is_wing_lane(sel_lane, sel_abs_y)
        and recycle_not_congested(rec)
        and gap <= 10.0
    )

    rules["F"] = would_switch(
        origin == "pass_to_9_into_blocked_wing"
        and sel_type == "dribble"
        and rec_valid
        and gap <= 12.0
    )

    case.rules = rules
    return rules


def rule_stats(cases: list[TrapCase], rule_id: str) -> dict[str, Any]:
    picked = [c for c in cases if c.rules.get(rule_id)]
    gaps = [c.score_gap for c in picked]
    dirs = Counter(c.recycle.get("pass_direction", "?") for c in picked)
    receivers = Counter(int(c.recycle.get("receiver_unum") or 0) for c in picked)
    lanes = Counter(str(c.recycle.get("target_lane", "?")) for c in picked)
    risks = Counter(estimate_risk(c) for c in picked)
    dists = [float(c.recycle.get("target_dist_to_goal", -1)) for c in picked if c.recycle.get("target_dist_to_goal", -1) > 0]

    return {
        "n_switch": len(picked),
        "n_dribble_selected": sum(1 for c in picked if c.selected.get("action_type") == "dribble"),
        "n_lost_p1": sum(1 for c in picked if c.follow1.get("lost_possession")),
        "n_lost_p5": sum(1 for c in picked if c.follow5.get("lost_possession")),
        "gap_mean": mean(gaps),
        "gap_median": median(gaps),
        "direction": dict(dirs),
        "receivers": dict(receivers),
        "target_lane": dict(lanes),
        "target_dist_mean": mean(dists),
        "target_dist_median": median(dists),
        "risk": dict(risks),
        "picked": picked,
    }


def print_top(title: str, cases: list[TrapCase], n: int = 20) -> None:
    print(f"\n  --- {title} ---")
    if not cases:
        print("  (nenhum)")
        return
    ranked = sorted(
        cases,
        key=lambda c: (
            -float(c.follow1.get("lost_possession", False)),
            -c.score_gap,
            c.cycle,
        ),
    )
    for i, c in enumerate(ranked[:n], 1):
        rec = c.recycle
        print(
            f"  {i}. {c.label()} lane={rec.get('target_lane')} "
            f"tdist={rec.get('target_dist_to_goal', -1):.1f} "
            f"rules={''.join(k for k, v in c.rules.items() if v)}"
        )


def print_report(roots: list[str], cases: list[TrapCase]) -> None:
    n = len(cases)
    lost1_all = [c for c in cases if c.follow1.get("lost_possession")]
    lost5_all = [c for c in cases if c.follow5.get("lost_possession")]
    dribble_all = [c for c in cases if c.selected.get("action_type") == "dribble"]
    already = [c for c in cases if c.already_recycle]

    print("=== WingTrapRecycleEscapeDryRun ===\n")

    print("A. Lote analisado")
    for r in roots:
        nv = sum(1 for d in audit.list_matches(r) if audit.read_validation(d)) if os.path.isdir(r) else 0
        print(f"  {r}  valid_matches={nv}")
    print(f"  traps com safe_recycle: {n}")

    print("\nB. Baseline das traps")
    sel_actions = Counter(c.selected.get("action_type", "?") for c in cases)
    for k, v in sel_actions.most_common():
        print(f"  selected {k}: {v}")
    print(f"  recycle já selecionado: {len(already)}")
    print(f"  lost_possession +1 (real): {len(lost1_all)}/{n}")
    print(f"  lost_possession +5 (real): {len(lost5_all)}/{n}")
    print(f"  recycle preferível follow-up (+1 perdeu): {sum(1 for c in cases if c.record.recycle_preferable_by_followup)}/{n}")
    gaps = [c.score_gap for c in cases]
    print(f"  score_gap median={median(gaps):.2f} mean={mean(gaps):.2f}")

    print("\nC. Resultado por regra A–F")
    all_stats: dict[str, dict[str, Any]] = {}
    for rid in "ABCDEF":
        st = rule_stats(cases, rid)
        all_stats[rid] = st
        print(f"\n  Regra {rid}:")
        print(f"    1. casos que mudariam: {st['n_switch']}/{n}")
        print(f"    2. selected dribble: {st['n_dribble_selected']}")
        print(f"    3. lost_possession +1: {st['n_lost_p1']}")
        print(f"    4. lost_possession +5: {st['n_lost_p5']}")
        if st["gap_mean"] is not None:
            print(f"    5. score_gap mean={st['gap_mean']:.2f} median={st['gap_median']:.2f}")
        print(f"    6. recycle direction: {st['direction']}")
        print(f"    7. receiver: {st['receivers']}")
        print(f"    8. target lane: {st['target_lane']}")
        if st["target_dist_median"] is not None:
            print(
                f"    9. target_dist_to_goal mean={st['target_dist_mean']:.1f} "
                f"median={st['target_dist_median']:.1f}"
            )
        print(f"    10. risco estimado: {st['risk']}")

    print("\nD. Melhor regra por cobertura de lost_possession +1")
    cov_rows = []
    for rid in "ABCDEF":
        st = all_stats[rid]
        hit = st["n_lost_p1"]
        cov = 100.0 * hit / max(1, len(lost1_all))
        precision = 100.0 * hit / max(1, st["n_switch"]) if st["n_switch"] else 0.0
        cov_rows.append((rid, hit, cov, precision, st["n_switch"]))
    cov_rows.sort(key=lambda x: (-x[1], -x[2]))
    for rid, hit, cov, prec, ns in cov_rows:
        print(
            f"  {rid}: cobre {hit}/{len(lost1_all)} lost+1 ({cov:.1f}%), "
            f"precisão follow-up {prec:.1f}% ({hit}/{ns} switches)"
        )
    best_cov = cov_rows[0][0] if cov_rows else "?"

    print("\nE. Melhor regra por conservadorismo (menos switches, maior precisão em lost+1)")
    cons_rows = [
        (rid, st["n_switch"], st["n_lost_p1"], 100.0 * st["n_lost_p1"] / max(1, st["n_switch"]))
        for rid, st in all_stats.items()
        if st["n_switch"] > 0
    ]
    cons_rows.sort(key=lambda x: (-x[3], -x[2], x[1]))
    for rid, ns, hit, prec in cons_rows:
        print(f"  {rid}: switches={ns} lost+1={hit} precisão={prec:.1f}%")
    best_cons = cons_rows[0][0] if cons_rows else "?"

    missed = [c for c in lost1_all if not any(c.rules.values())]
    print("\nF. Casos ruins não cobertos (lost+1 e nenhuma regra A–F)")
    print(f"  total: {len(missed)}/{len(lost1_all)}")
    print_top("Top 20 lost+1 sem regra", missed)

    rule_a = {c.key for c in all_stats["A"]["picked"]}
    rule_b = {c.key for c in all_stats["B"]["picked"]}
    bonus2 = [c for c in cases if c.rules.get("A")]
    risk_only = [
        c
        for c in cases
        if any(c.rules.get(r) for r in "CDEF")
        and not c.rules.get("A")
        and not c.rules.get("B")
    ]

    print("\n  Top lists por regra")
    for rid in "ABCDEF":
        print_top(f"Regra {rid} mudaria", all_stats[rid]["picked"])
    print_top("Recycle +2 (regra A) pegaria", bonus2)
    print_top("Só regra de risco (C–F, não A/B)", risk_only)

    union_risk = {c.key for c in cases if any(c.rules.get(r) for r in "CDEF")}
    only_risk = [c for c in cases if c.key in union_risk and c.key not in rule_a and c.key not in rule_b]
    print_top("Só regra de risco (união C–F excl. A/B)", only_risk)

    print("\nG. Diagnóstico")
    cf2 = len(bonus2)
    max_gap_risk = max((c.score_gap for c in only_risk), default=0)
    backward = sum(1 for c in cases if c.recycle.get("pass_direction") == "backward")
    print(f"  - Bônus fixo +2 (regra A): {cf2}/{n} switches ({100*cf2/max(1,n):.1f}%)")
    print(f"  - Bônus +5 (regra B): {all_stats['B']['n_switch']}/{n}")
    print(f"  - Recycle backward: {backward}/{n}")
    print(f"  - Lost+1 sem nenhuma regra: {len(missed)}/{len(lost1_all)}")
    if max_gap_risk > 12:
        print(f"  - Regras de risco ainda deixam gaps altos (max {max_gap_risk:.1f} nos só-risco).")
    if all_stats["D"]["n_lost_p1"] >= all_stats["A"]["n_lost_p1"]:
        print("  - Regra de risco (D) cobre lost+1 >= bônus +2 (A).")
    elif all_stats["F"]["n_lost_p1"] >= all_stats["A"]["n_lost_p1"]:
        print("  - Regra F (pass-to-9 trap) cobre lost+1 melhor que bônus simples.")
    else:
        print("  - Bônus fixo cobre mais lost+1 que regras C–F isoladas.")

    print("\nH. Recomendação (sem A/B neste passo)")
    if len(missed) > len(lost1_all) * 0.5:
        print("  - Priorizar evitar trap (pass_to_9 / formação) antes de preference.")
    elif best_cov in ("D", "E", "F") and cov_rows[0][2] > cov_rows[[i for i, r in enumerate(cov_rows) if r[0] == "A"][0]][2] + 5:
        print(f"  - Próximo experimento candidato: A/B regra de escape por risco (ex. {best_cov}), não só recycle+2.")
    elif cf2 >= n * 0.25 and len(missed) <= len(lost1_all) * 0.4:
        print("  - recycle+2 é baseline razoável; testar A/B com +2 e regra D em paralelo (fase seguinte).")
    else:
        print("  - Não testar recycle preference ainda; gaps grandes e cobertura fraca.")
    print(f"  - Melhor cobertura lost+1: regra {best_cov}; melhor conservadorismo: regra {best_cons}.")


def main() -> None:
    ap = argparse.ArgumentParser(description="WingTrapRecycleEscapeDryRun")
    ap.add_argument("--roots", nargs="+", default=[DEFAULT_ROOT])
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]
    if not roots:
        print("WARN: no valid --roots")
        roots = [DEFAULT_ROOT]
    cases = build_cases(roots)
    for c in cases:
        eval_rules(c)
    print_report(roots, cases)


if __name__ == "__main__":
    main()
