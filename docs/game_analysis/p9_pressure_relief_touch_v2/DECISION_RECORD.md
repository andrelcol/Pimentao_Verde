# K0 V2 Collision Gate — Decision Record

## Verdict

**`K0_V2_COLLISION_GATE_FEASIBLE`**

Offline specification only. No production C++, flags, shadow, apply, matches,
PRE_EXPERIMENT, or RCT in this task.

## Immutable V1

| Item | Status |
|------|--------|
| V1 verdict | **`K0_PHYSICS_PREDICTION_FAILED`** (unchanged) |
| Forensic cause | `UNMODELED_PLAYER_BALL_COLLISION` |
| V1 archive | not re-approved; hashes in `V1_PRESERVATION_HASHES.json` |
| Evaluator `p9_pressure_relief_touch_k0_eval.cpp` | bit-identical to V1 freeze |

## Gate (hashed before counting)

Protocol: `COLLISION_GATE_PROTOCOL_V2_DRAFT.json`  
Pre-count hash: `PRECOUNT_PROTOCOL_HASHES.json`

```text
reject iff exists opponent with
  upper_bound_same_cycle_tackle_probability > 1e-15
```

Region = rcssserver body-relative formula (`fail = (|x|/L)^e + (|y|/W)^e`),
with `L = tackle_dist` (front) or `tackle_back_dist` (back).  
Archive params: `L_front=2`, `L_back=0`, `W=1.25`, `e=6`.

Uncertainty envelope (pre-registered, not fit to 1218): pos radius and body
half-width from `pos_count` / `body_count`; full body sweep if stale/ghost.

Not used: Euclidean disk, RCL future tackle command, outcome-calibrated thresholds.

## Fixtures

**`FIXTURES_OK`** — including event 1218 rejected by geometry
(`nominal_p ≈ 0.980`), lateral-outside-disk cases, back-disabled, LEFT/RIGHT,
hex determinism, formula parity.

## Funnel (47 NO_SUPPORT → K0 V1 → V2)

| Stage | N |
|------|--:|
| NO_SUPPORT | 47 |
| Structural prefilter | 41 |
| K0 V1 eligible | 29 |
| Rejected (nominal tackle) | 0 |
| Rejected (uncertainty only) | 0 |
| **K0 V2 eligible** | **29** |
| Dry rate (structural) | 0.293 |
| Class mix V2 | CONTROLLED_DRIBBLE 17 / LATERAL_ESCAPE 12 |

Historical V1-eligible stratum had **no** same-cycle frontal tackle-capable
opponents under this gate; exposure/dry bars still pass. The gate is still
required: actuation event 1218 is a real counterexample outside that stratum.

## Actuation sanity V1 (11 applies)

| Subset | Gate |
|--------|------|
| Divergent 1218 | **reject** (physics) |
| Other 10 (same-cycle C3 dumps) | accept under gate (not a safety proof) |

## Bars

| Bar | Result |
|-----|--------|
| Event 1218 reject | pass |
| Fixtures zero unsafe | pass |
| min V2 eligible ≥ 12 | 29 pass |
| dry rate ≤ 0.60 | 0.293 pass |
| reject→accept flip ≤ 0.05 | 0 pass |
| gate p99 ≤ 400 µs | ≈211 µs pass |

## Radial comparison (explanatory)

On the 29 V1-eligible historical events, physical and disk gates both rejected 0.
Disk remains **non-authoritative** (see `RADIAL_GATE_COMPARISON.json`).

## Next (out of this task)

1. Implement gate in shared C++ evaluator (consume frozen protocol).  
2. Shadow + parity validation.  
3. New actuation sanity on a **new** archive (protocol V2).
