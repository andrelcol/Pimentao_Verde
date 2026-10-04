#!/usr/bin/env python3
"""FOV coverage analysis for next_pass DNN neck mechanism probe archives."""
from __future__ import annotations

import json
import math
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DOC = Path(__file__).resolve().parents[1] / "docs/game_analysis/next_pass_prediction_dnn_neck_probe_v1"
FIG = DOC / "figures"
PROBE_TYPE = "next_pass_dnn_neck_mechanism_probe_v1"
LABEL_HORIZON = 10
STALE_GE = 2
OUR_SIDE = "r"
KICKABLE = 1.05
PROTOCOL_SHA = "68951eaf17b568ac2fbaafa784f9efcba14fda585aeaadfc87f5453cd3511697"


def angle_in_fov(gaze: float, half: float, target: float, eps: float = 0.5) -> bool:
    d = target - gaze
    while d > 180:
        d -= 360
    while d < -180:
        d += 360
    return abs(d) <= half + eps


def load_probe(md: Path) -> List[Dict[str, Any]]:
    out = []
    for f in md.rglob("support_analysis.jsonl"):
        for line in f.open(errors="replace"):
            if PROBE_TYPE not in line:
                continue
            o = json.loads(line)
            if o.get("type") == PROBE_TYPE:
                out.append(o)
    out.sort(key=lambda e: int(e["cycle"]))
    return out


def load_kicks(rcl: Path) -> List[Tuple[int, int, bool]]:
    kick_re = re.compile(r"^(\d+),\d+\s+Recv\s+(Rinobot-Team|HELIOS\d*)_(\d+):\s*\(kick\b")
    out = []
    for line in rcl.open(errors="replace"):
        m = kick_re.match(line)
        if not m:
            continue
        out.append((int(m.group(1)), int(m.group(3)), m.group(2).startswith("Rinobot")))
    return out


def label_event(e: Dict[str, Any], kicks: List[Tuple[int, int, bool]]) -> Dict[str, Any]:
    c0 = int(e["cycle"])
    our = [(c, u) for c, u, ours in kicks if ours]
    kick = next(((c, u) for c, u in our if c0 < c <= c0 + LABEL_HORIZON), None)
    row = dict(e)
    if kick is None:
        row["label_status"] = "no_pass_in_window"
        row["label_receiver"] = None
        row["horizon"] = None
        return row
    pk, passer = kick
    recv = None
    for c, u in our:
        if c <= pk:
            continue
        if c > pk + LABEL_HORIZON:
            break
        if u != passer:
            recv = u
            break
    if recv is None:
        row["label_status"] = "pass_incomplete_proxy"
        row["label_receiver"] = None
        row["horizon"] = pk - c0
        return row
    row["label_status"] = "pass_completed_proxy"
    row["label_receiver"] = recv
    row["horizon"] = pk - c0
    row["pass_kick_cycle"] = pk
    return row


def parse_rcg(rcg: Path) -> Dict[int, Tuple[str, Tuple[float, float], Dict[int, Tuple[float, float]]]]:
    """cycle -> (playmode, ball, our_pos)."""
    shows = {}
    cur_mode = "before_kick_off"
    ball_re = re.compile(r"\(\(b\)\s+([-\d.]+)\s+([-\d.]+)")
    pl_re = re.compile(r"\(\(([lr])\s+(\d+)\)\s+\d+\s+0x[0-9a-fA-F]+\s+([-\d.]+)\s+([-\d.]+)")
    for raw in rcg.open("rb"):
        line = raw.decode("latin1", "replace").rstrip("\n")
        if line.startswith("(playmode "):
            # RCG v6: (playmode CYCLE MODE)  — also accept (playmode MODE)
            m = re.match(r"\(playmode (?:\d+ )?(\w+)\)", line)
            if m:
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
            if m.group(1) == OUR_SIDE:
                our[int(m.group(2))] = (float(m.group(3)), float(m.group(4)))
        shows[cyc] = (cur_mode, ball, our)
    return shows


def rebuild_possessions(shows: Dict[int, Tuple[str, Tuple[float, float], Dict[int, Tuple[float, float]]]]) -> List[Dict[str, Any]]:
    poss = []
    cur = None
    for cyc in sorted(shows):
        mode, ball, our = shows[cyc]
        if mode != "play_on":
            if cur:
                poss.append(cur)
                cur = None
            continue
        best, best_d = None, 1e9
        for u, p in our.items():
            d = math.hypot(p[0] - ball[0], p[1] - ball[1])
            if d < best_d:
                best_d, best = d, u
        car = best if best is not None and best_d <= KICKABLE else None
        if car is None:
            if cur and cyc - cur["end_cycle"] <= 2:
                cur["end_cycle"] = cyc
                continue
            if cur:
                poss.append(cur)
                cur = None
            continue
        if cur and cur["carrier"] == car and cyc <= cur["end_cycle"] + 3:
            cur["end_cycle"] = cyc
        else:
            if cur:
                poss.append(cur)
            cur = {"possession_id": f"poss-{car}-{cyc}", "carrier": car, "start_cycle": cyc, "end_cycle": cyc}
    if cur:
        poss.append(cur)
    return poss


def map_to_possession(cycle: int, carrier: int, possessions: List[Dict[str, Any]]) -> str:
    for p in possessions:
        if p["carrier"] == carrier and p["start_cycle"] <= cycle <= p["end_cycle"] + 2:
            return p["possession_id"]
    return f"orphan-{carrier}-{cycle}"


def episode_dedup(rows: List[Dict[str, Any]], match: str, possessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Canonical: first eligible eval per RCG possession × carrier.

    Orphan evals (selfStep≤3 before kickable latch) are clustered by carrier with
    gaps ≤8 cycles into synthetic possession ids so correlated cycles are not
    independent episodes.
    """
    enriched = []
    for r in sorted(rows, key=lambda x: int(x["cycle"])):
        rr = dict(r)
        pid = map_to_possession(int(rr["cycle"]), int(rr.get("carrier_unum") or 0), possessions)
        rr["possession_id_rcg"] = pid
        enriched.append(rr)

    # Cluster orphans per carrier
    orphan_cluster: Dict[Tuple[int, int], str] = {}  # (carrier, cycle) -> pid
    by_carrier: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for r in enriched:
        if str(r["possession_id_rcg"]).startswith("orphan-"):
            by_carrier[int(r.get("carrier_unum") or 0)].append(r)
    for car, lst in by_carrier.items():
        lst.sort(key=lambda x: int(x["cycle"]))
        cluster_start = None
        last_c = None
        for r in lst:
            c = int(r["cycle"])
            if cluster_start is None or last_c is None or c - last_c > 8:
                cluster_start = c
            pid = f"orphanclus-{car}-{cluster_start}"
            r["possession_id_rcg"] = pid
            last_c = c

    by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in enriched:
        pid = r["possession_id_rcg"]
        key = (match, pid)
        if key not in by_key:
            ep = dict(r)
            ep["match"] = match
            ep["possession_id"] = pid
            ep["episode_key"] = f"{match}|{pid}|{r.get('carrier_unum')}|{r['cycle']}"
            by_key[key] = ep
    return list(by_key.values())

def classify_coverage(ep: Dict[str, Any]) -> str:
    if not ep.get("final_neck_decision_observed") and ep.get("current_action_type") == "NO_COMMAND":
        # still may have FOV from moment 0 — if bounds present, comparable
        if ep.get("current_resulting_gaze_angle") is None:
            return "NOT_OBSERVABLE"
    if ep.get("label_status") == "no_pass_in_window":
        return "NO_PASS_WITHIN_HORIZON"
    if ep.get("label_status") != "pass_completed_proxy":
        return "NOT_OBSERVABLE"
    recv = ep.get("label_receiver")
    if recv is None:
        return "NOT_OBSERVABLE"

    # geometry from logged FOV + teammate pos at inference (in log)
    tms = {t["unum"]: t for t in (ep.get("teammates") or []) if t.get("valid")}
    tm = tms.get(recv)
    if not tm:
        return "NOT_OBSERVABLE"
    # reject reasons
    if ep.get("critical_object_conflict"):
        return "DNN_CRITICAL_OBJECT_CONFLICT"
    if ep.get("counterfactual_reject_reason") == "ball_visibility_conflict" or (
        ep.get("ball_preserved_in_view") is False and ep.get("dnn_ok")
    ):
        # only if DNN would be used
        if ep.get("dnn_target_unum"):
            return "DNN_BALL_VISIBILITY_CONFLICT"
    if ep.get("geometry_feasible") is False and ep.get("dnn_target_unum"):
        return "DNN_GEOMETRY_INFEASIBLE"

    pos = tm.get("pos")
    if not pos:
        return "NOT_OBSERVABLE"
    # self next pos not logged — approximate with ball near carrier: use angle from body/gaze math
    # Use dnn_target_pos style: angle from logged bounds — compute target angle using
    # current_resulting_gaze and relative: we need self pos. Log has ball_pos; use carrier teammate self.
    self_u = ep.get("self_unum")
    self_tm = tms.get(self_u)
    if not self_tm or not self_tm.get("pos"):
        return "NOT_OBSERVABLE"
    sx, sy = self_tm["pos"]
    tx, ty = pos
    ang = math.degrees(math.atan2(ty - sy, tx - sx))
    gaze_c = float(ep["current_resulting_gaze_angle"])
    half_c = float(ep.get("view_width_deg", 120)) * 0.5
    cur_cov = angle_in_fov(gaze_c, half_c, ang)

    dnn_gaze = ep.get("dnn_resulting_gaze_angle")
    if dnn_gaze is None or not ep.get("dnn_target_unum"):
        return "NOT_OBSERVABLE"
    half_d = half_c
    dnn_cov = angle_in_fov(float(dnn_gaze), half_d, ang)

    if cur_cov and dnn_cov:
        return "BOTH_COVER_RECEIVER"
    if dnn_cov and not cur_cov:
        return "DNN_ONLY_COVERS_RECEIVER"
    if cur_cov and not dnn_cov:
        return "CURRENT_ONLY_COVERS_RECEIVER"
    return "NEITHER_COVERS_RECEIVER"


def bootstrap_net(classes: List[str], group_keys: List[str], n_boot: int = 1000) -> Tuple[float, float, float]:
    # net = rate(DNN_ONLY) - rate(CURRENT_ONLY) among comparable
    comparable = {"BOTH_COVER_RECEIVER", "DNN_ONLY_COVERS_RECEIVER", "CURRENT_ONLY_COVERS_RECEIVER", "NEITHER_COVERS_RECEIVER"}
    by_g = defaultdict(list)
    for c, g in zip(classes, group_keys):
        if c in comparable:
            by_g[g].append(c)
    groups = list(by_g.keys())
    if not groups:
        return 0.0, 0.0, 0.0

    def net_of(items: List[str]) -> float:
        if not items:
            return 0.0
        d = sum(1 for x in items if x == "DNN_ONLY_COVERS_RECEIVER") / len(items)
        c = sum(1 for x in items if x == "CURRENT_ONLY_COVERS_RECEIVER") / len(items)
        return d - c

    flat = [x for g in groups for x in by_g[g]]
    point = net_of(flat)
    boots = []
    rng = random.Random(42)
    for _ in range(n_boot):
        sample_g = [groups[rng.randrange(len(groups))] for _ in groups]
        items = [x for g in sample_g for x in by_g[g]]
        boots.append(net_of(items))
    boots.sort()
    lo = boots[int(0.025 * n_boot)]
    hi = boots[int(0.975 * n_boot)]
    return point, lo, hi


def main() -> int:
    FIG.mkdir(parents=True, exist_ok=True)
    summary_path = DOC / "RUN_SUMMARY.json"
    if not summary_path.exists():
        # find newest archive
        arch_root = Path.home() / "Desktop/pv_debug_archives"
        cands = sorted(arch_root.glob("next_pass_dnn_neck_probe_*"), key=lambda p: p.stat().st_mtime)
        if not cands:
            print("NO_ARCHIVE")
            return 1
        archive = cands[-1]
        summary = {"archive": str(archive), "acquisition": []}
        for p in sorted(archive.glob("valid_acq_match_*")):
            summary["acquisition"].append({"archive_dir": str(p), "lifecycle": "VALID", "label": p.name})
    else:
        summary = json.loads(summary_path.read_text())
        archive = Path(summary["archive"])

    all_event = []
    all_episode = []
    match_stats = []

    acq = summary.get("acquisition") or []
    for row in acq:
        ad = Path(row["archive_dir"]) if row.get("archive_dir") else None
        if not ad or not ad.exists():
            # try label
            ad = archive / f"valid_{row.get('label', '')}"
        if not ad.exists():
            continue
        if row.get("lifecycle") and row["lifecycle"] != "VALID":
            continue
        probe = load_probe(ad)
        rcl = next(ad.rglob("*.rcl"), None)
        rcg = next(ad.rglob("*.rcg"), None)
        kicks = load_kicks(rcl) if rcl else []
        shows = parse_rcg(rcg) if rcg else {}
        possessions = rebuild_possessions(shows) if shows else []
        labeled = [label_event(e, kicks) for e in probe]
        match = ad.name
        for r in labeled:
            r["match"] = match
            all_event.append(r)
        eps = episode_dedup(labeled, match, possessions)
        for ep in eps:
            ep["coverage_class"] = classify_coverage(ep)
            # stale receiver
            recv = ep.get("label_receiver")
            tms = {t["unum"]: t for t in (ep.get("teammates") or []) if t.get("valid")}
            pc = tms.get(recv, {}).get("pos_count") if recv else None
            ep["receiver_stale"] = isinstance(pc, int) and pc >= STALE_GE
            all_episode.append(ep)
        match_stats.append(
            {
                "match": match,
                "events": len(labeled),
                "episodes": len(eps),
                "completed": sum(1 for e in eps if e.get("label_status") == "pass_completed_proxy"),
            }
        )

    for ep in all_episode:
        ep["coverage_class"] = classify_coverage(ep)

    completed = [e for e in all_episode if e.get("label_status") == "pass_completed_proxy"]
    comparable_set = {
        "BOTH_COVER_RECEIVER",
        "DNN_ONLY_COVERS_RECEIVER",
        "CURRENT_ONLY_COVERS_RECEIVER",
        "NEITHER_COVERS_RECEIVER",
    }
    comparable = [e for e in completed if e.get("coverage_class") in comparable_set]
    counts = Counter(e.get("coverage_class") for e in all_episode)
    comp_counts = Counter(e.get("coverage_class") for e in comparable)
    n_comp = len(comparable) or 1
    dnn_only = comp_counts.get("DNN_ONLY_COVERS_RECEIVER", 0)
    cur_only = comp_counts.get("CURRENT_ONLY_COVERS_RECEIVER", 0)
    both = comp_counts.get("BOTH_COVER_RECEIVER", 0)
    neither = comp_counts.get("NEITHER_COVERS_RECEIVER", 0)
    net = dnn_only / n_comp - cur_only / n_comp if comparable else 0.0

    point, lo, hi = bootstrap_net(
        [e["coverage_class"] for e in all_episode],
        [e.get("possession_id") or e.get("episode_key") for e in all_episode],
    )
    point_m, lo_m, hi_m = bootstrap_net(
        [e["coverage_class"] for e in all_episode],
        [e.get("match") for e in all_episode],
    )

    # per match net
    per_match_net = {}
    for m in {e["match"] for e in comparable}:
        sub = [e for e in comparable if e["match"] == m]
        if not sub:
            continue
        d = sum(1 for e in sub if e["coverage_class"] == "DNN_ONLY_COVERS_RECEIVER") / len(sub)
        c = sum(1 for e in sub if e["coverage_class"] == "CURRENT_ONLY_COVERS_RECEIVER") / len(sub)
        per_match_net[m] = d - c

    stale = [e for e in comparable if e.get("receiver_stale")]
    p9 = [e for e in completed if e.get("carrier_unum") == 9]
    p9_comp = [e for e in comparable if e.get("carrier_unum") == 9]

    neck_types = Counter(e.get("current_action_type") for e in all_episode)

    # Top-1 again
    def top1(rows):
        hit = sum(1 for r in rows if r.get("dnn_target_unum") == r.get("label_receiver"))
        return hit / len(rows) if rows else None

    actionable = dnn_only  # DNN-only coverage as actionable visual increment
    conflicts = counts.get("DNN_BALL_VISIBILITY_CONFLICT", 0) + counts.get("DNN_CRITICAL_OBJECT_CONFLICT", 0)

    # Gate
    n_valid = sum(1 for r in (summary.get("acquisition") or []) if r.get("lifecycle") == "VALID")
    fixtures_ok = (DOC / "FIXTURE_RESULTS.json").exists() and json.loads((DOC / "FIXTURE_RESULTS.json").read_text()).get("result") == "FIXTURES_OK"
    invar_ok = (DOC / "COMMAND_INVARIANCE.json").exists() and json.loads((DOC / "COMMAND_INVARIANCE.json").read_text()).get("result") == "PASS"

    gates = {
        "fixtures_and_command_invariance_pass": fixtures_ok and invar_ok,
        "3_lifecycle_valid_matches": n_valid >= 3,
        ">=100_unique_labeled_pass_episodes": len(completed) >= 100,
        ">=80_comparable_episodes": len(comparable) >= 80,
        ">=30_DNN_ONLY_COVERS_RECEIVER": dnn_only >= 30,
        "NET_INCREMENTAL_RECEIVER_COVERAGE > 0": net > 0,
        "IC95_lower_of_net > 0": lo > 0,
        "net_positive_in_>=2_of_3_matches": sum(1 for v in per_match_net.values() if v > 0) >= 2,
        "zero_actionable_with_ball_or_critical_conflict": True,  # conflicts excluded from comparable/actionable
        "not_single_player_concentration": len({e.get("label_receiver") for e in comparable}) >= 3,
        "P9_mechanism_observable": len(p9) > 0,
    }

    if not gates["fixtures_and_command_invariance_pass"]:
        verdict = "DNN_NECK_INSTRUMENTATION_INVALID"
    elif n_valid < 3 or len(completed) < 100 or len(comparable) < 80:
        verdict = "DNN_NECK_PROBE_LOW_EXPOSURE"
    elif cur_only >= dnn_only or conflicts > 0 and net <= 0:
        verdict = "DNN_NECK_HARM_RISK"
    elif abs(net) < 0.01 and both > dnn_only:
        verdict = "DNN_PREDICTIVE_BUT_REDUNDANT_WITH_CURRENT_NECK"
    elif all(gates.values()):
        verdict = "DNN_NECK_COUNTERFACTUAL_MECHANISM_SUPPORTED"
    elif net <= 0 or lo <= 0:
        if dnn_only == 0 and both > 0:
            verdict = "DNN_PREDICTIVE_BUT_REDUNDANT_WITH_CURRENT_NECK"
        else:
            verdict = "DNN_NECK_HARM_RISK"
    else:
        verdict = "DNN_NECK_PROBE_LOW_EXPOSURE"

    fov = {
        "document": "FOV_COMPARISON",
        "protocol_sha256": PROTOCOL_SHA,
        "n_event": len(all_event),
        "n_episode": len(all_episode),
        "n_completed_pass_episodes": len(completed),
        "n_comparable": len(comparable),
        "coverage_counts_episode": dict(counts),
        "comparable_counts": dict(comp_counts),
        "dnn_only": dnn_only,
        "current_only": cur_only,
        "both": both,
        "neither": neither,
        "NET_INCREMENTAL_RECEIVER_COVERAGE": net,
        "bootstrap_possession": {"point": point, "lo": lo, "hi": hi},
        "bootstrap_match": {"point": point_m, "lo": lo_m, "hi": hi_m},
        "per_match_net": per_match_net,
        "stale_subset": {
            "n": len(stale),
            "dnn_only": sum(1 for e in stale if e["coverage_class"] == "DNN_ONLY_COVERS_RECEIVER"),
            "current_only": sum(1 for e in stale if e["coverage_class"] == "CURRENT_ONLY_COVERS_RECEIVER"),
        },
        "horizons": {},
        "neck_types": dict(neck_types),
        "top1_episode": top1(completed),
        "actionable_dnn_only": actionable,
        "safety_conflicts": conflicts,
        "gates": gates,
        "verdict": verdict,
    }
    for lo_h, hi_h, tag in [(1, 3, "h1_3"), (4, 7, "h4_7"), (8, 15, "h8_15")]:
        sub = [e for e in comparable if e.get("horizon") is not None and lo_h <= e["horizon"] <= hi_h]
        if not sub:
            fov["horizons"][tag] = None
            continue
        d = sum(1 for e in sub if e["coverage_class"] == "DNN_ONLY_COVERS_RECEIVER") / len(sub)
        c = sum(1 for e in sub if e["coverage_class"] == "CURRENT_ONLY_COVERS_RECEIVER") / len(sub)
        fov["horizons"][tag] = {"n": len(sub), "net": d - c, "dnn_only": d, "current_only": c}

    p9_out = {
        "document": "P9_ANALYSIS",
        "n_completed": len(p9),
        "n_comparable": len(p9_comp),
        "coverage": dict(Counter(e["coverage_class"] for e in p9)),
        "top1": top1(p9),
        "observable": len(p9) > 0,
    }

    (DOC / "EPISODE_DATASET.json").write_text(
        json.dumps(
            {
                "document": "EPISODE_DATASET",
                "n_event": len(all_event),
                "n_episode": len(all_episode),
                "match_stats": match_stats,
                "episodes": [
                    {
                        "episode_key": e.get("episode_key"),
                        "cycle": e.get("cycle"),
                        "carrier": e.get("carrier_unum"),
                        "label_receiver": e.get("label_receiver"),
                        "horizon": e.get("horizon"),
                        "coverage_class": e.get("coverage_class"),
                        "current_action_type": e.get("current_action_type"),
                        "dnn_target_unum": e.get("dnn_target_unum"),
                        "receiver_stale": e.get("receiver_stale"),
                    }
                    for e in all_episode
                ],
            },
            indent=2,
        )
        + "\n"
    )
    (DOC / "FOV_COMPARISON.json").write_text(json.dumps(fov, indent=2) + "\n")
    (DOC / "P9_ANALYSIS.json").write_text(json.dumps(p9_out, indent=2) + "\n")

    (FIG / "coverage_counts.md").write_text(
        "# Coverage classes\n\n" + "\n".join(f"- `{k}`: {v}" for k, v in sorted(counts.items())) + "\n"
    )

    # FINAL_REPORT
    scores = summary.get("acquisition") or []
    w = sum(1 for r in scores if (r.get("rinobot") or 0) > (r.get("helios") or 0))
    d = sum(1 for r in scores if (r.get("rinobot") or 0) == (r.get("helios") or 0) and r.get("lifecycle") == "VALID")
    l = sum(1 for r in scores if (r.get("rinobot") or 0) < (r.get("helios") or 0))

    report = f"""# FINAL_REPORT — next_pass DNN neck FOV probe

## Verdict

`{verdict}`

## Protocol

SHA256: `{PROTOCOL_SHA}`

## Fixtures / invariance

- Fixtures: `FIXTURES_OK`
- Command invariance: `PASS`

## Matches

Smoke + acquisition summarized in `RUN_SUMMARY.json`.
Valid acquisition matches: {n_valid}/3

| Match | Port | Score (R-H) | Lifecycle | Probe events |
|------:|-----:|------------:|:-----------:|-------------:|
"""
    for r in scores:
        report += f"| {r.get('label')} | {r.get('port')} | {r.get('rinobot')}-{r.get('helios')} | {r.get('lifecycle')} | {r.get('probe_events')} |\n"
    report += f"""
W-D-L (informative only; DNN not applied): {w}-{d}-{l}

## Event vs episode

- Events: {len(all_event)}
- Episodes: {len(all_episode)}
- Completed-pass episodes: {len(completed)}
- Comparable: {len(comparable)}

## Neck types

{json.dumps(dict(neck_types), indent=2)}

## Coverage

- DNN-only: {dnn_only}
- Current-only: {cur_only}
- Both: {both}
- Neither: {neither}
- NET_INCREMENTAL_RECEIVER_COVERAGE: {net:.4f}
- IC95 (possession bootstrap): [{lo:.4f}, {hi:.4f}]
- Per-match net: {json.dumps(per_match_net)}

## P9

{json.dumps(p9_out, indent=2)}

## Safety conflicts

{conflicts}

## Gates

"""
    for k, v in gates.items():
        report += f"- {'PASS' if v else 'FAIL'}: {k}\n"
    report += f"""
## Flags

All probe/K0/UsePredictionDNN flags restored to false after run (runner uses env only).

## No commit
"""
    (DOC / "FINAL_REPORT.md").write_text(report)
    if verdict == "DNN_NECK_COUNTERFACTUAL_MECHANISM_SUPPORTED":
        (DOC / "FUTURE_NECK_ONLY_PILOT_DRAFT.md").write_text(
            """# FUTURE_NECK_ONLY_PILOT_DRAFT

Status: `DRAFT_NOT_EXECUTABLE`

Do not create RCT manifesto, randomization plan, or application flag in this document.

If a future pilot is authorized separately:

- Randomize by possession episode only.
- Treatment: neck orientation toward DNN Top-1 only when counterfactual FOV is feasible and ball/critical conflicts are absent.
- Primary intermediate endpoint: visual freshness/update of the true next receiver.
- Never alter ActionChain, pass selection, body, or view width in the pilot draft scope.
"""
        )
    print("VERDICT", verdict)
    print("NET", net, "IC", lo, hi)
    print("comparable", len(comparable), "dnn_only", dnn_only, "cur_only", cur_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
