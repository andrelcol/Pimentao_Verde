#!/usr/bin/env python3
"""P9ToU10SafeButNotSelectedAudit — why p9→u10 safe passes lose Chain selection."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

DEFAULT_ARM_A = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_slot_escape_sanity_20260627_091600"
    "/arm_a_aligned_dx0_in8"
)
DEFAULT_BASELINE_RELAXED = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_relaxed_mark_sanity_20260627_084744"
)
DEFAULT_BASELINE_HANDOFF = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_handoff_sanity_20260627_083527"
)

GOAL_X = 52.5
FOLLOWUP_H = (1, 3, 5, 10)
BONUS_LEVELS = (0.5, 1.0, 2.0, 3.0)
ARM_A_SLOT = {"dx": 0.0, "inward": 8.0, "name": "u10_aligned_escape"}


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


def angle_deg(p9: tuple[float, float], u10: tuple[float, float]) -> float:
    return math.degrees(math.atan2(u10[1] - p9[1], u10[0] - p9[0]))


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def index_by_cycle(rows: list[dict], key: str = "cycle") -> dict[int, dict]:
    out: dict[int, dict] = {}
    for r in rows:
        c = r.get(key, r.get("anchor_cycle"))
        if isinstance(c, int):
            out[c] = r
    return out


def selected_action_bucket(action: str, receiver: int | None = None) -> str:
    a = (action or "").lower()
    if a == "dribble":
        return "dribble"
    if a == "pass":
        if receiver == 9:
            return "pass_to_9"
        if receiver and receiver != 9:
            return "pass_to_other"
        return "pass"
    if a == "hold":
        return "hold"
    if a in ("shoot", "strict_shoot", "smart_shoot"):
        return "shoot"
    return "other"


def classify_reason(row: AuditRow) -> str:
    if row.safe and not row.added_to_chain:
        return "safe_but_not_added_to_chain"
    sel = row.selected_bucket
    gap = row.score_gap
    if gap is None:
        return "selected_action_reason_unknown"
    if sel == "dribble" and gap > 0:
        if row.selected_kept_wing:
            return "score_lost_to_dribble"
        return "score_lost_to_forward_action"
    if sel in ("pass_to_other", "pass") and gap > 0:
        if row.selected_kept_wing:
            return "score_lost_to_lateral_pass"
        return "score_lost_to_forward_action"
    if row.u10_chain_rank is not None and row.u10_chain_rank > 3:
        return "candidate_low_rank"
    if row.added_to_chain and not row.u10_in_logged_top:
        return "candidate_low_rank"
    if not row.added_to_chain:
        return "chain_depth/pruning"
    if sel == "dribble":
        return "score_lost_to_dribble"
    return "selected_action_reason_unknown"


@dataclass
class AuditRow:
    batch: str
    match: str
    cycle: int
    horizon: int
    horizon_from_p9_carrier: bool
    p9_carrier_cycle: int

    p9_pos: tuple[float, float] | None = None
    u10_pos: tuple[float, float] | None = None
    target_pos: tuple[float, float] | None = None
    ball_pos: tuple[float, float] | None = None
    p9_lane: str = ""
    u10_lane: str = ""
    p9_dist_to_goal: float = -1.0
    dist_p9_u10: float = -1.0
    angle_p9_u10: float = -1.0
    u10_mark_dist: float = -1.0
    target_mark_dist: float = -1.0
    p9_pressure: float = -1.0

    generated: bool = False
    safe: bool = False
    selected: bool = False
    added_to_chain: bool = False
    pass_score: float | None = None
    pass_type: str = ""
    strict_margin: float | None = None

    u10_chain_rank: int | None = None
    u10_chain_score: float | None = None
    u10_in_logged_top: bool = False
    u10_safe_candidate: bool = False

    selected_action: str = ""
    selected_bucket: str = ""
    selected_receiver: int | None = None
    selected_target: tuple[float, float] | None = None
    selected_score: float | None = None
    selected_lane: str = ""
    score_gap: float | None = None
    selected_lateral_dribble: bool = False
    selected_kept_wing: bool = False

    reason_class: str = ""
    presupport_slot: str = ""
    presupport_active: bool = False

    followup_selected: dict[int, dict] = field(default_factory=dict)
    followup_pass_proxy: dict[int, dict] = field(default_factory=dict)


def track_presupport_slots(events: list[dict]) -> dict[int, dict]:
    """Return cycle -> {active, slot, target} from presupport u10 events."""
    active: dict | None = None
    by_cycle: dict[int, dict] = {}

    presupport_types = {
        "p9_presupport_u10_assignment_created",
        "p9_presupport_u10_assignment_executed",
        "p9_presupport_u10_handoff_extended",
        "p9_presupport_u10_assignment_released",
        "p9_presupport_u10_assignment_expired",
    }
    ordered = sorted(
        [e for e in events if e.get("type") in presupport_types],
        key=lambda e: int(e.get("cycle", 0)),
    )
    for e in ordered:
        cyc = int(e.get("cycle", 0))
        t = e.get("type", "")
        if t in (
            "p9_presupport_u10_assignment_created",
            "p9_presupport_u10_assignment_executed",
            "p9_presupport_u10_handoff_extended",
        ):
            active = {
                "active": True,
                "slot": e.get("support_slot", ""),
                "target": vec_xy(e.get("target_pos") or e.get("target")),
                "assignment_id": int(e.get("assignment_id", e.get("created_cycle", cyc))),
            }
        elif t in (
            "p9_presupport_u10_assignment_released",
            "p9_presupport_u10_assignment_expired",
        ):
            active = None
        if active:
            by_cycle[cyc] = dict(active)
    # fill forward for query at arbitrary cycle — done per-match at lookup time
    return by_cycle


def presupport_at(by_cycle: dict[int, dict], cycle: int) -> dict:
    last = None
    for c in sorted(by_cycle):
        if c > cycle:
            break
        last = by_cycle[c]
    return last or {"active": False, "slot": "", "target": None}


def chain_u10_candidate(chain: dict | None) -> dict | None:
    if not chain:
        return None
    for i, c in enumerate(chain.get("top_candidates") or [], 1):
        if int(c.get("receiver_unum") or 0) != 10:
            continue
        if (c.get("action_type") or c.get("candidate_action_type")) != "pass":
            continue
        return {**c, "_rank": i}
    return None


def wing_u10_pass(audit: dict | None) -> dict | None:
    if not audit:
        return None
    for recv in audit.get("receivers") or []:
        if int(recv.get("receiver_unum") or 0) != 10:
            continue
        bg = recv.get("best_generated_pass")
        if bg:
            return bg
    return None


def prog_snapshot(prog_by: dict[int, dict], cycle: int) -> dict | None:
    return prog_by.get(cycle) or prog_by.get(cycle - 1) or prog_by.get(cycle + 1)


def followup_state(
    idx: dict[str, Any],
    base_cycle: int,
    horizon: int,
) -> dict[str, Any]:
    cyc = base_cycle + horizon
    prog = prog_snapshot(idx["prog_by"], cyc)
    chain = idx["chain_by"].get(cyc) or idx["chain_by"].get(cyc - 1)
    carrier = int(prog.get("ball_carrier_unum", -1)) if prog else -1
    ball_lane = str((prog or {}).get("ball_carrier_lane") or (prog or {}).get("ball_lane") or "")
    dist_goal = float((prog or {}).get("dist_to_goal") or 999)
    snap = idx["support_by"].get(cyc)
    poss = None
    for p in idx["possessions"]:
        if int(p.get("start_cycle", 0)) <= cyc <= int(p.get("end_cycle", cyc)):
            poss = p
            break
    stagnant = False
    if poss:
        stagnant = abs(float(poss.get("net_x_progress") or 0)) < 1.0
    shoot = idx["shoot_by"].get(cyc) or idx["shoot_by"].get(cyc - 1)
    return {
        "cycle": cyc,
        "possession_kept": carrier in (9, 10) or bool(prog and prog.get("kickable_by_us")),
        "lost": carrier not in (-1, 9, 10) and not bool(prog and prog.get("kickable_by_us")),
        "trap": bool(prog and prog.get("p9_trap_proxy")),
        "stagnant": stagnant,
        "ball_in_wing": ball_lane == "wing",
        "ball_center_or_half_space": ball_lane in ("center", "half_space"),
        "final_third": bool(prog and prog.get("in_final_third")),
        "inside30": dist_goal <= 30.0,
        "target_points_tested": int(shoot.get("target_points_tested") or 0) if shoot else 0,
        "courses_pushed": int(shoot.get("courses_pushed") or 0) if shoot else 0,
        "selected_action": (chain or {}).get("selected_action", ""),
        "selected_lane": (chain or {}).get("selected_lane", ""),
    }


def load_match_index(match_dir: str) -> dict[str, Any]:
    match = os.path.basename(match_dir)
    support_path = os.path.join(match_dir, "support_analysis.jsonl")
    prog_path = os.path.join(match_dir, "progression_analysis.jsonl")
    dec_path = os.path.join(match_dir, "player_09_decision.jsonl")
    shoot_path = os.path.join(match_dir, "player_09_shoot.jsonl")

    support_all = load_jsonl(support_path)
    followups = [r for r in support_all if r.get("type") == "p9_presupport_u10_chain_followup"]
    support_snaps = [
        r for r in support_all if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9
    ]

    prog = [
        r
        for r in load_jsonl(prog_path)
        if r.get("type") == "offensive_progression_snapshot"
    ]
    possessions = [
        r for r in load_jsonl(prog_path) if r.get("type") == "possession_sequence_summary"
    ]

    dec_all = load_jsonl(dec_path)
    dec_by: dict[tuple[int, str], dict] = {}
    for r in dec_all:
        dec_by[(int(r.get("cycle", -1)), r.get("type", ""))] = r

    shoots = load_jsonl(shoot_path)
    shoot_by = index_by_cycle(
        [r for r in shoots if r.get("type") == "shoot_generator_summary" and r.get("kickable")]
    )

    presupport_by = track_presupport_slots(support_all)

    return {
        "match": match,
        "match_dir": match_dir,
        "followups": followups,
        "presupport_by": presupport_by,
        "prog_by": index_by_cycle(prog),
        "support_by": index_by_cycle(support_snaps),
        "chain_by": index_by_cycle([r for r in dec_all if r.get("type") == "chain_action_candidates"]),
        "dec_by": dec_by,
        "possessions": possessions,
        "shoot_by": shoot_by,
    }


def build_rows_for_batch(
    batch_label: str,
    root: str,
    *,
    require_arm_a_slot: bool = False,
) -> tuple[list[AuditRow], dict[str, int]]:
    counts = Counter()
    rows: list[AuditRow] = []

    for match_dir in sorted(glob.glob(os.path.join(root, "match_*"))):
        idx = load_match_index(match_dir)
        match = idx["match"]

        for fu in idx["followups"]:
            if not fu.get("pass_generated"):
                continue
            counts["generated"] += 1
            if fu.get("pass_safe"):
                counts["safe"] += 1
            if fu.get("pass_selected"):
                counts["selected"] += 1

            if not (fu.get("pass_safe") and not fu.get("pass_selected")):
                continue

            cyc = int(fu.get("cycle", 0))
            if not fu.get("p9_kickable"):
                continue
            dgoal = float(fu.get("p9_dist_to_goal") or 999)
            if not (35.0 < dgoal <= 60.0):
                continue
            if not fu.get("p9_wing"):
                continue

            ps = presupport_at(idx["presupport_by"], cyc)
            if require_arm_a_slot:
                slot = ps.get("slot", "")
                if slot and slot != ARM_A_SLOT["name"]:
                    continue
                if not ps.get("active") and not fu.get("handoff_extended"):
                    # allow handoff windows even if presupport state sparse
                    pass

            chain = idx["chain_by"].get(cyc)
            rescore = idx["dec_by"].get((cyc, "wing_support_pass_rescore_dryrun"))
            audit = idx["dec_by"].get((cyc, "wing_support_pass_target_audit"))
            u10c = chain_u10_candidate(chain)
            wpass = wing_u10_pass(audit)

            p9 = vec_xy(fu.get("p9_pos"))
            u10 = vec_xy(fu.get("u10_pos"))
            tgt = vec_xy(fu.get("target_pos"))
            ball = vec_xy(fu.get("ball_pos"))

            sel_action = (chain or {}).get("selected_action") or fu.get("p9_selected_action") or ""
            sel_score = None
            if chain and chain.get("selected_score") is not None:
                sel_score = float(chain["selected_score"])
            elif rescore and rescore.get("selected_score") is not None:
                sel_score = float(rescore["selected_score"])

            pass_score = fu.get("pass_score")
            if pass_score is None and wpass:
                pass_score = wpass.get("score")
            if pass_score is not None:
                pass_score = float(pass_score)

            gap = None
            if sel_score is not None and pass_score is not None:
                gap = sel_score - pass_score

            sel_tgt = vec_xy((chain or {}).get("selected_target"))
            sel_lane = str((chain or {}).get("selected_lane") or "")
            sel_recv = None
            if chain:
                for tc in chain.get("top_candidates") or []:
                    if int(tc.get("rank", 0)) == 1:
                        sel_recv = int(tc.get("receiver_unum") or 0) or None
                        break

            row = AuditRow(
                batch=batch_label,
                match=match,
                cycle=cyc,
                horizon=int(fu.get("horizon", 0)),
                horizon_from_p9_carrier=bool(fu.get("horizon_from_p9_carrier")),
                p9_carrier_cycle=int(fu.get("p9_carrier_cycle", -1)),
                p9_pos=p9,
                u10_pos=u10,
                target_pos=tgt,
                ball_pos=ball,
                p9_lane="wing",
                u10_lane=lane_from_y(u10[1]) if u10 else "",
                p9_dist_to_goal=dgoal,
                dist_p9_u10=dist(p9, u10) if p9 and u10 else -1.0,
                angle_p9_u10=angle_deg(p9, u10) if p9 and u10 else -1.0,
                u10_mark_dist=float(fu.get("u10_mark_dist") or -1),
                target_mark_dist=float(fu.get("target_mark_dist") or -1),
                generated=True,
                safe=True,
                selected=False,
                added_to_chain=bool(fu.get("added_to_chain")),
                pass_score=pass_score,
                pass_type=str((wpass or {}).get("pass_type") or (wpass or {}).get("kind") or ""),
                strict_margin=float(wpass.get("safety_margin") or wpass.get("normalized_intercept_margin") or -1)
                if wpass
                else None,
                u10_chain_rank=int(u10c["_rank"]) if u10c else None,
                u10_chain_score=float(u10c.get("evaluation")) if u10c else None,
                u10_in_logged_top=bool(u10c),
                u10_safe_candidate=bool(u10c.get("safe_candidate")) if u10c else False,
                selected_action=sel_action,
                selected_bucket=selected_action_bucket(sel_action, sel_recv),
                selected_receiver=sel_recv,
                selected_target=sel_tgt,
                selected_score=sel_score,
                selected_lane=sel_lane,
                score_gap=gap,
                selected_lateral_dribble=sel_action == "dribble" and sel_lane == "wing",
                selected_kept_wing=sel_lane == "wing" or (
                    sel_tgt is not None and lane_from_y(sel_tgt[1]) == "wing"
                ),
                presupport_slot=str(ps.get("slot") or ""),
                presupport_active=bool(ps.get("active")),
            )

            base = int(fu.get("followup_base_cycle", fu.get("anchor_cycle", cyc)))
            for h in FOLLOWUP_H:
                row.followup_selected[h] = followup_state(idx, base, h)

            row.reason_class = classify_reason(row)
            rows.append(row)
            counts["safe_not_selected"] += 1

    return rows, dict(counts)


def build_selected_rows(batch_label: str, root: str) -> list[dict]:
    out: list[dict] = []
    for match_dir in sorted(glob.glob(os.path.join(root, "match_*"))):
        idx = load_match_index(match_dir)
        for fu in idx["followups"]:
            if not (fu.get("pass_generated") and fu.get("pass_safe") and fu.get("pass_selected")):
                continue
            cyc = int(fu.get("cycle", 0))
            base = int(fu.get("followup_base_cycle", fu.get("anchor_cycle", cyc)))
            fu_h: dict[int, dict] = {}
            for h in FOLLOWUP_H:
                fu_h[h] = followup_state(idx, base, h)
            out.append(
                {
                    "batch": batch_label,
                    "match": idx["match"],
                    "cycle": cyc,
                    "horizon": int(fu.get("horizon", 0)),
                    "pass_score": fu.get("pass_score"),
                    "followup": fu_h,
                }
            )
    return out


def bonus_flip_counts(rows: list[AuditRow]) -> dict[float, int]:
    out: dict[float, int] = {b: 0 for b in BONUS_LEVELS}
    for r in rows:
        if r.score_gap is None or r.pass_score is None or r.selected_score is None:
            continue
        for b in BONUS_LEVELS:
            if r.pass_score + b > r.selected_score + 1e-9:
                out[b] += 1
    return out


def summarize_followups(rows: list[AuditRow], key: str) -> dict[str, float]:
    stats: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        for h, st in r.followup_selected.items():
            for k in (
                "lost",
                "trap",
                "stagnant",
                "ball_in_wing",
                "ball_center_or_half_space",
                "final_third",
                "inside30",
            ):
                stats[f"{k}+{h}"].append(1.0 if st.get(k) else 0.0)
            stats[f"courses+{h}"].append(float(st.get("courses_pushed") or 0))
            stats[f"t25+{h}"].append(1.0 if st.get("target_points_tested") else 0.0)
    return {k: 100.0 * statistics.mean(v) if v else 0.0 for k, v in stats.items()}


def print_report(
    arm_rows: list[AuditRow],
    arm_counts: dict[str, int],
    baseline_counts: dict[str, dict[str, int]],
    selected_old: list[dict],
    arm_root: str,
    baselines: dict[str, str],
) -> None:
    print("=== P9ToU10SafeButNotSelectedAudit ===\n")

    print("A. Lotes analisados")
    print(f"  Arm A (foco): {arm_root}")
    for label, path in baselines.items():
        print(f"  baseline {label}: {path}")
    print()

    print("B. Total p9→u10 generated/safe/selected")
    print(f"  Arm A: gen={arm_counts.get('generated',0)} safe={arm_counts.get('safe',0)} "
          f"sel={arm_counts.get('selected',0)}")
    for label, c in baseline_counts.items():
        print(f"  {label}: gen={c.get('generated',0)} safe={c.get('safe',0)} sel={c.get('selected',0)}")
    print()

    print("C. Arm A: safe-but-not-selected count")
    print(f"  {len(arm_rows)} eventos (p9 kickable, wing 35–60, slot escape)")
    print()

    if not arm_rows:
        print("  Sem eventos — amostra insuficiente.")
        return

    sel_buckets = Counter(r.selected_bucket for r in arm_rows)
    print("D. Ação que venceu p9→u10 (Arm A safe-not-selected)")
    for k in ("dribble", "pass", "pass_to_other", "hold", "shoot", "other"):
        if sel_buckets.get(k):
            print(f"  {k}: {sel_buckets[k]} ({pct(sel_buckets[k], len(arm_rows))})")
    lateral_drib = sum(1 for r in arm_rows if r.selected_lateral_dribble)
    print(f"  selected lateral dribble (wing): {lateral_drib}/{len(arm_rows)}")
    print()

    gaps = [r.score_gap for r in arm_rows if r.score_gap is not None]
    print("E. Score gap (selected − p9→u10)")
    if gaps:
        print(f"  mediana: {statistics.median(gaps):.2f}")
        print(f"  min/max: {min(gaps):.2f} / {max(gaps):.2f}")
        print(f"  mean: {statistics.mean(gaps):.2f}")
    else:
        print("  (score_gap indisponível)")
    bonus = bonus_flip_counts(arm_rows)
    print("  dry-run bônus local (pass+bonus > selected):")
    for b in BONUS_LEVELS:
        print(f"    +{b}: {bonus[b]}/{len(arm_rows)} ({pct(bonus[b], len(arm_rows))})")
    print()

    fu = summarize_followups(arm_rows, "selected")
    print("F. Follow-up da ação selecionada (+1/+3/+5/+10)")
    for h in FOLLOWUP_H:
        print(
            f"  +{h}: lost={fu.get(f'lost+{h}',0):.0f}% trap={fu.get(f'trap+{h}',0):.0f}% "
            f"stagnant={fu.get(f'stagnant+{h}',0):.0f}% wing={fu.get(f'ball_in_wing+{h}',0):.0f}% "
            f"center/hs={fu.get(f'ball_center_or_half_space+{h}',0):.0f}% "
            f"inside30={fu.get(f'inside30+{h}',0):.0f}% courses={fu.get(f'courses+{h}',0):.1f}"
        )
    print()

    print("G. p9→u10 selected em lotes antigos")
    if not selected_old:
        print("  Nenhum safe+selected nos baselines (handoff teve sel=2 mas podem ser horizons distintos).")
    else:
        print(f"  n={len(selected_old)}")
        for h in FOLLOWUP_H:
            kept = statistics.mean(
                1.0 if r["followup"][h].get("possession_kept") else 0.0 for r in selected_old
            ) * 100
            wing = statistics.mean(
                1.0 if r["followup"][h].get("ball_in_wing") else 0.0 for r in selected_old
            ) * 100
            cen = statistics.mean(
                1.0 if r["followup"][h].get("ball_center_or_half_space") else 0.0 for r in selected_old
            ) * 100
            print(f"  +{h}: poss_kept={kept:.0f}% wing={wing:.0f}% center/hs={cen:.0f}%")
    print()

    reasons = Counter(r.reason_class for r in arm_rows)
    print("H. Diagnóstico")
    print(f"  classificação: {dict(reasons.most_common())}")
    drib_wins = sel_buckets.get("dribble", 0)
    if drib_wins >= len(arm_rows) * 0.6:
        print("  → Chain prefere dribble por score (dominante).")
    not_in_top = sum(1 for r in arm_rows if r.added_to_chain and not r.u10_in_logged_top)
    if not_in_top:
        print(f"  → {not_in_top}/{len(arm_rows)} safe added_to_chain mas fora do top-5 logado da Chain.")
    not_added = reasons.get("safe_but_not_added_to_chain", 0) + reasons.get("chain_depth/pruning", 0)
    if not_added:
        print(f"  → {not_added} casos safe mas não added_to_chain / pruning.")
    if gaps and statistics.median(gaps) <= 2.0:
        print("  → score gap mediano pequeno — preferência local dry-run pode bastar.")
    elif gaps and statistics.median(gaps) > 3.0:
        print("  → score gap mediano grande — ajuste local provavelmente insuficiente.")
    if len(arm_rows) < 10:
        print(f"  → amostra pequena ({len(arm_rows)} eventos) — cautela na conclusão.")
    print()

    print("I. Próximo passo recomendado")
    if len(arm_rows) < 10:
        print("  - Sanity maior Arm A (6–9×120s) para ampliar amostra safe-not-selected.")
    if gaps and bonus.get(1.0, 0) >= len(arm_rows) * 0.3:
        print("  - Dry-run preferência local p9→u10 escape (+1..+2) antes de A/B.")
    elif gaps and statistics.median(gaps) > 4.0:
        print("  - Auditar Chain scoring / field evaluator (gap grande).")
    print("  - A/B u10 escape support ainda NÃO recomendado (selected=0 no Arm A).")
    print()

    print("--- Top lists (Arm A) ---")
    def fmt_gap(g: float | None) -> str:
        return f"{g:.2f}" if g is not None else "n/a"

    def fmt_score(s: float | None) -> str:
        return f"{s:.2f}" if s is not None else "n/a"

    print("\nTodos safe-not-selected:")
    for r in sorted(arm_rows, key=lambda x: (x.match, x.cycle)):
        print(
            f"  {r.match} c={r.cycle} h={r.horizon} gap={fmt_gap(r.score_gap)} "
            f"pass={fmt_score(r.pass_score)} sel={r.selected_action}({fmt_score(r.selected_score)}) "
            f"rank={r.u10_chain_rank} reason={r.reason_class}"
        )

    by_gap = sorted([r for r in arm_rows if r.score_gap is not None], key=lambda x: x.score_gap)
    print("\nTop safe menor gap (quase vence):")
    for r in by_gap[:5]:
        print(
            f"  c={r.cycle} gap={r.score_gap:.2f} pass={r.pass_score:.2f} sel={r.selected_action} "
            f"score={r.selected_score:.2f}"
        )
    print("\nTop safe maior gap:")
    for r in sorted(by_gap, key=lambda x: -x.score_gap)[:5]:
        print(
            f"  c={r.cycle} gap={r.score_gap:.2f} pass={r.pass_score:.2f} sel={r.selected_action} "
            f"score={r.selected_score:.2f}"
        )

    bad = []
    for r in arm_rows:
        fu5 = r.followup_selected.get(5, {})
        if fu5.get("lost") or fu5.get("trap") or fu5.get("stagnant"):
            bad.append((r, fu5))
    print("\nTop selected→ trap/stagnant/lost @+5:")
    for r, fu5 in bad[:5]:
        flags = []
        if fu5.get("lost"):
            flags.append("lost")
        if fu5.get("trap"):
            flags.append("trap")
        if fu5.get("stagnant"):
            flags.append("stagnant")
        print(f"  c={r.cycle} gap={r.score_gap} sel={r.selected_action} +5={','.join(flags)}")

    drib_lost = [r for r in arm_rows if r.selected_bucket == "dribble"]
    print("\nTop perdeu para dribble:")
    for r in sorted(drib_lost, key=lambda x: -(x.score_gap or 0))[:5]:
        print(
            f"  c={r.cycle} gap={r.score_gap:.2f} pass={r.pass_score:.2f} dribble→{r.selected_target} "
            f"kept_wing={r.selected_kept_wing}"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="P9ToU10SafeButNotSelectedAudit")
    ap.add_argument("--arm-a", default=DEFAULT_ARM_A)
    ap.add_argument("--baseline-relaxed", default=DEFAULT_BASELINE_RELAXED)
    ap.add_argument("--baseline-handoff", default=DEFAULT_BASELINE_HANDOFF)
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()

    if not os.path.isdir(args.arm_a):
        print(f"Missing Arm A root: {args.arm_a}", file=sys.stderr)
        sys.exit(1)

    arm_rows, arm_counts = build_rows_for_batch("arm_a", args.arm_a, require_arm_a_slot=True)

    baseline_counts: dict[str, dict[str, int]] = {}
    selected_old: list[dict] = []
    baselines = {}
    for label, path in (
        ("relaxed", args.baseline_relaxed),
        ("handoff", args.baseline_handoff),
    ):
        if os.path.isdir(path):
            baselines[label] = path
            _, c = build_rows_for_batch(label, path, require_arm_a_slot=False)
            baseline_counts[label] = c
            selected_old.extend(build_selected_rows(label, path))

    print_report(
        arm_rows,
        arm_counts,
        baseline_counts,
        selected_old,
        args.arm_a,
        baselines,
    )

    if args.json_out:
        payload = {
            "arm_a_counts": arm_counts,
            "baseline_counts": baseline_counts,
            "safe_not_selected": [asdict(r) for r in arm_rows],
            "selected_baseline": selected_old,
        }
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, default=str)
            f.write("\n")
        print(f"\nJSON: {args.json_out}")


if __name__ == "__main__":
    main()
