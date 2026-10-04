#!/usr/bin/env python3
"""Historical regression for K0 V2.1.2 using shared C++ parity_replay binary.

Replays frozen C3/K0 datasets through build/src/k0_v212_parity_replay.
Does not edit frozen offline V2.1.2 protocol docs.
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
import k0_v2_collision_gate_offline as v2  # noqa: E402
import pressure_relief_touch_offline as k0  # noqa: E402

DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2"
REPLAY = ROOT / "build/src/k0_v212_parity_replay"
C3_ARCH = Path("/tmp/pv_debug/batch_runs/c3_hybrid_shadow_smoke_20260928_203614")
ACT_ARCH = (
    Path.home()
    / "Desktop/pv_debug_archives/k0_touch_actuation_sanity_20260928_233848"
    / "k0_touch_actuation_sanity_20260928_233848"
)
DEFAULT_SP = {
    "tackle_dist": 2.0,
    "tackle_back_dist": 0.0,
    "tackle_width": 1.25,
    "tackle_exponent": 6.0,
}


def hex_of(x: float) -> str:
    return "hex:" + format(struct_pack(x), "016x")


def struct_pack(x: float) -> int:
    import struct
    return struct.unpack(">Q", struct.pack(">d", float(x)))[0]


def call_cpp(payload: dict) -> dict:
    raw = subprocess.check_output(
        [str(REPLAY), json.dumps(payload, separators=(",", ":"))],
        text=True,
    ).strip()
    return json.loads(raw)


def opponents_payload(opps):
    out = []
    for o in opps or []:
        pos = o.get("pos") or [0, 0]
        x = v2.parse_num(pos[0]) if pos else None
        y = v2.parse_num(pos[1]) if pos else None
        row = {
            "unum": o.get("unum", -1),
            "valid": False if o.get("valid") is False else True,
            "ghost": bool(o.get("ghost")),
            "pos_count": int(o.get("pos_count") or o.get("posCount") or 0),
        }
        if x is not None and y is not None and math.isfinite(x) and math.isfinite(y):
            row["pos"] = [x, y]
            row["x_hex"] = hex_of(x)
            row["y_hex"] = hex_of(y)
        elif o.get("valid") is not False:
            row["pos"] = [float("nan"), 0.0]
            row["valid"] = True
        out.append(row)
    return out


def main():
    if not REPLAY.exists():
        print("MISSING", REPLAY)
        return 1

    pre = json.loads((DOC / "PRECOUNT_PROTOCOL_HASHES.json").read_text())
    for f, expect in pre["sha256"].items():
        got = hashlib.sha256((DOC / f).read_bytes()).hexdigest()
        assert got == expect, f"PROTOCOL_MUTATED {f}"

    nosup = v2.load_nosupport(C3_ARCH)
    assert len(nosup) == 47

    rows = []
    eval_counts = []
    for ev in nosup:
        r = k0.evaluate_event(ev)
        v1 = bool(r.get("eligible"))
        if not v1:
            continue
        ball = v2.ball_pos_of(ev)
        if not ball:
            rows.append({"cycle": ev.get("cycle"), "note": "HISTORICAL_INPUT_PRECISION_INSUFFICIENT"})
            continue
        payload = {
            "v1_eligible": True,
            "ball_pos": ball,
            "ball_x_hex": hex_of(ball[0]),
            "ball_y_hex": hex_of(ball[1]),
            "opponents": opponents_payload(v2.opponents_of(ev)),
            "server_params": DEFAULT_SP,
            "candidate_id": (r.get("selected") or {}).get("candidate_id") or "",
        }
        # Prefer hex if dump had hex ball already in event
        cpp = call_cpp(payload)
        n_eval = cpp.get("evaluated_valid_opponent_count", 0)
        eval_counts.append(n_eval)
        rows.append({
            "cycle": ev.get("cycle"),
            "match": ev.get("_match"),
            "v1_eligible": True,
            "v212_eligible": cpp.get("v212_eligible"),
            "reject": cpp.get("reject"),
            "certificate": cpp.get("certificate"),
            "evaluated_valid_opponent_count": n_eval,
            "limiting_opponent_unum": cpp.get("limiting_opponent_unum"),
            "source": "cpp_shared_lib",
        })

    accepts = [r for r in rows if r.get("v212_eligible")]
    rejects = [r for r in rows if r.get("reject")]
    zero = [r for r in rows if r.get("evaluated_valid_opponent_count") == 0]

    # Actuation 11
    applied = v2.load_k0_applied(ACT_ARCH)
    act_rows = []
    for a in applied:
        cycle = a.get("cycle")
        c3 = None
        for f in (ACT_ARCH / "phase_B_actuation").rglob("support_analysis.jsonl"):
            if a.get("_match") and a["_match"] not in str(f):
                continue
            for line in f.open(encoding="utf-8", errors="replace"):
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") == "c3_hybrid_shadow" and o.get("cycle") == cycle:
                    c3 = o
                    break
            if c3:
                break
        row = {"touch_id": a.get("touch_id"), "cycle": cycle}
        if c3 is None:
            row["note"] = "no_wm"
        else:
            ball = v2.ball_pos_of(c3)
            payload = {
                "v1_eligible": True,
                "ball_pos": ball,
                "ball_x_hex": hex_of(ball[0]),
                "ball_y_hex": hex_of(ball[1]),
                "opponents": opponents_payload(v2.opponents_of(c3)),
                "server_params": DEFAULT_SP,
            }
            cpp = call_cpp(payload)
            row.update({
                "reject": cpp.get("reject"),
                "certificate": cpp.get("certificate"),
                "evaluated_valid_opponent_count": cpp.get("evaluated_valid_opponent_count"),
                "source": "cpp_shared_lib",
            })
        if cycle == 1218 or "1218" in str(a.get("touch_id")):
            row["event"] = "1218"
        act_rows.append(row)
    r1218 = next((r for r in act_rows if r.get("event") == "1218"), None)

    ok = (
        len(rows) == 29
        and len(accepts) == 23
        and len(rejects) == 6
        and (min(eval_counts) if eval_counts else None) == 11
        and len(zero) == 0
        and r1218
        and r1218.get("certificate") == "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE"
    )

    out = {
        "document": "HISTORICAL_REPLAY",
        "shared_binary": str(REPLAY),
        "pass": ok,
        "funnel": {
            "n_NO_SUPPORT": 47,
            "n_K0_V1_eligible": 29,
            "n_K0_V2_1_2_accept": len(accepts),
            "n_K0_V2_1_2_reject": len(rejects),
            "evaluated_min": min(eval_counts) if eval_counts else None,
            "NO_VALID_OPPONENT_historical": len(zero),
        },
        "event_1218": r1218,
        "actuation_v1_eleven": {
            "n": len(act_rows),
            "would_reject": sum(1 for r in act_rows if r.get("reject") is True),
            "would_accept": sum(1 for r in act_rows if r.get("reject") is False),
            "rows": act_rows,
        },
        "rows": rows,
    }
    (DOC / "HISTORICAL_REPLAY.json").write_text(json.dumps(out, indent=2) + "\n")
    print("HISTORICAL_REPLAY", "PASS" if ok else "FAIL", out["funnel"])
    print("1218", r1218)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
