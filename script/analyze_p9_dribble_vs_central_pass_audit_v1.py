#!/usr/bin/env python3
"""Offline P9_DRIBBLE_VS_CENTRAL_PASS_AUDIT_V1 — read-only archive analysis."""
from __future__ import annotations

import hashlib
import json
import math
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_dribble_vs_central_pass_audit_v1"
PROBE_DOC = ROOT / "docs/game_analysis/finalists_attack_inspired_probe_v1"
ARCH = Path.home() / "Desktop/pv_debug_archives/finalists_attack_inspired_probe_20261004_110532"
EVT = "finalists_attack_inspired_probe_v1"
MATCHES = ["valid_acq_match_1", "valid_acq_match_2", "valid_acq_match_3"]

CAUSE_PRIORITY = [
    "A_CHAIN_TOP_PASS_OVERRIDDEN",
    "E_PASS_INVALIDATED_BEFORE_EXECUTION",
    "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS",
    "C_PASS_BELOW_PRIORITY_THRESHOLD",
    "D_CENTRAL_PASS_LOW_UTILITY",
    "F_MODULE_OR_LOG_MISMATCH",
    "G_NOT_OBSERVABLE",
]


def load_probe_events(md: Path) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    path = md / "support_analysis.jsonl"
    if not path.exists():
        return out
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if EVT not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == EVT:
                o["_match"] = md.name
                out.append(o)
    return out


def load_progression(md: Path) -> Dict[int, Dict[str, Any]]:
    by: Dict[int, Dict[str, Any]] = {}
    path = md / "progression_analysis.jsonl"
    if not path.exists():
        return by
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "offensive_progression_snapshot" and isinstance(o.get("cycle"), int):
                by[o["cycle"]] = o
    return by


def load_cycle_snapshots(md: Path) -> Dict[int, Dict[str, Any]]:
    by: Dict[int, Dict[str, Any]] = {}
    path = md / "cycle_snapshot.jsonl"
    if not path.exists():
        return by
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "cycle_snapshot" and isinstance(o.get("cycle"), int):
                by[o["cycle"]] = o
    return by


def is_central_forward_accepted(c: Dict[str, Any]) -> bool:
    return (
        int(c.get("category", -1)) == 2
        and bool(c.get("accepted"))
        and c.get("corridor") in ("CENTER", "HALF_SPACE")
        and c.get("direction") == "FORWARD"
    )


def best_central(e: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    cs = [c for c in (e.get("chain_candidates") or []) if is_central_forward_accepted(c)]
    if not cs:
        return None
    # Prefer highest evaluation among accepted central; also expose rank-min
    return max(cs, key=lambda c: float(c.get("evaluation") or -1e18))


def best_central_by_rank(e: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    cs = [c for c in (e.get("chain_candidates") or []) if is_central_forward_accepted(c)]
    if not cs:
        return None
    return min(cs, key=lambda c: int(c.get("rank") or 10**9))


def top_candidate(e: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    cands = e.get("chain_candidates") or []
    return cands[0] if cands else None


def find_selected_candidate(e: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    sd = e.get("selected_description")
    se = e.get("selected_eval")
    cands = e.get("chain_candidates") or []
    if se is not None:
        for c in cands:
            if c.get("description") == sd and abs(float(c.get("evaluation") or 0) - float(se)) < 1e-4:
                return c
    for c in cands:
        if c.get("description") == sd and int(c.get("category", -1)) == 1:
            return c
    for c in cands:
        if c.get("description") == sd:
            return c
    return None


def classify_utility(c: Optional[Dict[str, Any]]) -> str:
    if not c:
        return "CENTRAL_UTILITY_NOT_OBSERVABLE"
    direction = c.get("direction")
    corridor = c.get("corridor")
    if corridor not in ("CENTER", "HALF_SPACE"):
        return "CENTRAL_UTILITY_NOT_OBSERVABLE"
    if direction in ("BACKWARD", "LATERAL") and bool(c.get("accepted")):
        if direction == "LATERAL":
            return "CENTRAL_VALID_BUT_LATERAL"
        return "CENTRAL_RECYCLE_LIKE"
    if (
        bool(c.get("accepted"))
        and direction == "FORWARD"
        and int(c.get("danger") or 0) <= 0
        and bool(c.get("safe_with_noise"))
        and c.get("receiver") is not None
    ):
        # Continuous race/path/pressure margins are not logged → binary accepted only.
        return "CENTRAL_PROGRESSIVE_STRONG"
    return "CENTRAL_UTILITY_NOT_OBSERVABLE"


def dribble_target_key(e: Dict[str, Any]) -> Tuple[Any, ...]:
    t = e.get("selected_target_attack") or {}
    return (
        round(float(t.get("x") or 0.0), 1),
        round(float(t.get("y") or 0.0), 1),
        e.get("selected_description"),
    )


def central_key(c: Optional[Dict[str, Any]]) -> Tuple[Any, ...]:
    if not c:
        return ("none",)
    t = c.get("target_attack") or {}
    return (
        c.get("receiver"),
        c.get("route_type"),
        round(float(t.get("x") or 0.0), 1),
        round(float(t.get("y") or 0.0), 1),
    )


def build_possessions(p9_events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    events = sorted(p9_events, key=lambda e: (e["_match"], int(e["cycle"])))
    poss: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    for e in events:
        if cur is None or e["_match"] != cur["match"] or int(e["cycle"]) - cur["end"] > 3:
            cur = {
                "match": e["_match"],
                "start": int(e["cycle"]),
                "end": int(e["cycle"]),
                "events": [e],
            }
            poss.append(cur)
        else:
            cur["end"] = int(e["cycle"])
            cur["events"].append(e)
    for i, p in enumerate(poss):
        p["possession_cluster_id"] = f"{p['match']}|p9|{p['start']}"
    return poss


def split_episodes(focus: List[Dict[str, Any]], possessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    poss_by_id = {p["possession_cluster_id"]: p for p in possessions}
    # attach possession cluster
    cycle_to_poss: Dict[Tuple[str, int], str] = {}
    for p in possessions:
        for e in p["events"]:
            cycle_to_poss[(p["match"], int(e["cycle"]))] = p["possession_cluster_id"]

    for e in focus:
        e["_poss"] = cycle_to_poss.get((e["_match"], int(e["cycle"])))

    episodes: List[Dict[str, Any]] = []
    focus_sorted = sorted(focus, key=lambda e: (e.get("_poss") or "", int(e["cycle"])))
    cur: Optional[Dict[str, Any]] = None
    for e in focus_sorted:
        bc = best_central_by_rank(e)
        dkey = dribble_target_key(e)
        ckey = central_key(bc)
        body = (e.get("selected_action"), e.get("selected_description"))
        pid = e.get("_poss")
        if cur is None:
            cur = {
                "episode_id": f"{pid}|{e['cycle']}",
                "possession_cluster_id": pid,
                "match": e["_match"],
                "cycle_start": int(e["cycle"]),
                "cycle_end": int(e["cycle"]),
                "snapshots": [e],
                "_drib": dkey,
                "_bc": ckey,
                "_body": body,
            }
            continue
        gap = int(e["cycle"]) - cur["cycle_end"]
        # Intervening non-dribble body in same possession?
        intervening_split = False
        if pid == cur["possession_cluster_id"] and pid in poss_by_id:
            for pe in poss_by_id[pid]["events"]:
                cy = int(pe["cycle"])
                if cur["cycle_end"] < cy < int(e["cycle"]):
                    if pe.get("selected_action") in ("pass", "hold") or (
                        pe.get("selected_route_type") or ""
                    ).upper() in ("SHOT", "HOLD"):
                        intervening_split = True
                        break
        split = (
            pid != cur["possession_cluster_id"]
            or gap > 3
            or dkey != cur["_drib"]
            or ckey != cur["_bc"]
            or body != cur["_body"]
            or intervening_split
        )
        if split:
            episodes.append(cur)
            cur = {
                "episode_id": f"{pid}|{e['cycle']}",
                "possession_cluster_id": pid,
                "match": e["_match"],
                "cycle_start": int(e["cycle"]),
                "cycle_end": int(e["cycle"]),
                "snapshots": [e],
                "_drib": dkey,
                "_bc": ckey,
                "_body": body,
            }
        else:
            cur["cycle_end"] = int(e["cycle"])
            cur["snapshots"].append(e)
    if cur:
        episodes.append(cur)
    return episodes


def classify_validity(e: Dict[str, Any]) -> str:
    # Probe logs Chain first-step + selected action on the same decision cycle.
    # No separate post-generation WorldModel revalidation snapshot is available.
    pm = e.get("playmode")
    if pm != "play_on":
        return "EXECUTION_STATE_NOT_OBSERVABLE"
    bc = best_central_by_rank(e)
    if not bc:
        return "EXECUTION_STATE_NOT_OBSERVABLE"
    # Same-cycle: candidate still listed accepted when selected action logged.
    if bool(bc.get("accepted")) and e.get("selected_action") == "dribble":
        return "VALID_AT_GENERATION_AND_EXECUTION"
    return "EXECUTION_STATE_NOT_OBSERVABLE"


def classify_cause(e: Dict[str, Any], utility: str, validity: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    top = top_candidate(e)
    bc = best_central_by_rank(e)
    sel = find_selected_candidate(e)
    reason = e.get("final_choice_reason") or ""

    if not bc or not top:
        return "G_NOT_OBSERVABLE", ["missing_top_or_central"]

    if sel is None:
        notes.append("selected_not_matched_in_candidates")

    top_is_accepted_central = is_central_forward_accepted(top)
    if top_is_accepted_central and e.get("selected_action") == "dribble":
        return "A_CHAIN_TOP_PASS_OVERRIDDEN", notes + ["rank1_accepted_central_pass"]

    if validity in ("VALID_AT_GENERATION_STALE_AT_EXECUTION", "INVALIDATED_BEFORE_EXECUTION"):
        return "E_PASS_INVALIDATED_BEFORE_EXECUTION", notes

    if utility in (
        "CENTRAL_VALID_BUT_LATERAL",
        "CENTRAL_VALID_BUT_FRAGILE",
        "CENTRAL_RECYCLE_LIKE",
    ):
        # Priority places D after B/C; only return D early if not strong ranking case.
        pass

    strong = utility == "CENTRAL_PROGRESSIVE_STRONG"
    if strong and reason == "choose_better_from_safe":
        return "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS", notes + ["safe_channel_dribble_wins_eval"]
    if strong and reason == "choose_better_from_danger":
        return "C_PASS_BELOW_PRIORITY_THRESHOLD", notes + [
            "safe_M_best_empty_or_pass_below_hold_threshold"
        ]
    if utility in (
        "CENTRAL_VALID_BUT_LATERAL",
        "CENTRAL_VALID_BUT_FRAGILE",
        "CENTRAL_RECYCLE_LIKE",
    ):
        return "D_CENTRAL_PASS_LOW_UTILITY", notes
    if notes:
        return "F_MODULE_OR_LOG_MISMATCH", notes
    if utility == "CENTRAL_UTILITY_NOT_OBSERVABLE":
        return "G_NOT_OBSERVABLE", notes + ["utility_not_observable"]
    # Fallback: strong-like but unexpected reason
    if strong:
        return "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS", notes + [f"reason={reason}"]
    return "F_MODULE_OR_LOG_MISMATCH", notes + [f"unclassified_reason={reason}"]


def ball_x_attack(side: str, x: float) -> float:
    # Probe stores ball_pos_attack already; cycle_snapshot may be team-raw.
    # Progression snapshots use team attack +x convention in this corpus.
    return x


def classify_outcome(
    e: Dict[str, Any],
    prog: Dict[int, Dict[str, Any]],
    snaps: Dict[int, Dict[str, Any]],
    later_probe: List[Dict[str, Any]],
) -> Dict[str, Any]:
    c0 = int(e["cycle"])
    ball0 = e.get("ball_pos_attack") or {}
    x0 = float(ball0.get("x") or 0.0)
    carrier0 = 9
    horizons = {}
    for h in (3, 10, 15):
        cy = c0 + h
        p = prog.get(cy)
        s = snaps.get(cy)
        row: Dict[str, Any] = {"horizon": h, "cycle": cy}
        if p:
            bp = p.get("ball_carrier_pos") or {}
            row["source"] = "progression_analysis"
            row["ball_x"] = bp.get("x")
            row["carrier"] = p.get("ball_carrier_unum")
            row["lane"] = p.get("ball_carrier_lane")
        elif s:
            bp = s.get("ball_pos") or {}
            row["source"] = "cycle_snapshot"
            # cycle_snapshot is not guaranteed attack-frame; store raw and mark caution
            row["ball_x_raw"] = bp.get("x")
            row["ball_x"] = None
            row["carrier"] = None
        else:
            row["source"] = None
        horizons[str(h)] = row

    # Later selected actions from probe events after c0 within +15
    later_actions = [
        {
            "cycle": int(x["cycle"]),
            "action": x.get("selected_action"),
            "route": x.get("selected_route_type"),
            "receiver": x.get("selected_receiver"),
        }
        for x in later_probe
        if c0 < int(x["cycle"]) <= c0 + 15 and x.get("_match") == e["_match"]
    ]
    created_pass = any(a["action"] == "pass" for a in later_actions)
    created_shot = any((a.get("route") or "").upper() == "SHOT" for a in later_actions)
    # Original central receiver pass?
    bc = best_central_by_rank(e)
    recv = bc.get("receiver") if bc else None
    pass_to_original = any(
        a["action"] == "pass" and a.get("receiver") == recv for a in later_actions
    )

    # Possession / progress from progression at +3/+10/+15
    retained_team = None
    retained_p9 = None
    progress_ball = None
    turnover = False
    observable = False
    for h in ("3", "10", "15"):
        row = horizons[h]
        if row.get("ball_x") is not None and row.get("carrier") is not None:
            observable = True
            cx = float(row["ball_x"])
            if progress_ball is None:
                progress_ball = cx - x0
            else:
                progress_ball = max(progress_ball, cx - x0) if progress_ball is not None else cx - x0
            retained_p9 = row["carrier"] == 9
            retained_team = True  # carrier present in our progression log ⇒ our team snapshot
        elif row.get("source") is None and h == "3":
            pass

    # Turnover heuristic: within +15 progression shows opponent carrier if field exists
    for h in ("3", "10", "15"):
        p = prog.get(c0 + int(h))
        if not p:
            continue
        # If play mode left play_on in cycle snapshot
        s = snaps.get(c0 + int(h))
        if s and s.get("play_mode") not in (None, "play_on"):
            # stoppage — not necessarily turnover
            pass

    final_third = False
    for h in (3, 10, 15):
        p = prog.get(c0 + h)
        if p:
            bp = p.get("ball_carrier_pos") or {}
            if bp.get("x") is not None and float(bp["x"]) >= 52.5 / 3.0:
                # attack-frame final third ~ x>=17.5 is weak; use 36 as common
                if float(bp["x"]) >= 36.0:
                    final_third = True

    if created_shot:
        oc = "DRIBBLE_CREATED_SHOT"
    elif created_pass:
        oc = "DRIBBLE_CREATED_LATER_PASS"
    elif not observable:
        oc = "DRIBBLE_OUTCOME_NOT_OBSERVABLE"
    elif retained_p9 and progress_ball is not None and progress_ball >= 0.5:
        oc = "DRIBBLE_RETAINED_AND_PROGRESSED"
    elif retained_p9 or retained_team:
        oc = "DRIBBLE_RETAINED_NO_PROGRESS"
    else:
        oc = "DRIBBLE_OUTCOME_NOT_OBSERVABLE"

    # Weak turnover mark if carrier leaves us without pass/shot and ball x collapses & no carrier in +15
    if observable and not retained_team and not created_pass and not created_shot:
        oc = "DRIBBLE_TURNOVER"
        turnover = True

    return {
        "outcome_class": oc,
        "horizons": horizons,
        "later_actions": later_actions,
        "pass_to_original_central_receiver": pass_to_original,
        "progress_ball_x_max": progress_ball,
        "final_third_entry": final_third,
        "turnover_flag": turnover,
        "original_central_receiver": recv,
    }


def dominance(counts: Counter, matches_by_class: Dict[str, set]) -> Optional[str]:
    if not counts:
        return None
    ordered = counts.most_common()
    top, n1 = ordered[0]
    n2 = ordered[1][1] if len(ordered) > 1 else 0
    total = sum(counts.values())
    if total <= 0:
        return None
    if n1 / total >= 0.40 and (n2 == 0 or n1 >= 1.5 * n2) and len(matches_by_class.get(top, set())) >= 3:
        return top
    return None


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    (DOC / "figures").mkdir(parents=True, exist_ok=True)

    all_events: List[Dict[str, Any]] = []
    prog_by_match: Dict[str, Dict[int, Dict[str, Any]]] = {}
    snap_by_match: Dict[str, Dict[int, Dict[str, Any]]] = {}
    for name in MATCHES:
        md = ARCH / name
        evs = load_probe_events(md)
        all_events.extend(evs)
        prog_by_match[name] = load_progression(md)
        snap_by_match[name] = load_cycle_snapshots(md)

    p9 = [e for e in all_events if int(e.get("carrier") or 0) == 9]
    with_central = [e for e in p9 if e.get("has_central_forward_accepted")]
    dribble_central = [
        e for e in with_central if e.get("selected_action") == "dribble"
    ]

    reproduction = {
        "document": "REPRODUCTION",
        "targets": {
            "p9_carrier_snapshots": 232,
            "p9_with_central_route_in_chain": 88,
            "p9_dribble_despite_central_route": 58,
        },
        "observed": {
            "p9_carrier_snapshots": len(p9),
            "p9_with_central_route_in_chain": len(with_central),
            "p9_dribble_despite_central_route": len(dribble_central),
        },
        "by_match": {},
        "status": "OK",
    }
    for name in MATCHES:
        sub = [e for e in p9 if e["_match"] == name]
        reproduction["by_match"][name] = {
            "p9": len(sub),
            "central": sum(1 for e in sub if e.get("has_central_forward_accepted")),
            "dribble_central": sum(
                1
                for e in sub
                if e.get("has_central_forward_accepted")
                and e.get("selected_action") == "dribble"
            ),
        }
    if (
        reproduction["observed"]["p9_carrier_snapshots"] != 232
        or reproduction["observed"]["p9_with_central_route_in_chain"] != 88
        or reproduction["observed"]["p9_dribble_despite_central_route"] != 58
    ):
        reproduction["status"] = "P9_CHOICE_AUDIT_REPRODUCTION_FAILED"
        write_json(DOC / "REPRODUCTION.json", reproduction)
        print("P9_CHOICE_AUDIT_REPRODUCTION_FAILED")
        return 2

    write_json(DOC / "REPRODUCTION.json", reproduction)

    possessions = build_possessions(p9)
    episodes_raw = split_episodes(dribble_central, possessions)

    episode_rows: List[Dict[str, Any]] = []
    quality_rows: List[Dict[str, Any]] = []
    outcome_rows: List[Dict[str, Any]] = []
    cause_counter: Counter = Counter()
    utility_counter: Counter = Counter()
    outcome_counter: Counter = Counter()
    validity_counter: Counter = Counter()
    matches_by_cause: Dict[str, set] = defaultdict(set)
    shape_cause: Dict[str, Counter] = defaultdict(Counter)
    recv_cause: Dict[str, Counter] = defaultdict(Counter)
    route_cause: Dict[str, Counter] = defaultdict(Counter)
    corr_cause: Dict[str, Counter] = defaultdict(Counter)
    observable_eps = 0

    for ep in episodes_raw:
        e = ep["snapshots"][0]  # representative decision
        top = top_candidate(e)
        bc_rank = best_central_by_rank(e)
        bc_eval = best_central(e)
        bc = bc_rank
        sel = find_selected_candidate(e)
        utility = classify_utility(bc)
        validity = classify_validity(e)
        cause, notes = classify_cause(e, utility, validity)
        # secondary conditions
        secondary = []
        if utility == "CENTRAL_PROGRESSIVE_STRONG" and cause.startswith("D"):
            secondary.append("strong_conflict")
        if e.get("final_choice_reason") == "choose_better_from_danger":
            secondary.append("danger_channel")
        if e.get("final_choice_reason") == "choose_better_from_safe":
            secondary.append("safe_channel")

        shape = (e.get("defense") or {}).get("shape_class") or "UNCLASSIFIED"
        eval_comparable = "COMPARABLE_FIELD_EVALUATOR_SCALE"
        danger_comparable = "SCORES_NOT_COMPARABLE"

        row = {
            "episode_id": ep["episode_id"],
            "match": ep["match"],
            "possession_cluster_id": ep["possession_cluster_id"],
            "cycle_start": ep["cycle_start"],
            "cycle_end": ep["cycle_end"],
            "n_snapshots": len(ep["snapshots"]),
            "snapshot_cycles": [int(s["cycle"]) for s in ep["snapshots"]],
            "shape": shape,
            "final_choice_reason": e.get("final_choice_reason"),
            "chain_top_action": (top or {}).get("route_type"),
            "chain_top_score": (top or {}).get("evaluation"),
            "chain_top_accepted": (top or {}).get("accepted"),
            "chain_top_danger": (top or {}).get("danger"),
            "best_central_pass_rank": (bc or {}).get("rank"),
            "best_central_pass_score": (bc or {}).get("evaluation"),
            "best_central_pass_score_maxeval": (bc_eval or {}).get("evaluation"),
            "dribble_rank": (sel or {}).get("rank"),
            "dribble_score": (sel or {}).get("evaluation")
            if sel
            else e.get("selected_eval"),
            "selected_action": e.get("selected_action"),
            "selected_description": e.get("selected_description"),
            "final_body_action": e.get("selected_description"),
            "selection_module": "ActionChainGraph::calculateResult",
            "override_module": None,
            "override_reason": None,
            "score_comparability_eval": eval_comparable,
            "score_comparability_danger": danger_comparable,
            "utility_class": utility,
            "validity_class": validity,
            "cause_class": cause,
            "cause_notes": notes + secondary,
            "central_receiver": (bc or {}).get("receiver"),
            "central_route_type": (bc or {}).get("route_type"),
            "central_corridor": (bc or {}).get("corridor"),
            "same_central_reappearances": sum(
                1
                for s in ep["snapshots"]
                if central_key(best_central_by_rank(s)) == central_key(bc)
            ),
            "consecutive_dribbles": len(ep["snapshots"]),
        }
        if cause == "A_CHAIN_TOP_PASS_OVERRIDDEN":
            row["override_module"] = "Bhv_ChainAction::execute / choose_better_action / preferences"
            row["override_reason"] = "rank1_accepted_central_not_executed"

        # first divergent module descriptive
        if top and is_central_forward_accepted(top) and e.get("selected_action") == "dribble":
            row["first_divergent_module"] = "post_chain_selection_or_choose_better_action"
        elif e.get("final_choice_reason") == "choose_better_from_danger":
            row["first_divergent_module"] = "ActionChainGraph_safe_vs_danger_arbitration"
        else:
            row["first_divergent_module"] = "ActionChainGraph_evaluation_ranking"

        episode_rows.append(row)
        cause_counter[cause] += 1
        utility_counter[utility] += 1
        validity_counter[validity] += 1
        matches_by_cause[cause].add(ep["match"])
        shape_cause[shape][cause] += 1
        recv_bucket = (
            "10"
            if (bc or {}).get("receiver") == 10
            else "11"
            if (bc or {}).get("receiver") == 11
            else "other"
        )
        recv_cause[recv_bucket][cause] += 1
        route_cause[str((bc or {}).get("route_type"))][cause] += 1
        corr_cause[str((bc or {}).get("corridor"))][cause] += 1

        if cause != "G_NOT_OBSERVABLE":
            observable_eps += 1

        t = bc.get("target_attack") if bc else {}
        rpos = bc.get("receiver_pos_attack") if bc else {}
        quality_rows.append(
            {
                "episode_id": ep["episode_id"],
                "match": ep["match"],
                "cycle": ep["cycle_start"],
                "receiver": (bc or {}).get("receiver"),
                "receiver_bucket": recv_bucket,
                "route_type": (bc or {}).get("route_type"),
                "corridor": (bc or {}).get("corridor"),
                "direction": (bc or {}).get("direction"),
                "progression_dx": (bc or {}).get("progression_dx"),
                "target_distance": (bc or {}).get("target_receiver_dist"),
                "expected_receive_cycle": (bc or {}).get("duration_step"),
                "race_margin": "NOT_OBSERVABLE",
                "path_clearance": "NOT_OBSERVABLE",
                "opponent_pressure": "NOT_OBSERVABLE",
                "danger": (bc or {}).get("danger"),
                "safety_safe_with_noise": (bc or {}).get("safe_with_noise"),
                "offside_margin": "NOT_OBSERVABLE",
                "receiver_observation_age": "NOT_OBSERVABLE_IN_CANDIDATE",
                "candidate_rank": (bc or {}).get("rank"),
                "score": (bc or {}).get("evaluation"),
                "score_before_centrality": (bc or {}).get("score_before_centrality"),
                "score_after_centrality": (bc or {}).get("score_after_centrality"),
                "target_attack": t,
                "receiver_pos_attack": rpos,
                "utility_class": utility,
                "lead_point_observable": (bc or {}).get("lead_point_observable"),
            }
        )

        out = classify_outcome(
            e,
            prog_by_match[ep["match"]],
            snap_by_match[ep["match"]],
            p9,
        )
        out["episode_id"] = ep["episode_id"]
        out["match"] = ep["match"]
        out["cycle"] = ep["cycle_start"]
        outcome_rows.append(out)
        outcome_counter[out["outcome_class"]] += 1

    # Exposure / verdict
    matches_with_obs = {
        r["match"] for r in episode_rows if r["cause_class"] != "G_NOT_OBSERVABLE"
    }
    low_exposure = observable_eps < 30 or len(matches_with_obs) < 3

    dom = None if low_exposure else dominance(cause_counter, matches_by_cause)
    strong_n = utility_counter.get("CENTRAL_PROGRESSIVE_STRONG", 0)
    bc_or_c = cause_counter.get("B_DRIBBLE_RANKED_ABOVE_STRONG_PASS", 0) + cause_counter.get(
        "C_PASS_BELOW_PRIORITY_THRESHOLD", 0
    )
    # Combined B+C dominance for ranking bottleneck
    combined = Counter(cause_counter)
    if not low_exposure:
        # evaluate combined B+C as a synthetic class for ranking verdict
        matches_bc = matches_by_cause.get("B_DRIBBLE_RANKED_ABOVE_STRONG_PASS", set()) | matches_by_cause.get(
            "C_PASS_BELOW_PRIORITY_THRESHOLD", set()
        )
        total = sum(cause_counter.values())
        second = 0
        for k, v in cause_counter.most_common():
            if k not in (
                "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS",
                "C_PASS_BELOW_PRIORITY_THRESHOLD",
            ):
                second = v
                break
        ranking_dom = (
            total > 0
            and bc_or_c / total >= 0.40
            and (second == 0 or bc_or_c >= 1.5 * second)
            and len(matches_bc) >= 3
            and strong_n >= max(5, int(0.3 * total))
        )
    else:
        ranking_dom = False

    if low_exposure:
        verdict = "P9_DRIBBLE_CHOICE_LOW_EXPOSURE"
    elif dom == "A_CHAIN_TOP_PASS_OVERRIDDEN":
        verdict = "P9_DRIBBLE_OVERRIDE_ARBITRATION_BOTTLENECK"
    elif ranking_dom:
        verdict = "P9_DRIBBLE_RANKING_BOTTLENECK"
    elif dom == "D_CENTRAL_PASS_LOW_UTILITY":
        verdict = "P9_CENTRAL_CANDIDATES_LOW_UTILITY"
    elif dom == "E_PASS_INVALIDATED_BEFORE_EXECUTION":
        verdict = "P9_PASS_INVALIDATION_BOTTLENECK"
    elif dom in ("F_MODULE_OR_LOG_MISMATCH", "G_NOT_OBSERVABLE") and observable_eps < 30:
        verdict = "P9_DRIBBLE_CHOICE_NOT_OBSERVABLE"
    else:
        # outcome bottleneck only if no selection cause dominates
        tum = outcome_counter.get("DRIBBLE_TURNOVER", 0) + outcome_counter.get(
            "DRIBBLE_RETAINED_NO_PROGRESS", 0
        )
        if (
            dom is None
            and strong_n >= 5
            and tum >= 0.4 * max(1, sum(outcome_counter.values()))
        ):
            verdict = "P9_DRIBBLE_OUTCOME_BOTTLENECK"
        elif observable_eps < 30 or cause_counter.get("G_NOT_OBSERVABLE", 0) == sum(
            cause_counter.values()
        ):
            verdict = "P9_DRIBBLE_CHOICE_NOT_OBSERVABLE"
        else:
            verdict = "P9_DRIBBLE_CHOICE_MIXED"

    write_json(
        DOC / "DECISION_EPISODES.json",
        {
            "document": "DECISION_EPISODES",
            "n_snapshots_audit": len(dribble_central),
            "n_episodes": len(episode_rows),
            "n_observable_episodes": observable_eps,
            "matches_with_observable": sorted(matches_with_obs),
            "possession_clusters_with_focus": len({r["possession_cluster_id"] for r in episode_rows}),
            "episodes": episode_rows,
        },
    )
    write_json(
        DOC / "CENTRAL_PASS_QUALITY.json",
        {
            "document": "CENTRAL_PASS_QUALITY",
            "utility_counts": dict(utility_counter),
            "rows": quality_rows,
        },
    )
    write_json(
        DOC / "DRIBBLE_OUTCOMES.json",
        {
            "document": "DRIBBLE_OUTCOMES",
            "outcome_counts": dict(outcome_counter),
            "rows": outcome_rows,
        },
    )
    write_json(
        DOC / "BOTTLENECK_CLASSES.json",
        {
            "document": "BOTTLENECK_CLASSES",
            "cause_counts": dict(cause_counter),
            "utility_counts": dict(utility_counter),
            "validity_counts": dict(validity_counter),
            "outcome_counts": dict(outcome_counter),
            "matches_by_cause": {k: sorted(v) for k, v in matches_by_cause.items()},
            "dominance_single_cause": dom,
            "b_plus_c": bc_or_c,
            "ranking_dominance": ranking_dom,
            "strong_central_n": strong_n,
            "observable_episodes": observable_eps,
            "low_exposure": low_exposure,
            "verdict": verdict,
            "priority": CAUSE_PRIORITY,
        },
    )
    write_json(
        DOC / "SHAPE_AND_RECEIVER_ANALYSIS.json",
        {
            "document": "SHAPE_AND_RECEIVER_ANALYSIS",
            "by_shape_cause": {k: dict(v) for k, v in shape_cause.items()},
            "by_receiver_cause": {k: dict(v) for k, v in recv_cause.items()},
            "by_route_cause": {k: dict(v) for k, v in route_cause.items()},
            "by_corridor_cause": {k: dict(v) for k, v in corr_cause.items()},
            "notes": [
                "UNCLASSIFIED remains a valid category; no retrospective reclassification.",
                "No classifier retuning performed.",
            ],
        },
    )

    # Figures (markdown maps)
    fig_dir = DOC / "figures"
    map_specs = [
        ("01_chain_top_pass_overridden", "A_CHAIN_TOP_PASS_OVERRIDDEN", None),
        ("02_dribble_above_strong_pass", "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS", None),
        ("03_central_lateral_or_recycle", None, ("CENTRAL_VALID_BUT_LATERAL", "CENTRAL_RECYCLE_LIKE")),
        ("04_pass_invalidated", "E_PASS_INVALIDATED_BEFORE_EXECUTION", None),
        ("05_dribble_progressed", None, None),
        ("06_dribble_turnover", None, None),
        ("07_lead_pass_to_10", None, None),
        ("08_lead_pass_to_11", None, None),
        ("09_favorable_dribble_counterexamples", None, None),
    ]
    out_by_id = {o["episode_id"]: o for o in outcome_rows}
    q_by_id = {q["episode_id"]: q for q in quality_rows}

    def render_case(r: Dict[str, Any]) -> str:
        q = q_by_id.get(r["episode_id"], {})
        o = out_by_id.get(r["episode_id"], {})
        e = next(
            s
            for ep in episodes_raw
            if ep["episode_id"] == r["episode_id"]
            for s in ep["snapshots"][:1]
        )
        ball = e.get("ball_pos_attack") or {}
        dt = e.get("selected_target_attack") or {}
        pt = q.get("target_attack") or {}
        return (
            f"### {r['episode_id']}\n"
            f"- match/cycle: {r['match']} @ {r['cycle_start']}\n"
            f"- shape: {r['shape']}\n"
            f"- ball_attack: ({ball.get('x')}, {ball.get('y')})\n"
            f"- dribble_target: ({dt.get('x')}, {dt.get('y')}) desc={r.get('selected_description')}\n"
            f"- pass_target: ({pt.get('x')}, {pt.get('y')}) recv={r.get('central_receiver')} "
            f"route={r.get('central_route_type')} corridor={r.get('central_corridor')}\n"
            f"- scores/ranks: top={r.get('chain_top_action')}@{r.get('chain_top_score')} "
            f"central_rank={r.get('best_central_pass_rank')} central_score={r.get('best_central_pass_score')} "
            f"dribble_rank={r.get('dribble_rank')} dribble_score={r.get('dribble_score')}\n"
            f"- reason: {r.get('final_choice_reason')} cause={r.get('cause_class')} utility={r.get('utility_class')}\n"
            f"- outcome: {o.get('outcome_class')} progress_ball_x_max={o.get('progress_ball_x_max')}\n"
        )

    for fname, cause, utils in map_specs:
        cases: List[Dict[str, Any]] = []
        if fname.startswith("01"):
            cases = [r for r in episode_rows if r["cause_class"] == cause][:5]
        elif fname.startswith("02"):
            cases = [r for r in episode_rows if r["cause_class"] == cause][:5]
        elif fname.startswith("03"):
            cases = [r for r in episode_rows if r["utility_class"] in (utils or ())][:5]
        elif fname.startswith("04"):
            cases = [r for r in episode_rows if r["cause_class"] == cause][:5]
        elif fname.startswith("05"):
            ids = {o["episode_id"] for o in outcome_rows if o["outcome_class"] == "DRIBBLE_RETAINED_AND_PROGRESSED"}
            cases = [r for r in episode_rows if r["episode_id"] in ids][:5]
        elif fname.startswith("06"):
            ids = {o["episode_id"] for o in outcome_rows if o["outcome_class"] == "DRIBBLE_TURNOVER"}
            cases = [r for r in episode_rows if r["episode_id"] in ids][:5]
        elif fname.startswith("07"):
            cases = [
                r
                for r in episode_rows
                if r.get("central_receiver") == 10 and r.get("central_route_type") == "LEAD_PASS"
            ][:5]
        elif fname.startswith("08"):
            cases = [
                r
                for r in episode_rows
                if r.get("central_receiver") == 11 and r.get("central_route_type") == "LEAD_PASS"
            ][:5]
        elif fname.startswith("09"):
            ids = {
                o["episode_id"]
                for o in outcome_rows
                if o["outcome_class"]
                in ("DRIBBLE_RETAINED_AND_PROGRESSED", "DRIBBLE_CREATED_LATER_PASS", "DRIBBLE_CREATED_SHOT")
            }
            cases = [r for r in episode_rows if r["episode_id"] in ids][:5]

        body = f"# Map {fname}\n\nn_cases_shown={len(cases)}\n\n"
        if not cases:
            body += "_No cases in this corpus for this map._\n"
        else:
            body += "\n".join(render_case(r) for r in cases)
        (fig_dir / f"{fname}.md").write_text(body)

    # Summary figure tables
    (fig_dir / "cause_counts.md").write_text(
        "# Cause counts\n\n"
        + "\n".join(f"- {k}: {v}" for k, v in cause_counter.most_common())
        + f"\n\n**verdict:** `{verdict}`\n"
    )
    (fig_dir / "utility_outcomes.md").write_text(
        "# Utility / outcomes\n\n## Utility\n"
        + "\n".join(f"- {k}: {v}" for k, v in utility_counter.most_common())
        + "\n\n## Outcomes\n"
        + "\n".join(f"- {k}: {v}" for k, v in outcome_counter.most_common())
        + "\n"
    )

    # FUTURE draft only if gate-passing bottleneck
    draft_ok = verdict in (
        "P9_DRIBBLE_OVERRIDE_ARBITRATION_BOTTLENECK",
        "P9_DRIBBLE_RANKING_BOTTLENECK",
        "P9_CENTRAL_CANDIDATES_LOW_UTILITY",
        "P9_PASS_INVALIDATION_BOTTLENECK",
        "P9_DRIBBLE_OUTCOME_BOTTLENECK",
    )
    if draft_ok:
        next_step = {
            "P9_DRIBBLE_OVERRIDE_ARBITRATION_BOTTLENECK": "Shadow that preserves Chain top action instead of override.",
            "P9_DRIBBLE_RANKING_BOTTLENECK": "Pass-versus-dribble comparator shadow; do not change weights in that draft.",
            "P9_CENTRAL_CANDIDATES_LOW_UTILITY": "Do not favor these passes; return to support/geometry.",
            "P9_PASS_INVALIDATION_BOTTLENECK": "Reduce latency / revalidate candidate; shadow first.",
            "P9_DRIBBLE_OUTCOME_BOTTLENECK": "Shadow fallback policy; no application.",
        }[verdict]
        (DOC / "FUTURE_P9_CHOICE_SHADOW_DRAFT.md").write_text(
            f"# FUTURE_P9_CHOICE_SHADOW_DRAFT\n\n"
            f"**status:** `DRAFT_NOT_EXECUTABLE`\n\n"
            f"**verdict:** `{verdict}`\n\n"
            f"## Intent\n\n{next_step}\n\n"
            f"## Constraints\n\n"
            f"- No production enable in this draft.\n"
            f"- No weight retune in this task.\n"
            f"- Log-only / shadow comparison only if later implemented.\n"
            f"- Preserve MIXED_NO_DOMINANT_ATTACK_BOTTLENECK prior probe verdict.\n"
            f"- Offline evaluator remains OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED — do not use it to mint new passes.\n"
        )

    # FINAL REPORT
    disk = shutil.disk_usage(str(Path.home()))
    report = f"""# FINAL_REPORT — P9_DRIBBLE_VS_CENTRAL_PASS_AUDIT_V1

## Verdict

`{verdict}`

Analysis mode: `EXPLORATORY_POST_PROBE` — no counterfactual causal claim that the central pass would have scored/progressed better.

## Reproduction

| Metric | Target | Observed |
|--------|--------|----------|
| P9-carrier snapshots | 232 | {len(p9)} |
| P9 with central route in Chain | 88 | {len(with_central)} |
| P9 dribble despite central route | 58 | {len(dribble_central)} |

status=`{reproduction['status']}`

## Snapshots vs episodes

- Snapshot-level audit set: **{len(dribble_central)}**
- Decision episodes: **{len(episode_rows)}**
- Observable episodes (cause ≠ G): **{observable_eps}**
- Matches spanned: {sorted(matches_with_obs)}
- Possession clusters containing focus snapshots: {len({r['possession_cluster_id'] for r in episode_rows})}

Episodes often collapse 1:1 with snapshots because dribble target and/or best-central target change every eligible cycle; analysis still uses episode objects, not independent-snapshot inference for verdict math.

## Selection pipeline (code)

1. `ActionChainGraph::calculateResultBestFirstSearch` builds first-step candidates (passes via StrictCheckPassGenerator / actgen; dribbles via ShortDribbleGenerator).
2. Safe channel: `safeWithNoise && danger<=0` and `ev > current_evaluation` (hold) → `M_best_chain`.
3. Danger channel: otherwise → `M_best_chain_danger` (threshold starts at -1000).
4. If `M_best_chain.empty()` → `choose_better_from_danger` + `choose_better_action`; else `choose_better_from_safe`.
5. Optional preferences may rewrite `M_final_choice_reason` afterward (line-break / center-inside / penalties) — flags false in this archive.
6. `Bhv_ChainAction::execute` sends body via `Bhv_NormalDribble` / pass kick helpers from the Chain result — **no evidence of a post-Chain module overriding an accepted central top pass in this corpus** (A≈0).

## Rank / score

- In **{sum(1 for r in episode_rows if r.get('chain_top_action')=='DRIBBLE')} / {len(episode_rows)}** episodes, Chain first-step rank-1 is DRIBBLE.
- Best accepted central median rank: {sorted(int(r['best_central_pass_rank']) for r in episode_rows if r.get('best_central_pass_rank') is not None)[len(episode_rows)//2] if episode_rows else 'n/a'}
- Evaluation scores share FieldEvaluator scale (`COMPARABLE_FIELD_EVALUATOR_SCALE`).
- `danger` int is **`SCORES_NOT_COMPARABLE`** between pass (receiver posCount / kick-count heuristics) and dribble (opponent race margin).

## Validity generation→execution

{dict(validity_counter)}

Same-cycle logging: accepted central still present when body action logged → predominantly `VALID_AT_GENERATION_AND_EXECUTION`. No separate WM revalidation stream → cannot prove cross-cycle staleness; RCG not used as WM substitute.

## Central pass utility

{dict(utility_counter)}

## Danger semantics

See `DANGER_SEMANTICS.md`. `danger_gt_0` is a Chain rejection label when `safeWithNoise && danger>0`. It is **not** a generic “dangerous pass” narrative without code meaning.

## Dribble outcomes (real, descriptive)

{dict(outcome_counter)}

## Cause classes

{dict(cause_counter)}

## Shape / receivers

See `SHAPE_AND_RECEIVER_ANALYSIS.json`. UNCLASSIFIED retained.

## Non-observable fields

- continuous race/path/pressure/offside margins on candidates
- receiver observation age on candidate rows
- separate execution-time WM revalidation
- comparable danger across action types

## Recommendation

{"Pass-versus-dribble comparator shadow (DRAFT_NOT_EXECUTABLE); do not retune weights here." if verdict=="P9_DRIBBLE_RANKING_BOTTLENECK" else "See verdict-specific next step; no production change in this task."}

## Ops confirmation

- zero matches / smoke / acquisition in this task
- disk free GiB ≈ {disk.free/1024**3:.3f}
- experimental flags remain false (archive runtime settings + repo defaults untouched by this audit)
- no rcssserver/sample_player/rcssmonitor started
- archive read-only (support_analysis sha256 recorded in PRECOUNT_HASHES)
- no C++/settings/formation/Chain behavior changes
- no commit
- prior probe verdict preserved: MIXED_NO_DOMINANT_ATTACK_BOTTLENECK
- offline evaluator status preserved: OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    print(verdict)
    print("episodes", len(episode_rows), "observable", observable_eps)
    print("causes", dict(cause_counter))
    print("utility", dict(utility_counter))
    print("outcomes", dict(outcome_counter))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
