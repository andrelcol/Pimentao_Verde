#!/usr/bin/env python3
"""P9 pre-support u10 physical slot sanity — dx=+4/in=3 report A–M."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import analyze_p9_presupport_u10_slot_escape_sanity as slot_esc  # noqa: E402

FOLLOWUP_H = (0, 1, 2, 3, 5)
BALL_DECAY = 0.94
MIN_FORWARD_DX = 0.0
MAX_RECEIVER_CYCLE = 6
MAX_PASS_ANGLE_ABS = 110.0
MIN_CARRIER_OPP = 5.0
SCORE_GAP_CAP = 6.0

DEFAULT_PRIOR_PG = (
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213"
)
DEFAULT_PRIOR_ARM_A = (
    "/tmp/pv_debug/batch_runs/p9_presupport_u10_slot_escape_sanity_20260627_091600"
    "/arm_a_aligned_dx0_in8"
)


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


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


def classify_pass_direction(dx: float, dy: float, min_forward_dx: float = MIN_FORWARD_DX) -> str:
    if dx < min_forward_dx - 1e-6:
        return "backward"
    if dx >= max(3.0, min_forward_dx + 0.5):
        return "forward"
    if abs(dy) > abs(dx) + 1.0:
        return "lateral"
    return "aligned"


def ball_speed_for_pass(distance: float) -> float:
    d = 0.0
    v = 1.3
    while d < distance and v < 3.5:
        v /= BALL_DECAY
        d += v
    return min(v, 3.0)


def ball_toward_steps(
    ball: tuple[float, float], target: tuple[float, float], speed: float, steps: int = 3
) -> tuple[bool, bool, bool]:
    bx, by = ball
    tx, ty = target
    dx, dy = tx - bx, ty - by
    norm = math.hypot(dx, dy)
    if norm < 1e-6:
        return False, False, False
    ux, uy = dx / norm, dy / norm
    pos = [bx, by]
    v = speed
    out: list[bool] = []
    for _ in range(steps):
        prev = math.hypot(tx - pos[0], ty - pos[1])
        step = min(v, prev)
        pos[0] += ux * step
        pos[1] += uy * step
        v *= BALL_DECAY
        out.append(math.hypot(tx - pos[0], ty - pos[1]) < prev - 0.05)
    while len(out) < 3:
        out.append(False)
    return out[0], out[1], out[2]


def physical_gate_dry_run(
    ball: tuple[float, float] | None,
    p9: tuple[float, float] | None,
    target: tuple[float, float] | None,
    carrier_opp: float,
    receiver_cycle: int,
) -> dict[str, Any]:
    empty = {
        "physical_gate_passed": False,
        "blocked_backward_pass": False,
        "blocked_ball_not_toward_target": False,
        "blocked_receiver_cycle": False,
        "blocked_carrier_pressure": False,
        "pass_dx": None,
        "pass_dy": None,
        "pass_direction_class": "unknown",
        "ball_toward_1": False,
        "ball_toward_2": False,
        "ball_toward_3": False,
        "expected_receiver_cycle": receiver_cycle,
    }
    if not ball or not p9 or not target:
        return empty

    pass_dx = target[0] - ball[0]
    pass_dy = target[1] - ball[1]
    pclass = classify_pass_direction(pass_dx, pass_dy)
    speed = ball_speed_for_pass(dist(ball, target))
    bt1, bt2, bt3 = ball_toward_steps(ball, target, speed)

    blocked_backward = (
        target[0] < ball[0] - 1e-6
        or target[0] < p9[0] - 1e-6
        or pass_dx < MIN_FORWARD_DX - 1e-6
    )
    blocked_toward = not (bt1 or bt2)
    blocked_recv = receiver_cycle >= 0 and receiver_cycle > MAX_RECEIVER_CYCLE
    blocked_pressure = carrier_opp >= 0 and carrier_opp < MIN_CARRIER_OPP
    angle = abs(math.degrees(math.atan2(pass_dy, pass_dx)))
    lateral_bad = abs(pass_dy) > abs(pass_dx) + 1.0 and pass_dx < 1.5

    passed = (
        not blocked_backward
        and not blocked_toward
        and not blocked_recv
        and not blocked_pressure
        and angle <= MAX_PASS_ANGLE_ABS
        and not lateral_bad
    )

    return {
        "physical_gate_passed": passed,
        "blocked_backward_pass": blocked_backward,
        "blocked_ball_not_toward_target": blocked_toward,
        "blocked_receiver_cycle": blocked_recv,
        "blocked_carrier_pressure": blocked_pressure,
        "pass_dx": pass_dx,
        "pass_dy": pass_dy,
        "pass_direction_class": pclass,
        "ball_toward_1": bt1,
        "ball_toward_2": bt2,
        "ball_toward_3": bt3,
        "expected_receiver_cycle": receiver_cycle,
    }


def load_match_validation(root: str) -> list[dict]:
    out: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        vpath = os.path.join(md, "archive_validation.json")
        if os.path.isfile(vpath):
            with open(vpath, encoding="utf-8") as f:
                v = json.load(f)
            v["_match"] = match
            out.append(v)
    return out


def load_physical_candidates(root: str) -> list[dict]:
    """Wing-band p9→u10 generated/safe moments for physical dry-run."""
    rows: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        dec = slot_esc.load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
        support = slot_esc.load_jsonl(os.path.join(md, "support_analysis.jsonl"))
        snap_by: dict[int, dict] = {}
        for r in support:
            if r.get("type") == "offensive_support_snapshot" and r.get("ball_carrier_unum") == 9:
                snap_by[int(r["cycle"])] = r

        for r in dec:
            if r.get("type") != "wing_support_pass_target_audit":
                continue
            dgoal = float(r.get("carrier_dist_to_goal") or 0)
            if not (35.0 < dgoal <= 60.0) or r.get("lane") != "wing":
                continue
            p9 = vec_xy(r.get("carrier_pos"))
            if not p9:
                continue
            snap = snap_by.get(int(r["cycle"]))
            ball = vec_xy((snap or {}).get("ball_pos")) or p9
            carrier_opp = -1.0
            if snap:
                for tm in snap.get("teammates") or []:
                    if tm.get("unum") == 9:
                        carrier_opp = float(tm.get("nearest_opponent_dist") or -1)
            for recv in r.get("receivers") or []:
                if int(recv.get("unum") or 0) != 10:
                    continue
                if not recv.get("has_generated_pass"):
                    continue
                bg = recv.get("best_generated_pass") or {}
                tgt = vec_xy(bg.get("target"))
                recv_cycle = int(bg.get("normalized_intercept_margin") or -1)
                phys = physical_gate_dry_run(ball, p9, tgt, carrier_opp, recv_cycle)
                rows.append(
                    {
                        "_match": match,
                        "cycle": int(r["cycle"]),
                        "safe": bool(bg.get("safe_with_noise") or bg.get("safe_with_noise_proxy")),
                        "target_lane": bg.get("target_lane") or lane_from_y(tgt[1]) if tgt else "unknown",
                        **phys,
                    }
                )
                break

        for r in dec:
            if r.get("type") != "p9_to_u10_escape_chain_score_audit":
                continue
            dgoal = float(r.get("p9_dist_to_goal") or 0)
            if not (35.0 < dgoal <= 60.0):
                continue
            if not r.get("pass_generated"):
                continue
            key = (match, int(r["cycle"]))
            if any((x["_match"], x["cycle"]) == key for x in rows):
                continue
            p9 = vec_xy(r.get("p9_pos"))
            ball = vec_xy(r.get("ball_pos")) or p9
            tgt = vec_xy(r.get("pass_target_pos") or r.get("target_pos"))
            snap = snap_by.get(int(r["cycle"]))
            carrier_opp = -1.0
            if snap:
                for tm in snap.get("teammates") or []:
                    if tm.get("unum") == 9:
                        carrier_opp = float(tm.get("nearest_opponent_dist") or -1)
            recv_cycle = int(r.get("receiver_cycle") or r.get("normalized_intercept_margin") or -1)
            phys = physical_gate_dry_run(ball, p9, tgt, carrier_opp, recv_cycle)
            rows.append(
                {
                    "_match": match,
                    "cycle": int(r["cycle"]),
                    "safe": bool(r.get("pass_safe")),
                    "target_lane": lane_from_y(tgt[1]) if tgt else "unknown",
                    "score_gap": r.get("score_gap"),
                    "ball_x_gap": r.get("ball_x_gap"),
                    "pass_rank": r.get("pass_rank"),
                    **phys,
                }
            )
    return rows


def score_diag(root: str) -> dict[str, Any]:
    gaps: list[float] = []
    ball_gaps: list[float] = []
    ranks: list[int] = []
    cap5 = cap6 = cap7 = 0
    n = 0
    for md in glob.glob(os.path.join(root, "match_*")):
        for r in slot_esc.load_jsonl(os.path.join(md, "player_09_decision.jsonl")):
            if r.get("type") != "p9_to_u10_escape_chain_score_audit":
                continue
            if not r.get("pass_generated"):
                continue
            n += 1
            if r.get("score_gap") is not None:
                g = float(r["score_gap"])
                gaps.append(g)
                if g > 5.0:
                    cap6 += 1
                if g > 6.0:
                    cap7 += 1
                if g > 4.0:
                    cap5 += 1
            if r.get("ball_x_gap") is not None:
                ball_gaps.append(float(r["ball_x_gap"]))
            if r.get("pass_rank") is not None:
                ranks.append(int(r["pass_rank"]))
    return {
        "n": n,
        "gap_median": statistics.median(gaps) if gaps else None,
        "gap_mean": statistics.mean(gaps) if gaps else None,
        "ball_x_gap_median": statistics.median(ball_gaps) if ball_gaps else None,
        "rank_median": statistics.median(ranks) if ranks else None,
        "would_need_cap5": cap5,
        "would_need_cap6": cap6,
        "would_need_cap7": cap7,
    }


def physical_summary(cands: list[dict]) -> dict[str, Any]:
    n = len(cands)
    if not n:
        return {"n": 0}
    safe = [c for c in cands if c.get("safe")]
    return {
        "n": n,
        "safe_n": len(safe),
        "physical_pass_n": sum(1 for c in cands if c.get("physical_gate_passed")),
        "physical_pass_rate": sum(1 for c in cands if c.get("physical_gate_passed")) / n,
        "backward_rate": sum(1 for c in cands if c.get("blocked_backward_pass")) / n,
        "ball_not_toward_rate": sum(1 for c in cands if c.get("blocked_ball_not_toward_target")) / n,
        "recv_cycle_block_rate": sum(1 for c in cands if c.get("blocked_receiver_cycle")) / n,
        "pressure_block_rate": sum(1 for c in cands if c.get("blocked_carrier_pressure")) / n,
        "direction": Counter(c.get("pass_direction_class") for c in cands),
        "ball_toward_1_rate": sum(1 for c in cands if c.get("ball_toward_1")) / n,
        "ball_toward_2_rate": sum(1 for c in cands if c.get("ball_toward_2")) / n,
        "recv_cycle_mean": statistics.mean(
            [c["expected_receiver_cycle"] for c in cands if c.get("expected_receiver_cycle", -1) >= 0]
            or [0]
        ),
        "safe_physical_pass_rate": (
            sum(1 for c in safe if c.get("physical_gate_passed")) / len(safe) if safe else 0.0
        ),
    }


def compare_batch(root: str, label: str) -> dict[str, Any] | None:
    if not os.path.isdir(root):
        return None
    ps = slot_esc.summarize(root)
    phys = physical_summary(load_physical_candidates(root))
    return {
        "label": label,
        "root": root,
        "matches": ps["matches"],
        "gen_total": ps["gen_total"],
        "safe_total": ps["safe_total"],
        "sel_total": ps["sel_total"],
        "phys": phys,
    }


def target_lane_stats(events: list[dict]) -> Counter:
    ctr: Counter = Counter()
    for e in events:
        if e.get("type") == "p9_presupport_u10_assignment_created":
            lane = e.get("target_lane") or e.get("slot_lane") or "unknown"
            ctr[str(lane)] += 1
    return ctr


def diagnose(
    cur: dict[str, Any],
    phys: dict[str, Any],
    score: dict[str, Any],
    cmp_arm: dict[str, Any] | None,
) -> list[str]:
    lines: list[str] = []
    gen = cur["gen_total"]
    safe = cur["safe_total"]
    pp = phys.get("physical_pass_rate", 0.0)
    br = phys.get("backward_rate", 0.0)

    lines.append(
        f"dx=+4/in=3 fisicamente melhor que dx=0/in=8 no dry-run: "
        f"{'sim' if pp > 0.5 and br < 0.35 else 'inconclusivo/ausente'}"
        + (f" (phys_pass={pct(phys.get('physical_pass_n',0), phys.get('n',0))}, backward={pct(int(br*phys.get('n',0)), phys.get('n',0))})" if phys.get("n") else "")
    )
    lines.append(f"Gera p9→u10: generated={gen} safe={safe} ({'sim' if gen >= 3 else 'baixo' if gen else 'não'})")
    lines.append(f"Safe suficiente: {'sim' if safe >= 5 else 'abaixo do alvo (5)' if safe else 'não'}")
    lines.append(
        f"Passaria gates físicos (proxy): "
        f"{'sim' if pp >= 0.5 and br <= 0.2 else 'parcial' if pp >= 0.25 else 'não'}"
    )
    gap_m = score.get("gap_median")
    if gap_m is not None:
        lines.append(
            f"Score gap tratável sem cap>6: {'sim' if gap_m <= SCORE_GAP_CAP else 'não'} "
            f"(mediana={gap_m:.2f}, cap6={score.get('would_need_cap6',0)}/{score.get('n',0)})"
        )
    else:
        lines.append("Score gap: sem amostra score_audit")

    if gen >= 3 and safe >= 3 and pp >= 0.5:
        lines.append("Slot físico NÃO mata geração — candidatos aparecem com geometria forward.")
    elif gen < 2:
        lines.append("Risco: slot físico pode estar matando geração (pocket/u10 posição).")
    elif safe < gen // 2:
        lines.append("Geração existe mas safe fraco — revisar marcação/intercept.")
    elif pp < 0.3:
        lines.append("Generated ok mas physical proxy ruim — pausar linha p9→u10.")

    if cmp_arm:
        lines.append(
            f"vs arm_a dx=0/in8: gen {gen} vs {cmp_arm['gen_total']}, "
            f"safe {safe} vs {cmp_arm['safe_total']}, "
            f"phys {pct(int(pp*100),100)} vs {pct(int(cmp_arm['phys'].get('physical_pass_rate',0)*100),100)}"
        )
    return lines


def recommend(
    cur: dict[str, Any],
    phys: dict[str, Any],
    score: dict[str, Any],
) -> list[str]:
    gen = cur["gen_total"]
    safe = cur["safe_total"]
    pp = phys.get("physical_pass_rate", 0.0)
    br = phys.get("backward_rate", 1.0)
    gap_m = score.get("gap_median")

    if safe >= 5 and pp >= 0.5 and br <= 0.2 and (gap_m is None or gap_m <= SCORE_GAP_CAP):
        return [
            "Bom sinal: generated/safe + physical_gate_pass proxy — pensar em preferência COM gates físicos (sem flip neste passo).",
            "Próximo: batch maior + pass execution audit nos momentos safe.",
            "Manter UseP9U10WingEscapePreference=false até validação runtime.",
        ]
    if pp >= 0.5 and br <= 0.2 and safe < 5:
        return [
            "Físico bom mas generated/safe baixo — testar dx=+3/inward=5 ou dx=+3/inward=6.",
            "Auditar pocket reach e assign distance antes de preferência.",
        ]
    if safe >= 5 and (pp < 0.3 or br > 0.4):
        return [
            "Generated/safe ok mas physical proxy ruim — pausar linha p9→u10.",
            "Não reativar preferência; investigar pass targets reais no audit.",
        ]
    return [
        "Volume ou qualidade insuficientes — pausar linha p9→u10.",
        "Mudar receptor (u8) ou outra saída de wing trap.",
        "Repetir sanity com lotes completos se /tmp batches ausentes.",
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--prior-physical-gate", default=DEFAULT_PRIOR_PG)
    parser.add_argument("--prior-arm-a", default=DEFAULT_PRIOR_ARM_A)
    args = parser.parse_args()

    root = args.root
    build_log = os.path.join(root, "build.log")
    build_ok = os.path.isfile(build_log) and "error" not in open(build_log, errors="replace").read().lower()[-2000:]

    print("=" * 72)
    print("P9PreSupportU10PhysicalSlotSanity — dx=+4 inward=3")
    print("=" * 72)

    print("\nA. Build result")
    if os.path.isfile(build_log):
        print(f"  log: {build_log}")
        print(f"  status: {'OK' if build_ok else 'check log'}")
    else:
        print("  (build.log ausente)")

    print("\nB. Sanity folders")
    print(f"  root: {root}")
    meta_path = os.path.join(root, "arm_meta.json")
    meta = {}
    if os.path.isfile(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        print(f"  meta: {meta_path}")
        print(f"  extended: {meta.get('extended')} inconclusive: {meta.get('inconclusive')}")

    print("\nC. Runtime flag audit")
    validations = load_match_validation(root)
    runtimes: list[dict] = []
    for md in glob.glob(os.path.join(root, "match_*")):
        for r in slot_esc.load_jsonl(os.path.join(md, "match_meta.jsonl")):
            if r.get("type") == "runtime_settings":
                runtimes.append(r)
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if os.path.isfile(rs):
            with open(rs, encoding="utf-8") as f:
                off = json.load(f).get("OffensiveMove", {})
            runtimes.append(
                {
                    "use_p9_presupport_u10": off.get("UseP9HalfSpaceSupportPreSupportU10"),
                    "use_p9_half_space_support": off.get("UseP9HalfSpaceSupport"),
                    "u10_slot_dx": off.get("P9HalfSpaceSupportU10SlotDx"),
                    "u10_slot_inward": off.get("P9HalfSpaceSupportU10SlotInward"),
                    "extend_on_carrier": off.get("P9HalfSpaceSupportExtendOnP9Carrier"),
                    "relax_mark_handoff": off.get("P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff"),
                    "wing_escape_pref": off.get("UseP9U10WingEscapePreference"),
                }
            )
    slot_esc.audit_runtime(runtimes)
    if meta:
        print(
            f"  expected: presupport_u10=true half_space=false dx=4 inward=3 "
            f"extend=true relax_mark=true wing_escape=false"
        )

    print("\nD. Match validation")
    valid_n = sum(1 for v in validations if v.get("valid"))
    print(f"  matches: {len(validations)} valid: {valid_n}")
    for v in validations:
        st = "VALID" if v.get("valid") else "INVALID"
        print(f"    {v.get('_match')}: {st} p9_lines={v.get('p9_decision_lines', '?')}")

    cur = slot_esc.summarize(root)
    events = cur.pop("_events", [])
    phys_cands = load_physical_candidates(root)
    phys = physical_summary(phys_cands)
    score = score_diag(root)

    print("\nE. Assignment stats")
    print(
        f"  triggers={cur['triggers']} created={cur['created']} reached={cur['reached']} "
        f"executed={cur['executed']} handoff_extended={cur['handoff_extended']} "
        f"released={cur['released']} expired={cur['expired']}"
    )
    if cur.get("release_reasons"):
        print(f"  release_reasons: {cur['release_reasons']}")

    print("\nF. Handoff/pocket")
    lanes = target_lane_stats(events)
    print(
        f"  alive_to_carrier={cur['alive_to_carrier']} "
        f"pocket@p9+0/+1/+3={cur['pocket_p0']}/{cur['pocket_p1']}/{cur['pocket_p3']}"
    )
    print(
        f"  dist_med +0/+1/+3={slot_esc.med_str(cur['dist_p0_med'])}/"
        f"{slot_esc.med_str(cur['dist_p1_med'])}/{slot_esc.med_str(cur['dist_p3_med'])}"
    )
    if lanes:
        print(f"  target_lane on create: {dict(lanes)}")

    print("\nG. p9→u10 candidate")
    print(slot_esc.chain_line("followup", cur))
    print(f"  added_to_chain horizons: {cur.get('added_at_h')}")
    print(f"  sustained +1/+3: {cur['sustained']}")
    print(f"  selected naturally: {cur['sel_total']}")
    print(f"  reject: {slot_esc.reject_line(cur)}")

    print("\nH. Physical dry-run gates (offline proxy, preference OFF)")
    print(f"  candidates evaluated: {phys.get('n', 0)} (safe subset: {phys.get('safe_n', 0)})")
    if phys.get("n"):
        print(f"  physical_gate_passed: {phys.get('physical_pass_n')} ({pct(phys.get('physical_pass_n',0), phys['n'])})")
        print(f"  blocked_backward_pass: {pct(int(phys['backward_rate']*phys['n']), phys['n'])}")
        print(f"  blocked_ball_not_toward_target: {pct(int(phys['ball_not_toward_rate']*phys['n']), phys['n'])}")
        print(f"  blocked_receiver_cycle: {pct(int(phys['recv_cycle_block_rate']*phys['n']), phys['n'])}")
        print(f"  blocked_carrier_pressure: {pct(int(phys['pressure_block_rate']*phys['n']), phys['n'])}")
        print(f"  pass_direction: {dict(phys.get('direction', {}))}")
        print(
            f"  ball_toward +1/+2: {pct(int(phys['ball_toward_1_rate']*phys['n']), phys['n'])} / "
            f"{pct(int(phys['ball_toward_2_rate']*phys['n']), phys['n'])}"
        )
        print(f"  expected_receiver_cycle mean: {phys.get('recv_cycle_mean', 0):.1f}")
        if phys.get("safe_n"):
            print(
                f"  safe & physical_pass: {pct(int(phys['safe_physical_pass_rate']*phys['safe_n']), phys['safe_n'])}"
            )

    print("\nI. Score/ranking (diagnostic only, no cap applied)")
    print(
        f"  score_audit n={score['n']} gap_med={score['gap_median']} "
        f"ball_x_gap_med={score['ball_x_gap_median']} rank_med={score['rank_median']}"
    )
    print(
        f"  would_need_cap5/6/7: {score['would_need_cap5']}/{score['would_need_cap6']}/{score['would_need_cap7']} "
        f"(of {score['n']} generated)"
    )

    print("\nJ. Follow-up natural")
    print(
        f"  poss_kept+1={cur['poss_kept_p1']:.0f}% lost+3={cur['lost_p3']:.0f}% "
        f"trap+5={cur['trap_p5']:.0f}% stagnant+5={cur['stagnant_p5']:.0f}%"
    )
    print(
        f"  ball wing exit proxy +3={cur['ball_left_wing_p3']:.0f}% "
        f"center/hs+3={cur['ball_center_hs_p3']:.0f}%"
    )
    print(
        f"  final_third={cur['final_third']} inside30={cur['inside30']} "
        f"pass→poss+1={cur['pass_maintained_poss_p1']:.0f}%"
    )

    print("\nK. Comparação com dx=0/inward=8")
    cmp_pg = compare_batch(args.prior_physical_gate, "physical_gate_sanity_dx0_in8")
    cmp_a = compare_batch(args.prior_arm_a, "arm_a_dx0_in8")
    for cmp in (cmp_a, cmp_pg):
        if not cmp:
            label = "arm_a_dx0_in8" if cmp is cmp_a else "physical_gate_sanity_dx0_in8"
            print(f"  {label}: MISSING")
            continue
        p = cmp["phys"]
        print(
            f"  [{cmp['label']}] matches={cmp['matches']} gen={cmp['gen_total']} safe={cmp['safe_total']} "
            f"sel={cmp['sel_total']} backward={pct(int(p.get('backward_rate',0)*(p.get('n') or 1)), p.get('n') or 0)} "
            f"phys_pass={pct(p.get('physical_pass_n',0), p.get('n') or 0)} "
            f"ball_toward+1={pct(int(p.get('ball_toward_1_rate',0)*(p.get('n') or 1)), p.get('n') or 0)}"
        )

    print("\nL. Diagnóstico")
    for line in diagnose(cur, phys, score, cmp_a or cmp_pg):
        print(f"  {line}")

    print("\nM. Próximo passo recomendado")
    for line in recommend(cur, phys, score):
        print(f"  - {line}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
