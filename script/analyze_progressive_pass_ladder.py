#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import math
import os
from collections import Counter


def load_jsonl(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except Exception:
                continue


def match_dirs(root):
    if glob.glob(os.path.join(root, "player_*_decision.jsonl")):
        return [root]
    return sorted(d for d in glob.glob(os.path.join(root, "match_*")) if os.path.isdir(d))


def probable_reason(t):
    if t.get("base_field_delta", 0.0) < -0.5:
        return "lower_base_field_score"
    if t.get("danger_delta", 0) > 0:
        return "higher_danger_eval"
    if t.get("spend_delta", 0) > 0:
        return "higher_spend_time"
    if t.get("safety_delta", 0) < 0:
        return "lower_safety_margin"
    if t.get("mark_delta", 0.0) < -0.5:
        return "receiver_more_marked"
    if t.get("x_gain_delta", 0.0) < -0.5:
        return "less_x_progress"
    if t.get("gap", 0.0) < -8.0:
        return "not_in_top_scoring_region"
    return "unknown"


def vec_dist(a, b):
    if not isinstance(a, dict) or not isinstance(b, dict):
        return None
    if "x" not in a or "y" not in a or "x" not in b or "y" not in b:
        return None
    return math.hypot(float(a["x"]) - float(b["x"]), float(a["y"]) - float(b["y"]))


def tier_snapshot(row, tier):
    p = f"ladder_best_tier{tier}_"
    return {
        "receiver": int(row.get(p + "receiver") or 0),
        "pass_type": row.get(p + "pass_type"),
        "lane": row.get(p + "lane"),
        "score": float(row.get(p + "score") or -1.0e10),
        "base_field_score": float(row.get(p + "base_field_score") or -1.0e10),
        "danger_eval": int(row.get(p + "danger_eval") or 0),
        "spend_time": int(row.get(p + "spend_time") or -1),
        "safe_with_noise": bool(row.get(p + "safe_with_noise", False)),
        "normalized_margin": int(row.get(p + "normalized_intercept_margin") or 0),
        "x_gain": float(row.get(p + "x_gain") or -1.0e10),
        "goal_dist": float(row.get(p + "dist_to_goal") or -1.0),
        "mark_dist": float(row.get(p + "receiver_mark_dist") or -1.0),
        "gap": float(row.get(p + "score_gap") or -1.0e10),
        "target": row.get(p + "target"),
    }


def analyze(roots):
    out = {
        "roots": roots,
        "pass_decisions": 0,
        "selected_tier": Counter(),
        "tier_available_events": Counter(),
        "gap_by_tier": {2: Counter(), 3: Counter(), 4: Counter()},
        "loss_reason": Counter(),
        "receivers_progressive": Counter(),
        "carriers": Counter(),
        "near_miss_count": 0,
        "risk": Counter(),
        "safety_cmp": {"selected": [], "candidate": [], "delta": []},
        "xgain_cmp": {"selected": [], "candidate": [], "delta": []},
        "goal_cmp": {"selected": [], "candidate": [], "delta": []},
        "counterfactuals": Counter(),
        "near_rows": [],
        "top_tier_high": [],
        "top_small_margin": [],
    }
    for root in roots:
        for md in match_dirs(root):
            for p in sorted(glob.glob(os.path.join(md, "player_*_decision.jsonl"))):
                for row in load_jsonl(p):
                    if row.get("type") != "line_break_pass_preference" or row.get("selected_action_type") != "pass":
                        continue
                    out["pass_decisions"] += 1
                    st = int(row.get("selected_pass_tier", -1))
                    out["selected_tier"][st] += 1
                    carrier = int(row.get("unum") or 0)
                    out["carriers"][carrier] += 1

                    selected = {
                        "score": float(row.get("selected_score") or -1.0e10),
                        "base": float(row.get("selected_base_field_score") or -1.0e10),
                        "danger": int(row.get("selected_danger_eval") or 0),
                        "spend": int(row.get("selected_spend_time") or -1),
                        "margin": int(row.get("selected_normalized_intercept_margin") or 0),
                        "x_gain": float(row.get("selected_pass_target_x_gain") or -1.0e10),
                        "goal_dist": float(row.get("selected_target_dist_to_goal") or -1.0),
                        "mark": float(row.get("selected_receiver_mark_dist") or -1.0),
                        "target": row.get("selected_target"),
                    }
                    carrier_pos = row.get("carrier_pos")
                    selected_pass_distance = vec_dist(carrier_pos, selected["target"])
                    for t in (2, 3, 4):
                        cnt = int(row.get(f"ladder_tier{t}_candidate_count") or 0)
                        if cnt > 0:
                            out["tier_available_events"][f"tier{t}"] += 1
                            cand = tier_snapshot(row, t)
                            recv = cand["receiver"]
                            if recv:
                                out["receivers_progressive"][recv] += 1
                                if recv in (9, 10, 11):
                                    out["receivers_progressive"]["9_10_11"] += 1
                            gap = cand["gap"]
                            if gap < -1.0e9:
                                continue
                            if gap >= -3:
                                out["gap_by_tier"][t]["<=3"] += 1
                            elif gap >= -5:
                                out["gap_by_tier"][t]["<=5"] += 1
                            elif gap >= -8:
                                out["gap_by_tier"][t]["<=8"] += 1
                            else:
                                out["gap_by_tier"][t][">8"] += 1

                            comp = {
                                "gap": gap,
                                "base_field_delta": cand["base_field_score"] - selected["base"],
                                "danger_delta": cand["danger_eval"] - selected["danger"],
                                "spend_delta": cand["spend_time"] - selected["spend"],
                                "safety_delta": cand["normalized_margin"] - selected["margin"],
                                "x_gain_delta": cand["x_gain"] - selected["x_gain"],
                                "goal_dist_delta": cand["goal_dist"] - selected["goal_dist"],
                                "mark_delta": cand["mark_dist"] - selected["mark"],
                            }
                            out["loss_reason"][probable_reason(comp)] += 1

                            # Near-miss focus
                            if st in (0, 1) and -5.0 <= gap <= 5.0 and cand["safe_with_noise"] and cand["danger_eval"] <= 0:
                                out["near_miss_count"] += 1
                                cand_pass_distance = vec_dist(carrier_pos, cand["target"])
                                low = (
                                    cand["safe_with_noise"]
                                    and cand["normalized_margin"] >= 2
                                    and cand["danger_eval"] <= 0
                                    and (selected["mark"] < 0 or cand["mark_dist"] >= selected["mark"] - 1.0)
                                )
                                med = (
                                    cand["safe_with_noise"]
                                    and cand["normalized_margin"] >= 1
                                    and cand["danger_eval"] <= 0
                                )
                                if low:
                                    risk = "low_risk_progressive"
                                elif med:
                                    risk = "medium_risk_progressive"
                                else:
                                    risk = "high_risk_progressive"
                                out["risk"][risk] += 1
                                out["safety_cmp"]["selected"].append(selected["margin"])
                                out["safety_cmp"]["candidate"].append(cand["normalized_margin"])
                                out["safety_cmp"]["delta"].append(comp["safety_delta"])
                                out["xgain_cmp"]["selected"].append(selected["x_gain"])
                                out["xgain_cmp"]["candidate"].append(cand["x_gain"])
                                out["xgain_cmp"]["delta"].append(comp["x_gain_delta"])
                                out["goal_cmp"]["selected"].append(selected["goal_dist"])
                                out["goal_cmp"]["candidate"].append(cand["goal_dist"])
                                out["goal_cmp"]["delta"].append(comp["goal_dist_delta"])
                                # counterfactuals
                                out["counterfactuals"]["would_choose_progressive_if_safety_delta_allowed_1"] += int(
                                    comp["safety_delta"] >= -1 and gap >= -5.0
                                )
                                out["counterfactuals"]["would_choose_progressive_if_safety_delta_allowed_2"] += int(
                                    comp["safety_delta"] >= -2 and gap >= -5.0
                                )
                                out["counterfactuals"]["would_choose_progressive_if_score_bonus_tier2_plus_1"] += int(
                                    t == 2 and (gap + 1.0) >= 0.0
                                )
                                out["counterfactuals"]["would_choose_progressive_if_score_bonus_tier2_plus_2"] += int(
                                    t == 2 and (gap + 2.0) >= 0.0
                                )
                                out["counterfactuals"]["would_choose_progressive_if_score_bonus_tier3_plus_2"] += int(
                                    t == 3 and (gap + 2.0) >= 0.0
                                )
                                out["counterfactuals"]["would_choose_progressive_if_score_bonus_tier4_plus_2"] += int(
                                    t == 4 and (gap + 2.0) >= 0.0
                                )
                                out["near_rows"].append(
                                    {
                                        "match": os.path.basename(md),
                                        "cycle": row.get("cycle"),
                                        "carrier": carrier,
                                        "selected_receiver": row.get("selected_receiver"),
                                        "selected_pass_type": row.get("selected_pass_type"),
                                        "selected_lane": row.get("selected_lane"),
                                        "selected_tier": st,
                                        "selected_score": selected["score"],
                                        "selected_base_field_score": selected["base"],
                                        "selected_danger_eval": selected["danger"],
                                        "selected_safe_with_noise": row.get("selected_safe_with_noise"),
                                        "selected_normalized_intercept_margin": selected["margin"],
                                        "selected_receiver_mark_dist": selected["mark"],
                                        "selected_target_x_gain": selected["x_gain"],
                                        "selected_target_dist_to_goal": selected["goal_dist"],
                                        "selected_pass_distance": selected_pass_distance,
                                        "selected_spend_time": selected["spend"],
                                        "candidate_tier": t,
                                        "candidate_receiver": cand["receiver"],
                                        "candidate_pass_type": cand["pass_type"],
                                        "candidate_lane": cand["lane"],
                                        "candidate_score": cand["score"],
                                        "candidate_base_field_score": cand["base_field_score"],
                                        "candidate_danger_eval": cand["danger_eval"],
                                        "candidate_safe_with_noise": cand["safe_with_noise"],
                                        "candidate_normalized_intercept_margin": cand["normalized_margin"],
                                        "candidate_receiver_mark_dist": cand["mark_dist"],
                                        "candidate_target_x_gain": cand["x_gain"],
                                        "candidate_target_dist_to_goal": cand["goal_dist"],
                                        "candidate_pass_distance": cand_pass_distance,
                                        "candidate_spend_time": cand["spend_time"],
                                        "score_delta": gap,
                                        "base_field_score_delta": comp["base_field_delta"],
                                        "danger_delta": comp["danger_delta"],
                                        "safety_margin_delta": comp["safety_delta"],
                                        "receiver_mark_dist_delta": comp["mark_delta"],
                                        "target_x_gain_delta": comp["x_gain_delta"],
                                        "target_dist_to_goal_delta": comp["goal_dist_delta"],
                                        "pass_distance_delta": (
                                            None if cand_pass_distance is None or selected_pass_distance is None
                                            else cand_pass_distance - selected_pass_distance
                                        ),
                                        "spend_time_delta": comp["spend_delta"],
                                        "risk": risk,
                                    }
                                )

                            row_data = {
                                "match": os.path.basename(md),
                                "cycle": row.get("cycle"),
                                "carrier": carrier,
                                "selected_tier": st,
                                "selected_lane": row.get("selected_lane"),
                                "selected_pass_type": row.get("selected_pass_type"),
                                "selected_score": selected["score"],
                                "tier": t,
                                "candidate_lane": cand["lane"],
                                "candidate_type": cand["pass_type"],
                                "candidate_receiver": recv,
                                "gap": gap,
                                "reason": probable_reason(comp),
                            }
                            if st <= 1:
                                out["top_tier_high"].append(row_data)
                            if st <= 1 and -5.0 <= gap <= 0.0:
                                out["top_small_margin"].append(row_data)
    return out


def report(r):
    print("PROGRESSIVE PASS LADDER SCORE-LOSS REPORT\n")
    print("A. Lotes analisados")
    for root in r["roots"]:
        print(f"   - {root}")
    print("B. Quantidade de near-misses gap <= 5")
    print(f"   {r['near_miss_count']}")
    print("C. Distribuição de risco: low/medium/high")
    print(f"   {dict(r['risk'])}")
    print("D. Safety margin selected vs candidate")
    if r["safety_cmp"]["delta"]:
        print(
            f"   selected_avg={sum(r['safety_cmp']['selected'])/len(r['safety_cmp']['selected']):.2f} "
            f"cand_avg={sum(r['safety_cmp']['candidate'])/len(r['safety_cmp']['candidate']):.2f} "
            f"delta_avg={sum(r['safety_cmp']['delta'])/len(r['safety_cmp']['delta']):.2f}"
        )
    else:
        print("   sem amostra")
    print("E. Target gain selected vs candidate")
    if r["xgain_cmp"]["delta"]:
        print(
            f"   selected_avg={sum(r['xgain_cmp']['selected'])/len(r['xgain_cmp']['selected']):.2f} "
            f"cand_avg={sum(r['xgain_cmp']['candidate'])/len(r['xgain_cmp']['candidate']):.2f} "
            f"delta_avg={sum(r['xgain_cmp']['delta'])/len(r['xgain_cmp']['delta']):.2f}"
        )
    else:
        print("   sem amostra")
    print("F. Goal distance improvement selected vs candidate")
    if r["goal_cmp"]["delta"]:
        print(
            f"   selected_avg={sum(r['goal_cmp']['selected'])/len(r['goal_cmp']['selected']):.2f} "
            f"cand_avg={sum(r['goal_cmp']['candidate'])/len(r['goal_cmp']['candidate']):.2f} "
            f"delta_avg={sum(r['goal_cmp']['delta'])/len(r['goal_cmp']['delta']):.2f}"
        )
    else:
        print("   sem amostra")
    print("G. Receptores mais comuns, especialmente 9/10/11")
    print(f"   {dict(r['receivers_progressive'])}")
    print("H. Top 20 low-risk progressive upgrades")
    top_low = sorted([x for x in r["near_rows"] if x["risk"] == "low_risk_progressive"], key=lambda z: z["score_delta"], reverse=True)[:20]
    for i, t in enumerate(top_low, 1):
        print(f"   {i}. {t}")
    print("I. Top 20 medium-risk progressive upgrades")
    top_med = sorted([x for x in r["near_rows"] if x["risk"] == "medium_risk_progressive"], key=lambda z: z["score_delta"], reverse=True)[:20]
    for i, t in enumerate(top_med, 1):
        print(f"   {i}. {t}")
    print("J. Quantos casos um bônus pequeno +1/+2 resolveria")
    print(f"   {dict(r['counterfactuals'])}")
    print("K. Recomendação")
    if r["counterfactuals"].get("would_choose_progressive_if_score_bonus_tier2_plus_1", 0) > 0:
        print("   Há sinal para testar comportamento com bônus pequeno (+1/+2) em Tier2/Tier3.")
    elif r["risk"].get("high_risk_progressive", 0) > r["risk"].get("low_risk_progressive", 0):
        print("   Manter diagnóstico; risco real ainda parece dominante.")
    else:
        print("   Prosseguir com diagnóstico adicional antes de substituir diretamente.")
    print("")
    print("B-extra. Distribuição selected tier")
    print(f"   pass_decisions={r['pass_decisions']} tiers={dict(r['selected_tier'])}")
    print("C-extra. Disponibilidade de Tier2/Tier3/Tier4 por evento")
    print(f"   {dict(r['tier_available_events'])}")
    print("D-extra. Score gaps por tier")
    print(f"   tier2={dict(r['gap_by_tier'][2])} tier3={dict(r['gap_by_tier'][3])} tier4={dict(r['gap_by_tier'][4])}")
    print("E-extra. Componentes que mais fazem Tier2/Tier4 perder")
    print(f"   {dict(r['loss_reason'])}")
    print("G-extra. Top 20: selected Tier0/1 com Tier2/Tier4 seguro")
    top_g = sorted([x for x in r["top_tier_high"] if x["tier"] in (2, 4)], key=lambda z: z["gap"], reverse=True)[:20]
    for i, t in enumerate(top_g, 1):
        print(f"   {i}. {t}")
    print("H-extra. Top 20: Tier2/Tier4 perde por margem pequena")
    top_h = sorted(r["top_small_margin"], key=lambda z: z["gap"], reverse=True)[:20]
    for i, t in enumerate(top_h, 1):
        print(f"   {i}. {t}")
    print("I-extra. Diagnóstico")
    top_reason = r["loss_reason"].most_common(1)[0][0] if r["loss_reason"] else "unknown"
    print(f"   Driver predominante: {top_reason}.")
    print("J-extra. Próximo experimento recomendado")
    print("   Se avançar, testar bônus progressivo pequeno condicionado a risco low/medium.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("roots", nargs="+")
    args = parser.parse_args()
    report(analyze(args.roots))


if __name__ == "__main__":
    main()

