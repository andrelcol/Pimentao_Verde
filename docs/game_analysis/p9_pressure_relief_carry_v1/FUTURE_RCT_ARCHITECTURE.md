# Future RCT architecture — PRESSURE_RELIEF_CARRY

**Status:** architecture only — **not** a confirmatory PRE_EXPERIMENT.  
**Prerequisite:** implement D0 + parity smoke + `C3_SHADOW_VALIDATED` still holding.

## Stratum

```
C3.decision == NO_SUPPORT_REGION
∧ PRESSURE_RELIEF_CARRY eligible
∧ first eligible event in possession
```

Exclude: SAFE_BACK_PASS preferred; priority shoot/pass; no safe corridor; mandatory clear.

## Arms

| Arm | Behavior |
|-----|----------|
| **Treatment** | Apply **exactly** `D0_ONE_ACTION_CARRY` (one Body_Dribble-equivalent decision) |
| **Control** | Current P9 behavior (chain + basic offensive kick unchanged) |
| **Support** | C3 remains **shadow**; no OUTLET assignment |

## Randomization (when implemented later)

- Unit: possession episode  
- New `run_id`, seed, plan, archive (never reuse V222 / C3 smoke ledgers)  
- ITT: assign at first eligible event; analyze assigned arm  
- Washout: no carry lock across possessions  
- Control: zero code-path change beyond arm flag  
- F15 / V222 / ApplyC3Outlet: **false**

## Primary / safety

As in `OUTCOME_DEFINITION.md`.

## Blockers before freeze

1. C++ D0 implementation behind default-false flag  
2. Runtime↔offline parity = 1.0 on carry dumps  
3. Prospective shadow/smoke with treatment **off** still clean  
4. Then — and only then — PRE_EXPERIMENT manifesto  

## Non-goals of this document

No sequence generation, no long acquire, no confirmatory freeze.
