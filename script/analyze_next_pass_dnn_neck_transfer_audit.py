#!/usr/bin/env python3
"""EXPLORATORY_POST_RCT transfer audit — archive only, no new matches."""
from __future__ import annotations

import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ARCHIVE = Path.home() / "Desktop/pv_debug_archives/next_pass_dnn_neck_randomized_pilot_20261004_091339"
DOC = Path(__file__).resolve().parents[1] / "docs/game_analysis/next_pass_dnn_neck_transfer_audit_v1"
PILOT_DOC = Path(__file__).resolve().parents[1] / "docs/game_analysis/next_pass_dnn_neck_randomized_pilot_v1"
PLAN = PILOT_DOC / "RANDOMIZATION_PLAN.json"
PROTOCOL_SHA = "bd0c060e00a4caa5ddd22f647de5f9d0fba284049a6b898497584972a4c308cc"
PLAN_SHA = "aea2b1ff6e1d35b54d3d93964ac940709078934a90a7fff0041d14da92d1cf64"
T = "DNN_CANDIDATE_ENABLED"
C = "NORMAL_NECK_CONTROL_SHADOW"

# Expected RCT reproduction targets
EXP = {
    "enrolled_t": 63,
    "enrolled_c": 62,
    "observable_t": 63,
    "observable_c": 62,
    "success_t": 22,
    "success_c": 26,
    "rate_t": 0.3492063492063492,
    "rate_c": 0.41935483870967744,
    "rd": -0.07014848950332825,
}


def wilson(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    if n <= 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def rd_ci(k1: int, n1: int, k2: int, n2: int) -> Tuple[float, float, float]:
    if n1 <= 0 or n2 <= 0:
        return (float("nan"), float("nan"), float("nan"))
    p1, p2 = k1 / n1, k2 / n2
    rd = p1 - p2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    return (rd, l1 - u2, u1 - l2)


def field(value: Any, status: str) -> Dict[str, Any]:
    return {"value": value, "status": status}


def load_enroll_primary() -> Tuple[List[Dict], Dict[int, Dict], List[str]]:
    enrolled = []
    for line in (ARCHIVE / "ledger/ledger_events.jsonl").open(errors="replace"):
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("status") == "ENROLLED":
            enrolled.append(o)
    primaries: Dict[int, Dict] = {}
    for md in sorted(ARCHIVE.glob("valid_acq_match_*")):
        for f in md.rglob("support_analysis.jsonl"):
            for line in f.open(errors="replace"):
                if "next_pass_dnn_neck_pilot_primary_v1" not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") == "next_pass_dnn_neck_pilot_primary_v1":
                    primaries[int(o["trial_index"])] = o
    plan_arms = json.loads(PLAN.read_text())["arms"]
    return enrolled, primaries, plan_arms


def reproduce(enrolled, primaries, plan_arms) -> Dict[str, Any]:
    enrolled_arms = [e["arm"] for e in enrolled]
    seq_ok = all(enrolled_arms[i] == plan_arms[i] for i in range(len(enrolled_arms)))
    en_t = sum(1 for e in enrolled if e["arm"] == T)
    en_c = sum(1 for e in enrolled if e["arm"] == C)

    def classify(arm: str):
        succ = fail = nobs = miss = 0
        for e in enrolled:
            if e["arm"] != arm:
                continue
            p = primaries.get(int(e["trial_index"]))
            if not p:
                miss += 1
                continue
            if p.get("primary") == "SUCCESS":
                succ += 1
            elif p.get("primary") == "NOT_OBSERVABLE":
                nobs += 1
            else:
                fail += 1
        return succ, fail, nobs, miss, succ + fail

    st, ft, nt, mt, ot = classify(T)
    sc, fc, nc, mc, oc = classify(C)
    rate_t = st / ot if ot else float("nan")
    rate_c = sc / oc if oc else float("nan")
    rd, lo, hi = rd_ci(st, ot, sc, oc)

    # manip from primaries
    manip_t = [p for p in primaries.values() if p.get("arm") == T and p.get("manip_fresh")]
    manip_c = [p for p in primaries.values() if p.get("arm") == C and p.get("manip_fresh")]
    n_pt = sum(1 for p in primaries.values() if p.get("arm") == T)
    n_pc = sum(1 for p in primaries.values() if p.get("arm") == C)
    manip_rt = len(manip_t) / n_pt if n_pt else float("nan")
    manip_rc = len(manip_c) / n_pc if n_pc else float("nan")

    # contamination from cycle logs
    contam = 0
    for md in ARCHIVE.glob("valid_acq_match_*"):
        for f in md.rglob("support_analysis.jsonl"):
            for line in f.open(errors="replace"):
                if "contamination\":true" in line and C in line:
                    contam += 1

    # permutation p (same as pilot analyzer)
    trial_y = {}
    for e in enrolled:
        tid = int(e["trial_index"])
        p = primaries.get(tid)
        if not p or p.get("primary") == "NOT_OBSERVABLE":
            continue
        trial_y[tid] = 1 if p.get("primary") == "SUCCESS" else 0

    def effect(assign):
        kt = nt = kc = nc = 0
        for tid, y in trial_y.items():
            arm = assign.get(tid)
            if arm == T:
                kt += y
                nt += 1
            elif arm == C:
                kc += y
                nc += 1
        if nt == 0 or nc == 0:
            return 0.0
        return kt / nt - kc / nc

    assign0 = {int(e["trial_index"]): e["arm"] for e in enrolled if int(e["trial_index"]) in trial_y}
    obs_rd = effect(assign0)
    rng = random.Random(20261004)
    n_perm = 2000
    ge = 0
    for _ in range(n_perm):
        assign = {}
        for b in range(0, max(trial_y.keys(), default=-1) + 1, 4):
            idxs = [i for i in range(b, b + 4) if i in trial_y]
            arms_b = [plan_arms[i] for i in idxs]
            rng.shuffle(arms_b)
            for i, a in zip(idxs, arms_b):
                assign[i] = a
        if effect(assign) >= obs_rd - 1e-15:
            ge += 1
    p_perm = (ge + 1) / (n_perm + 1)

    out = {
        "document": "RCT_REPRODUCTION",
        "label": "EXPLORATORY_POST_RCT",
        "enrolled_t": en_t,
        "enrolled_c": en_c,
        "observable_t": ot,
        "observable_c": oc,
        "success_t": st,
        "success_c": sc,
        "failure_t": ft,
        "failure_c": fc,
        "rate_t": rate_t,
        "rate_c": rate_c,
        "rd": rd,
        "rd_ci95": [lo, hi],
        "permutation_p": p_perm,
        "manipulation_fresh_rate_t": manip_rt,
        "manipulation_fresh_rate_c": manip_rc,
        "sequence_equals_plan": seq_ok,
        "missing_t": mt,
        "missing_c": mc,
        "contamination_c": contam,
        "not_obs_t": nt,
        "not_obs_c": nc,
    }

    mismatches = []
    for k, exp in EXP.items():
        got = out[k]
        if isinstance(exp, float):
            if abs(got - exp) > 1e-9:
                mismatches.append((k, exp, got))
        else:
            if got != exp:
                mismatches.append((k, exp, got))
    if not seq_ok:
        mismatches.append(("sequence", True, False))
    if mt != 0 or mc != 0:
        mismatches.append(("missing", 0, (mt, mc)))
    if contam != 0:
        mismatches.append(("contamination", 0, contam))
    out["mismatches"] = [{"key": a, "expected": b, "got": c} for a, b, c in mismatches]
    out["ok"] = len(mismatches) == 0
    return out


def index_match_logs() -> Dict[str, Dict[int, Dict[int, Dict[str, Any]]]]:
    """match_dir -> unum -> cycle -> {kick, candidates, final, support_teammates}"""
    idx: Dict[str, Dict[int, Dict[int, Dict[str, Any]]]] = {}
    for md in sorted(ARCHIVE.glob("valid_acq_match_*")):
        mname = md.name
        idx[mname] = defaultdict(lambda: defaultdict(dict))
        for p in md.glob("player_*_decision.jsonl"):
            try:
                unum = int(p.name.split("_")[1])
            except Exception:
                continue
            with p.open(errors="replace") as f:
                for line in f:
                    try:
                        o = json.loads(line)
                    except Exception:
                        continue
                    cyc = o.get("cycle")
                    if cyc is None:
                        continue
                    t = o.get("type")
                    if t == "kick_decision":
                        idx[mname][unum][cyc]["kick"] = o
                    elif t == "chain_action_candidates":
                        idx[mname][unum][cyc]["candidates"] = o
                    elif t == "chain_action_final_choice":
                        idx[mname][unum][cyc]["final"] = o
        # support snapshots by cycle (ball carrier)
        for f in md.rglob("support_analysis.jsonl"):
            with f.open(errors="replace") as fh:
                for line in fh:
                    if "offensive_support_snapshot" not in line:
                        continue
                    try:
                        o = json.loads(line)
                    except Exception:
                        continue
                    if o.get("type") != "offensive_support_snapshot":
                        continue
                    cyc = o.get("cycle")
                    carrier = o.get("ball_carrier_unum")
                    if cyc is None or not carrier:
                        continue
                    idx[mname][int(carrier)][int(cyc)]["support"] = o
    return idx


def match_dir_for_enroll(match_id: str) -> Optional[Path]:
    # match id contains port; archive dirs are valid_acq_match_N
    # Map via RUN_SUMMARY
    summary = json.loads((ARCHIVE / "RUN_SUMMARY.json").read_text())
    for r in summary.get("acquisition") or []:
        if r.get("lifecycle") != "VALID":
            continue
        mid = r.get("match_id") or ""
        if mid and mid in match_id:
            ad = r.get("archive_dir")
            if ad and Path(ad).exists():
                return Path(ad)
            # fallback by label
            lab = r.get("label")
            p = ARCHIVE / f"valid_{lab}"
            if p.exists():
                return p
    # fallback: parse port
    import re
    m = re.search(r"port_(\d+)", match_id)
    if not m:
        return None
    port = int(m.group(1))
    for r in summary.get("acquisition") or []:
        if r.get("port") == port and r.get("lifecycle") == "VALID":
            p = ARCHIVE / f"valid_{r.get('label')}"
            if p.exists():
                return p
    return None


def pass_dir(progress_x: Optional[float]) -> str:
    if progress_x is None:
        return "unknown"
    if progress_x > 1.0:
        return "forward"
    if progress_x < -1.0:
        return "backward"
    return "lateral"


def find_dnn_in_candidates(cands: Optional[Dict], dnn_unum: int) -> Optional[Dict]:
    if not cands:
        return None
    for c in cands.get("top_candidates") or []:
        if c.get("action_type") == "pass" and int(c.get("receiver_unum") or -1) == dnn_unum:
            return c
    return None


def selected_receiver(cands: Optional[Dict], kick: Optional[Dict]) -> Tuple[Optional[int], str]:
    if kick and kick.get("selected_action") == "pass":
        # try match selected target to a pass candidate
        if cands:
            st = cands.get("selected_target") or {}
            best = None
            best_d = 1e9
            for c in cands.get("top_candidates") or []:
                if c.get("action_type") != "pass":
                    continue
                tp = c.get("target_point") or {}
                if "x" not in tp or "x" not in st:
                    continue
                d = (tp["x"] - st["x"]) ** 2 + (tp["y"] - st["y"]) ** 2
                if d < best_d:
                    best_d = d
                    best = c
            if best and best_d < 1.0:
                return int(best["receiver_unum"]), "RECONSTRUCTED_EXACT"
        return None, "NOT_OBSERVABLE"
    return None, "OBSERVED" if kick else "NOT_OBSERVABLE"


def classify_bottleneck(row: Dict[str, Any]) -> str:
    """Frozen priority — first match wins. EXPLORATORY_POST_RCT.

    A_MANIPULATION_FAILED applies only on treatment (control is not expected to freshen).
    For control or treatment-with-fresh, later stages use observed chain/decision fields.
    """
    if row["arm"] == T and row["applied"]["status"] == "NOT_OBSERVABLE":
        return "K_NOT_OBSERVABLE"

    manip = row["target_fresh_t3"]["value"]
    in_chain = row["dnn_in_pass_candidates"]["value"]
    geom = row["dnn_pass_geometrically_valid"]["value"]
    ranked = row["dnn_ranked_competitive"]["value"]
    pass_sel = row["pass_action_selected"]["value"]
    pass_to = row["pass_to_dnn_target"]["value"]
    completed = row["pass_completed"]["value"]
    progress = row["nonnegative_progress"]["value"]
    eq_recv = row["dnn_equals_future_receiver"]["value"]
    primary = row["primary"]["value"]
    fail = row["fail_reason"]["value"]
    arm = row["arm"]

    # A — treatment failed to freshen DNN target by t+3
    if arm == T and manip is False:
        return "A_MANIPULATION_FAILED"

    refreshed = manip is True

    # B — refreshed but wrong future receiver
    if refreshed and eq_recv is False and row["future_receiver"]["value"] not in (None, -1):
        return "B_TARGET_REFRESHED_BUT_WRONG_RECEIVER"
    # C — refreshed (or control-observed fresh) but absent from pass candidates
    if refreshed and in_chain is False and row["dnn_in_pass_candidates"]["status"] != "NOT_OBSERVABLE":
        return "C_TARGET_REFRESHED_NOT_IN_CHAIN"
    # D
    if refreshed and in_chain is True and geom is False:
        return "D_TARGET_IN_CHAIN_GEOMETRY_REJECTED"
    # E
    if refreshed and in_chain is True and geom is True and ranked is False and pass_to is not True:
        return "E_VALID_TARGET_RANKED_BELOW_OTHER_ACTION"
    # F
    if pass_sel is True and pass_to is False:
        return "F_PASS_SELECTED_TO_OTHER_RECEIVER"
    # G
    if pass_to is True and completed is False:
        return "G_PASS_TO_TARGET_FAILED"
    # H
    if pass_to is True and completed is True and progress is False:
        return "H_PASS_TO_TARGET_NO_PROGRESS"
    # I
    if pass_to is True and (completed is True or primary == "SUCCESS") and progress is not False:
        return "I_PASS_TO_TARGET_USEFUL"
    # J
    if fail in ("no_pass_in_window", "possession_lost", "dribble", "shoot", "hold") or primary == "FAILURE":
        if pass_sel is not True:
            return "J_NO_PASS_BEFORE_POSSESSION_END"
    if primary == "SUCCESS":
        return "I_PASS_TO_TARGET_USEFUL"
    return "K_NOT_OBSERVABLE"


def build_trials(enrolled, primaries, log_idx) -> List[Dict[str, Any]]:
    summary = json.loads((ARCHIVE / "RUN_SUMMARY.json").read_text())
    port_to_dir = {}
    for r in summary.get("acquisition") or []:
        if r.get("lifecycle") == "VALID":
            p = ARCHIVE / f"valid_{r.get('label')}"
            if p.exists():
                port_to_dir[r.get("port")] = p

    # cycle pilot events by trial
    cycle_by_trial: Dict[int, List[Dict]] = defaultdict(list)
    for md in ARCHIVE.glob("valid_acq_match_*"):
        for f in md.rglob("support_analysis.jsonl"):
            for line in f.open(errors="replace"):
                if "next_pass_dnn_neck_pilot_cycle_v1" not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") != "next_pass_dnn_neck_pilot_cycle_v1":
                    continue
                if o.get("trial_index", -1) >= 0:
                    cycle_by_trial[int(o["trial_index"])].append(o)

    trials = []
    for e in enrolled:
        tid = int(e["trial_index"])
        arm = e["arm"]
        carrier = int(e["unum"])
        t0 = int(e["cycle"])
        dnn = int(e.get("dnn_target_unum") or -1)
        match_id = e.get("match", "")
        import re
        m = re.search(r"port_(\d+)", match_id)
        port = int(m.group(1)) if m else None
        md = port_to_dir.get(port)
        mname = md.name if md else None
        prim = primaries.get(tid, {})

        # enrollment cycle log
        enroll_cycle_ev = None
        for ev in cycle_by_trial.get(tid, []):
            if int(ev.get("cycle", -1)) == t0 and int(ev.get("unum", -1)) == carrier:
                enroll_cycle_ev = ev
                break
        if enroll_cycle_ev is None and cycle_by_trial.get(tid):
            enroll_cycle_ev = cycle_by_trial[tid][0]

        offered = enroll_cycle_ev.get("offered") if enroll_cycle_ev else None
        selected = enroll_cycle_ev.get("selected") if enroll_cycle_ev else None
        applied = enroll_cycle_ev.get("applied") if enroll_cycle_ev else None
        control_gaze = enroll_cycle_ev.get("control_gaze") if enroll_cycle_ev else None
        treated_gaze = enroll_cycle_ev.get("treated_gaze") if enroll_cycle_ev else None

        # chain logs for carrier cycles t0..t0+15
        timeline = []
        dnn_in_cands = None
        dnn_geom = None
        dnn_rank = None
        pass_selected = False
        pass_to_dnn = False
        future_receiver = None
        first_decision = None
        progress_x = None
        retained = None
        completed = None
        action_dist = None

        for dt in range(0, 16):
            cyc = t0 + dt
            cell: Dict[str, Any] = {"cycle": cyc, "dt": dt}
            logs = {}
            if mname and mname in log_idx:
                logs = log_idx[mname].get(carrier, {}).get(cyc, {})
            kick = logs.get("kick")
            cands = logs.get("candidates")
            fin = logs.get("final")
            support = logs.get("support")

            if kick:
                act = kick.get("selected_action") or kick.get("chain_first_action_type")
                cell["action_category"] = field(act, "OBSERVED")
                if first_decision is None and act:
                    first_decision = act
                    action_dist = act
            else:
                cell["action_category"] = field(None, "NOT_OBSERVABLE")

            if cands:
                cell["pass_candidate_count"] = field(cands.get("pass_candidate_count"), "OBSERVED")
                cell["selected_action"] = field(cands.get("selected_action"), "OBSERVED")
                dnn_c = find_dnn_in_candidates(cands, dnn)
                if dnn_c:
                    dnn_in_cands = True
                    # geometric validity proxy: safe_with_noise or not opp intercept
                    ok = bool(dnn_c.get("safe_with_noise") or dnn_c.get("safe_candidate"))
                    # if explicitly unsafe / intercept, reject
                    if dnn_c.get("opp_can_intercept_before_kick"):
                        ok = False
                    dnn_geom = ok if dnn_geom is None else (dnn_geom or ok)
                    rank = dnn_c.get("rank")
                    # competitive if rank<=3 among logged top or evaluation close to selected
                    competitive = isinstance(rank, int) and rank <= 3
                    sel_score = cands.get("selected_score")
                    if sel_score is not None and dnn_c.get("evaluation") is not None:
                        if abs(dnn_c["evaluation"] - sel_score) <= 3.0:
                            competitive = True
                    dnn_rank = competitive if dnn_rank is None else (dnn_rank or competitive)
                    cell["dnn_candidate"] = field(
                        {"rank": rank, "evaluation": dnn_c.get("evaluation"),
                         "safe_with_noise": dnn_c.get("safe_with_noise"),
                         "receiver_unum": dnn_c.get("receiver_unum")},
                        "OBSERVED",
                    )
                else:
                    # only top_n logged — if pass_candidate_count>0 but not in top, unknown
                    if cands.get("pass_candidate_count", 0) > 0:
                        cell["dnn_candidate"] = field(None, "NOT_OBSERVABLE")
                        if dnn_in_cands is None:
                            dnn_in_cands = False  # not in logged top; conservative for presence in top
                    else:
                        cell["dnn_candidate"] = field(None, "OBSERVED")
                        if dnn_in_cands is None:
                            dnn_in_cands = False
                if cands.get("selected_action") == "pass":
                    pass_selected = True
                    recv, st = selected_receiver(cands, kick)
                    if recv is not None:
                        future_receiver = recv
                        if recv == dnn:
                            pass_to_dnn = True
                    # progress from selected pass cand
                    for c in cands.get("top_candidates") or []:
                        if c.get("action_type") == "pass" and int(c.get("receiver_unum") or -1) == (recv or -2):
                            progress_x = c.get("progress_x")
                            break
            else:
                cell["pass_candidate_count"] = field(None, "NOT_OBSERVABLE")
                cell["dnn_candidate"] = field(None, "NOT_OBSERVABLE")

            if support:
                cell["support"] = field(
                    {
                        "num_safe_forward_pass_options": support.get("num_safe_forward_pass_options"),
                        "ball_pos": support.get("ball_pos"),
                    },
                    "OBSERVED",
                )
            timeline.append(cell)

        # primary-derived
        primary = prim.get("primary")
        fail_reason = prim.get("fail_reason")
        manip = prim.get("manip_fresh")
        if primary == "SUCCESS":
            # fresh targeted pass — receiver was fresh; may equal dnn or not (primary doesn't require dnn match)
            completed = True
            pass_selected = True
            retained = True
        elif fail_reason == "stale_pass":
            pass_selected = True
            completed = False
        elif fail_reason == "possession_lost":
            retained = False
        elif fail_reason in ("dribble", "shoot", "no_pass_in_window"):
            if first_decision is None:
                first_decision = fail_reason if fail_reason != "no_pass_in_window" else "hold"

        # equals future receiver
        if future_receiver is not None:
            eq = future_receiver == dnn
            eq_status = "OBSERVED"
            future_class = (
                "DNN_TARGET_EQUALS_FUTURE_RECEIVER" if eq else "DNN_TARGET_DIFFERS_FUTURE_RECEIVER"
            )
        elif fail_reason in ("dribble", "shoot", "no_pass_in_window", "possession_lost"):
            eq = None
            eq_status = "OBSERVED"
            future_class = "NO_FUTURE_PASS"
        else:
            # SUCCESS without recoverable receiver unum, or other gaps
            eq = None
            eq_status = "NOT_OBSERVABLE"
            future_class = "FUTURE_RECEIVER_NOT_OBSERVABLE"

        # geometry of target at enrollment from support teammates list
        geom = {
            "relative": field(None, "NOT_OBSERVABLE"),
            "distance": field(None, "NOT_OBSERVABLE"),
            "lane": field(None, "NOT_OBSERVABLE"),
            "pressure": field(None, "NOT_OBSERVABLE"),
            "forward_support_option": field(None, "NOT_OBSERVABLE"),
        }
        if mname and mname in log_idx:
            support0 = log_idx[mname].get(carrier, {}).get(t0, {}).get("support")
            if support0 and support0.get("teammates"):
                for tm in support0["teammates"]:
                    if int(tm.get("unum") or -1) == dnn:
                        geom = {
                            "relative": field(
                                {
                                    "dx": tm.get("x_diff_from_carrier"),
                                    "dy": tm.get("y_diff_from_carrier"),
                                },
                                "OBSERVED",
                            ),
                            "distance": field(tm.get("pass_distance"), "OBSERVED"),
                            "lane": field(tm.get("lane"), "OBSERVED"),
                            "pressure": field(tm.get("nearest_opponent_dist"), "OBSERVED"),
                            "forward_support_option": field(tm.get("forward_support_option"), "OBSERVED"),
                            "pass_angle_deg": field(tm.get("pass_angle_deg"), "OBSERVED"),
                            "ahead_of_ball": field(tm.get("ahead_of_ball"), "OBSERVED"),
                        }
                        break

        # attention displacement: treated gaze vs control — FOV half unknown; use angular distance to target
        # We only have gaze angles, not target angles. Mark displacement metrics carefully.
        attention = {
            "useful": None,
            "redundant": None,
            "wrong_target": None,
            "receiver_displaced": None,
            "no_pass_after_gain": None,
        }
        if arm == T and manip is True:
            if future_class == "DNN_TARGET_EQUALS_FUTURE_RECEIVER":
                attention["useful"] = True
            elif future_class == "DNN_TARGET_DIFFERS_FUTURE_RECEIVER":
                attention["wrong_target"] = True
            elif future_class == "NO_FUTURE_PASS":
                attention["no_pass_after_gain"] = True
                attention["redundant"] = True
            else:
                attention["redundant"] = True  # refreshed but no proven useful use

        row = {
            "label": "EXPLORATORY_POST_RCT",
            "trial_index": tid,
            "arm": arm,
            "match": match_id,
            "match_dir": mname,
            "possession_id": e.get("possession_id"),
            "carrier": carrier,
            "enroll_cycle": t0,
            "dnn_target_unum": field(dnn, "OBSERVED"),
            "dnn_top1_top2_top3": field(None, "NOT_OBSERVABLE"),
            "dnn_probabilities": field(None, "NOT_OBSERVABLE"),
            "control_gaze": field(control_gaze, "OBSERVED" if control_gaze is not None else "NOT_OBSERVABLE"),
            "treated_gaze": field(treated_gaze, "OBSERVED" if treated_gaze is not None else "NOT_OBSERVABLE"),
            "offered": field(offered, "OBSERVED" if offered is not None else "NOT_OBSERVABLE"),
            "selected": field(selected, "OBSERVED" if selected is not None else "NOT_OBSERVABLE"),
            "applied": field(applied, "OBSERVED" if applied is not None else "NOT_OBSERVABLE"),
            "target_fresh_t3": field(manip, "OBSERVED" if manip is not None else "NOT_OBSERVABLE"),
            "dnn_in_pass_candidates": field(
                dnn_in_cands,
                "OBSERVED" if dnn_in_cands is not None else "NOT_OBSERVABLE",
            ),
            "dnn_pass_geometrically_valid": field(
                dnn_geom,
                "OBSERVED" if dnn_geom is not None else "NOT_OBSERVABLE",
            ),
            "dnn_ranked_competitive": field(
                dnn_rank,
                "OBSERVED" if dnn_rank is not None else "NOT_OBSERVABLE",
            ),
            "pass_action_selected": field(pass_selected, "OBSERVED"),
            "pass_to_dnn_target": field(
                pass_to_dnn if pass_selected else False,
                "OBSERVED" if (not pass_selected or future_receiver is not None) else "NOT_OBSERVABLE",
            ),
            "pass_completed": field(
                completed if completed is not None else (True if primary == "SUCCESS" else False if pass_selected else False),
                "OBSERVED" if primary is not None else "NOT_OBSERVABLE",
            ),
            "possession_retained": field(retained, "OBSERVED" if retained is not None else "NOT_OBSERVABLE"),
            "nonnegative_progress": field(
                (progress_x is not None and progress_x >= 0.0) if progress_x is not None else None,
                "OBSERVED" if progress_x is not None else "NOT_OBSERVABLE",
            ),
            "future_receiver": field(future_receiver, "OBSERVED" if future_receiver is not None else "NOT_OBSERVABLE"),
            "dnn_equals_future_receiver": field(eq, eq_status),
            "future_receiver_class": field(future_class, "OBSERVED"),
            "first_decision": field(first_decision, "OBSERVED" if first_decision else "NOT_OBSERVABLE"),
            "pass_direction": field(pass_dir(progress_x), "OBSERVED" if progress_x is not None else "NOT_OBSERVABLE"),
            "primary": field(primary, "OBSERVED" if primary else "NOT_OBSERVABLE"),
            "fail_reason": field(fail_reason, "OBSERVED" if fail_reason else "NOT_OBSERVABLE"),
            "target_geometry": geom,
            "attention": attention,
            "timeline": timeline,
        }
        row["bottleneck"] = classify_bottleneck(row)
        trials.append(row)
    return trials


def funnel_stage(trials: List[Dict], key: str, pred) -> Dict[str, Any]:
    def arm_stats(arm: str):
        rows = [t for t in trials if t["arm"] == arm]
        obs = [t for t in rows if t[key]["status"] != "NOT_OBSERVABLE"]
        # for stages using custom pred
        obs2 = []
        hits = 0
        missing = len(rows) - len([t for t in rows if t[key]["status"] != "NOT_OBSERVABLE"])
        for t in rows:
            if t[key]["status"] == "NOT_OBSERVABLE":
                continue
            obs2.append(t)
            if pred(t):
                hits += 1
        n = len(obs2)
        return {
            "denominator_enrolled": len(rows),
            "observable": n,
            "count": hits,
            "rate": (hits / n) if n else None,
            "missing_or_not_observable": len(rows) - n,
        }

    st, sc = arm_stats(T), arm_stats(C)
    rd = None
    if st["rate"] is not None and sc["rate"] is not None:
        rd = st["rate"] - sc["rate"]
    return {"T": st, "C": sc, "rd_exploratory": rd}


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    (DOC / "figures").mkdir(exist_ok=True)

    protocol = {
        "document": "AUDIT_PROTOCOL",
        "label": "EXPLORATORY_POST_RCT",
        "archive": str(ARCHIVE),
        "pilot_protocol_sha256": PROTOCOL_SHA,
        "plan_sha256": PLAN_SHA,
        "no_new_matches": True,
        "no_cpp_settings_model_changes": True,
        "bottleneck_priority": [
            "A_MANIPULATION_FAILED",
            "B_TARGET_REFRESHED_BUT_WRONG_RECEIVER",
            "C_TARGET_REFRESHED_NOT_IN_CHAIN",
            "D_TARGET_IN_CHAIN_GEOMETRY_REJECTED",
            "E_VALID_TARGET_RANKED_BELOW_OTHER_ACTION",
            "F_PASS_SELECTED_TO_OTHER_RECEIVER",
            "G_PASS_TO_TARGET_FAILED",
            "H_PASS_TO_TARGET_NO_PROGRESS",
            "I_PASS_TO_TARGET_USEFUL",
            "J_NO_PASS_BEFORE_POSSESSION_END",
            "K_NOT_OBSERVABLE",
        ],
        "field_status_enum": ["OBSERVED", "RECONSTRUCTED_EXACT", "NOT_OBSERVABLE"],
    }
    (DOC / "AUDIT_PROTOCOL.json").write_text(json.dumps(protocol, indent=2) + "\n")

    enrolled, primaries, plan_arms = load_enroll_primary()
    repro = reproduce(enrolled, primaries, plan_arms)
    (DOC / "RCT_REPRODUCTION.json").write_text(json.dumps(repro, indent=2) + "\n")
    if not repro["ok"]:
        print("RCT_REPRODUCTION_MISMATCH")
        print(json.dumps(repro["mismatches"], indent=2))
        return 2
    print("RCT_REPRODUCTION_OK")

    print("Indexing match logs...")
    log_idx = index_match_logs()
    print("Building trials...")
    trials = build_trials(enrolled, primaries, log_idx)

    # Timelines artifact (compact: drop full timeline details into separate summary counts)
    timelines_out = {
        "document": "TRIAL_TIMELINES",
        "label": "EXPLORATORY_POST_RCT",
        "n": len(trials),
        "trials": trials,
    }
    (DOC / "TRIAL_TIMELINES.json").write_text(json.dumps(timelines_out) + "\n")

    # Funnel
    funnel_def = [
        ("ENROLLED", lambda t: True, "arm"),
        ("DNN_TARGET_FRESH_T3", lambda t: t["target_fresh_t3"]["value"] is True, "target_fresh_t3"),
        ("DNN_TARGET_PRESENT_IN_PASS_CANDIDATES", lambda t: t["dnn_in_pass_candidates"]["value"] is True, "dnn_in_pass_candidates"),
        ("DNN_TARGET_PASS_GEOMETRICALLY_VALID", lambda t: t["dnn_pass_geometrically_valid"]["value"] is True, "dnn_pass_geometrically_valid"),
        ("DNN_TARGET_RANKED_COMPETITIVE", lambda t: t["dnn_ranked_competitive"]["value"] is True, "dnn_ranked_competitive"),
        ("PASS_ACTION_SELECTED", lambda t: t["pass_action_selected"]["value"] is True, "pass_action_selected"),
        ("PASS_TO_DNN_TARGET", lambda t: t["pass_to_dnn_target"]["value"] is True, "pass_to_dnn_target"),
        ("PASS_COMPLETED", lambda t: t["pass_completed"]["value"] is True, "pass_completed"),
        ("POSSESSION_RETAINED", lambda t: t["possession_retained"]["value"] is True, "possession_retained"),
        ("NONNEGATIVE_PROGRESS", lambda t: t["nonnegative_progress"]["value"] is True, "nonnegative_progress"),
    ]
    # special enrolled stage
    funnel = {"document": "TRANSFER_FUNNEL", "label": "EXPLORATORY_POST_RCT", "stages": {}}
    for name, pred, key in funnel_def:
        if name == "ENROLLED":
            funnel["stages"][name] = {
                "T": {"denominator_enrolled": sum(1 for t in trials if t["arm"] == T),
                      "observable": sum(1 for t in trials if t["arm"] == T),
                      "count": sum(1 for t in trials if t["arm"] == T),
                      "rate": 1.0, "missing_or_not_observable": 0},
                "C": {"denominator_enrolled": sum(1 for t in trials if t["arm"] == C),
                      "observable": sum(1 for t in trials if t["arm"] == C),
                      "count": sum(1 for t in trials if t["arm"] == C),
                      "rate": 1.0, "missing_or_not_observable": 0},
                "rd_exploratory": 0.0,
            }
        else:
            funnel["stages"][name] = funnel_stage(trials, key, pred)
    (DOC / "TRANSFER_FUNNEL.json").write_text(json.dumps(funnel, indent=2) + "\n")

    # Decision distribution
    def first_act(t):
        v = t["first_decision"]["value"]
        if v:
            return v
        fr = t["fail_reason"]["value"]
        if fr in ("dribble", "shoot", "possession_lost", "no_pass_in_window", "stale_pass"):
            return {"dribble": "dribble", "shoot": "shot", "possession_lost": "possession_lost",
                    "no_pass_in_window": "no_conclusive_action", "stale_pass": "pass"}[fr]
        if t["primary"]["value"] == "SUCCESS":
            return "pass"
        return "unknown"

    dist = {"document": "DECISION_DISTRIBUTION", "label": "EXPLORATORY_POST_RCT", "by_arm": {}}
    for arm in (T, C):
        rows = [t for t in trials if t["arm"] == arm]
        counts = Counter(first_act(t) for t in rows)
        any_pass = sum(1 for t in rows if t["pass_action_selected"]["value"] or t["primary"]["value"] == "SUCCESS" or t["fail_reason"]["value"] == "stale_pass")
        fresh_recv = sum(1 for t in rows if t["primary"]["value"] == "SUCCESS")
        dist["by_arm"][arm] = {
            "n": len(rows),
            "first_decision_counts": dict(counts),
            "any_pass": any_pass,
            "any_pass_rate": any_pass / len(rows) if rows else None,
            "fresh_targeted_pass_success": fresh_recv,
            "pass_to_dnn": sum(1 for t in rows if t["pass_to_dnn_target"]["value"] is True),
            "pass_direction": dict(Counter(t["pass_direction"]["value"] for t in rows if t["pass_direction"]["status"] == "OBSERVED")),
        }
    (DOC / "DECISION_DISTRIBUTION.json").write_text(json.dumps(dist, indent=2) + "\n")

    # Attention allocation (treatment)
    att = {
        "document": "ATTENTION_ALLOCATION",
        "label": "EXPLORATORY_POST_RCT",
        "USEFUL_ATTENTION_GAIN": 0,
        "REDUNDANT_ATTENTION_GAIN": 0,
        "WRONG_TARGET_ATTENTION_GAIN": 0,
        "CURRENT_RECEIVER_VISIBILITY_DISPLACED": field(None, "NOT_OBSERVABLE"),
        "NO_PASS_AFTER_ATTENTION_GAIN": 0,
        "future_receiver_class_counts": dict(Counter(
            t["future_receiver_class"]["value"] for t in trials if t["arm"] == T
        )),
        "notes": [
            "CURRENT_RECEIVER_VISIBILITY_DISPLACED requires per-object FOV reconstruction; gaze-only logs insufficient.",
            "DNN Top-1/2/3 probabilities not logged in pilot events.",
        ],
    }
    for t in trials:
        if t["arm"] != T:
            continue
        if not t["target_fresh_t3"]["value"]:
            continue
        a = t["attention"]
        if a.get("useful"):
            att["USEFUL_ATTENTION_GAIN"] += 1
        if a.get("wrong_target"):
            att["WRONG_TARGET_ATTENTION_GAIN"] += 1
        if a.get("redundant"):
            att["REDUNDANT_ATTENTION_GAIN"] += 1
        if a.get("no_pass_after_gain"):
            att["NO_PASS_AFTER_ATTENTION_GAIN"] += 1
    (DOC / "ATTENTION_ALLOCATION.json").write_text(json.dumps(att, indent=2) + "\n")

    # Target geometry summary
    geom_rows = []
    for t in trials:
        g = t["target_geometry"]
        geom_rows.append({
            "trial_index": t["trial_index"],
            "arm": t["arm"],
            "carrier": t["carrier"],
            "dnn_target": t["dnn_target_unum"]["value"],
            "distance": g.get("distance"),
            "lane": g.get("lane"),
            "pressure": g.get("pressure"),
            "forward_support_option": g.get("forward_support_option"),
            "relative": g.get("relative"),
            "future_receiver_class": t["future_receiver_class"]["value"],
            "bottleneck": t["bottleneck"],
            "p9_carrier": t["carrier"] == 9,
        })
    ahead = sum(1 for r in geom_rows if (r["relative"]["value"] or {}).get("dx") is not None and (r["relative"]["value"]["dx"] > 0))
    geom_out = {
        "document": "TARGET_GEOMETRY",
        "label": "EXPLORATORY_POST_RCT",
        "n_with_geometry": sum(1 for r in geom_rows if r["distance"]["status"] == "OBSERVED"),
        "n_total": len(geom_rows),
        "ahead_of_carrier_dx_gt0": ahead,
        "by_future_class": dict(Counter(r["future_receiver_class"] for r in geom_rows)),
        "lanes": dict(Counter((r["lane"]["value"] if r["lane"]["status"] == "OBSERVED" else None) for r in geom_rows)),
        "rows": geom_rows,
    }
    (DOC / "TARGET_GEOMETRY.json").write_text(json.dumps(geom_out) + "\n")

    # Bottleneck classes
    bot = Counter(t["bottleneck"] for t in trials)
    bot_arm = {T: Counter(), C: Counter()}
    for t in trials:
        bot_arm[t["arm"]][t["bottleneck"]] += 1
    # Transfer-relevant dominant: treatment trials that cleared manipulation
    t_post = [t for t in trials if t["arm"] == T and t["bottleneck"] != "A_MANIPULATION_FAILED"]
    bot_t_post = Counter(t["bottleneck"] for t in t_post)
    dominant_transfer = bot_t_post.most_common(1)[0][0] if bot_t_post else "A_MANIPULATION_FAILED"
    bot_out = {
        "document": "BOTTLENECK_CLASSES",
        "label": "EXPLORATORY_POST_RCT",
        "priority": protocol["bottleneck_priority"],
        "overall": dict(bot),
        "by_arm": {T: dict(bot_arm[T]), C: dict(bot_arm[C])},
        "treatment_post_manipulation": dict(bot_t_post),
        "dominant_overall": bot.most_common(1)[0][0] if bot else "K_NOT_OBSERVABLE",
        "dominant_transfer_stage": dominant_transfer,
        "notes": [
            "A_MANIPULATION_FAILED is treatment-only.",
            "dominant_transfer_stage excludes A among treatment trials.",
        ],
    }
    (DOC / "BOTTLENECK_CLASSES.json").write_text(json.dumps(bot_out, indent=2) + "\n")

    # P9 episodes
    p9 = [t for t in trials if t["carrier"] == 9]
    p9_patterns = []
    for t in p9:
        b = t["bottleneck"]
        if b == "A_MANIPULATION_FAILED":
            p9_patterns.append("falta_de_observacao")
        elif b == "B_TARGET_REFRESHED_BUT_WRONG_RECEIVER":
            p9_patterns.append("target_errado")
        elif b in ("C_TARGET_REFRESHED_NOT_IN_CHAIN",):
            p9_patterns.append("Chain_nao_considera_target")
        elif b == "D_TARGET_IN_CHAIN_GEOMETRY_REJECTED":
            p9_patterns.append("target_sem_utilidade")
        elif b in ("E_VALID_TARGET_RANKED_BELOW_OTHER_ACTION", "F_PASS_SELECTED_TO_OTHER_RECEIVER"):
            p9_patterns.append("Chain_considera_mas_nao_escolhe")
        elif b in ("G_PASS_TO_TARGET_FAILED", "H_PASS_TO_TARGET_NO_PROGRESS"):
            p9_patterns.append("execucao")
        elif b == "I_PASS_TO_TARGET_USEFUL":
            p9_patterns.append("util_raro")
        else:
            p9_patterns.append("dados_insuficientes")
    p9_pattern_best = Counter(p9_patterns).most_common(1)[0][0] if p9_patterns else "dados_insuficientes"
    p9_out = {
        "document": "P9_EPISODES",
        "label": "EXPLORATORY_POST_RCT",
        "n": len(p9),
        "episodes": [
            {
                "trial_index": t["trial_index"],
                "arm": t["arm"],
                "applied": t["applied"]["value"],
                "top1_unum": t["dnn_target_unum"]["value"],
                "top1_note": "Pilot logs dnn_target_unum as the actuated Top-1; Top-2/3 probs NOT_OBSERVABLE",
                "dnn_target": t["dnn_target_unum"]["value"],
                "fresh_t3": t["target_fresh_t3"]["value"],
                "in_chain": t["dnn_in_pass_candidates"]["value"],
                "pass_candidates_status": t["dnn_in_pass_candidates"]["status"],
                "first_decision": t["first_decision"]["value"],
                "future_receiver": t["future_receiver"]["value"],
                "primary": t["primary"]["value"],
                "fail_reason": t["fail_reason"]["value"],
                "pass_to_dnn": t["pass_to_dnn_target"]["value"],
                "progress": t["nonnegative_progress"]["value"],
                "bottleneck": t["bottleneck"],
            }
            for t in p9
        ],
        "pattern_summary": dict(Counter(t["bottleneck"] for t in p9)),
        "descriptive_pattern_counts": dict(Counter(p9_patterns)),
        "best_descriptive_pattern": p9_pattern_best,
        "notes": ["No P9-specific statistical inference."],
    }
    (DOC / "P9_EPISODES.json").write_text(json.dumps(p9_out, indent=2) + "\n")

    # Verdict selection — funnel discontinuity is primary evidence for transfer break
    informative = [(k, v) for k, v in bot_t_post.items() if k != "K_NOT_OBSERVABLE"]
    informative.sort(key=lambda x: -x[1])
    dom = informative[0][0] if informative else bot_out["dominant_overall"]
    n_t = sum(1 for t in trials if t["arm"] == T)
    useful = att["USEFUL_ATTENTION_GAIN"]
    wrong = att["WRONG_TARGET_ATTENTION_GAIN"]
    redun = att["REDUNDANT_ATTENTION_GAIN"]
    fresh_t = funnel["stages"]["DNN_TARGET_FRESH_T3"]["T"]["count"]
    fresh_rd = funnel["stages"]["DNN_TARGET_FRESH_T3"]["rd_exploratory"]
    present_rd = funnel["stages"]["DNN_TARGET_PRESENT_IN_PASS_CANDIDATES"]["rd_exploratory"]
    chain_obs = funnel["stages"]["DNN_TARGET_PRESENT_IN_PASS_CANDIDATES"]["T"]["observable"]
    d_count = bot_arm[T].get("D_TARGET_IN_CHAIN_GEOMETRY_REJECTED", 0)
    e_count = bot_arm[T].get("E_VALID_TARGET_RANKED_BELOW_OTHER_ACTION", 0)
    gh_count = bot_arm[T].get("G_PASS_TO_TARGET_FAILED", 0) + bot_arm[T].get("H_PASS_TO_TARGET_NO_PROGRESS", 0)
    c_count = bot_arm[T].get("C_TARGET_REFRESHED_NOT_IN_CHAIN", 0)

    if chain_obs < 0.5 * n_t:
        verdict = "CHAIN_TRANSFER_NOT_OBSERVABLE"
    elif fresh_rd >= 0.10 and abs(present_rd) <= 0.05 and fresh_t >= 10:
        # Manipulation moves freshness; candidate presence does not move → chain unused
        verdict = "FRESHNESS_NOT_USED_BY_CHAIN"
    elif wrong >= max(useful, 1) and wrong >= int(0.35 * max(1, fresh_t)):
        verdict = "ATTENTION_GAIN_TARGET_MISMATCH"
    elif d_count >= max(c_count, e_count, 3) and d_count >= int(0.2 * max(1, fresh_t)):
        verdict = "PASS_GEOMETRY_REJECTS_DNN_TARGET"
    elif e_count >= max(3, int(0.2 * max(1, fresh_t))):
        verdict = "CHAIN_RANKING_SUPPRESSES_VALID_TARGET"
    elif gh_count >= max(3, int(0.15 * n_t)):
        verdict = "PASS_EXECUTION_AFTER_SELECTION_BOTTLENECK"
    elif redun >= max(useful * 2, 5) and useful <= 5 and wrong >= useful:
        verdict = "ATTENTION_GAIN_TARGET_MISMATCH"
    elif len(informative) >= 3 and informative[0][1] < 0.35 * sum(v for _, v in informative):
        verdict = "MIXED_NO_DOMINANT_TRANSFER_BOTTLENECK"
    elif dom == "C_TARGET_REFRESHED_NOT_IN_CHAIN":
        verdict = "FRESHNESS_NOT_USED_BY_CHAIN"
    elif dom == "B_TARGET_REFRESHED_BUT_WRONG_RECEIVER":
        verdict = "ATTENTION_GAIN_TARGET_MISMATCH"
    else:
        verdict = "MIXED_NO_DOMINANT_TRANSFER_BOTTLENECK"

    # recommendations
    rec = {
        "ATTENTION_GAIN_TARGET_MISMATCH": "Close DNN neck line; do not feed softmax into ActionChain.",
        "FRESHNESS_NOT_USED_BY_CHAIN": "Close neck DNN; study offensive route selection independently of the model.",
        "PASS_GEOMETRY_REJECTS_DNN_TARGET": "Do not relax gates; study offensive generation/positioning.",
        "CHAIN_RANKING_SUPPRESSES_VALID_TARGET": "Next step only shadow ranking/utility on existing candidates; do not use DNN probability as utility.",
        "PASS_EXECUTION_AFTER_SELECTION_BOTTLENECK": "Mechanical pass-execution audit.",
        "CHAIN_TRANSFER_NOT_OBSERVABLE": "Specify a minimal log-only probe (not implemented here).",
        "MIXED_NO_DOMINANT_TRANSFER_BOTTLENECK": "End DNN neck line; return to structural attack analysis (e.g. FinalistsAttackInspiredProbe draft only).",
    }

    # figures: simple markdown tables dumped as csv-like
    (DOC / "figures" / "funnel_rates.md").write_text(
        "# Funnel rates (exploratory)\n\n"
        + "\n".join(
            f"- {k}: T={v['T']['rate']} C={v['C']['rate']} RD={v['rd_exploratory']}"
            for k, v in funnel["stages"].items()
        )
        + "\n"
    )
    (DOC / "figures" / "bottleneck_counts.md").write_text(
        "# Bottleneck counts\n\n" + "\n".join(f"- {k}: {v}" for k, v in bot.most_common()) + "\n"
    )

    report = f"""# FINAL_REPORT — DNN neck transfer audit (EXPLORATORY_POST_RCT)

## Formal decision (pilot directory)

`NEXT_PASS_DNN_NECK_NO_GO_FOR_ENABLE`

See `docs/game_analysis/next_pass_dnn_neck_randomized_pilot_v1/DECISION_RECORD.md`.

## Audit verdict (unique)

`{verdict}`

{rec[verdict]}

## RCT reproduction

- enrolled T/C = {repro['enrolled_t']}/{repro['enrolled_c']}
- observable = {repro['observable_t']}/{repro['observable_c']}
- SUCCESS = {repro['success_t']}/{repro['success_c']}
- rates = {repro['rate_t']:.3f}/{repro['rate_c']:.3f}
- RD = {repro['rd']:.3f}
- IC95 = [{repro['rd_ci95'][0]:.3f}, {repro['rd_ci95'][1]:.3f}]
- permutation p = {repro['permutation_p']:.3f}
- manip fresh T/C = {repro['manipulation_fresh_rate_t']:.3f}/{repro['manipulation_fresh_rate_c']:.3f}
- sequence OK / missing / contamination = {repro['sequence_equals_plan']} / {repro['missing_t']+repro['missing_c']} / {repro['contamination_c']}

## Transfer funnel (T vs C)

| Stage | T rate | C rate | RD |
|------|-------:|-------:|---:|
"""
    for k, v in funnel["stages"].items():
        tr = v["T"]["rate"]
        cr = v["C"]["rate"]
        report += f"| {k} | {tr} | {cr} | {v['rd_exploratory']} |\n"
    report += f"""
Dominant transfer bottleneck (T, excluding A): `{dom}`  
Treatment post-manipulation counts: `{dict(bot_t_post)}`  
Overall counts: `{dict(bot)}`  
Funnel RD freshness={fresh_rd:.3f}; present_in_candidates={present_rd:.3f}

## Attention (treatment, among fresh t+3)

- USEFUL: {att['USEFUL_ATTENTION_GAIN']}
- WRONG_TARGET: {att['WRONG_TARGET_ATTENTION_GAIN']}
- REDUNDANT: {att['REDUNDANT_ATTENTION_GAIN']}
- NO_PASS_AFTER_GAIN: {att['NO_PASS_AFTER_ATTENTION_GAIN']}
- CURRENT_RECEIVER_VISIBILITY_DISPLACED: NOT_OBSERVABLE (gaze-only)

## Decision distribution

T first decisions: {dist['by_arm'][T]['first_decision_counts']}  
C first decisions: {dist['by_arm'][C]['first_decision_counts']}  
Any-pass rates T/C: {dist['by_arm'][T]['any_pass_rate']:.3f}/{dist['by_arm'][C]['any_pass_rate']:.3f}

## Geometry

Trials with enrollment geometry from support snapshot: {geom_out['n_with_geometry']}/{geom_out['n_total']}  
Ahead (dx>0): {geom_out['ahead_of_carrier_dx_gt0']}  
Lanes: {geom_out['lanes']}  
Future-class: {geom_out['by_future_class']}  
Note: DNN is a receiver predictor, not a utility estimator.

## P9

n={p9_out['n']} bottleneck={p9_out['pattern_summary']}  
Descriptive pattern: `{p9_out['best_descriptive_pattern']}` ({p9_out['descriptive_pattern_counts']})  
No P9-specific statistical claim.

## Not observable (systemic)

- DNN Top-1/2/3 probabilities
- Exact FOV occupancy of arbitrary objects / receiver displacement vs control FOV
- Full Chain candidate list beyond logged top_n
- Pass completion physics beyond primary contract (internal decision is primary)

## Next development line (recommendation only)

`FinalistsAttackInspiredProbe` — classify opponent defense; ignore/central/half-space routes; recycle/hold/wide vs better lane; study normal/linebreak/wallbreak/deepbreak **without** copying binaries and **without** mixing DNN.

YuShan evidence: same model file SHA as ours; that does **not** identify the model as the cause of finalist performance. Here the model improved freshness but not the primary.

## Ops

- zero new matches
- archive not modified
- flags remain false; UsePredictionDNN=false
- no retune; no commit
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    print("AUDIT_VERDICT", verdict)
    print("DOMINANT_BOTTLENECK", dom)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
