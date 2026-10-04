#!/usr/bin/env python3
"""PreTrapPassTo9DecisionAudit — analyze dedicated C++ pass-to-9 trap audit events."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

DEFAULT_ROOT = "/tmp/pv_debug/batch_runs/pre_trap_pass_to_9_decision_20260529"

ALT_KEYS = (
    "best_safe_recycle",
    "best_safe_switch",
    "best_safe_pass_10",
    "best_safe_pass_11",
    "best_safe_pass_5_6_7_8",
    "best_safe_forward_non9",
    "best_safe_central_or_halfspace",
    "best_dribble",
    "best_hold",
)

CLASS_LABELS = (
    "pass_to_9_best_available",
    "pass_to_9_chosen_despite_safe_recycle",
    "pass_to_9_chosen_despite_safe_switch",
    "pass_to_9_chosen_despite_safe_forward_non9",
    "pass_to_9_chosen_despite_safe_central",
    "pass_to_9_score_outlier",
    "pass_to_9_high_trap_risk_no_alternative",
    "pass_to_9_high_trap_risk_with_alternative",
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


def list_matches(root: str) -> list[str]:
    return sorted(glob.glob(os.path.join(root, "match_*")))


def read_validation(match_dir: str) -> bool:
    path = os.path.join(match_dir, "archive_validation.json")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as f:
        return bool(json.load(f).get("valid"))


def load_events(roots: list[str]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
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
                    if r.get("type") != "pre_trap_pass_to_9_decision_audit":
                        continue
                    key = (match, int(r.get("anchor_cycle", r.get("cycle", -1))), int(r.get("passer_unum", 0)))
                    if key in seen:
                        continue
                    seen.add(key)
                    r["_match"] = match
                    r["_batch"] = os.path.basename(root.rstrip("/"))
                    events.append(r)
    return events


def alt_exists_safe(ev: dict, key: str) -> bool:
    alt = ev.get(key) or {}
    return bool(alt.get("exists") and alt.get("safe_with_noise"))


def follow(ev: dict, h: int) -> dict:
    return ev.get(f"followup_after_{h}") or {}


def median(vals: list[float]) -> float | None:
    return statistics.median(vals) if vals else None


@dataclass
class AuditRecord:
    raw: dict[str, Any]
    match: str
    cycle: int
    passer: int
    classification: str
    trap_risk: dict[str, Any]
    counterfactual: dict[str, bool]
    severity: float = 0.0


def normalize(events: list[dict]) -> list[AuditRecord]:
    out: list[AuditRecord] = []
    for ev in events:
        tr = ev.get("trap_risk") or {}
        fu1 = follow(ev, 1)
        sev = float(tr.get("trap_risk_score", 0))
        if fu1.get("lost_possession"):
            sev += 5
        if tr.get("trap_confirmed"):
            sev += 3
        out.append(
            AuditRecord(
                raw=ev,
                match=ev["_match"],
                cycle=int(ev.get("anchor_cycle", ev.get("cycle", -1))),
                passer=int(ev.get("passer_unum", 0)),
                classification=str(ev.get("classification", "unknown")),
                trap_risk=tr,
                counterfactual=ev.get("counterfactual") or {},
                severity=sev,
            )
        )
    return out


def print_report(roots: list[str], records: list[AuditRecord]) -> None:
    print("=== PreTrapPassTo9DecisionAudit (C++ dedicated) ===\n")

    print("A. Lote analisado")
    for r in roots:
        nv = sum(1 for d in list_matches(r) if read_validation(d)) if os.path.isdir(r) else 0
        print(f"  {r}  valid_matches={nv}")
    print(f"  events={len(records)}")

    wing = [x for x in records if x.trap_risk.get("target_wing_35_60")]
    print(f"\nB. Passes para 9 em wing 35–60 (predicted)")
    print(f"  total={len(wing)}/{len(records)}")

    trapped = [x for x in records if x.trap_risk.get("trap_confirmed")]
    print(f"\nC. Viraram trap bloqueada (confirmada +3..+20)")
    print(f"  total={len(trapped)}/{len(records)}")

    print(f"\nD. Perda de posse follow-up")
    for h in (1, 3, 5):
        n = sum(1 for x in records if follow(x.raw, h).get("lost_possession"))
        print(f"  +{h}: {n}/{len(records)}")

    print(f"\nE. Quem passa para o 9")
    for u, n in Counter(x.passer for x in records).most_common():
        print(f"  player_{u:02d}: {n}")

    print(f"\nF. Alternativas seguras por categoria (exists+safeWithNoise)")
    for k in ALT_KEYS:
        n = sum(1 for x in records if alt_exists_safe(x.raw, k))
        print(f"  {k}: {n}/{len(records)}")

    print(f"\nG. Score pass9 vs alternativas (gap mediano selected - alt)")
    gaps: dict[str, list[float]] = {k: [] for k in ALT_KEYS}
    for x in records:
        sel = float(x.raw.get("selected_score", 0))
        for k in ALT_KEYS:
            alt = x.raw.get(k) or {}
            if alt.get("exists"):
                gaps[k].append(sel - float(alt.get("score", 0)))
    for k in ALT_KEYS:
        if gaps[k]:
            print(f"  {k}: median={median(gaps[k]):.2f} n={len(gaps[k])}")

    cls = Counter(x.classification for x in records)
    print(f"\nH. pass_to_9_best_available / high risk")
    print(f"  best_available: {cls.get('pass_to_9_best_available', 0)}")
    print(f"  high_trap_risk_no_alternative: {cls.get('pass_to_9_high_trap_risk_no_alternative', 0)}")
    print(f"  high_trap_risk_with_alternative: {cls.get('pass_to_9_high_trap_risk_with_alternative', 0)}")

    print(f"\nI. Escolheu 9 apesar de alternativa safe")
    despite = sum(
        1
        for x in records
        if x.classification.startswith("pass_to_9_chosen_despite")
        or x.classification == "pass_to_9_high_trap_risk_with_alternative"
    )
    print(f"  total={despite}/{len(records)}")
    for lab in CLASS_LABELS:
        if lab.startswith("pass_to_9_chosen_despite") and cls.get(lab):
            print(f"    {lab}: {cls[lab]}")

    print(f"\nJ. Contrafactuais trap_risk penalty")
    cf_keys = [
        "would_avoid_pass9_if_trap_risk_penalty_minus_1",
        "would_avoid_pass9_if_trap_risk_penalty_minus_2",
        "would_avoid_pass9_if_trap_risk_penalty_minus_3",
        "would_avoid_pass9_if_trap_risk_penalty_minus_5",
        "would_choose_recycle_if_bonus_plus_2",
        "would_choose_best_non9_if_bonus_plus_2",
    ]
    for k in cf_keys:
        n = sum(1 for x in records if x.counterfactual.get(k))
        print(f"  {k}: {n}/{len(records)}")

    print(f"\nK. Top 20 passes para 9 mais problemáticos")
    ranked = sorted(records, key=lambda x: -x.severity)
    for i, x in enumerate(ranked[:20], 1):
        tr = x.trap_risk
        fu1 = follow(x.raw, 1)
        rec = x.raw.get("best_safe_recycle") or {}
        print(
            f"  {i}. {x.match} c{x.cycle} passer=u{x.passer} "
            f"cls={x.classification} risk={tr.get('trap_risk_score', 0):.1f} "
            f"confirmed={tr.get('trap_confirmed')} lost+1={fu1.get('lost_possession')} "
            f"recycle_safe={bool(rec.get('exists') and rec.get('safe_with_noise'))} "
            f"score={x.raw.get('selected_score', 0):.2f}"
        )

    print(f"\nL. Diagnóstico")
    if not records:
        print("  - Sem eventos; rodar coleta com binário novo.")
    else:
        no_alt = cls.get("pass_to_9_high_trap_risk_no_alternative", 0) + cls.get(
            "pass_to_9_best_available", 0
        )
        if no_alt >= len(records) * 0.5:
            print("  - Muitos casos sem alternativa safe no grafo completo (firstStepCandidates).")
        if Counter(x.passer for x in records).get(11, 0) >= len(records) * 0.4:
            print("  - player_11 continua principal alimentador do 9 na wing.")
        if despite >= len(records) * 0.2:
            print("  - Havia alternativa safe mas score escolheu pass9.")
        if sum(1 for x in records if alt_exists_safe(x.raw, "best_safe_recycle")) >= len(records) * 0.2:
            print("  - Recycle safe aparece no audit dedicado (vs 0 no top-5 antigo).")
        cf2 = sum(1 for x in records if x.counterfactual.get("would_avoid_pass9_if_trap_risk_penalty_minus_2"))
        if cf2 >= len(records) * 0.25:
            print(f"  - Penalidade trap_risk -2 evitaría {cf2}/{len(records)} passes (offline).")
        print("  - Evitar alimentar p9 na wing antes de recycle preference na trap.")

    print(f"\nM. Próximo experimento (sem implementar)")
    print("  1) Comparar este audit vs reconstrução top-5: alternativas safe aparecem?")
    print("  2) Se despite_* domina: testar trap_risk penalty no passe (não A/B recycle trap).")
    print("  3) Se no_alternative domina: suporte/circulação antes do passe para 9.")


def main() -> None:
    ap = argparse.ArgumentParser(description="PreTrapPassTo9DecisionAudit analyzer")
    ap.add_argument("--roots", nargs="+", default=[DEFAULT_ROOT])
    args = ap.parse_args()
    roots = [r for r in args.roots if os.path.isdir(r)]
    events = load_events(roots)
    records = normalize(events)
    print_report(roots, records)


if __name__ == "__main__":
    main()
