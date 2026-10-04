#!/usr/bin/env python3
"""P9 u11 short escape positional sanity analysis."""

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

EVENT_TYPES = (
    "p9_u11_short_escape_trigger",
    "p9_u11_short_escape_assignment_created",
    "p9_u11_short_escape_assignment_executed",
    "p9_u11_short_escape_assignment_reached",
    "p9_u11_short_escape_handoff_extended",
    "p9_u11_short_escape_assignment_released",
    "p9_u11_short_escape_assignment_expired",
    "p9_u11_short_escape_chain_followup",
)

DRYRUN_BASELINE = {
    "u11_near_pct": 83.0,
    "u11_marked_pct": 54.0,
    "u11_gen_pct": 8.0,
    "u11_safe_pct": 5.0,
    "backward_pct": 71.0,
    "phys_feasible_pct": 25.0,
    "best_slot": "C_dx+3_in8",
    "best_phys_gate": 62.0,
}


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


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def scan_batch(root: str) -> dict[str, Any]:
    stats: dict[str, Any] = {
        "matches": [],
        "events": Counter(),
        "followups": [],
        "mark_adjust": 0,
        "release": Counter(),
        "skip": Counter(),
        "reject": Counter(),
        "pocket": defaultdict(list),
        "horizon_pocket": Counter(),
        "horizon_dist": defaultdict(list),
        "horizon_mark": defaultdict(list),
    }
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        match = os.path.basename(md)
        stats["matches"].append(match)
        rows: list[dict] = []
        for f in glob.glob(os.path.join(md, "**", "*.jsonl"), recursive=True):
            rows.extend(load_jsonl(f))
        for r in rows:
            t = r.get("type", "")
            if t in EVENT_TYPES:
                stats["events"][t] += 1
            if t == "p9_u11_short_escape_assignment_created":
                if r.get("mark_adjustment_applied"):
                    stats["mark_adjust"] += 1
            if t == "p9_u11_short_escape_assignment_released":
                stats["release"][r.get("release_reason", "unknown")] += 1
            if t.endswith("_skip") and r.get("skip_reason"):
                stats["skip"][r["skip_reason"]] += 1
            if t == "p9_u11_short_escape_chain_followup":
                stats["followups"].append(r)
                h = int(r.get("horizon", -1))
                if r.get("u11_in_pocket"):
                    stats["horizon_pocket"][h] += 1
                if r.get("u11_distance_to_target") is not None:
                    stats["horizon_dist"][h].append(float(r["u11_distance_to_target"]))
                if r.get("u11_mark_dist") is not None:
                    stats["horizon_mark"][h].append(float(r["u11_mark_dist"]))
                if r.get("reject_reason"):
                    stats["reject"][r["reject_reason"]] += 1
    return stats


def followup_agg(followups: list[dict]) -> dict[str, Any]:
    n = len(followups) or 1
    gen = sum(1 for r in followups if r.get("pass_generated"))
    safe = sum(1 for r in followups if r.get("pass_safe"))
    sel = sum(1 for r in followups if r.get("pass_selected"))
    phys = sum(1 for r in followups if r.get("physical_gate_passed"))
    backward = sum(
        1 for r in followups if r.get("pass_direction_class") == "backward"
    )
    lateral_bad = sum(
        1
        for r in followups
        if r.get("pass_direction_class") == "lateral"
        and not r.get("physical_gate_passed")
    )
    return {
        "n": len(followups),
        "gen": gen,
        "safe": safe,
        "sel": sel,
        "phys": phys,
        "backward": backward,
        "lateral_bad": lateral_bad,
        "gen_pct": 100.0 * gen / n,
        "safe_pct": 100.0 * safe / n,
        "phys_pct": 100.0 * phys / n,
        "backward_pct": 100.0 * backward / max(gen, 1),
    }


def load_runtime_flags(root: str) -> list[dict]:
    out: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        rs = os.path.join(md, "runtime_settings", "pimentao_verde.json")
        if not os.path.isfile(rs):
            continue
        with open(rs, encoding="utf-8") as f:
            off = json.load(f).get("OffensiveMove", {})
        out.append(
            {
                "u11_escape": off.get("UseP9U11ShortEscapeSupport"),
                "dx": off.get("P9U11ShortEscapeDx"),
                "inward": off.get("P9U11ShortEscapeInward"),
                "presupport_u10": off.get("UseP9HalfSpaceSupportPreSupportU10"),
                "preference": off.get("UseP9U10WingEscapePreference"),
            }
        )
    return out


def load_validation(root: str) -> list[dict]:
    out: list[dict] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        vp = os.path.join(md, "archive_validation.json")
        if os.path.isfile(vp):
            with open(vp, encoding="utf-8") as f:
                v = json.load(f)
            v["_match"] = os.path.basename(md)
            out.append(v)
    return out


def print_report(root: str, prior: str | None, build_ok: bool) -> None:
    print("=" * 72)
    print("P9U11ShortEscapeSanity")
    print("=" * 72)

    print("\nA. Build result")
    print(f"  {'OK' if build_ok else 'FAILED'} (see {root}/build.log)")

    print("\nB. Sanity folder")
    print(f"  {root}")
    meta = os.path.join(root, "arm_meta.json")
    if os.path.isfile(meta):
        with open(meta, encoding="utf-8") as f:
            print(f"  meta: {json.load(f)}")

    print("\nC. Runtime flag audit")
    flags = load_runtime_flags(root)
    if not flags:
        print("  (no runtime_settings snapshots)")
    else:
        bad = [f for f in flags if f.get("u11_escape") is not True]
        print(f"  matches with snapshots: {len(flags)}")
        print(f"  u11_escape true: {len(flags) - len(bad)}/{len(flags)}")
        if bad:
            print(f"  WARNING: {len(bad)} matches without u11_escape=true")
        pref_on = sum(1 for f in flags if f.get("preference") or f.get("presupport_u10"))
        print(f"  preference/presupport_u10 on: {pref_on} (expect 0)")

    print("\nD. Match validation")
    vals = load_validation(root)
    valid = sum(1 for v in vals if v.get("valid", v.get("is_valid")))
    print(f"  matches: {len(vals)} | valid: {valid}/{len(vals)}")

    st = scan_batch(root)
    fu = followup_agg(st["followups"])

    print("\nE. Assignment stats")
    for k in (
        "p9_u11_short_escape_trigger",
        "p9_u11_short_escape_assignment_created",
        "p9_u11_short_escape_assignment_executed",
        "p9_u11_short_escape_assignment_reached",
        "p9_u11_short_escape_handoff_extended",
        "p9_u11_short_escape_assignment_released",
        "p9_u11_short_escape_assignment_expired",
    ):
        print(f"  {k}: {st['events'].get(k, 0)}")
    print(f"  mark_adjustment_applied (created): {st['mark_adjust']}")
    if st["release"]:
        print(f"  release reasons: {dict(st['release'].most_common())}")
    if st["skip"]:
        print(f"  skip reasons: {dict(st['skip'].most_common(8))}")

    print("\nF. Handoff/pocket")
    for h in (0, 1, 3):
        dists = st["horizon_dist"].get(h, [])
        marks = st["horizon_mark"].get(h, [])
        print(
            f"  +{h}: pocket={st['horizon_pocket'].get(h, 0)} "
            f"med_dist={statistics.median(dists):.1f}m"
            if dists
            else f"  +{h}: pocket={st['horizon_pocket'].get(h, 0)}"
        )
        if marks:
            print(f"       med_mark={statistics.median(marks):.1f}m")

    print("\nG. p9→u11 candidate (chain_followup)")
    print(
        f"  generated={fu['gen']}/{fu['n']} ({fu['gen_pct']:.1f}%) | "
        f"safe={fu['safe']}/{fu['n']} ({fu['safe_pct']:.1f}%) | "
        f"selected={fu['sel']}"
    )
    if st["reject"]:
        print(f"  rejection reasons: {dict(st['reject'].most_common(8))}")

    print("\nH. Physical proxy")
    print(
        f"  physical_gate_passed={fu['phys']}/{fu['n']} ({fu['phys_pct']:.1f}%) | "
        f"backward (gen)={fu['backward']}/{max(fu['gen'],1)} | "
        f"lateral_bad={fu['lateral_bad']}"
    )

    print("\nI. Possession follow-up (from chain_followup)")
    if st["followups"]:
        poss = sum(1 for r in st["followups"] if r.get("possession_kept"))
        print(f"  possession_kept (p9 kickable at horizon): {pct(poss, len(st['followups']))}")

    print("\nJ. Comparação com u11 atual (dry-run baseline)")
    b = DRYRUN_BASELINE
    print(f"  dry-run slot: {b['best_slot']} phys_gate={b['best_phys_gate']}%")
    print(f"  gen: {b['u11_gen_pct']:.0f}% → sanity {fu['gen_pct']:.1f}%")
    print(f"  safe: {b['u11_safe_pct']:.0f}% → sanity {fu['safe_pct']:.1f}%")
    print(f"  backward: {b['backward_pct']:.0f}% → sanity {fu['backward_pct']:.1f}% (of generated)")
    print(f"  phys_feasible: {b['phys_feasible_pct']:.0f}% → sanity {fu['phys_pct']:.1f}%")

    print("\nK. Diagnóstico")
    created = st["events"].get("p9_u11_short_escape_assignment_created", 0)
    reached = st["events"].get("p9_u11_short_escape_assignment_reached", 0)
    viable = fu["safe"] >= 3 and fu["phys_pct"] >= 30.0
    print(f"  assignments created/reached: {created}/{reached}")
    print(f"  u11 short escape viável? {'parcial/sim' if viable or created >= 3 else 'ainda não'}")
    print(f"  slot dx+3/in8 em runtime? assignments={created} pocket@+3={st['horizon_pocket'].get(3, 0)}")
    marked_skip = st["skip"].get("slot_marked_or_invalid", 0)
    print(f"  marcação ainda bloqueia? skip slot_marked={marked_skip} reject marked={st['reject'].get('receiver_marked', 0)}")

    print("\nL. Próximo passo recomendado")
    if viable:
        print("  - Sanity maior ou A/B posicional pequeno (sem preferência/scoring).")
    elif reached >= 2 and fu["gen"] > fu["safe"]:
        print("  - u11 chega ao pocket mas passe não fica safe: melhorar unmark/scape.")
    elif created < 2:
        print("  - Poucos assignments: revisar trigger/gates ou ampliar batch.")
    else:
        print("  - Pausar u11 slot; olhar u8/linha coletiva ou incentivo drible lateral p9.")
    print("  - Não ativar preferência/scoring neste estágio.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("sanity_root")
    parser.add_argument("--prior-companion", default="")
    args = parser.parse_args()
    build_ok = os.path.isfile(os.path.join(args.sanity_root, "build.log"))
    if build_ok:
        with open(os.path.join(args.sanity_root, "build.log"), encoding="utf-8", errors="replace") as f:
            build_ok = "error" not in f.read().lower()[-500:]
    print_report(args.sanity_root, args.prior_companion or None, build_ok)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
