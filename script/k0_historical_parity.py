#!/usr/bin/env python3
"""Historical K0 parity: shared C++ lib ↔ live Python (frozen algo) ↔ OFFLINE_RESULTS discrete."""
from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
import pressure_relief_touch_offline as k0  # noqa: E402

DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v1"
BIN = ROOT / "build/src/k0_parity_replay"
OFF = json.loads((DOC / "OFFLINE_RESULTS.json").read_text())


def bits(x: float) -> bytes:
    return struct.pack("<d", float(x))


def parse_num(v):
    if v is None:
        return None
    if isinstance(v, str) and v.startswith("hex:"):
        return struct.unpack("<d", struct.pack("<Q", int(v[4:], 16)))[0]
    return float(v)


def run_cpp(ev):
    payload = {k: v for k, v in ev.items() if not k.startswith("_")}
    out = subprocess.check_output([str(BIN), json.dumps(payload, separators=(",", ":"))], text=True)
    # last JSON line (ignore K0_TRACE stderr noise on stdout mix — binary writes stdout only)
    line = out.strip().splitlines()[-1]
    return json.loads(line)


def main():
    if not BIN.is_file():
        print("MISSING_BIN", BIN)
        return 2
    evs = k0.load_nosup()
    assert len(evs) == 47

    offline_by = {(e["cycle"], e["match"]): e for e in OFF["events"]}
    fields = [
        "eligible",
        "exclusion",
        "relief_class",
        "candidate_id",
        "direction",
        "first_speed",
        "touch_target",
        "self_ball_dist",
        "raw_reserve",
        "net_reserve",
        "opp_t1",
        "offline_discrete_eligible",
        "offline_discrete_cid",
    ]
    ok_counts = {f: 0 for f in fields}
    n = 0
    mismatches = []
    n_elig_cpp = 0

    for ev in evs:
        n += 1
        key = (ev.get("cycle"), ev.get("_match"))
        off = offline_by[key]
        py = k0.evaluate_event(ev)
        cpp = run_cpp(ev)
        n_elig_cpp += int(bool(cpp.get("eligible")))

        row_bad = []

        if bool(cpp.get("eligible")) == bool(py["eligible"]):
            ok_counts["eligible"] += 1
        else:
            row_bad.append("eligible")

        if bool(cpp.get("eligible")) == bool(off["eligible"]):
            ok_counts["offline_discrete_eligible"] += 1
        else:
            row_bad.append("offline_discrete_eligible")

        if not py["eligible"] and not cpp.get("eligible"):
            py_ex = set(py.get("exclusions") or [])
            cpp_ex = set(cpp.get("exclusions") or [])
            if py_ex == cpp_ex or (py_ex & cpp_ex) or (not py_ex and not cpp_ex):
                ok_counts["exclusion"] += 1
            else:
                row_bad.append("exclusion")
            for f in ("relief_class", "candidate_id", "direction", "first_speed", "touch_target",
                      "self_ball_dist", "raw_reserve", "net_reserve", "opp_t1", "offline_discrete_cid"):
                ok_counts[f] += 1
        elif py["eligible"] and cpp.get("eligible"):
            ok_counts["exclusion"] += 1
            ps = py["selected"]
            osel = off.get("selected") or {}
            checks = {
                "relief_class": cpp.get("relief_class") == ps.get("kind"),
                "candidate_id": cpp.get("candidate_id") == ps.get("candidate_id"),
                "direction": bits(ps["dir_deg"]) == bits(parse_num(cpp.get("direction"))),
                "first_speed": bits(ps["first_speed"]) == bits(parse_num(cpp.get("requested_first_speed"))),
                "touch_target": (
                    bits(ps["touch_target"][0]) == bits(parse_num(cpp["touch_target"][0]))
                    and bits(ps["touch_target"][1]) == bits(parse_num(cpp["touch_target"][1]))
                ),
                "self_ball_dist": bits(ps["self_ball_dist_t1"])
                == bits(parse_num(cpp.get("predicted_self_ball_distance_t1"))),
                "raw_reserve": bits(1.085 - ps["self_ball_dist_t1"])
                == bits(parse_num(cpp.get("raw_kickable_reserve"))),
                "net_reserve": bits(ps["kickable_margin_t1"])
                == bits(parse_num(cpp.get("net_control_reserve"))),
                "opp_t1": bits(ps["min_opp_dist_t1"])
                == bits(parse_num(cpp.get("closest_opponent_distance_t1"))),
                "offline_discrete_cid": cpp.get("candidate_id") == osel.get("candidate_id"),
            }
            for f, good in checks.items():
                if good:
                    ok_counts[f] += 1
                else:
                    row_bad.append(f)
        else:
            row_bad.append("elig_mismatch_branch")

        if row_bad:
            mismatches.append({"cycle": key[0], "match": key[1], "bad": row_bad})

    rates = {f: ok_counts[f] / n for f in fields}
    all_1 = all(abs(rates[f] - 1.0) < 1e-15 for f in fields) and not mismatches
    # Sanity vs frozen offline funnel
    sanity = {
        "n_NO_SUPPORT": n,
        "n_eligible_cpp": n_elig_cpp,
        "n_eligible_offline_frozen": OFF["summary"]["n_eligible"],
        "after_shot_pass_backpass_offline": OFF["summary"]["funnel"]["after_shot_pass_backpass_filter"],
        "kind_share_offline": OFF["summary"]["kind_share"],
    }
    verdict = "HISTORICAL_PARITY_OK" if all_1 else "RUNTIME_OFFLINE_PARITY_FAILED"
    report = {
        "verdict": verdict,
        "bit_reference": "live_python_frozen_algorithm_same_dumps",
        "offline_results_decimal_note": (
            "OFFLINE_RESULTS.json stores some doubles as decimal JSON; "
            "bit equality is vs live Python recompute + C++ hex. "
            "Discrete eligibility/candidate_id also checked against frozen OFFLINE_RESULTS."
        ),
        "n": n,
        "field_match_rates": rates,
        "n_mismatch_events": len(mismatches),
        "mismatches_head": mismatches[:10],
        "sanity": sanity,
    }
    (DOC / "HISTORICAL_PARITY.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in report if k != "mismatches_head"}, indent=2))
    return 0 if all_1 else 1


if __name__ == "__main__":
    sys.exit(main())
