#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter


def load_jsonl(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def match_dirs(root):
    if glob.glob(os.path.join(root, "player_*_decision.jsonl")):
        return [root]
    return sorted(d for d in glob.glob(os.path.join(root, "match_*")) if os.path.isdir(d))


def analyze(root):
    out = {
        "root": root,
        "matches": [],
        "events_with_candidate": 0,
        "selected_action_type": Counter(),
        "selected_dir_lane": Counter(),
        "selected_breaks_first_line": 0,
        "selected_forward_non_linebreak": 0,
        "selected_dribble_hold": 0,
        "score_gap_hist": Counter(),
        "counterfactual": Counter(),
        "receiver_bucket": Counter(),
        "carrier_bucket": Counter(),
        "plausible_top": [],
    }
    for md in match_dirs(root):
        out["matches"].append(md)
        for p in sorted(glob.glob(os.path.join(md, "player_*_decision.jsonl"))):
            for row in load_jsonl(p):
                if row.get("type") != "line_break_pass_preference":
                    continue
                if int(row.get("events_with_generator_trusted_candidate_margin5") or 0) <= 0:
                    continue
                out["events_with_candidate"] += 1

                act = row.get("selected_action_type") or row.get("selected_action") or "unknown"
                out["selected_action_type"][act] += 1
                d = row.get("selected_direction", "unknown")
                l = row.get("selected_lane", "unknown")
                out["selected_dir_lane"][f"{d}/{l}"] += 1
                if row.get("selected_is_already_line_break", False):
                    out["selected_breaks_first_line"] += 1
                if row.get("selected_is_progressive", False) and not row.get("selected_is_already_line_break", False):
                    out["selected_forward_non_linebreak"] += 1
                if act in ("dribble", "hold"):
                    out["selected_dribble_hold"] += 1

                out["counterfactual"]["replace_dribble"] += int(row.get("would_apply_if_replace_dribble_count") or 0)
                out["counterfactual"]["replace_hold"] += int(row.get("would_apply_if_replace_hold_count") or 0)
                out["counterfactual"]["replace_forward_non_linebreak_pass"] += int(row.get("would_apply_if_replace_forward_non_linebreak_pass_count") or 0)
                out["counterfactual"]["replace_any_non_shoot"] += int(row.get("would_apply_if_replace_any_non_shoot_action_count") or 0)
                out["counterfactual"]["selected_not_break_first_line"] += int(row.get("would_apply_if_selected_does_not_break_first_line_count") or 0)
                out["counterfactual"]["gap_le_5"] += int(row.get("would_apply_if_linebreak_score_gap_le_5_count") or 0)
                out["counterfactual"]["gap_le_8"] += int(row.get("would_apply_if_linebreak_score_gap_le_8_count") or 0)
                out["counterfactual"]["gap_le_10"] += int(row.get("would_apply_if_linebreak_score_gap_le_10_count") or 0)

                best = row.get("best_safe_first_line_candidate") or {}
                if best:
                    recv = best.get("receiver_unum", 0) or 0
                    if recv in (9, 10, 11):
                        out["receiver_bucket"][str(recv)] += 1
                    else:
                        out["receiver_bucket"]["others"] += 1
                    carrier = row.get("unum", 0) or 0
                    if carrier in (9, 10, 11):
                        out["carrier_bucket"][str(carrier)] += 1
                    else:
                        out["carrier_bucket"]["meias_ou_outros"] += 1
                    gap = float(best.get("score_gap") or -1.0e10)
                    bucket = (
                        "le_0" if gap <= 0 else
                        "0_5" if gap <= 5 else
                        "5_8" if gap <= 8 else
                        "8_10" if gap <= 10 else
                        "gt_10"
                    )
                    out["score_gap_hist"][bucket] += 1

                    plausible = (
                        not row.get("selected_is_already_line_break", False)
                        and (act != "shoot")
                        and gap >= -5.0
                    )
                    if plausible:
                        out["plausible_top"].append({
                            "match": os.path.basename(md),
                            "cycle": row.get("cycle"),
                            "carrier": row.get("unum"),
                            "selected_action": act,
                            "selected_dir": d,
                            "selected_lane": l,
                            "selected_score": row.get("selected_score"),
                            "linebreak_receiver": recv,
                            "linebreak_pass_type": best.get("pass_type"),
                            "linebreak_gain": best.get("target_x_gain"),
                            "linebreak_score": best.get("score"),
                            "linebreak_gap": gap,
                            "linebreak_margin": best.get("normalized_intercept_margin"),
                        })
    return out


def report(r):
    print("LINEBREAK GATE DIAGNOSTIC (GENERATOR-TRUSTED)\n")
    print("A. Match/lotes analisados")
    print(f"   root={r['root']}")
    for md in r["matches"]:
        print(f"   - {md}")
    print("B. Quantos eventos têm candidato seguro de ruptura first_line")
    print(f"   events={r['events_with_candidate']}")
    print("C. O que foi selecionado no lugar deles")
    print(f"   {dict(r['selected_action_type'])}")
    print("D. Breakdown de selected_action_type")
    print(f"   {dict(r['selected_action_type'])}")
    print("E. Breakdown de selected_direction/lane")
    print(f"   {dict(r['selected_dir_lane'])}")
    print("F. Quantos selected já quebravam first_line")
    print(f"   {r['selected_breaks_first_line']}")
    print("G. Quantos selected eram forward mas não ruptura")
    print(f"   {r['selected_forward_non_linebreak']}")
    print("H. Quantos selected eram dribble/hold")
    print(f"   {r['selected_dribble_hold']}")
    print("I. Score gap selected vs melhor line-break")
    print(f"   {dict(r['score_gap_hist'])}")
    print("J. Contrafactual de gates alternativos")
    print(f"   {dict(r['counterfactual'])}")
    print("K. Top 20 eventos plausíveis de troca")
    top = sorted(r["plausible_top"], key=lambda x: x["linebreak_gap"], reverse=True)[:20]
    for i, t in enumerate(top, 1):
        print(
            f"   {i}. {t['match']} c={t['cycle']} carrier={t['carrier']} sel={t['selected_action']} "
            f"{t['selected_dir']}/{t['selected_lane']} sel_score={t['selected_score']} "
            f"lb_recv={t['linebreak_receiver']} lb_type={t['linebreak_pass_type']} "
            f"lb_gain={t['linebreak_gain']} lb_score={t['linebreak_score']} lb_gap={t['linebreak_gap']:.2f} "
            f"lb_margin={t['linebreak_margin']}"
        )
    print("   receiver_bucket:", dict(r["receiver_bucket"]))
    print("   carrier_bucket:", dict(r["carrier_bucket"]))
    print("L. Recomendação")
    if r["counterfactual"]["replace_any_non_shoot"] > 0:
        print("   Próximo passo: avaliar gate para substituir ações não-shoot (especialmente passes progressivos não-ruptura).")
    elif r["counterfactual"]["replace_dribble"] > 0 or r["counterfactual"]["replace_hold"] > 0:
        print("   Próximo passo: investigar substituição seletiva de dribble/hold.")
    else:
        print("   Manter gate conservador e ampliar amostra.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    report(analyze(args.root))


if __name__ == "__main__":
    main()

