#!/usr/bin/env python3
"""PreTrapPassTo9ScoreOutlierAudit — decompose pass9 score vs best safe alternative.

Uses pre_trap_pass_to_9_score_outlier_audit when present, otherwise reconstructs from
pre_trap_pass_to_9_decision_audit. Does not change gameplay.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_pre_trap_pass_to_9_decision_audit as audit  # noqa: E402

DEFAULT_ROOTS = [
    "/tmp/pv_debug/batch_runs/pre_trap_pass_to_9_decision_20260529_102107",
    "/tmp/pv_debug/batch_runs/wing_trap_recycle_choice_score_20260529_085040",
]

CATEGORY_ORDER = (
    ("central", "best_safe_central_or_halfspace"),
    ("forward_non9", "best_safe_forward_non9"),
    ("recycle", "best_safe_recycle"),
    ("pass_5_8", "best_safe_pass_5_6_7_8"),
    ("pass_10_11", "_pass_10_11"),
    ("switch", "best_safe_switch"),
)

WHY_LABELS = (
    "pass9_higher_ball_x",
    "pass9_lower_danger",
    "pass9_lower_spend",
    "pass9_receiver_less_marked",
    "pass9_higher_safety_margin",
    "alternative_backward_base_penalty",
    "alternative_low_ball_x",
    "evaluator_ignores_trap_risk",
    "can_shoot_bonus",
    "unknown",
)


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


def read_validation(match_dir: str) -> bool:
    path = os.path.join(match_dir, "archive_validation.json")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as f:
        return bool(json.load(f).get("valid"))


def list_matches(root: str) -> list[str]:
    return sorted(glob.glob(os.path.join(root, "match_*")))


def follow(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


def trap_risk(ev: dict) -> dict:
    return ev.get("trap_risk") or {}


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


def mean(vals: list[float]) -> float | None:
    return statistics.mean(vals) if vals else None


def target_xy(side: dict) -> tuple[float, float]:
    t = side.get("target") or {}
    return float(t.get("x", side.get("predicted_ball_x", 0))), float(
        t.get("y", side.get("predicted_ball_y", 0))
    )


INVALID_SCORE = -1.0e8


def valid_num(v: float, fallback: float = 0.0) -> float:
    return v if v > INVALID_SCORE else fallback


def normalize_side(raw: dict, fallback: dict | None = None) -> dict[str, Any]:
    fb = fallback or {}
    tx, ty = target_xy(raw if raw.get("target") or raw.get("predicted_ball_x") else fb)
    base_raw = float(raw.get("base_field_score", fb.get("base_field_score", INVALID_SCORE)))
    base = valid_num(base_raw, tx)
    ball_x = valid_num(float(raw.get("ball_x_term", INVALID_SCORE)), tx)
    return {
        "receiver": int(raw.get("receiver", fb.get("receiver", 0))),
        "score": float(raw.get("score", fb.get("score", 0))),
        "base_field_score": base,
        "raw_eval": valid_num(
            float(raw.get("raw_eval", raw.get("pre_scale_score", fb.get("raw_eval", INVALID_SCORE)))),
            base,
        ),
        "danger_eval": float(raw.get("danger_eval", fb.get("danger_eval", 0))),
        "danger_penalty": float(raw.get("danger_penalty", fb.get("danger_penalty", 0))),
        "spend_time": int(raw.get("spend_time", fb.get("spend_time", 0))),
        "spend_penalty": float(raw.get("spend_penalty", fb.get("spend_penalty", 0))),
        "safe_with_noise": bool(raw.get("safe_with_noise", fb.get("safe_with_noise", False))),
        "normalized_intercept_margin": int(
            raw.get("normalized_intercept_margin", fb.get("normalized_intercept_margin", 0))
        ),
        "receiver_mark_dist": float(
            raw.get("receiver_mark_dist", fb.get("receiver_mark_dist", -1))
        ),
        "target": {"x": tx, "y": ty},
        "target_lane": str(raw.get("target_lane", raw.get("predicted_ball_lane", fb.get("target_lane", "unknown")))),
        "target_dist_to_goal": float(
            raw.get("target_dist_to_goal", fb.get("target_dist_to_goal", -1))
        ),
        "target_abs_y": float(raw.get("target_abs_y", abs(ty))),
        "predicted_ball_x": tx,
        "predicted_ball_y": ty,
        "predicted_ball_lane": str(
            raw.get("predicted_ball_lane", raw.get("target_lane", fb.get("target_lane", "unknown")))
        ),
        "evaluator_branch": str(raw.get("evaluator_branch", raw.get("eval_mode", "unknown"))),
        "ball_x_term": ball_x,
        "dist_goal_term": valid_num(float(raw.get("dist_goal_term", INVALID_SCORE)), max(0.0, base - ball_x)),
        "out_channel_term": float(raw.get("out_channel_term", 0)),
        "goal_line_term": float(raw.get("goal_line_term", 0)),
        "can_shoot_bonus": float(raw.get("can_shoot_bonus", 0)),
        "open_angle_bonus": float(raw.get("open_angle_bonus", 0)),
        "pass_direction": str(raw.get("pass_direction", "")),
    }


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


def best_safe_alt(ev: dict) -> tuple[str, dict] | None:
    best_cat = ""
    best: dict | None = None
    best_sc = -1e18
    for cat, key in CATEGORY_ORDER:
        a = alt_block(ev, key)
        if a and float(a.get("score", -1e18)) > best_sc:
            best_sc = float(a["score"])
            best = a
            best_cat = cat
    if not best:
        return None
    return best_cat, best


def compute_deltas(p9: dict, alt: dict) -> dict[str, Any]:
    lane_change = p9["target_lane"] != alt["target_lane"]
    mark_gap = -1.0
    if p9["receiver_mark_dist"] >= 0 and alt["receiver_mark_dist"] >= 0:
        mark_gap = p9["receiver_mark_dist"] - alt["receiver_mark_dist"]
    return {
        "score_gap": p9["score"] - alt["score"],
        "base_gap": p9["base_field_score"] - alt["base_field_score"],
        "raw_eval_gap": p9["raw_eval"] - alt["raw_eval"],
        "danger_delta": p9["danger_eval"] - alt["danger_eval"],
        "spend_delta": p9["spend_time"] - alt["spend_time"],
        "safety_margin_delta": p9["normalized_intercept_margin"] - alt["normalized_intercept_margin"],
        "ball_x_gap": p9["ball_x_term"] - alt["ball_x_term"],
        "abs_y_gap": p9["target_abs_y"] - alt["target_abs_y"],
        "dist_to_goal_gap": p9["target_dist_to_goal"] - alt["target_dist_to_goal"],
        "lane_change": lane_change,
        "receiver_mark_gap": mark_gap,
    }


def classify_why(p9: dict, alt: dict, deltas: dict, tr: dict) -> str:
    score_gap = deltas["score_gap"]
    if score_gap <= 0.5:
        return "unknown"

    base_gap = deltas["base_gap"]
    danger_delta = deltas["danger_delta"]
    spend_delta = deltas["spend_delta"]
    margin_delta = deltas["safety_margin_delta"]
    mark_gap = deltas["receiver_mark_gap"]
    ball_x_gap = deltas["ball_x_gap"]
    trap_score = float(tr.get("trap_risk_score", 0))

    if p9["can_shoot_bonus"] > 0.5 or p9["open_angle_bonus"] > 0.5:
        return "can_shoot_bonus"
    if alt.get("pass_direction") == "backward" and base_gap > 2.0 and base_gap >= score_gap * 0.35:
        return "alternative_backward_base_penalty"
    if ball_x_gap > 2.0 and base_gap >= score_gap * 0.35:
        return "pass9_higher_ball_x"
    if alt["ball_x_term"] < p9["ball_x_term"] - 3.0 and base_gap > 1.0:
        return "alternative_low_ball_x"
    if danger_delta < -1.0 and abs(danger_delta) >= score_gap * 0.15:
        return "pass9_lower_danger"
    if spend_delta < -1:
        return "pass9_lower_spend"
    if mark_gap != -1.0 and mark_gap < -1.0:
        return "pass9_receiver_less_marked"
    if margin_delta > 1:
        return "pass9_higher_safety_margin"
    if base_gap > 1.0:
        return "pass9_higher_ball_x"
    if trap_score >= 2.0 and score_gap > 5.0:
        return "evaluator_ignores_trap_risk"
    return "unknown"


def load_score_outlier_events(roots: list[str]) -> list[dict]:
    events: list[dict] = []
    seen: set[tuple[str, int, int]] = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for match_dir in list_matches(root):
            if not read_validation(match_dir):
                continue
            match = os.path.basename(match_dir)
            for f in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
                for r in load_jsonl(f):
                    t = r.get("type")
                    if t not in (
                        "pre_trap_pass_to_9_score_outlier_audit",
                        "pre_trap_pass_to_9_decision_audit",
                    ):
                        continue
                    key = (match, int(r.get("anchor_cycle", r.get("cycle", -1))), int(r.get("passer_unum", 0)))
                    if key in seen and t == "pre_trap_pass_to_9_decision_audit":
                        continue
                    if t == "pre_trap_pass_to_9_score_outlier_audit":
                        seen.add(key)
                    r["_match"] = match
                    r["_batch"] = os.path.basename(root.rstrip("/"))
                    r["_source_type"] = t
                    events.append(r)
    return events


@dataclass
class OutlierCase:
    match: str
    cycle: int
    passer: int
    batch: str
    source: str
    classification: str
    why: str
    alt_category: str
    p9: dict[str, Any]
    alt: dict[str, Any]
    deltas: dict[str, Any]
    trap_confirmed: bool
    lost1: bool
    lost3: bool
    lost5: bool
    trap_risk_score: float
    raw: dict[str, Any] = field(repr=False)


def build_cases(events: list[dict]) -> tuple[list[OutlierCase], dict[tuple[str, int, int], dict]]:
    outlier_by_key: dict[tuple[str, int, int], dict] = {}
    decision_by_key: dict[tuple[str, int, int], dict] = {}
    for ev in events:
        key = (ev["_match"], int(ev.get("anchor_cycle", ev.get("cycle", -1))), int(ev.get("passer_unum", 0)))
        if ev["_source_type"] == "pre_trap_pass_to_9_score_outlier_audit":
            outlier_by_key[key] = ev
        else:
            decision_by_key[key] = ev

    merged: dict[tuple[str, int, int], dict] = dict(decision_by_key)
    for key, ev in outlier_by_key.items():
        base = decision_by_key.get(key, {})
        merged[key] = {**base, **ev, "_source_type": ev["_source_type"]}
        for h in (1, 3, 5, 10, 20):
            fk = f"followup_after_{h}"
            if fk in base and fk not in ev:
                merged[key][fk] = base[fk]
        if "trap_risk" in ev and "trap_risk" in base:
            tr = dict(base["trap_risk"])
            tr.update(ev["trap_risk"])
            merged[key]["trap_risk"] = tr

    cases: list[OutlierCase] = []
    for key, ev in merged.items():
        if ev.get("_source_type") != "pre_trap_pass_to_9_score_outlier_audit":
            continue
        tr = trap_risk(ev)

        p9 = normalize_side(ev.get("selected_pass9") or {})
        alt_raw = ev.get("best_safe_alternative") or {}
        alt = normalize_side(alt_raw)
        alt_cat = str(ev.get("best_safe_category", "unknown"))
        deltas = ev.get("deltas") or compute_deltas(p9, alt)
        why = str(ev.get("why_pass9_wins", classify_why(p9, alt, deltas, tr)))

        if float(deltas.get("score_gap", 0)) <= 0:
            continue

        cases.append(
            OutlierCase(
                match=ev["_match"],
                cycle=int(ev.get("anchor_cycle", ev.get("cycle", -1))),
                passer=int(ev.get("passer_unum", 0)),
                batch=ev["_batch"],
                source=ev["_source_type"],
                classification=str(ev.get("classification", "")),
                why=why,
                alt_category=alt_cat,
                p9=p9,
                alt=alt,
                deltas=deltas,
                trap_confirmed=bool(tr.get("trap_confirmed")),
                lost1=bool(follow(ev, 1).get("lost_possession")),
                lost3=bool(follow(ev, 3).get("lost_possession")),
                lost5=bool(follow(ev, 5).get("lost_possession")),
                trap_risk_score=float(tr.get("trap_risk_score", 0)),
                raw=ev,
            )
        )
    return cases, outlier_by_key


def fmt_case(c: OutlierCase, extra: str = "") -> str:
    d = c.deltas
    return (
        f"{c.match} c{c.cycle} u{c.passer} gap={d['score_gap']:.2f} "
        f"base={d['base_gap']:.2f} why={c.why} alt={c.alt_category} "
        f"lost+1={c.lost1} trap={c.trap_confirmed} {extra}"
    )


def term_delta(p9: dict, alt: dict, key: str) -> float:
    return float(p9.get(key, 0)) - float(alt.get(key, 0))


def print_report(
    roots: list[str],
    cases: list[OutlierCase],
    events: list[dict],
    outlier_by_key: dict[tuple[str, int, int], dict],
) -> None:
    n_src = Counter(e["_source_type"] for e in events)
    n_outlier = n_src.get("pre_trap_pass_to_9_score_outlier_audit", 0)
    n_decision = n_src.get("pre_trap_pass_to_9_decision_audit", 0)
    wing_decision = sum(1 for e in events if e["_source_type"] == "pre_trap_pass_to_9_decision_audit" and trap_risk(e).get("target_wing_35_60"))

    print("=== PreTrapPassTo9ScoreOutlierAudit (C++ validated) ===\n")

    print("A. Lotes analisados")
    for r in roots:
        nv = sum(1 for d in list_matches(r) if read_validation(d)) if os.path.isdir(r) else 0
        ni = sum(1 for d in list_matches(r) if os.path.isdir(d) and not read_validation(d)) if os.path.isdir(r) else 0
        print(f"  {r}  valid={nv} invalid_removed={ni}")
    print(f"  score_outlier_events={n_outlier}  decision_audit_events={n_decision}")

    print("\nB. Partidas válidas / eventos")
    print(f"  pre_trap_pass_to_9_score_outlier_audit: {n_outlier}")
    print(f"  pass_to_9 wing 35-60 (decision audit): {wing_decision}")
    print(f"  score_outlier com score_gap>0: {len(cases)}")

    gaps = [c.deltas["score_gap"] for c in cases]
    bases = [c.deltas["base_gap"] for c in cases]
    print("\nC. Trap / perda de posse (score_outlier + followup merged)")
    print(f"  trap confirmada: {sum(1 for c in cases if c.trap_confirmed)}/{len(cases) or n_outlier}")
    print(f"  lost+1: {sum(1 for c in cases if c.lost1)}/{len(cases) or n_outlier}")
    print(f"  lost+3: {sum(1 for c in cases if c.lost3)}/{len(cases) or n_outlier}")
    print(f"  lost+5: {sum(1 for c in cases if c.lost5)}/{len(cases) or n_outlier}")

    print("\nD. Score gap pass9 vs best safe alternative")
    if gaps:
        print(f"  median score_gap={median(gaps):.2f} mean={mean(gaps):.2f}")
        print(f"  median base_gap={median(bases):.2f} mean={mean(bases):.2f}")
    else:
        print("  (sem casos com score_gap>0)")

    term_keys = (
        ("ball_x_term", "ball_x_gap"),
        ("dist_goal_term", "dist_goal_term"),
        ("out_channel_term", "out_channel"),
        ("goal_line_term", "goal_line"),
        ("can_shoot_bonus", "can_shoot"),
    )
    print("\nE. Decomposição real (median pass9 − alt)")
    for field, label in term_keys:
        vals = [term_delta(c.p9, c.alt, field) for c in cases]
        if vals:
            print(f"  {label}: median={median(vals):.2f} mean={mean(vals):.2f}")
    if cases:
        dvals = [c.deltas["danger_delta"] for c in cases]
        svals = [c.deltas["spend_delta"] for c in cases]
        mvals = [c.deltas["safety_margin_delta"] for c in cases]
        print(f"  danger_eval delta: median={median(dvals):.2f}")
        print(f"  spend_time delta: median={median(svals):.1f}")
        print(f"  safety margin delta: median={median(mvals):.1f}")

    why_ctr = Counter(c.why for c in cases)
    print("\nF. Motivo dominante do gap")
    for w in WHY_LABELS:
        if why_ctr.get(w):
            print(f"  {w}: {why_ctr[w]}/{len(cases)}")

    print("\nG. Por alimentador")
    for passer, label in ((11, "u11→p9"), (10, "u10→p9"), (None, "outros→p9")):
        sub = [c for c in cases if (c.passer == passer if passer else c.passer not in (10, 11))]
        if not sub:
            print(f"  {label}: 0")
            continue
        w = Counter(c.why for c in sub).most_common(1)[0][0]
        print(f"  {label}: {len(sub)} gap_med={median([c.deltas['score_gap'] for c in sub]):.2f} why_top={w}")

    print("\nH. Alternativas seguras mais comuns")
    for cat, n in Counter(c.alt_category for c in cases).most_common():
        print(f"  {cat}: {n}/{len(cases)}")

    ball_x_dom = sum(
        1
        for c in cases
        if c.why in ("pass9_higher_ball_x", "alternative_low_ball_x", "alternative_backward_base_penalty")
    )
    print("\nI. Confirmar / refutar hipóteses")
    print(f"  evaluator premia ball_x do pass9: {ball_x_dom}/{len(cases)} casos explicados por base/ball_x")
    print(f"  alt safe perde por base backward: {why_ctr.get('alternative_backward_base_penalty', 0)}/{len(cases)}")
    print(f"  trap risk no score: trap_risk>=2 em {sum(1 for c in cases if c.trap_risk_score>=2)}/{len(cases)}, "
          f"mas evaluator_ignores_trap_risk={why_ctr.get('evaluator_ignores_trap_risk', 0)}")
    bx = [term_delta(c.p9, c.alt, "ball_x_term") for c in cases]
    if bx and median(bx) and median(bx) > 2:
        print("  CONFIRMADO: ball_x_term mediano pass9 > alt (+{:.2f})".format(median(bx)))

    print("\nJ. Próximo passo recomendado")
    if n_outlier < 30:
        print("  - Coletar mais eventos ou revisar emissão C++.")
    elif ball_x_dom >= len(cases) * 0.6:
        print("  - Desenhar A/B local PassTo9TrapRiskPenalty (wing 35-60, só com alt safe).")
        print("  - Não alterar scoring global; penalty local no pass9.")
    else:
        print("  - Investigar suporte/posicionamento antes de penalty.")
    print("  - Pausar se amostra continuar ambígua.")

    if not cases:
        return

    ranked_gap = sorted(cases, key=lambda c: -c.deltas["score_gap"])
    print("\n  --- Top 10 maiores score_gap (decomposição C++) ---")
    for i, c in enumerate(ranked_gap[:10], 1):
        p9, alt = c.p9, c.alt
        print(
            f"  {i}. {fmt_case(c)} "
            f"ball_x={term_delta(p9, alt, 'ball_x_term'):.1f} "
            f"danger={c.deltas['danger_delta']:.1f} spend={c.deltas['spend_delta']}"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="PreTrapPassTo9 score outlier audit")
    ap.add_argument("--roots", nargs="+", default=DEFAULT_ROOTS)
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)] or DEFAULT_ROOTS
    events = load_score_outlier_events(roots)
    cases, outlier_by_key = build_cases(events)
    print_report(roots, cases, events, outlier_by_key)


if __name__ == "__main__":
    main()
