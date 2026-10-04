# K0 V2.1.2 Decision Record

**Verdict:** `K0_V2_1_2_OPPONENT_CONTRACT_RESOLVED_OFFLINE_FEASIBLE`

**Name:** `K0_V2_1_2_OPPONENT_CONTRACT_FAIL_CLOSED`

**Production-ready:** false (offline + isolated C++ only). Does **not** authorize actuation or player shadow.

## Immutable history (preserved, not edited)

| Line | Status |
|------|--------|
| V1 | `K0_PHYSICS_PREDICTION_FAILED` |
| V2 | sampled upper bound not certified |
| V2.1 | blocked by `K0_V2_1_TRIG_INTERVAL_NOT_CERTIFIED` |
| V2.1.1 offline | `K0_V2_1_1_CONSERVATIVE_GATE_FEASIBLE` |
| V2.1.1 player | `K0_V2_1_1_NO_VALID_OPPONENT_CONTRACT_UNRESOLVED` |
| V2.1.2 | this record |

## Normative change

Empty considered set → `NO_VALID_OPPONENT` (REJECT). Geometry/thresholds identical to V2.1.1.

## Funnel

| Stage | N |
|-------|--:|
| NO_SUPPORT | 47 |
| structural | 41 |
| K0 V1 | 29 |
| K0 V2.1.2 | **23** |
| dry rate | 0.439 |
| vs V2.1.1 eligible | Δ = 0 |

Evaluated opponents among V1: min=11, median=11, p90=11, max=12, zero-events=0.

Event 1218: `WITHIN_CONSERVATIVE_TACKLE_ENVELOPE`. Actuation 11: same envelope outcomes as V2.1.1 geometry.

## Bars

FIXTURES_OK; false_accepts=0; empty_set_safe_accepts=0; perm mismatches=0; compute p99 ≪ 400 µs; symbol audit OK; precount hashes intact; V2.1.1 hashes intact.

## Explicit non-actions

No player integration, flags, hooks, smoke, matches, apply, PRE_EXPERIMENT/RCT, or commit.
