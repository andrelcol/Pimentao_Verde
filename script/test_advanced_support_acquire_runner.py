#!/usr/bin/env python3
"""Fixture tests for acquisition runner control-flow (no real matches)."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import analyze_advanced_support_exposure as exp  # noqa: E402


def _write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def _runtime(match: Path, *, v22=True, log_act=True, min_x=18.0, pocket=True):
    rs = match / "runtime_settings"
    rs.mkdir(parents=True, exist_ok=True)
    pv = {
        "OffensiveMove": {
            "UseAdvancedOffensiveSupportV22": v22,
            "AdvancedSupportV22CarrierMinX": min_x,
            "AdvancedSupportV22EnableReachablePocket": pocket,
        },
        "GameAnalysis": {
            "EnableGameAnalysisLog": True,
            "LogAdvancedSupportActuation": log_act,
            "GameAnalysisLogDir": "/tmp/fake",
            "GameAnalysisSnapshotInterval": 50,
        },
    }
    (rs / "pimentao_verde.json").write_text(json.dumps(pv, indent=2) + "\n")
    (rs / "helios2025.json").write_text(json.dumps(pv, indent=2) + "\n")
    (rs / "teams.conf").write_text(
        json.dumps(
            {
                "Rinobot-Team": "data/settings/pimentao_verde.json",
                "Pimentao_Verde": "data/settings/pimentao_verde.json",
                "HELIOS2025": "data/settings/helios2025.json",
            },
            indent=2,
        )
        + "\n"
    )


def fixture_valid_no_assignment(tmp: Path) -> Path:
    m = tmp / "match_valid_no_assign"
    _runtime(m)
    _write_jsonl(
        m / "match_meta.jsonl",
        [
            {
                "type": "match_meta",
                "team": "Rinobot-Team",
                "opponent": "HELIOS2025",
                "side": "right",
                "settings_file": "data/settings/pimentao_verde.json",
                "use_advanced_offensive_support_v22": True,
                "advanced_support_v22_carrier_min_x": 18.0,
                "advanced_support_v22_enable_reachable_pocket": True,
            }
        ],
    )
    _write_jsonl(
        m / "cycle_snapshot.jsonl",
        [{"type": "cycle_snapshot", "cycle": 50, "play_mode": "play_on", "ball_pos": {"x": 5, "y": 0}}],
    )
    _write_jsonl(
        m / "support_analysis.jsonl",
        [
            {
                "type": "offensive_support_snapshot",
                "cycle": 100,
                "ball_carrier_unum": 10,
                "ball_carrier_pos": {"x": 12.0, "y": 5.0},
                "likely_possession_reason": "teammate_kickable",
                "kickable_by_us": True,
            }
        ],
    )
    return m


def fixture_invalid_config(tmp: Path) -> Path:
    m = tmp / "match_invalid_config"
    _runtime(m, v22=False, log_act=False)
    _write_jsonl(
        m / "match_meta.jsonl",
        [
            {
                "type": "match_meta",
                "use_advanced_offensive_support_v22": False,
                "settings_file": "data/settings/pimentao_verde.json",
            }
        ],
    )
    _write_jsonl(m / "cycle_snapshot.jsonl", [{"type": "cycle_snapshot", "cycle": 0, "play_mode": "play_on"}])
    _write_jsonl(m / "support_analysis.jsonl", [])
    return m


def fixture_no_log(tmp: Path) -> Path:
    m = tmp / "match_no_log"
    m.mkdir(parents=True, exist_ok=True)
    return m


def fixture_with_assignment(tmp: Path) -> Path:
    m = tmp / "match_with_assign"
    _runtime(m)
    _write_jsonl(
        m / "match_meta.jsonl",
        [
            {
                "type": "match_meta",
                "use_advanced_offensive_support_v22": True,
                "advanced_support_v22_carrier_min_x": 18.0,
                "advanced_support_v22_enable_reachable_pocket": True,
                "settings_file": "data/settings/pimentao_verde.json",
                "team": "Rinobot-Team",
                "opponent": "HELIOS2025",
            }
        ],
    )
    _write_jsonl(
        m / "cycle_snapshot.jsonl",
        [{"type": "cycle_snapshot", "cycle": 200, "play_mode": "play_on", "ball_pos": {"x": 30, "y": 0}}],
    )
    _write_jsonl(
        m / "support_analysis.jsonl",
        [
            {
                "type": "offensive_support_snapshot",
                "cycle": 200,
                "ball_carrier_unum": 9,
                "ball_carrier_pos": {"x": 25.0, "y": 0.0},
                "likely_possession_reason": "teammate_kickable",
                "kickable_by_us": True,
            },
            {
                "type": "advanced_offensive_support",
                "cycle": 200,
                "assignment_created": True,
                "support_version": "v2.2",
                "self_unum": 10,
            },
            {
                "type": "advanced_support_actuation",
                "cycle": 200,
                "assignment_id": "10_200",
                "assignment_created": True,
                "assignment_created_cycle": 200,
                "self_unum": 10,
                "selected_movement_module": "advanced_support",
                "actuation_outcome": "dash",
                "distance_to_target_before": 5.0,
                "self_x": 20,
                "self_y": 10,
                "target_x": 25,
                "target_y": 10,
            },
        ],
    )
    return m


def smoke_allows_batch(ok: bool, errors) -> bool:
    """Policy: only infrastructure OK allows continuing; assignments optional."""
    return ok and not errors


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="pv_acquire_fixtures_"))
    try:
        m1 = fixture_valid_no_assignment(tmp)
        ok1, err1 = exp.validate_match_infrastructure(m1)
        rep1 = exp.analyze_match(m1)
        assert ok1, err1
        assert rep1["assignments_created"] == 0
        assert rep1["exposure_class"] == "no_exposure"
        assert smoke_allows_batch(ok1, err1), "valid no-assign must allow batch"

        m2 = fixture_invalid_config(tmp)
        ok2, err2 = exp.validate_match_infrastructure(m2)
        assert not ok2
        assert not smoke_allows_batch(ok2, err2), "invalid config must abort"

        m3 = fixture_no_log(tmp)
        ok3, err3 = exp.validate_match_infrastructure(m3)
        assert not ok3
        assert "missing_match_meta" in err3 or "missing_support_analysis" in err3
        assert not smoke_allows_batch(ok3, err3)

        m4 = fixture_with_assignment(tmp)
        ok4, err4 = exp.validate_match_infrastructure(m4)
        rep4 = exp.analyze_match(m4)
        assert ok4, err4
        assert rep4["assignments_created"] >= 1
        assert rep4["carrier_x_stats"]["gt_min_x"] >= 1
        assert smoke_allows_batch(ok4, err4)

        print("FIXTURES_OK")
        print("  valid_no_assignment -> allow_batch")
        print("  invalid_config -> abort")
        print("  no_log -> abort")
        print("  with_assignment -> allow_batch")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
