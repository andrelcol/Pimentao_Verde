#!/usr/bin/env python3
"""
P9U11V2SelectedEffectivenessAudit — does natural p9→u11 selection help or recycle wing?

Offline diagnosis only. Reads logged followups, support events, p9 decisions.
Optional rcg/rcl verification for selected passes when replay files exist.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

DEFAULT_V2 = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038"
)
DEFAULT_V1 = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613"
)
DEFAULT_BASE = (
    "/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210"
)

OUTCOME_H = (1, 3, 5, 10)
GOAL_X = 52.5


def load_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def vec_xy(v: Any) -> tuple[float, float] | None:
    if isinstance(v, dict) and "x" in v and "y" in v:
        return float(v["x"]), float(v["y"])
    return None


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def lane_from_y(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def direction_bucket(row: dict, kick: dict | None = None) -> str:
    pdc = str(row.get("pass_direction_class") or "")
    kd = str((kick or {}).get("pass_direction") or "")
    backward = bool(row.get("blocked_backward"))
    lateral_bad = abs(float(row.get("pass_dy") or 0)) > abs(float(row.get("pass_dx") or 0)) + 1.0
    if pdc == "backward" or kd == "backward" or backward:
        return "backward_lateral"
    if pdc == "lateral" or kd == "lateral" or lateral_bad:
        return "backward_lateral"
    if pdc == "forward" or kd == "forward":
        return "forward_aligned"
    pdx = float(row.get("pass_dx") or 0)
    if pdx >= 1.0:
        return "forward_aligned"
    return "backward_lateral"


def slot_label(row: dict) -> str:
    dx = row.get("chosen_candidate_dx")
    inn = row.get("chosen_candidate_inward")
    if dx is None or inn is None:
        return "unknown"
    return f"dx={float(dx):.0f}/in={float(inn):.0f}"


@dataclass
class DecisionEvent:
    batch: str
    match: str
    cycle: int
    horizon: int
    followup_base: int
    anchor_cycle: int
    group: str
    row: dict
    kick: dict | None = None
    support: dict | None = None
    slot: str = "unknown"
    direction: str = ""
    effectiveness: str = ""
    outcomes: dict[int, dict] = field(default_factory=dict)
    rcg_note: str = ""


def load_match_data(match_dir: str, batch: str) -> dict[str, Any]:
    match = os.path.basename(match_dir)
    followups: list[dict] = []
    support: list[dict] = []
    for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type", "")
            if t == "p9_u11_short_escape_chain_followup":
                r = dict(r)
                r["_match"] = match
                r["_batch"] = batch
                followups.append(r)
            elif t.startswith("p9_u11_short_escape"):
                r = dict(r)
                r["_match"] = match
                support.append(r)

    kick_by_cycle: dict[int, dict] = {}
    final_by_cycle: dict[int, dict] = {}
    p9_path = os.path.join(match_dir, "player_09_decision.jsonl")
    for r in load_jsonl(p9_path):
        c = r.get("cycle")
        if not isinstance(c, int):
            continue
        if r.get("type") == "kick_decision":
            kick_by_cycle[c] = r
        elif r.get("type") == "chain_action_final_choice":
            final_by_cycle[c] = r

    support_by_cycle: dict[int, dict] = {}
    for r in sorted(support, key=lambda x: int(x.get("cycle", 0))):
        c = int(r.get("cycle", -1))
        if c >= 0:
            support_by_cycle[c] = r

    fu_index: dict[tuple[int, int], dict] = {}
    for fu in followups:
        base = int(fu.get("followup_base_cycle", fu.get("anchor_cycle", -1)))
        h = int(fu.get("horizon", -1))
        if base >= 0 and h >= 0:
            fu_index[(base, h)] = fu

    return {
        "match": match,
        "batch": batch,
        "followups": followups,
        "support": support,
        "kick_by_cycle": kick_by_cycle,
        "final_by_cycle": final_by_cycle,
        "support_by_cycle": support_by_cycle,
        "fu_index": fu_index,
    }


def nearest_support(support_by_cycle: dict[int, dict], cycle: int) -> dict | None:
    best = None
    best_c = -1
    for c, r in support_by_cycle.items():
        if c <= cycle and c > best_c:
            best_c = c
            best = r
    return best


def classify_group(row: dict) -> str:
    gen = bool(row.get("pass_generated"))
    safe = bool(row.get("pass_safe"))
    sel = bool(row.get("pass_selected"))
    if gen and safe and sel:
        return "A"
    if gen and safe:
        return "B"
    if gen:
        return "C"
    return "D"


def outcome_flags(fu: dict | None) -> dict[str, Any]:
    if not fu:
        return {}
    return {
        "possession_kept": bool(fu.get("possession_kept")),
        "trap": bool(fu.get("trap_proxy")),
        "stagnant": bool(fu.get("stagnant_proxy")),
        "ball_wing": bool(fu.get("ball_wing")),
        "ball_center_half": bool(fu.get("ball_center_or_half_space")),
        "final_third": bool(fu.get("final_third")),
        "inside30": bool(fu.get("inside30")),
        "p9_kickable": bool(fu.get("p9_kickable")),
        "u11_in_pocket": bool(fu.get("u11_in_pocket")),
        "u11_dist": fu.get("u11_distance_to_target"),
    }


def classify_usefulness(ev: DecisionEvent) -> str:
    if ev.group != "A":
        return ""
    h0 = outcome_flags(ev.row)
    h3 = outcome_flags(ev.outcomes.get(3))
    h1 = outcome_flags(ev.outcomes.get(1))
    direction = ev.direction
    if h1 and not h1.get("possession_kept", True):
        return "failed_execution"
    if ev.horizon == 0 and not h0.get("possession_kept"):
        return "unsafe_or_lost"
    improved_lane = bool(h3.get("ball_center_half")) and not h0.get("ball_center_half")
    left_wing = bool(h0.get("ball_wing")) and h3 and not h3.get("ball_wing")
    reduced_trap = bool(h0.get("trap")) and h3 and not h3.get("trap")
    pocket_helped = bool(h3.get("u11_in_pocket")) and not h3.get("ball_wing")
    if improved_lane or left_wing or reduced_trap or pocket_helped:
        return "useful_escape"
    if direction == "backward_lateral":
        return "harmful_backward"
    if h3.get("possession_kept") or h0.get("possession_kept"):
        return "neutral_recycle"
    return "unsafe_or_lost"


def try_rcg_verify(match_dir: str, cycle: int, kick: dict | None) -> str:
    try:
        from analyze_p9_u10_flip_trace import (  # noqa: WPS433
            find_rcg_rcl,
            parse_rcg_frames,
            parse_rcl_kicks,
        )
    except ImportError:
        return "rcg_tools_unavailable"
    try:
        rcg, rcl = find_rcg_rcl(match_dir)
    except FileNotFoundError:
        return "no_rcg"
    frames = parse_rcg_frames(rcg, cycle - 2, cycle + 8)
    f0 = frames.get(cycle)
    f3 = frames.get(cycle + 3)
    if not f0:
        return "rcg_no_anchor_frame"
    notes = []
    if kick and kick.get("receiver_unum") == 11:
        recv = f0.our.get(11)
        if recv:
            notes.append(f"u11_dist@0={dist(f0.ball_team, recv):.1f}m")
    if f3:
        notes.append(f"ball_lane@+3={lane_from_y(f3.ball_team[1])}")
        if f3.our:
            nearest = min(
                (dist(f3.ball_team, p), unum) for unum, p in f3.our.items()
            )[1]
            notes.append(f"nearest_our@+3={nearest}")
    kicks = parse_rcl_kicks(rcl, cycle, cycle + 2) if rcl else {}
    if cycle in kicks:
        notes.append("kick_logged_rcl")
    return "; ".join(notes) if notes else "rcg_ok"


def build_events(batch_root: str) -> list[DecisionEvent]:
    batch = os.path.basename(batch_root.rstrip("/"))
    events: list[DecisionEvent] = []
    seen_h0: set[tuple[str, int]] = set()

    for match_dir in sorted(glob.glob(os.path.join(batch_root, "match_*"))):
        md = load_match_data(match_dir, batch)
        for fu in md["followups"]:
            if int(fu.get("horizon", -1)) != 0:
                continue
            base = int(fu.get("followup_base_cycle", fu.get("anchor_cycle", -1)))
            key = (md["match"], base)
            if key in seen_h0:
                continue
            seen_h0.add(key)
            cycle = int(fu.get("cycle", base))
            kick = md["kick_by_cycle"].get(cycle)
            sup = nearest_support(md["support_by_cycle"], cycle)
            ev = DecisionEvent(
                batch=batch,
                match=md["match"],
                cycle=cycle,
                horizon=0,
                followup_base=base,
                anchor_cycle=int(fu.get("anchor_cycle", base)),
                group=classify_group(fu),
                row=fu,
                kick=kick,
                support=sup,
                slot=slot_label(sup or {}),
                direction=direction_bucket(fu, kick),
            )
            for h in OUTCOME_H:
                o = md["fu_index"].get((base, h))
                if o:
                    ev.outcomes[h] = o
            if ev.group == "A":
                ev.effectiveness = classify_usefulness(ev)
            events.append(ev)
    return events


def build_selected_rows(batch_root: str) -> list[DecisionEvent]:
    """All followup rows with pass_selected (sanity definition)."""
    batch = os.path.basename(batch_root.rstrip("/"))
    out: list[DecisionEvent] = []
    seen: set[tuple[str, int]] = set()
    for match_dir in sorted(glob.glob(os.path.join(batch_root, "match_*"))):
        md = load_match_data(match_dir, batch)
        for fu in md["followups"]:
            if not fu.get("pass_selected"):
                continue
            cycle = int(fu.get("cycle", -1))
            key = (md["match"], cycle)
            if key in seen:
                continue
            seen.add(key)
            base = int(fu.get("followup_base_cycle", fu.get("anchor_cycle", cycle)))
            kick = md["kick_by_cycle"].get(cycle)
            sup = nearest_support(md["support_by_cycle"], cycle)
            ev = DecisionEvent(
                batch=batch,
                match=md["match"],
                cycle=cycle,
                horizon=int(fu.get("horizon", 0)),
                followup_base=base,
                anchor_cycle=int(fu.get("anchor_cycle", base)),
                group="A",
                row=fu,
                kick=kick,
                support=sup,
                slot=slot_label(sup or {}),
                direction=direction_bucket(fu, kick),
            )
            for h in OUTCOME_H:
                o = md["fu_index"].get((base, h))
                if o:
                    ev.outcomes[h] = o
            ev.effectiveness = classify_usefulness(ev)
            ev.rcg_note = try_rcg_verify(match_dir, cycle, kick)
            out.append(ev)
    return out


def agg_outcomes(events: list[DecisionEvent], hs: tuple[int, ...] = (3, 5)) -> dict[str, dict[str, int]]:
    keys = (
        "n",
        "kept",
        "lost",
        "trap",
        "wing",
        "center_half",
        "final_third",
        "inside30",
    )
    stats: dict[str, dict[str, int]] = {}
    for h in hs:
        st = dict.fromkeys(keys, 0)
        for ev in events:
            fu = ev.outcomes.get(h) or (ev.row if h == 0 else None)
            if not fu:
                continue
            st["n"] += 1
            of = outcome_flags(fu)
            if of.get("possession_kept"):
                st["kept"] += 1
            else:
                st["lost"] += 1
            if of.get("trap"):
                st["trap"] += 1
            if of.get("ball_wing"):
                st["wing"] += 1
            if of.get("ball_center_half"):
                st["center_half"] += 1
            if of.get("final_third"):
                st["final_third"] += 1
            if of.get("inside30"):
                st["inside30"] += 1
        stats[f"+{h}"] = st
    return stats


def selected_alternative(kick: dict | None, final: dict | None) -> tuple[str, str]:
    if kick:
        act = str(kick.get("selected_action") or "")
        recv = kick.get("receiver_unum")
        if act == "dribble":
            lane = str(kick.get("self_lane") or kick.get("ball_lane") or "")
            return "dribble", lane
        if act == "pass":
            return f"pass_to_{recv}", str(kick.get("target_lane") or "")
        if act == "hold":
            return "hold", ""
    if final:
        return str(final.get("executed_action") or final.get("final_selected_action_type") or "unknown"), str(
            final.get("final_selected_lane") or ""
        )
    return "unknown", ""


def print_report(v2_root: str, v1_root: str, base_root: str) -> None:
    print("=" * 72)
    print("P9U11V2SelectedEffectivenessAudit")
    print("=" * 72)

    print("\nA. Batch analisado")
    print(f"  primary (V2): {v2_root}")
    print(f"  compare V1:   {v1_root}")
    print(f"  compare base: {base_root}")

    v2_h0 = build_events(v2_root)
    v1_h0 = build_events(v1_root)
    base_h0 = build_events(base_root)
    v2_sel = build_selected_rows(v2_root)

    print("\nB. Quantidade de eventos por grupo (horizon=0, janela de decisão)")
    for label, evs in [("V2", v2_h0), ("V1", v1_h0), ("BASE", base_h0)]:
        c = Counter(e.group for e in evs)
        print(
            f"  {label}: A={c.get('A',0)} B={c.get('B',0)} C={c.get('C',0)} D={c.get('D',0)} total={len(evs)}"
        )
    print(f"  V2 pass_selected followup rows (sanity def): {len(v2_sel)}")

    print("\nC. Tabela dos selected natural (V2)")
    if not v2_sel:
        print("  (nenhum)")
    for i, ev in enumerate(v2_sel, 1):
        h0 = outcome_flags(ev.row)
        h3 = outcome_flags(ev.outcomes.get(3))
        recv = (ev.kick or {}).get("receiver_unum", "?")
        print(f"  [{i}] {ev.match} c{ev.cycle} h{ev.horizon}")
        print(
            f"      dir={ev.direction} pass_class={ev.row.get('pass_direction_class')} "
            f"phys_gate={ev.row.get('physical_gate_passed')} slot={ev.slot}"
        )
        print(
            f"      receiver={recv} kept@0={h0.get('possession_kept')} "
            f"wing@0={h0.get('ball_wing')} center@3={h3.get('ball_center_half')} "
            f"trap@3={h3.get('trap')} class={ev.effectiveness}"
        )
        if ev.rcg_note:
            print(f"      rcg: {ev.rcg_note}")

    print("\nD. Safe but not selected (V2, grupo B @ h0)")
    b_events = [e for e in v2_h0 if e.group == "B"]
    b_dirs = Counter(e.direction for e in b_events)
    print(f"  n={len(b_events)} forward/aligned={b_dirs.get('forward_aligned',0)} backward/lateral={b_dirs.get('backward_lateral',0)}")
    gaps = [float(e.row["score_gap"]) for e in b_events if e.row.get("score_gap") is not None and e.row["score_gap"] >= 0]
    if gaps:
        print(f"  score_gap median={statistics.median(gaps):.2f} max={max(gaps):.2f}")
    alt = Counter()
    for ev in b_events:
        final = None
        md_path = glob.glob(os.path.join(v2_root, ev.match, "player_09_decision.jsonl"))
        if md_path:
            for r in load_jsonl(md_path[0]):
                if r.get("type") == "chain_action_final_choice" and r.get("cycle") == ev.cycle:
                    final = r
        act, lane = selected_alternative(ev.kick, final)
        alt[f"{act}:{lane}"] += 1
    print(f"  Chain escolheu: {dict(alt)}")
    b_stats = agg_outcomes(b_events)
    for hk, st in b_stats.items():
        if st["n"]:
            print(
                f"  outcome {hk}: kept={st['kept']}/{st['n']} wing={st['wing']}/{st['n']} "
                f"center={st['center_half']}/{st['n']} trap={st['trap']}/{st['n']}"
            )

    print("\nE. Generated unsafe (V2, grupo C @ h0)")
    c_events = [e for e in v2_h0 if e.group == "C"]
    rej = Counter(str(e.row.get("reject_reason") or "unsafe") for e in c_events)
    print(f"  n={len(c_events)} reasons={dict(rej)}")

    print("\nF. Sem candidato u11 (V2, grupo D @ h0)")
    d_events = [e for e in v2_h0 if e.group == "D"]
    rej = Counter(str(e.row.get("reject_reason") or "unknown") for e in d_events)
    print(f"  n={len(d_events)} top reasons={dict(rej.most_common(8))}")

    print("\nG. Resultado comparativo")
    def summarize_selected(evs: list[DecisionEvent]) -> dict[str, Any]:
        sel = [e for e in evs if e.group == "A"]
        not_sel = [e for e in evs if e.group in ("B", "C", "D")]
        return {
            "selected_n": len(sel),
            "selected_fwd": sum(1 for e in sel if e.direction == "forward_aligned"),
            "selected_back": sum(1 for e in sel if e.direction == "backward_lateral"),
            "selected_phys": sum(1 for e in sel if e.row.get("physical_gate_passed")),
            "not_sel_n": len(not_sel),
            "not_sel_safe_fwd": sum(
                1 for e in not_sel if e.group == "B" and e.direction == "forward_aligned"
            ),
        }

    for label, evs in [("V2", v2_h0), ("V1", v1_h0), ("BASE", base_h0)]:
        s = summarize_selected(evs)
        print(
            f"  {label}: selected@h0={s['selected_n']} "
            f"(fwd={s['selected_fwd']} back_lat={s['selected_back']} phys={s['selected_phys']}) | "
            f"not_selected={s['not_sel_n']} safe_fwd_waiting={s['not_sel_safe_fwd']}"
        )

    print("\n  Efetividade por tipo (V2, h0 windows + outcomes @+3/+5):")
    type_events: dict[str, list[DecisionEvent]] = defaultdict(list)
    for ev in v2_h0:
        if ev.group == "A":
            key = f"selected_{ev.direction}"
        elif ev.group == "B":
            key = f"safe_not_sel_{ev.direction}"
        elif ev.group == "C":
            key = "generated_unsafe"
        else:
            key = "no_candidate"
        type_events[key].append(ev)
    for key in sorted(type_events):
        evs = type_events[key]
        st3 = agg_outcomes(evs).get("+3", {})
        st5 = agg_outcomes(evs).get("+5", {})
        print(
            f"    {key}: n={len(evs)} kept+3={st3.get('kept',0)}/{st3.get('n',0)} "
            f"wing+3={st3.get('wing',0)}/{st3.get('n',0)} center+3={st3.get('center_half',0)}/{st3.get('n',0)} "
            f"trap+3={st3.get('trap',0)}/{st3.get('n',0)}"
        )

    print("\n  kick_decision pass→u11 (executed, all cycles):")
    kick_totals = {}
    for label, root in [("V2", v2_root), ("V1", v1_root), ("BASE", base_root)]:
        n = fwd = back = 0
        for md in glob.glob(os.path.join(root, "match_*")):
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
                if (
                    r.get("type") == "kick_decision"
                    and r.get("selected_action") == "pass"
                    and r.get("receiver_unum") == 11
                ):
                    n += 1
                    d = str(r.get("pass_direction") or "")
                    if d == "forward":
                        fwd += 1
                    elif d in ("backward", "lateral"):
                        back += 1
        kick_totals[label] = (n, fwd, back)
        print(f"    {label}: n={n} forward={fwd} backward/lateral={back}")

    eff = Counter(ev.effectiveness for ev in v2_sel if ev.effectiveness)
    print(f"\n  Classificação selected natural: {dict(eff)}")

    print("\nH. Diagnóstico final")
    useful = eff.get("useful_escape", 0)
    neutral = eff.get("neutral_recycle", 0)
    harmful = eff.get("harmful_backward", 0)
    failed = eff.get("failed_execution", 0) + eff.get("unsafe_or_lost", 0)
    print(f"  Dos {len(v2_sel)} selected natural: useful={useful} neutral={neutral} harmful={harmful} failed/lost={failed}")
    any_left_wing = any(
        outcome_flags(ev.row).get("ball_wing")
        and ev.outcomes.get(3)
        and not outcome_flags(ev.outcomes[3]).get("ball_wing")
        for ev in v2_sel
    )
    any_center = any(outcome_flags(ev.outcomes.get(3) or {}).get("ball_center_half") for ev in v2_sel)
    any_trap_down = any(
        outcome_flags(ev.row).get("trap")
        and ev.outcomes.get(3)
        and not outcome_flags(ev.outcomes[3]).get("trap")
        for ev in v2_sel
    )
    print(f"  Algum selected tirou bola da wing@+3? {'sim' if any_left_wing else 'não'}")
    print(f"  Algum selected gerou center/half@+3? {'sim' if any_center else 'não'}")
    print(f"  Algum selected reduziu trap@+3? {'sim' if any_trap_down else 'não'}")
    v2_kick_n, v2_kick_fwd, v2_kick_back = kick_totals.get("V2", (0, 0, 0))
    print(
        f"  backward_rate alto vem mais de kick pass→11 executados "
        f"(V2: {v2_kick_back}/{v2_kick_n} backward/lateral) do que dos {len(v2_sel)} selected natural"
    )
    sel_h0 = sum(1 for e in v2_h0 if e.group == "A")
    b_fwd = sum(1 for e in v2_h0 if e.group == "B" and e.direction == "forward_aligned")
    print(f"  Chain selected natural @h0={sel_h0}; followup pass_selected rows={len(v2_sel)}")
    print(f"  Safe-not-selected forward/aligned waiting: {b_fwd} eventos @h0")

    justify_ab = useful >= max(2, len(v2_sel) // 2) and harmful == 0
    print(f"\n  V2 justifica A/B posicional agora? {'parcial/sim' if justify_ab else 'não ainda'}")
    phys_sel = sum(1 for e in v2_sel if e.row.get("physical_gate_passed"))
    print(f"  physical_gate nos selected: {phys_sel}/{len(v2_sel)} — queda global é proxy de geometria, não só selected")
    if harmful + neutral >= useful:
        print("  Movimento V2 melhorou pocket; selected natural ainda recicla wing em parte.")
    if b_fwd > sel_h0:
        print("  Safe-not-selected contém escapes forward que Chain não escolhe (sem preference ainda).")

    print("\nI. Próximo passo recomendado")
    if useful >= 2 and harmful <= 1:
        print("  → Rodar A/B posicional pequeno V2 (sem preference/scoring), após sanity maior.")
    elif harmful >= useful:
        print("  → Ajustar score de slot V2 para reduzir backward/lateral antes de A/B.")
    elif b_fwd >= 2:
        print("  → Estudar por que Chain não escolhe safe forward (logs only, sem preference).")
    else:
        print("  → Sanity maior + diagnóstico incentivo drible lateral do 9 / suporte u8 coletivo.")
    if not any_left_wing and not any_center:
        print("  → Nada selected tira bola da wing: abrir diagnóstico incentivo wing do 9.")


def main() -> int:
    parser = argparse.ArgumentParser(description="P9U11V2SelectedEffectivenessAudit")
    parser.add_argument("--v2", default=DEFAULT_V2)
    parser.add_argument("--v1", default=DEFAULT_V1)
    parser.add_argument("--base", default=DEFAULT_BASE)
    args = parser.parse_args()
    print_report(args.v2, args.v1, args.base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
