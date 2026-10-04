# Future stratified RCT design (NOT frozen — architecture only)

**Status:** draft architecture. Not a confirmatory PRE_EXPERIMENT manifesto.  
**Prerequisite offline verdict:** `SUPPORT_AND_CARRIER_HYBRID_REQUIRED`  
**Prerequisite shadow:** C3 hybrid shadow must reach `C3_SHADOW_VALIDATED` with full-WM parity=1.0.

## Shared constraints

- New `run_id` / seed / plan / archive (never reuse V222 ledger)
- Possession randomization
- F15 / V222 / ApplyC3 remain false until an experiment explicitly enables one arm
- RCG never used as runtime input
- Full perceived-opponent dump required

## Stratum A — `OUTLET_AVAILABLE`

| Field | Spec |
|-------|------|
| Eligibility | C3 decision == OUTLET_AVAILABLE (utility-pass ∧ safety-pass) |
| Treatment | Apply OUTLET assignment to selected runner/target |
| Control | Shadow same OUTLET; zero assignment |
| P9 | Frozen (no carrier policy change) |
| Primary candidates | `SAFE_OUTLET_PERSISTED_GE_2` **or** `REAL_OPTION_PERSISTED_GE_2` only after proving semantic equivalence |
| Safety | zero offside; defensive transition bars; no assignment contamination in control |

## Stratum B — `NO_SUPPORT_REGION`

| Field | Spec |
|-------|------|
| Eligibility | C3 == NO_SUPPORT_REGION ∧ `PRESSURE_RELIEF_CARRY` eligible (see `p9_pressure_relief_carry_v1/`) |
| Treatment | **D0_ONE_ACTION_CARRY** only (`ONE_ACTION_CARRY_FEASIBLE`) — not SAFE_BACK_PASS / shield |
| Control | Current P9 behavior |
| Support | C3 shadow only; no OUTLET apply |
| Primary | `RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS` |
| Safety | turnovers, tackles, regression, sideline (see OUTCOME_DEFINITION) |
| Spec package | `docs/game_analysis/p9_pressure_relief_carry_v1/` (offline only; not implemented) |

## Explicit non-goals of this document

- No treatment implementation
- No randomization sequence
- No confirmatory manifesto freeze
