# WingProgressionCentralSupportDryRun

Offline diagnosis of whether **p9/u10 central/half-space support** could make `u11/u7 wing progression` viable — without changing pass generator, Chain, or movement.

## Context

`PassGenerationInsideOptionAudit` found:

- Wing progression: 72 events, **3 real_inside**, blocker `no_receiver_positioned` (66.8% global)
- p9/u10 typically too far/wide when u11/u7 carries on the wing

This dry-run tests if **virtual support slots** are geometrically reachable and passable.

## Corpus

`/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129`

## Virtual policies

| Policy | Slot |
|--------|------|
| A | p9 central pin: x+6, abs_y 11 |
| B | u10 central: x+2, abs_y 6 |
| C | u10 half-space runner: x+6, abs_y 13 |
| D | staggered p9/u10 triangle |
| E | u8 weak-side central |
| F | no viable |

## Feature criteria

Recommend movement-only sanity **only if**:

- ≥15% wing progression possessions with safe/marginal virtual slot
- ≥10 possessions with useful slot
- reach T-10/T-8 plausible
- not repeating U10Connector/P9Pocket failures

## Run

```bash
python3 script/analyze_wing_progression_central_support_dryrun.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129 \
  --output /tmp/pv_debug/wing_progression_central_support_dryrun.txt
```

## Output

`/tmp/pv_debug/wing_progression_central_support_dryrun.txt`

## Constraints

- No behavior, no new matches, no experimental flags
- No Chain / pass generator / ShootGenerator / movement changes
