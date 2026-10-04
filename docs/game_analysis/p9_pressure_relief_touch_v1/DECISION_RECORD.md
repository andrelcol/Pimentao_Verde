# DECISION_RECORD — K0_ONE_CYCLE_CONTROLLED_TOUCH

## Verdict

**`K0_ONE_CYCLE_TOUCH_FEASIBLE`**

## Pre-registered gates (all required)

| Gate | Result |
|------|--------|
| Zero persistent intention (`Body_KickOneStep`) | PASS (`PRIMITIVE_SEMANTICS.md`) |
| Action limited to one kick | PASS |
| Predicted control t+1 with margin (`CM_PROP_KICKABLE_15`) | PASS on accepts |
| Zero unsafe accepts on deterministic fixtures | PASS (`FIXTURES_OFFLINE.json`) |
| Exposure bars | PASS (29 ≥ 12 eligible; 47 NO_SUPPORT) |
| Dry rate | PASS (0.293 ≤ 0.60) |
| Robustness | PASS (`ROBUSTNESS.json`) |
| Runtime estimate vs C3/D0 envelope | PASS (p99 est. 286µs ≤ 400) |

No gate was relaxed post-hoc for exposure. Control margin was not chosen from outcome sweeps (robustness-only variants reported separately).

## Offline funnel (same 47 C3 V2 NO_SUPPORT, incl. prior 35 D0-eligible reference)

```text
47 NO_SUPPORT
→ 41 after shot/pass/back-pass filter
→ 47 with geometric direction available (pre-physical)
→ physical kick path open on non-excluded
→ 46 survive next-cycle control exclusion
→ 42 survive opponent-race exclusion
→ 29 K0 eligible
```

| Metric | Value |
|--------|------:|
| Eligible | 29 (61.7%) |
| Dry rate (structural) | 0.293 |
| CONTROLLED_DRIBBLE / LATERAL_ESCAPE | 58.6% / 41.4% |
| Median self–ball dist t+1 | 0.878 m |
| Median kickable margin t+1 | 0.044 m |
| Median opp dist t / t+1 | 5.07 / 5.42 m |
| Median ball progress x | +0.34 m |
| Median pressure Δ | +0.16 m |
| Median first_speed / kick_power | 0.52 / 22.7 |
| Runtime p50/p90/p99 (est.) | 286 / 286 / 286 µs |

Exclusion leaders: `OPPONENT_RACE_UNSAFE` 5, `SAFE_BACK_PASS` 4, `NO_SAFE_ACTION` 3, `PRIORITY_PASS` 2, `FIELD_BOUNDARY_UNSAFE` 2, others ≤1.

## Next-cycle pass (exploratory only)

Among eligible: `STILL_NO_PASS` 21, `NO_PASS_TO_LEAD_PASS_CANDIDATE` 8.  
**Not** used to retune geometry. Not a retention claim.

## D0 / environment preservation

| Item | Status |
|------|--------|
| D0 package / `D0_ACTUATION_SEMANTICS_CONFLICT` | Unmodified, preserved |
| C3 apply | false |
| F15 / V222 | false |
| Production C++ / flags / shadow / matches | none |
| PRE_EXPERIMENT / RCT | none |
| Commit | none |

## Allowed verdicts considered

- `STATELESS_TOUCH_PRIMITIVE_NOT_AVAILABLE` — not applicable (KickOneStep OK)
- `K0_EXPOSURE_TOO_LOW` — bars met
- `K0_NEXT_CYCLE_CONTROL_UNSAFE` — fixtures + accepts OK
- `K0_OPPONENT_RACE_UNSAFE` — fixtures + accepts OK
- `K0_ROBUSTNESS_FAILED` — flip rates under bars
- **`K0_ONE_CYCLE_TOUCH_FEASIBLE`** — selected

## Recommended next task (out of scope)

Prospective **shadow-only** logging of K0 eligibility bits (no actuation), after a separate implementation plan. Do not install IntentionDribble. Do not freeze PRE_EXPERIMENT until outcome review items in `OUTCOME_DEFINITION_REVIEW.md` are locked.
