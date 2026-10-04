#!/usr/bin/env python3
"""P9 u10 wing escape preference sanity — report A–L vs prior cap=5 batch."""

from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_u10_escape_score_decomposition as esc  # noqa: E402

FOLLOWUP_H = (1, 3, 5, 10)
AUDIT_TYPE = "p9_u10_wing_escape_preference_audit"
SENTINEL = -1.0e10
DEFAULT_PRIOR_CAP5 = (
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_sanity_20260627_133735"
)


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def load_audits(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        for r in esc.load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") != AUDIT_TYPE:
                continue
            r["_match"] = match
            rows.append(r)
    return rows


def dedupe_audits(rows: list[dict]) -> list[dict]:
    by_key: dict[tuple[str, int], dict] = {}
    for r in rows:
        k = (r["_match"], int(r["cycle"]))
        prev = by_key.get(k)
        if prev is None or r.get("followup_after_1"):
            by_key[k] = r
    return list(by_key.values())


def preference_batch_stats(root: str) -> dict[str, Any]:
    audits = dedupe_audits(load_audits(root))
    ps = esc.summarize_presupport(root)
    flips = [a for a in audits if a.get("flipped_to_p9_u10")]
    eligible = [
        a
        for a in audits
        if a.get("context_eligible") and a.get("safe") and a.get("selected_before_type") == "dribble"
    ]
    gaps = [
        float(a["score_gap_before"])
        for a in eligible
        if a.get("score_gap_before") is not None and float(a["score_gap_before"]) < SENTINEL / 10
    ]
    return {
        "audits": len(audits),
        "safe": sum(1 for a in audits if a.get("safe")),
        "eligible_wd": len(eligible),
        "bonus_applied": sum(1 for a in audits if a.get("bonus_applied")),
        "flips": len(flips),
        "chain_sel_u10": ps["sel"],
        "presupport": ps,
        "reject": Counter(a.get("rejected_reason_if_no_bonus") for a in audits),
        "gap_median_eligible": statistics.median(gaps) if gaps else None,
    }


def count_selected_u10_real(root: str) -> int:
    n = 0
    for md in glob.glob(os.path.join(root, "match_*")):
        for r in esc.load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") == "chain_action_final_choice":
                if r.get("selected_action") == "pass" and int(r.get("receiver_unum") or 0) == 10:
                    n += 1
            elif r.get("type") == "chain_action_candidates":
                if r.get("selected_action") == "pass" and int(r.get("selected_receiver_unum") or 0) == 10:
                    n += 1
    return n


def followup_from_audit(r: dict) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for h in FOLLOWUP_H:
        block = r.get(f"followup_after_{h}") or {}
        if block:
            out[h] = block
    return out


def read_max_gap(root: str) -> float:
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
                off = json.load(f).get("OffensiveMove", {})
            return float(off.get("P9U10WingEscapePreferenceMaxGap") or 5.0)
    return 5.0


def reached_physical_gate_eval(a: dict) -> bool:
    return bool(a.get("pass_direction_class"))


def print_physical_gate_sections(root: str, audits: list[dict], flips: list[dict]) -> None:
    safe_u10 = [a for a in audits if a.get("safe")]
    eligible_wd = [
        a
        for a in audits
        if a.get("context_eligible") and a.get("safe") and a.get("selected_before_type") == "dribble"
    ]
    before_gates = [a for a in audits if reached_physical_gate_eval(a)]
    after_gates = [a for a in audits if a.get("physical_gate_passed")]

    print("E. Candidate stats")
    print(f"  safe p9→u10 in context: {len(safe_u10)}")
    print(f"  eligible before physical gates (policy passed): {len(before_gates)}")
    print(f"  eligible after physical gates: {len(after_gates)}")
    print(f"  bonus_applied: {sum(1 for a in audits if a.get('bonus_applied'))}")
    print(f"  flips: {len(flips)}")
    print()

    gate_keys = (
        ("blocked_backward_pass", "blocked_backward_pass"),
        ("blocked_ball_not_toward_target", "blocked_ball_not_toward_target"),
        ("blocked_smart_kick_failed", "blocked_smart_kick_failed"),
        ("smart_kick_check_unavailable", "smart_kick_check_unavailable"),
        ("blocked_receiver_cycle", "blocked_receiver_cycle"),
        ("receiver_cycle_unavailable", "receiver_cycle_unavailable"),
        ("blocked_carrier_pressure", "blocked_carrier_pressure"),
    )
    print("F. Gate breakdown")
    for field, label in gate_keys:
        n = sum(1 for a in audits if a.get(field))
        if n:
            print(f"  {label}: {n}")
    reject = Counter(a.get("rejected_reason_if_no_bonus") for a in before_gates)
    for reason in (
        "blocked_backward_pass",
        "blocked_ball_not_toward_target",
        "blocked_smart_kick_failed",
        "blocked_receiver_cycle",
        "blocked_carrier_pressure",
    ):
        if reject.get(reason, 0):
            print(f"  rejected {reason}: {reject[reason]}")
    print()

    dirs = Counter(a.get("pass_direction_class") for a in before_gates if a.get("pass_direction_class"))
    print("G. Direction stats (candidates reaching physical eval)")
    for d in ("forward", "aligned", "lateral", "backward"):
        if dirs.get(d, 0):
            print(f"  {d}: {dirs[d]}")
    print()

    if flips:
        print("H. Execution stats (flips)")
        try:
            from analyze_p9_u10_pass_execution_audit import build_execution_case  # noqa: WPS433
        except ImportError:
            build_execution_case = None
        for a in flips:
            match, cyc = a["_match"], int(a["cycle"])
            print(f"  {match} c{cyc}")
            if build_execution_case:
                try:
                    case = build_execution_case(root, match, cyc)
                    sk = case.execution_audit.get("kick_command") or {}
                    pm = case.execution_audit.get("pass_model") or {}
                    od = case.outcome_detail
                    print(
                        f"    smart_kick={sk.get('smart_kick_success')} hold={sk.get('smart_kick_hold_fallback')} "
                        f"toward+1/+2/+3={pm.get('predicted_ball_toward_target_plus1')}/"
                        f"{pm.get('predicted_ball_toward_target_plus1')}/"
                        f"{pm.get('predicted_ball_toward_target_plus1')}"
                    )
                    print(
                        f"    p10_kickable={od.get('p10_kickable_cycle')} "
                        f"first_touch={od.get('first_our_touch')} outcome={case.outcome}"
                    )
                except Exception as e:
                    print(f"    (execution trace unavailable: {e})")
        print()

    print("I. Follow-up real (flips)")
    if not flips:
        print("  (no flips)")
    else:
        for a in flips:
            fu = followup_from_audit(a)
            print(f"  {a['_match']} c{a['cycle']}:")
            for h in FOLLOWUP_H:
                st = fu.get(h, {})
                if not st:
                    continue
                print(
                    f"    +{h}: state={st.get('possession_state')} kept={st.get('possession_kept')} "
                    f"lost_real={st.get('possession_lost_real')} trap={st.get('trap')} "
                    f"stagnant={st.get('stagnant')} wing={st.get('ball_wing')} "
                    f"chs={st.get('ball_center_half_space')}"
                )
    print()

    print("J. Diagnosis")
    blocked_all = len(before_gates) > 0 and len(after_gates) == 0 and len(flips) == 0
    if blocked_all:
        print("  Todos os candidatos que chegaram aos gates foram bloqueados.")
        print("  → pausar preferência; voltar para diagnóstico de slot/target.")
    elif len(after_gates) > 0 and len(flips) == 0:
        print("  Gates passam mas 0 flips — gap/bonus ainda insuficiente.")
    elif len(flips) > 0:
        print(f"  {len(flips)} flip(s) passaram gates físicos.")
    else:
        print("  Poucos candidatos chegaram aos gates — amostra inconclusiva.")
    print()

    print("K. Próximo passo")
    if blocked_all:
        print("  → pausar preferência p9→u10; ajustar slot para forward/aligned.")
    elif len(flips) == 0:
        print("  → sanity maior ou revisar MaxGap; gates OK mas sem flip.")
    else:
        print("  → validar se flips completam (p10 recebe / bola sai da wing).")
    print()


def print_report(root: str, prior_cap5: str, physical_gates: bool = False) -> None:
    max_gap = read_max_gap(root)
    title = "=== P9 U10 Wing Escape Preference Physical Gate Sanity ===\n" if physical_gates else f"=== P9 U10 Wing Escape Preference Sanity (MaxGap={max_gap:g}) ===\n"
    print(title)

    bl = os.path.join(root, "build.log")
    print("A. Build result")
    print(f"  {'OK' if os.path.isfile(bl) else 'missing'} — {bl}\n")

    print("B. Sanity folders")
    print(f"  root: {root}")
    print(f"  prior cap=5: {prior_cap5}\n")

    print("C. Runtime flag audit")
    rf = esc.audit_runtime(root)
    for line in rf:
        print(line)
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if not os.path.isfile(rs):
            continue
        with open(rs, encoding="utf-8") as f:
            off = json.load(f).get("OffensiveMove", {})
        print(
            f"  preference={off.get('UseP9U10WingEscapePreference')} "
            f"max_bonus={off.get('P9U10WingEscapePreferenceMaxBonus')} "
            f"max_gap={off.get('P9U10WingEscapePreferenceMaxGap')}"
        )
        if physical_gates:
            print(
                f"  physical_gates: block_backward={off.get('P9U10WingEscapePreferenceBlockBackwardPass')} "
                f"ball_toward={off.get('P9U10WingEscapePreferenceRequireBallTowardTarget')} "
                f"smart_kick={off.get('P9U10WingEscapePreferenceRequireSmartKickSuccess')} "
                f"max_recv_cycle={off.get('P9U10WingEscapePreferenceMaxReceiverCycle')}"
            )
        break
    print()

    matches = glob.glob(os.path.join(root, "match_*"))
    print("D. Match validation")
    print(f"  valid matches: {len(matches)}")
    bv = os.path.join(root, "batch_validation_summary.json")
    if os.path.isfile(bv):
        with open(bv, encoding="utf-8") as f:
            bs = json.load(f)
        print(f"  batch: valid={bs.get('valid_matches')} invalid={bs.get('invalid_matches')}")
    print()

    audits = dedupe_audits(load_audits(root))
    flips = [a for a in audits if a.get("flipped_to_p9_u10")]
    if physical_gates:
        print_physical_gate_sections(root, audits, flips)
        return

    ps = esc.summarize_presupport(root)
    print("E. Assignment/slot stats")
    print(
        f"  triggers={ps['triggers']} created={ps['created']} reached={ps['reached']} "
        f"handoff_extended={ps['handoff_extended']}"
    )
    print(f"  pocket@p9+0/+1/+3={ps['pocket_p0']}/{ps['pocket_p1']}/{ps['pocket_p3']}")
    print()

    audits = dedupe_audits(load_audits(root))
    safe_ctx = [a for a in audits if a.get("safe")]
    n_flip = sum(1 for a in audits if a.get("flipped_to_p9_u10"))
    sel_real_u10 = count_selected_u10_real(root)

    print("F. Candidate stats")
    print(f"  preference_audit safe u10 in context: {len(safe_ctx)}")
    print(f"  selected_before wing dribble: {sum(1 for a in audits if a.get('selected_before_type') == 'dribble')}")
    print(f"  selected_before pass (any): {sum(1 for a in audits if a.get('selected_before_type') == 'pass')}")
    print(f"  selected_after pass: {sum(1 for a in audits if a.get('selected_after_type') == 'pass')}")
    print(f"  preference flips (audit): {n_flip}")
    print(f"  chain followup gen/safe/sel u10: {ps['gen']}/{ps['safe']}/{ps['sel']}")
    print(f"  selected u10 real (chain final/candidates): {sel_real_u10}")
    print()

    reject = Counter(a.get("rejected_reason_if_no_bonus") for a in audits)
    eligible = [
        a
        for a in audits
        if a.get("context_eligible") and a.get("safe") and a.get("selected_before_type") == "dribble"
    ]
    print("G. Preference stats")
    print(f"  eligible (context+safe+wing dribble before): {len(eligible)}")
    print(f"  bonus_applied: {sum(1 for a in audits if a.get('bonus_applied'))}")
    print(f"  flipped_to_p9_u10: {n_flip}")
    gap_label = f"blocked by score_gap > {max_gap:g}"
    for reason, label in (
        ("score_gap_gt_max", gap_label),
        ("selected_not_wing_dribble", "blocked by not wing dribble"),
        ("u10_mark_dist", "blocked by mark_dist"),
        ("target_marked", "blocked by target marked"),
        ("unsafe_pass", "blocked by unsafe"),
        ("target_not_half_space_or_center", "blocked by target lane"),
        ("u10_not_half_space_or_center", "blocked by u10 lane"),
        ("better_inside_pass", "blocked by better inside pass/shoot"),
        ("terminal_shoot", "blocked by shoot"),
        ("flipped", "applied flip"),
    ):
        if reject.get(reason, 0):
            print(f"  {label}: {reject.get(reason, 0)}")
    print()

    gaps_b = [
        float(a["score_gap_before"])
        for a in audits
        if a.get("score_gap_before") is not None and float(a["score_gap_before"]) < SENTINEL / 10
    ]
    gaps_a = [
        float(a["score_gap_after"])
        for a in audits
        if a.get("score_gap_after") is not None and float(a["score_gap_after"]) < SENTINEL / 10
    ]
    bonuses = [
        float(a.get("bonus_applied_value") or 0)
        for a in audits
        if a.get("bonus_applied")
    ]
    print("H. Score")
    if gaps_b:
        print(
            f"  score_gap_before: n={len(gaps_b)} med={statistics.median(gaps_b):.2f} "
            f"mean={statistics.mean(gaps_b):.2f}"
        )
    bx = [
        float(a["ball_x_gap"])
        for a in audits
        if a.get("ball_x_gap") is not None and float(a["ball_x_gap"]) > SENTINEL / 10
    ]
    if bx:
        print(f"  ball_x_gap: n={len(bx)} med={statistics.median(bx):.2f}")
    if bonuses:
        print(f"  bonus_applied: n={len(bonuses)} med={statistics.median(bonuses):.2f} "
              f"min={min(bonuses):.2f} max={max(bonuses):.2f}")
    if gaps_a:
        print(
            f"  score_gap_after (flipped/bonus): n={len(gaps_a)} med={statistics.median(gaps_a):.2f}"
        )
    rb = [a.get("rank_before") for a in audits if a.get("rank_before", -1) >= 0]
    ra = [a.get("rank_after") for a in audits if a.get("rank_after", -1) >= 0]
    if rb:
        print(f"  rank_before: med={statistics.median(rb):.0f} min={min(rb)} max={max(rb)}")
    flip_ranks = [
        (a.get("rank_before"), a.get("rank_after"))
        for a in audits
        if a.get("flipped_to_p9_u10")
    ]
    if flip_ranks:
        print(f"  rank flip pairs (before→after): {flip_ranks[:12]}")
    print()

    flips = [a for a in audits if a.get("flipped_to_p9_u10")]

    print("I. Follow-up of flips (+1/+3/+5/+10)")
    if not flips:
        print("  (no flips)")
    else:
        fu_acc: dict[str, list[float]] = defaultdict(list)
        for a in flips:
            fu = followup_from_audit(a)
            for h, st in fu.items():
                for k in (
                    "possession_kept",
                    "lost_possession",
                    "trap",
                    "stagnant",
                    "ball_wing",
                    "ball_center_half_space",
                    "final_third",
                    "inside30",
                ):
                    fu_acc[f"{k}+{h}"].append(1.0 if st.get(k) else 0.0)
        for h in FOLLOWUP_H:
            kept = fu_acc.get(f"possession_kept+{h}", [])
            if kept:
                print(
                    f"  +{h}: kept={pct(int(sum(kept)), len(kept))} "
                    f"lost={pct(int(sum(fu_acc.get(f'lost_possession+{h}', []))), len(kept))} "
                    f"trap={pct(int(sum(fu_acc.get(f'trap+{h}', []))), len(kept))} "
                    f"stagnant={pct(int(sum(fu_acc.get(f'stagnant+{h}', []))), len(kept))} "
                    f"wing={pct(int(sum(fu_acc.get(f'ball_wing+{h}', []))), len(kept))} "
                    f"center_hs={pct(int(sum(fu_acc.get(f'ball_center_half_space+{h}', []))), len(kept))} "
                    f"final_third={pct(int(sum(fu_acc.get(f'final_third+{h}', []))), len(kept))} "
                    f"inside30={pct(int(sum(fu_acc.get(f'inside30+{h}', []))), len(kept))}"
                )
    print()

    prior = preference_batch_stats(prior_cap5) if prior_cap5 and os.path.isdir(prior_cap5) else {}
    print("J. Comparison vs prior cap=5 batch")
    if prior:
        print(
            f"  cap=5: flips={prior['flips']} bonus={prior['bonus_applied']} "
            f"chain_sel_u10={prior['chain_sel_u10']} eligible_wd={prior['eligible_wd']}"
        )
        print(
            f"  cap=6: flips={n_flip} bonus={sum(1 for a in audits if a.get('bonus_applied'))} "
            f"chain_sel_u10={ps['sel']} selected_real_u10={sel_real_u10} eligible_wd={len(eligible)}"
        )
        print(
            f"  presupport gen/safe: cap5={prior['presupport']['gen']}/{prior['presupport']['safe']} "
            f"cap6={ps['gen']}/{ps['safe']}"
        )
        gap5 = prior.get("reject", {}).get("score_gap_gt_max", 0)
        gap6 = reject.get("score_gap_gt_max", 0)
        print(f"  blocked score_gap_gt_max: cap5={gap5} cap6={gap6}")
    else:
        print("  (prior cap=5 batch missing)")
    print()

    n_bonus = sum(1 for a in audits if a.get("bonus_applied"))
    print("K. Diagnosis")
    if n_bonus == 0:
        print("  cap=6 não aplicou bônus — revisar gates ou amostra.")
    elif n_flip == 0:
        print("  bônus aplicou mas 0 flips — gap ainda > cap ou bonus insuficiente.")
    else:
        print(f"  cap=6 aplicou {n_flip} flip(s) em runtime — hook funcionando.")
    if n_flip > 0 and sel_real_u10 >= ps["sel"]:
        print(f"  p9→u10 selected aumentou vs chain followup ({ps['sel']}) / real={sel_real_u10}.")
    if reject.get("score_gap_gt_max", 0) > 0:
        print(f"  ainda {reject['score_gap_gt_max']} bloqueios por score_gap > {max_gap:g}.")
    if flips:
        chs = sum(
            1
            for a in flips
            for h in (3, 5)
            if followup_from_audit(a).get(h, {}).get("ball_center_half_space")
        )
        wing = sum(
            1
            for a in flips
            for h in (3, 5)
            if followup_from_audit(a).get(h, {}).get("ball_wing")
        )
        if chs > 0:
            print(f"  follow-up flip: center/half_space em +3/+5 em {chs} observações.")
        if wing < len(flips):
            print(f"  follow-up flip: menos wing que dribble baseline em parte dos casos.")
    print()

    print("L. Recommended next step")
    advance = (
        n_flip >= 1
        and (ps["sel"] > prior.get("chain_sel_u10", 0) if prior else ps["sel"] > 0)
        and len(eligible) <= 25
    )
    if advance and n_flip >= 3:
        print("  → A/B pequeno MaxGap=6 cap=6.")
    elif n_flip >= 1:
        print("  → sanity maior cap=6 antes de A/B; validar follow-up real dos flips.")
    elif n_bonus > 0:
        print("  → revisar cap/gap ou ampliar amostra.")
    else:
        print("  → pausar preferência ou revisar presupport/slot.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--prior-cap5", default=DEFAULT_PRIOR_CAP5, dest="prior_cap5")
    ap.add_argument("--prior", default="", help="deprecated alias ignored")
    ap.add_argument("--physical-gates", action="store_true", help="physical gate sanity report")
    args = ap.parse_args()
    print_report(args.root, args.prior_cap5, physical_gates=args.physical_gates)


if __name__ == "__main__":
    main()
