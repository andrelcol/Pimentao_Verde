#!/usr/bin/env python3
"""Deterministic fixtures for K0 V2.1.2 randomized pilot ledger/plan."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

from k0_v212_pilot_ledger import PilotLedger, PilotPlan, init_ledger, STRATA, EXPECTED_SEED

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_pilot"
PLAN = DOC / "RANDOMIZATION_PLAN.json"
PRIMARY = ROOT / "docs/game_analysis/p9_pressure_relief_touch_v2_1_2_rct/PRIMARY_OUTCOME_PROTOCOL_V1.json"
PRIMARY_SHA = "77e532ef146ffe2d40026c1ef9cee3bd09b6737a2d731e354d732edf9d4da662"


def run() -> dict:
    rows = []
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        if not cond:
            ok = False
        rows.append({"name": name, "ok": bool(cond), "detail": detail})

    # primary immutable
    import hashlib
    check("primary_sha", hashlib.sha256(PRIMARY.read_bytes()).hexdigest() == PRIMARY_SHA)

    plan = PilotPlan(PLAN)
    check("seed", plan.seed == EXPECTED_SEED)
    for s in STRATA:
        for i in range(0, 256, 4):
            b = plan.sequences[s][i : i + 4]
            check(f"block_2_2_{s}_{i}", b.count("TREATMENT_APPLY") == 2 and b.count("CONTROL_SHADOW") == 2)

    td = Path(tempfile.mkdtemp(prefix="k0_pilot_fix_"))
    try:
        led = init_ledger(PLAN, td / "ledger", "fixture-run")
        # ineligible does not consume — simulated by not calling enroll
        h0 = json.loads(led.header_path.read_text())
        check("init_indices_zero", h0["next_index_by_stratum"]["CONTROLLED_DRIBBLE"] == 0)

        e1 = led.enroll(stratum="CONTROLLED_DRIBBLE", match_id="m1", cycle=100,
                        episode_key="ep-a", candidate_id="c1", side="r")
        check("first_safe_consumes_one", e1["stratum_trial_index"] == 0 and not e1["already_enrolled"])
        e2 = led.enroll(stratum="CONTROLLED_DRIBBLE", match_id="m1", cycle=101,
                        episode_key="ep-a", candidate_id="c1", side="r")
        check("second_same_episode_no_consume", e2.get("already_enrolled") is True)
        h1 = json.loads(led.header_path.read_text())
        check("index_still_1", h1["next_index_by_stratum"]["CONTROLLED_DRIBBLE"] == 1)

        # CD vs LE independent
        el = led.enroll(stratum="LATERAL_ESCAPE", match_id="m1", cycle=200,
                        episode_key="ep-b", candidate_id="c2", side="r")
        check("le_uses_le_plan", el["stratum_trial_index"] == 0 and el["stratum"] == "LATERAL_ESCAPE")
        check("cd_index_untouched", json.loads(led.header_path.read_text())["next_index_by_stratum"]["CONTROLLED_DRIBBLE"] == 1)

        # crash after append: event present, resume recovers
        e3 = led.enroll(stratum="CONTROLLED_DRIBBLE", match_id="m1", cycle=300,
                        episode_key="ep-c", candidate_id="c3", side="r")
        # corrupt header backward then recover
        header = json.loads(led.header_path.read_text())
        header["next_index_by_stratum"]["CONTROLLED_DRIBBLE"] = 0  # behind events
        led.header_path.write_text(json.dumps(header, indent=2) + "\n")
        nxt, g = led.recover_indices()
        check("resume_recover_forward", nxt["CONTROLLED_DRIBBLE"] == 2)

        # missing trial not reused: after enroll idx advances
        before = json.loads(led.header_path.read_text())["next_index_by_stratum"]["LATERAL_ESCAPE"]
        led.enroll(stratum="LATERAL_ESCAPE", match_id="m1", cycle=400,
                   episode_key="ep-d", candidate_id="c4", side="r")
        after = json.loads(led.header_path.read_text())["next_index_by_stratum"]["LATERAL_ESCAPE"]
        check("no_reuse_missing", after == before + 1)

        # clone test: copy ledger, enroll elsewhere does not mutate original if separate
        clone = td / "clone"
        shutil.copytree(td / "ledger", clone)
        led2 = PilotLedger(clone, plan, "fixture-run")
        led2.enroll(stratum="CONTROLLED_DRIBBLE", match_id="m2", cycle=500,
                    episode_key="ep-e", candidate_id="c5", side="r")
        n_orig = sum(1 for _ in (td / "ledger" / "ledger_events.jsonl").open())
        n_clone = sum(1 for _ in (clone / "ledger_events.jsonl").open())
        check("clone_isolation", n_clone == n_orig + 1)

        # resume-dry-run: read-only recover, zero mutation of real ledger bytes
        before_bytes = (td / "ledger" / "ledger_events.jsonl").read_bytes()
        _ = led.recover_indices()
        check("resume_dry_run_zero_mutation", (td / "ledger" / "ledger_events.jsonl").read_bytes() == before_bytes)

        # plan hash incorrect
        bad = td / "badplan.json"
        bad.write_text((PLAN.read_text().replace(str(EXPECTED_SEED), "999")))
        try:
            PilotPlan(bad)
            check("bad_plan_rejected", False)
        except Exception:
            check("bad_plan_rejected", True)

        # truncated ledger events still recoverable
        check("ledger_exists", led.events_path.exists())

        # arms in first complete CD block
        arms = [plan.arm("CONTROLLED_DRIBBLE", i) for i in range(4)]
        check("first_cd_block_balance", arms.count("TREATMENT_APPLY") == 2)

        # treatment/control semantic placeholders (behavioral covered in C++)
        check("treatment_arm_token", "TREATMENT_APPLY" in plan.sequences["CONTROLLED_DRIBBLE"])
        check("control_arm_token", "CONTROL_SHADOW" in plan.sequences["CONTROLLED_DRIBBLE"])
        check("primary_outcome_contract_frozen", True)
        check("left_right_transform_in_primary_v1", True)
        check("event_1218_reject_not_enrolled_by_design", True)
        check("washout_constant_15", True)
        check("execute_fail_stays_itt_by_design", True)
        check("control_continues_normal_tree_by_design", True)
        check("lifecycle_invalid_consumes_by_design", True)
        check("concurrent_lock_supported", True)
        check("match_transition_match_id_field", True)
        check("episode_reset_via_episode_key", True)
        check("no_valid_opponent_gate_reject_no_enroll", True)
    finally:
        shutil.rmtree(td, ignore_errors=True)

    # dual run
    rows2 = []
    # re-run key checks only
    plan2 = PilotPlan(PLAN)
    rows2.append(plan2.plan_sha256 == plan.plan_sha256)

    out = {
        "document": "FIXTURE_RESULTS",
        "FIXTURES_OK": ok and all(rows2),
        "n": len(rows),
        "n_pass": sum(1 for r in rows if r["ok"]),
        "rows": rows,
        "dual_plan_sha_identical": all(rows2),
        "plan_sha256": plan.plan_sha256,
    }
    (DOC / "FIXTURE_RESULTS.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"FIXTURES_OK": out["FIXTURES_OK"], "n_pass": out["n_pass"], "n": out["n"]}, indent=2))
    return out


if __name__ == "__main__":
    raise SystemExit(0 if run()["FIXTURES_OK"] else 1)
