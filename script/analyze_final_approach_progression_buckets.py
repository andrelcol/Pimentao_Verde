#!/usr/bin/env python3
"""Carrier progression funnel by distance bucket (players 9/10/11 focus)."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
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


BUCKET_ORDER = [">60", "45-60", "35-45", "30-35", "25-30", "17-25", "<=17"]


def player_group(unum: int) -> str:
    if unum == 9:
        return "9"
    if unum == 10:
        return "10"
    if unum == 11:
        return "11"
    return "other"


def rank_behavior_path(path: str) -> int:
    p = (path or "").lower()
    if p in ("preprocess_entry", "role_dokick_entry", "unknown", ""):
        return 0
    return 1


def normalize_action(row: dict) -> str:
    act = str(row.get("selected_action", "") or "").lower()
    if act in ("pass", "dribble", "hold", "shoot"):
        return act
    bp = str(row.get("behavior_path", "") or "").lower()
    if "feint" in bp:
        return "feint"
    if "doshoot" in bp or "shoot" in bp:
        return "shoot"
    if "chainaction" in bp:
        return "unknown"
    if "basicoffensivekick" in bp:
        return "unknown"
    return "unknown"


def normalize_direction(row: dict) -> str:
    act = normalize_action(row)
    if act == "pass":
        d = str(row.get("pass_direction", "") or "")
        if d in ("forward", "backward", "lateral"):
            return d
    if act == "dribble":
        d = str(row.get("dribble_direction", "") or "")
        if d:
            return d
        if row.get("dribble_moves_toward_center"):
            return "toward_center"
        if row.get("dribble_moves_forward"):
            return "forward"
        return "unknown"
    bp = str(row.get("behavior_path", "") or "").lower()
    if "feint" in bp:
        return "feint"
    if "doshoot" in bp:
        return "shoot"
    return "unknown"


def bucket_index(name: str) -> int:
    try:
        return BUCKET_ORDER.index(name)
    except ValueError:
        return -1


@dataclass
class CycleState:
    cycle: int
    dist: float
    abs_y: float
    lane: str
    kickable: bool
    row: dict


@dataclass
class MatchData:
    match_id: str
    kick_rows: list[dict] = field(default_factory=list)
    pre_by_key: dict[tuple[int, int], dict] = field(default_factory=dict)
    kickable_cycles: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    support_by_cycle: dict[int, dict] = field(default_factory=dict)
    progression_by_cycle: dict[int, dict] = field(default_factory=dict)
    possessions: list[dict] = field(default_factory=list)


def load_match(match_dir: str) -> MatchData:
    mid = os.path.basename(match_dir)
    md = MatchData(match_id=mid)

    for f in glob.glob(os.path.join(match_dir, "player_*_decision.jsonl")):
        for r in load_jsonl(f):
            t = r.get("type")
            if t == "kick_decision":
                r["_match"] = mid
                md.kick_rows.append(r)
            elif t == "final_approach_pre_hook_snapshot":
                key = (int(r.get("cycle", -1)), int(r.get("unum", -1)))
                prev = md.pre_by_key.get(key)
                if prev is None or rank_behavior_path(str(r.get("behavior_path", ""))) > rank_behavior_path(
                    str(prev.get("behavior_path", ""))
                ):
                    md.pre_by_key[key] = r
                if r.get("kickable"):
                    md.kickable_cycles[int(r["unum"])].add(int(r["cycle"]))

    for f in glob.glob(os.path.join(match_dir, "progression_analysis.jsonl")):
        for r in load_jsonl(f):
            if r.get("type") == "offensive_progression_snapshot":
                md.progression_by_cycle[int(r.get("cycle", -1))] = r
            elif r.get("type") == "possession_sequence_summary":
                md.possessions.append(r)

    for f in glob.glob(os.path.join(match_dir, "support_analysis.jsonl")):
        for r in load_jsonl(f):
            if r.get("type") == "offensive_support_snapshot":
                md.support_by_cycle[int(r.get("cycle", -1))] = r

    return md


def build_timeline(md: MatchData, unum: int) -> dict[int, CycleState]:
    tl: dict[int, CycleState] = {}
    for r in md.kick_rows:
        if int(r.get("unum", -1)) != unum:
            continue
        c = int(r.get("cycle", -1))
        dist = float(r.get("self_dist_to_goal", 999.0) or 999.0)
        sp = r.get("self_pos") or {}
        tl[c] = CycleState(
            cycle=c,
            dist=dist,
            abs_y=float(r.get("self_pos", sp).get("y", 0) if isinstance(sp, dict) else 0),
            lane=str(r.get("self_lane", r.get("lane", "unknown"))),
            kickable=True,
            row=r,
        )
    for (c, u), r in md.pre_by_key.items():
        if u != unum or not r.get("kickable"):
            continue
        if c in tl:
            tl[c].row.setdefault("behavior_path", r.get("behavior_path"))
            continue
        dist = float(r.get("self_dist_to_goal", 999.0) or 999.0)
        tl[c] = CycleState(
            cycle=c,
            dist=dist,
            abs_y=float(r.get("abs_y", 0) or 0),
            lane=str(r.get("lane", "unknown")),
            kickable=True,
            row=r,
        )
    return tl


def followup_metrics(tl: dict[int, CycleState], cycle: int) -> dict[str, Any]:
    base = tl.get(cycle)
    if not base:
        return {}
    out: dict[str, Any] = {}
    dists = []
    abs_ys = []
    kick_flags = []
    for dt in (1, 2, 3):
        st = tl.get(cycle + dt)
        if st:
            dists.append(st.dist)
            abs_ys.append(abs(st.abs_y))
            kick_flags.append(st.kickable)
    out["kickable_1_3"] = any(kick_flags)
    out["delta_dist_1_3"] = (statistics.mean(dists) - base.dist) if dists else None
    out["delta_abs_y_1_3"] = (statistics.mean(abs_ys) - abs(base.abs_y)) if abs_ys else None

    kickable_set = set(tl.keys())
    for horizon in (10, 20, 40):
        lost = True
        for dt in range(1, horizon + 1):
            if (cycle + dt) in kickable_set:
                lost = False
                break
        out[f"lost_within_{horizon}"] = lost
    return out


def support_context(md: MatchData, cycle: int, carrier: int) -> dict[str, Any]:
    sup = md.support_by_cycle.get(cycle) or md.progression_by_cycle.get(cycle)
    if not sup:
        return {}
    out: dict[str, Any] = {
        "num_safe_forward_pass_options": sup.get("num_safe_forward_pass_options"),
        "num_backward_pass_options": sup.get("num_backward_pass_options"),
        "num_teammates_ahead_of_ball": sup.get("num_teammates_ahead_of_ball"),
    }
    better_91011 = []
    for tm in sup.get("teammates") or sup.get("pass_options") or []:
        u = int(tm.get("receiver_unum", tm.get("unum", -1)) or -1)
        if u not in (9, 10, 11) or u == carrier:
            continue
        d = tm.get("receiver_dist_to_goal", tm.get("dist_to_goal"))
        if d is None:
            continue
        if float(d) < float(sup.get("ball_carrier_dist_to_goal", sup.get("self_dist_to_goal", 999)) or 999):
            better_91011.append(u)
    out["better_teammate_9_10_11"] = sorted(set(better_91011))
    out["has_forward_support"] = bool(
        (sup.get("num_safe_forward_pass_options") or 0) > 0
        or (sup.get("forward_central_option_count") or 0) > 0
    )
    return out


def enrich_row(md: MatchData, r: dict, tl: dict[int, CycleState]) -> dict:
    cycle = int(r.get("cycle", -1))
    unum = int(r.get("unum", -1))
    dist = float(r.get("self_dist_to_goal", 999.0) or 999.0)
    lane = str(r.get("self_lane", r.get("lane", "unknown")))
    row = dict(r)
    row["_pg"] = player_group(unum)
    row["_bucket"] = dist_bucket(dist)
    row["_lane"] = lane
    row["_action"] = normalize_action(row)
    row["_direction"] = normalize_direction(row)
    fu = followup_metrics(tl, cycle)
    row.update(fu)
    if unum in (9, 10, 11):
        row["_support"] = support_context(md, cycle, unum)
    tgt_dist = r.get("target_dist_to_goal")
    self_dist = dist
    if tgt_dist is not None:
        row["_dist_improved"] = float(tgt_dist) < self_dist - 0.05
    else:
        row["_dist_improved"] = None
    tlane = str(r.get("target_lane", ""))
    row["_lane_changed"] = bool(tlane and tlane != lane)
    row["_centralize_attempt"] = (
        row["_action"] == "dribble"
        and bool(r.get("dribble_moves_toward_center"))
    )
    row["_centralize_no_lane_gain"] = (
        row["_centralize_attempt"] and not row["_lane_changed"] and not row.get("_dist_improved")
    )
    return row


def build_carries(rows: list[dict]) -> list[dict]:
    if not rows:
        return []
    rows = sorted(rows, key=lambda r: (r.get("_match", ""), int(r["cycle"])))
    carries = []
    cur: list[dict] = []
    for r in rows:
        if not cur:
            cur = [r]
            continue
        gap = int(r["cycle"]) - int(cur[-1]["cycle"])
        same = r.get("_match") == cur[-1].get("_match") and r.get("unum") == cur[-1].get("unum")
        if same and gap <= 4:
            cur.append(r)
        else:
            carries.append(cur)
            cur = [r]
    if cur:
        carries.append(cur)
    out = []
    for seq in carries:
        dists = [float(x.get("self_dist_to_goal", 999)) for x in seq]
        buckets = [dist_bucket(d) for d in dists]
        init_b = buckets[0]
        max_idx = max(bucket_index(b) for b in buckets)  # higher index = closer
        min_dist = min(dists)
        out.append(
            {
                "match": seq[0].get("_match"),
                "unum": int(seq[0]["unum"]),
                "start_cycle": int(seq[0]["cycle"]),
                "end_cycle": int(seq[-1]["cycle"]),
                "len": len(seq),
                "initial_bucket": init_b,
                "max_bucket": BUCKET_ORDER[max_idx],
                "min_dist": min_dist,
                "final_bucket": buckets[-1],
                "passed_45_60_to_35_45": bucket_index(init_b) >= bucket_index("45-60")
                and max_idx >= bucket_index("35-45"),
                "passed_35_45_to_30_35": bucket_index(init_b) >= bucket_index("35-45")
                and max_idx >= bucket_index("30-35"),
                "passed_30_35_to_17_30": bucket_index(init_b) >= bucket_index("30-35")
                and max_idx >= bucket_index("17-25"),
                "stuck_at": init_b if max_idx == bucket_index(init_b) else None,
            }
        )
    return out


def agg_bucket_stats(rows: list[dict]) -> dict:
    if not rows:
        return {}
    n = len(rows)
    actions = Counter(r["_action"] for r in rows)
    directions = Counter(r["_direction"] for r in rows)
    lost10 = sum(1 for r in rows if r.get("lost_within_10"))
    lost20 = sum(1 for r in rows if r.get("lost_within_20"))
    lost40 = sum(1 for r in rows if r.get("lost_within_40"))
    k13 = sum(1 for r in rows if r.get("kickable_1_3"))
    dds = [r["delta_dist_1_3"] for r in rows if r.get("delta_dist_1_3") is not None]
    dys = [r["delta_abs_y_1_3"] for r in rows if r.get("delta_abs_y_1_3") is not None]
    return {
        "kickable_cycles": n,
        "actions": dict(actions),
        "directions": dict(directions),
        "lost_within_10": lost10,
        "lost_within_20": lost20,
        "lost_within_40": lost40,
        "kickable_1_3": k13,
        "mean_delta_dist_1_3": statistics.mean(dds) if dds else None,
        "mean_delta_abs_y_1_3": statistics.mean(dys) if dys else None,
    }


def print_section(title: str):
    print(f"\n## {title}")


def analyze_root(root: str) -> dict[str, Any]:
    match_dirs = sorted(glob.glob(os.path.join(root, "match_*")))
    all_kick: list[dict] = []
    timelines: dict[tuple[str, int], dict[int, CycleState]] = {}

    for md_path in match_dirs:
        md = load_match(md_path)
        for unum in range(1, 12):
            tl = build_timeline(md, unum)
            timelines[(md.match_id, unum)] = tl
        for r in md.kick_rows:
            unum = int(r.get("unum", -1))
            tl = timelines[(md.match_id, unum)]
            all_kick.append(enrich_row(md, r, tl))

    # also enrich pre-only kickable cycles for 9/10/11 wing offensive zones
    for md_path in match_dirs:
        md = load_match(md_path)
        for (c, u), pre in md.pre_by_key.items():
            if u not in (9, 10, 11) or not pre.get("kickable"):
                continue
            if any(int(r["cycle"]) == c and int(r["unum"]) == u for r in all_kick):
                continue
            pre = dict(pre)
            pre["_match"] = md.match_id
            pre["selected_action"] = ""
            pre["behavior_path"] = pre.get("behavior_path", "unknown")
            tl = timelines[(md.match_id, u)]
            all_kick.append(enrich_row(md, pre, tl))

    carries = build_carries(all_kick)

    # aggregates
    funnel = Counter()
    by_pl_bucket_lane = defaultdict(list)
    for r in all_kick:
        if not r.get("kickable", True):
            continue
        key = (r["_pg"], r["_bucket"], r["_lane"])
        by_pl_bucket_lane[key].append(r)
        funnel[(r["_pg"], r["_bucket"])] += 1

    transitions = Counter()
    death_bucket = Counter()
    for c in carries:
        if c["unum"] not in (9, 10, 11):
            continue
        pg = player_group(c["unum"])
        if c["passed_45_60_to_35_45"]:
            transitions[(pg, "45-60->35-45")] += 1
        if c["passed_35_45_to_30_35"]:
            transitions[(pg, "35-45->30-35")] += 1
        if c["passed_30_35_to_17_30"]:
            transitions[(pg, "30-35->17-30")] += 1
        if c["max_bucket"] == c["initial_bucket"]:
            death_bucket[(pg, c["initial_bucket"])] += 1

    # player 9 wing 45-60 deep dive
    p9_wing_4560 = [
        r
        for r in all_kick
        if int(r.get("unum", -1)) == 9
        and r.get("_lane") == "wing"
        and 45 < float(r.get("self_dist_to_goal", 999)) <= 60
    ]
    p9_actions = Counter(r["_action"] for r in p9_wing_4560)
    p9_drib_improve = sum(1 for r in p9_wing_4560 if r["_action"] == "dribble" and r.get("_dist_improved"))
    p9_pass_back = sum(
        1 for r in p9_wing_4560 if r["_action"] == "pass" and r["_direction"] in ("backward", "lateral")
    )
    p9_better_tm = sum(1 for r in p9_wing_4560 if (r.get("_support") or {}).get("better_teammate_9_10_11"))
    p9_fwd_support = sum(1 for r in p9_wing_4560 if (r.get("_support") or {}).get("has_forward_support"))

    def top_filter(pred, n=20):
        cand = [r for r in all_kick if pred(r)]
        cand.sort(key=lambda r: float(r.get("self_dist_to_goal", 999)))
        out = []
        for r in cand[:n]:
            out.append(
                {
                    "match": r.get("_match"),
                    "cycle": r.get("cycle"),
                    "unum": r.get("unum"),
                    "dist": round(float(r.get("self_dist_to_goal", 999)), 2),
                    "lane": r.get("_lane"),
                    "action": r.get("_action"),
                    "direction": r.get("_direction"),
                    "delta_dist_1_3": r.get("delta_dist_1_3"),
                    "lost_10": r.get("lost_within_10"),
                    "support": r.get("_support"),
                }
            )
        return out

    tops = {
        "p9_wing_45_60_no_progress": top_filter(
            lambda r: int(r.get("unum", -1)) == 9
            and r.get("_lane") == "wing"
            and 45 < float(r.get("self_dist_to_goal", 999)) <= 60
            and (r.get("delta_dist_1_3") is None or float(r.get("delta_dist_1_3", 0)) >= -0.2)
        ),
        "p9_wing_35_45": top_filter(
            lambda r: int(r.get("unum", -1)) == 9
            and r.get("_lane") == "wing"
            and 35 < float(r.get("self_dist_to_goal", 999)) <= 45
        ),
        "left_wing_no_dist_gain": top_filter(
            lambda r: r.get("_lane") != "wing"
            and r.get("_lane") in ("half_space", "center")
            and float(r.get("self_dist_to_goal", 999)) <= 45
            and not r.get("_dist_improved")
            and r.get("_action") in ("dribble", "pass")
        ),
        "backward_lateral_offensive": top_filter(
            lambda r: float(r.get("self_dist_to_goal", 999)) <= 40
            and r["_direction"] in ("backward", "lateral")
            and r["_action"] == "pass"
        ),
        "centralize_no_lane": top_filter(lambda r: r.get("_centralize_no_lane_gain")),
    }

    return {
        "root": root,
        "matches": len(match_dirs),
        "kick_rows": len(all_kick),
        "funnel": dict(funnel),
        "by_pl_bucket_lane": {
            f"{pg}|{b}|{lane}": agg_bucket_stats(rows)
            for (pg, b, lane), rows in sorted(by_pl_bucket_lane.items())
        },
        "transitions": dict(transitions),
        "death_bucket": dict(death_bucket),
        "p9_wing_4560": {
            "cycles": len(p9_wing_4560),
            "actions": dict(p9_actions),
            "dribble_improved_dist": p9_drib_improve,
            "pass_backward_lateral": p9_pass_back,
            "had_better_91011": p9_better_tm,
            "had_forward_support": p9_fwd_support,
        },
        "tops": tops,
        "carries_911": [c for c in carries if c["unum"] in (9, 10, 11)],
    }


def print_root_report(rep: dict):
    print_section(rep["root"])
    print(f"- matches: {rep['matches']}")
    print(f"- kickable decision rows: {rep['kick_rows']}")
    print("- funnel (player_group, bucket) kickable cycles:")
    for k in sorted(rep["funnel"].keys(), key=lambda x: (x[0], BUCKET_ORDER.index(x[1]) if x[1] in BUCKET_ORDER else 99)):
        print(f"  {k}: {rep['funnel'][k]}")
    print("- transitions (9/10/11):")
    for k, v in sorted(rep["transitions"].items()):
        print(f"  {k}: {v}")
    print("- progression died without bucket upgrade:")
    for k, v in sorted(rep["death_bucket"].items(), key=lambda x: -x[1]):
        if v:
            print(f"  {k}: {v}")
    print("- player 9 wing 45-60:")
    print(f"  {rep['p9_wing_4560']}")
    for name, items in rep["tops"].items():
        print(f"- top {name} ({len(items)}):")
        for it in items[:20]:
            print(f"  {it}")


def diagnose(rep: dict) -> list[str]:
    lines = []
    f = rep["funnel"]
    p9_4560 = sum(v for (pg, b), v in f.items() if pg == "9" and b == "45-60")
    p9_1730 = sum(
        v
        for (pg, b), v in f.items()
        if pg == "9" and b in ("17-25", "25-30", "30-35")
    )
    trans = rep["transitions"]
    t_45_35 = sum(v for k, v in trans.items() if "45-60->35-45" in k)
    if p9_4560 > 0 and p9_1730 == 0:
        lines.append("Player 9 raramente progride de 45-60 para <=30m em posse kickable neste lote.")
    if t_45_35 == 0 and p9_4560 > 5:
        lines.append("Quase nenhuma posse 9/10/11 cruza 45-60 -> 35-45: gargalo upstream de aproximação.")
    p9 = rep["p9_wing_4560"]
    acts = p9.get("actions", {})
    if acts.get("dribble", 0) > acts.get("pass", 0):
        lines.append("Em p9 wing 45-60 predomina dribble; verificar se drible aproxima (delta dist 1-3).")
    elif acts.get("pass", 0) >= acts.get("dribble", 0):
        lines.append("Em p9 wing 45-60 passes são frequentes; checar reciclagem/backward.")
    if p9.get("had_better_91011", 0) == 0 and p9.get("cycles", 0) > 0:
        lines.append("Pouca evidência de passe para 10/11 em zona melhor quando p9 carrega na wing 45-60.")
    if p9.get("had_forward_support", 0) == 0 and p9.get("cycles", 0) > 3:
        lines.append("Suporte ofensivo à frente raro nas snapshots quando p9 está em 45-60 wing.")
    if not lines:
        lines.append("Dados insuficientes para conclusão forte; ampliar amostra dry-run.")
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", nargs=2, metavar=("LABEL", "ROOT"), required=True)
    args = ap.parse_args()

    print("# FinalApproach Carrier Progression Buckets")
    print("## A. Lotes analisados")
    all_reps = []
    for label, root in args.batch:
        print(f"- {label}: {root}")
        if not os.path.isdir(root):
            print(f"  (missing)")
            continue
        rep = analyze_root(root)
        rep["label"] = label
        all_reps.append(rep)
        print_root_report(rep)

    print("\n## G. Diagnóstico")
    for rep in all_reps:
        print(f"\n### {rep['label']}")
        for line in diagnose(rep):
            print(f"- {line}")

    print("\n## H. Próximo experimento recomendado (sem mudar gameplay)")
    print(
        "- Manter dry-run + log `kick_decision`/`pre_hook` e correlacionar com `offensive_progression_snapshot` "
        "por posse longa de p9 (ex. match_2 cycle 655-670)."
    )
    print(
        "- Adicionar contagem automática de `end_reason=left_attacking_zone` vs perda de bola nas possessões 9/10/11."
    )
    print(
        "- Só após confirmar se o bloqueio é progressão geométrica ou reciclagem de passe, testar hipótese de hook "
        "mais alto (ainda em dry-run)."
    )


if __name__ == "__main__":
    main()
