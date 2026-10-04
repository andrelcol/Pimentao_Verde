#!/usr/bin/env python3
"""Aggregate P9 pass-vs-dribble Pareto shadow logs (orchestration only; C++ is source of truth)."""
from __future__ import annotations

import hashlib
import json
import math
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pass_vs_dribble_pareto_shadow_v1"
EVT = "p9_pass_vs_dribble_pareto_shadow_v1"
HIST_ARCH = Path.home() / "Desktop/pv_debug_archives/finalists_attack_inspired_probe_20261004_110532"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def load_events(md: Path) -> List[Dict[str, Any]]:
    out = []
    f = md / "support_analysis.jsonl"
    if not f.exists():
        return out
    with f.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if EVT not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == EVT:
                o["_match"] = md.name
                out.append(o)
    return out


def verify_protocol_hashes() -> Dict[str, Any]:
    frozen = json.loads((DOC / "HASHES.json").read_text())["sha256"]
    ok = True
    got = {}
    for name, exp in frozen.items():
        g = sha256(DOC / name)
        got[name] = g
        if g != exp:
            ok = False
    return {"ok": ok, "expected": frozen, "observed": got}


def cluster_possessions(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    evs = sorted(events, key=lambda e: (e.get("_match"), int(e.get("cycle") or 0)))
    poss = []
    cur = None
    for e in evs:
        if cur is None or e.get("_match") != cur["match"] or int(e["cycle"]) - cur["end"] > 3:
            cur = {"match": e.get("_match"), "start": int(e["cycle"]), "end": int(e["cycle"]), "events": [e]}
            poss.append(cur)
        else:
            cur["end"] = int(e["cycle"])
            cur["events"].append(e)
    for p in poss:
        p["possession_id"] = f"{p['match']}|p9|{p['start']}"
    return poss


def first_p0_units(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Analysis unit: first P0-eligible cycle per possession."""
    # Eligible for unit accounting: selected dribble + has central context in event
    focus = [
        e
        for e in events
        if int(e.get("carrier") or 0) == 9
        and str(e.get("selected_action") or "").lower() == "dribble"
        and (e.get("pass_accepted") or e.get("eligible") or e.get("reason") not in (None,))
    ]
    # Prefer events that are P0-related (eligible or would-be with central pass fields)
    focus = [
        e
        for e in events
        if int(e.get("carrier") or 0) == 9
        and str(e.get("selected_action") or "").lower() == "dribble"
        and e.get("pass_accepted") is True
    ]
    poss = cluster_possessions(focus if focus else events)
    units = []
    for p in poss:
        # first cycle where event exists with pass_accepted or eligible attempt
        cands = [
            e
            for e in p["events"]
            if e.get("pass_accepted") is True or e.get("eligible") is True or e.get("decision")
        ]
        if not cands:
            continue
        e0 = min(cands, key=lambda e: int(e["cycle"]))
        units.append(
            {
                "match": p["match"],
                "possession_id": p["possession_id"],
                "carrier_unum": 9,
                "first_p0_eligible_cycle": int(e0["cycle"]),
                "decision": e0.get("decision"),
                "reason": e0.get("reason"),
                "eligible": e0.get("eligible"),
                "receiver": e0.get("receiver"),
                "pass_type": e0.get("pass_type"),
                "corridor": e0.get("corridor"),
                "shape": e0.get("shape"),
                "strict": e0.get("strict_improvement_dimensions") or [],
                "event_tag": e0.get("event_tag"),
                "PARETO_APPLIED": e0.get("PARETO_APPLIED", 0),
                "dribble_metrics": e0.get("dribble_metrics"),
                "pass_metrics": e0.get("pass_metrics"),
            }
        )
    return units


def historical_replay_informative() -> Dict[str, Any]:
    """Historical 58 episodes lack continuous opponent margins → mostly NOT_OBSERVABLE."""
    # Parse structural availability from prior probe events
    n = 0
    with_central_dribble = 0
    for md in sorted(HIST_ARCH.glob("valid_acq_match_*")):
        f = md / "support_analysis.jsonl"
        if not f.exists():
            continue
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "finalists_attack_inspired_probe_v1" not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") != "finalists_attack_inspired_probe_v1":
                    continue
                if int(o.get("carrier") or 0) != 9:
                    continue
                n += 1
                if o.get("has_central_forward_accepted") and o.get("selected_action") == "dribble":
                    with_central_dribble += 1
    return {
        "document": "HISTORICAL_REPLAY",
        "note": "Informative only. Continuous pressure/bypass margins were not logged historically; P0 metrics incomplete without WM opponent velocities at decision time.",
        "p9_carrier_events_parsed": n,
        "p9_dribble_with_central_accepted": with_central_dribble,
        "expected_target": 58,
        "complete_p0_metrics": 0,
        "METRIC_NOT_OBSERVABLE": with_central_dribble,
        "partial_p0_exposure": True,
        "p0_decisions": {},
        "schema_gap": [
            "opponent xy/vel at completion not in historical probe candidate rows",
            "pressure_reserve and bypassed_opponents require prospective WM logger",
        ],
        "retune_forbidden": True,
    }


def analyze_archive(archive: Path) -> Dict[str, Any]:
    matches = sorted(
        [
            p
            for p in archive.iterdir()
            if p.is_dir() and ("acq_match" in p.name or p.name.startswith("valid_acq"))
        ]
    )
    all_ev: List[Dict[str, Any]] = []
    by_match = {}
    for md in matches:
        ev = load_events(md)
        all_ev.extend(ev)
        units = first_p0_units(ev)
        by_match[md.name] = {
            "raw_events": len(ev),
            "units": len(units),
            "pass_preferred": sum(1 for u in units if u.get("decision") == "PASS_PREFERRED"),
            "dribble_retained": sum(1 for u in units if u.get("decision") == "DRIBBLE_RETAINED"),
            "tags": dict(Counter(e.get("event_tag") for e in ev)),
        }
    units = first_p0_units(all_ev)
    return {
        "raw_events": len(all_ev),
        "units": units,
        "n_units": len(units),
        "by_match": by_match,
        "decision_counts": dict(Counter(u.get("decision") for u in units)),
        "reason_counts": dict(Counter(u.get("reason") for u in units)),
        "receiver_counts": dict(Counter(u.get("receiver") for u in units)),
        "shape_counts": dict(Counter(u.get("shape") for u in units)),
        "strict_dim_counts": dict(
            Counter(d for u in units for d in (u.get("strict") or []))
        ),
        "pareto_applied_sum": sum(int(u.get("PARETO_APPLIED") or 0) for u in units),
        "pass_preferred_matches": sorted(
            {
                u["match"]
                for u in units
                if u.get("decision") == "PASS_PREFERRED"
            }
        ),
    }


def main() -> int:
    hist = historical_replay_informative()
    (DOC / "HISTORICAL_REPLAY.json").write_text(json.dumps(hist, indent=2) + "\n")
    proto = verify_protocol_hashes()
    print(json.dumps({"protocol_ok": proto["ok"], "historical": hist}, indent=2))
    return 0 if proto["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
