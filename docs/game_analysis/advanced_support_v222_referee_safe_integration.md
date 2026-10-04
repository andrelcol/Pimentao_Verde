# V2.2.2 / WorldModel Shadow — referee-safe integration

**Verdict:** `READY_FOR_CLEAN_ACQUISITION` restored after lifecycle validation

See `docs/game_analysis/safe_full_match_lifecycle_validation.md`
(`SAFE_FULL_MATCH_LIFECYCLE_VALIDATED` on short half_time **and** default half_time).

The prior 150s A/B/C smoke validated kickoff + natural restarts + zero
`force_play_on`, but **did not cover halftime**. That gap is closed.

## What still stands

| Item | Status |
|------|--------|
| `safe_kickoff` `(start)` (= monitor `dispstart`) | OK (now both halves) |
| `coach` + `coach_w_referee` | OK |
| `force_play_on` / `change_mode play_on` forbidden | OK |
| Preflight rejects coach-without-referee / OOB freeze / stuck kick_off / incomplete lifecycle | OK |
| Historical `INVALID_REFEREE_FOR_BEHAVIOR` | unchanged |
| F15 / V2.2.2 logic | untouched |

## Lifecycle fix

| Item | Change |
|------|--------|
| `sample_trainer` `safe_kickoff` | Full-match state machine: exactly 2× `(start)` |
| `preflight_referee_validity.py` | Requires `valid_complete_match` |
| Runners | Runtime `PV_SERVER_HALF_TIME` / `nr_extra_halfs` / `penalty_shoot_outs` |
| Clean manifesto | `duration_s=750`, lifecycle gate validated |
| Interrupted acquire | `INVALID_INCOMPLETE_MATCH_LIFECYCLE` (files kept; not for behavior) |

## Smoke A/B/C (historical, 150s)

Restart evidence only; superseded by full-lifecycle validation archives.

## Next acquire

Use clean manifesto (`duration_s=750`, complete-lifecycle preflight). **Not started here.**

No commit.
