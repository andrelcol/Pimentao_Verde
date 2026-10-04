#!/usr/bin/env python3
"""Orchestrate next_pass_dnn C++ fixtures + schema checks. Source of truth remains C++/CppDNN."""
from __future__ import annotations

import json
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/next_pass_prediction_dnn_v1"
MODEL = ROOT / "src/data/deep/pass_prediction_yushan_w_fw.txt"
EXPECTED = "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2"
BIN = ROOT / "build/src/next_pass_dnn_fixtures"


def feature_count_ode() -> int:
    # Mirror OffensiveDataExtractor::setOptions + extract feature cardinality
    n = 0
    n += 4  # ball_pos
    n += 1  # offside_count
    # TM x11
    tm_per = 1 + 1 + 2 + 2 + 4 + 1 + 1 + 1 + 11 + 3 + 1  # unum body pos polar rel in_off isK isG pass nearest goal
    n += 11 * tm_per
    # OPP x15: unum body pos polar relative only
    opp_per = 1 + 1 + 2 + 2 + 4
    n += 15 * opp_per
    return n


def main() -> int:
    checks = {}
    h = hashlib.sha256(MODEL.read_bytes()).hexdigest()
    checks["sha256"] = h == EXPECTED
    checks["feature_schema_463"] = feature_count_ode() == 463
    checks["output_mapping_doc"] = (DOC / "OUTPUT_MAPPING.md").exists()
    if not BIN.exists():
        print("BUILD_MISSING", BIN)
        return 2
    r = subprocess.run([str(BIN), str(MODEL)], cwd=str(ROOT), capture_output=True, text=True)
    print(r.stdout)
    if r.stderr:
        print(r.stderr, file=sys.stderr)
    checks["cpp_fixtures"] = "FIXTURES_OK" in r.stdout
    budget = None
    for line in r.stdout.splitlines():
        if line.startswith("COMPUTE_BUDGET_JSON "):
            budget = json.loads(line.split(" ", 1)[1])
    if budget:
        (DOC / "COMPUTE_BUDGET.json").write_text(json.dumps({"document": "COMPUTE_BUDGET", **budget}, indent=2) + "\n")
        checks["compute_budget"] = bool(budget.get("pass"))
    else:
        checks["compute_budget"] = False

    ok = all(checks.values())
    out = {
        "document": "FIXTURE_RESULTS",
        "FIXTURES_OK": ok,
        "checks": checks,
        "model_sha256": h,
        "cpp_returncode": r.returncode,
    }
    (DOC / "FIXTURE_RESULTS.json").write_text(json.dumps(out, indent=2) + "\n")
    print("FIXTURES_OK" if ok else "FIXTURES_FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
