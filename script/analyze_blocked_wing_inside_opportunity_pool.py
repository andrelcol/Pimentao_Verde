#!/usr/bin/env python3
"""Analyze blocked-wing inside opportunity pool (valid matches only).

Works with UseBlockedWingInsideDribblePreference on or off by aggregating:
  - blocked_wing_inside_dribble_selection_trace
  - wing_blocked_corridor_exit_choice_score
  - wing_blocked_corridor_exit_audit
  - blocked_wing_progressive_open_audit
  - blocked_wing_inside_dribble_preference (optional)
  - kick_decision / final_approach_pre_hook_snapshot
"""

from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

MIN_CARRIER_ABS_Y = 15.0
DIST_MIN = 35.0
DIST_MAX = 60.0
GATE_MIN_ABS_Y = 0.75
GATE_MAX_GAP = 1.5
GATE_OPP_MIN = 1.0
ALLOW_DIST_WORSEN = 1.0
CAP_POSSESSION_GAP = 15
TARGET_SAMPLE_CYCLES = 30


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


def read_validation(match_dir: str) -> dict[str, Any]:
    path = os.path.join(match_dir, "archive_validation.json")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"valid": False, "missing": ["archive_validation.json"], "match_dir": match_dir}


def valid_matches(root: str) -> tuple[set[str], list[dict]]:
    validations: list[dict] = []
    valid_set: set[str] = set()
    invalid: list[tuple[str, list[str]]] = []
    for d in list_matches(root):
        v = read_validation(d)
        validations.append(v)
        if v.get("valid"):
            valid_set.add(d)
        else:
            invalid.append((os.path.basename(d), v.get("missing") or []))
    return valid_set, invalid


def cycle_key(batch: str, match: str, cycle: int) -> tuple[str, str, int]:
    return (batch, match, int(cycle))


def wing_dist_lane(row: dict) -> tuple[float | None, str | None, float | None]:
    dist = row.get("dist_to_goal")
    if dist is None:
        dist = row.get("self_dist_to_goal") or row.get("ball_dist_to_goal")
    lane = row.get("lane") or row.get("self_lane") or row.get("ball_lane")
    abs_y = row.get("abs_y")
    if abs_y is None:
        pos = row.get("self_pos") or row.get("ball_pos")
        if isinstance(pos, dict):
            abs_y = abs(float(pos.get("y", 0)))
    return (
        float(dist) if dist is not None else None,
        str(lane) if lane else None,
        float(abs_y) if abs_y is not None else None,
    )


def is_wing_35_60(dist: float | None, lane: str | None, abs_y: float | None = None) -> bool:
    if dist is None or lane != "wing":
        return False
    if not (DIST_MIN < float(dist) <= DIST_MAX):
        return False
    if abs_y is not None and abs_y < MIN_CARRIER_ABS_Y:
        return False
    return True


def followup_stats(fu: dict | None) -> dict[str, bool]:
    fu = fu or {}
    return {
        "possession_kept": bool(fu.get("possession_kept")),
        "dist_improved": bool(fu.get("dist_improved")),
        "abs_y_improved": bool(fu.get("abs_y_improved")),
        "left_wing": bool(fu.get("left_wing")),
        "lost_possession": bool(fu.get("lost_possession")),
    }


@dataclass
class BlockedRecord:
    batch: str
    match: str
    cycle: int
    source: str
    dist_to_goal: float = -1.0
    abs_y: float = -1.0
    selected_action: str = ""
    selected_score: float = 0.0
    selected_direction: str = ""
    selected_sequence: str = ""
    selected_is_inside: bool = False
    selected_is_line_dribble: bool = False
    inside_exists: bool = False
    inside_score: float = -1e10
    inside_delta_abs_y: float = 0.0
    inside_delta_dist: float = 0.0
    inside_safe: bool = False
    inside_nearest_opp: float = -1.0
    score_gap_inside_vs_selected: float = 0.0
    inside_loses_reason: str = ""
    follow: dict[int, dict[str, bool]] = field(default_factory=dict)
    estimated_skip: str = ""
    would_apply: bool = False

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.batch, self.match, self.cycle)


@dataclass
class ProgressiveRecord:
    batch: str
    match: str
    cycle: int
    audit_class: str = ""
    selected_action: str = ""
    selected_is_progressive: bool = False
    selected_is_dribble: bool = False
    selected_is_backward: bool = False
    selected_is_inside: bool = False
    score_gap_vs_prog: float = 0.0
    follow: dict[int, dict[str, bool]] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.batch, self.match, self.cycle)


def parse_inside_from_trace(r: dict) -> dict[str, Any]:
    inside = r.get("best_inside_first_step") or {}
    sel = r.get("selected_final") or {}
    target = inside.get("target") or {}
    delta_y = inside.get("delta_abs_y")
    if delta_y is None:
        delta_y = inside.get("expected_delta_abs_y", 0)
    delta_dist = inside.get("delta_dist_to_goal")
    if delta_dist is None:
        delta_dist = inside.get("expected_delta_dist_to_goal", 0)
    inside_score = float(inside.get("score", -1e10) or -1e10)
    sel_score = float(
        sel.get("selected_final_score")
        or sel.get("selected_score")
        or sel.get("selected_first_action_score")
        or 0
    )
    safe = bool(inside.get("safe_with_noise")) and float(inside.get("danger", 99) or 99) <= 0
    return {
        "inside_exists": bool(inside),
        "inside_score": inside_score,
        "inside_delta_abs_y": float(delta_y or 0),
        "inside_delta_dist": float(delta_dist or 0),
        "inside_safe": safe and inside_score > -1e8,
        "inside_nearest_opp": float(inside.get("nearest_opponent_dist", -1) or -1),
        "selected_action": sel.get("selected_action_type") or "",
        "selected_score": sel_score,
        "selected_sequence": sel.get("selected_chain_sequence") or "",
        "selected_is_inside": bool(sel.get("selected_is_dribble_inside"))
        or (
            sel.get("selected_action_type") == "dribble"
            and float(delta_y or 0) >= 0.5
        ),
        "inside_loses_reason": r.get("inside_loses_reason") or "",
        "score_gap": inside_score - sel_score,
    }


def parse_inside_from_choice(r: dict) -> dict[str, Any]:
    sel = r.get("selected") or {}
    ins = r.get("best_dribble_inside")
    if not ins:
        return {"inside_exists": False}
    return {
        "inside_exists": True,
        "inside_score": float(ins.get("score", -1e10) or -1e10),
        "inside_delta_abs_y": float(ins.get("delta_abs_y", 0) or 0),
        "inside_delta_dist": float(ins.get("delta_dist_to_goal", 0) or 0),
        "inside_safe": bool(ins.get("safe_with_noise"))
        and float(ins.get("danger", 99) or 99) <= 0,
        "inside_nearest_opp": float(ins.get("nearest_opponent_dist", -1) or -1),
        "selected_action": sel.get("action_type") or "",
        "selected_score": float(sel.get("score", 0) or 0),
        "score_gap": float(ins.get("score", 0) or 0) - float(sel.get("score", 0) or 0),
    }


def is_line_dribble(action: str, inside_exists: bool, selected_is_inside: bool) -> bool:
    return action == "dribble" and not selected_is_inside


def estimate_skip(rec: BlockedRecord, progressive_cycles: set[tuple]) -> str:
    if rec.key in progressive_cycles:
        return "progressive_pass_open"
    if not (DIST_MIN < rec.dist_to_goal <= DIST_MAX):
        return "dist_out_of_range"
    if rec.abs_y > 0 and rec.abs_y < MIN_CARRIER_ABS_Y:
        return "abs_y_too_small"
    if not rec.inside_exists or rec.inside_score < -1e8:
        return "no_inside_candidate"
    if rec.selected_is_inside:
        return "selected_already_inside"
    if not rec.inside_safe:
        return "inside_not_safe"
    if rec.inside_delta_abs_y + 1e-9 < GATE_MIN_ABS_Y:
        return "insufficient_abs_y_reduction"
    if -rec.inside_delta_dist > ALLOW_DIST_WORSEN + 1e-9:
        return "dist_to_goal_worsened"
    if rec.inside_nearest_opp >= 0 and rec.inside_nearest_opp + 1e-9 < GATE_OPP_MIN:
        return "opponent_too_close"
    if rec.inside_score + GATE_MAX_GAP + 1e-9 < rec.selected_score:
        return "inside_score_gap"
    return "would_apply"


def cap_per_possession(records: list[BlockedRecord]) -> list[BlockedRecord]:
    by_match: dict[str, list[BlockedRecord]] = defaultdict(list)
    for r in records:
        by_match[r.match].append(r)
    out: list[BlockedRecord] = []
    for group in by_match.values():
        group.sort(key=lambda x: x.cycle)
        last = -999
        for r in group:
            if r.would_apply and r.cycle - last < CAP_POSSESSION_GAP:
                continue
            if r.would_apply:
                out.append(r)
                last = r.cycle
    return out


def load_pool(root: str, valid_set: set[str]) -> dict[str, Any]:
    batch = os.path.basename(root.rstrip("/"))
    wing_cycles: dict[tuple, dict] = {}
    blocked: dict[tuple, BlockedRecord] = {}
    progressive: dict[tuple, ProgressiveRecord] = {}
    preference_skips: Counter[str] = Counter()

    def add_wing(cy: int, match: str, dist: float, lane: str, abs_y: float, src: str) -> None:
        if not is_wing_35_60(dist, lane, abs_y):
            return
        k = cycle_key(batch, match, cy)
        if k not in wing_cycles:
            wing_cycles[k] = {
                "dist": dist,
                "abs_y": abs_y,
                "sources": set(),
            }
        wing_cycles[k]["sources"].add(src)

    def merge_blocked(k: tuple, rec: BlockedRecord, priority: int) -> None:
        existing = blocked.get(k)
        if existing is None or priority > SOURCE_PRIORITY.get(existing.source, 0):
            blocked[k] = rec

    SOURCE_PRIORITY = {
        "preference": 4,
        "choice_score": 3,
        "audit": 2,
        "selection_trace": 1,
    }

    for match_dir in valid_set:
        match = os.path.basename(match_dir)
        for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
            for r in load_jsonl(f):
                t = r.get("type")
                cy = int(r.get("anchor_cycle") or r.get("cycle") or -1)
                if cy < 0:
                    continue

                dist, lane, abs_y = wing_dist_lane(r)

                if t == "kick_decision" and int(r.get("unum", 0)) == 9:
                    if dist is not None and lane:
                        add_wing(cy, match, dist, lane, abs_y or 0.0, "kick_decision")

                if t == "final_approach_pre_hook_snapshot" and int(r.get("unum", 0)) == 9:
                    if r.get("kickable") and dist is not None and lane:
                        add_wing(cy, match, dist, lane, abs_y or 0.0, "final_approach")

                if t == "blocked_wing_inside_dribble_selection_trace":
                    if dist is None:
                        dist = float(
                            (r.get("selected_final") or {}).get("selected_final_dist_to_goal")
                            or -1
                        )
                    if is_wing_35_60(dist, "wing", abs_y):
                        add_wing(cy, match, float(dist), "wing", abs_y or 0.0, "selection_trace")
                    info = parse_inside_from_trace(r)
                    br = BlockedRecord(
                        batch=batch,
                        match=match,
                        cycle=cy,
                        source="selection_trace",
                        dist_to_goal=float(dist or -1),
                        abs_y=float(abs_y or 0),
                        **{k: info[k] for k in info if k != "score_gap"},
                        score_gap_inside_vs_selected=info["score_gap"],
                        selected_is_line_dribble=is_line_dribble(
                            info["selected_action"],
                            info["inside_exists"],
                            info["selected_is_inside"],
                        ),
                    )
                    merge_blocked(br.key, br, SOURCE_PRIORITY["selection_trace"])

                if t == "wing_blocked_corridor_exit_choice_score":
                    sel = r.get("selected") or {}
                    ins = parse_inside_from_choice(r)
                    d = float(sel.get("target_dist_to_goal") or dist or -1)
                    ay = float(sel.get("target_abs_y") or abs_y or 0)
                    add_wing(cy, match, d, "wing", ay, "choice_score")
                    br = BlockedRecord(
                        batch=batch,
                        match=match,
                        cycle=cy,
                        source="choice_score",
                        dist_to_goal=d,
                        abs_y=ay,
                        selected_action=sel.get("action_type") or "",
                        selected_score=float(sel.get("score", 0) or 0),
                        selected_direction=sel.get("pass_direction") or "",
                        inside_exists=ins.get("inside_exists", False),
                        inside_score=ins.get("inside_score", -1e10),
                        inside_delta_abs_y=ins.get("inside_delta_abs_y", 0.0),
                        inside_delta_dist=ins.get("inside_delta_dist", 0.0),
                        inside_safe=ins.get("inside_safe", False),
                        inside_nearest_opp=ins.get("inside_nearest_opp", -1.0),
                        score_gap_inside_vs_selected=ins.get("score_gap", 0.0),
                    )
                    for h in (1, 3, 5, 10):
                        br.follow[h] = followup_stats(r.get(f"selected_followup_after_{h}"))
                    merge_blocked(br.key, br, SOURCE_PRIORITY["choice_score"])

                if t == "wing_blocked_corridor_exit_audit":
                    d = float(r.get("dist_to_goal") or dist or -1)
                    ay = float(r.get("abs_y") or abs_y or 0)
                    if is_wing_35_60(d, "wing", ay):
                        add_wing(cy, match, d, "wing", ay, "audit")
                    br = BlockedRecord(
                        batch=batch,
                        match=match,
                        cycle=cy,
                        source="audit",
                        dist_to_goal=d,
                        abs_y=ay,
                        selected_action=r.get("selected_action") or "",
                        selected_score=float(r.get("selected_score", 0) or 0),
                        selected_direction=r.get("selected_direction") or "",
                    )
                    for h in (1, 3, 5, 10):
                        br.follow[h] = followup_stats(r.get(f"after_{h}"))
                    merge_blocked(br.key, br, SOURCE_PRIORITY["audit"])

                if t == "blocked_wing_progressive_open_audit":
                    d = float(r.get("dist_to_goal") or dist or -1)
                    ay = float(r.get("abs_y") or abs_y or 0)
                    if is_wing_35_60(d, "wing", ay):
                        add_wing(cy, match, d, "wing", ay, "progressive_audit")
                    pr = ProgressiveRecord(
                        batch=batch,
                        match=match,
                        cycle=cy,
                        audit_class=r.get("audit_class") or "",
                        selected_action=r.get("selected_action") or "",
                        selected_is_progressive=bool(r.get("selected_is_progressive_pass")),
                        selected_is_dribble=bool(r.get("selected_is_line_dribble"))
                        or r.get("selected_action") == "dribble",
                        selected_is_backward=bool(
                            r.get("selected_is_backward_lateral_pass")
                        ),
                        selected_is_inside=bool(r.get("selected_is_dribble_inside")),
                        score_gap_vs_prog=float(
                            r.get("score_gap_selected_vs_progressive", 0) or 0
                        ),
                    )
                    for h in (1, 3, 5, 10):
                        pr.follow[h] = followup_stats(r.get(f"after_{h}"))
                    progressive[pr.key] = pr

                if t == "blocked_wing_inside_dribble_preference" and r.get("enabled"):
                    skip = r.get("skip_reason") or ""
                    if skip:
                        preference_skips[skip] += 1
                    if int(r.get("unum", 0)) != 9:
                        continue
                    d = float(r.get("dist_to_goal", -1))
                    if not is_wing_35_60(d, r.get("lane"), float(r.get("abs_y", 0))):
                        continue
                    br = BlockedRecord(
                        batch=batch,
                        match=match,
                        cycle=cy,
                        source="preference",
                        dist_to_goal=d,
                        abs_y=float(r.get("abs_y", 0)),
                        selected_action=r.get("final_selected_action") or "",
                        selected_score=float(r.get("final_selected_score", 0) or 0),
                        inside_exists=float(r.get("inside_score", -1e10)) > -1e8,
                        inside_score=float(r.get("inside_score", -1e10)),
                        inside_delta_abs_y=float(r.get("inside_delta_abs_y", 0) or 0),
                        inside_delta_dist=float(r.get("inside_delta_dist_to_goal", 0) or 0),
                        inside_safe=skip != "inside_not_safe",
                        inside_nearest_opp=float(r.get("nearest_opponent_dist", -1) or -1),
                        score_gap_inside_vs_selected=float(
                            r.get("score_gap_inside_vs_selected", 0) or 0
                        ),
                        estimated_skip=skip,
                    )
                    merge_blocked(br.key, br, SOURCE_PRIORITY["preference"])

    prog_keys = set(progressive.keys())
    for br in blocked.values():
        if br.inside_exists and not br.selected_is_inside:
            br.selected_is_line_dribble = is_line_dribble(
                br.selected_action, br.inside_exists, br.selected_is_inside
            )
        if not br.estimated_skip:
            br.estimated_skip = estimate_skip(br, prog_keys)
        br.would_apply = br.estimated_skip == "would_apply"

    return {
        "wing_cycles": wing_cycles,
        "blocked": list(blocked.values()),
        "progressive": list(progressive.values()),
        "preference_skips": preference_skips,
    }


def aggregate_follow(records: list, horizon: int) -> dict[str, int]:
    out = Counter()
    for r in records:
        fu = r.follow.get(horizon) or {}
        for k, v in fu.items():
            if v:
                out[k] += 1
    return dict(out)


def print_report(root: str) -> None:
    valid_set, invalid_details = valid_matches(root)
    pool = load_pool(root, valid_set)

    wing = pool["wing_cycles"]
    blocked: list[BlockedRecord] = pool["blocked"]
    progressive: list[ProgressiveRecord] = pool["progressive"]

    wing_sources = Counter()
    for info in wing.values():
        for s in info["sources"]:
            wing_sources[s] += 1

    would = [b for b in blocked if b.would_apply]
    capped = cap_per_possession(would)
    inside_avail = [b for b in blocked if b.inside_exists and b.inside_score > -1e8]
    skip_est = Counter(b.estimated_skip for b in blocked)

    print("=== Blocked-wing inside opportunity pool ===\n")

    print("A. Partidas válidas/inválidas")
    print(f"  total={len(list_matches(root))} valid={len(valid_set)} invalid={len(invalid_details)}")
    if invalid_details:
        print("  inválidas:")
        for name, missing in invalid_details:
            print(f"    {name}: {', '.join(missing[:4])}{'...' if len(missing)>4 else ''}")

    print("\nB. p9 wing 35–60 total")
    print(f"  {len(wing)} ciclos únicos (union kick_decision / final_approach / traces)")
    print("  por fonte (ciclos podem aparecer em várias):")
    for src, n in wing_sources.most_common():
        print(f"    {src}: {n}")

    print("\nC. corredor bloqueado total")
    print(f"  {len(blocked)} (choice_score > audit > selection_trace > preference)")

    print("\nD. progressive_pass_open total")
    print(f"  {len(progressive)} (blocked_wing_progressive_open_audit)")

    print("\nE. inside candidate disponível (corredor bloqueado)")
    print(f"  {len(inside_avail)} com inside_score válido")

    print("\nF. would_apply estimado (gates 0.75 / 1.5 / 1.0, flag off)")
    print(f"  would_apply_count={len(would)}")
    print(f"  capped_per_possession={len(capped)}")
    print("  skip reasons estimados (blocked corridor):")
    for reason, n in skip_est.most_common():
        print(f"    {reason}: {n}")
    if pool["preference_skips"]:
        print("  skip reasons reais (preference flag on):")
        for reason, n in pool["preference_skips"].most_common():
            print(f"    {reason}: {n}")

    print("\nG. progressive_pass_open — aproveitado ou ignorado")
    if not progressive:
        print("  nenhum caso neste lote")
    else:
        ac = Counter(p.audit_class for p in progressive)
        for cls, n in ac.most_common():
            print(f"    {cls}: {n}")
        for h in (1, 3, 5, 10):
            agg = aggregate_follow(progressive, h)
            if agg:
                print(f"    follow +{h}: {agg}")

    print("\nH. blocked corridor — selected actions e follow-up")
    sel_c = Counter(b.selected_action for b in blocked)
    for act, n in sel_c.most_common():
        print(f"    selected {act}: {n}")
    print(f"    selected line dribble: {sum(1 for b in blocked if b.selected_is_line_dribble)}")
    print(f"    selected inside: {sum(1 for b in blocked if b.selected_is_inside)}")
    print(f"    inside would_apply: {len(would)}")
    for h in (1, 3, 5, 10):
        agg = aggregate_follow(blocked, h)
        if agg:
            print(f"    follow +{h} (selected): {agg}")

    print("\nI. Top lists")

    print("  Top 20 inside would_apply estimados:")
    top_apply = sorted(
        would,
        key=lambda b: (b.inside_delta_abs_y, b.score_gap_inside_vs_selected),
        reverse=True,
    )[:20]
    for i, b in enumerate(top_apply, 1):
        print(
            f"    {i}. {b.match} c{b.cycle} dY={b.inside_delta_abs_y:.2f} "
            f"gap={b.score_gap_inside_vs_selected:.2f} src={b.source}"
        )

    print("  Top 20 blocked corridor sem inside seguro:")
    no_safe = sorted(
        [b for b in blocked if not b.inside_safe or not b.inside_exists],
        key=lambda b: b.cycle,
    )[:20]
    for i, b in enumerate(no_safe, 1):
        print(
            f"    {i}. {b.match} c{b.cycle} skip={b.estimated_skip} "
            f"inside={b.inside_exists} safe={b.inside_safe}"
        )

    print("  Top 20 progressive_pass_open não aproveitados:")
    not_used = [
        p
        for p in progressive
        if "and_selected" not in (p.audit_class or "")
    ][:20]
    for i, p in enumerate(not_used, 1):
        print(
            f"    {i}. {p.match} c{p.cycle} class={p.audit_class} "
            f"sel={p.selected_action} gap={p.score_gap_vs_prog:.2f}"
        )
    if not not_used:
        print("    (nenhum)")

    print("  Top 20 dribble line apesar de inside melhor no 1º passo:")
    line_wins = sorted(
        [
            b
            for b in blocked
            if b.inside_exists
            and b.selected_is_line_dribble
            and b.score_gap_inside_vs_selected > 0.5
        ],
        key=lambda b: b.score_gap_inside_vs_selected,
        reverse=True,
    )[:20]
    for i, b in enumerate(line_wins, 1):
        print(
            f"    {i}. {b.match} c{b.cycle} gap={b.score_gap_inside_vs_selected:.2f} "
            f"reason={b.inside_loses_reason or b.estimated_skip}"
        )

    print("  Top 20 perdas de posse após selected dribble (+5):")
    lost_drib = sorted(
        [
            b
            for b in blocked
            if b.selected_is_line_dribble and (b.follow.get(5) or {}).get("lost_possession")
        ],
        key=lambda b: b.cycle,
    )[:20]
    for i, b in enumerate(lost_drib, 1):
        print(f"    {i}. {b.match} c{b.cycle} score={b.selected_score:.2f}")

    print("\nJ. Diagnóstico")
    n_wing = len(wing)
    enough = n_wing >= TARGET_SAMPLE_CYCLES
    print(
        f"  inside preference tem amostra suficiente? "
        f"{'sim' if enough and len(blocked) >= 10 else 'parcial/não'} "
        f"({n_wing} wing, {len(blocked)} blocked, {len(would)} would_apply)"
    )
    if progressive and len(progressive) >= len(blocked) * 0.3:
        print(
            "  progressive pass open está sendo desperdiçado? "
            "investigar — volume relevante de corredor aberto."
        )
    elif not progressive:
        print(
            "  progressive pass open está sendo desperdiçado? "
            "não neste lote (0 audit); gargalo não é passe progressivo aberto."
        )
    else:
        print(
            "  progressive pass open está sendo desperdiçado? "
            f"poucos casos ({len(progressive)} vs {len(blocked)} blocked)."
        )
    if len(blocked) >= 10 and sum(1 for b in blocked if b.selected_is_line_dribble) > len(
        would
    ):
        print(
            "  gargalo principal: Chain escolhe dribble line com corredor bloqueado "
            f"({sum(1 for b in blocked if b.selected_is_line_dribble)}/{len(blocked)}), "
            f"não falta só de contexto wing."
        )
    elif n_wing < TARGET_SAMPLE_CYCLES:
        print(
            "  gargalo principal: contexto raro — poucos ciclos p9 wing 35–60 "
            "ou partidas inválidas na coleta."
        )
    else:
        print(
            "  gargalo principal: mix de skips (inside_not_safe, score_gap, already_inside)."
        )

    print("\nK. Recomendação (sem implementar comportamento)")
    if not enough:
        print("  - Coletar mais partidas válidas (PV_BATCH_REQUIRE_VALID=1).")
    if len(would) >= 3:
        print(
            f"  - Há ~{len(capped)} applies capados estimados; A/B inside só após logs 100% válidos."
        )
    else:
        print("  - Não rodar A/B inside: would_apply estimado < 3 neste pool.")
    if not progressive:
        print(
            "  - Priorizar diagnóstico Chain line vs inside (selection_trace), "
            "não progressive pass."
        )
    elif len(not_used) > 0:
        print("  - Estender análise progressive_open_audit antes de inside preference.")
    print("  - Corrigir taxa de arquivos p9 vazios antes de novo lote grande.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    if not os.path.isdir(args.root):
        raise SystemExit(f"not a directory: {args.root}")
    print_report(args.root)


if __name__ == "__main__":
    main()
