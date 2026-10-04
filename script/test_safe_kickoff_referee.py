#!/usr/bin/env python3
"""Fixture tests for safe_kickoff referee analyzer criteria."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from analyze_safe_kickoff_referee import evaluate, parse_rcg, scan_trainer_log


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _rcg(playmodes: list[tuple[int, str]], ball_xy: list[tuple[int, float, float]]) -> str:
    lines = ["(ul 0)"]
    pm_by = {c: m for c, m in playmodes}
    balls = {c: (x, y) for c, x, y in ball_xy}
    max_c = max([c for c, _ in playmodes] + [c for c, _, _ in ball_xy] + [1])
    last_pm = None
    for c in range(1, max_c + 1):
        if c in pm_by and pm_by[c] != last_pm:
            lines.append(f"(playmode {c} {pm_by[c]})")
            last_pm = pm_by[c]
        x, y = balls.get(c, (0.0, 0.0))
        lines.append(f"(show {c} ((b) {x} {y} 0 0))")
    return "\n".join(lines) + "\n"


class SafeKickoffAnalyzerTests(unittest.TestCase):
    def test_parse_oob_streak(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rcg = Path(td) / "m.rcg"
            # 10 in-field, then 30 OOB
            balls = [(c, 0.0, 0.0) for c in range(1, 11)]
            balls += [(c, 60.0, 0.0) for c in range(11, 41)]
            _write(rcg, _rcg([(1, "play_on")], balls))
            info = parse_rcg(rcg)
            self.assertEqual(info["max_oob_streak"], 30)
            self.assertEqual(info["max_oob_streak_during_play_on"], 30)
            self.assertGreater(info["ball_oob_pct"], 50)

    def test_validated_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 0.0, 0.0) for c in range(1, 80)]
            # brief OOB during kick_in placement
            balls += [(c, 0.0, 35.5) for c in range(80, 85)]
            balls += [(c, 0.0, 34.0) for c in range(85, 120)]
            balls += [(c, 53.5, 20.0) for c in range(120, 125)]
            balls += [(c, 40.0, 0.0) for c in range(125, 160)]
            _write(
                root / "logs" / "m.rcg",
                _rcg(
                    [
                        (1, "before_kick_off"),
                        (5, "kick_off_l"),
                        (20, "play_on"),
                        (80, "kick_in_r"),
                        (90, "play_on"),
                        (120, "goal_kick_l"),
                        (130, "play_on"),
                    ],
                    balls,
                ),
            )
            _write(
                root / "logs" / "trainer_safe_kickoff.log",
                "trainer: [safe_kickoff] sent_command=(start) ok=true cycle=3\n"
                "trainer: [safe_kickoff] first_play_on cycle=20\n"
                "trainer: [safe_kickoff] playmode_change to=kick_in_r\n"
                "trainer: [safe_kickoff] playmode_change to=goal_kick_l\n",
            )
            row = evaluate(root, max_oob_streak=25)
            self.assertEqual(row["verdict"], "SAFE_KICKOFF_HELPER_VALIDATED")
            self.assertTrue(row["criteria"]["zero_force_play_on_change_mode"])
            self.assertTrue(row["criteria"]["kick_in_restart"])
            self.assertTrue(row["criteria"]["endline_restart"])

    def test_force_play_on_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 60.0, 30.0) for c in range(1, 200)]
            _write(
                root / "logs" / "m.rcg",
                _rcg([(1, "kick_off_l"), (51, "play_on")], balls),
            )
            _write(
                root / "logs" / "trainer_force_play_on.log",
                "trainer: [force_play_on] play_on at cycle 51\n",
            )
            row = evaluate(root, max_oob_streak=25)
            self.assertNotEqual(row["verdict"], "SAFE_KICKOFF_HELPER_VALIDATED")
            self.assertFalse(row["criteria"]["zero_force_play_on_change_mode"])
            self.assertFalse(row["criteria"]["oob_streak_within_limit"])
            self.assertGreater(row["max_oob_streak_during_play_on"], 25)

    def test_no_restart_inconclusive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            balls = [(c, 10.0, 10.0) for c in range(1, 100)]
            _write(
                root / "logs" / "m.rcg",
                _rcg([(1, "before_kick_off"), (2, "kick_off_l"), (10, "play_on")], balls),
            )
            _write(
                root / "logs" / "trainer_safe_kickoff.log",
                "trainer: [safe_kickoff] sent_command=(start) ok=true cycle=1\n"
                "trainer: [safe_kickoff] first_play_on cycle=10\n",
            )
            row = evaluate(root, max_oob_streak=25)
            self.assertEqual(row["verdict"], "INCONCLUSIVE_NO_RESTART_EXPOSURE")

    def test_scan_trainer_start(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.log"
            _write(p, "trainer: [safe_kickoff] sent_command=(start) ok=true cycle=4\n")
            info = scan_trainer_log(p)
            self.assertTrue(info["has_start_command"])
            self.assertFalse(info["has_force_play_on"])


if __name__ == "__main__":
    unittest.main()
