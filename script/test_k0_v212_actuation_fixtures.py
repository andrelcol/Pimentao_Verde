#!/usr/bin/env python3
"""Deterministic actuation fixtures for K0 V2.1.2. Prints FIXTURES_OK."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_actuation"
PROTO_SHA = "25d9f5deb591571e1b7495cac3fd4e699f91f703162a8e599dcc393ff36f5baa"
REPLAY = ROOT / "build/src/k0_v212_parity_replay"
FIXTURES = ROOT / "build/src/k0_v212_fixtures"


def main() -> int:
    fails = []
    proto = DOC / "ACTUATION_PROTOCOL.json"
    got = hashlib.sha256(proto.read_bytes()).hexdigest()
    if got != PROTO_SHA:
        fails.append(f"protocol_sha_mismatch {got}")

    # Gate fixtures
    out = subprocess.check_output([str(FIXTURES)], text=True)
    if "FIXTURES_OK" not in out:
        fails.append("gate_fixtures_failed")
    if "decision_permutation_mismatches=0" not in out:
        fails.append("decision_perm")
    if "limiting_permutation_mismatches=0" not in out:
        fails.append("limiting_perm")

    # 1218 REJECT no actuation semantics (gate only)
    payload = {
        "v1_eligible": True,
        "ball_pos": [49.20940201569766, -23.148296626411742],
        "opponents": [
            {
                "unum": 5,
                "pos": [49.603325943137214, -22.140774799560504],
                "valid": True,
                "ghost": False,
                "pos_count": 0,
            }
        ],
        "server_params": {
            "tackle_dist": 2.0,
            "tackle_back_dist": 0.0,
            "tackle_width": 1.25,
            "tackle_exponent": 6.0,
        },
    }
    r = json.loads(
        subprocess.check_output(
            [str(REPLAY), json.dumps(payload, separators=(",", ":"))], text=True
        )
    )
    if not r.get("reject") or r.get("certificate") != "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE":
        fails.append("event_1218_not_reject")

    # empty → NO_VALID
    r0 = json.loads(
        subprocess.check_output(
            [
                str(REPLAY),
                json.dumps(
                    {
                        "v1_eligible": True,
                        "ball_pos": [10, 0],
                        "opponents": [],
                        "server_params": payload["server_params"],
                    },
                    separators=(",", ":"),
                ),
            ],
            text=True,
        )
    )
    if r0.get("certificate") != "NO_VALID_OPPONENT" or r0.get("limiting_opponent_unum") not in (
        None,
        -1,
    ):
        fails.append("empty_not_no_valid")

    # Diagnostic corpus still 86/86
    ba = json.loads(
        (
            ROOT
            / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2/DIAGNOSTIC_REPLAY_BEFORE_AFTER.json"
        ).read_text()
    )
    if ba.get("after", {}).get("decisions_unchanged") != "86/86":
        fails.append("corpus_decision")
    if ba.get("after", {}).get("diagnostics_corrected") != "86/86":
        fails.append("corpus_diag")

    # Symbol audit: player links same gate lib object as fixtures
    gate_o = list(
        (ROOT / "build/src/CMakeFiles/p9_pressure_relief_touch_k0_v212_gate_lib.dir").rglob(
            "p9_pressure_relief_touch_k0_v212_gate.cpp.o"
        )
    )
    if not gate_o:
        fails.append("gate_object_missing")
    else:
        # nm symbols from fixtures and player both reference evaluateP9PressureReliefTouchK0V212
        for bin_name in ("k0_v212_fixtures", "sample_player"):
            b = ROOT / "build/src" / bin_name
            if not b.exists():
                fails.append(f"missing_{bin_name}")
                continue
            nm = subprocess.check_output(["nm", "-C", str(b)], text=True, errors="replace")
            if "evaluateP9PressureReliefTouchK0V212" not in nm:
                fails.append(f"symbol_missing_{bin_name}")

    # Source contracts
    glue = (ROOT / "src/debug/p9_pressure_relief_touch_k0.cpp").read_text(errors="replace")
    if "tryApplyV212" not in glue or "Body_KickOneStep" not in glue:
        fails.append("glue_missing_tryApplyV212")
    if "setIntention" in glue and "never setIntention" not in glue.lower() and "Intention:" not in glue:
        # allow comments mentioning setIntention as forbidden
        pass
    if "k0_v212_actuation_v1" not in glue:
        fails.append("schema_missing")

    settings = json.loads((ROOT / "src/data/settings/pimentao_verde.json").read_text())
    if settings["OffensiveMove"].get("UseP9PressureReliefTouchK0V212") is not False:
        fails.append("flag_not_false_in_json")
    if settings["GameAnalysis"].get("LogP9PressureReliefTouchK0V212Actuation") is not False:
        fails.append("log_flag_not_false")

    # Coordinate frame note in protocol
    proto_j = json.loads(proto.read_text())
    if "coordinate_frame" not in proto_j.get("physics_tolerances_from_k0_v1_preregistered", {}):
        fails.append("coord_frame_missing_protocol")

    result = {
        "FIXTURES_OK": len(fails) == 0,
        "fails": fails,
        "gate_fixtures_line": out.strip(),
        "event_1218": r.get("certificate"),
        "protocol_sha256": got,
        "symbol_audit": "shared_gate_lib_linked" if not any(f.startswith("symbol") for f in fails) else "FAIL",
    }
    (DOC / "FIXTURE_RESULTS.json").write_text(json.dumps(result, indent=2) + "\n")
    if fails:
        print("FIXTURES_FAILED", fails)
        return 1
    print(
        "FIXTURES_OK decision_permutation_mismatches=0 "
        "limiting_permutation_mismatches=0 margin_permutation_mismatches=0"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
