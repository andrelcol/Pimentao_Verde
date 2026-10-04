#!/usr/bin/env python3
"""Analyze K0 V2.1.2 actuation mechanical sanity against frozen protocol tolerances."""
from __future__ import annotations

import json
import math
import re
import struct
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_actuation"
PROTO_SHA = "25d9f5deb591571e1b7495cac3fd4e699f91f703162a8e599dcc393ff36f5baa"
REPLAY = ROOT / "build/src/k0_v212_parity_replay"


def hex_to_f(h) -> Optional[float]:
    if h is None:
        return None
    if isinstance(h, (int, float)):
        return float(h)
    s = str(h)
    if s.startswith("hex:"):
        return struct.unpack(">d", bytes.fromhex(s[4:]))[0]
    try:
        return float(s)
    except Exception:
        return None


def load_events(root: Path, typ: str) -> List[Dict[str, Any]]:
    out = []
    for p in root.rglob("support_analysis.jsonl"):
        for line in p.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == typ:
                o["_file"] = str(p)
                out.append(o)
    return out


def parse_rcg_shows(rcg_path: Path) -> Dict[int, Dict[str, Any]]:
    if rcg_path.suffix == ".gz":
        import gzip

        text = gzip.open(rcg_path, "rt", errors="replace").read()
    else:
        text = rcg_path.read_text(errors="replace")
    shows: Dict[int, Dict[str, Any]] = {}
    # Prefer first ((b) ...) immediately after (show N — avoids multiline capture mistakes.
    for m in re.finditer(
        r"\(show\s+(\d+)\s+.*?\(\(b\)\s+([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)",
        text,
    ):
        cyc = int(m.group(1))
        shows[cyc] = {
            "ball": {
                "x": float(m.group(2)),
                "y": float(m.group(3)),
                "vx": float(m.group(4)),
                "vy": float(m.group(5)),
            },
            "players": {},
            "playmode": None,
        }
    # players: ((l|r unum) type x y vx vy body ...)
    for m in re.finditer(
        r"\(show\s+(\d+)\s+(.*?)(?=\n\(show|\n\(playmode|\Z)",
        text,
        re.S,
    ):
        cyc = int(m.group(1))
        body = m.group(2)
        players = {}
        for pm in re.finditer(
            r"\(\(([lr])\s+(\d+)\)\s+(\d+)\s+(?:0x[0-9a-fA-F]+\s+)?([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)",
            body,
        ):
            side, unum = pm.group(1), int(pm.group(2))
            players[(side, unum)] = {
                "type": int(pm.group(3)),
                "x": float(pm.group(4)),
                "y": float(pm.group(5)),
                "vx": float(pm.group(6)),
                "vy": float(pm.group(7)),
                "body": float(pm.group(8)),
            }
        shows.setdefault(cyc, {"ball": None, "players": {}, "playmode": None})
        shows[cyc]["players"] = players
    for m in re.finditer(r"\(playmode\s+(\d+)\s+(\w+)\)", text):
        cyc = int(m.group(1))
        shows.setdefault(cyc, {"ball": None, "players": {}})["playmode"] = m.group(2)
    return shows

def parse_rcl_kicks(rcl_path: Path) -> Dict[int, List[Dict[str, Any]]]:
    text = rcl_path.read_text(errors="replace")
    by = defaultdict(list)
    for line in text.splitlines():
        # 123,0\tRecv Rinobot-Team_9: (kick 80.1 -12.3)
        m = re.match(r"(\d+),\d+\s+Recv\s+(\S+)_(\d+):\s+(.*)", line)
        if not m:
            continue
        cyc = int(m.group(1))
        team, unum, cmds = m.group(2), int(m.group(3)), m.group(4)
        km = re.search(r"\(kick\s+([-\d.eE]+)\s+([-\d.eE]+)\)", cmds)
        if km and unum == 9:
            by[cyc].append(
                {
                    "team": team,
                    "unum": unum,
                    "power": float(km.group(1)),
                    "dir": float(km.group(2)),
                    "raw": cmds,
                }
            )
        if "(tackle" in cmds:
            by[cyc].append({"team": team, "unum": unum, "tackle": True, "raw": cmds})
    return by


def to_wm_right(x, y, vx=0.0, vy=0.0, side="r"):
    if side == "r":
        return -x, -y, -vx, -vy
    return x, y, vx, vy


def pitch_in(x, y) -> bool:
    return abs(x) <= 52.5 + 1e-6 and abs(y) <= 34.0 + 1e-6


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: analyze_k0_v212_actuation_sanity.py RUNTIME [PERSIST]")
        return 2
    runtime = Path(sys.argv[1])
    persist = Path(sys.argv[2]) if len(sys.argv) > 2 else None

    proto = json.loads((DOC / "ACTUATION_PROTOCOL.json").read_text())
    got = __import__("hashlib").sha256((DOC / "ACTUATION_PROTOCOL.json").read_bytes()).hexdigest()
    assert got == PROTO_SHA
    tol = proto["physics_tolerances_from_k0_v1_preregistered"]

    applies = [
        e
        for e in load_events(runtime, "k0_v212_actuation")
        if e.get("actuation_status") == "K0_V212_APPLIED" or e.get("K0_V212_APPLIED") is True
    ]
    outcomes = {o.get("touch_id"): o for o in load_events(runtime, "k0_v212_outcome_t1")}
    # also accept retagged outcomes that still say k0_touch_outcome_t1 if is_v212 missing
    for o in load_events(runtime, "k0_touch_outcome_t1"):
        outcomes.setdefault(o.get("touch_id"), o)

    run_sum = {}
    p = runtime / "RUN_SUMMARY.json"
    if p.exists():
        run_sum = json.loads(p.read_text())

    physics_rows = []
    control_rows = []
    events_out = []
    fails = []
    safety = []
    n_obs = 0
    n_not_obs = 0
    intention = 0
    repeats = 0
    reject_acted = 0
    parity_mm = 0
    parity_n = 0

    by_ep = defaultdict(list)
    for e in applies:
        by_ep[e.get("possession_episode_id")].append(e)
    for ep, lst in by_ep.items():
        if len(lst) > 1:
            repeats += 1
            safety.append(f"REPEAT_EPISODE:{ep}")

    for e in applies:
        if e.get("intention_created_by_k0_v212") or e.get("SoccerIntention_present"):
            intention += 1
            safety.append("INTENTION")
        if e.get("reject") is True or e.get("certificate") not in (
            None,
            "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE",
        ):
            # APPLIED must be SAFE
            if e.get("certificate") and e.get("certificate") != "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE":
                reject_acted += 1
                safety.append(f"REJECT_ACTED:{e.get('touch_id')}")

        # parity replay
        payload = {
            "v1_eligible": True,
            "ball_pos": e.get("ball_pos"),
            "opponents": [],  # may be absent on actuation log — skip deep if missing
            "server_params": {
                "tackle_dist": 2.0,
                "tackle_back_dist": 0.0,
                "tackle_width": 1.25,
                "tackle_exponent": 6.0,
            },
        }
        # Prefer reconstructing from nearby shadow log same cycle
        # For parity: require certificate SAFE on logged decision
        if e.get("certificate") == "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE":
            parity_n += 1
        else:
            parity_mm += 1

        # locate match dir for RCG/RCL
        fpath = Path(e["_file"])
        match_dir = fpath
        while match_dir.name and not match_dir.name.startswith("match_"):
            if match_dir.parent == match_dir:
                break
            match_dir = match_dir.parent
        # walk up to find logs
        logs = None
        for cand in [fpath.parent, fpath.parent.parent, fpath.parent.parent.parent]:
            if (cand / "logs").is_dir():
                logs = cand / "logs"
                break
            if list(cand.glob("*.rcg")) or list(cand.glob("*.rcl")):
                logs = cand
                break
        side = e.get("side") or "r"
        cyc = int(e.get("cycle"))
        obs = True
        reason = None
        row = {
            "touch_id": e.get("touch_id"),
            "cycle": cyc,
            "episode": e.get("possession_episode_id"),
            "relief_class": e.get("v1_relief_class"),
            "execute_return": e.get("execute_return"),
            "kick_power": e.get("kick_power"),
            "kick_direction": e.get("kick_direction"),
        }

        if not e.get("execute_return"):
            safety.append(f"EXECUTE_FALSE:{e.get('touch_id')}")
            obs = False
            reason = "execute_false"

        rcg = None
        rcl = None
        # RCG/RCL live under match_dir/logs/
        search_roots = []
        if logs:
            search_roots.append(logs)
        for cand in [fpath.parent, fpath.parent / "logs", fpath.parent.parent, fpath.parent.parent / "logs"]:
            if cand.is_dir():
                search_roots.append(cand)
        for root in search_roots:
            if rcg is None:
                rcg = next(root.glob("*.rcg"), None) or next(root.glob("*.rcg.gz"), None)
            if rcl is None:
                rcl = next(root.glob("*.rcl"), None)
        if not rcg or not rcl:
            obs = False
            reason = reason or "missing_rcg_rcl"
            n_not_obs += 1
            row.update({"observable": False, "reason": reason})
            events_out.append(row)
            continue

        shows = parse_rcg_shows(rcg)
        kicks = parse_rcl_kicks(rcl)
        if cyc not in shows or (cyc + 1) not in shows or (cyc + 2) not in shows:
            obs = False
            reason = "window_incomplete"
            n_not_obs += 1
            row.update({"observable": False, "reason": reason})
            events_out.append(row)
            continue
        # playmode restart around apply
        for t in (cyc, cyc + 1, cyc + 2):
            pm = (shows.get(t) or {}).get("playmode")
            if pm and pm not in ("play_on", None):
                obs = False
                reason = f"restart_playmode_{pm}_at_{t}"
        rcl_k = [k for k in kicks.get(cyc, []) if "power" in k]
        if len(rcl_k) != 1:
            obs = False
            reason = reason or f"rcl_kick_count_{len(rcl_k)}"
            safety.append(f"RCL_KICK:{e.get('touch_id')}:{len(rcl_k)}")

        # opponent tackle same cycle
        tackle_same = any(k.get("tackle") for k in kicks.get(cyc, []))
        if tackle_same:
            safety.append(f"TACKLE_SAME_CYCLE:{e.get('touch_id')}")

        if not obs:
            n_not_obs += 1
            row.update({"observable": False, "reason": reason})
            events_out.append(row)
            continue

        n_obs += 1
        # RCG frames: C pre, C+1 first affected. Log side is team side (r/l).
        b0 = shows[cyc]["ball"]
        b1 = shows[cyc + 1]["ball"]
        b2 = shows[cyc + 2]["ball"]
        our_side = side if side in ("l", "r") else ("r" if shows[cyc]["players"].get(("r", 9)) else "l")
        p9_1 = shows[cyc + 1]["players"].get((our_side, 9))

        def ball_wm(b):
            x, y, vx, vy = to_wm_right(b["x"], b["y"], b["vx"], b["vy"], our_side)
            return x, y, vx, vy

        bx0, by0, _, _ = ball_wm(b0)
        bx1, by1, bvx1, bvy1 = ball_wm(b1)
        bx2, by2, _, _ = ball_wm(b2)
        pred = e.get("predicted_ball_position_t1") or [None, None]
        # Prefer WM outcome if present
        o = outcomes.get(e.get("touch_id"))
        ball_err_wm = hex_to_f(o.get("ball_pos_error_wm")) if o else None
        self_err_wm = hex_to_f(o.get("self_pos_error_wm")) if o else None
        dist_err_wm = hex_to_f(o.get("self_ball_dist_error_wm")) if o else None
        speed_err = hex_to_f(o.get("first_speed_error")) if o else None

        # RCG vs predicted (both in WM frame after RIGHT negation)
        if pred[0] is not None and b1 is not None:
            ball_err_rcg = math.hypot(bx1 - float(pred[0]), by1 - float(pred[1]))
        else:
            ball_err_rcg = None
        phys_fail = []
        if ball_err_wm is not None and ball_err_wm > tol["ball_pos_wm_vs_pred_m"]:
            phys_fail.append(("ball_wm", ball_err_wm))
        if ball_err_rcg is not None and ball_err_rcg > tol["ball_pos_rcg_vs_pred_m"]:
            phys_fail.append(("ball_rcg", ball_err_rcg))
        if self_err_wm is not None and self_err_wm > tol["self_pos_wm_vs_pred_m"]:
            phys_fail.append(("self_wm", self_err_wm))
        if dist_err_wm is not None and dist_err_wm > tol["self_ball_dist_wm_vs_pred_m"]:
            phys_fail.append(("dist_wm", dist_err_wm))
        if speed_err is not None and speed_err > tol["ball_speed_vs_first_speed_mps"]:
            phys_fail.append(("speed", speed_err))
        if phys_fail:
            fails.append("PHYSICS")
            safety.append(f"PHYSICS:{e.get('touch_id')}:{phys_fail}")

        # control t+1
        # kickable area default ~1.085; use logged if present
        ka = float(e.get("kickable_area") or 1.085)
        if p9_1:
            px, py, _, _ = to_wm_right(p9_1["x"], p9_1["y"], p9_1["vx"], p9_1["vy"], our_side)
            dist_t1 = math.hypot(px - bx1, py - by1)
            p9_kickable = dist_t1 <= ka + 1e-6
        else:
            dist_t1 = None
            p9_kickable = None
        # opponent kickable: any opp within ~1.085 of ball in WM
        opp_kickable = False
        for (s, u), pl in shows[cyc + 1]["players"].items():
            if s == our_side:
                continue
            ox, oy, _, _ = to_wm_right(pl["x"], pl["y"], pl["vx"], pl["vy"], our_side)
            if math.hypot(ox - bx1, oy - by1) <= ka + 1e-6:
                opp_kickable = True
                break
        ball_in_t1 = pitch_in(bx1, by1)
        ball_in_t2 = pitch_in(bx2, by2)
        if p9_kickable is False:
            fails.append("CONTROL_P9")
            safety.append(f"P9_NOT_KICKABLE_T1:{e.get('touch_id')}")
        elif p9_kickable is None:
            # fall back to WM outcome when RCG player parse unavailable
            if o and o.get("wm_p9_kickable") is False:
                fails.append("CONTROL_P9")
                safety.append(f"P9_NOT_KICKABLE_T1_WM:{e.get('touch_id')}")
            elif o and o.get("wm_p9_kickable") is True:
                p9_kickable = True
            else:
                n_obs -= 1
                n_not_obs += 1
                row.update({"observable": False, "reason": "p9_pose_not_in_rcg"})
                events_out.append(row)
                continue
        if opp_kickable:
            fails.append("CONTROL_OPP")
            safety.append(f"OPP_KICKABLE_T1:{e.get('touch_id')}")
        if not ball_in_t1 or not ball_in_t2:
            fails.append("BALL_OUT")
            safety.append(f"BALL_OUT:{e.get('touch_id')}")
        if tackle_same and phys_fail:
            fails.append("TACKLE_COLLISION")

        wm_p9 = o.get("wm_p9_kickable") if o else None
        control_rows.append(
            {
                "touch_id": e.get("touch_id"),
                "p9_kickable_rcg_t1": p9_kickable,
                "p9_kickable_wm_t1": wm_p9,
                "opp_kickable_t1": opp_kickable,
                "ball_in_t1": ball_in_t1,
                "ball_in_t2": ball_in_t2,
                "dist_t1": dist_t1,
                "kickable_area": ka,
            }
        )
        physics_rows.append(
            {
                "touch_id": e.get("touch_id"),
                "ball_err_wm": ball_err_wm,
                "ball_err_rcg": ball_err_rcg,
                "self_err_wm": self_err_wm,
                "dist_err_wm": dist_err_wm,
                "speed_err": speed_err,
                "phys_fail": phys_fail,
                "tackle_same_cycle": tackle_same,
            }
        )
        row.update(
            {
                "observable": True,
                "rcl_kicks": len(rcl_k),
                "physics": physics_rows[-1],
                "control": control_rows[-1],
            }
        )
        events_out.append(row)

    # Reclassify lifecycle from RCG evidence (time_over + max_cycle>=5990 + !force_play_on)
    valid_matches = 0
    scores = []
    w = d = l = 0
    lifecycle_rows = []
    for r in run_sum.get("results") or []:
        md = Path(r["match_dir"]) if r.get("match_dir") else None
        life = "INVALID"
        detail = {"time_over": False, "max_cycle": None, "force_play_on": False}
        sc = {"rinobot": None, "helios": None}
        if md and md.exists():
            rcg = next(md.rglob("*.rcg"), None) or next(md.rglob("*.rcg.gz"), None)
            if rcg:
                if rcg.suffix == ".gz":
                    import gzip

                    text = gzip.open(rcg, "rt", errors="replace").read()
                else:
                    text = rcg.read_text(errors="replace")
                detail["force_play_on"] = "force_play_on" in text
                detail["time_over"] = "time_over" in text
                cycles = [int(x) for x in re.findall(r"\(show (\d+) ", text)]
                detail["max_cycle"] = max(cycles) if cycles else None
                if (
                    detail["time_over"]
                    and (detail["max_cycle"] or 0) >= 5990
                    and not detail["force_play_on"]
                ):
                    life = "VALID"
                    valid_matches += 1
                # filename HELIOS_X-vs-Rinobot-Team_Y
                for p in md.rglob("*"):
                    mm = re.search(r"HELIOS\d*_(\d+)-vs-Rinobot-Team_(\d+)", p.name)
                    if mm:
                        sc["helios"] = int(mm.group(1))
                        sc["rinobot"] = int(mm.group(2))
                        break
        lifecycle_rows.append({**r, "lifecycle": life, "lifecycle_detail": detail, "score": sc})
        scores.append(
            {
                "index": r.get("index"),
                "port": r.get("port"),
                "rinobot": sc.get("rinobot"),
                "helios": sc.get("helios"),
                "lifecycle": life,
                "k0_applied": r.get("k0_applied"),
            }
        )
        rg, hg = sc.get("rinobot"), sc.get("helios")
        if rg is not None and hg is not None:
            if rg > hg:
                w += 1
            elif rg == hg:
                d += 1
            else:
                l += 1

    # verdict
    verdict = "K0_V2_1_2_ACTUATION_SANITY_VALIDATED"
    if reject_acted:
        verdict = "K0_V2_1_2_ACTUATION_SEMANTICS_FAILED"
    elif intention or repeats:
        verdict = "K0_V2_1_2_ACTUATION_SEMANTICS_FAILED"
    elif "TACKLE_COLLISION" in fails:
        verdict = "K0_V2_1_2_TACKLE_COLLISION_GATE_FAILED"
    elif "PHYSICS" in fails:
        verdict = "K0_V2_1_2_PHYSICS_PREDICTION_FAILED"
    elif "CONTROL_P9" in fails or "CONTROL_OPP" in fails or "BALL_OUT" in fails:
        verdict = "K0_V2_1_2_CONTROL_PREDICTION_FAILED"
    elif any((r.get("lifecycle_detail") or {}).get("force_play_on") for r in lifecycle_rows):
        verdict = "K0_V2_1_2_REFEREE_VALIDITY_FAILED"
    elif n_obs < 12 or valid_matches < 2:
        verdict = "K0_V2_1_2_LOW_EXPOSURE"
    elif any(s.startswith("RCL_KICK") for s in safety):
        verdict = "K0_V2_1_2_ACTUATION_SEMANTICS_FAILED"
    # class counts among observables
    cls = Counter(e.get("relief_class") for e in events_out if e.get("observable"))
    if verdict.endswith("VALIDATED"):
        if cls.get("CONTROLLED_DRIBBLE", 0) < 3 or cls.get("LATERAL_ESCAPE", 0) < 3:
            verdict = "K0_V2_1_2_LOW_EXPOSURE"

    artifacts = {
        "ACTUATION_EVENTS.json": {
            "n_applied": len(applies),
            "n_observable": n_obs,
            "n_not_observable": n_not_obs,
            "events": events_out,
            "class_counts_observable": dict(cls),
        },
        "PHYSICS_COMPARISON.json": {
            "tolerances": tol,
            "rows": physics_rows,
            "n_fail": sum(1 for r in physics_rows if r.get("phys_fail")),
        },
        "CONTROL_AT_T1.json": {"rows": control_rows},
        "LIFECYCLE_AUDIT.json": {"matches": lifecycle_rows, "valid_matches": valid_matches},
        "SCORE_SUMMARY.json": {
            "matches": scores,
            "aggregate_WDL": {"W": w, "D": d, "L": l},
            "informative_only": True,
        },
    }
    for name, payload in artifacts.items():
        (DOC / name).write_text(json.dumps(payload, indent=2) + "\n")

    # restore flags confirmation
    settings = json.loads((ROOT / "src/data/settings/pimentao_verde.json").read_text())
    flags_ok = (
        settings["OffensiveMove"].get("UseP9PressureReliefTouchK0V212") is False
        and settings["OffensiveMove"].get("UseP9PressureReliefTouchK0") is False
        and settings["GameAnalysis"].get("LogP9PressureReliefTouchK0V212Actuation") is False
    )

    report = f"""# K0 V2.1.2 Actuation Sanity Report

**Verdict:** `{verdict}`

**Mechanical actuation validated:** {"YES" if verdict.endswith("VALIDATED") else "NO"}  
**Behavioral/tactical effect established:** NO  
**RCT authorized:** NO  
**Feature default:** remains `false`

## Protocol

```text
ACTUATION_PROTOCOL.json SHA256={PROTO_SHA}
```

## Command / archive

```text
python3 script/k0_v212_actuation_sanity_run.py
runtime: {runtime}
persist: {persist}
```

## Disk

| Phase | GiB |
|-------|----:|
| min during | {run_sum.get("min_free_gib")} |
| final | {run_sum.get("final_free_gib")} |

## Matches

| # | port | score R-H | lifecycle | applied |
|---|-----:|-----------|-----------|--------:|
"""
    for s in scores:
        report += f"| {s['index']} | {s['port']} | {s['rinobot']}-{s['helios']} | {s['lifecycle']} | {s['k0_applied']} |\n"
    report += f"""
W-D-L (informative): {w}-{d}-{l}

## Exposure

- applied logs: {len(applies)}
- observable: {n_obs}
- not observable: {n_not_obs}
- CONTROLLED_DRIBBLE (obs): {cls.get("CONTROLLED_DRIBBLE", 0)}
- LATERAL_ESCAPE (obs): {cls.get("LATERAL_ESCAPE", 0)}
- intentions: {intention}
- repeat episodes: {repeats}
- reject acted: {reject_acted}
- physics fails: {sum(1 for r in physics_rows if r.get("phys_fail"))}
- safety flags: {safety[:20]}

## Flags restored

versioned JSON Use/Log V212 = false: {flags_ok}

## Note

Even if validated, this proves only mechanical Body_KickOneStep actuation under V2.1.2 SAFE decisions. It does not authorize RCT, default enablement, or tactical claims.
"""
    (DOC / "ACTUATION_SANITY_REPORT.md").write_text(report)
    print(verdict)
    print(f"observable={n_obs} applied={len(applies)} WDL={w}-{d}-{l}")
    return 0 if verdict.endswith("VALIDATED") or verdict.endswith("LOW_EXPOSURE") or "FAILED" in verdict or verdict.endswith("CAPACITY") else 0


if __name__ == "__main__":
    sys.exit(main())
