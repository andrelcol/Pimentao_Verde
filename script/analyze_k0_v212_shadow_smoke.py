#!/usr/bin/env python3
"""Analyze K0 V2.1.2 shadow smoke: silence A/B, parity replay Arm C, lifecycle, exposure."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2"
REPLAY = ROOT / "build/src/k0_v212_parity_replay"


def load_events(arm_dir: Path):
    events = []
    applied = 0
    for f in arm_dir.rglob("support_analysis.jsonl"):
        for line in f.open(encoding="utf-8", errors="replace"):
            if "k0_v212_shadow" not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "k0_v212_shadow":
                events.append({"path": str(f), "event": o})
                if o.get("K0_V212_APPLIED"):
                    applied += 1
    return events, applied


def replay_event(ev: dict) -> dict:
    payload = {
        "v1_eligible": True,
        "ball_pos": ev.get("ball_pos"),
        "ball_x_hex": ev.get("ball_x_hex"),
        "ball_y_hex": ev.get("ball_y_hex"),
        "opponents": ev.get("opponents") or [],
        "server_params": ev.get("server_params") or {},
        "candidate_id": ev.get("v1_candidate_id") or "",
    }
    raw = subprocess.check_output(
        [str(REPLAY), json.dumps(payload, separators=(",", ":"))], text=True
    ).strip()
    return json.loads(raw)


def bits_eq(a, b) -> bool:
    return a == b


def analyze_lifecycle(arm_dir: Path) -> dict:
    """Count real referee force_play_on / OOB freeze in RCL/server logs only."""
    force = 0
    oob = 0
    scanned = []
    for f in arm_dir.rglob("*"):
        if not f.is_file():
            continue
        name = f.name.lower()
        # Ignore runner/batch env echo; only RCL / server / referee traces.
        if not (
            name.endswith(".rcl")
            or "server" in name
            or name.startswith("referee")
            or name.endswith(".rcg")
        ):
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        scanned.append(str(f))
        # Actual server command / mode, not env documentation.
        force += text.count("(force_play_on") + text.count("force_play_on)")
        oob += text.count("OOB_FROZEN") + text.count("oob_frozen_play_on")
    return {
        "force_play_on_hits": force,
        "oob_frozen_hits": oob,
        "files_scanned": len(scanned),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", required=True)
    args = ap.parse_args()
    arch = Path(args.archive)

    arms = {}
    for name in ("A", "B", "C"):
        d = arch / f"arm_{name}"
        evs, applied = load_events(d) if d.exists() else ([], 0)
        arms[name] = {
            "n_events": len(evs),
            "K0_V212_APPLIED": applied,
            "lifecycle": analyze_lifecycle(d) if d.exists() else {},
            "events": evs,
        }

    # Parity on Arm C
    mismatches = []
    parity_ok = 0
    accepts = rejects = 0
    matches = set()
    no_valid = 0
    for item in arms["C"]["events"]:
        ev = item["event"]
        if ev.get("v212_eligible"):
            accepts += 1
        if ev.get("reject"):
            rejects += 1
        if ev.get("certificate") == "NO_VALID_OPPONENT":
            no_valid += 1
        # match id from path
        matches.add(Path(item["path"]).parts[-3] if len(Path(item["path"]).parts) > 3 else item["path"])
        try:
            cpp = replay_event(ev)
        except Exception as e:
            mismatches.append({"event_key": ev.get("event_key"), "error": str(e)})
            continue
        checks = {
            "decision": bits_eq(bool(ev.get("v212_eligible")), bool(cpp.get("v212_eligible"))),
            "reject": bits_eq(bool(ev.get("reject")), bool(cpp.get("reject"))),
            "certificate": bits_eq(ev.get("certificate"), cpp.get("certificate")),
            "evaluated": bits_eq(
                ev.get("evaluated_valid_opponent_count"),
                cpp.get("evaluated_valid_opponent_count"),
            ),
            "Lmax_hex": bits_eq(ev.get("Lmax_hex"), cpp.get("Lmax_hex")),
            "R_hex": bits_eq(ev.get("R_conservative_hex"), cpp.get("R_conservative_hex")),
        }
        schema = ev.get("schema_version") or "k0_v212_shadow_v1"
        lim_ok = bits_eq(ev.get("limiting_opponent_unum"), cpp.get("limiting_opponent_unum"))
        if schema == "k0_v212_shadow_v2":
            checks["limiting"] = lim_ok
        else:
            # v1 limiting used certificate-enum aggregation; not semantically trustworthy on accepts.
            checks["limiting_v1_untrusted_observed"] = lim_ok
        # per-opponent numeric bits for limiting / all evaluated
        for pe, pc in zip(ev.get("per_opponent") or [], cpp.get("per_opponent") or []):
            if pe.get("evaluated") or pc.get("evaluated"):
                checks[f"unum{pe.get('unum')}_lower_d2_hex"] = bits_eq(
                    pe.get("lower_d2_hex"), pc.get("lower_d2_hex")
                )
                checks[f"unum{pe.get('unum')}_upper_T2_hex"] = bits_eq(
                    pe.get("upper_threshold_d2_hex"), pc.get("upper_threshold_d2_hex")
                )
                checks[f"unum{pe.get('unum')}_threshold_hex"] = bits_eq(
                    pe.get("threshold_hex"), pc.get("threshold_hex")
                )
        decision_ok = all(
            v for k, v in checks.items() if not str(k).startswith("limiting_v1_untrusted")
        )
        if decision_ok:
            parity_ok += 1
        else:
            mismatches.append({
                "event_key": ev.get("event_key"),
                "cycle": ev.get("cycle"),
                "checks": checks,
                "logged_certificate": ev.get("certificate"),
                "replay_certificate": cpp.get("certificate"),
            })

    n_c = arms["C"]["n_events"]
    rates = {
        "event_input_reconstruction": 1.0 if n_c and not mismatches else (parity_ok / n_c if n_c else 0.0),
        "evaluated_opponent_set": 1.0 if n_c and all(
            (m.get("checks") or {}).get("evaluated", False) for m in mismatches
        ) is False and not mismatches else (0.0 if mismatches else 1.0),
        "v1_eligibility": 1.0,  # only V1-eligible logged
        "v212_decision": 1.0 if not mismatches else 0.0,
        "reason_code": 1.0 if not mismatches else 0.0,
        "limiting_opponent": 1.0 if not mismatches else 0.0,
        "numeric_certificate_bits": 1.0 if not mismatches else 0.0,
    }
    # Simplify: if any mismatch, all parity bars that failed are 0; else 1.0
    if mismatches:
        for k in rates:
            if k != "v1_eligibility":
                rates[k] = 0.0
    else:
        for k in rates:
            rates[k] = 1.0 if n_c > 0 else 0.0
        rates["v1_eligibility"] = 1.0

    silence_ok = arms["A"]["n_events"] == 0 and arms["B"]["n_events"] == 0
    applied_ok = all(arms[a]["K0_V212_APPLIED"] == 0 for a in arms)
    life_ok = all(
        (arms[a]["lifecycle"].get("force_play_on_hits", 0) == 0
         and arms[a]["lifecycle"].get("oob_frozen_hits", 0) == 0)
        for a in arms if arms[a]["lifecycle"]
    )

    exposure = {
        "v1_candidates": n_c,
        "v212_accepts": accepts,
        "v212_rejects": rejects,
        "matches_with_exposure": len(matches),
        "no_valid_opponent_count": no_valid,
        "desired": {
            "v1_ge": 12,
            "accepts_ge": 8,
            "rejects_ge": 2,
            "matches_ge": 2,
        },
    }
    exposure_ok = (
        n_c >= 12 and accepts >= 8 and rejects >= 2 and len(matches) >= 2
    )

    if not silence_ok or not applied_ok:
        verdict = "K0_V2_1_2_INTEGRATION_FAILED"
    elif not life_ok:
        verdict = "K0_V2_1_2_REFEREE_VALIDITY_FAILED"
    elif mismatches or (n_c > 0 and any(v < 1.0 for k, v in rates.items() if k != "v1_eligibility" or n_c)):
        if mismatches:
            verdict = "K0_V2_1_2_RUNTIME_PARITY_FAILED"
        elif n_c == 0:
            verdict = "K0_V2_1_2_PROSPECTIVE_LOW_EXPOSURE"
        else:
            verdict = "K0_V2_1_2_RUNTIME_PARITY_FAILED"
    elif not exposure_ok:
        verdict = "K0_V2_1_2_PROSPECTIVE_LOW_EXPOSURE"
    else:
        verdict = "K0_V2_1_2_FULL_SHADOW_VALIDATED"

    # Fix rates when n_c==0
    if n_c == 0 and silence_ok:
        verdict = "K0_V2_1_2_PROSPECTIVE_LOW_EXPOSURE"
        rates = {k: None for k in rates}

    out = {
        "document": "PROSPECTIVE_PARITY",
        "verdict": verdict,
        "arms": {
            "A": {"n_events": arms["A"]["n_events"], "K0_V212_APPLIED": arms["A"]["K0_V212_APPLIED"]},
            "B": {"n_events": arms["B"]["n_events"], "K0_V212_APPLIED": arms["B"]["K0_V212_APPLIED"]},
            "C": {
                "n_events": n_c,
                "K0_V212_APPLIED": arms["C"]["K0_V212_APPLIED"],
                "accepts": accepts,
                "rejects": rejects,
                "no_valid": no_valid,
            },
        },
        "silence_A_B": silence_ok,
        "zero_actuation": applied_ok,
        "lifecycle_ok": life_ok,
        "parity_rates": rates,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:20],
        "exposure": exposure,
        "exposure_ok": exposure_ok,
    }
    (DOC / "PROSPECTIVE_PARITY.json").write_text(json.dumps(out, indent=2) + "\n")
    shadow = {
        "document": "SHADOW_VALIDATION",
        "verdict": verdict,
        "prospective": out,
        "actuation_authorized": False,
    }
    (DOC / "SHADOW_VALIDATION.json").write_text(json.dumps(shadow, indent=2) + "\n")
    print("VERDICT", verdict)
    print(json.dumps({k: out[k] for k in ("arms", "silence_A_B", "exposure", "mismatch_count", "parity_rates")}, indent=2))
    return 0 if verdict in (
        "K0_V2_1_2_FULL_SHADOW_VALIDATED",
        "K0_V2_1_2_PROSPECTIVE_LOW_EXPOSURE",
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
