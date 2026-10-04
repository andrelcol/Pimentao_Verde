# SMOKE_REPORT

All four lifecycle smokes reached `time_over` at cycle 600 (`half_time=30`), extras=0, two `(start)` via current `sample_trainer` with `PV_SAFE_KICKOFF_REFEREE_PROBE=0`.

| Smoke | Arm | Side | Opponent | Port | Lifecycle |
| --- | --- | --- | --- | --- | --- |
| 0 | MAY20 | LEFT | HELIOS2025 | 49600 | VALID |
| -1 | CURRENT | RIGHT | HELIOS2025 | 49620 | VALID |
| -2 | MAY20 | RIGHT | TitasDaRobotica | 49640 | VALID |
| -3 | CURRENT | LEFT | TitasDaRobotica | 49660 | VALID |

Canonical v1 (first `(move)` per unum + sorted `team_graphic` tiles): historical Titas = historical HELIOS = Arm A smokes = Arm B smokes (`formation` `ca53d1b9…`, graphic `9544b525…`, 224 tiles, protocol 18, 12 inits).

`MAY20_CANDIDATE_STARTUP_FINGERPRINT_MISMATCH` = false.

Kickoff helper is screening infrastructure (current trainer), not Arm A C++. Player/coach binaries are arm-specific.
