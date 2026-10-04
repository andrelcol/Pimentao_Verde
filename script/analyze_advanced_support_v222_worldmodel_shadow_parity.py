#!/usr/bin/env python3
"""Prospective parity: reproduce F15 from perceived WorldModel dumps only."""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_feasible_region as fr  # noqa: E402
import analyze_advanced_support_v222_region_pocket as v222  # noqa: E402

TOL = 1.0e-4
EVENT = "v222_worldmodel_shadow"
Vec = Tuple[float, float]


def as_vec(obj: Any) -> Optional[Vec]:
    if obj is None:
        return None
    if isinstance(obj, (list, tuple)) and len(obj) >= 2:
        return (float(obj[0]), float(obj[1]))
    if isinstance(obj, dict) and "x" in obj and "y" in obj:
        return (float(obj["x"]), float(obj["y"]))
    return None


def load_events(paths: List[Path]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for p in paths:
        if p.is_dir():
            for f in sorted(p.rglob("support_analysis.jsonl")):
                out.extend(load_events([f]))
            continue
        if not p.is_file():
            continue
        for line in p.open(encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("type") == EVENT:
                r["_source_file"] = str(p)
                out.append(r)
    return out


def players_from_dump(ev: Dict[str, Any]) -> Tuple[Dict[int, Vec], Dict[int, Vec]]:
    tms: Dict[int, Vec] = {}
    opps: Dict[int, Vec] = {}
    self_unum = int(ev.get("self_unum") or 0)
    self_pos = as_vec((ev.get("self") or {}).get("position"))
    if self_unum and self_pos:
        tms[self_unum] = self_pos
    for row in ev.get("teammates") or []:
        u = int(row.get("unum") or 0)
        pos = as_vec(row.get("position"))
        if u and pos:
            tms[u] = pos
    for row in ev.get("opponents") or []:
        u = int(row.get("unum") or 0)
        pos = as_vec(row.get("position"))
        if u and pos:
            opps[u] = pos
    return tms, opps


def reproduce(ev: Dict[str, Any]) -> Dict[str, Any]:
    dec = ev.get("decision") or {}
    runner = as_vec((ev.get("self") or {}).get("position"))
    carrier = as_vec((ev.get("carrier") or {}).get("position"))
    ideal = as_vec(dec.get("ideal_target"))
    ctx = ev.get("context") or {}
    max_safe_x = float(ctx.get("max_safe_x") if ctx.get("max_safe_x") is not None else 42.0)
    offside = float(ctx.get("offsideLineX") if ctx.get("offsideLineX") is not None else 0.0)
    slot = str(dec.get("ideal_slot") or "")
    self_unum = int(ev.get("self_unum") or 0)
    if not runner or not carrier or not ideal:
        return {"ok": False, "reason": "missing_geometry"}

    tms, opps = players_from_dump(ev)
    cands = v222.generate_v222_candidates(runner, ideal, max_safe_x)
    sel = v222.select_first_valid(
        cands, runner, carrier, slot, tms, opps, self_unum, offside, evaluate_all=True
    )
    logged = dec.get("candidates") or []
    gen_ok = True
    val_ok = True
    details = []
    n = min(len(cands), len(logged))
    for i in range(n):
        lc = logged[i]
        rc = sel["candidates"][i]
        lpos = as_vec(lc.get("target") or lc.get("pos"))
        rpos = rc["pos"]
        d = fr.dist(lpos, rpos) if lpos else 1e9
        fail_l = lc.get("first_failure") or ""
        fail_r = rc.get("first_failure") or ""
        if fail_l in (None,):
            fail_l = ""
        if fail_r is None:
            fail_r = ""
        g = d <= TOL
        v = (bool(lc.get("valid")) == bool(rc.get("valid"))) and (
            (not lc.get("valid") and str(fail_l) == str(fail_r)) or bool(lc.get("valid"))
        )
        gen_ok = gen_ok and g
        val_ok = val_ok and v
        details.append({"index": i, "gen_ok": g, "val_ok": v, "dist": d, "fail_l": fail_l, "fail_r": fail_r})
    if len(cands) != len(logged):
        # early-stop logs fewer candidates; generation positions must match prefix
        pass

    log_sel = int(dec.get("selected_index") if dec.get("selected_index") is not None else -1)
    repro_sel = sel["selected"]["index"] if sel["selected"] else -1
    sel_ok = log_sel == repro_sel
    tgt_ok = True
    if sel["selected"] and as_vec(dec.get("selected_target")):
        tgt_ok = fr.dist(sel["selected"]["pos"], as_vec(dec.get("selected_target"))) <= TOL

    return {
        "ok": gen_ok and val_ok and sel_ok and tgt_ok,
        "generation_ok": gen_ok,
        "validation_ok": val_ok,
        "selection_ok": sel_ok,
        "target_ok": tgt_ok,
        "log_selected_index": log_sel,
        "repro_selected_index": repro_sel,
        "mode": ev.get("mode"),
        "carrier_unum": ev.get("carrier_unum"),
        "self_unum": self_unum,
        "p9_shadow_selectable": ev.get("p9_shadow_selectable"),
        "details": details,
    }


def summarize(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    rows = [reproduce(e) for e in events]
    n = len(rows)
    if n == 0:
        return {
            "n_events": 0,
            "generation_parity": None,
            "validation_parity": None,
            "selection_parity": None,
            "overall_parity": None,
            "pass": False,
            "by_mode": {},
            "by_runner": {},
            "by_carrier9": {},
        }

    def rate(key: str) -> float:
        return sum(1 for r in rows if r.get(key)) / n

    by_mode: Dict[str, Counter] = {}
    for e, r in zip(events, rows):
        m = str(e.get("mode") or "?")
        by_mode.setdefault(m, Counter())
        by_mode[m]["n"] += 1
        by_mode[m]["ok"] += int(bool(r.get("ok")))

    return {
        "n_events": n,
        "generation_parity": rate("generation_ok"),
        "validation_parity": rate("validation_ok"),
        "selection_parity": rate("selection_ok"),
        "target_parity": rate("target_ok"),
        "overall_parity": rate("ok"),
        "pass": all(
            abs(rate(k) - 1.0) < 1e-12
            for k in ("generation_ok", "validation_ok", "selection_ok", "target_ok")
        )
        if n
        else False,
        "by_mode": {k: dict(v) for k, v in by_mode.items()},
        "selected_count": sum(1 for e in events if (e.get("decision") or {}).get("selected_index", -1) >= 0),
        "no_valid_count": sum(
            1 for e in events if (e.get("decision") or {}).get("search_result") == "no_valid_candidate"
        ),
        "p9_selectable_count": sum(1 for e in events if e.get("p9_shadow_selectable")),
        "rows": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    events = load_events(args.paths)
    summary = summarize(events)
    text = json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2) + "\n")
    return 0 if summary.get("pass") or summary.get("n_events") == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
