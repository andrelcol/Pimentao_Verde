#!/usr/bin/env python3
"""PreTrapPassTo9 penalty dry-run — offline anti-trap pass-to-9 penalty simulation.

Uses pre_trap_pass_to_9_decision_audit events. Does not change gameplay.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from collections import Counter
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pre_trap_pass_to_9_decision_audit as audit  # noqa: E402

DEFAULT_ROOT = "/tmp/pv_debug/batch_runs/pre_trap_pass_to_9_decision_20260529_102107"

PENALTIES = (3, 5, 8, 10, 12, 15)
MARGINS_E = (5, 8, 10, 12, 15)

CATEGORY_ORDER = (
    ("central", "best_safe_central_or_halfspace"),
    ("forward_non9", "best_safe_forward_non9"),
    ("recycle", "best_safe_recycle"),
    ("pass_5_8", "best_safe_pass_5_6_7_8"),
    ("pass_10_11", "_pass_10_11"),
    ("switch", "best_safe_switch"),
)


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def mean(vals: list[float]) -> float | None:
    return statistics.mean(vals) if vals else None


def follow(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


def trap_risk(ev: dict) -> dict:
    return ev.get("trap_risk") or {}


def pass9_score(ev: dict) -> float:
    return float(ev.get("selected_score", 0))


def alt_block(ev: dict, key: str) -> dict | None:
    if key == "_pass_10_11":
        best: dict | None = None
        best_sc = -1e18
        for k in ("best_safe_pass_10", "best_safe_pass_11"):
            a = ev.get(k) or {}
            if a.get("exists") and a.get("safe_with_noise"):
                sc = float(a.get("score", -1e18))
                if sc > best_sc:
                    best_sc = sc
                    best = a
        return best
    a = ev.get(key) or {}
    if a.get("exists") and a.get("safe_with_noise"):
        return a
    return None


def all_safe_alts(ev: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for cat, key in CATEGORY_ORDER:
        a = alt_block(ev, key)
        if a:
            out[cat] = a
    return out


def best_safe_by_score(ev: dict) -> tuple[str, dict] | None:
    alts = all_safe_alts(ev)
    if not alts:
        return None
    cat = max(alts, key=lambda c: float(alts[c].get("score", -1e18)))
    return cat, alts[cat]


def pick_by_category_priority(ev: dict, min_score: float = -1e18) -> tuple[str, dict] | None:
    for cat, key in CATEGORY_ORDER:
        a = alt_block(ev, key)
        if a and float(a.get("score", -1e18)) >= min_score - 1e-6:
            return cat, a
    return None


def min_penalty_to_switch(ev: dict) -> float | None:
    sel = pass9_score(ev)
    best = best_safe_by_score(ev)
    if not best:
        return None
    gap = sel - float(best[1].get("score", 0))
    return max(0.0, gap + 0.01)


def would_avoid(ev: dict, penalty: float) -> bool:
    sel = pass9_score(ev)
    best = best_safe_by_score(ev)
    if not best:
        return False
    return float(best[1].get("score", 0)) > sel - penalty + 1e-6


def has_any_safe_alt(ev: dict) -> bool:
    return bool(all_safe_alts(ev))


def strong_trap_risk(ev: dict) -> bool:
    tr = trap_risk(ev)
    if not tr.get("target_wing_35_60"):
        return False
    marked = bool(tr.get("receiver9_marked"))
    near = float(ev.get("p9_nearest_opponent_dist", tr.get("p9_mark_dist", 99)))
    near_opp = near >= 0 and near < 8.0
    corridor = bool(tr.get("predicted_p9_corridor_blocked")) or bool(
        tr.get("no_forward_safe_option_for_9")
    )
    return corridor and (marked or near_opp)


def alt_risk(alt: dict) -> str:
    danger = float(alt.get("danger_eval", 0))
    margin = int(alt.get("normalized_intercept_margin", 0))
    mark = float(alt.get("receiver_mark_dist", -1))
    direction = str(alt.get("pass_direction", ""))
    high = 0
    if danger >= 2.0:
        high += 1
    if margin < 3:
        high += 1
    if mark >= 0 and mark < 5.0:
        high += 1
    if direction == "backward":
        high += 1
    if high >= 3:
        return "high"
    if high >= 1:
        return "medium"
    return "low"


def fmt_f1(v: float | None, na: str = "-") -> str:
    return f"{v:.1f}" if v is not None else na


def alt_safety_line(alt: dict) -> str:
    return (
        f"safe={alt.get('safe_with_noise')} danger={alt.get('danger_eval')} "
        f"margin={alt.get('normalized_intercept_margin')} mark={alt.get('receiver_mark_dist')}"
    )


class Case:
    __slots__ = (
        "raw",
        "match",
        "cycle",
        "passer",
        "sel_score",
        "min_penalty",
        "gap_best",
        "trap_confirmed",
        "lost1",
        "lost3",
        "lost5",
        "alts",
    )

    def __init__(self, ev: dict) -> None:
        tr = trap_risk(ev)
        self.raw = ev
        self.match = ev["_match"]
        self.cycle = int(ev.get("anchor_cycle", ev.get("cycle", -1)))
        self.passer = int(ev.get("passer_unum", 0))
        self.sel_score = pass9_score(ev)
        self.min_penalty = min_penalty_to_switch(ev)
        best = best_safe_by_score(ev)
        self.gap_best = self.sel_score - float(best[1]["score"]) if best else None
        self.trap_confirmed = bool(tr.get("trap_confirmed"))
        self.lost1 = bool(follow(ev, 1).get("lost_possession"))
        self.lost3 = bool(follow(ev, 3).get("lost_possession"))
        self.lost5 = bool(follow(ev, 5).get("lost_possession"))
        self.alts = all_safe_alts(ev)


class RuleResult:
    __slots__ = ("rule_id", "label", "avoided", "chosen_cat", "penalties_needed", "chosen_alts")

    def __init__(self, rule_id: str, label: str) -> None:
        self.rule_id = rule_id
        self.label = label
        self.avoided: list[Case] = []
        self.chosen_cat: Counter = Counter()
        self.penalties_needed: list[float] = []
        self.chosen_alts: list[dict] = []

    def add(self, case: Case, cat: str, alt: dict | None, pen: float | None) -> None:
        self.avoided.append(case)
        self.chosen_cat[cat] += 1
        if pen is not None:
            self.penalties_needed.append(pen)
        if alt:
            self.chosen_alts.append(alt)


def build_cases(events: list[dict]) -> list[Case]:
    return [Case(ev) for ev in events if trap_risk(ev).get("target_wing_35_60")]


def summarize_rule(r: RuleResult, total: int) -> dict[str, Any]:
    n = len(r.avoided)
    pens = r.penalties_needed
    return {
        "n_avoided": n,
        "pct": 100.0 * n / max(1, total),
        "trap_confirmed": sum(1 for c in r.avoided if c.trap_confirmed),
        "lost1": sum(1 for c in r.avoided if c.lost1),
        "lost3": sum(1 for c in r.avoided if c.lost3),
        "lost5": sum(1 for c in r.avoided if c.lost5),
        "passers": dict(Counter(c.passer for c in r.avoided)),
        "categories": dict(r.chosen_cat),
        "pen_mean": mean(pens),
        "pen_median": median(pens),
        "alt_risk": dict(Counter(alt_risk(a) for a in r.chosen_alts)),
    }


def print_rule_block(r: RuleResult, total: int) -> None:
    s = summarize_rule(r, total)
    print(f"\n  {r.rule_id} — {r.label}")
    print(f"    evitados: {s['n_avoided']}/{total} ({s['pct']:.1f}%)")
    print(f"    trap confirmada: {s['trap_confirmed']}/{s['n_avoided']}")
    print(f"    lost+1: {s['lost1']}/{s['n_avoided']}  lost+3: {s['lost3']}  lost+5: {s['lost5']}")
    if s["passers"]:
        print(f"    passers: {s['passers']}")
    if s["categories"]:
        print(f"    alternativa: {s['categories']}")
    if s["pen_median"] is not None:
        print(f"    penalty necessária mean={s['pen_mean']:.2f} median={s['pen_median']:.2f}")
    if s["alt_risk"]:
        print(f"    risco alt: {s['alt_risk']}")


def run_rule_a(cases: list[Case], penalty: float) -> RuleResult:
    r = RuleResult(f"A_pen_{int(penalty)}", f"Regra A penalty −{int(penalty)}")
    for c in cases:
        if would_avoid(c.raw, penalty):
            best = best_safe_by_score(c.raw)
            if best:
                r.add(c, best[0], best[1], penalty)
    return r


def run_rule_b(cases: list[Case], penalty: float) -> RuleResult:
    r = RuleResult(f"B_pen_{int(penalty)}", f"Regra B (safe alt exists) −{int(penalty)}")
    for c in cases:
        if has_any_safe_alt(c.raw) and would_avoid(c.raw, penalty):
            best = best_safe_by_score(c.raw)
            if best:
                r.add(c, best[0], best[1], penalty)
    return r


def run_rule_c(cases: list[Case], penalty: float) -> RuleResult:
    r = RuleResult(f"C_pen_{int(penalty)}", f"Regra C (trap risk forte + safe alt) −{int(penalty)}")
    for c in cases:
        if strong_trap_risk(c.raw) and has_any_safe_alt(c.raw) and would_avoid(c.raw, penalty):
            best = best_safe_by_score(c.raw)
            if best:
                r.add(c, best[0], best[1], penalty)
    return r


def run_rule_d(cases: list[Case], penalty: float) -> RuleResult:
    r = RuleResult(f"D_pen_{int(penalty)}", f"Regra D (u11→p9 wing) −{int(penalty)}")
    for c in cases:
        if c.passer == 11 and has_any_safe_alt(c.raw) and would_avoid(c.raw, penalty):
            best = best_safe_by_score(c.raw)
            if best:
                r.add(c, best[0], best[1], penalty)
    return r


def run_rule_e(cases: list[Case], margin: float) -> RuleResult:
    r = RuleResult(f"E_margin_{int(margin)}", f"Regra E recycle/central perto margin {int(margin)}")
    for c in cases:
        sel = c.sel_score
        picked: tuple[str, dict] | None = None
        for key, cat in (
            ("best_safe_recycle", "recycle"),
            ("best_safe_central_or_halfspace", "central"),
        ):
            a = alt_block(c.raw, key)
            if a and float(a.get("score", -1e18)) >= sel - margin - 1e-6:
                picked = (cat, a)
                break
        if picked:
            r.add(c, picked[0], picked[1], margin)
    return r


def run_rule_f(cases: list[Case], penalty: float) -> RuleResult:
    r = RuleResult(f"F_pen_{int(penalty)}", f"Regra F (priority alt) −{int(penalty)}")
    for c in cases:
        if not would_avoid(c.raw, penalty):
            continue
        picked = pick_by_category_priority(c.raw, pass9_score(c.raw) - penalty)
        if picked:
            r.add(c, picked[0], picked[1], penalty)
    return r


def print_top(title: str, items: list[str], n: int = 20) -> None:
    print(f"\n  --- {title} ---")
    if not items:
        print("  (nenhum)")
        return
    for i, row in enumerate(items[:n], 1):
        print(f"  {i}. {row}")


def print_report(roots: list[str], cases: list[Case]) -> None:
    total = len(cases)
    print("=== PreTrapPassTo9PenaltyDryRun ===\n")

    print("A. Lote analisado")
    for r in roots:
        nv = sum(1 for d in audit.list_matches(r) if audit.read_validation(d)) if os.path.isdir(r) else 0
        print(f"  {r}  valid_matches={nv}")
    print(f"  pass_to_9 wing 35–60: {total}")

    print("\nB. Baseline pass_to_9")
    print(f"  total={total}")
    print(f"  trap confirmada: {sum(1 for c in cases if c.trap_confirmed)}/{total}")
    print(f"  lost+1: {sum(1 for c in cases if c.lost1)}/{total}")
    print(f"  lost+3: {sum(1 for c in cases if c.lost3)}/{total}")
    print(f"  lost+5: {sum(1 for c in cases if c.lost5)}/{total}")
    print(f"  u11: {sum(1 for c in cases if c.passer == 11)}/{total}")

    print("\nC. Resultado por penalidade simples (Regra A)")
    rule_a_results: dict[int, RuleResult] = {}
    for p in PENALTIES:
        rule_a_results[p] = run_rule_a(cases, p)
        s = summarize_rule(rule_a_results[p], total)
        print(
            f"  −{p}: evita {s['n_avoided']}/{total} "
            f"lost+1={s['lost1']} lost+3={s['lost3']} trap={s['trap_confirmed']}"
        )

    print("\nD. Resultado por regras A–F")
    all_rules: list[RuleResult] = []
    for p in PENALTIES:
        all_rules.append(run_rule_a(cases, p))
    for p in PENALTIES:
        all_rules.append(run_rule_b(cases, p))
    for p in PENALTIES:
        all_rules.append(run_rule_c(cases, p))
    for p in PENALTIES:
        all_rules.append(run_rule_d(cases, p))
    for m in MARGINS_E:
        all_rules.append(run_rule_e(cases, m))
    for p in PENALTIES:
        all_rules.append(run_rule_f(cases, p))

    for p in PENALTIES:
        print_rule_block(next(x for x in all_rules if x.rule_id == f"A_pen_{p}"), total)
    for p in PENALTIES:
        print_rule_block(next(x for x in all_rules if x.rule_id == f"B_pen_{p}"), total)
    for p in PENALTIES:
        print_rule_block(next(x for x in all_rules if x.rule_id == f"C_pen_{p}"), total)
    for p in PENALTIES:
        print_rule_block(next(x for x in all_rules if x.rule_id == f"D_pen_{p}"), total)
    for m in MARGINS_E:
        print_rule_block(next(x for x in all_rules if x.rule_id == f"E_margin_{m}"), total)
    for p in PENALTIES:
        print_rule_block(next(x for x in all_rules if x.rule_id == f"F_pen_{p}"), total)

    print("\nE. Melhor regra por cobertura lost+1 / lost+3")
    cov1: list[tuple[str, int, float, int]] = []
    cov3: list[tuple[str, int, float, int]] = []
    for r in all_rules:
        s = summarize_rule(r, total)
        if s["n_avoided"] > 0:
            prec1 = 100.0 * s["lost1"] / s["n_avoided"]
            cov1.append((r.rule_id, s["lost1"], prec1, s["n_avoided"]))
            prec3 = 100.0 * s["lost3"] / s["n_avoided"]
            cov3.append((r.rule_id, s["lost3"], prec3, s["n_avoided"]))
    cov1.sort(key=lambda x: (-x[1], -x[2]))
    cov3.sort(key=lambda x: (-x[1], -x[2]))
    print("  lost+1 coverage (count / precision / switches):")
    for rid, hit, prec, n in cov1[:10]:
        print(f"    {rid}: cobre {hit} lost+1 prec={prec:.1f}% n={n}")
    print("  lost+3 coverage:")
    for rid, hit, prec, n in cov3[:10]:
        print(f"    {rid}: cobre {hit} lost+3 prec={prec:.1f}% n={n}")

    print("\nF. Melhor regra conservadora (alta precisão lost+1, poucos switches)")
    cons: list[tuple[str, float, int]] = []
    for r in all_rules:
        s = summarize_rule(r, total)
        if s["n_avoided"] >= 3:
            prec = 100.0 * s["lost1"] / s["n_avoided"]
            cons.append((r.rule_id, prec, s["n_avoided"]))
    cons.sort(key=lambda x: (-x[1], -x[2]))
    for rid, prec, n in cons[:10]:
        print(f"    {rid}: prec lost+1={prec:.1f}% switches={n}")

    print("\nG. Categorias de alternativa (Regra F por penalty)")
    for p in PENALTIES:
        rf = run_rule_f(cases, p)
        if not rf.avoided:
            continue
        print(f"  F −{p}: {dict(rf.chosen_cat)}")

    missed_lost1 = [c for c in cases if c.lost1 and not would_avoid(c.raw, 15)]
    missed_any = [c for c in cases if not would_avoid(c.raw, 15)]
    print("\nH. Casos não cobertos")
    print(f"  lost+1 mesmo com −15: {len(missed_lost1)}/{sum(1 for c in cases if c.lost1)}")
    print(f"  pass9 persiste com −15: {len(missed_any)}/{total}")

    avoidable = sorted(
        [c for c in cases if c.min_penalty is not None],
        key=lambda c: (c.min_penalty or 999, -float(c.lost1)),
    )
    print_top(
        "Top 20 pass_to_9 evitáveis com menor penalidade",
        [
            f"{c.match} c{c.cycle} u{c.passer} min_pen={c.min_penalty:.2f} "
            f"gap={c.gap_best:.2f} lost+1={c.lost1} trap={c.trap_confirmed}"
            for c in avoidable[:20]
        ],
    )

    saved_lost1 = sorted(
        [c for c in cases if c.lost1 and c.min_penalty is not None],
        key=lambda c: (c.min_penalty or 999),
    )
    print_top(
        "Top 20 lost+1 evitáveis (menor penalidade)",
        [
            f"{c.match} c{c.cycle} u{c.passer} min_pen={c.min_penalty:.2f} "
            f"gap={c.gap_best:.2f} alt={best_safe_by_score(c.raw)[0] if best_safe_by_score(c.raw) else '?'}"
            for c in saved_lost1[:20]
        ],
    )

    persist15 = sorted(
        [c for c in cases if not would_avoid(c.raw, 15)],
        key=lambda c: (-float(c.lost1), -(c.gap_best or 0)),
    )
    print_top(
        "Top 20 pass_to_9 que continuam mesmo com −15",
        [
            f"{c.match} c{c.cycle} u{c.passer} score={c.sel_score:.2f} "
            f"gap={fmt_f1(c.gap_best)} lost+1={c.lost1} "
            f"recycle={bool(c.alts.get('recycle'))} central={bool(c.alts.get('central'))}"
            for c in persist15[:20]
        ],
    )

    central_avail = sorted(
        [c for c in cases if c.alts.get("central")],
        key=lambda c: -float(c.alts["central"].get("score", 0)),
    )
    print_top(
        "Top 20 alternativas central/halfspace disponíveis",
        [
            f"{c.match} c{c.cycle} u{c.passer} central={float(c.alts['central']['score']):.2f} "
            f"pass9={c.sel_score:.2f} gap={c.sel_score - float(c.alts['central']['score']):.2f} "
            f"lost+1={c.lost1} {alt_safety_line(c.alts['central'])}"
            for c in central_avail[:20]
        ],
    )

    u11_trap = sorted(
        [c for c in cases if c.passer == 11],
        key=lambda c: (-float(c.lost1), -(c.gap_best or 0)),
    )
    print_top(
        "Top 20 casos u11→p9 trap",
        [
            f"{c.match} c{c.cycle} score={c.sel_score:.2f} "
            f"gap={fmt_f1(c.gap_best)} "
            f"min_pen={fmt_f1(c.min_penalty)} "
            f"lost+1={c.lost1} trap={c.trap_confirmed} central={bool(c.alts.get('central'))}"
            for c in u11_trap[:20]
        ],
    )

    print("\nI. Diagnóstico")
    gaps = [c.gap_best for c in cases if c.gap_best is not None]
    s15 = summarize_rule(rule_a_results[15], total)
    if gaps:
        print(f"  - gap pass9−best_safe median={median(gaps):.2f} mean={mean(gaps):.2f}")
    print(f"  - Penalty −15 evita {s15['n_avoided']}/{total}; lost+1 cobre {s15['lost1']}")
    if gaps and median(gaps) is not None and median(gaps) > 10:
        print("  - Penalidade precisa ser muito grande (gap mediano >10).")
    elif s15["n_avoided"] >= total * 0.5:
        print("  - Penalidade anti-trap parece viável offline com margens −10..−15.")
    backward = sum(
        1
        for c in cases
        if c.alts.get("recycle") and str(c.alts["recycle"].get("pass_direction")) == "backward"
    )
    if backward >= total * 0.5:
        print("  - Alternativa segura dominante é recycle backward (field eval penaliza).")
    if len(missed_lost1) >= max(1, sum(1 for c in cases if c.lost1)) * 0.5:
        print("  - Metade dos lost+1 exige penalty >15 ou não têm alt safe competitiva.")
    no_alt = sum(1 for c in cases if not c.alts)
    if no_alt:
        print(f"  - {no_alt} casos sem alternativa safe: suporte/posicionamento necessário.")

    print("\nJ. Próximo experimento (sem implementar)")
    best_a = max(
        ((p, summarize_rule(rule_a_results[p], total)["lost1"]) for p in PENALTIES),
        key=lambda x: x[1],
    )
    print(f"  1) Melhor penalty simples lost+1: −{best_a[0]} ({best_a[1]} casos).")
    print("  2) Dry-run Regra F (priority central>forward>recycle) antes de A/B no passe.")
    print("  3) Combinar D (u11) + C (trap risk) com penalty adaptativa por gap.")
    print("  4) Não A/B recycle na trap; foco anti-trap no passe para 9 wing.")


def main() -> None:
    ap = argparse.ArgumentParser(description="PreTrapPassTo9 penalty dry-run")
    ap.add_argument("--roots", nargs="+", default=[DEFAULT_ROOT])
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]
    if not roots:
        roots = [DEFAULT_ROOT]
    events = audit.load_events(roots)
    cases = build_cases(events)
    print_report(roots, cases)


if __name__ == "__main__":
    main()
