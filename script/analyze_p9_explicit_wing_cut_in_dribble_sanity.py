#!/usr/bin/env python3
"""P9ExplicitWingCutInDribbleCandidates sanity — sections A–L."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from analyze_p9_wing_advance_companion_audit import (  # noqa: E402
    lane_from_y,
    pct,
)

HORIZONS = (1, 3, 5, 10)
GENERATOR_AUDIT = "/tmp/pv_debug/p9_wing_dribble_generator_tiebreak_audit.txt"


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


def valid_matches(root: str) -> list[str]:
    out: list[str] = []
    for md in sorted(glob.glob(os.path.join(root, "match_*"))):
        vf = os.path.join(md, "archive_validation.json")
        if os.path.isfile(vf):
            with open(vf, encoding="utf-8") as f:
                if json.load(f).get("valid"):
                    out.append(md)
        elif glob.glob(os.path.join(md, "player_09_decision.jsonl")):
            out.append(md)
    return out


def dedupe_audit(rows: list[dict]) -> list[dict]:
    by: dict[int, dict] = {}
    for r in rows:
        if r.get("followup_complete"):
            continue
        c = int(r.get("cycle", -1))
        if c < 0:
            continue
        by[c] = r
    return list(by.values())


def load_audit_rows(root: str) -> list[dict]:
    rows: list[dict] = []
    for md in valid_matches(root):
        rows.extend(
            r
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
            if r.get("type") == "p9_explicit_wing_cut_in_candidate_audit"
        )
    return dedupe_audit(rows)


def followup_row(rows: list[dict], cycle: int) -> dict | None:
    for r in rows:
        if r.get("followup_complete") and int(r.get("cycle", -1)) == cycle:
            return r
    return None


def prog_index(match_dir: str) -> dict[int, dict]:
    idx: dict[int, dict] = {}
    for r in load_jsonl(os.path.join(match_dir, "progression_analysis.jsonl")):
        if r.get("type") == "offensive_progression_snapshot" and isinstance(r.get("cycle"), int):
            idx[int(r["cycle"])] = r
    return idx


def horizon_metric(rows: list[dict], all_rows: list[dict], key: str, h: int) -> tuple[int, int]:
    n = 0
    hit = 0
    for r in rows:
        if not r.get("trigger_matched"):
            continue
        fu = r.get(f"followup_after_{h}")
        if not fu:
            fu_row = followup_row(all_rows, int(r["cycle"]))
            if fu_row:
                fu = fu_row.get(f"followup_after_{h}")
        if not fu:
            continue
        n += 1
        if fu.get(key):
            hit += 1
    return hit, n


def print_report(root: str, prior_audit: str) -> str:
    lines: list[str] = []
    w = lines.append
    matches = valid_matches(root)
    all_rows = load_audit_rows(root)
    for md in matches:
        all_rows.extend(
            r
            for r in load_jsonl(os.path.join(md, "player_09_decision.jsonl"))
            if r.get("type") == "p9_explicit_wing_cut_in_candidate_audit" and r.get("followup_complete")
        )
    rows = dedupe_audit(
        [r for r in all_rows if not r.get("followup_complete")]
    )

    w("=" * 72)
    w("P9ExplicitWingCutInDribbleCandidates — Sanity Report")
    w("=" * 72)

    w("\n## A. Build result")
    build_log = os.path.join(root, "build.log")
    w(f"  build.log: {build_log}")
    w(f"  exists: {os.path.isfile(build_log)}")

    w("\n## B. Sanity folders")
    w(f"  root: {root}")
    w(f"  valid matches: {len(matches)}")
    for md in matches:
        w(f"    {os.path.basename(md)}")

    w("\n## C. Runtime flag audit")
    meta = os.path.join(root, "arm_meta.json")
    if os.path.isfile(meta):
        w(f"  {open(meta, encoding='utf-8').read().strip()}")

    w("\n## D. Match validation")
    for md in matches:
        vf = os.path.join(md, "archive_validation.json")
        if os.path.isfile(vf):
            v = json.load(open(vf, encoding="utf-8"))
            w(f"  {os.path.basename(md)}: valid={v.get('valid')}")

    w("\n## E. Trigger/candidate generation")
    triggered = [r for r in rows if r.get("trigger_matched")]
    skips = Counter(str(r.get("trigger_skip_reason") or "") for r in rows if not r.get("trigger_matched"))
    w(f"  audit cycles: {len(rows)}")
    w(f"  trigger_matched: {len(triggered)}")
    w(f"  skip reasons: {dict(skips)}")
    if triggered:
        w(f"  avg original wing pool: {statistics.mean(r.get('original_wing_candidates_count', 0) for r in triggered):.1f}")
        w(f"  avg original half_space pool: {statistics.mean(r.get('original_half_space_candidates_count', 0) for r in triggered):.1f}")
        w(f"  total explicit generated: {sum(r.get('explicit_candidates_generated', 0) for r in triggered)}")
        w(f"  total explicit accepted: {sum(r.get('explicit_candidates_accepted', 0) for r in triggered)}")
        w(f"  total explicit rejected: {sum(r.get('explicit_candidates_rejected', 0) for r in triggered)}")
    reject = Counter()
    for r in triggered:
        for c in r.get("explicit_candidates") or []:
            if not c.get("safety_passed"):
                reject[str(c.get("reject_reason") or "unknown")] += 1
    w(f"  reject reasons: {dict(reject)}")

    w("\n## F. Selection")
    selected_explicit = [r for r in triggered if r.get("selected_is_explicit_cut_in")]
    w(f"  explicit selected count: {len(selected_explicit)}")
    ranks = [c.get("rank") for r in triggered for c in (r.get("explicit_candidates") or []) if c.get("rank", 0) > 0]
    if ranks:
        w(f"  explicit rank when in pool: med={statistics.median(ranks):.0f} min={min(ranks)} max={max(ranks)}")
    for r in selected_explicit[:5]:
        w(
            f"  cycle {r.get('cycle')}: lane={r.get('selected_lane')} score={r.get('selected_score'):.2f} "
            f"reduction={r.get('selected_abs_y_reduction'):.1f}"
        )
    not_sel = [r for r in triggered if not r.get("selected_is_explicit_cut_in") and r.get("explicit_candidates_accepted", 0) > 0]
    w(f"  cycles with explicit in pool but not selected: {len(not_sel)}")
    if not_sel:
        after = Counter(str(r.get("selected_after") or "") + "/" + str(r.get("selected_lane") or "") for r in not_sel)
        w(f"  winner distribution: {dict(after)}")

    w("\n## G. Safety")
    safe_acc = sum(1 for r in triggered for c in (r.get("explicit_candidates") or []) if c.get("safety_passed"))
    rej_risky = sum(1 for r in triggered for c in (r.get("explicit_candidates") or []) if not c.get("safety_passed"))
    w(f"  accepted safety_passed rows: {safe_acc}")
    w(f"  rejected rows: {rej_risky}")
    w(f"  opponent_can_reach rejects: {reject.get('opponent_can_reach', 0)}")
    w(f"  path_blocked rejects: {reject.get('path_blocked', 0)}")
    lost_sel = 0
    for r in selected_explicit:
        fu = followup_row(all_rows, int(r["cycle"]))
        if fu and fu.get("followup_after_3", {}).get("lost"):
            lost_sel += 1
    w(f"  lost@+3 after explicit selected: {lost_sel}/{len(selected_explicit) or 1}")

    w("\n## H. P9 wing behavior (triggered cycles)")
    sel_after = Counter(str(r.get("selected_after") or "") for r in triggered)
    sel_lane = Counter(str(r.get("selected_lane") or "") for r in triggered)
    w(f"  selected_after: {dict(sel_after)}")
    w(f"  selected_lane: {dict(sel_lane)}")

    w("\n## I. Follow-up")
    for h in HORIZONS:
        lk, n = horizon_metric(triggered, all_rows, "lost", h)
        tr, _ = horizon_metric(triggered, all_rows, "trap", h)
        st, _ = horizon_metric(triggered, all_rows, "stagnant", h)
        bw, _ = horizon_metric(triggered, all_rows, "ball_wing", h)
        hs, _ = horizon_metric(triggered, all_rows, "ball_half_space_center", h)
        w(
            f"  +{h}: kept={pct(n - lk, n)} lost={pct(lk, n)} trap={pct(tr, n)} "
            f"stagnant={pct(st, n)} wing={pct(bw, n)} hs/center={pct(hs, n)} (n={n})"
        )

    w("\n## J. Diagnóstico")
    total_acc = sum(r.get("explicit_candidates_accepted", 0) for r in triggered)
    total_sel = len(selected_explicit)
    w(f"  candidatos entram no pool? {'SIM' if total_acc >= 20 else 'PARCIAL/NAO'} ({total_acc} accepted)")
    w(f"  são seguros? {pct(safe_acc, safe_acc + rej_risky)} accepted vs rejected")
    w(f"  selecionados naturalmente? {total_sel} explicit selected")
    if not_sel and total_sel == 0:
        w("  → perdem por score/ball_x (evaluator) — candidatos no pool mas wing vence")
    if total_sel > 0:
        leaves = sum(1 for r in selected_explicit if str(r.get("selected_lane")) != "wing")
        w(f"  → selected explicit leaves wing: {leaves}/{total_sel}")

    w("\n## K. Critérios PASS/FAIL")
    acc_ok = total_acc >= 20
    sel_ok = total_sel >= 3
    lost3, n3 = horizon_metric(selected_explicit, all_rows, "lost", 3)
    hs3, _ = horizon_metric(triggered, all_rows, "ball_half_space_center", 3)
    tr3, _ = horizon_metric(triggered, all_rows, "trap", 3)
    w(f"  explicit accepted >= 20: {acc_ok} ({total_acc})")
    w(f"  explicit selected >= 3: {sel_ok} ({total_sel})")
    w(f"  lost@+3 on selected explicit: {lost3}/{len(selected_explicit) or 1}")
    w(f"  ball hs/center +3 (triggered): {pct(hs3, len(triggered) or 1)}")
    w(f"  trap +3 (triggered): {pct(tr3, len(triggered) or 1)}")
    if acc_ok and sel_ok and lost3 <= max(1, total_sel // 2):
        w("  **PASS** — candidatos entram, alguns selecionados, lost não explode")
    elif acc_ok and total_sel == 0:
        w("  **PARTIAL** — pool OK mas evaluator não escolhe explicit → próximo: dry-run reward/lane-aware")
    elif not acc_ok:
        w("  **FAIL** — candidatos quase nunca aceitos → ajustar safety/gerador")
    else:
        w("  **FAIL/MARGINAL** — revisar lost/trap")

    w("\n## L. Próximo passo")
    if acc_ok and total_sel == 0:
        w("  → dry-run reward half-space ou lane-aware evaluator (sem implementar agora)")
    elif acc_ok and sel_ok:
        w("  → candidato a A/B pequeno do explicit cut-in (futuro)")
    elif not acc_ok:
        w("  → pausar e documentar limitação estrutural / relaxar gates")
    else:
        w("  → ajustar gerador/logs antes de continuar")
    w(f"  prior audit: {prior_audit}")

    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("sanity_root")
    p.add_argument("--prior-audit", default=GENERATOR_AUDIT)
    args = p.parse_args()
    report = print_report(args.sanity_root, args.prior_audit)
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
