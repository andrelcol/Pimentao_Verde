# safe_regulation_time_termination_validation

**Verdict:** `SAFE_REGULATION_TIME_TERMINATION_VALIDATED`

## Problem

Clean acquire `…_182427` block_2 experiment ended **0-0**. At cycle 6000 the
server emitted `(referee time_extended)` instead of regulation `time_over`.
The runner stopped correctly (`REFEREE_VALIDITY_FAILED`, no silent retry).

## Etapa 1 — rcssserver-18.0.0 semantics (local tree)

| Param | Unit / type | Default | Behaviour |
|-------|-------------|---------|-----------|
| `server::nr_extra_halfs` | count of **extra halves** (not seconds) | `2` (`NR_EXTRA_HALFS`) | When `>0` and score tied at end of normal time, referee sends `time_extended` and `callHalfTime` into OT (`referee.cpp` ~530–575). When `0`, `maximum_time == normal_time`. |
| `server::penalty_shoot_outs` | bool | `true` | If true and score still tied at `maximum_time`, `PenaltyRef` takes over instead of `PM_TimeOver`. |
| `server::golden_goal` | bool | `false` (v15+) | Ends OT early on score difference; irrelevant when extras=0. |
| `time_extended` | referee audio | — | Emitted only when entering an extra half after a draw (`extra_count==0` branch with tied score and extras enabled). |
| Expected with extras=0, pens=false | — | — | At end of regulation: `time_up` → `PM_TimeOver` for **both** tied and non-tied scores. Exactly two `(start)` commands in `safe_kickoff`. |

Other knobs that can extend play: `nr_extra_halfs>0`, `penalty_shoot_outs=true`, `golden_goal=true` (OT only). No other versioned config was changed.

Effective params are read from RCG `server_param` **before kickoff** via
`script/verify_server_termination_config.py` and archived in
`termination_config_verify.json` / `referee_runtime.json`.

## Runtime wiring (isolated only)

Forced on clean / safe_kickoff runners (cmdline + env, never versioned conf):

```text
server::nr_extra_halfs=0
server::penalty_shoot_outs=false
server::golden_goal=false
```

- `run_safe_kickoff_match.sh` and `run_real_match_isolated.sh` (safe_kickoff)
- trainer refuses `(start)` if `ServerParam` still has extras/pens/golden_goal
- preflight fails closed on `time_extended`, pens playmodes, config absent/diverge,
  or truncation at regulation without `time_over`

## Fixtures

`python3 script/test_referee_preflight_fixtures.py` → **`FIXTURES_OK`**

Cases 12–19 cover: tied extras=0→time_over; extras enabled→time_extended reject;
non-tied time_over; pens=true pre-match reject; config absent; effective diverge;
third `(start)`; truncated @6000 inconclusive.

## Smoke A — tied (defect reproduction)

- Archive: `/tmp/pv_debug/safe_reg_term_smoke_A_20260927_193624`
- Persist: `~/Desktop/pv_debug_archives/safe_reg_term_smoke_A_20260927_193624`
- Runtime: `half_time=25`, extras=0, pens=false
- Score **0-0**; `time_over` @500; `time_extended=false`
- `start_command_count=2`; `force_play_on_count=0`; OOB play_on=0
- `valid_complete_match=true`

## Smoke B — non-tied exposure

- Natural short (`half_time=40`): also **0-0** with clean `time_over` (same archive
  family `safe_reg_term_smoke_B_20260927_193841`). Non-tied score **not** obtained
  in the short natural run (no `force_play_on` / `change_mode`).
- Covered by fixture `test_14` + real-duration match below (score **2-0**).

## Real duration (`half_time=300`, wall 750s)

- Archive: `/tmp/pv_debug/safe_reg_term_real_ht300_20260927_194128`
- Persist: `~/Desktop/pv_debug_archives/safe_reg_term_real_ht300_20260927_194128`
- Effective pre-kickoff: extras=0, pens=false, half_time=300
- Score **2-0** (non-tied); `time_over` @6000; `time_extended=false`
- `start_command_count=2` (first @0, second @3000); kick_off_l then kick_off_r
- Restarts observed (kick_in=7, corner=1); `force_play_on_count=0`; OOB=0
- `valid_complete_match=true`

## Criteria checklist

| Criterion | Result |
|-----------|--------|
| referee_present | true |
| safe_start_used | true |
| force_play_on_count | 0 |
| start_command_count | 2 |
| two halves with play_on | true |
| nr_extra_halfs effective | 0 |
| penalty_shoot_outs effective | false |
| time_extended_observed | false |
| regulation_time_over_observed | true |
| valid_complete_match | true |
| OOB stuck | 0 |

## Manifest / acquire prep

- Original manifesto **not** edited: `PRE_EXPERIMENT_MANIFEST.json` (182427)
- New revision: `PRE_EXPERIMENT_MANIFEST_V2.json` (stamp `20260927_195509`)
- Prior blocks: `block_1=VALID_PILOT_INFORMATIONAL_ONLY`,
  `invalid_block_2=INVALID_EXTRA_TIME_CONFIGURATION` — both excluded from
  confirmatory dataset
- Long acquire **not** started in this task

## Prepared acquire command

```bash
PV_DEBUG_ARCHIVE_ROOT=$HOME/Desktop/pv_debug_archives \
PV_PORT_BASE=45500 \
PV_CLEAN_MANIFEST=$PWD/docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean/PRE_EXPERIMENT_MANIFEST_V2.json \
PV_SERVER_NR_EXTRA_HALFS=0 \
PV_SERVER_PENALTY_SHOOT_OUTS=false \
PV_SERVER_GOLDEN_GOAL=false \
bash script/run_advanced_support_v222_worldmodel_shadow_clean_acquire.sh all \
  2>&1 | tee /tmp/pv_clean_acquire_v2.log
```

New archive root (from V2 paths):  
`/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v222_worldmodel_shadow_clean_20260927_195509`  
— never append to `…_182427`.

## Finalization

- Versioned OffensiveMove flags remain false
- No F15 / threshold / instrumentation retune
- No commit
- Environment cleaned of smoke ports/PIDs
