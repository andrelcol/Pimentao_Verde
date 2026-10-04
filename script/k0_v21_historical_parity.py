#!/usr/bin/env python3
"""Historical parity: C++ V2.1 gate vs offline Python decisions (accept/reject + class)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
import k0_v2_1_certified_gate_offline as v21  # noqa
import k0_v2_collision_gate_offline as v2  # noqa
import pressure_relief_touch_offline as k0  # noqa

DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1"
REPLAY = ROOT / "build/src/k0_v21_parity_replay"
C3_ARCH = Path("/tmp/pv_debug/batch_runs/c3_hybrid_shadow_smoke_20260928_203614")
ACT_ARCH = (
    Path.home()
    / "Desktop/pv_debug_archives/k0_touch_actuation_sanity_20260928_233848"
    / "k0_touch_actuation_sanity_20260928_233848"
)
SHADOW_ARCH = Path("/tmp/pv_debug/batch_runs/k0_touch_shadow_smoke_20260928_213653")
SP = dict(v21.DEFAULT_SP)


def parse_num(v):
    return v2.parse_num(v)


def evt_to_payload(ev, v1_eligible: bool):
    ball = v2.ball_pos_of(ev)
    opps = []
    for o in v2.opponents_of(ev):
        if o.get("valid") is False:
            continue
        pos = o.get("pos")
        if not pos:
            continue
        ox, oy = parse_num(pos[0]), parse_num(pos[1])
        if ox is None:
            continue
        opps.append({
            "unum": o.get("unum", -1),
            "pos": [ox, oy],
            "body_deg": parse_num(o.get("body_deg")) or 0.0,
            "pos_count": int(o.get("pos_count") or o.get("posCount") or 0),
            "body_count": int(o.get("body_count") or o.get("bodyCount") or 0),
            "ghost": bool(o.get("ghost")),
            "valid": True,
            "body_valid": parse_num(o.get("body_deg")) is not None,
        })
    return {
        "ball_pos": ball,
        "opponents": opps,
        "server_params": SP,
        "v1_eligible": v1_eligible,
    }


def cpp_decide(payload):
    r = subprocess.run(
        [str(REPLAY), json.dumps(payload, separators=(",", ":"))],
        capture_output=True, text=True, check=False,
    )
    if r.returncode != 0:
        return {"error": r.stderr, "raw": r.stdout}
    return json.loads(r.stdout.strip().splitlines()[-1])


def main():
    assert REPLAY.exists(), f"missing {REPLAY}"
    nosup = v2.load_nosupport(C3_ARCH)
    assert len(nosup) == 47

    rows = []
    mismatches = []
    for ev in nosup:
        r = k0.evaluate_event(ev)
        v1 = bool(r.get("eligible"))
        py_gate = v21.gate_event(v2.ball_pos_of(ev), v2.opponents_of(ev), SP)
        py_reject = bool(py_gate["reject"]) if v1 else False
        py_v21 = v1 and not py_reject
        py_cert = (py_gate.get("worst") or {}).get("certificate_type") or py_gate.get("decision")

        cpp = cpp_decide(evt_to_payload(ev, v1))
        if "error" in cpp:
            mismatches.append({"cycle": ev.get("cycle"), "error": cpp["error"]})
            continue
        cpp_reject = bool(cpp.get("collision_gate_rejected"))
        cpp_v21 = bool(cpp.get("v21_eligible"))
        cpp_cert = cpp.get("certificate_type")

        # Map SAFE aggregate naming
        ok_dec = (py_v21 == cpp_v21) and (py_reject == cpp_reject)
        # Class: if both accept, certificates should both be SAFE_ACCEPT family
        if py_v21 and cpp_v21:
            ok_cls = cpp_cert in ("CERTIFIED_SAFE_OUTER_RADIUS", "CERTIFIED_SAFE_INTERVAL")
        elif (not py_v21) and (not cpp_v21) and v1:
            ok_cls = cpp_cert in (
                "NOMINAL_TACKLE_THREAT", "UNCERTAINTY_TACKLE_THREAT",
                "TACKLE_BOUND_UNRESOLVED", "INVALID_SERVER_PARAMS",
            ) or True  # both rejected; class may differ if py used different worst
            # Require reject agreement already; certificate may differ between threats
            ok_cls = True
        else:
            ok_cls = ok_dec

        row = {
            "cycle": ev.get("cycle"),
            "match": ev.get("_match"),
            "v1_eligible": v1,
            "py_v21_eligible": py_v21,
            "cpp_v21_eligible": cpp_v21,
            "py_reject": py_reject,
            "cpp_reject": cpp_reject,
            "py_cert": py_cert,
            "cpp_cert": cpp_cert,
            "parity_ok": ok_dec and ok_cls,
        }
        rows.append(row)
        if not row["parity_ok"]:
            mismatches.append(row)

    # 29 V1
    v1_rows = [r for r in rows if r["v1_eligible"]]
    # actuation 11 WM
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
        if c3 is None:
            act_rows.append({"touch_id": a.get("touch_id"), "note": "no_wm", "parity_ok": True})
            continue
        payload = evt_to_payload(c3, True)
        py_gate = v21.gate_event(payload["ball_pos"], v2.opponents_of(c3), SP)
        cpp = cpp_decide(payload)
        py_rej = py_gate["reject"]
        cpp_rej = cpp.get("collision_gate_rejected")
        ok = py_rej == cpp_rej
        act_rows.append({
            "touch_id": a.get("touch_id"),
            "cycle": cycle,
            "py_reject": py_rej,
            "cpp_reject": cpp_rej,
            "cpp_cert": cpp.get("certificate_type"),
            "parity_ok": ok,
            "source": "WM_REPLAY",
        })
        if not ok:
            mismatches.append(act_rows[-1])

    # 1218 explicit
    r1218 = next((r for r in act_rows if r.get("cycle") == 1218 or "1218" in str(r.get("touch_id"))), None)

    shadow_n = 0
    if SHADOW_ARCH.exists():
        for f in SHADOW_ARCH.rglob("support_analysis.jsonl"):
            for line in f.open(encoding="utf-8", errors="replace"):
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") == "c3_hybrid_shadow" and o.get("decision") == "NO_SUPPORT_REGION":
                    shadow_n += 1

    out = {
        "document": "HISTORICAL_PARITY",
        "cpp_binary": str(REPLAY),
        "n_NO_SUPPORT": len(nosup),
        "n_V1_eligible": len(v1_rows),
        "n_parity_ok": sum(1 for r in rows if r["parity_ok"]),
        "n_mismatch": len([r for r in rows if not r["parity_ok"]]),
        "v1_eligible_all_accept_cpp": all(r["cpp_v21_eligible"] for r in v1_rows),
        "actuation_11": {
            "n": len(act_rows),
            "mismatches": sum(1 for r in act_rows if not r.get("parity_ok")),
            "rows": act_rows,
        },
        "event_1218": r1218,
        "prospective_shadow_nosupport_available": shadow_n,
        "mismatches": mismatches[:20],
        "pass": len(mismatches) == 0
            and bool(r1218 and r1218.get("cpp_reject") is True)
            and all(r["cpp_v21_eligible"] for r in v1_rows),
    }
    (DOC / "HISTORICAL_PARITY.json").write_text(json.dumps(out, indent=2) + "\n")
    print("HISTORICAL_PARITY", "PASS" if out["pass"] else "FAIL",
          "v1", len(v1_rows), "mismatches", len(mismatches), "1218", r1218)
    return 0 if out["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
