#!/usr/bin/env python3
"""Offline feasibility for within-match possession-randomized V2.2.2 design.

Read-only over the clean acquire archive. Does NOT estimate causal effects
under simulated arms — only enrollment / washout / exposure counts.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_advanced_support_feasible_region as fr  # noqa: E402
import analyze_advanced_support_v222_p9_behavior as p9b  # noqa: E402

ARCHIVE = Path.home() / (
    "Desktop/pv_debug_archives/advanced_support_v222_worldmodel_shadow_clean_20260927_195509/acquire"
)
OUT_DIR = Path("docs/game_analysis/advanced_support_v222_possession_randomized")
POS_DIST = 2.5  # frozen likely_possession_ball_dist_m
OUTCOME_WINDOW = 15  # frozen POST15
DEFAULT_WASHOUT = 15  # cycles after possession end / outcome window end
Vec = Tuple[float, float]


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def match_dirs(archive: Path) -> List[Tuple[str, str, Path]]:
    out = []
    for b in sorted(archive.glob("block_*")):
        if not b.is_dir() or b.name.startswith("invalid"):
            continue
        for arm in ("control", "experiment"):
            ad = b / arm
            if not ad.is_dir():
                continue
            for md in sorted(ad.glob("match_*")):
                if md.is_dir() and (md / "support_analysis.jsonl").is_file():
                    out.append((b.name, arm, md))
    return out


def is_eligible_dump(r: Dict[str, Any]) -> bool:
    """First-pass eligibility from WM dump: P9 carrier + F15 selectable selection."""
    if r.get("type") != "v222_worldmodel_shadow":
        return False
    if int(r.get("carrier_unum") or 0) != 9:
        return False
    if str(r.get("playmode") or "") != "play_on":
        return False
    dec = r.get("decision") or {}
    idx = dec.get("selected_index")
    selected = idx is not None and int(idx) >= 0
    # Either applied or shadow-would-select path
    if not selected:
        return False
    if r.get("mode") == "control_shadow":
        return bool(r.get("p9_shadow_selectable") or dec.get("shadow_would_select") or selected)
    if r.get("mode") == "experiment_applied":
        return bool(dec.get("assignment_created") or selected)
    return selected


def possession_segments(
    rcg: fr.RcgIndex,
    side: str,
    play_on_cycles: set[int],
) -> List[Dict[str, Any]]:
    """Build contiguous P9 possession segments on PlayOn using frozen 2.5m ball gate."""
    rcg.build()
    all_cycles = sorted(rcg._by_cycle.keys())
    cycles = [c for c in all_cycles if c in play_on_cycles] if play_on_cycles else all_cycles
    segs = []
    cur = None
    for c in cycles:
        frame = p9b.rcg_frame(rcg, c, side)
        if not frame:
            if cur is not None:
                segs.append(cur)
                cur = None
            continue
        has = p9b.likely_p9_possession(frame, {"likely_possession_ball_dist_m": POS_DIST})
        # end if opponent clearly closer while ball far from P9
        if frame.get("ball") and 9 in frame.get("teammates", {}):
            ball = frame["ball"]
            p9 = frame["teammates"][9]
            if fr.dist(ball, p9) > 4.0:
                opp = fr.nearest_opponent(frame.get("opponents") or {}, ball)
                if opp < fr.dist(ball, p9) - 0.5:
                    has = False
        if has:
            if cur is None:
                cur = {"start": c, "end": c, "cycles": [c]}
            else:
                if c <= cur["end"] + 2:
                    cur["end"] = c
                    cur["cycles"].append(c)
                else:
                    segs.append(cur)
                    cur = {"start": c, "end": c, "cycles": [c]}
        else:
            if cur is not None:
                segs.append(cur)
                cur = None
    if cur is not None:
        segs.append(cur)
    return segs


def play_on_set(md: Path, rcg: fr.RcgIndex) -> set[int]:
    rcg.build()
    max_c = max(rcg._by_cycle.keys()) if rcg._by_cycle else 0
    pms = []
    try:
        text = Path(p9b.find_rcg(md)).read_text(encoding="utf-8", errors="replace")
        pms = [(int(a), b) for a, b in re.findall(r"\(playmode\s+(\d+)\s+(\S+)\)", text)]
    except Exception:
        pms = []
    if not pms:
        return set(rcg._by_cycle.keys())
    on = set()
    pm_by = {c: m for c, m in pms}
    last = "before_kick_off"
    for c in range(1, max_c + 1):
        if c in pm_by:
            last = pm_by[c]
        if last == "play_on":
            on.add(c)
    return on


def build_permuted_blocks(n: int, seed: int, block_size: int = 4) -> List[str]:
    """Pre-generate T/C labels with small permuted blocks (balanced)."""
    rng = random.Random(seed)
    labels: List[str] = []
    half = block_size // 2
    while len(labels) < n:
        block = ["TREATMENT_APPLY"] * half + ["CONTROL_SHADOW"] * (block_size - half)
        rng.shuffle(block)
        labels.extend(block)
    return labels[:n]


def analyze_match(
    block: str,
    arm: str,
    md: Path,
    washout: int,
) -> Dict[str, Any]:
    side = p9b.load_side(md)
    rcg_path = p9b.find_rcg(md)
    if not rcg_path:
        return {"block": block, "arm": arm, "match": md.name, "error": "no_rcg"}
    rcg = fr.RcgIndex(rcg_path)
    play_on = play_on_set(md, rcg)
    segs = possession_segments(rcg, side, play_on)

    dumps = [r for r in load_jsonl(md / "support_analysis.jsonl") if is_eligible_dump(r)]
    dumps.sort(key=lambda r: int(r.get("cycle") or -1))

    # map cycle -> eligible dump(s)
    by_cycle: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for r in dumps:
        by_cycle[int(r["cycle"])].append(r)

    possessions = []
    eligible_possessions = 0
    enrolled = []
    excluded = Counter()
    last_lock_until = -10**9

    for i, seg in enumerate(segs):
        # skip tiny blips
        if seg["end"] - seg["start"] < 2:
            excluded["possession_too_short"] += 1
            continue
        # find first eligible dump inside possession
        first = None
        for c in range(seg["start"], seg["end"] + 1):
            if c in by_cycle:
                first = by_cycle[c][0]
                break
        poss = {
            "possession_id": f"{block}|{arm}|{md.name}|{i}|{seg['start']}",
            "start": seg["start"],
            "end": seg["end"],
            "duration": seg["end"] - seg["start"] + 1,
            "eligible": first is not None,
        }
        possessions.append(poss)
        if first is None:
            excluded["no_f15_selectable_in_possession"] += 1
            continue
        eligible_possessions += 1
        elig_c = int(first["cycle"])
        # washout / overlap lock
        if elig_c <= last_lock_until:
            excluded["washout_or_active_window"] += 1
            continue
        # outcome window must fit before hard stop if possible
        room = True
        # still enroll under ITT even if truncated later; flag observability
        observable = (elig_c + OUTCOME_WINDOW) <= max(play_on) if play_on else False
        dec = first.get("decision") or {}
        runner = int(first.get("self_unum") or 0)
        trial = {
            "possession_id": poss["possession_id"],
            "eligible_cycle": elig_c,
            "runner_unum": runner,
            "target": dec.get("selected_target") or dec.get("shadow_target"),
            "slot": dec.get("ideal_slot"),
            "observable_full_window": observable,
            "possession_end": seg["end"],
            "outcome_window_end": elig_c + OUTCOME_WINDOW,
        }
        enrolled.append(trial)
        # lock until max(poss end, outcome window) + washout
        last_lock_until = max(seg["end"], elig_c + OUTCOME_WINDOW) + washout

    return {
        "block": block,
        "arm_source_match": arm,  # which historical match supplied the timeline
        "match": md.name,
        "n_p9_possessions": len(possessions),
        "n_eligible_possessions": eligible_possessions,
        "n_enrolled": len(enrolled),
        "n_excluded": dict(excluded),
        "n_observable_enrolled": sum(1 for t in enrolled if t["observable_full_window"]),
        "runners": dict(Counter(t["runner_unum"] for t in enrolled)),
        "enrolled": enrolled,
        "possession_durations": [p["duration"] for p in possessions],
        "median_poss_dur": (
            sorted(p["duration"] for p in possessions)[len(possessions) // 2]
            if possessions
            else None
        ),
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    all_trials = []
    for washout in (10, 15, 20, 30):
        block_rows = []
        trials = []
        for block, arm, md in match_dirs(ARCHIVE):
            # For prospective design feasibility, each clean match is an independent
            # timeline where eligibility can be observed. Prefer experiment matches
            # (V222 search actually ran) AND control (shadow selectable) separately.
            row = analyze_match(block, arm, md, washout=washout)
            block_rows.append(row)
            for t in row.get("enrolled") or []:
                trials.append({**t, "block": block, "source_arm": arm, "match": md.name})
        summary = {
            "washout_cycles": washout,
            "n_matches": len(block_rows),
            "total_possessions": sum(r.get("n_p9_possessions") or 0 for r in block_rows),
            "total_eligible": sum(r.get("n_eligible_possessions") or 0 for r in block_rows),
            "total_enrolled": sum(r.get("n_enrolled") or 0 for r in block_rows),
            "total_observable": sum(r.get("n_observable_enrolled") or 0 for r in block_rows),
            "per_match": [
                {
                    "block": r["block"],
                    "source_arm": r.get("arm_source_match"),
                    "match": r.get("match"),
                    "posses_p9": r.get("n_p9_possessions"),
                    "eligible": r.get("n_eligible_possessions"),
                    "enrolled": r.get("n_enrolled"),
                    "excluded": r.get("n_excluded"),
                    "observable": r.get("n_observable_enrolled"),
                    "runners": r.get("runners"),
                }
                for r in block_rows
                if "error" not in r
            ],
        }
        # randomization rehearsal (not for causal estimate)
        labels = build_permuted_blocks(len(trials), seed=20260928, block_size=4)
        t_count = sum(1 for x in labels if x == "TREATMENT_APPLY")
        c_count = sum(1 for x in labels if x == "CONTROL_SHADOW")
        summary["randomization_rehearsal"] = {
            "method": "permuted_blocks_size_4",
            "seed": 20260928,
            "n_trials": len(trials),
            "n_T": t_count,
            "n_C": c_count,
        }
        # duration estimates: historical match wall ~750s with ~enrolled per match
        enrolled_per_match = [
            r["enrolled"] for r in summary["per_match"] if r["enrolled"] is not None
        ]
        mean_e = (sum(enrolled_per_match) / len(enrolled_per_match)) if enrolled_per_match else 0
        summary["exposure"] = {
            "mean_enrolled_per_match": mean_e,
            "matches_for_20_per_arm": math.ceil((20 * 2) / mean_e) if mean_e > 0 else None,
            "matches_for_30_per_arm": math.ceil((30 * 2) / mean_e) if mean_e > 0 else None,
            "matches_for_50_per_arm": math.ceil((50 * 2) / mean_e) if mean_e > 0 else None,
            # each match ~750s wall under safe_kickoff full lifecycle
            "wall_seconds_per_match": 750,
            "wall_hours_20_per_arm": (math.ceil((20 * 2) / mean_e) * 750 / 3600) if mean_e > 0 else None,
            "wall_hours_30_per_arm": (math.ceil((30 * 2) / mean_e) * 750 / 3600) if mean_e > 0 else None,
            "wall_hours_50_per_arm": (math.ceil((50 * 2) / mean_e) * 750 / 3600) if mean_e > 0 else None,
        }
        rows.append(summary)
        if washout == DEFAULT_WASHOUT:
            all_trials = trials
            primary = summary

    # Also experiment-only view (closest to prospective V222-on search)
    exp_only = [r for r in primary["per_match"] if r["source_arm"] == "experiment"]
    ctrl_only = [r for r in primary["per_match"] if r["source_arm"] == "control"]

    def agg(subset):
        n = len(subset)
        e = sum(r["enrolled"] or 0 for r in subset)
        return {
            "n_matches": n,
            "sum_enrolled": e,
            "mean_enrolled": (e / n) if n else 0,
            "sum_eligible": sum(r["eligible"] or 0 for r in subset),
            "sum_possessions": sum(r["posses_p9"] or 0 for r in subset),
            "sum_observable": sum(r["observable"] or 0 for r in subset),
        }

    out = {
        "archive": str(ARCHIVE),
        "definitions": {
            "possession_ball_dist_m": POS_DIST,
            "outcome_window_cycles": OUTCOME_WINDOW,
            "default_washout_cycles": DEFAULT_WASHOUT,
            "eligibility": "P9 carrier + play_on + F15 selected_index>=0 (shadow or applied dump)",
            "enrollment": "first eligible dump cycle inside P9 possession; lock until max(poss_end, elig+15)+washout",
            "note": "Simulated enrollment only; historical T/C arms not used as causal contrast",
        },
        "by_washout": rows,
        "primary_washout_15": primary,
        "experiment_matches_only": agg(exp_only),
        "control_matches_only": agg(ctrl_only),
        "combined_all_matches": agg(primary["per_match"]),
        "n_trials_listed_washout_15": len(all_trials),
        "runner_mix_enrolled_washout_15": dict(Counter(t["runner_unum"] for t in all_trials)),
        "block_table_washout_15": primary["per_match"],
    }
    # fingerprint
    h = hashlib.sha256()
    for p in sorted(ARCHIVE.rglob("support_analysis.jsonl")):
        h.update(str(p.relative_to(ARCHIVE)).encode())
        h.update(p.read_bytes()[:2000])  # prefix for speed; full sizes below
    out["archive_fingerprint_prefix"] = h.hexdigest()
    (OUT_DIR / "OFFLINE_FEASIBILITY.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({
        "washout_15_enrolled_all_matches": primary["total_enrolled"],
        "mean_enrolled_per_match": primary["exposure"]["mean_enrolled_per_match"],
        "exp_only": agg(exp_only),
        "ctrl_only": agg(ctrl_only),
        "hours_30_per_arm": primary["exposure"]["wall_hours_30_per_arm"],
        "hours_50_per_arm": primary["exposure"]["wall_hours_50_per_arm"],
        "by_washout_enrolled": {r["washout_cycles"]: r["total_enrolled"] for r in rows},
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
