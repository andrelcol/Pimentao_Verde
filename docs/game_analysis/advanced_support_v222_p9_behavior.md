# Advanced Support V2.2.2 → Player 9 Behavior (Retrospective)

**Behavioral evidence label: BEHAVIORAL_DATA_INSUFFICIENT**

**Dominant bottleneck: DATA_INSUFFICIENT** — selection_parity=0.826<0.95 (generation_parity=1.000); matching skipped per manifest

No new matches. No C++/JSON/flag changes. Historical reports unchanged.
Causal claim level: **descriptive / matched observational**; not same-seed causal.

## Manifest

- `docs/game_analysis/advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json` (written before outcomes)
- F15 generation parity: **1.0**
- F15 selection parity (RCG world): **0.8260869565217391** (pass=False)

## Sample

- Treated P9 episodes (analysis set): **23**
- Shadow selectable controls: **0**
- Matched pairs (no replacement): **not_observable**
- Unmatched treated: **not_observable**
- Matching skipped: **True**

## Funnel (treated)

```
{
  "F15_SELECTED": 23,
  "TARGET_GEOMETRICALLY_USEFUL": 3,
  "RUNNER_APPROACHED": 18,
  "RUNNER_REACHED": 13,
  "REAL_PASS_OPTION_CREATED": 7,
  "OPTION_PERSISTED_2C": 7,
  "P9_PASSED_TO_RUNNER": 2,
  "POSSESSION_PROGRESSED": 10,
  "OPTION_USED_AND_PROGRESSED": 1
}
```

## Episode classes

```
{
  "A_TARGET_NOT_USEFUL": 15,
  "G_POSSESSION_ENDED_BEFORE_EFFECT": 5,
  "H_NOT_OBSERVABLE": 1,
  "D_OPTION_AVAILABLE_NOT_USED": 1,
  "F_OPTION_USED_AND_PROGRESSED": 1
}
```

## Primary outcomes (treated rate)

```
{
  "REAL_FORWARD_OPTION_CREATED": 0.043478260869565216,
  "ANY_REAL_PASS_OPTION_CREATED": 0.30434782608695654,
  "RUNNER_REACHED_USEFUL_REGION": 0.08695652173913043,
  "mean_OPTION_LIFETIME": 1.826086956521739,
  "passed_to_runner_rate": 0.08695652173913043
}
```

## Matching balance (SMD after)

```
null
```

## DiD (descriptive useful-lane cycles PRE→POST)

- treated mean Δ: not_observable
- control mean Δ: not_observable
- DiD: not_observable

## Interpretation limits

- Shadow controls are geometric counterfactuals; gameplay unchanged.
- `geometric_pass_lane` ≠ runtime SimplePassChecker.
- Selection parity may fail when RCG ≠ runtime WorldModel; generation parity tests F15 geometry.
- P9 action from ball kinematics is approximate.
- Does **not** enable V2.2.2 in production.

## Recommendation (analysis only)

Instrumentação prospectiva adicional (WorldModel dump for shadow parity).

## Descriptive treated-only note (matching skipped)

Selection parity against RCG world was **82.6%** (<95% gate), so shadow matching/DiD were **not** run.

Generation parity (F15 polar reconstruction) was **100%** — the frozen generator reproduces runtime targets when using logged runner/radial/angle.

Treated-only funnel (n=23):

```json
{
  "F15_SELECTED": 23,
  "TARGET_GEOMETRICALLY_USEFUL": 3,
  "RUNNER_APPROACHED": 18,
  "RUNNER_REACHED": 13,
  "REAL_PASS_OPTION_CREATED": 7,
  "OPTION_PERSISTED_2C": 7,
  "P9_PASSED_TO_RUNNER": 2,
  "POSSESSION_PROGRESSED": 10,
  "OPTION_USED_AND_PROGRESSED": 1
}
```

Class counts (descriptive, not matched):

```json
{
  "A_TARGET_NOT_USEFUL": 15,
  "G_POSSESSION_ENDED_BEFORE_EFFECT": 5,
  "H_NOT_OBSERVABLE": 1,
  "D_OPTION_AVAILABLE_NOT_USED": 1,
  "F_OPTION_USED_AND_PROGRESSED": 1
}
```

If matching had been allowed, the modal descriptive class would point toward **TARGET_GEOMETRY** (A_TARGET_NOT_USEFUL=15/23 under `geometric_pass_lane`). That is **not** elevated to a matched behavioral claim under the preregistered parity gate.

Figures written under `docs/game_analysis/advanced_support_v222_p9_behavior/figures/` for available classes.

