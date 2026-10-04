#!/usr/bin/env python3
"""Regression tests for CenterInsideSelectionPreference sanity metrics parsing."""

from __future__ import annotations

import os
import sys
import unittest

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from center_inside_selection_preference_metrics import (  # noqa: E402
    ball_at,
    build_ball_timeline,
    inside_pass_counts,
    post_override_outcomes,
    regression_fixture_rows,
    run_batch_route_audit,
    route_compare_from_audit,
)
from analyze_center_inside_selection_preference_probe import load_probes  # noqa: E402

DEFAULT_BATCH = (
    "/tmp/pv_debug/batch_runs/center_inside_selection_preference_sanity_20260703_094327"
)


@unittest.skipUnless(os.path.isdir(DEFAULT_BATCH), "sanity batch not present")
class SanityMetricsRegression(unittest.TestCase):
    batch_root = DEFAULT_BATCH

    def test_route_audit_nonzero(self) -> None:
        audit = run_batch_route_audit(self.batch_root)
        self.assertGreater(audit["match_count"], 0)
        self.assertGreater(len(audit["possessions"]), 0)
        routes = route_compare_from_audit(audit)
        self.assertGreater(routes["center_circulation"]["n"], 0)

    def test_inside_pass_counts_nonzero(self) -> None:
        counts = inside_pass_counts(self.batch_root)
        self.assertGreater(counts["inside_selected"], 0)
        self.assertGreaterEqual(counts["real_inside_selected"], 0)

    def test_ball_timeline_covers_override_cycle(self) -> None:
        fixtures = regression_fixture_rows(self.batch_root)
        self.assertGreaterEqual(len(fixtures), 1)
        row = fixtures[0]
        mk = row["_match"]
        match_dir = os.path.join(self.batch_root, mk)
        timeline = build_ball_timeline(match_dir)
        cy = int(row["cycle"])
        ball = ball_at(timeline, cy, max_gap=5)
        self.assertIsNotNone(ball, f"no ball at cycle {cy} in {mk}")
        probe_ball = row.get("ball_pos")
        if isinstance(probe_ball, dict):
            self.assertAlmostEqual(ball["x"], float(probe_ball["x"]), delta=0.01)
            self.assertAlmostEqual(ball["y"], float(probe_ball["y"]), delta=0.01)

    def test_post_override_outcomes_measurable(self) -> None:
        probes = load_probes(self.batch_root)
        post = post_override_outcomes(self.batch_root, probes)
        self.assertEqual(post["n"], sum(1 for p in probes if p.get("override_applied")))
        self.assertGreater(int(post["measured"]["+3"]), 0)
        self.assertGreater(int(post["measured"]["+5"]), 0)
        # At least one forward-progress signal at +5 or +10
        fwd5 = post["forward_progress_after_override"]["+5"]
        fwd10 = post["forward_progress_after_override"]["+10"]
        self.assertTrue(fwd5 > 0 or fwd10 > 0, "expected some forward progress after override")

    def test_override_fixture_fields(self) -> None:
        fixtures = regression_fixture_rows(self.batch_root)
        self.assertGreaterEqual(len(fixtures), 3)
        for row in fixtures:
            self.assertTrue(row.get("override_applied"))
            self.assertIn(row.get("quality_class"), ("forward_inside_good", "forward_inside_marginal"))
            self.assertLessEqual(int(row.get("override_candidate_rank") or 99), 3)


if __name__ == "__main__":
    raise SystemExit(unittest.main())
