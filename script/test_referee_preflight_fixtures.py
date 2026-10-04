#!/usr/bin/env python3
"""Fixtures for referee preflight — must print FIXTURES_OK."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from preflight_referee_validity import evaluate_match


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _server_param(*, extra: int = 0, pens: int = 0, golden: int = 0, half_time: int = 300) -> str:
    return (
        f"(server_param (half_time {half_time})(nr_normal_halfs 2)"
        f"(nr_extra_halfs {extra})(penalty_shoot_outs {pens})(golden_goal {golden}))"
    )


def _rcg(
    playmodes: list[tuple[int, str]],
    balls: list[tuple[int, float, float]],
    *,
    extra: int = 0,
    pens: int = 0,
    include_server_param: bool = True,
) -> str:
    lines = ["ULG6"]
    if include_server_param:
        lines.append(_server_param(extra=extra, pens=pens))
    pm_by = {c: m for c, m in playmodes}
    ball_by = {c: (x, y) for c, x, y in balls}
    max_c = max([c for c, _ in playmodes] + [c for c, _, _ in balls] + [1])
    last = None
    for c in range(1, max_c + 1):
        if c in pm_by and pm_by[c] != last:
            lines.append(f"(playmode {c} {pm_by[c]})")
            last = pm_by[c]
        x, y = ball_by.get(c, (0.0, 0.0))
        lines.append(f"(show {c} ((b) {x} {y} 0 0))")
    return "\n".join(lines) + "\n"


def _runtime(coach: bool, cwr: bool, *, extra: int = 0, pens: bool = False) -> str:
    return json.dumps(
        {
            "coach": coach,
            "coach_w_referee": cwr,
            "trainer_scenario": "safe_kickoff",
            "requested_termination": {
                "nr_extra_halfs": extra,
                "penalty_shoot_outs": pens,
                "golden_goal": False,
            },
            "effective_termination": {
                "nr_extra_halfs": extra,
                "penalty_shoot_outs": pens,
                "golden_goal": False,
            },
            "termination_verify_ok": True,
        }
    ) + "\n"


def _full_lifecycle_playmodes() -> list[tuple[int, str]]:
    return [
        (1, "before_kick_off"),
        (2, "kick_off_l"),
        (10, "play_on"),
        (50, "kick_in_r"),
        (60, "play_on"),
        (100, "before_kick_off"),  # callHalfTime
        (105, "kick_off_r"),
        (110, "play_on"),
        (140, "corner_kick_l"),
        (150, "play_on"),
        (200, "time_over"),
    ]


def _full_trainer_log() -> str:
    return (
        "trainer: [safe_kickoff] sent_command=(start) reason=first_half_start ok=true "
        "cycle=1 previous_mode=before_kick_off start_count=1\n"
        "trainer: [safe_kickoff] start_ack reason=first_half_start cycle=2 "
        "previous_mode=before_kick_off posterior_mode=kick_off_l start_count=1\n"
        "trainer: [safe_kickoff] first_play_on cycle=10\n"
        "trainer: [safe_kickoff] playmode_change cycle=50 to=kick_in_r\n"
        "trainer: [safe_kickoff] halftime_observed cycle=100\n"
        "trainer: [safe_kickoff] sent_command=(start) reason=second_half_start ok=true "
        "cycle=103 previous_mode=before_kick_off start_count=2\n"
        "trainer: [safe_kickoff] start_ack reason=second_half_start cycle=105 "
        "previous_mode=before_kick_off posterior_mode=kick_off_r start_count=2\n"
        "trainer: [safe_kickoff] second_play_on cycle=110\n"
        "trainer: [safe_kickoff] playmode_change cycle=140 to=corner_kick_l\n"
        "trainer: [safe_kickoff] normal_time_over cycle=200\n"
    )


class RefereePreflightFixtures(unittest.TestCase):
    def test_01_valid_complete_match_kick_in(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            balls[49] = (50, 0.0, 35.5)
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root)
            self.assertTrue(row["valid_complete_match"], row["invalid_reasons"])
            self.assertTrue(row["valid_for_behavioral_analysis"], row["invalid_reasons"])
            self.assertEqual(row["start_command_count"], 2)
            self.assertGreaterEqual(row["restart_exposure"]["kick_in"], 1)

    def test_02_valid_complete_match_corner(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 10.0, 10.0) for c in range(1, 210)]
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root)
            self.assertTrue(row["valid_for_behavioral_analysis"], row["invalid_reasons"])
            self.assertGreaterEqual(row["restart_exposure"]["corner_kick"], 1)

    def test_03_coach_without_referee(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, False))
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root)
            self.assertFalse(row["referee_present"])
            self.assertFalse(row["valid_for_behavioral_analysis"])
            self.assertIn("coach_without_referee", row["invalid_reasons"])

    def test_04_force_play_on(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(
                root / "logs" / "trainer_force_play_on.log",
                "trainer: [force_play_on] play_on at cycle 51\n",
            )
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root)
            self.assertGreater(row["force_play_on_count"], 0)
            self.assertFalse(row["valid_for_behavioral_analysis"])

    def test_05_oob_stuck_play_on(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            for c in range(10, 80):
                balls[c - 1] = (c, 60.0, 30.0)
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root, max_oob_play_on_streak=25)
            self.assertFalse(row["valid_for_behavioral_analysis"])
            self.assertIn("oob_frozen_under_play_on", row["invalid_reasons"])

    def test_06_stuck_kick_off(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, -7.0, -5.0) for c in range(1, 50)]
            _write(root / "logs" / "m.rcg", _rcg([(1, "kick_off_l")], balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(
                root / "logs" / "trainer_safe_kickoff.log",
                "trainer: [safe_kickoff] sent_command=(start) reason=first_half_start ok=true cycle=1\n",
            )
            row = evaluate_match(root)
            self.assertTrue(row["stuck_kick_off"])
            self.assertFalse(row["valid_for_behavioral_analysis"])

    def test_07_incomplete_lifecycle_rejected(self) -> None:
        """Single half (old smoke shape) must NOT be valid for behavioral analysis."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 10.0, 10.0) for c in range(1, 40)]
            _write(
                root / "logs" / "m.rcg",
                _rcg([(1, "kick_off_l"), (5, "play_on")], balls),
            )
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(
                root / "logs" / "trainer_safe_kickoff.log",
                "trainer: [safe_kickoff] sent_command=(start) reason=first_half_start ok=true cycle=1\n"
                "trainer: [safe_kickoff] first_play_on cycle=5\n",
            )
            row = evaluate_match(root)
            self.assertFalse(row["valid_complete_match"])
            self.assertFalse(row["valid_for_behavioral_analysis"])
            self.assertIn("halftime_not_observed", row["invalid_reasons"])

    def test_08_truncated_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            row = evaluate_match(root)
            self.assertFalse(row["valid_for_behavioral_analysis"])
            self.assertTrue(any("missing_rcg" in r or "truncated" in r for r in row["invalid_reasons"]))

    def test_09_playmode_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            raw = "\n".join(
                [
                    "ULG6",
                    _server_param(extra=0, pens=0),
                    "(playmode 1 kick_off_l)",
                    "(playmode 2 kick_off_l)",
                    "(show 1 ((b) 0 0 0 0))",
                    "(show 2 ((b) 0 0 0 0))",
                    "(playmode 5 play_on)",
                    "(playmode 6 play_on)",
                    "(show 5 ((b) 0 0 0 0))",
                    "(show 6 ((b) 0 0 0 0))",
                    "(playmode 10 kick_in_l)",
                    "(show 10 ((b) 0 34.5 0 0))",
                    "(show 11 ((b) 0 20 0 0))",
                    "(playmode 15 play_on)",
                    "(show 15 ((b) 0 20 0 0))",
                    "(playmode 100 before_kick_off)",
                    "(show 100 ((b) 0 0 0 0))",
                    "(playmode 105 kick_off_r)",
                    "(show 105 ((b) 0 0 0 0))",
                    "(playmode 110 play_on)",
                    "(show 110 ((b) 0 0 0 0))",
                    "(playmode 200 time_over)",
                    "(show 200 ((b) 0 0 0 0))",
                ]
            ) + "\n"
            _write(root / "logs" / "m.rcg", raw)
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root)
            modes = [m for _, m in row["playmodes_dedup"]]
            self.assertEqual(
                modes,
                [
                    "kick_off_l",
                    "play_on",
                    "kick_in_l",
                    "play_on",
                    "before_kick_off",
                    "kick_off_r",
                    "play_on",
                    "time_over",
                ],
            )
            self.assertTrue(row["valid_complete_match"], row["invalid_reasons"])

    def test_10_second_half_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 120)]
            pms = [
                (1, "before_kick_off"),
                (2, "kick_off_l"),
                (10, "play_on"),
                (100, "before_kick_off"),
            ]
            _write(root / "logs" / "m.rcg", _rcg(pms, balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(
                root / "logs" / "trainer_safe_kickoff.log",
                "trainer: [safe_kickoff] sent_command=(start) reason=first_half_start ok=true cycle=1\n"
                "trainer: [safe_kickoff] first_play_on cycle=10\n"
                "trainer: [safe_kickoff] halftime_observed cycle=100\n",
            )
            row = evaluate_match(root)
            self.assertFalse(row["valid_complete_match"])
            self.assertIn("second_half_not_started", row["invalid_reasons"])

    def test_11_start_during_restart_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            bad = _full_trainer_log().replace(
                "previous_mode=before_kick_off start_count=1",
                "previous_mode=kick_in_r start_count=1",
                1,
            )
            _write(root / "logs" / "trainer_safe_kickoff.log", bad)
            row = evaluate_match(root)
            self.assertFalse(row["valid_for_behavioral_analysis"])
            self.assertIn("start_during_normal_restart", row["invalid_reasons"])

    # --- Regulation termination fixtures (Etapa 4) ---

    def test_12_tied_score_extras_disabled_time_over(self) -> None:
        """1. Empate 0-0 com nr_extra_halfs=0 → time_over."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls, extra=0, pens=0))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True, extra=0, pens=False))
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root)
            self.assertEqual(row["extra_halfs_configured"], 0)
            self.assertIs(row["penalty_shoot_outs_configured"], False)
            self.assertFalse(row["time_extended_observed"])
            self.assertTrue(row["regulation_time_over_observed"])
            self.assertTrue(row["valid_complete_match"], row["invalid_reasons"])

    def test_13_tied_with_extras_enabled_rejects_time_extended(self) -> None:
        """2. Empate com extra halves → detectar time_extended e rejeitar."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 220)]
            pms = [
                (1, "before_kick_off"),
                (2, "kick_off_l"),
                (10, "play_on"),
                (100, "before_kick_off"),
                (105, "kick_off_r"),
                (110, "play_on"),
                (200, "before_kick_off"),  # end regulation, draw → extras
                (205, "kick_off_l"),  # extra half start
                (210, "play_on"),
            ]
            _write(root / "logs" / "m.rcg", _rcg(pms, balls, extra=2, pens=1))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True, extra=2, pens=True))
            _write(
                root / "logs" / "trainer_safe_kickoff.log",
                _full_trainer_log().replace("normal_time_over cycle=200\n", "")
                + "trainer: [safe_kickoff] refuse time_extended cycle=200\n"
                + "(referee time_extended)\n",
            )
            _write(root / "logs" / "rcssserver.log", "(referee time_extended)\n")
            row = evaluate_match(root)
            self.assertTrue(row["time_extended_observed"])
            self.assertFalse(row["valid_complete_match"])
            self.assertIn("time_extended_observed", row["invalid_reasons"])
            self.assertIn("extra_halfs_enabled", row["invalid_reasons"])

    def test_14_non_tied_time_over_normal(self) -> None:
        """3. Partida não empatada → time_over normal."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls, extra=0, pens=0))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True, extra=0, pens=False))
            log = _full_trainer_log() + "trainer: [safe_kickoff] score_hint left=1 right=0\n"
            _write(root / "logs" / "trainer_safe_kickoff.log", log)
            row = evaluate_match(root)
            self.assertTrue(row["regulation_time_over_observed"])
            self.assertFalse(row["time_extended_observed"])
            self.assertTrue(row["valid_complete_match"], row["invalid_reasons"])

    def test_15_penalty_shoot_outs_true_rejected_pre_match(self) -> None:
        """4. penalty_shoot_outs=true → configuração rejeitada antes da partida."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 30)]
            _write(
                root / "logs" / "m.rcg",
                _rcg([(1, "before_kick_off")], balls, extra=0, pens=1),
            )
            rt = {
                "coach": True,
                "coach_w_referee": True,
                "trainer_scenario": "safe_kickoff",
                "requested_termination": {
                    "nr_extra_halfs": 0,
                    "penalty_shoot_outs": False,
                    "golden_goal": False,
                },
                "effective_termination": {
                    "nr_extra_halfs": 0,
                    "penalty_shoot_outs": True,
                    "golden_goal": False,
                },
                "termination_verify_ok": False,
            }
            _write(root / "logs" / "referee_runtime.json", json.dumps(rt) + "\n")
            _write(
                root / "logs" / "termination_config_verify.json",
                json.dumps({"ok": False, "reasons": ["penalty_shoot_outs_mismatch"]}) + "\n",
            )
            _write(
                root / "logs" / "trainer_safe_kickoff.log",
                "trainer: [safe_kickoff] termination_config nr_extra_halfs=0 "
                "penalty_shoot_outs=true golden_goal=false ok=false\n"
                "trainer: [safe_kickoff] refuse_start bad_termination_config\n",
            )
            row = evaluate_match(root)
            self.assertFalse(row["valid_complete_match"])
            self.assertTrue(
                "penalty_shoot_outs_enabled" in row["invalid_reasons"]
                or "termination_config_verify_failed" in row["invalid_reasons"]
                or "termination_config_diverged_from_request" in row["invalid_reasons"],
                row["invalid_reasons"],
            )

    def test_16_termination_config_absent_closed_fail(self) -> None:
        """5. Config ausente → falha fechada."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            _write(
                root / "logs" / "m.rcg",
                _rcg(_full_lifecycle_playmodes(), balls, include_server_param=False),
            )
            rt = {
                "coach": True,
                "coach_w_referee": True,
                "trainer_scenario": "safe_kickoff",
            }
            _write(root / "logs" / "referee_runtime.json", json.dumps(rt) + "\n")
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root)
            self.assertFalse(row["valid_complete_match"])
            self.assertIn("termination_config_absent", row["invalid_reasons"])

    def test_17_effective_diverges_from_requested(self) -> None:
        """6. Valores efetivos diferentes dos solicitados → falha fechada."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            # RCG reports extras=2 while request was 0
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls, extra=2, pens=0))
            rt = {
                "coach": True,
                "coach_w_referee": True,
                "trainer_scenario": "safe_kickoff",
                "requested_termination": {
                    "nr_extra_halfs": 0,
                    "penalty_shoot_outs": False,
                    "golden_goal": False,
                },
                "effective_termination": {
                    "nr_extra_halfs": 2,
                    "penalty_shoot_outs": False,
                    "golden_goal": False,
                },
                "termination_verify_ok": False,
            }
            _write(root / "logs" / "referee_runtime.json", json.dumps(rt) + "\n")
            _write(root / "logs" / "trainer_safe_kickoff.log", _full_trainer_log())
            row = evaluate_match(root)
            self.assertFalse(row["valid_complete_match"])
            self.assertTrue(
                "termination_config_diverged_from_request" in row["invalid_reasons"]
                or "extra_halfs_enabled" in row["invalid_reasons"],
                row["invalid_reasons"],
            )

    def test_18_unexpected_third_start_invalid(self) -> None:
        """7. Terceiro (start) inesperado → inválido."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 210)]
            _write(root / "logs" / "m.rcg", _rcg(_full_lifecycle_playmodes(), balls))
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            log = (
                _full_trainer_log()
                + "trainer: [safe_kickoff] sent_command=(start) reason=extra_half_start ok=true "
                "cycle=201 previous_mode=before_kick_off start_count=3\n"
            )
            _write(root / "logs" / "trainer_safe_kickoff.log", log)
            row = evaluate_match(root)
            self.assertEqual(row["start_command_count"], 3)
            self.assertFalse(row["valid_complete_match"])
            self.assertTrue(
                any("start_command_count" in r or "unexpected_extra_start" in r for r in row["invalid_reasons"]),
                row["invalid_reasons"],
            )

    def test_19_truncated_after_cycle_6000_inconclusive(self) -> None:
        """8. Log truncado logo após ciclo 6000 → inconclusivo, não aprovado."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Synthetic short cycle numbers representing regulation end at 6000
            # without time_over (n_show >= 5995 with half_time=300).
            balls = [(c, 0.0, 0.0) for c in range(1, 6005)]
            pms = [
                (1, "before_kick_off"),
                (2, "kick_off_l"),
                (10, "play_on"),
                (3000, "before_kick_off"),
                (3005, "kick_off_r"),
                (3010, "play_on"),
                (6000, "before_kick_off"),
            ]
            _write(
                root / "logs" / "m.rcg",
                _rcg(pms, balls, extra=0, pens=0),
            )
            # Override half_time in server_param already 300 via helper
            _write(root / "logs" / "referee_runtime.json", _runtime(True, True))
            _write(
                root / "logs" / "trainer_safe_kickoff.log",
                "trainer: [safe_kickoff] sent_command=(start) reason=first_half_start ok=true "
                "cycle=1 previous_mode=before_kick_off start_count=1\n"
                "trainer: [safe_kickoff] first_play_on cycle=10\n"
                "trainer: [safe_kickoff] halftime_observed cycle=3000\n"
                "trainer: [safe_kickoff] sent_command=(start) reason=second_half_start ok=true "
                "cycle=3003 previous_mode=before_kick_off start_count=2\n"
                "trainer: [safe_kickoff] second_play_on cycle=3010\n"
                "MATCH_WRAPPER_TIMEOUT waiting for time_over after cycle 6000\n",
            )
            row = evaluate_match(root)
            self.assertFalse(row["valid_complete_match"])
            self.assertFalse(row["valid_for_behavioral_analysis"])
            self.assertIn("truncated_before_regulation_time_over", row["invalid_reasons"])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RefereePreflightFixtures)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.wasSuccessful():
        print("FIXTURES_OK")
        raise SystemExit(0)
    raise SystemExit(1)
