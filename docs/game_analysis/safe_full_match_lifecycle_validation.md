# safe_full_match_lifecycle_validation

**Verdict:** `SAFE_FULL_MATCH_LIFECYCLE_VALIDATED`

## Problem

`READY_FOR_CLEAN_ACQUISITION` was based on a 150s smoke that never reached
halftime. With `server::auto_mode=false`, `safe_kickoff` sent a single
`(start)` for the first half and then stuck after `callHalfTime()` returned
the server to `before_kick_off`.

## Diagnosis (code + execution)

### rcssserver-18.0.0

| Event | Mechanism | Evidence |
|-------|-----------|----------|
| End of first half | Referee audio `half_time` → `Stadium::callHalfTime()` | `referee.cpp` ~579–588 |
| Halftime state | `PM_BeforeKickOff`; `M_time = halfTime() * count` | `stadium.cpp` `callHalfTime` |
| Second-half start | Official `(start)` / `(dispstart)` → `Stadium::kickOff()` | `coach.cpp`, `monitor.cpp` |
| Kickoff side swap | `(time/half_time)%2`: 0→`kick_off_l`, 1→`kick_off_r` | `stadium.cpp` `kickOff` |
| Definitive end | `PM_TimeOver` + `time_up` | `referee.cpp` ~515–526 |
| Why stuck without 2nd start | `checkAutoMode()` only auto-kicks when `auto_mode=true` | `stadium.cpp` ~308–353 |

### Prior trainer bug

Sticky `s_start_sent=true` after the first `(start)` → no second-half start.

## Short half_time smoke (runtime-only `server::half_time=25`)

- Archive: `/tmp/pv_debug/safe_full_match_lifecycle_20260927_175119`
- Persist: `~/Desktop/pv_debug_archives/safe_full_match_lifecycle_20260927_175119`
- `start_command_count=2` (`first_half_start` @0, `second_half_start` @250)
- `kick_off_l` → play_on → kick_in/corner → `kick_off_r` → play_on → `time_over` @500
- `force_play_on_count=0`, OOB play_on streak=0, referee present

## Real-duration confirmation (default `half_time=300`, wall 750s)

- Archive: `/tmp/pv_debug/safe_full_match_lifecycle_real_20260927_175514`
- Persist: `~/Desktop/pv_debug_archives/safe_full_match_lifecycle_real_20260927_175514`
- `start_command_count=2` (`first_half_start` @0, `second_half_start` @3000)
- acks: `kick_off_l` then `kick_off_r`
- both halves `play_on`, natural restarts (`kick_in`+`goal_kick`), `time_over`
- `force_play_on_count=0`, OOB play_on=0, `valid_complete_match=true`

## Implementation

`src/sample_trainer.cpp` `safe_kickoff` full-match state machine:

1. `(start)` once → `first_half_start`
2. Detect real halftime (`before_kick_off` after first-half `play_on`)
3. Wait teams + stable before_kick_off + cooldown/ack
4. `(start)` once → `second_half_start`
5. Never start during normal restarts / play_on / after `time_over`
6. Expected starts in a normal two-half match: **exactly 2**

## Preflight / runners / manifesto

- `script/preflight_referee_validity.py` requires `valid_complete_match`
- fixtures → `FIXTURES_OK`
- runners: `PV_SERVER_HALF_TIME` / `NR_EXTRA_HALFS` / `PENALTY_SHOOT_OUTS` (runtime only)
- clean manifesto: `duration_s=750`, lifecycle gate, validation pointers
- interrupted acquire marked `INVALID_INCOMPLETE_MATCH_LIFECYCLE` (kept, unused)

## Finalization

- No long acquire started in this task
- Versioned flags remain false
- No commit
- Environment cleaned of runner PIDs
