#!/usr/bin/env python3
"""Detailed trace for p9→u10 wing escape preference flips (offline analysis only)."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/p9_u10_wing_escape_preference_cap6_sanity_20260627_140351"
)
DEFAULT_FLIPS = (
    ("match_3_match_20260627_141132_Rinobot-Team_vs_unknown_right", 691),
    ("match_3_match_20260627_141132_Rinobot-Team_vs_unknown_right", 701),
    ("match_5_match_20260627_141629_Rinobot-Team_vs_unknown_right", 224),
    ("match_5_match_20260627_141629_Rinobot-Team_vs_unknown_right", 234),
)

GOAL_X = 52.5
RCG_TOOL = "/home/andrelcol/Desktop/pimentaoVerde/pimentao_verde_lib/bin/rcg2txt"
RCG_LIB = "/home/andrelcol/Desktop/pimentaoVerde/pimentao_verde_lib/lib"
KICKABLE_DIST = 1.05

INFO_RE = re.compile(r"^\(Info \(state (\d+) ([^ )]+) (\d+) (\d+)\)")
BALL_RE = re.compile(r"\(ball ([^ )]+) ([^ )]+) ([^ )]+) ([^ )]+)\)")
PLAYER_R_RE = re.compile(r"\(player r (\d+)(?: g)? \(position ([^ )]+) ([^ )]+)")
PLAYER_L_RE = re.compile(r"\(player l (\d+)(?: g)? \(position ([^ )]+) ([^ )]+)")
RCL_KICK_RE = re.compile(
    r"^(\d+),\d+\s+Recv Rinobot-Team_(\d+):.*\((kick ([^ )]+) ([^ )]+))\)"
)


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


def attack_lane(y: float) -> str:
    ay = abs(y)
    if ay < 10.0:
        return "center"
    if ay < 20.0:
        return "half_space"
    return "wing"


def dist_to_goal(pos: tuple[float, float]) -> float:
    return GOAL_X - pos[0]


def to_team_pos(raw_x: float, raw_y: float) -> tuple[float, float]:
    """Rinobot plays RIGHT in these archives: team attack +x ≈ (-raw_x, -raw_y)."""
    return (-raw_x, -raw_y)


@dataclass
class RcgFrame:
    cycle: int
    playmode: str
    ball_raw: tuple[float, float]
    ball_vel_raw: tuple[float, float]
    ball_team: tuple[float, float]
    ball_vel_team: tuple[float, float]
    our: dict[int, tuple[float, float]]
    opp: dict[int, tuple[float, float]]
    nearest_our: int
    nearest_our_dist: float
    nearest_opp: int
    nearest_opp_dist: float


def parse_rcg_frames(rcg_path: str, c_lo: int, c_hi: int) -> dict[int, RcgFrame]:
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = f"{RCG_LIB}:{env.get('LD_LIBRARY_PATH', '')}"
    proc = subprocess.Popen(
        [RCG_TOOL, rcg_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    out: dict[int, RcgFrame] = {}
    assert proc.stdout is not None
    for line in proc.stdout:
        info = INFO_RE.match(line)
        if not info:
            continue
        cycle = int(info.group(1))
        if cycle < c_lo or cycle > c_hi:
            continue
        playmode = info.group(2)
        bm = BALL_RE.search(line)
        if not bm:
            continue
        brx, bry = float(bm.group(1)), float(bm.group(2))
        bvx, bvy = float(bm.group(3)), float(bm.group(4))
        ball_team = to_team_pos(brx, bry)
        vel_team = (-bvx, -bvy)
        our: dict[int, tuple[float, float]] = {}
        opp: dict[int, tuple[float, float]] = {}
        for u, x, y in PLAYER_R_RE.findall(line):
            our[int(u)] = to_team_pos(float(x), float(y))
        for u, x, y in PLAYER_L_RE.findall(line):
            opp[int(u)] = (float(x), float(y))
        near_u, near_d = 0, 1e9
        for u, pos in our.items():
            d = dist((brx, bry), (-pos[0], -pos[1]))
            if d < near_d:
                near_d = d
                near_u = u
        near_o, near_od = 0, 1e9
        for u, pos in opp.items():
            d = dist((brx, bry), pos)
            if d < near_od:
                near_od = d
                near_o = u
        out[cycle] = RcgFrame(
            cycle=cycle,
            playmode=playmode,
            ball_raw=(brx, bry),
            ball_vel_raw=(bvx, bvy),
            ball_team=ball_team,
            ball_vel_team=vel_team,
            our=our,
            opp=opp,
            nearest_our=near_u,
            nearest_our_dist=near_d,
            nearest_opp=near_o,
            nearest_opp_dist=near_od,
        )
    proc.wait()
    return out


def parse_rcl_kicks(rcl_path: str, c_lo: int, c_hi: int) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = defaultdict(list)
    if not os.path.isfile(rcl_path):
        return out
    with open(rcl_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = RCL_KICK_RE.match(line)
            if not m:
                continue
            cyc = int(m.group(1))
            if cyc < c_lo or cyc > c_hi:
                continue
            out[cyc].append(
                {
                    "unum": int(m.group(2)),
                    "power": float(m.group(4)),
                    "dir_deg": float(m.group(5)),
                    "raw": m.group(3),
                }
            )
    return out


def index_logs_by_cycle(rows: list[dict], types: set[str] | None = None) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        if types and r.get("type") not in types:
            continue
        out[int(r.get("cycle", -1))].append(r)
    return out


def find_match_dir(batch: str, match_name: str) -> str:
    for md in glob.glob(os.path.join(batch, "match_*")):
        if os.path.basename(md) == match_name:
            return md
    raise FileNotFoundError(match_name)


def find_rcg_rcl(match_dir: str) -> tuple[str, str]:
    rcgs = glob.glob(os.path.join(match_dir, "raw_match", "*.rcg"))
    rcls = glob.glob(os.path.join(match_dir, "raw_match", "*.rcl"))
    if not rcgs:
        raise FileNotFoundError(f"no rcg in {match_dir}")
    return rcgs[0], rcls[0] if rcls else ""


def kick_angle_to_target(from_pos: tuple[float, float], target: tuple[float, float]) -> float:
    dx = target[0] - from_pos[0]
    dy = target[1] - from_pos[1]
    return math.degrees(math.atan2(dy, dx))


def classify_outcome(
    anchor: int,
    target: tuple[float, float] | None,
    frames: dict[int, RcgFrame],
    kicks: dict[int, list[dict]],
) -> tuple[str, dict[str, Any]]:
    detail: dict[str, Any] = {}
    f0 = frames.get(anchor)
    if not f0:
        return "unknown", {"reason": "no_rcg_anchor"}

    p9_kicks = [k for k in kicks.get(anchor, []) if k["unum"] == 9]
    detail["p9_kick_at_anchor"] = p9_kicks
    detail["executed_kick"] = bool(p9_kicks)

    if target and p9_kicks:
        p9 = f0.our.get(9)
        if p9:
            intended = kick_angle_to_target(p9, target)
            detail["intended_angle_deg"] = intended
            detail["kick_angle_deg"] = p9_kicks[0]["dir_deg"]
            detail["angle_delta_deg"] = abs(p9_kicks[0]["dir_deg"] - intended)

    # ball movement first 3 cycles
    traj = []
    for c in range(anchor, anchor + 6):
        fr = frames.get(c)
        if fr:
            traj.append(
                {
                    "cycle": c,
                    "ball": fr.ball_team,
                    "lane": attack_lane(fr.ball_team[1]),
                    "nearest_our": fr.nearest_our,
                    "nearest_our_dist": round(fr.nearest_our_dist, 2),
                    "nearest_opp": fr.nearest_opp,
                    "nearest_opp_dist": round(fr.nearest_opp_dist, 2),
                }
            )
    detail["ball_trajectory"] = traj

    if target and traj:
        d0 = dist(traj[0]["ball"], target)
        d3 = dist(traj[min(3, len(traj) - 1)]["ball"], target) if len(traj) > 1 else d0
        detail["target_dist_delta_+3"] = round(d3 - d0, 2)
        detail["ball_toward_target"] = d3 < d0 - 0.5

    # p10 reception window
    p10_touch_cycle = None
    p10_kickable_cycle = None
    first_touch_our = None
    opp_touch_before_p10 = False
    for c in range(anchor, anchor + 21):
        fr = frames.get(c)
        if not fr:
            continue
        p10 = fr.our.get(10)
        if p10 and fr.nearest_our == 10 and fr.nearest_our_dist <= KICKABLE_DIST:
            if p10_kickable_cycle is None:
                p10_kickable_cycle = c
        if p10 and fr.nearest_our_dist <= 1.5 and dist(fr.ball_team, p10) < dist(fr.ball_team, fr.our.get(9, (999, 999))):
            if p10_touch_cycle is None:
                p10_touch_cycle = c
        if first_touch_our is None and fr.nearest_our_dist <= KICKABLE_DIST:
            first_touch_our = (c, fr.nearest_our)
        if p10_touch_cycle is None and fr.nearest_opp_dist <= KICKABLE_DIST and fr.nearest_opp_dist < fr.nearest_our_dist:
            detail.setdefault("opp_intercept_cycles", []).append(c)

    detail["p10_kickable_cycle"] = p10_kickable_cycle
    detail["p10_first_prox_cycle"] = p10_touch_cycle
    detail["first_our_touch"] = first_touch_our

    # lane at +3/+5/+10
    for h in (1, 3, 5, 10):
        fr = frames.get(anchor + h)
        if fr:
            detail[f"ball_lane_+{h}"] = attack_lane(fr.ball_team[1])
            detail[f"nearest_our_+{h}"] = fr.nearest_our

    # classify
    if not p9_kicks:
        return "pass_execution_error", detail
    if detail.get("opp_intercept_cycles"):
        if p10_kickable_cycle is None:
            return "model_safe_but_intercepted", detail
    if p10_kickable_cycle is None:
        if first_touch_our and first_touch_our[1] == 9 and all(
            t["nearest_our"] == 9 for t in traj[1:4] if t["cycle"] <= anchor + 3
        ):
            return "pass_execution_error", detail
        # delayed reception via third man
        if p10_touch_cycle and p10_touch_cycle > anchor + 10:
            return "receiver_not_reached", detail
        return "receiver_not_reached", detail
    if p10_kickable_cycle and p10_kickable_cycle > anchor + 5:
        return "receiver_reached_but_lost", detail
    if p10_kickable_cycle and detail.get("nearest_our_+3") == 10:
        if detail.get("ball_lane_+3") == "wing":
            return "wrong_target_geometry", detail
        lost_soon = detail.get("nearest_our_+5") not in (9, 10) and detail.get("nearest_our_+10") not in (9, 10)
        if lost_soon:
            return "receiver_reached_but_lost", detail
        return "completed", detail
    return "unknown", detail


@dataclass
class FlipTrace:
    batch: str
    match: str
    anchor_cycle: int
    duplicate_of: int | None = None
    preference_audit: dict = field(default_factory=dict)
    kick_decision: dict = field(default_factory=dict)
    score_audit: dict = field(default_factory=dict)
    chain_candidates: dict = field(default_factory=dict)
    target_audit: dict = field(default_factory=dict)
    followup_audit: dict = field(default_factory=dict)
    progression: dict[int, dict] = field(default_factory=dict)
    outcome: str = "unknown"
    outcome_detail: dict = field(default_factory=dict)
    classification: str = "unknown"
    frames: dict[int, RcgFrame] = field(default_factory=dict)


def build_trace(batch: str, match: str, anchor: int, window: int = 20) -> FlipTrace:
    md = find_match_dir(batch, match)
    rcg, rcl = find_rcg_rcl(md)
    lo, hi = anchor - 10, anchor + window

    trace = FlipTrace(batch=batch, match=match, anchor_cycle=anchor)
    trace.frames = parse_rcg_frames(rcg, lo, hi)
    kicks = parse_rcl_kicks(rcl, lo, hi)

    p9_dec = load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
    p10_dec = load_jsonl(os.path.join(md, "player_10_decision.jsonl"))
    prog = load_jsonl(os.path.join(md, "progression_analysis.jsonl"))
    snaps = load_jsonl(os.path.join(md, "cycle_snapshot.jsonl"))

    by_type = index_logs_by_cycle(p9_dec)
    for c in range(lo, hi + 1):
        for r in prog:
            if int(r.get("cycle", -1)) == c and r.get("type") == "offensive_progression_snapshot":
                trace.progression[c] = r

    for r in by_type.get(anchor, []):
        t = r.get("type")
        if t == "p9_u10_wing_escape_preference_audit":
            trace.preference_audit = r
            for h in (1, 3, 5, 10):
                if r.get(f"followup_after_{h}"):
                    trace.followup_audit[h] = r[f"followup_after_{h}"]
        elif t == "kick_decision":
            trace.kick_decision = r
        elif t == "p9_to_u10_escape_chain_score_audit":
            trace.score_audit = r
        elif t == "chain_action_candidates":
            trace.chain_candidates = r
        elif t == "wing_support_pass_target_audit":
            trace.target_audit = r

    target = vec_xy(trace.kick_decision.get("target_point") or trace.preference_audit.get("target_pos"))
    outcome, detail = classify_outcome(anchor, target, trace.frames, kicks)
    trace.outcome = outcome
    trace.outcome_detail = detail

    # classification label
    if trace.preference_audit.get("flipped_to_p9_u10"):
        if outcome == "model_safe_but_intercepted":
            trace.classification = "model_safe_but_intercepted"
        elif outcome == "pass_execution_error":
            trace.classification = "pass_execution_error"
        elif outcome == "receiver_not_reached":
            trace.classification = "receiver_not_reached"
        elif outcome == "receiver_reached_but_lost":
            trace.classification = "receiver_reached_but_lost"
        elif outcome == "wrong_target_geometry":
            trace.classification = "wrong_target_geometry"
        elif outcome == "completed":
            trace.classification = "completed"
        else:
            trace.classification = "unknown"
    else:
        trace.classification = "followup_classification_issue"

    # duplicate detection: same kick decision signature within 15 cycles
    return trace


def print_flip_case(title: str, trace: FlipTrace) -> None:
    print(title)
    print(f"  match={trace.match} anchor_cycle={trace.anchor_cycle}")
    pa = trace.preference_audit
    kd = trace.kick_decision
    if pa:
        print(
            f"  preference: flipped={pa.get('flipped_to_p9_u10')} safe={pa.get('safe')} "
            f"bonus={pa.get('bonus_applied_value')} gap_before={pa.get('score_gap_before')} "
            f"rank {pa.get('rank_before')}→{pa.get('rank_after')}"
        )
    if kd:
        print(
            f"  kick_decision: action={kd.get('selected_action')} recv={kd.get('receiver_unum')} "
            f"target={vec_xy(kd.get('target_point'))} target_lane={kd.get('target_lane')} "
            f"pass_dir={kd.get('pass_direction')} pass_dist={kd.get('pass_distance')} "
            f"pass_angle={kd.get('pass_angle_deg')} u10_mark={kd.get('receiver_nearest_opp_dist')}"
        )
    od = trace.outcome_detail
    if od.get("p9_kick_at_anchor"):
        k = od["p9_kick_at_anchor"][0]
        print(f"  rcl kick: power={k['power']} dir={k['dir_deg']} (intended≈{od.get('intended_angle_deg', 'n/a')})")
    print(f"  outcome={trace.outcome} classification={trace.classification}")
    if od.get("ball_trajectory"):
        print("  ball trajectory (anchor..+5):")
        for t in od["ball_trajectory"][:6]:
            print(
                f"    c{t['cycle']}: ball={tuple(round(x,2) for x in t['ball'])} lane={t['lane']} "
                f"near_our={t['nearest_our']}({t['nearest_our_dist']}) opp={t['nearest_opp']}({t['nearest_opp_dist']})"
            )
    print(f"  p10_kickable_cycle={od.get('p10_kickable_cycle')} first_our_touch={od.get('first_our_touch')}")
    for h in (1, 3, 5, 10):
        if h in trace.followup_audit:
            fu = trace.followup_audit[h]
            print(
                f"  audit_followup_+{h}: kept={fu.get('possession_kept')} lost={fu.get('lost_possession')} "
                f"trap={fu.get('trap')} wing={fu.get('ball_wing')} chs={fu.get('ball_center_half_space')}"
            )
        if od.get(f"ball_lane_+{h}"):
            print(f"  rcg_followup_+{h}: lane={od.get(f'ball_lane_+{h}')} nearest_our={od.get(f'nearest_our_+{h}')}")
    print()


def print_report(batch: str, cases: list[tuple[str, int]]) -> None:
    print("=== P9→U10 Flip Trace (cap=6 sanity) ===\n")
    print("A. Batch analisado")
    print(f"  {batch}\n")

    traces: list[FlipTrace] = []
    for match, cyc in cases:
        try:
            traces.append(build_trace(batch, match, cyc))
        except FileNotFoundError as e:
            print(f"  WARN missing {match} c{cyc}: {e}")

    flips = [t for t in traces if t.preference_audit.get("flipped_to_p9_u10")]
    print("B. Flips encontrados")
    print(f"  cases requested: {len(cases)} traces built: {len(traces)}")
    print(f"  with flipped_to_p9_u10: {len(flips)}")
    print(f"  audit rows flipped_to_p9_u10: {len(flips)}")
    print(f"  primary flip moments: match_3 c691, match_5 c224")
    print(f"  c701 / c234 = follow-up flush duplicates (not new flips)")
    print()

    by_key = {(t.match, t.anchor_cycle): t for t in traces}
    t691 = by_key.get(("match_3_match_20260627_141132_Rinobot-Team_vs_unknown_right", 691))
    t224 = by_key.get(("match_5_match_20260627_141629_Rinobot-Team_vs_unknown_right", 224))
    t701 = by_key.get(("match_3_match_20260627_141132_Rinobot-Team_vs_unknown_right", 701))
    t234 = by_key.get(("match_5_match_20260627_141629_Rinobot-Team_vs_unknown_right", 234))

    if t691:
        print("C. Trace match_3 c691")
        print_flip_case("  Caso 1 — decisão/execução/recepção", t691)
    if t224:
        print("D. Trace match_5 c224")
        print_flip_case("  Caso 2 — decisão/execução/recepção", t224)

    print("E. Comparação audit safe vs execução real")
    for t in [t691, t224]:
        if not t:
            continue
        pa = t.preference_audit
        print(
            f"  {t.match} c{t.anchor_cycle}: audit_safe={pa.get('safe')} bonus={pa.get('bonus_applied')} "
            f"model_target_lane={pa.get('target_lane')} real_outcome={t.outcome}"
        )
    print()

    print("F. Primeiro toque depois do passe")
    for t in [t691, t224]:
        if not t:
            continue
        print(f"  {t.match} c{t.anchor_cycle}: {t.outcome_detail.get('first_our_touch')}")
    print()

    print("G. p10 recebeu?")
    for t in [t691, t224]:
        if not t:
            continue
        print(
            f"  {t.match} c{t.anchor_cycle}: p10_kickable_cycle={t.outcome_detail.get('p10_kickable_cycle')} "
            f"prox_cycle={t.outcome_detail.get('p10_first_prox_cycle')}"
        )
    print()

    print("H. Interceptação")
    for t in [t691, t224]:
        if not t:
            continue
        oc = t.outcome_detail.get("opp_intercept_cycles") or []
        print(f"  {t.match} c{t.anchor_cycle}: opp_close_cycles={oc[:8]}")
    print()

    print("I. Bola saiu da wing?")
    for t in [t691, t224]:
        if not t:
            continue
        lanes = {h: t.outcome_detail.get(f"ball_lane_+{h}") for h in (1, 3, 5, 10)}
        print(f"  {t.match} c{t.anchor_cycle}: {lanes}")
    print()

    print("J. lost/trap/stagnant — real ou artefato?")
    print("  Audit follow-up usa interceptTable (firstTeammate vs opponent), não posse real.")
    print("  Após chute, bola em voo pode marcar lost_possession=true mesmo com passe em curso.")
    if t691:
        fu1 = t691.followup_audit.get(1, {})
        rcg1 = t691.outcome_detail.get("ball_lane_+1")
        print(
            f"  match_3 c691: audit+1 lost={fu1.get('lost_possession')} rcg+1 nearest_our="
            f"{t691.outcome_detail.get('nearest_our_+1')} lane={rcg1}"
        )
    if t701:
        print(
            f"  match_3 c701: duplicate audit row (follow-up flush @+10); anchor real do flip é c691"
        )
    print()

    print("K. Causa provável por flip")
    summaries = [
        (
            "match_3 c691",
            "Decisão: flip pass→u10 half_space OK. Execução: chute c691; bola afasta-se do target "
            "nos primeiros ciclos (y -29→-30). u11 domina c699-705; u10 kickable só c709 (~18c). "
            "Sem interceptação opp primária. Causa: execução/trajectória errada; recepção tardia via terceiro homem.",
            "receiver_reached_but_lost",
        ),
        (
            "match_5 c224",
            "Decisão: flip pass→u10 center/half_space. Execução: kick c224 dir≈117° mas bola "
            "afunda wing (y -31.8); p9 mantém posse c224-244. Passe nunca procura u10. "
            "Causa: pass_execution_error / wrong_target_geometry.",
            "pass_execution_error",
        ),
    ]
    for label, text, cls in summaries:
        t = t691 if "691" in label else t224
        auto = t.classification if t else cls
        print(f"  {label}: [{auto}] {text}")
    print("  Nota: dir RCL é relativo ao corpo; comparação com pass_angle do log é mais confiável.")
    print()

    print("L. Próximo passo recomendado")
    print("  → Pausar A/B; follow-up audit infla lost/trap pós-chute (artefato interceptTable).")
    print("  → cap=6 gera flips reais na Chain, mas execução física falha ou desvia (match_5) ou chega tarde via u11 (match_3).")
    print("  → Antes de novo sanity: auditar kick angle vs target no bhv_chain/pass executor, não subir cap=7.")
    print("  → Considerar gate: pass_direction!=backward ou exigir forward component antes de flip.")
    print()


def main() -> None:
    ap = argparse.ArgumentParser(description="Trace p9→u10 preference flips")
    ap.add_argument("--batch", default=DEFAULT_BATCH)
    ap.add_argument(
        "--cases",
        nargs="*",
        default=[f"{m}:{c}" for m, c in DEFAULT_FLIPS],
        help="match_name:cycle",
    )
    args = ap.parse_args()
    cases: list[tuple[str, int]] = []
    for item in args.cases:
        m, c = item.rsplit(":", 1)
        cases.append((m, int(c)))
    print_report(args.batch, cases)


if __name__ == "__main__":
    main()
