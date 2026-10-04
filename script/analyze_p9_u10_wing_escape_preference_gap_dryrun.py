#!/usr/bin/env python3
"""
Offline gap-threshold dry-run for P9→U10 wing escape preference.

Replays logged audit scores only — does NOT change runtime behavior.
Primary source: p9_u10_wing_escape_preference_audit
Secondary enrich: p9_to_u10_escape_chain_score_audit (ball_x_gap)
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_to_u10_safe_but_not_selected as sba  # noqa: E402

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_sanity_20260627_133735"
)

FOLLOWUP_H = (1, 3, 5, 10)
MARK_THRESHOLDS = (5.0, 6.0, 7.0)
SENTINEL = -1.0e10


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def vec_xy(v: Any) -> tuple[float, float] | None:
    return sba.vec_xy(v)


def quantile(vals: list[float], q: float) -> float:
    if not vals:
        return float("nan")
    s = sorted(vals)
    if len(s) == 1:
        return s[0]
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def load_jsonl(path: str) -> list[dict]:
    return sba.load_jsonl(path)


def dedupe_audits(rows: list[dict]) -> list[dict]:
    by: dict[tuple[str, int], dict] = {}
    for r in rows:
        match = r.get("_match", "")
        cyc = int(r["cycle"])
        key = (match, cyc)
        prev = by.get(key)
        if prev is None or r.get("followup_after_1"):
            by[key] = r
    return list(by.values())


def load_batch_events(root: str) -> tuple[list[dict], dict[tuple[str, int], dict]]:
    audits: list[dict] = []
    score_by_key: dict[tuple[str, int], dict] = {}

    for match_dir in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(match_dir)
        dec = load_jsonl(os.path.join(match_dir, "player_09_decision.jsonl"))
        for r in dec:
            cyc = int(r.get("cycle", -1))
            if r.get("type") == "p9_u10_wing_escape_preference_audit":
                r["_match"] = match
                r["_match_dir"] = match_dir
                audits.append(r)
            elif r.get("type") == "p9_to_u10_escape_chain_score_audit":
                score_by_key[(match, cyc)] = r

    return dedupe_audits(audits), score_by_key


@dataclass
class GapEvent:
    batch: str
    match: str
    cycle: int
    pass_score: float
    selected_score: float
    score_gap: float
    ball_x_gap: float
    safe: bool
    context_eligible: bool
    rejected_reason: str
    selected_before_type: str
    selected_target_lane: str
    selected_wing_dribble: bool
    selected_pass_lateral: bool
    target_lane: str
    u10_lane: str
    u10_mark_dist: float
    target_mark_dist: float
    receiver_marked: bool
    opponent_intercept: bool
    congestion: bool
    presupport_active: bool
    isolation_context: bool
    rank_before: int
    followup_selected: dict[int, dict] = field(default_factory=dict)
    followup_audit: dict[int, dict] = field(default_factory=dict)

    def bonus_value(self, cap: float, max_gap: float) -> float:
        if self.score_gap > max_gap + 1e-9:
            return 0.0
        if self.ball_x_gap > SENTINEL / 10:
            return min(cap, max(0.0, self.ball_x_gap))
        return cap

    def would_flip(self, max_gap: float, cap: float) -> bool:
        bonus = self.bonus_value(cap, max_gap)
        if bonus <= 1e-9:
            return False
        return self.pass_score + bonus > self.selected_score + 1e-9

    def any_risk(self) -> bool:
        return (
            not self.safe
            or self.receiver_marked
            or self.opponent_intercept
            or self.congestion
        )

    def followup_sel(self, h: int) -> dict:
        return self.followup_audit.get(h) or self.followup_selected.get(h) or {}

    def selected_keeps_wing_at(self, h: int) -> bool:
        fu = self.followup_sel(h)
        return bool(fu.get("ball_wing") or fu.get("ball_in_wing"))

    def stagnant_or_trap_at(self, h: int) -> bool:
        fu = self.followup_sel(h)
        return bool(fu.get("stagnant") or fu.get("trap"))

    def lost_at(self, h: int) -> bool:
        fu = self.followup_sel(h)
        return bool(fu.get("lost_possession") or fu.get("lost"))


def build_gap_event(
    batch: str,
    r: dict,
    score_by_key: dict[tuple[str, int], dict],
    idx: dict[str, Any] | None,
) -> GapEvent:
    match = r["_match"]
    cyc = int(r["cycle"])
    key = (match, cyc)

    pass_score = float(r.get("p9_u10_score_before") or 0)
    selected_score = float(r.get("selected_before_score") or 0)
    score_gap = float(r.get("score_gap_before") if r.get("score_gap_before") is not None else selected_score - pass_score)

    ball_x_gap = float(r.get("ball_x_gap") if r.get("ball_x_gap") is not None else SENTINEL)
    if ball_x_gap <= SENTINEL / 10:
        sc = score_by_key.get(key)
        if sc:
            ball_x_gap = float((sc.get("score_component_gap") or {}).get("ball_x_term") or SENTINEL)

    sel_tgt = vec_xy(r.get("selected_before_target"))
    sel_lane = lane_from_y(sel_tgt[1]) if sel_tgt else "unknown"
    sel_type = str(r.get("selected_before_type") or "")
    wing_dribble = sel_type == "dribble" and sel_lane == "wing"
    pass_lateral = sel_type == "pass" and sel_lane == "wing"

    u10_mark = float(r.get("u10_mark_dist") if r.get("u10_mark_dist") is not None else -1)
    target_mark = float(r.get("target_mark_dist") if r.get("target_mark_dist") is not None else -1)
    safe = bool(r.get("safe"))

    receiver_marked = (
        (u10_mark >= 0 and u10_mark < 5.0)
        or (target_mark >= 0 and target_mark < 5.0)
    )
    opponent_intercept = not safe

    followup_audit: dict[int, dict] = {}
    for h in FOLLOWUP_H:
        block = r.get(f"followup_after_{h}")
        if isinstance(block, dict) and block:
            followup_audit[h] = block

    followup_selected: dict[int, dict] = {}
    if idx:
        for h in FOLLOWUP_H:
            followup_selected[h] = sba.followup_state(idx, cyc, h)

    return GapEvent(
        batch=batch,
        match=match,
        cycle=cyc,
        pass_score=pass_score,
        selected_score=selected_score,
        score_gap=score_gap,
        ball_x_gap=ball_x_gap,
        safe=safe,
        context_eligible=bool(r.get("context_eligible")),
        rejected_reason=str(r.get("rejected_reason_if_no_bonus") or ""),
        selected_before_type=sel_type,
        selected_target_lane=sel_lane,
        selected_wing_dribble=wing_dribble,
        selected_pass_lateral=pass_lateral,
        target_lane=str(r.get("target_lane") or ""),
        u10_lane=str(r.get("u10_lane") or ""),
        u10_mark_dist=u10_mark,
        target_mark_dist=target_mark,
        receiver_marked=receiver_marked,
        opponent_intercept=opponent_intercept,
        congestion=False,
        presupport_active=bool(r.get("presupport_active")),
        isolation_context=bool(r.get("isolation_context")),
        rank_before=int(r.get("rank_before") or -1),
        followup_selected=followup_selected,
        followup_audit=followup_audit,
    )


def policy_c_base(ev: GapEvent, max_gap: float) -> bool:
    if not ev.safe:
        return False
    if not ev.selected_wing_dribble:
        return False
    if ev.u10_mark_dist >= 0 and ev.u10_mark_dist < 5.0:
        return False
    if ev.target_lane not in ("center", "half_space"):
        return False
    if ev.receiver_marked:
        return False
    if ev.opponent_intercept:
        return False
    if ev.score_gap > max_gap + 1e-9:
        return False
    return True


def policy_d_extra(ev: GapEvent) -> bool:
    wing_h = any(ev.selected_keeps_wing_at(h) for h in (3, 5))
    trap_h = any(ev.stagnant_or_trap_at(h) for h in (3, 5))
    return wing_h or trap_h


@dataclass
class SimResult:
    name: str
    param: str
    eligible: int = 0
    bonus_applied: int = 0
    flips: int = 0
    flip_vs_wing_dribble: int = 0
    flip_vs_pass_lateral: int = 0
    gap_mean: float = float("nan")
    gap_max: float = float("nan")
    ball_x_mean: float = float("nan")
    mark_ge: dict[float, int] = field(default_factory=dict)
    target_mark_ge: dict[float, int] = field(default_factory=dict)
    risk_counts: Counter = field(default_factory=Counter)
    followup_flip: dict[str, int] = field(default_factory=dict)
    flip_details: list[dict] = field(default_factory=list)


def simulate_policy(
    events: list[GapEvent],
    name: str,
    param: str,
    max_gap: float,
    cap: float,
    pool_filter: Callable[[GapEvent], bool] | None = None,
) -> SimResult:
    res = SimResult(name=name, param=param)
    for th in MARK_THRESHOLDS:
        res.mark_ge[th] = 0
        res.target_mark_ge[th] = 0

    pool = events
    if pool_filter:
        pool = [e for e in events if pool_filter(e)]

    flipped: list[GapEvent] = []
    for ev in pool:
        res.eligible += 1
        bonus = ev.bonus_value(cap, max_gap)
        if bonus > 1e-9 and ev.score_gap <= max_gap + 1e-9:
            res.bonus_applied += 1
        if ev.would_flip(max_gap, cap):
            flipped.append(ev)
            res.flips += 1
            if ev.selected_wing_dribble:
                res.flip_vs_wing_dribble += 1
            if ev.selected_pass_lateral:
                res.flip_vs_pass_lateral += 1
            for th in MARK_THRESHOLDS:
                if ev.u10_mark_dist >= th:
                    res.mark_ge[th] += 1
                if ev.target_mark_dist >= th:
                    res.target_mark_ge[th] += 1
            if not ev.safe:
                res.risk_counts["unsafe"] += 1
            if ev.receiver_marked:
                res.risk_counts["receiver_marked"] += 1
            if ev.opponent_intercept:
                res.risk_counts["opponent_can_intercept"] += 1
            if ev.congestion:
                res.risk_counts["congestion"] += 1
            for h in FOLLOWUP_H:
                if ev.lost_at(h):
                    res.risk_counts[f"lost_followup+{h}"] += 1

    if flipped:
        gaps = [e.score_gap for e in flipped]
        bx = [e.ball_x_gap for e in flipped if e.ball_x_gap > SENTINEL / 10]
        res.gap_mean = statistics.mean(gaps)
        res.gap_max = max(gaps)
        res.ball_x_mean = statistics.mean(bx) if bx else float("nan")

        for label, pred in (
            ("kept", lambda e, h: e.followup_sel(h).get("possession_kept")),
            ("wing", lambda e, h: e.selected_keeps_wing_at(h)),
            ("center_hs", lambda e, h: bool(
                e.followup_sel(h).get("ball_center_half_space")
                or e.followup_sel(h).get("ball_center_or_half_space")
            )),
            ("stagnant", lambda e, h: e.stagnant_or_trap_at(h) and e.followup_sel(h).get("stagnant")),
            ("trap", lambda e, h: e.stagnant_or_trap_at(h) and e.followup_sel(h).get("trap")),
            ("lost", lambda e, h: e.lost_at(h)),
        ):
            for h in FOLLOWUP_H:
                n = sum(1 for e in flipped if pred(e, h))
                res.followup_flip[f"{label}+{h}"] = n

        for ev in flipped:
            res.flip_details.append(
                {
                    "match": ev.match,
                    "cycle": ev.cycle,
                    "score_gap": ev.score_gap,
                    "ball_x_gap": ev.ball_x_gap,
                    "bonus": ev.bonus_value(cap, max_gap),
                    "selected": ev.selected_before_type,
                    "u10_mark": ev.u10_mark_dist,
                    "target_lane": ev.target_lane,
                }
            )

    return res


def print_policy_block(title: str, results: list[SimResult]) -> None:
    print(title)
    for r in results:
        print(f"  [{r.param}] eligible={r.eligible} bonus={r.bonus_applied} flips={r.flips} "
              f"vs_wing_drib={r.flip_vs_wing_dribble} vs_pass_lat={r.flip_vs_pass_lateral}")
        if r.flips:
            print(f"    gap mean={r.gap_mean:.2f} max={r.gap_max:.2f} ball_x mean={r.ball_x_mean:.2f}")
            print(f"    u10 mark>={MARK_THRESHOLDS}: "
                  + " ".join(f"{k}:{r.mark_ge[k]}" for k in MARK_THRESHOLDS))
            print(f"    target mark>={MARK_THRESHOLDS}: "
                  + " ".join(f"{k}:{r.target_mark_ge[k]}" for k in MARK_THRESHOLDS))
            if r.risk_counts:
                print(f"    risks: {dict(r.risk_counts)}")
            fu_line = []
            for h in FOLLOWUP_H:
                kept = r.followup_flip.get(f"kept+{h}", 0)
                wing = r.followup_flip.get(f"wing+{h}", 0)
                chs = r.followup_flip.get(f"center_hs+{h}", 0)
                stag = r.followup_flip.get(f"stagnant+{h}", 0)
                trap = r.followup_flip.get(f"trap+{h}", 0)
                lost = r.followup_flip.get(f"lost+{h}", 0)
                fu_line.append(
                    f"+{h}(kept={kept}/{r.flips} wing={wing} chs={chs} stag={stag} trap={trap} lost={lost})"
                )
            print(f"    follow-up selected: {' | '.join(fu_line)}")
    print()


def top_flips(events: list[GapEvent], max_gap: float, cap: float, n: int = 8) -> list[dict]:
    rows = []
    for ev in events:
        if not ev.safe or not ev.selected_wing_dribble:
            continue
        if not ev.would_flip(max_gap, cap):
            continue
        rows.append(
            {
                "match": ev.match,
                "cycle": ev.cycle,
                "score_gap": round(ev.score_gap, 3),
                "ball_x_gap": round(ev.ball_x_gap, 3) if ev.ball_x_gap > SENTINEL / 10 else None,
                "bonus": round(ev.bonus_value(cap, max_gap), 3),
                "u10_mark": ev.u10_mark_dist,
                "target_lane": ev.target_lane,
                "rejected_runtime": ev.rejected_reason,
            }
        )
    rows.sort(key=lambda x: x["score_gap"], reverse=True)
    return rows[:n]


def no_flip_even_at_7(events: list[GapEvent]) -> list[dict]:
    out = []
    for ev in events:
        if not ev.safe or not ev.selected_wing_dribble:
            continue
        if ev.would_flip(7.0, 7.0):
            continue
        out.append(
            {
                "match": ev.match,
                "cycle": ev.cycle,
                "score_gap": round(ev.score_gap, 3),
                "reason": ev.rejected_reason,
                "target_lane": ev.target_lane,
                "u10_mark": ev.u10_mark_dist,
            }
        )
    out.sort(key=lambda x: -x["score_gap"])
    return out


def print_report(root: str) -> None:
    batch_label = os.path.basename(root.rstrip("/"))
    raw_audits, score_by_key = load_batch_events(root)

    idx_cache: dict[str, dict[str, Any]] = {}
    events: list[GapEvent] = []
    for r in raw_audits:
        md = r.get("_match_dir", "")
        if md and md not in idx_cache:
            idx_cache[md] = sba.load_match_index(md)
        idx = idx_cache.get(md)
        events.append(build_gap_event(batch_label, r, score_by_key, idx))

    safe_events = [e for e in events if e.safe]
    wing_safe = [e for e in safe_events if e.selected_wing_dribble]
    gaps_all = [e.score_gap for e in events if e.score_gap < SENTINEL / 10]
    gaps_wing = [e.score_gap for e in wing_safe]

    print("=== P9U10 Wing Escape Preference — Gap Dry-Run ===\n")

    print("A. Batch analisado")
    print(f"  {root}\n")

    print("B. Eventos auditados")
    print(f"  raw={len(raw_audits)} deduped={len(events)} score_audit_enrich={len(score_by_key)}\n")

    print("C. Elegíveis")
    print(f"  context_eligible={sum(1 for e in events if e.context_eligible)}")
    print(f"  safe={len(safe_events)} safe+wing_dribble_before={len(wing_safe)}")
    print(f"  presupport_or_isolation: presupport={sum(1 for e in events if e.presupport_active)} "
          f"isolation={sum(1 for e in events if e.isolation_context)}\n")

    print("D. Distribuição score_gap (safe + wing dribble before, n={})".format(len(gaps_wing)))
    if gaps_wing:
        print(f"  min={min(gaps_wing):.2f} p25={quantile(gaps_wing, 0.25):.2f} "
              f"med={statistics.median(gaps_wing):.2f} p75={quantile(gaps_wing, 0.75):.2f} "
              f"max={max(gaps_wing):.2f}")
    if gaps_all:
        print(f"  (all audits n={len(gaps_all)} med={statistics.median(gaps_all):.2f})")
    print()

    # Policy A
    policy_a = [
        simulate_policy(
            wing_safe,
            "A",
            f"MaxGap={g} cap=5",
            max_gap=g,
            cap=5.0,
        )
        for g in (5.0, 5.5, 6.0, 6.5, 7.0)
    ]
    print_policy_block("E. Política A — MaxGap sweep (cap=5)", policy_a)

    # Policy B
    policy_b_specs = (
        (6.0, 5.0), (6.0, 6.0), (7.0, 5.0), (7.0, 6.0), (7.0, 7.0),
    )
    policy_b = [
        simulate_policy(
            wing_safe,
            "B",
            f"MaxGap={mg} cap={cap}",
            max_gap=mg,
            cap=cap,
        )
        for mg, cap in policy_b_specs
    ]
    print_policy_block("F. Política B — bonus cap sweep", policy_b)

    # Policy C
    policy_c = []
    for th in (5.5, 6.0, 6.5, 7.0):
        policy_c.append(
            simulate_policy(
                events,
                "C",
                f"threshold={th}",
                max_gap=th,
                cap=5.0,
                pool_filter=lambda e, t=th: policy_c_base(e, t),
            )
        )
    print_policy_block("G. Política C — conservative plus", policy_c)

    # Policy D
    policy_d = []
    for th in (5.5, 6.0, 6.5, 7.0):
        policy_d.append(
            simulate_policy(
                events,
                "D",
                f"threshold={th}",
                max_gap=th,
                cap=5.0,
                pool_filter=lambda e, t=th: policy_c_base(e, t) and policy_d_extra(e),
            )
        )
    print_policy_block("H. Política D — follow-up aware (C + wing@+3/+5 or trap/stag@+3/+5)", policy_d)

    print("I. Top flips simulados MaxGap=6 cap=6")
    for row in top_flips(wing_safe, 6.0, 6.0):
        print(f"  {row}")
    print()

    print("J. Top flips simulados MaxGap=7 cap=6")
    for row in top_flips(wing_safe, 7.0, 6.0):
        print(f"  {row}")
    print()

    print("K. Safe+wing dribble que NÃO viram flip nem com MaxGap=7 cap=7")
    stuck = no_flip_even_at_7(wing_safe)
    print(f"  n={len(stuck)}")
    for row in stuck[:10]:
        print(f"  {row}")
    print()

    # Diagnosis
    a6 = next(r for r in policy_a if r.param == "MaxGap=6.0 cap=5")
    a7 = next(r for r in policy_a if r.param == "MaxGap=7.0 cap=5")
    b67 = next(r for r in policy_b if r.param == "MaxGap=7.0 cap=7.0")
    c6 = next(r for r in policy_c if r.param == "threshold=6.0")
    d6 = next(r for r in policy_d if r.param == "threshold=6.0")

    print("L. Diagnóstico")
    print(f"  MaxGap=6 cap=5 → {a6.flips}/{len(wing_safe)} flips ({pct(a6.flips, len(wing_safe))}) "
          f"[bonus_applied={a6.bonus_applied} mas bonus≤5 < gap med≈5.84]")
    print(f"  MaxGap=7 cap=5 → {a7.flips}/{len(wing_safe)} flips ({pct(a7.flips, len(wing_safe))})")
    b66 = next(r for r in policy_b if r.param == "MaxGap=6.0 cap=6.0")
    print(f"  MaxGap=6 cap=6 → {b66.flips}/{len(wing_safe)} flips ({pct(b66.flips, len(wing_safe))})")
    print(f"  MaxGap=7 cap=7 → {b67.flips}/{len(wing_safe)} flips ({pct(b67.flips, len(wing_safe))})")
    print(f"  Política C @6.0 cap=5 → {c6.flips} flips | D follow-up-aware @6.0 → {d6.flips} flips")
    print(f"  Política C @6.0 cap=6 (sim) → "
          f"{simulate_policy(events, 'C6', 'cap6', 6.0, 6.0, lambda e: policy_c_base(e, 6.0)).flips} flips")
    if b66.flips >= 4:
        print("  MaxGap=6 + cap=6 resolve parte suficiente para sanity comportamental (≥4 flips).")
    elif b66.flips >= 2:
        print("  MaxGap=6 + cap=6 dá flips modestos — sanity pequeno viável.")
    else:
        print("  Mesmo com cap=6, poucos flips neste batch.")
    if b67.flips - b66.flips >= 2:
        print(f"  MaxGap=7 cap=7 adiciona {b67.flips - b66.flips} flips vs MaxGap=6 cap=6 — mais agressivo.")
    else:
        print("  MaxGap=7 cap=7 não expande muito vs MaxGap=6 cap=6 neste lote.")
    if b66.flips > a6.flips:
        print(f"  cap=6 vs cap=5 @MaxGap=6: {b66.flips} vs {a6.flips} — "
              "cap=5 insuficiente quando score_gap>5 mesmo com ball_x_gap≈6.")
    if d6.flips < c6.flips:
        print(f"  follow-up aware reduz flips {c6.flips}→{d6.flips}.")
    elif c6.flips == 0 and b66.flips > 0:
        print("  Política C com cap=5 aplica 0 flips; com cap=6 os mesmos gates dariam flips — "
              "gargalo é cap, não gates C.")
    risky_b66 = sum(1 for e in wing_safe if e.would_flip(6.0, 6.0) and e.any_risk())
    lost_b66 = sum(
        1 for e in wing_safe
        if e.would_flip(6.0, 6.0) and (e.lost_at(3) or e.lost_at(5))
    )
    print(f"  flips MaxGap=6 cap=6 com risco explícito (unsafe/mark/intercept): {risky_b66}")
    print(f"  flips MaxGap=6 cap=6 onde selected perde posse em +3/+5: {lost_b66}/{b66.flips if b66.flips else 0}")
    if lost_b66 >= max(1, b66.flips // 2):
        print("  indício de flip arriscado: wing dribble selected mantém wing mas posse perdida no follow-up.")
    print()

    print("M. Próximo passo recomendado")
    if b66.flips >= 3 and risky_b66 == 0:
        print("  → sanity comportamental com MaxGap=6.0 + cap=6.0 (não só MaxGap); sem A/B ainda.")
    elif b66.flips >= 2:
        print("  → sanity curto MaxGap=6 cap=6; monitorar lost@+3/+5 no follow-up real.")
    elif a6.bonus_applied > 0 and a6.flips == 0:
        print("  → subir cap para 6 (ball_x med≈6) antes de subir MaxGap; depois sanity cap=6 MaxGap=6.")
    else:
        print("  → coletar mais amostra ou revisar presupport/slot.")
    print()


def main() -> None:
    ap = argparse.ArgumentParser(description="Gap threshold dry-run for p9→u10 wing escape preference")
    ap.add_argument("--root", default=DEFAULT_BATCH, help="Batch archive root")
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        print(f"Batch not found: {args.root}", file=sys.stderr)
        sys.exit(1)
    print_report(args.root)


if __name__ == "__main__":
    main()
