# Joint useful-region generator v1 — offline design

**Verdict:** `JOINT_USEFUL_REGION_TOO_RARE`  
**Chosen variant for implementation:** none  
**Status:** design freeze + offline feasibility only. Not an RCT manifesto. F15/V222 remain disabled in production.

## Context

Prior track (`advanced_support_target_utility_v1`) closed with `EXISTING_F15_CANDIDATES_INSUFFICIENT`. Filtering or orbiting F15 cannot create joint utility. This track specifies generators that search the joint region directly:

`REACHABLE ∩ PASS_CORRIDOR ∩ RACE ∩ ONSIDE ∩ PROGRESSION ∩ TEAM_SHAPE`

Utility PRE_EXPERIMENT remains `DRAFT_NOT_READY_FOR_RCT` (original file preserved).

## Forbidden (frozen)

- F15 offsets / orbiting an invalid primary
- Filter-only of F15 candidates as the generator
- Relaxing lane / race / progression to manufacture exposure
- RCG as runtime input
- Future cycles or historical outcomes as inputs

## Regions (attack-normalized meters)

Frozen formulas live in `OFFLINE_DESIGN_MANIFEST.json` (written before variant comparison). Units: meters, seconds, degrees. Horizon 15 cycles @ 0.1 s = 1.5 s. Runner speed proxy 7.0 m/s.

| Region | Core rule |
|--------|-----------|
| REACHABLE | Anisotropic wedge (body/vel), ETA+turn ≤ 1.5 s, R≤8.5 m |
| PASS_CORRIDOR | Segment clearance ≥ 2.0 m; pass dist ∈ [3,28] m |
| RACE | Defender ETA − runner ETA ≥ 0.20 s |
| ONSIDE | offside_line − x ≥ 1.0 m |
| PROGRESSION | gain_x ≥ −1.0 or lateral ≥ 1.0 with gain_x ≥ −3.0 |
| TEAM_SHAPE | teammate separation ≥ 2.5 m; in-field |

Hard invariants first: field, onside, pass distance, team separation. Then joint: lane, runner ETA, race, progression. Score only among full-pass (never rescues hard failure).

## Variants (≤3, frozen pre-replay)

| ID | Method | raw_cap |
|----|--------|---------|
| J0 | REACHABLE_LATTICE — polar lattice in reachable wedge | 48 |
| J1 | PASS_LANE_SEEDED — free rays from P9 ∩ reachable | 48 |
| J2 | JOINT_BOUNDARY_SEARCH — offside margin / opp midpoints / reach arc / race isosurface | 48 |

Budget: ≤48 evaluated, ~1.5 m nominal resolution, 0 refinements, deterministic order, ≤800 µs/cycle; on exhaust → best full-pass seen else EMPTY.

## Offline replay (development set only)

68 historically eligible states. Opponents from RCG labeled `rcg_proxy_offline_only`. F15 under identical joint gates: **0/68 selected**.

| Metric | F15 | J0 | J1 | J2 |
|--------|-----|----|----|-----|
| states evaluated | 68 | 68 | 68 | 68 |
| non-empty useful region | 0 | 25 | 2 | 12 |
| selected | 0 | 25 | 2 | 12 |
| selection rate | 0.00 | 0.368 | 0.029 | 0.176 |
| full-pass fraction (mean among raw) | — | 0.038 | 0.003 | 0.007 |
| candidates raw (mean) | — | 34.9 | 4.7 | 26.4 |
| runtime p50 / p90 / p99 (µs) | — | 325/486/848 | 17/109/154 | 165/255/439 |
| dry match fraction | — | 0.54 | 0.96 | 0.74 |
| enrollments/match | — | 0.54 | 0.04 | 0.26 |
| max runner share | — | 0.96 | 1.00 | 0.92 |
| max match share | — | 0.08 | 0.50 | 0.08 |
| useful among selected | — | 0.64 | 1.00 | 0.75 |
| forward / lateral / backward | — | 7/10/9 | 2/0/0 | 5/5/3 |
| mean lane clearance (m) | — | 4.38 | 3.32 | 4.32 |
| mean race margin (s) | — | 0.39 | 0.25 | 0.31 |
| mean runner ETA (s) | — | 0.40 | 0.42 | 0.47 |
| mean offside margin (m) | — | 6.03 | 3.42 | 5.42 |
| offside violations | 0 | 0 | 0 | 0 |
| hard-gate violations | 0 | 0 | 0 | 0 |

## Pre-registered bars vs outcome

| Bar | Threshold | J0 | J1 | J2 |
|-----|-----------|----|----|-----|
| selection rate | ≥ 0.35 | pass | fail | fail |
| useful among selected | ≥ 0.50 | pass | pass | pass |
| dry matches | ≤ 0.50 | fail | fail | fail |
| runner dominant | ≤ 0.75 | fail | fail | fail |
| match dominant | ≤ 0.20 | pass | fail | pass |
| zero offside / hard-gate | 0 | pass | pass | pass |
| runtime p90 ≤ 800 µs | yes | pass | pass | pass |
| robustness flip | ≤ 0.30 | pass | pass | pass |

No variant passes all bars. Criteria were not relaxed after results.

## Robustness (pre-registered jitter)

All variants `robust_ok`. Selected→empty flip rates: J0 0.0, J1 0.0, J2 0.029. Candidate move rates near zero. Interior preference did not rescue exposure.

## Exploratory historical audit (post-choice; non-selective)

Label: `EXPLORATORY_not_for_selection`. Reported on J0 geometry only after exposure failure. Accepted primary rate 0.56; class A among accepted is frequent; rejected historical successes listed in `exploratory_historical_audit.json`. Not used to retune parameters.

## Data limitation

Historical dumps omit full perceived opponents. Lane/ETA offline = RCG proxy. `decision_parity=1.0` on proxy is insufficient for runtime validation. Any future RCT requires full WorldModel dump + 100% runtime/offline parity + exposure smoke.

## Decision

Do **not** implement J0/J1/J2 in C++. Joint useful region is too rare under frozen constraints on this development set (proxy opponents). Next work is richer geometry **or** better perception dumps — not gate relaxation.
