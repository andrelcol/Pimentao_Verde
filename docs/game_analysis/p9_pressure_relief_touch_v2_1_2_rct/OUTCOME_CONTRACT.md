# OUTCOME_CONTRACT — K0 V2.1.2 RCT readiness

**Verdict:** `PRIMARY_OUTCOME_CONTRACT_UNRESOLVED`  
**Counting:** **not authorized** (stopped before episode outcome tallies).

## Baseline confirmation (pre-analysis gate)

| Check | Value | Status |
|-------|-------|--------|
| ACTUATION_PROTOCOL SHA256 | `25d9f5deb591571e1b7495cac3fd4e699f91f703162a8e599dcc393ff36f5baa` | OK |
| Actuation applications | 25 observable | OK |
| Categories | CD=7, LE=18 | OK |
| Physics failures | 0 | OK |
| P9 kickable t+1 | 25/25 | OK |
| Shadow events | 86 (SAFE 84, REJECT 2) | OK |
| Decision / diagnostic parity | 86/86 / 86/86 | OK |
| Flags | all `false` | OK |

Canonical archives (read-only):

- `/home/andrelcol/Desktop/pv_debug_archives/k0_v212_actuation_sanity_20261003_185413`
- `/home/andrelcol/Desktop/pv_debug_archives/k0_v212_shadow_full_match_extension_20260929_023529`

## Candidate A — K0 touch review (NOT frozen)

Source: `docs/game_analysis/p9_pressure_relief_touch_v1/OUTCOME_DEFINITION_REVIEW.md`  
SHA256: `fb0b6fc13d0338c72c1547a571cf599219a38e204613f26660cefb8a1317c92e`  
Manifest: `frozen_in_this_task=false`, `pre_experiment_frozen=false`.

| Field | Definition |
|-------|------------|
| Ciclo inicial | t0 = treatment decision cycle |
| Janela | 10 cycles |
| Posse | Team possession preferred |
| Retenção | Team retains; outlet counts |
| Progresso | ball.x end−start in attack +x |
| Nonnegative | Δx ≥ 0; exact 0 succeeds |
| −1.5 m | Safety only |
| Restart / half_end / time_over | Censor |
| Missing | Exclude |
| Loss | Fail at first opponent gain / tackle / intercept |
| LEFT/RIGHT | Side-aware attack +x |
| Contested / ball out | Fail |
| Lateral | Still passes if Δx≥0 |
| NOT_OBSERVABLE | Censor + missing |

## Candidate B — Carry freeze (different intervention)

Source: `docs/game_analysis/p9_pressure_relief_carry_v1/OUTCOME_DEFINITION.md`  
SHA256: `d28b8d28f04d51bc686e300aea9965beeecc776b981ba1d21091e95adc5229d9`  
Frozen for **PRESSURE_RELIEF_CARRY**, not K0 touch V2.1.2.

| Field | Definition |
|-------|------------|
| Janela | [t0, t0+10] |
| Success | Retain and ball/carrier progress ≥ 0.0 m |
| Fail regression | progress_x < −1.5 m (primary) |
| Anti-gaming | `|progress_x| < 0.5` lateral → not success |
| Censor / missing | Exclude |

## Classification-changing conflicts

1. Anti-gaming / Δx==0: touch SUCCESS vs carry not success.  
2. Progress subject: ball vs ball/carrier.  
3. Role of −1.5 m: safety vs primary fail.  
4. Lineage: carry ≠ touch freeze.  
5. Touch operational gaps (detector, GK, free ball, RIGHT transform).

Conflict fixtures: `fixtures/CONTRACT_CONFLICT_FIXTURES.json` → `FIXTURES_OK` (2 divergences).

## Stop

`PRIMARY_OUTCOME_CONTRACT_UNRESOLVED` — no invented freeze, no counting, no C++/flags/matches/RCT implementation.
