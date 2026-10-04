#!/usr/bin/env python3
"""Analyze why p9 wing 35-60 does not progress via safe passes to 10/11."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from typing import Any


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


def dist_bucket(dist: float) -> str:
    if dist > 60:
        return ">60"
    if dist > 45:
        return "45-60"
    if dist > 35:
        return "35-45"
    if dist > 30:
        return "30-35"
    if dist > 25:
        return "25-30"
    if dist > 17:
        return "17-25"
    return "<=17"


def is_p9_wing_3560(r: dict) -> bool:
    if int(r.get("unum", -1)) != 9:
        return False
    d = float(r.get("self_dist_to_goal", r.get("dist_to_goal", 999)) or 999)
    lane = r.get("self_lane", r.get("lane", ""))
    return lane == "wing" and 35.0 < d <= 60.0


def index_by_cycle(rows: list[dict], match_id: str) -> dict[int, dict]:
    out = {}
    for r in rows:
        if r.get("_match") != match_id:
            continue
        out[int(r["cycle"])] = r
    return out


def load_match_data(match_dir: str) -> dict[str, Any]:
    mid = os.path.basename(match_dir)
    wing = []
    kick = {}
    chain = {}
    progression = {}
    support = {}

    for f in glob.glob(os.path.join(match_dir, "**", "*.jsonl"), recursive=True):
        for r in load_jsonl(f):
            t = r.get("type")
            r["_match"] = mid
            c = int(r.get("cycle", -1))
            if t == "wing_progression_pass_support":
                wing.append(r)
            elif t == "kick_decision" and int(r.get("unum", -1)) == 9:
                kick[c] = r
            elif t == "chain_action_candidates" and int(r.get("unum", -1)) == 9:
                chain[c] = r
            elif t == "offensive_progression_snapshot" and int(r.get("ball_carrier_unum", -1)) == 9:
                progression[c] = r
            elif t == "offensive_support_snapshot" and int(r.get("ball_carrier_unum", -1)) == 9:
                support[c] = r

    return {
        "match_id": mid,
        "wing": wing,
        "kick": kick,
        "chain": chain,
        "progression": progression,
        "support": support,
    }


def build_fallback_rows(md: dict) -> list[dict]:
    """Synthesize wing-like rows from kick + chain + progression when dedicated log absent."""
    rows = []
    for cycle, kick in md["kick"].items():
        if not is_p9_wing_3560(kick):
            continue
        row = {
            "_match": md["match_id"],
            "cycle": cycle,
            "unum": 9,
            "dist_to_goal": float(kick.get("self_dist_to_goal", 999)),
            "lane": kick.get("self_lane", "wing"),
            "selected_action": kick.get("selected_action", ""),
            "selected_score": kick.get("chain_score", kick.get("selected_score")),
            "selected_target": kick.get("target_point"),
            "selected_receiver": kick.get("receiver_unum"),
            "teammates": [],
            "pass_candidates": [],
            "_source": "fallback",
        }
        ch = md["chain"].get(cycle, {})
        prog = md["progression"].get(cycle, {})
        sup = md["support"].get(cycle, {})

        self_dist = row["dist_to_goal"]
        sp = kick.get("self_pos") or {}
        sx = float(sp.get("x", 0))

        for tunum in (10, 11):
            tm = {"unum": tunum, "exists": False, "classification": "unknown"}
            for t in sup.get("teammates", []):
                if int(t.get("unum", -1)) == tunum:
                    tm["exists"] = True
                    tm["pos"] = t.get("pos")
                    tm["lane"] = t.get("lane")
                    tm["dist_to_goal"] = t.get("dist_to_goal")
                    tm["mark_dist"] = t.get("nearest_opponent_dist")
                    tm["is_ahead_of_9"] = bool(t.get("ahead_of_ball"))
                    tm["x_gain_from_9"] = float(t.get("x_diff_from_carrier", 0))
                    central = t.get("lane") in ("center", "half_space")
                    tm["is_in_better_zone"] = (
                        float(t.get("dist_to_goal", 999)) + 0.5 < self_dist
                        and central
                        and bool(t.get("ahead_of_ball"))
                    )
                    break
            if not tm["exists"] and prog:
                for p in prog.get("pass_options", []):
                    if int(p.get("receiver_unum", -1)) == tunum:
                        tm["exists"] = True
                        rp = p.get("receiver_pos", {})
                        tm["pos"] = rp
                        tm["lane"] = p.get("receiver_lane")
                        tm["dist_to_goal"] = game_dist_fallback(rp)
                        tm["mark_dist"] = p.get("nearest_opponent_dist")
                        tm["is_ahead_of_9"] = bool(p.get("receiver_ahead_of_carrier"))
                        central = p.get("receiver_lane") in ("center", "half_space")
                        tm["is_in_better_zone"] = (
                            float(tm.get("dist_to_goal", 999)) + 0.5 < self_dist
                            and central
                            and bool(p.get("receiver_ahead_of_carrier"))
                        )
                        break

            passes = []
            for c in ch.get("top_candidates", []):
                if c.get("action_type") != "pass":
                    continue
                if int(c.get("receiver_unum", -1)) != tunum:
                    continue
                passes.append(
                    {
                        "receiver_unum": tunum,
                        "target": c.get("target_point"),
                        "score": c.get("evaluation"),
                        "safe_with_noise": c.get("safe_with_noise"),
                        "safe_candidate": c.get("safe_candidate"),
                        "danger_eval": c.get("action_danger"),
                        "normalized_intercept_margin": c.get("opponent_min_dif_cycle"),
                        "receiver_mark_dist": c.get("receiver_nearest_opp_dist"),
                        "selected": False,
                    }
                )
            for p in prog.get("pass_options", []):
                if int(p.get("receiver_unum", -1)) != tunum:
                    continue
                if passes:
                    continue
                passes.append(
                    {
                        "receiver_unum": tunum,
                        "target": p.get("receiver_pos"),
                        "pass_type": "progression_option",
                        "score": None,
                        "safe_with_noise": None,
                        "pass_direction": p.get("pass_direction"),
                        "receiver_mark_dist": p.get("nearest_opponent_dist"),
                    }
                )

            if not tm.get("exists"):
                tm["classification"] = "receiver_not_available_positionally"
            elif not tm.get("is_in_better_zone"):
                tm["classification"] = "receiver_not_available_positionally"
            elif not passes:
                tm["classification"] = "receiver_available_but_no_pass_candidate"
            else:
                safe = [p for p in passes if p.get("safe_with_noise") and p.get("safe_candidate")]
                if not safe:
                    tm["classification"] = "pass_candidate_exists_but_unsafe"
                elif kick.get("selected_action") == "pass" and int(kick.get("receiver_unum", 0) or 0) == tunum:
                    tm["classification"] = "pass_candidate_exists_safe_and_selected"
                else:
                    tm["classification"] = "pass_candidate_exists_safe_but_low_score"
            row["teammates"].append(tm)
            row["pass_candidates"].extend(passes)

        if kick.get("selected_action") == "dribble" and kick.get("target_point"):
            tgt = kick["target_point"]
            row["dribble"] = {
                "target": tgt,
                "expected_dist_improvement": self_dist - float(kick.get("target_dist_to_goal", self_dist)),
                "expected_abs_y_improvement": float(sp.get("y", 0)) - float(tgt.get("y", 0)),
            }
        rows.append(row)
    return rows


def game_dist_fallback(pos: dict) -> float:
    if not pos:
        return 999.0
    gx = 52.5
    x = float(pos.get("x", 0))
    y = float(pos.get("y", 0))
    return ((gx - x) ** 2 + y**2) ** 0.5


def classify_dribble_followup(rows: list[dict], timelines: dict) -> dict[str, int]:
    out = Counter()
    drib_rows = [r for r in rows if r.get("selected_action") == "dribble" or r.get("dribble")]
    for r in drib_rows:
        cycle = int(r["cycle"])
        dist0 = float(r.get("dist_to_goal", 999))
        tl = timelines.get((r.get("_match", ""), 9), {})
        st1 = tl.get(cycle + 1)
        st3 = tl.get(cycle + 3)
        lost = True
        for dt in range(1, 11):
            if (cycle + dt) in tl:
                lost = False
                break
        if lost:
            out["dribble_lost_kickable"] += 1
            continue
        d1 = st1["dist"] if st1 else dist0
        d3 = st3["dist"] if st3 else d1
        lane3 = st3.get("lane", "wing") if st3 else "wing"
        b0 = dist_bucket(dist0)
        b3 = dist_bucket(d3)
        if b3 != b0 and dist_bucket_index(b3) < dist_bucket_index(b0):
            out["dribble_progressed"] += 1
        elif lane3 != "wing":
            out["dribble_toward_goal_but_still_wing"] += 1
        elif d3 >= dist0 - 0.2:
            out["dribble_lateral_no_gain"] += 1
        else:
            out["dribble_toward_goal_but_still_wing"] += 1
    return dict(out)


BUCKET_ORDER = [">60", "45-60", "35-45", "30-35", "25-30", "17-25", "<=17"]


def dist_bucket_index(b: str) -> int:
    try:
        return BUCKET_ORDER.index(b)
    except ValueError:
        return 99


def build_timelines(md_list: list[dict]) -> dict[tuple[str, int], dict[int, dict]]:
    tl: dict[tuple[str, int], dict[int, dict]] = defaultdict(dict)
    for md in md_list:
        for cycle, kick in md["kick"].items():
            if int(kick.get("unum", -1)) != 9:
                continue
            tl[(md["match_id"], 9)][cycle] = {
                "dist": float(kick.get("self_dist_to_goal", 999)),
                "lane": kick.get("self_lane", "unknown"),
                "kickable": True,
            }
    return tl


def analyze_root(root: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(root, "match_*")))
    md_list = [load_match_data(d) for d in match_dirs]
    rows = []
    for md in md_list:
        if md["wing"]:
            rows.extend(md["wing"])
        else:
            rows.extend(build_fallback_rows(md))

    timelines = build_timelines(md_list)

    p9_rows = [r for r in rows if float(r.get("dist_to_goal", 999)) > 35 and float(r.get("dist_to_goal", 999)) <= 60]
    better_zone = 0
    tm_class = Counter()
    pass_safe = 0
    pass_selected = 0
    pass_cand_any = 0
    no_cand_top = []

    for r in p9_rows:
        for tm in r.get("teammates", []):
            if tm.get("is_in_better_zone"):
                better_zone += 1
            tm_class[tm.get("classification", "unknown")] += 1
        for pc in r.get("pass_candidates", []):
            pass_cand_any += 1
            if pc.get("safe_with_noise") and pc.get("safe_candidate"):
                pass_safe += 1
            if pc.get("selected"):
                pass_selected += 1

    for r in p9_rows:
        for tm in r.get("teammates", []):
            if tm.get("is_in_better_zone") and tm.get("classification") == "receiver_available_but_no_pass_candidate":
                no_cand_top.append(
                    {
                        "match": r.get("_match"),
                        "cycle": r.get("cycle"),
                        "dist": r.get("dist_to_goal"),
                        "unum": tm.get("unum"),
                        "lane": tm.get("lane"),
                        "mark_dist": tm.get("mark_dist"),
                    }
                )

    safe_not_sel = []
    for r in p9_rows:
        for pc in r.get("pass_candidates", []):
            if pc.get("safe_with_noise") and pc.get("safe_candidate") and not pc.get("selected"):
                safe_not_sel.append(
                    {
                        "match": r.get("_match"),
                        "cycle": r.get("cycle"),
                        "receiver": pc.get("receiver_unum"),
                        "score": pc.get("score"),
                        "selected_action": r.get("selected_action"),
                        "unsafe_reason": pc.get("unsafe_reason"),
                    }
                )

    dribble_class = classify_dribble_followup(p9_rows, timelines)

    return {
        "root": root,
        "matches": len(match_dirs),
        "rows": len(p9_rows),
        "dedicated_log_rows": sum(len(md["wing"]) for md in md_list),
        "better_zone_910": better_zone,
        "tm_classifications": dict(tm_class),
        "pass_candidates_to_91011": pass_cand_any,
        "pass_safe": pass_safe,
        "pass_selected": pass_selected,
        "dribble_class": dribble_class,
        "top_no_candidate": no_cand_top[:20],
        "top_safe_not_selected": safe_not_sel[:20],
    }


def diagnose(rep: dict) -> list[str]:
    lines = []
    tc = rep["tm_classifications"]
    if tc.get("receiver_available_but_no_pass_candidate", 0) > tc.get("pass_candidate_exists_safe_and_selected", 0):
        lines.append("Falta geração de passe para 10/11 mesmo com zona melhor (ou candidatos fora do top-N).")
    if tc.get("pass_candidate_exists_but_unsafe", 0) >= tc.get("pass_candidate_exists_safe_but_low_score", 0):
        lines.append("Passe existe para 10/11 mas safety bloqueia na maioria dos casos.")
    elif tc.get("pass_candidate_exists_safe_but_low_score", 0) > 0:
        lines.append("Passe seguro existe mas perde no score vs ação escolhida.")
    if tc.get("receiver_not_available_positionally", 0) > rep.get("better_zone_910", 0):
        lines.append("10/11 frequentemente não estão em zona melhor (ahead + central + mais perto do gol).")
    dc = rep.get("dribble_class", {})
    if dc.get("dribble_lateral_no_gain", 0) + dc.get("dribble_toward_goal_but_still_wing", 0) > dc.get("dribble_progressed", 0):
        lines.append("Dribles do 9 na wing 45-60 mantêm geometria na asa sem progredir bucket.")
    if not lines:
        lines.append("Dados insuficientes; ampliar amostra ou rodar com wing_progression_pass_support log.")
    return lines


def print_report(rep: dict):
    print(f"\n## {rep['root']}")
    print(f"- matches: {rep['matches']}")
    print(f"- p9 wing 35-60 rows: {rep['rows']} (dedicated log: {rep['dedicated_log_rows']})")
    print(f"- better_zone teammate observations: {rep['better_zone_910']}")
    print(f"- teammate classifications: {rep['tm_classifications']}")
    print(f"- pass candidates to 10/11: {rep['pass_candidates_to_91011']}")
    print(f"- pass safe: {rep['pass_safe']}, pass selected: {rep['pass_selected']}")
    print(f"- dribble follow-up: {rep['dribble_class']}")
    print("- top no pass candidate despite better zone:")
    for x in rep["top_no_candidate"]:
        print(f"  {x}")
    print("- top safe pass not selected:")
    for x in rep["top_safe_not_selected"]:
        print(f"  {x}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# Wing Progression Pass Support Analysis")
    print("## A. Lotes analisados")
    reps = []
    for label, root in args.batch:
        print(f"- {label}: {root}")
        if os.path.isdir(root):
            rep = analyze_root(root)
            rep["label"] = label
            reps.append(rep)
            print_report(rep)

    print("\n## K. Diagnóstico")
    for rep in reps:
        print(f"\n### {rep['label']}")
        for line in diagnose(rep):
            print(f"- {line}")

    print("\n## L. Próximo experimento (sem mudar gameplay)")
    print("- Rodar 3×300s com log wing_progression_pass_support para ver todos os candidatos de passe 10/11.")
    print("- Correlacionar unsafe_reason com intercept_margin e receiver_mark_dist.")
    print("- Comparar com lote keepalive onde p9 chega a 17-25m.")


if __name__ == "__main__":
    main()
