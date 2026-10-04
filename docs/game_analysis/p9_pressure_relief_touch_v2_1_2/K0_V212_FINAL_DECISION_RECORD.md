# K0 V2.1.2 — Final Decision Record

```text
DECISION: K0_V2_1_2_NO_GO
```

## Binding outcome

The non-confirmatory randomized pilot of `K0_V2_1_2` terminated with:

```text
K0_V2_1_2_MECHANICAL_SAFETY_FAILED
```

Canonical pilot artifacts remain under:

```text
docs/game_analysis/p9_pressure_relief_touch_v2_1_2_pilot/
~/Desktop/pv_debug_archives/k0_v212_randomized_pilot_20261003_202114/
```

Historical primary contract verdict remains:

```text
PRIMARY_OUTCOME_CONTRACT_UNRESOLVED
```

## Reasons

1. Randomized pilot ended in `K0_V2_1_2_MECHANICAL_SAFETY_FAILED`.
2. Two applied treatments lost P9 kickable at t+1.
3. Corresponding self–ball distance errors were approximately **0.1995 m** and **0.2365 m**.
4. Numeric physics tolerances (WM/RCG/speed) passed on those events, but the **control reserve** did not: P9 was not kickable at t+1.
5. Therefore “physics within tolerance” does **not** imply robust kickable control.
6. Treatment primary rate: 8/26 = **0.308**.
7. Control primary rate: 10/29 = **0.345**.
8. Pilot RD = **−0.037**, labeled `EXPLORATORY_NOT_POWERED_FOR_EFFICACY`.
9. No evidence of behavioral gain for treatment vs control.
10. Confirmatory RCT is **not authorized**.
11. Default enable is **not authorized**.

## Explicit non-actions

- Do **not** implement V2.1.3.
- Do **not** retune first speed, target, margin, or physical tolerances on this dataset.
- Keep all K0-related flags `false` in versioned settings and runtime defaults.

## Future resumption rule

Any future attempt must be a **new experimental line** with a new protocol and dataset that explicitly maximizes:

```text
predicted_control_reserve >= worst_case_physics_error
```

before any randomized efficacy claim.

## Separation

This NO_GO closes the K0 V2.1.2 line. It must not be mixed with the separate `next_pass_prediction_dnn_v1` audit/shadow task.
