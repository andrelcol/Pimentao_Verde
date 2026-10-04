# K0 SHADOW implementation report

## Verdict

**`K0_SHADOW_VALIDATED`**

## ETAPA 0 — control margin audit

**APPROVED (B).** Reported offline `median kickable margin = 0.044 m` is
`net_control_reserve = raw_kickable_reserve − required_control_margin`.
All 29 eligible events have `net_control_reserve ≥ 0`. Margin not reduced.
Details: `CONTROL_MARGIN_AUDIT.md`.

## ETAPA 1 — frozen hashes

Recorded in `FROZEN_ARTIFACT_HASHES_BEFORE_SHADOW.json` before C++/flag work.
Frozen offline docs were not mutated to fit runtime.

**Errata (serialization only, not retune):**
- `OFFLINE_RESULTS.json` stores some doubles as decimal JSON.
- Bit-parity historical checks use live Python recompute of the frozen
  algorithm on the same dumps vs C++ IEEE754 hex, plus discrete
  eligibility/`candidate_id` equality vs frozen results.
- Documented in `HISTORICAL_PARITY.json`.

## ETAPA 2 — pure C++ evaluator

| Item | Location |
|------|----------|
| Header | `src/debug/p9_pressure_relief_touch_k0.h` |
| Pure eval | `src/debug/p9_pressure_relief_touch_k0_eval.cpp` (`p9_pressure_relief_touch_k0_eval_lib`) |
| WM glue / shadow log | `src/debug/p9_pressure_relief_touch_k0.cpp` |
| Replay CLI | `build/src/k0_parity_replay` |

`evaluateP9PressureReliefTouchK0` never calls `doKick`, `Body_KickOneStep::execute`,
`setIntention`, or mutates agent state.

Future plan fields mirror `Body_KickOneStep(target, first_speed, force_mode=false)`
but **execute is never called**.

## ETAPA 3 — flags (default false)

| Flag | Setting path | Default |
|------|--------------|---------|
| `LogP9PressureReliefTouchK0Shadow` | GameAnalysis | false |
| `UseP9PressureReliefTouchK0` | OffensiveMove | false |

This task never enables `UseP9PressureReliefTouchK0`. Versioned
`pimentao_verde.json` ends with both false.

## ETAPA 4 — shadow integration

1. `Bhv_ChainAction::execute` — after first action category known, if not Shoot/Pass,
   call `shadowMaybeLog` then continue normal chain actuation.
2. `RolePlayer::doKick` — after chain returns false, before `Bhv_BasicOffensiveKick`
   (fallback path).

Shadow only: no `Body_KickOneStep`, no `setIntention`, never returns true for K0,
`K0_APPLIED` always 0.

## ETAPA 5–6

- Fixtures: `script/test_k0_touch_fixtures.py` → **FIXTURES_OK**
- Historical: `script/k0_historical_parity.py` → **47 events, 29 eligible, rates 1.0**

## ETAPA 7–8 — prospective smoke

Archive: `/tmp/pv_debug/batch_runs/k0_touch_shadow_smoke_20260928_213653`

| Arm | C3 | K0 | Notes |
|-----|---:|---:|-------|
| A (both off) | 0 | 0 | silent |
| B (C3 only) | 859 | 0 | no K0 |
| C (C3+K0 shadow) | 1685 | 2 (1 eligible) | `K0_APPLIED=0` |

Prospective replay of logged K0 events through shared lib: **all field rates 1.0**.
Runtime p99 ≈ 158 µs ≤ 400 µs budget.

## Environment finalization

| Item | Value |
|------|-------|
| UseP9PressureReliefTouchK0 | false |
| LogP9PressureReliefTouchK0Shadow | false (defaults; smoke runners only) |
| C3 apply | false |
| C3 shadow default | false |
| F15 / V222 | false |
| PRE_EXPERIMENT / RCT / long acquire | none |
| Commit | none |
| D0 conflict history | preserved |
| Intention / KickOneStep execute from K0 | none |
