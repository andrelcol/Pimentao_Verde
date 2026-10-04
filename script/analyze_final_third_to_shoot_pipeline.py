#!/usr/bin/env python3
"""Diagnose final_third kickable -> inside30m -> shoot generator funnel (read-only)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

PITCH_HALF_WIDTH = 34.0
DEFAULT_BATCHES = [
    ("conservative_baseline", "/tmp/pv_debug/batch_runs/progressive_pass_tier_bonus_conservative_baseline_20260527"),
    ("conservative_experiment", "/tmp/pv_debug/batch_runs/progressive_pass_tier_bonus_conservative_experiment_20260527"),
    ("tier_bonus_baseline_p", "/tmp/pv_debug/batch_runs/progressive_pass_tier_bonus_baseline_20260527p"),
    ("tier_bonus_experiment_q", "/tmp/pv_debug/batch_runs/progressive_pass_tier_bonus_experiment_20260527q"),
]


def load_jsonl(path: str) -> Iterable[Dict[str, Any]]:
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


def match_dirs(root: str) -> List[str]:
    if os.path.isfile(os.path.join(root, "match_meta.jsonl")):
        return [root]
    out: List[str] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        if os.path.isfile(os.path.join(md, "match_meta.jsonl")):
            out.append(md)
            continue
        for sub in glob.glob(os.path.join(md, "match_*")):
            if os.path.isfile(os.path.join(sub, "match_meta.jsonl")):
                out.append(sub)
    return out


def pos_xy(row: Dict[str, Any], key: str) -> Tuple[Optional[float], Optional[float]]:
    p = row.get(key)
    if isinstance(p, dict):
        return p.get("x"), p.get("y")
    return None, None


def attack_lane(y: Optional[float]) -> str:
    if y is None:
        return "unknown"
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def player_bucket(unum: Any) -> str:
    u = int(unum) if unum is not None else 0
    if u in (9, 10, 11):
        return str(u)
    return "other"


def dist_band(d: Optional[float]) -> str:
    if d is None:
        return "unknown"
    if d <= 30.0:
        return "<=30m"
    if d <= 35.0:
        return "30-35m"
    if d <= 40.0:
        return "35-40m"
    return ">40m"


def dedupe_summaries(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    best: Dict[Tuple[Any, ...], Tuple[Tuple[int, int, int], Dict[str, Any]]] = {}
    for r in rows:
        if r.get("type") != "shoot_generator_summary":
            continue
        if not (r.get("kickable") and r.get("final_third")):
            continue
        key = (r.get("_batch"), r.get("_match"), r.get("cycle"), r.get("unum"))
        score = (
            1 if r.get("gate_failed") == "none" else 0,
            int(r.get("target_points_tested") or 0),
            int(r.get("courses_pushed") or 0),
        )
        if key not in best or score > best[key][0]:
            best[key] = (score, r)
    return [v[1] for v in best.values()]


def load_decision_index(match_dir: str) -> Dict[Tuple[int, int], Dict[str, Any]]:
    idx: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for path in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
        for row in load_jsonl(path):
            if row.get("type") != "kick_decision":
                continue
            if not row.get("kickable"):
                continue
            key = (int(row["cycle"]), int(row["unum"]))
            idx[key] = row
    return idx


def load_progression_index(match_dir: str) -> Dict[Tuple[int, int], Dict[str, Any]]:
    idx: Dict[Tuple[int, int], Dict[str, Any]] = {}
    path = os.path.join(match_dir, "progression_analysis.jsonl")
    for row in load_jsonl(path):
        if row.get("type") != "offensive_progression_snapshot":
            continue
        if not row.get("kickable_by_us"):
            continue
        carrier = int(row.get("ball_carrier_unum") or 0)
        if carrier <= 0:
            continue
        key = (int(row["cycle"]), carrier)
        idx[key] = row
    return idx


def classify_block_reason(row: Dict[str, Any], decision: Optional[Dict[str, Any]]) -> str:
    dist = row.get("self_dist_to_goal")
    gate = row.get("gate_failed") or "unknown"
    targets = int(row.get("target_points_tested") or 0)
    pushed = int(row.get("courses_pushed") or 0)
    _, sy = pos_xy(row, "self_pos")

    if dist is not None and dist > 30.0:
        if gate == "self_distance":
            return "outside_30m_self_distance_gate"
        return "outside_30m"

    if dist is not None and 30.0 < dist <= 35.0:
        return "near_miss_30_35m"

    if sy is not None and abs(sy) >= 20.0 and dist is not None and dist <= 35.0:
        return "wide_y_lane"

    if targets == 0 and gate != "none":
        return "no_target_points_gate"

    if targets == 0:
        return "no_target_points_tested"

    if targets == 25 and pushed == 0:
        rej_opp = int(row.get("rejected_opponent_reach") or 0)
        rej_goalie = int(row.get("rejected_goalie_precheck") or 0)
        if rej_goalie > 0 and rej_opp == 0:
            return "goalie_precheck_blocked"
        if rej_opp > 0:
            return "opponent_reach_blocked_all_targets"
        return "generator_no_course_pushed"

    if decision:
        act = decision.get("selected_action") or "unknown"
        if act == "pass":
            d = decision.get("pass_direction") or ""
            if d in ("backward", "lateral"):
                return f"chose_pass_{d}"
            return "chose_pass"
        if act in ("dribble", "hold", "shoot"):
            return f"chose_{act}"
        if act:
            return f"chose_{act}"

    return "other"


def enrich_row(
    row: Dict[str, Any],
    decision: Optional[Dict[str, Any]],
    prog: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    sx, sy = pos_xy(row, "self_pos")
    bx, by = pos_xy(row, "ball_pos")
    dist = row.get("self_dist_to_goal")
    out: Dict[str, Any] = {
        "batch": row.get("_batch"),
        "match": os.path.basename(row.get("_match", "")),
        "cycle": row.get("cycle"),
        "unum": row.get("unum"),
        "self_x": sx,
        "self_y": sy,
        "ball_x": bx,
        "ball_y": by,
        "lane": attack_lane(sy),
        "player_bucket": player_bucket(row.get("unum")),
        "self_dist_to_goal": dist,
        "ball_dist_to_goal": row.get("ball_dist_to_goal"),
        "abs_y": abs(sy) if sy is not None else None,
        "attack_goal_x": row.get("attack_goal_x"),
        "attack_goal_y": row.get("attack_goal_y"),
        "gate_failed": row.get("gate_failed"),
        "self_within_shoot_range": row.get("self_within_shoot_range"),
        "target_points_tested": row.get("target_points_tested"),
        "courses_pushed": row.get("courses_pushed"),
        "do_shoot_success": False,
        "dist_band": dist_band(dist),
        "rejected_goalie_precheck": row.get("rejected_goalie_precheck"),
        "rejected_opponent_reach": row.get("rejected_opponent_reach"),
        "early_exit": row.get("early_exit"),
        "block_reason": classify_block_reason(row, decision),
    }
    if decision:
        out["selected_action"] = decision.get("selected_action")
        out["pass_direction"] = decision.get("pass_direction")
        out["dribble_direction"] = decision.get("dribble_direction")
        out["target_dist_to_goal"] = decision.get("target_dist_to_goal")
        out["nearest_opponent_dist"] = decision.get("nearest_opponent_dist")
        out["chain_has_shoot_candidate"] = decision.get("chain_has_shoot_candidate")
        tx, ty = pos_xy(decision, "target_point")
        out["selected_target_x"] = tx
        out["selected_target_y"] = ty
    else:
        out["selected_action"] = None
        out["nearest_opponent_dist"] = None
        out["chain_has_shoot_candidate"] = None

    if prog:
        out["opponents_between_ball_and_goal"] = prog.get("opponents_between_ball_and_goal")
        out["opponent_defensive_line_x"] = prog.get("opponent_defensive_line_x")
        out["nearest_presser_dist"] = prog.get("nearest_presser_dist")
    else:
        out["opponents_between_ball_and_goal"] = None
        out["opponent_defensive_line_x"] = None

    return out


def analyze_batch_root(batch_label: str, root: str) -> Dict[str, Any]:
    summaries: List[Dict[str, Any]] = []
    do_shoot_success = 0
    for md in match_dirs(root):
        dec_idx = load_decision_index(md)
        prog_idx = load_progression_index(md)
        for path in glob.glob(os.path.join(md, "player_*_shoot.jsonl")):
            for row in load_jsonl(path):
                if row.get("type") == "do_shoot_success":
                    do_shoot_success += 1
                if row.get("type") != "shoot_generator_summary":
                    continue
                row = dict(row)
                row["_batch"] = batch_label
                row["_match"] = md
                summaries.append(row)

    kf = dedupe_summaries(summaries)
    dec_by_match: Dict[str, Dict[Tuple[int, int], Dict[str, Any]]] = {}
    prog_by_match: Dict[str, Dict[Tuple[int, int], Dict[str, Any]]] = {}
    events: List[Dict[str, Any]] = []
    for row in kf:
        md = row["_match"]
        if md not in dec_by_match:
            dec_by_match[md] = load_decision_index(md)
            prog_by_match[md] = load_progression_index(md)
        key = (int(row["cycle"]), int(row["unum"]))
        dec = dec_by_match[md].get(key)
        prog = prog_by_match[md].get(key)
        events.append(enrich_row(row, dec, prog))

    inside30 = [e for e in events if (e.get("self_dist_to_goal") or 999) <= 30]
    band_30_35 = [e for e in events if e.get("dist_band") == "30-35m"]
    band_35_40 = [e for e in events if e.get("dist_band") == "35-40m"]
    band_gt40 = [e for e in events if e.get("dist_band") == ">40m"]
    targets25 = [e for e in events if e.get("target_points_tested") == 25]
    pushed = [e for e in events if (e.get("courses_pushed") or 0) > 0]

    return {
        "label": batch_label,
        "root": root,
        "matches": len(match_dirs(root)),
        "events": events,
        "funnel": {
            "final_third_kickable": len(events),
            "inside30m": len(inside30),
            "30_35m": len(band_30_35),
            "35_40m": len(band_35_40),
            "gt40m": len(band_gt40),
            "target_points_25": len(targets25),
            "courses_pushed_gt0": len(pushed),
            "do_shoot_success": do_shoot_success,
        },
        "block_reasons": Counter(e["block_reason"] for e in events),
        "gate_failed": Counter(e.get("gate_failed") for e in events),
        "dist_band": Counter(e["dist_band"] for e in events),
        "lane": Counter(e["lane"] for e in events),
        "player": Counter(e["player_bucket"] for e in events),
        "actions_inside30": Counter(
            e.get("selected_action") for e in inside30 if e.get("selected_action")
        ),
        "actions_near": Counter(
            e.get("selected_action")
            for e in events
            if e.get("dist_band") in ("<=30m", "30-35m") and e.get("selected_action")
        ),
    }


def top_cases(events: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    def slim(e: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "match": e["match"],
            "cycle": e["cycle"],
            "unum": e["unum"],
            "dist": round(float(e["self_dist_to_goal"] or 0), 2),
            "lane": e["lane"],
            "abs_y": round(float(e["abs_y"] or 0), 1) if e.get("abs_y") is not None else None,
            "gate": e.get("gate_failed"),
            "targets": e.get("target_points_tested"),
            "pushed": e.get("courses_pushed"),
            "action": e.get("selected_action"),
            "pass_dir": e.get("pass_direction"),
            "block": e.get("block_reason"),
            "nearest_opp": e.get("nearest_opponent_dist"),
            "chain_shoot_cand": e.get("chain_has_shoot_candidate"),
        }

    closest_no_targets = sorted(
        [e for e in events if e.get("target_points_tested") != 25],
        key=lambda e: float(e.get("self_dist_to_goal") or 999),
    )[:20]

    half_center_30_35 = sorted(
        [
            e
            for e in events
            if e.get("dist_band") == "30-35m" and e.get("lane") in ("half_space", "center")
        ],
        key=lambda e: float(e.get("self_dist_to_goal") or 999),
    )[:20]

    attackers_backward = sorted(
        [
            e
            for e in events
            if e.get("player_bucket") in ("9", "10", "11")
            and e.get("selected_action") == "pass"
            and e.get("pass_direction") in ("backward", "lateral")
        ],
        key=lambda e: float(e.get("self_dist_to_goal") or 999),
    )[:20]

    dribble_inward = sorted(
        [
            e
            for e in events
            if e.get("selected_action") == "dribble"
            and e.get("dist_band") in ("30-35m", "35-40m", ">40m")
            and (e.get("abs_y") or 0) >= 15
        ],
        key=lambda e: -float(e.get("abs_y") or 0),
    )[:20]

    return {
        "closest_no_targets25": [slim(e) for e in closest_no_targets],
        "half_center_30_35m": [slim(e) for e in half_center_30_35],
        "attackers_911_backward_pass": [slim(e) for e in attackers_backward],
        "wing_dribble_could_centralize": [slim(e) for e in dribble_inward],
    }


def fmt_funnel(f: Dict[str, int]) -> str:
    n = max(1, f["final_third_kickable"])
    return (
        f"kf={f['final_third_kickable']} -> inside30={f['inside30m']} ({100*f['inside30m']/n:.1f}%) "
        f"-> t25={f['target_points_25']} -> pushed={f['courses_pushed_gt0']} -> shoot_ok={f['do_shoot_success']}"
    )


def print_report(results: List[Dict[str, Any]]) -> None:
    print("=" * 78)
    print("FINAL THIRD -> SHOOT PIPELINE DIAGNOSTIC")
    print("=" * 78)

    print("\n## A. Lotes analisados")
    for r in results:
        exists = os.path.isdir(r["root"])
        print(f"  - {r['label']}: {r['root']} ({'ok' if exists else 'MISSING'}, matches={r['matches']})")

    print("\n## B. Funil (deduped kickable+final_third per cycle/player/match)")
    for r in results:
        print(f"\n  [{r['label']}] {fmt_funnel(r['funnel'])}")

    print("\n## C. Distância / lane / jogador (agregado por lote)")
    for r in results:
        print(f"\n  [{r['label']}] dist: {dict(r['dist_band'])}")
        print(f"    lane: {dict(r['lane'])}")
        print(f"    player: {dict(r['player'])}")

    print("\n## D. Ações escolhidas (<=30m e near 30-35m)")
    for r in results:
        print(f"\n  [{r['label']}] inside30 actions: {dict(r['actions_inside30'])}")
        print(f"    near-range actions: {dict(r['actions_near'])}")

    print("\n## E. Motivos principais de bloqueio")
    for r in results:
        print(f"\n  [{r['label']}]")
        for reason, cnt in r["block_reasons"].most_common(12):
            pct = 100 * cnt / max(1, r["funnel"]["final_third_kickable"])
            print(f"    {reason}: {cnt} ({pct:.1f}%)")
        print(f"    gate_failed: {dict(r['gate_failed'].most_common(6))}")

    print("\n## F. Top cases (tier_bonus_experiment_q — mais dados inside30)")
    q = next((r for r in results if "experiment_q" in r["label"]), results[-1] if results else None)
    if q:
        tops = top_cases(q["events"])
        for title, rows in tops.items():
            print(f"\n  ### {title} (n={len(rows)})")
            for row in rows[:10]:
                print(f"    {row}")

    print("\n## G. Diagnóstico")
    print(
        "  1) Gargalo primário = DISTÂNCIA: final_third (zona x) ≠ dentro de 30m do gol."
        " A maioria dos kickable+final_third tem self_dist_to_goal >40m (asa), gate_failed=self_distance,"
        " target_points_tested=0."
    )
    print(
        "  2) Quando chega inside30 (lotes tier_bonus p/q), ShootGenerator roda (targets=25) mas"
        " courses_pushed=0 — bloqueio dominante = opponent_reach em todos os alvos (asa, |y|~24)."
    )
    print(
        "  3) DECISÃO: mesmo inside30, ChainAction frequentemente tem shoot_candidate_count=0"
        " e escolhe dribble/passe (não é só ShootGenerator)."
    )
    print(
        "  4) LANE: final_third kickable concentrado em wing; half_space/center raros perto do gol."
    )
    print(
        "  5) ProgressivePassTierBonus conservador não aproxima do range real (0 inside30 nos lotes conservadores)."
    )

    print("\n## H. Próximo experimento recomendado (sem implementar)")
    print("  Opção A (observabilidade): log dedicado quando inside30 + targets25 + courses_pushed=0")
    print("    com blocking_opponent_unum por alvo — confirmar se bloqueio é path/asa.")
    print("  Opção B (posicionamento, fora shoot): dry-run reward por aproximar |y| e x sem mudar gerador.")
    print("  Opção C (chain only): dry-run contagem de por que shoot não entra em first_step_candidates")
    print("    quando gate_failed=none — separar decisão vs gerador.")
    print("  NÃO recomendar mudar opponentCanReach/goalie até mapear bloqueios com logs A.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--batch",
        action="append",
        nargs=2,
        metavar=("LABEL", "PATH"),
        help="Batch label and root path (repeatable)",
    )
    args = ap.parse_args()

    batches = DEFAULT_BATCHES
    if args.batch:
        batches = [(label, path) for label, path in args.batch]

    results: List[Dict[str, Any]] = []
    for label, path in batches:
        if not os.path.isdir(path):
            print(f"SKIP missing: {label} {path}")
            continue
        results.append(analyze_batch_root(label, path))

    print_report(results)


if __name__ == "__main__":
    main()
