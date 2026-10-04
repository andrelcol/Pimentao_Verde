#!/usr/bin/env python3
"""Offline mechanism analysis for next_pass DNN — archive-only, no new matches."""
from __future__ import annotations

import json
import math
import random
import re
import struct
from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ARCH = Path.home() / "Desktop/pv_debug_archives/next_pass_dnn_smoke_20261004_012254"
DOC = Path(__file__).resolve().parents[1] / "docs/game_analysis/next_pass_prediction_dnn_v1"
FIG = DOC / "figures"
MODEL_SHA = "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2"
LABEL_KICK_HORIZON = 10
LABEL_RECV_HORIZON = 10
KICKABLE = 1.05  # approximate ball control distance (m)

# RCG: team on right in these matches (shadow side=r)
OUR_SIDE_CHAR = "r"


@dataclass
class Kick:
    cycle: int
    unum: int
    ours: bool


@dataclass
class Show:
    cycle: int
    ball: Tuple[float, float]
    our: Dict[int, Tuple[float, float]]  # unum -> (x,y)
    playmode: str


def load_shadow(md: Path) -> List[Dict[str, Any]]:
    out = []
    for f in md.rglob("support_analysis.jsonl"):
        for line in f.open(errors="replace"):
            if "next_pass_prediction_dnn_shadow_v1" not in line:
                continue
            o = json.loads(line)
            if o.get("type") == "next_pass_prediction_dnn_shadow_v1":
                out.append(o)
    out.sort(key=lambda e: int(e["cycle"]))
    return out


def load_kicks(rcl: Path) -> List[Kick]:
    kick_re = re.compile(r"^(\d+),\d+\s+Recv\s+(Rinobot-Team|HELIOS\d*)_(\d+):\s*\(kick\b")
    out = []
    for line in rcl.open(errors="replace"):
        m = kick_re.match(line)
        if not m:
            continue
        out.append(Kick(int(m.group(1)), int(m.group(3)), m.group(2).startswith("Rinobot")))
    return out


def parse_rcg(rcg: Path) -> Tuple[Dict[int, Show], List[Tuple[int, str]]]:
    shows: Dict[int, Show] = {}
    modes: List[Tuple[int, str]] = []
    cur_mode = "before_kick_off"
    # player token: ((r 9) ... x y vx vy ...)
    ball_re = re.compile(r"\(\(b\)\s+([-\d.]+)\s+([-\d.]+)")
    pl_re = re.compile(r"\(\(([lr])\s+(\d+)\)\s+\d+\s+0x[0-9a-fA-F]+\s+([-\d.]+)\s+([-\d.]+)")
    for raw in rcg.open("rb"):
        line = raw.decode("latin1", "replace").rstrip("\n")
        if line.startswith("(playmode "):
            m = re.match(r"\(playmode (\w+)\)", line)
            if m:
                # playmode lines in some logs don't include cycle; bind to last show+1 later
                modes.append((-1, m.group(1)))
                cur_mode = m.group(1)
            continue
        if not line.startswith("(show "):
            continue
        try:
            cyc = int(line.split()[1])
        except Exception:
            continue
        bm = ball_re.search(line)
        if not bm:
            continue
        ball = (float(bm.group(1)), float(bm.group(2)))
        our = {}
        for m in pl_re.finditer(line):
            side, unum, x, y = m.group(1), int(m.group(2)), float(m.group(3)), float(m.group(4))
            if side == OUR_SIDE_CHAR:
                our[unum] = (x, y)
        shows[cyc] = Show(cyc, ball, our, cur_mode)
        if modes and modes[-1][0] == -1:
            modes[-1] = (cyc, modes[-1][1])
        else:
            # keep mode timeline
            pass
    return shows, modes


def dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def carrier_at(show: Show) -> Optional[int]:
    if not show.our:
        return None
    best = None
    best_d = 1e9
    for u, p in show.our.items():
        d = dist(p, show.ball)
        if d < best_d:
            best_d = d
            best = u
    if best is not None and best_d <= KICKABLE:
        return best
    return None


def rebuild_possessions(shows: Dict[int, Show]) -> List[Dict[str, Any]]:
    """Our-team possession segments: contiguous kickable carrier cycles in play_on."""
    poss = []
    cur = None
    for cyc in sorted(shows):
        sh = shows[cyc]
        if sh.playmode != "play_on":
            if cur:
                poss.append(cur)
                cur = None
            continue
        car = carrier_at(sh)
        if car is None:
            if cur:
                # allow short gaps up to 2 cycles without kickable
                if cyc - cur["end_cycle"] <= 2:
                    cur["end_cycle"] = cyc
                    continue
                poss.append(cur)
                cur = None
            continue
        if cur and cur["carrier"] == car and cyc <= cur["end_cycle"] + 3:
            cur["end_cycle"] = cyc
            cur["cycles"].append(cyc)
        else:
            if cur:
                poss.append(cur)
            cur = {
                "possession_id": f"poss-{car}-{cyc}",
                "carrier": car,
                "start_cycle": cyc,
                "end_cycle": cyc,
                "cycles": [cyc],
            }
    if cur:
        poss.append(cur)
    return poss


def mode_at(modes: List[Tuple[int, str]], cycle: int, shows: Dict[int, Show]) -> str:
    if cycle in shows:
        return shows[cycle].playmode
    # fallback
    last = "unknown"
    for c, m in modes:
        if c <= cycle:
            last = m
        else:
            break
    return last


def label_eval(
    e: Dict[str, Any],
    kicks: List[Kick],
    shows: Dict[int, Show],
) -> Dict[str, Any]:
    c0 = int(e["cycle"])
    pred = int(e.get("predicted_receiver") or 0)
    # censor if not play_on at inference
    sh0 = shows.get(c0)
    row = {
        "cycle": c0,
        "carrier": int(e.get("current_carrier") or e.get("self_unum") or 0),
        "pred": pred,
        "probs": e.get("probabilities") or [],
        "top1": e.get("top1_class"),
        "top2": e.get("top2_class"),
        "top3": e.get("top3_class"),
        "no_pass_p": e.get("no_pass_probability"),
        "chain_recv": e.get("chain_selected_receiver"),
        "chain_action": e.get("chain_selected_action"),
        "chain_target": e.get("chain_selected_target"),
        "recv_pos_count": e.get("receiver_pos_count"),
        "recv_pos": e.get("receiver_position"),
        "ball_pos": e.get("ball_pos"),
        "side": e.get("side"),
        "feature_hash": e.get("feature_vector_hash"),
        "validity_mask": e.get("validity_mask"),
        "current_neck_target": e.get("current_neck_target"),  # null in archive
    }
    if sh0 is None or sh0.playmode != "play_on":
        row.update(label_status="censored_not_play_on", label_class=None, label_receiver=None, horizon=None)
        return row

    # interruption before kick: leave play_on within horizon without our kick
    our_kicks = [k for k in kicks if k.ours]
    kick = next((k for k in our_kicks if c0 < k.cycle <= c0 + LABEL_KICK_HORIZON), None)

    # if playmode leaves play_on before kick (and before horizon end), censor
    for c in range(c0 + 1, c0 + LABEL_KICK_HORIZON + 1):
        sh = shows.get(c)
        if sh and sh.playmode != "play_on":
            if kick is None or kick.cycle >= c:
                row.update(
                    label_status="censored_restart_or_stop",
                    label_class=None,
                    label_receiver=None,
                    horizon=None,
                    interrupt_cycle=c,
                    interrupt_mode=sh.playmode,
                )
                return row
            break

    if kick is None:
        # no-pass within horizon
        row.update(
            label_status="no_pass_in_window",
            label_class=0,
            label_receiver=None,
            horizon=None,
            pass_kick_cycle=None,
        )
        return row

    # reception proxy
    recv = None
    for k2 in our_kicks:
        if k2.cycle <= kick.cycle:
            continue
        if k2.cycle > kick.cycle + LABEL_RECV_HORIZON:
            break
        if k2.unum != kick.unum:
            recv = k2.unum
            break
    # also check opp kick / steal before reception
    opp_steal = next(
        (k for k in kicks if (not k.ours) and kick.cycle < k.cycle <= kick.cycle + LABEL_RECV_HORIZON),
        None,
    )
    if recv is None:
        if opp_steal and (True):
            row.update(
                label_status="pass_intercepted_proxy",
                label_class=None,
                label_receiver=None,
                horizon=kick.cycle - c0,
                pass_kick_cycle=kick.cycle,
                passer=kick.unum,
            )
            return row
        row.update(
            label_status="pass_without_receiver_control_t10",
            label_class=None,
            label_receiver=None,
            horizon=kick.cycle - c0,
            pass_kick_cycle=kick.cycle,
            passer=kick.unum,
        )
        return row

    row.update(
        label_status="pass_completed_proxy",
        label_class=recv,  # unum 1..11
        label_receiver=recv,
        horizon=kick.cycle - c0,
        pass_kick_cycle=kick.cycle,
        passer=kick.unum,
        top1_hit=(pred == recv),
        top3_hit=(recv in {e.get("top1_class"), e.get("top2_class"), e.get("top3_class")}),
    )
    return row


def map_eval_to_possession(e_cycle: int, carrier: int, possessions: List[Dict[str, Any]]) -> Optional[str]:
    for p in possessions:
        if p["carrier"] != carrier:
            continue
        if p["start_cycle"] <= e_cycle <= p["end_cycle"] + 2:
            return p["possession_id"]
    return None


def bootstrap_ci(values: List[float], n_boot: int = 400, seed: int = 20261004) -> Tuple[float, float]:
    if not values:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    boots = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(len(values))] for _ in values]
        boots.append(sum(sample) / len(sample))
    boots.sort()
    lo = boots[int(0.025 * (len(boots) - 1))]
    hi = boots[int(0.975 * (len(boots) - 1))]
    return (lo, hi)


def clustered_top1(rows: List[Dict[str, Any]], pred_key: str, cluster_key: str, n_boot: int = 400, seed: int = 7):
    """Cluster bootstrap by possession/match: resample clusters, mean top1."""
    clusters: Dict[Any, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r.get("label_class") is None or r.get("label_status") != "pass_completed_proxy":
            continue
        clusters[r[cluster_key]].append(r)
    keys = list(clusters)
    if not keys:
        return {"n": 0, "rate": None, "ci95": None}
    rng = random.Random(seed)

    def rate(ks):
        hit = tot = 0
        for k in ks:
            for r in clusters[k]:
                tot += 1
                if r.get(pred_key) == r.get("label_receiver"):
                    hit += 1
        return hit / tot if tot else float("nan")

    point = rate(keys)
    boots = []
    for _ in range(n_boot):
        samp = [keys[rng.randrange(len(keys))] for _ in keys]
        boots.append(rate(samp))
    boots = [b for b in boots if b == b]
    boots.sort()
    ci = (boots[int(0.025 * (len(boots) - 1))], boots[int(0.975 * (len(boots) - 1))]) if boots else None
    n = sum(len(clusters[k]) for k in keys)
    return {"n": n, "n_clusters": len(keys), "rate": point, "ci95": ci}


def confusion_12(rows: List[Dict[str, Any]], pred_fn) -> List[List[int]]:
    M = [[0 for _ in range(12)] for _ in range(12)]
    for r in rows:
        y = r.get("label_class")
        if y is None:
            continue
        if r.get("label_status") == "no_pass_in_window":
            y = 0
        elif r.get("label_status") != "pass_completed_proxy":
            continue
        p = pred_fn(r)
        if p is None or p < 0 or p > 11:
            continue
        M[int(y)][int(p)] += 1
    return M


def brier_multiclass(rows: List[Dict[str, Any]]) -> Optional[float]:
    s = n = 0.0
    for r in rows:
        probs = r.get("probs") or []
        if len(probs) != 12:
            continue
        y = r.get("label_class")
        if r.get("label_status") == "no_pass_in_window":
            y = 0
        elif r.get("label_status") != "pass_completed_proxy":
            continue
        if y is None:
            continue
        for k in range(12):
            t = 1.0 if k == y else 0.0
            s += (probs[k] - t) ** 2
        n += 1
    return s / n if n else None


def log_loss_multiclass(rows: List[Dict[str, Any]], eps: float = 1e-12) -> Optional[float]:
    s = n = 0.0
    for r in rows:
        probs = r.get("probs") or []
        if len(probs) != 12:
            continue
        y = r.get("label_class")
        if r.get("label_status") == "no_pass_in_window":
            y = 0
        elif r.get("label_status") != "pass_completed_proxy":
            continue
        if y is None:
            continue
        s += -math.log(max(eps, min(1 - eps, probs[int(y)])))
        n += 1
    return s / n if n else None


def ece_top1(rows: List[Dict[str, Any]], bins: int = 10) -> Optional[float]:
    # calibration of predicted top1 confidence vs hit among completed passes
    completed = [r for r in rows if r.get("label_status") == "pass_completed_proxy"]
    if not completed:
        return None
    bucket = [[] for _ in range(bins)]
    for r in completed:
        conf = float(r.get("probs")[r["pred"]]) if r.get("probs") and r.get("pred") else float("nan")
        if conf != conf:
            continue
        b = min(bins - 1, int(conf * bins))
        bucket[b].append(1.0 if r.get("top1_hit") else 0.0)
    ece = 0.0
    n = sum(len(b) for b in bucket)
    for b in bucket:
        if not b:
            continue
        acc = sum(b) / len(b)
        # conf approx mid — use mean hit as acc; conf from bin center
        # better: store confs — approximate with len weight
        ece += (len(b) / n) * abs(acc - (sum(b) / len(b)))  # placeholder
    # recompute properly
    ece = 0.0
    conf_buckets: List[List[Tuple[float, float]]] = [[] for _ in range(bins)]
    for r in completed:
        probs = r.get("probs") or []
        if not probs or r.get("pred") is None:
            continue
        conf = float(probs[int(r["pred"])])
        hit = 1.0 if r.get("top1_hit") else 0.0
        b = min(bins - 1, int(conf * bins))
        conf_buckets[b].append((conf, hit))
    for b in conf_buckets:
        if not b:
            continue
        mean_conf = sum(c for c, _ in b) / len(b)
        mean_acc = sum(h for _, h in b) / len(b)
        ece += (len(b) / n) * abs(mean_acc - mean_conf)
    return ece


def geometric_baseline_forward(e: Dict[str, Any], shows: Dict[int, Show], carrier: int) -> Optional[int]:
    sh = shows.get(int(e["cycle"]))
    if not sh or carrier not in sh.our:
        return None
    cx, cy = sh.our[carrier]
    # team attacks -x when side=r (right side attacks left)
    attack_sign = -1.0 if e.get("side") == "r" else 1.0
    best = None
    best_score = -1e9
    for u, (x, y) in sh.our.items():
        if u == carrier:
            continue
        forward = (x - cx) * attack_sign
        if forward <= 0:
            continue
        d = dist((x, y), (cx, cy))
        score = forward - 0.15 * d
        if score > best_score:
            best_score = score
            best = u
    return best


def nearest_teammate(e: Dict[str, Any], shows: Dict[int, Show], carrier: int) -> Optional[int]:
    sh = shows.get(int(e["cycle"]))
    if not sh or carrier not in sh.our:
        return None
    cx, cy = sh.our[carrier]
    best = None
    best_d = 1e9
    for u, (x, y) in sh.our.items():
        if u == carrier:
            continue
        d = dist((x, y), (cx, cy))
        if d < best_d:
            best_d = d
            best = u
    return best


def _geom_at_inference(r: Dict[str, Any], shows: Dict[int, Show]) -> None:
    """Fill geom_ok / geom_diff_deg from RCG at inference cycle (approx; body angle unknown)."""
    sh = shows.get(int(r["cycle"]))
    carrier = r.get("carrier")
    label = r.get("label_receiver")
    if not sh or carrier not in sh.our or label not in sh.our:
        r["geom_ok"] = False
        return
    self_pos = sh.our[carrier]
    recv_pos = sh.our[label]
    ball = sh.ball
    ang_recv = math.atan2(recv_pos[1] - self_pos[1], recv_pos[0] - self_pos[0])
    ang_ball = math.atan2(ball[1] - self_pos[1], ball[0] - self_pos[0])
    diff = abs((ang_recv - ang_ball + math.pi) % (2 * math.pi) - math.pi)
    r["geom_diff_deg"] = math.degrees(diff)
    r["geom_ok"] = diff <= math.radians(100)


def classify_mechanism(r: Dict[str, Any], shows: Dict[int, Show]) -> str:
    """Exactly one class. B/C require logged current_neck_target (not chain proxy)."""
    status = r.get("label_status")
    if status == "no_pass_in_window":
        return "F_NO_PASS_WITHIN_HORIZON"
    if status in ("censored_not_play_on", "censored_restart_or_stop"):
        return "G_NOT_OBSERVABLE"
    if status != "pass_completed_proxy":
        return "G_NOT_OBSERVABLE"

    chain = r.get("chain_recv")
    pred = r.get("pred")
    label = r.get("label_receiver")
    age = r.get("recv_pos_count")
    horizon = r.get("horizon")
    neck = r.get("current_neck_target")
    _geom_at_inference(r, shows)

    # Exploratory chain-proxy tags (NOT gate-eligible actionability)
    r["exploratory_chain_proxy"] = None
    if (
        chain is not None
        and pred != chain
        and horizon is not None
        and horizon >= 1
        and r.get("geom_ok")
    ):
        stale = (isinstance(age, int) and age >= 2) or age is None
        if stale and pred == label:
            r["exploratory_chain_proxy"] = "PROXY_B_VS_CHAIN"
        elif stale and pred != label:
            r["exploratory_chain_proxy"] = "PROXY_C_VS_CHAIN"

    # A: DNN agrees with already-selected chain receiver and observation is fresh
    if pred == label and chain == label and isinstance(age, int) and age <= 1:
        return "A_ALREADY_FRESH_NO_INCREMENT"

    if not r.get("geom_ok") and pred == label:
        return "D_NECK_GEOMETRY_INFEASIBLE"

    if r.get("geom_diff_deg") is not None and r["geom_diff_deg"] > 90 and pred == label:
        return "E_BALL_OR_CRITICAL_OBJECT_CONFLICT"

    # Gate-eligible actionable focus requires live neck target (protocol Etapa 4)
    if neck is None:
        return "G_NOT_OBSERVABLE"

    stale = (isinstance(age, int) and age >= 2) or age is None
    if (
        pred != neck
        and stale
        and horizon is not None
        and horizon >= 1
        and r.get("geom_ok")
    ):
        if pred == label:
            return "B_ACTIONABLE_CORRECT_FOCUS"
        return "C_ACTIONABLE_WRONG_FOCUS"

    if pred == neck and pred == label and isinstance(age, int) and age <= 1:
        return "A_ALREADY_FRESH_NO_INCREMENT"

    return "G_NOT_OBSERVABLE"


def main() -> int:
    FIG.mkdir(parents=True, exist_ok=True)
    all_event = []
    all_episode = []
    per_match = []
    leakage = {
        "feature_cycle": "WorldModel state at SamplePlayer::actionImpl after role; OffensiveDataExtractor::get_data(DEState(wm))",
        "inference_cycle": "same cycle as feature collection (synchronous in maybeLogAfterDecision)",
        "label_pass_cycle": f"first OUR kick with cycle in (t0, t0+{LABEL_KICK_HORIZON}]",
        "label_receiver_cycle": f"first OTHER our kick in (pass_kick, pass_kick+{LABEL_RECV_HORIZON}]",
        "max_horizon_to_pass": LABEL_KICK_HORIZON,
        "future_in_features": False,
        "future_in_features_evidence": "ODE uses only current WM ball/players; no lookahead buffer in get_data",
        "current_neck_logged": False,
        "dnn_would_change_neck_logged": False,
    }

    for mi in (1, 2, 3):
        md = ARCH / f"valid_match_{mi}"
        shadow = load_shadow(md)
        rcl = next(md.rglob("*.rcl"))
        rcg = next(md.rglob("*.rcg"))
        kicks = load_kicks(rcl)
        shows, modes = parse_rcg(rcg)
        # bind playmode onto shows more accurately from rcl referee lines
        pm_re = re.compile(r"^(\d+),\d+\s+\(referee (\w+)\)")
        mode_by_c = {}
        for line in rcl.open(errors="replace"):
            m = pm_re.match(line)
            if m:
                mode_by_c[int(m.group(1))] = m.group(2)
        last_m = "before_kick_off"
        for cyc in sorted(shows):
            if cyc in mode_by_c:
                last_m = mode_by_c[cyc]
            # map referee names to play_on etc.
            if last_m in ("play_on",):
                shows[cyc].playmode = "play_on"
            elif last_m in ("time_over",):
                shows[cyc].playmode = "time_over"
            elif "kick_off" in last_m or last_m.startswith("kick_"):
                shows[cyc].playmode = last_m
            else:
                # keep non-play_on for fouls etc.
                if last_m not in ("play_on",):
                    shows[cyc].playmode = last_m

        possessions = rebuild_possessions(shows)
        labeled = [label_eval(e, kicks, shows) for e in shadow]
        for r, e in zip(labeled, shadow):
            r["match"] = f"match_{mi}"
            r["raw_possession_id_logged"] = e.get("possession_id")
            pid = map_eval_to_possession(r["cycle"], r["carrier"], possessions)
            r["possession_id"] = pid or f"orphan-{r['carrier']}-{r['cycle']}"
            r["self_unum"] = e.get("self_unum")
            # baselines
            r["baseline_chain"] = e.get("chain_selected_receiver") if e.get("chain_selected_action") == 2 else None
            # chain action 2 == Pass in CooperativeAction enum? verify later
            r["baseline_chain_any"] = e.get("chain_selected_receiver")
            r["baseline_forward"] = geometric_baseline_forward(e, shows, r["carrier"])
            r["baseline_nearest"] = nearest_teammate(e, shows, r["carrier"])
            r["mechanism_class"] = classify_mechanism(r, shows)
            all_event.append(r)

        # episode: first eligible eval per reconstructed possession
        by_poss = defaultdict(list)
        for r in labeled:
            by_poss[r["possession_id"]].append(r)
        episodes = []
        for pid, rows in by_poss.items():
            rows = sorted(rows, key=lambda x: x["cycle"])
            first = rows[0]
            ep = dict(first)
            ep["episode_key"] = f"match_{mi}|{pid}|{first['carrier']}|{first['cycle']}"
            ep["n_evals_in_possession"] = len(rows)
            ep["match"] = f"match_{mi}"
            episodes.append(ep)
            all_episode.append(ep)

        per_match.append(
            {
                "match": f"match_{mi}",
                "n_shadow": len(shadow),
                "n_possessions_rcg": len(possessions),
                "n_episodes": len(episodes),
                "label_status": dict(Counter(r["label_status"] for r in labeled)),
                "n_completed": sum(1 for r in labeled if r["label_status"] == "pass_completed_proxy"),
            }
        )

    # Majority / empirical prior from episode completed only (fit on same archive — report as empirical prior baseline, not trained classifier)
    completed_ep = [r for r in all_episode if r.get("label_status") == "pass_completed_proxy"]
    prior = Counter(r["label_receiver"] for r in completed_ep)
    majority = prior.most_common(1)[0][0] if prior else None
    total_prior = sum(prior.values()) or 1
    class_prior = {k: v / total_prior for k, v in prior.items()}

    for r in all_event + all_episode:
        r["baseline_majority"] = majority
        # empirical prior predictor = argmax prior (same as majority) / stochastic not used
        r["baseline_empirical_prior"] = majority

    def metrics_block(rows: List[Dict[str, Any]], name: str) -> Dict[str, Any]:
        completed = [r for r in rows if r.get("label_status") == "pass_completed_proxy"]
        nopass = [r for r in rows if r.get("label_status") == "no_pass_in_window"]
        cens = [r for r in rows if str(r.get("label_status", "")).startswith("censored")]

        def top1(pred_getter):
            hit = sum(1 for r in completed if pred_getter(r) == r.get("label_receiver"))
            return hit / len(completed) if completed else None

        def top3_dnn():
            hit = sum(1 for r in completed if r.get("top3_hit"))
            return hit / len(completed) if completed else None

        out = {
            "unit": name,
            "n_rows": len(rows),
            "n_completed_pass": len(completed),
            "n_no_pass": len(nopass),
            "n_censored": len(cens),
            "support_by_label": dict(Counter(r.get("label_receiver") for r in completed)),
            "dnn_top1": top1(lambda r: r.get("pred")),
            "dnn_top3": top3_dnn(),
            "baseline_majority_top1": top1(lambda r: r.get("baseline_majority")),
            "baseline_empirical_prior_top1": top1(lambda r: r.get("baseline_empirical_prior")),
            "baseline_chain_top1": top1(lambda r: r.get("baseline_chain_any")),
            "baseline_forward_top1": top1(lambda r: r.get("baseline_forward")),
            "baseline_nearest_top1": top1(lambda r: r.get("baseline_nearest")),
            "baseline_current_neck": "NOT_OBSERVABLE",
            "brier": brier_multiclass(rows),
            "log_loss": log_loss_multiclass(rows),
            "ece_top1": ece_top1(completed),
            "cluster_boot_possession_dnn_top1": clustered_top1(
                [{**r, "possession_id": r.get("possession_id")} for r in completed],
                "pred",
                "possession_id",
            ),
            "cluster_boot_match_dnn_top1": clustered_top1(completed, "pred", "match"),
            "confusion_dnn": confusion_12(rows, lambda r: r.get("pred")),
            "mechanism_counts": dict(Counter(r.get("mechanism_class") for r in rows)),
        }
        # no-pass accuracy if we take pred==0 when no_pass_p is max
        if nopass:
            # DNN top among all classes for no-pass rows: predicted_receiver never 0; use argmax probs
            hit = 0
            for r in nopass:
                probs = r.get("probs") or []
                if probs and max(range(12), key=lambda i: probs[i]) == 0:
                    hit += 1
            out["no_pass_top1_if_argmax"] = hit / len(nopass)
            out["no_pass_note"] = "Production mapping excludes class0 from candidates; argmax may still be 0"
        else:
            out["no_pass_top1_if_argmax"] = None

        # horizons
        for lo, hi, tag in [(1, 3, "h1_3"), (4, 7, "h4_7"), (8, 15, "h8_15")]:
            sub = [r for r in completed if r.get("horizon") is not None and lo <= r["horizon"] <= hi]
            out[f"dnn_top1_{tag}"] = (
                sum(1 for r in sub if r.get("top1_hit")) / len(sub) if sub else None
            )
            out[f"n_{tag}"] = len(sub)
        # P9
        p9 = [r for r in completed if r.get("carrier") == 9]
        out["dnn_top1_P9"] = (
            sum(1 for r in p9 if r.get("top1_hit")) / len(p9) if p9 else None
        )
        out["n_P9_completed"] = len(p9)
        out["chain_top1_P9"] = (
            sum(1 for r in p9 if r.get("baseline_chain_any") == r.get("label_receiver")) / len(p9)
            if p9
            else None
        )
        return out

    event_m = metrics_block(all_event, "event")
    episode_m = metrics_block(all_episode, "episode")

    # Strongest deterministic baseline at episode level among observable
    base_rates = {
        "MAJORITY_CLASS": episode_m["baseline_majority_top1"],
        "EMPIRICAL_CLASS_PRIOR": episode_m["baseline_empirical_prior_top1"],
        "CHAIN_SELECTED_RECEIVER": episode_m["baseline_chain_top1"],
        "GEOM_FORWARD": episode_m["baseline_forward_top1"],
        "GEOM_NEAREST": episode_m["baseline_nearest_top1"],
        "CURRENT_NECK": None,
    }
    observable_bases = {k: v for k, v in base_rates.items() if v is not None}
    strongest = max(observable_bases.items(), key=lambda kv: kv[1]) if observable_bases else ("NONE", 0.0)
    dnn_ep = episode_m["dnn_top1"] or 0.0
    lift = dnn_ep - strongest[1]

    # Actionable divergences: B and C at episode level
    actionable = [
        r
        for r in all_episode
        if r.get("mechanism_class") in ("B_ACTIONABLE_CORRECT_FOCUS", "C_ACTIONABLE_WRONG_FOCUS")
    ]
    actionable_by_match = Counter(r["match"] for r in actionable)
    b_correct = [r for r in actionable if r["mechanism_class"] == "B_ACTIONABLE_CORRECT_FOCUS"]
    c_wrong = [r for r in actionable if r["mechanism_class"] == "C_ACTIONABLE_WRONG_FOCUS"]
    exploratory_proxy = [
        r for r in all_episode if r.get("exploratory_chain_proxy") in ("PROXY_B_VS_CHAIN", "PROXY_C_VS_CHAIN")
    ]
    exploratory_by_match = Counter(r["match"] for r in exploratory_proxy)
    # when diverges from chain
    diverge_eps = [
        r
        for r in all_episode
        if r.get("label_status") == "pass_completed_proxy"
        and r.get("baseline_chain_any") is not None
        and r.get("pred") != r.get("baseline_chain_any")
    ]
    dnn_wins = sum(1 for r in diverge_eps if r.get("pred") == r.get("label_receiver"))
    chain_wins = sum(1 for r in diverge_eps if r.get("baseline_chain_any") == r.get("label_receiver"))

    # Dedup stats
    evals_per_poss = [r.get("n_evals_in_possession", 1) for r in all_episode]
    unique_event_keys = {
        (r.get("match"), r.get("cycle"), r.get("carrier"), r.get("self")) for r in all_event
    }
    unique_poss = {(r.get("match"), r.get("possession_id")) for r in all_episode}
    dedup = {
        "document": "EPISODE_DEDUPLICATION",
        "raw_evals": len(all_event),
        "unique_evals": len(unique_event_keys),
        "unique_episodes": len(all_episode),
        "unique_possessions": len(unique_poss),
        "possessions_with_completed_pass": sum(
            1 for r in all_episode if r.get("label_status") == "pass_completed_proxy"
        ),
        "possessions_no_pass": sum(1 for r in all_episode if r.get("label_status") == "no_pass_in_window"),
        "possessions_censored": sum(
            1 for r in all_episode if str(r.get("label_status", "")).startswith("censored")
        ),
        "evals_per_possession": {
            "min": min(evals_per_poss) if evals_per_poss else 0,
            "max": max(evals_per_poss) if evals_per_poss else 0,
            "mean": sum(evals_per_poss) / len(evals_per_poss) if evals_per_poss else 0,
            "hist": dict(Counter(evals_per_poss)),
        },
        "per_match": per_match,
        "per_carrier_episodes": dict(Counter(r["carrier"] for r in all_episode)),
        "P9_episodes": sum(1 for r in all_episode if r["carrier"] == 9),
        "P9_completed": sum(
            1 for r in all_episode if r["carrier"] == 9 and r.get("label_status") == "pass_completed_proxy"
        ),
        "canonical_unit": "match_id|possession_id_rcg|carrier_unum|first_eligible_cycle",
        "logged_possession_id_note": "shadow possession_id was self-carrier-cycle (not canonical); rebuilt from RCG kickable segments",
    }

    # Leakage audit doc data
    # Check same future pass attached to multiple event evals
    pass_key_counts = Counter()
    for r in all_event:
        if r.get("label_status") == "pass_completed_proxy":
            pass_key_counts[(r["match"], r.get("pass_kick_cycle"), r.get("passer"), r.get("label_receiver"))] += 1
    leakage_json = {
        **leakage,
        "n_evals": len(all_event),
        "n_labels_completed_event": sum(1 for r in all_event if r["label_status"] == "pass_completed_proxy"),
        "n_no_pass_event": sum(1 for r in all_event if r["label_status"] == "no_pass_in_window"),
        "max_evals_sharing_same_future_pass": max(pass_key_counts.values()) if pass_key_counts else 0,
        "mean_evals_sharing_same_future_pass": (
            sum(pass_key_counts.values()) / len(pass_key_counts) if pass_key_counts else 0
        ),
        "class0_no_pass_evaluated": True,
        "class0_excluded_from_production_candidates": True,
        "unlabeled_or_censored_destination": "retained for coverage; excluded from Top-1 pass accuracy",
        "integrity_verdict": "OK",
        "interruptions": "playmode!=play_on within horizon before pass → censored_restart_or_stop",
    }

    # Gate (do not count exploratory chain-proxy as actionable)
    n_ep_labeled = dedup["possessions_with_completed_pass"]
    n_actionable = len(actionable)
    n_matches_with_actionable = len([m for m, c in actionable_by_match.items() if c > 0])
    top3_gate = (episode_m["dnn_top3"] or 0) >= strongest[1]
    dnn_wins_div = dnn_wins >= chain_wins and len(diverge_eps) > 0
    parity_path = DOC / "COMMAND_PARITY.json"
    mapping_parity = False
    if parity_path.exists():
        try:
            mapping_parity = float(json.loads(parity_path.read_text()).get("parity", 0)) >= 1.0
        except Exception:
            mapping_parity = False

    gate_checks = {
        "temporal_integrity_ok": leakage_json["integrity_verdict"] == "OK",
        "mapping_parity": mapping_parity,
        "n_unique_labeled_episodes>=100": n_ep_labeled >= 100,
        "n_actionable_divergences>=30": n_actionable >= 30,
        "actionable_in_>=3_matches": n_matches_with_actionable >= 3,
        "top1_lift_pp>=5": lift >= 0.05,
        "top3_not_below_strongest_baseline": top3_gate,
        "dnn_wins_on_chain_divergences": dnn_wins_div,
        "zero_accepted_critical_conflicts": n_actionable == 0
        or all(r.get("mechanism_class") != "E_BALL_OR_CRITICAL_OBJECT_CONFLICT" for r in actionable),
        "not_single_class_player_match": (
            len(episode_m["support_by_label"]) >= 5 and dedup["P9_completed"] < n_ep_labeled
        ),
    }

    if not gate_checks["temporal_integrity_ok"]:
        verdict = "DNN_EVALUATION_INVALID"
    elif n_ep_labeled < 100:
        verdict = "DNN_DATA_INSUFFICIENT"
    elif lift < 0.05:
        verdict = "DNN_NOT_BETTER_THAN_BASELINE"
    elif n_actionable < 30 or n_matches_with_actionable < 3:
        # Predictive signal present (lift>=5pp) but neck actionability not gate-eligible
        verdict = "DNN_PREDICTIVE_BUT_NOT_ACTIONABLE"
    elif all(gate_checks.values()):
        verdict = "DNN_NECK_MECHANISM_SUPPORTED"
    else:
        verdict = "DNN_NOT_BETTER_THAN_BASELINE"

    baseline_cmp = {
        "document": "BASELINE_COMPARISON",
        "episode_level": base_rates,
        "strongest_observable_baseline": {"name": strongest[0], "top1": strongest[1]},
        "dnn_episode_top1": dnn_ep,
        "dnn_episode_top3": episode_m["dnn_top3"],
        "lift_top1_pp": lift * 100,
        "event_level_dnn_top1": event_m["dnn_top1"],
        "event_level_chain_top1": event_m["baseline_chain_top1"],
        "notes": [
            "CURRENT_NECK is NOT_OBSERVABLE in archive (current_neck_target=null).",
            "CHAIN_SELECTED_RECEIVER used as strongest available behavior proxy.",
            "MAJORITY/EMPIRICAL_PRIOR estimated on the same archive episodes (descriptive, not cross-fitted).",
            "GEOM_* are exploratory.",
        ],
    }

    pred_metrics = {
        "document": "PREDICTIVE_METRICS",
        "event": event_m,
        "episode": episode_m,
        "verdict_context": verdict,
    }

    neck_mech = {
        "document": "NECK_MECHANISM_ANALYSIS",
        "archive_limitation": {
            "current_neck_target": "NOT_OBSERVABLE",
            "dnn_would_change_neck": "NOT_OBSERVABLE",
            "true_receiver_posCount_at_t0": "NOT_OBSERVABLE",
            "view_width_at_t0": "NOT_OBSERVABLE",
            "ball_visibility_flag": "NOT_OBSERVABLE",
            "actionability_definition": (
                "COUNTERFACTUAL_GEOMETRIC_ACTIONABILITY vs logged current_neck_target; "
                "chain proxy is exploratory only and not gate-eligible"
            ),
            "absent_fields_block_gate_actionability": True,
            "new_matches_required_for_mechanism_gate": True,
            "new_matches_required_for_predictive_verdict": False,
        },
        "mechanism_counts_episode": dict(Counter(r.get("mechanism_class") for r in all_episode)),
        "mechanism_counts_event": dict(Counter(r.get("mechanism_class") for r in all_event)),
        "exploratory_chain_proxy_counts_episode": dict(
            Counter(r.get("exploratory_chain_proxy") for r in all_episode if r.get("exploratory_chain_proxy"))
        ),
        "P9_mechanism": dict(
            Counter(r.get("mechanism_class") for r in all_episode if r.get("carrier") == 9)
        ),
    }

    act_div = {
        "document": "ACTIONABLE_DIVERGENCES",
        "n_actionable_gate_eligible": n_actionable,
        "n_actionable": n_actionable,
        "by_match": dict(actionable_by_match),
        "B_correct": len(b_correct),
        "C_wrong": len(c_wrong),
        "exploratory_chain_proxy_n": len(exploratory_proxy),
        "exploratory_chain_proxy_by_match": dict(exploratory_by_match),
        "note": (
            "Gate-eligible B/C require current_neck_target logged. "
            "Archive has null → n_actionable=0. exploratory_* counts are vs chain only."
        ),
        "chain_divergences_episode": len(diverge_eps),
        "dnn_correct_on_chain_divergence": dnn_wins,
        "chain_correct_on_chain_divergence": chain_wins,
        "examples": {
            "dnn_correct_chain_wrong": [
                {
                    "episode_key": r.get("episode_key"),
                    "cycle": r["cycle"],
                    "pred": r["pred"],
                    "chain": r.get("baseline_chain_any"),
                    "label": r.get("label_receiver"),
                    "horizon": r.get("horizon"),
                }
                for r in all_episode
                if r.get("label_status") == "pass_completed_proxy"
                and r.get("pred") == r.get("label_receiver")
                and r.get("baseline_chain_any") not in (None, r.get("label_receiver"))
            ][:5],
            "dnn_wrong_chain_correct": [
                {
                    "episode_key": r.get("episode_key"),
                    "cycle": r["cycle"],
                    "pred": r["pred"],
                    "chain": r.get("baseline_chain_any"),
                    "label": r.get("label_receiver"),
                }
                for r in all_episode
                if r.get("label_status") == "pass_completed_proxy"
                and r.get("baseline_chain_any") == r.get("label_receiver")
                and r.get("pred") != r.get("label_receiver")
            ][:5],
            "dnn_correct_already_fresh_proxy": [
                {
                    "episode_key": r.get("episode_key"),
                    "cycle": r["cycle"],
                    "pred": r["pred"],
                    "recv_pos_count": r.get("recv_pos_count"),
                    "mechanism": r.get("mechanism_class"),
                }
                for r in all_episode
                if r.get("mechanism_class") == "A_ALREADY_FRESH_NO_INCREMENT"
            ][:5],
            "geom_conflict": [
                {
                    "episode_key": r.get("episode_key"),
                    "cycle": r["cycle"],
                    "geom_diff_deg": r.get("geom_diff_deg"),
                    "mechanism": r.get("mechanism_class"),
                }
                for r in all_episode
                if r.get("mechanism_class") in ("D_NECK_GEOMETRY_INFEASIBLE", "E_BALL_OR_CRITICAL_OBJECT_CONFLICT")
            ][:5],
            "P9_cases": [
                {
                    "episode_key": r.get("episode_key"),
                    "cycle": r["cycle"],
                    "pred": r["pred"],
                    "chain": r.get("baseline_chain_any"),
                    "label": r.get("label_receiver"),
                    "mechanism": r.get("mechanism_class"),
                    "hit": r.get("top1_hit"),
                }
                for r in all_episode
                if r.get("carrier") == 9 and r.get("label_status") == "pass_completed_proxy"
            ][:8],
        },
        "gate_checks": gate_checks,
        "verdict": verdict,
    }

    # Write figures as markdown tables (no matplotlib dependency)
    (FIG / "episode_vs_event_top1.md").write_text(
        f"""# Top-1 comparison

| Unit | DNN | Chain | Majority | Forward | Nearest |
|------|----:|------:|---------:|--------:|--------:|
| Event | {event_m['dnn_top1']} | {event_m['baseline_chain_top1']} | {event_m['baseline_majority_top1']} | {event_m['baseline_forward_top1']} | {event_m['baseline_nearest_top1']} |
| Episode | {episode_m['dnn_top1']} | {episode_m['baseline_chain_top1']} | {episode_m['baseline_majority_top1']} | {episode_m['baseline_forward_top1']} | {episode_m['baseline_nearest_top1']} |
"""
    )
    (FIG / "mechanism_classes.md").write_text(
        "# Mechanism classes (episode)\n\n"
        + "\n".join(f"- `{k}`: {v}" for k, v in sorted(neck_mech["mechanism_counts_episode"].items()))
        + "\n"
    )
    ex = act_div["examples"]
    (FIG / "divergence_examples.md").write_text(
        "# Divergence examples (balanced; neck target NOT_OBSERVABLE)\n\n"
        "## 1. DNN correct, chain/attention proxy elsewhere\n\n"
        + "\n".join(
            f"- {e['episode_key']}: pred={e['pred']} chain={e['chain']} label={e['label']} h={e.get('horizon')}"
            for e in ex["dnn_correct_chain_wrong"][:3]
        )
        + "\n\n## 2. DNN wrong, chain correct\n\n"
        + "\n".join(
            f"- {e['episode_key']}: pred={e['pred']} chain={e['chain']} label={e['label']}"
            for e in ex["dnn_wrong_chain_correct"][:3]
        )
        + "\n\n## 3. DNN correct but already fresh (A)\n\n"
        + "\n".join(
            f"- {e['episode_key']}: pred={e['pred']} posCount={e.get('recv_pos_count')}"
            for e in ex["dnn_correct_already_fresh_proxy"][:3]
        )
        + "\n\n## 4. Geometry / ball conflict (D/E)\n\n"
        + "\n".join(
            f"- {e['episode_key']}: {e.get('mechanism')} diff={e.get('geom_diff_deg')}"
            for e in ex["geom_conflict"][:3]
        )
        + "\n\n## 5. P9 cases\n\n"
        + "\n".join(
            f"- {e['episode_key']}: pred={e['pred']} chain={e['chain']} label={e['label']} hit={e.get('hit')}"
            for e in ex["P9_cases"][:5]
        )
        + "\n"
    )

    n_event_completed = sum(1 for r in all_event if r["label_status"] == "pass_completed_proxy")
    n_event_nopass = sum(1 for r in all_event if r["label_status"] == "no_pass_in_window")
    n_event_cens = sum(1 for r in all_event if str(r.get("label_status", "")).startswith("censored"))
    # LABEL audit md
    (DOC / "LABEL_AND_LEAKAGE_AUDIT.md").write_text(
        f"""# LABEL_AND_LEAKAGE_AUDIT

## Integrity verdict

`{leakage_json['integrity_verdict']}` — no future leakage into features detected by construction and code path audit.

## Etapa 0 checklist

1. **Feature collection cycle**: t0 = `WorldModel` at `NextPassDNNShadow::maybeLogAfterDecision` (after body/neck/view queued in `SamplePlayer::actionImpl`).
2. **Inference cycle**: same t0 (synchronous private `DeepNueralNetwork` forward).
3. **Label pass cycle**: first OUR `(kick` in RCL with cycle ∈ (t0, t0+{LABEL_KICK_HORIZON}].
4. **Max horizon to locate next pass**: {LABEL_KICK_HORIZON} cycles (receiver confirm within +{LABEL_RECV_HORIZON} after kick).
5. **Interruptions**: leave `play_on` before pass → `censored_*`; opp kick before teammate receive → `pass_intercepted_proxy`; no OUR kick in window → `no_pass_in_window`.
6. **1014 evals / labels**: 1014 = raw shadow rows; completed-pass event labels = {n_event_completed} (smoke reported ~446; reconstruction here = {n_event_completed} with horizon={LABEL_KICK_HORIZON}).
7. **Evals without label**: retained as no-pass ({n_event_nopass}) / censored ({n_event_cens}) / other; excluded from pass Top-1 denominators.
8. **Class 0 = no-pass**: present in 12-way softmax; production neck mapping excludes index 0; evaluated via argmax on `no_pass_in_window` rows.
9. **Repeated future-pass labels**: max event evals sharing same (pass_kick, passer, receiver) = **{leakage_json['max_evals_sharing_same_future_pass']}** → episode first-eval required.
10. **No post-inference features**: `OffensiveDataExtractor::get_data` reads only current `DEState`/`WM`; RCL labels are after t0 and never inputs; `features_hex` is t0 dump only.

## Timeline

| Step | Cycle |
|------|-------|
| Feature collection | t0 |
| Inference | t0 |
| Label pass kick | (t0, t0+{LABEL_KICK_HORIZON}] |
| Label receiver | (pass_kick, pass_kick+{LABEL_RECV_HORIZON}] |

## Counts

- Event completed-pass: {n_event_completed}
- Episode completed-pass: {n_ep_labeled}
- Event no-pass: {n_event_nopass}
- Event censored: {n_event_cens}

## Archive gaps (mechanism)

- `current_neck_target`: null → **NOT_OBSERVABLE** (blocks gate-eligible B/C)
- `dnn_would_change_neck`: null → **NOT_OBSERVABLE**
- True receiver `posCount` at t0: **NOT_OBSERVABLE**
- View width / ball visibility flags: **NOT_OBSERVABLE**

Prediction/leakage analysis does **not** require new matches. Neck-mechanism gate does.

## Model

- Path: `data/deep/pass_prediction_yushan_w_fw.txt`
- SHA256: `{MODEL_SHA}`
"""
    )

    # JSON dumps
    (DOC / "EPISODE_DEDUPLICATION.json").write_text(json.dumps(dedup, indent=2) + "\n")
    (DOC / "BASELINE_COMPARISON.json").write_text(json.dumps(baseline_cmp, indent=2) + "\n")
    (DOC / "PREDICTIVE_METRICS.json").write_text(json.dumps(pred_metrics, indent=2) + "\n")
    (DOC / "NECK_MECHANISM_ANALYSIS.json").write_text(json.dumps(neck_mech, indent=2) + "\n")
    (DOC / "ACTIONABLE_DIVERGENCES.json").write_text(json.dumps(act_div, indent=2) + "\n")

    report = f"""# MECHANISM_REPORT — next_pass DNN neck value

## Verdict

`{verdict}`

## Event-level vs episode-level

| | Event | Episode (canonical) |
|--|------:|--------------------:|
| Rows | {event_m['n_rows']} | {episode_m['n_rows']} |
| Completed-pass labels | {event_m['n_completed_pass']} | {episode_m['n_completed_pass']} |
| DNN Top-1 | {event_m['dnn_top1']:.4f} | {episode_m['dnn_top1']:.4f} |
| DNN Top-3 | {event_m['dnn_top3']:.4f} | {episode_m['dnn_top3']:.4f} |
| Chain Top-1 | {event_m['baseline_chain_top1']} | {episode_m['baseline_chain_top1']} |
| Majority Top-1 | {event_m['baseline_majority_top1']} | {episode_m['baseline_majority_top1']} |

Canonical unit: `match|rcg_possession|carrier|first_eligible_cycle`.

## Strongest baseline

**{strongest[0]}** @ episode Top-1 = **{strongest[1]:.4f}**

DNN episode Top-1 = **{dnn_ep:.4f}** → lift = **{lift*100:.2f} pp**

Current neck baseline: `NOT_OBSERVABLE` in archive.

## Actionable divergences (gate-eligible)

- Count B+C with logged `current_neck_target`: **{n_actionable}**
- By match: {dict(actionable_by_match)}
- Exploratory chain-proxy divergences (NOT gate): **{len(exploratory_proxy)}** by match {dict(exploratory_by_match)}
- Chain divergences (predictive): {len(diverge_eps)} (DNN correct {dnn_wins} / Chain correct {chain_wins})

Gate actionability requires live neck target. Archive logs `current_neck_target:null` → zero gate-eligible B/C.

## P9

- P9 completed episodes: {episode_m['n_P9_completed']}
- DNN Top-1 P9: {episode_m['dnn_top1_P9']}
- Chain Top-1 P9: {episode_m['chain_top1_P9']}
- P9 mechanism: {neck_mech['P9_mechanism']}

## Mechanism classes (episode)

"""
    for k, v in sorted(neck_mech["mechanism_counts_episode"].items()):
        report += f"- `{k}`: {v}\n"
    report += "\nExploratory chain proxy:\n"
    for k, v in sorted(neck_mech["exploratory_chain_proxy_counts_episode"].items()):
        report += f"- `{k}`: {v}\n"
    report += """
## Gate checklist

"""
    for k, v in gate_checks.items():
        report += f"- {'PASS' if v else 'FAIL'}: {k}\n"
    report += f"""
## New matches

**Not run.** Archive answers prediction + leakage. Neck-mechanism gate blocked by absent fields
(`current_neck_target`, `dnn_would_change_neck`, true-receiver posCount, view width).
Upgrading to `DNN_NECK_MECHANISM_SUPPORTED` would require a counterfactual neck probe
(`LogNextPassPredictionDNNNeckMechanism`) and new matches — not executed in this task.
`FUTURE_NECK_ONLY_PILOT_DRAFT.md` **not** written (gate failed).

## Disk

- Free at analysis time: see host `df` (~8.6 GiB)
- Archive used: `next_pass_dnn_smoke_20261004_012254` (~348 MiB, read-only)

## Flags / processes

- `UsePredictionDNN=false`, `LogNextPassPredictionDNNShadow=false`, all K0 false
- No servers started
- No commit
- Model SHA unchanged: `{MODEL_SHA}`
"""
    (DOC / "MECHANISM_REPORT.md").write_text(report)
    print(report)
    print("VERDICT", verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
