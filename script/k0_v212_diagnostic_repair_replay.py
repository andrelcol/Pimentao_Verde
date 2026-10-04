#!/usr/bin/env python3
"""Diagnostic repair before/after replay for K0 V2.1.2 limiting semantics.

Replays the 86-event evidence pack through build/src/k0_v212_parity_replay.
Decisions must be unchanged; limiting diagnostics must match argmin(signed_margin).
Does not run matches or mutate archives.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2"
REPLAY = ROOT / "build/src/k0_v212_parity_replay"
PACK = Path.home() / "Desktop/k0_v212_actuation_design_evidence_20260929.tar.xz"
EXPECT_SHA = "9d96c0223f7d1d931baf0bec95e2587ae1d6e730476758b04a526c133124020d"


def hex_to_f(h: str) -> float:
    s = h[4:] if str(h).startswith("hex:") else str(h)
    return struct.unpack(">d", bytes.fromhex(s))[0]


def true_limiting(ev: dict):
    ms = []
    for o in ev.get("per_opponent") or []:
        if not o.get("evaluated"):
            continue
        if not o.get("lower_d2_hex") or not o.get("upper_threshold_d2_hex"):
            continue
        ld = hex_to_f(o["lower_d2_hex"])
        ut = hex_to_f(o["upper_threshold_d2_hex"])
        ms.append((ld - ut, o["unum"], ld, ut))
    if not ms:
        return None
    ms.sort(key=lambda t: (t[0], t[1]))
    return ms[0]


def call_cpp(payload: dict) -> dict:
    raw = subprocess.check_output(
        [str(REPLAY), json.dumps(payload, separators=(",", ":"))],
        text=True,
    ).strip()
    return json.loads(raw)


def pct(a, p):
    if not a:
        return None
    i = (len(a) - 1) * p / 100.0
    lo = int(i)
    hi = min(lo + 1, len(a) - 1)
    f = i - lo
    return a[lo] * (1 - f) + a[hi] * f


def main() -> int:
    got = hashlib.sha256(PACK.read_bytes()).hexdigest()
    if got != EXPECT_SHA:
        print("EVIDENCE_SHA_MISMATCH", got)
        return 2
    if not REPLAY.exists():
        print("MISSING", REPLAY)
        return 2

    import tarfile
    import tempfile

    with tempfile.TemporaryDirectory(prefix="k0_v212_diag_") as td:
        with tarfile.open(PACK, "r:xz") as tf:
            tf.extractall(td)
        events = [json.loads(l) for l in Path(td, "events_raw.jsonl").open()]

    assert len(events) == 86

    # --- BEFORE (from archived aggregate fields; independent auditor) ---
    before_diag_mm = 0
    before_dec_mm = 0
    reported = Counter()
    expected = Counter()
    true_margins = []
    for e in events:
        tl = true_limiting(e)
        assert tl is not None
        true_m, true_u, _, _ = tl
        true_margins.append(true_m)
        expected[true_u] += 1
        rep_u = e.get("limiting_opponent_unum")
        reported[rep_u] += 1
        if rep_u != true_u:
            before_diag_mm += 1
        true_reject = any(
            o.get("certificate") != "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE"
            for o in e.get("per_opponent") or []
            if o.get("evaluated")
        )
        if bool(e.get("reject")) != bool(true_reject):
            before_dec_mm += 1

    true_margins.sort()
    before = {
        "events": 86,
        "accepts": sum(1 for e in events if not e["reject"]),
        "rejects": sum(1 for e in events if e["reject"]),
        "decision_mismatches": before_dec_mm,
        "limiting_diagnostic_mismatches": before_diag_mm,
        "reported_limiting_distribution": {str(k): v for k, v in sorted(reported.items())},
        "expected_true_limiting_distribution": {
            str(k): v for k, v in sorted(expected.items())
        },
        "true_aggregate_margins": {
            "n": len(true_margins),
            "min": true_margins[0],
            "p10": pct(true_margins, 10),
            "median": pct(true_margins, 50),
            "p90": pct(true_margins, 90),
            "max": true_margins[-1],
            "nonpositive": sum(1 for m in true_margins if m <= 0),
        },
    }

    # --- AFTER (C++ shared library replay) ---
    after_rows = []
    dec_changed = 0
    diag_corrected = 0
    after_lim = Counter()
    after_margins = []
    accept_n = 0
    reject_n = 0

    for e in events:
        payload = {
            "v1_eligible": True,
            "ball_pos": e.get("ball_pos"),
            "ball_x_hex": e.get("ball_x_hex"),
            "ball_y_hex": e.get("ball_y_hex"),
            "opponents": e.get("opponents"),
            "server_params": e.get("server_params"),
        }
        cpp = call_cpp(payload)
        before_reject = bool(e.get("reject"))
        after_reject = bool(cpp.get("reject"))
        before_cert = e.get("certificate")
        after_cert = cpp.get("certificate")
        before_elig = bool(e.get("v212_eligible"))
        after_elig = bool(cpp.get("v212_eligible"))
        if before_reject != after_reject or before_cert != after_cert or before_elig != after_elig:
            dec_changed += 1
            print("K0_V2_1_2_DIAGNOSTIC_REPAIR_DECISION_REGRESSION", e.get("event_key"))
            print(json.dumps({"before": {"reject": before_reject, "certificate": before_cert, "v212_eligible": before_elig},
                              "after": {"reject": after_reject, "certificate": after_cert, "v212_eligible": after_elig}}, indent=2))
            return 3

        tl = true_limiting(e)
        true_m, true_u, _, _ = tl
        lim = cpp.get("limiting_opponent_unum")
        margin = cpp.get("certificate_margin_lower_d2_minus_upper_T2")
        ok = lim == true_u and margin is not None and abs(float(margin) - true_m) < 1e-9
        if ok:
            diag_corrected += 1
        after_lim[lim] += 1
        after_margins.append(float(margin))
        if after_reject:
            reject_n += 1
        else:
            accept_n += 1
        after_rows.append(
            {
                "event_key": e["event_key"],
                "match_index": e.get("match_index"),
                "possession_id": e.get("possession_id"),
                "cycle": e.get("cycle"),
                "before_limiting": e.get("limiting_opponent_unum"),
                "after_limiting": lim,
                "true_limiting": true_u,
                "before_margin_pack": e.get("certificate_margin_lower_d2_minus_upper_T2"),
                "after_margin": margin,
                "true_margin": true_m,
                "reject": after_reject,
                "diagnostic_ok": ok,
            }
        )

    if dec_changed:
        return 3
    if diag_corrected != 86 or accept_n != 84 or reject_n != 2:
        print("K0_V2_1_2_DIAGNOSTIC_REPAIR_REPLAY_FAILED", diag_corrected, accept_n, reject_n)
        return 4

    # possession / first-event exposure estimate
    first_by_poss = {}
    for e, row in zip(events, after_rows):
        pid = e["possession_id"]
        if pid not in first_by_poss or e["cycle"] < first_by_poss[pid]["cycle"]:
            first_by_poss[pid] = {**row, "cycle": e["cycle"], "match_index": e["match_index"], "reject": e["reject"]}
    firsts = list(first_by_poss.values())
    first_safe = [f for f in firsts if not f["reject"]]
    first_margins = sorted(f["true_margin"] for f in first_safe)
    by_match = Counter(f["match_index"] for f in first_safe)

    after_margins.sort()
    after = {
        "decisions_unchanged": f"{86 - dec_changed}/86",
        "accepts": accept_n,
        "rejects": reject_n,
        "diagnostics_corrected": f"{diag_corrected}/86",
        "limiting_distribution": {str(k): v for k, v in sorted(after_lim.items())},
        "true_aggregate_margins": {
            "n": len(after_margins),
            "min": after_margins[0],
            "p10": pct(after_margins, 10),
            "median": pct(after_margins, 50),
            "p90": pct(after_margins, 90),
            "max": after_margins[-1],
            "nonpositive": sum(1 for m in after_margins if m <= 0),
        },
        "first_safe_per_possession_margins": {
            "n": len(first_margins),
            "min": first_margins[0] if first_margins else None,
            "p10": pct(first_margins, 10),
            "median": pct(first_margins, 50),
            "p90": pct(first_margins, 90),
            "max": first_margins[-1] if first_margins else None,
        },
        "possession_audit": {
            "events": 86,
            "unique_possession_ids": len(first_by_poss),
            "first_events_per_possession": len(firsts),
            "first_events_SAFE": len(first_safe),
            "future_latch_exposure_estimate_by_match": {
                str(k): v for k, v in sorted(by_match.items())
            },
            "latch_note": "Future latch must set only after Body_KickOneStep.execute() returns success. Not implemented in this repair.",
        },
    }

    out = {
        "evidence_pack": str(PACK),
        "evidence_sha256": got,
        "before": before,
        "after": after,
        "rows": after_rows,
        "verdict": "K0_V2_1_2_DIAGNOSTIC_SEMANTICS_REPAIRED"
        if diag_corrected == 86 and dec_changed == 0
        else "K0_V2_1_2_DIAGNOSTIC_REPAIR_REPLAY_FAILED",
        "actuation_authorized": False,
    }
    (DOC / "DIAGNOSTIC_REPLAY_BEFORE_AFTER.json").write_text(
        json.dumps(out, indent=2) + "\n"
    )
    # cleanup temp before-only if present
    p = DOC / "DIAGNOSTIC_REPLAY_BEFORE_ONLY.json"
    if p.exists():
        p.unlink()
    print(json.dumps({"verdict": out["verdict"], "before_diag_mm": before_diag_mm,
                      "after_diag_ok": diag_corrected, "dec_changed": dec_changed,
                      "limiting": after["limiting_distribution"],
                      "first_safe_margins": after["first_safe_per_possession_margins"],
                      "possession": after["possession_audit"]}, indent=2))
    return 0 if out["verdict"].endswith("REPAIRED") else 4


if __name__ == "__main__":
    sys.exit(main())
