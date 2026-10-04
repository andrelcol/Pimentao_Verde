# DECISION_RECORD — next_pass DNN neck randomized pilot

## Decision

`NEXT_PASS_DNN_NECK_NO_GO_FOR_ENABLE`

Date (UTC context): 2026-10-04  
Archive: `~/Desktop/pv_debug_archives/next_pass_dnn_neck_randomized_pilot_20261004_091339`

## Frozen identifiers

| Item | Value |
|------|--------|
| Pilot protocol SHA256 | `bd0c060e00a4caa5ddd22f647de5f9d0fba284049a6b898497584972a4c308cc` |
| Randomization plan SHA256 | `aea2b1ff6e1d35b54d3d93964ac940709078934a90a7fff0041d14da92d1cf64` |
| Model SHA256 | `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2` |
| Prior actuation protocol | `58007086b488c25acbf2ca0c711a9839c5b9f1e760376edb562d42dfeb428e1d` |
| Prior actuation verdict | `DNN_NECK_ACTUATION_SANITY_VALIDATED` |
| Pilot verdict | `DNN_NECK_RANDOMIZED_PILOT_NULL_OR_NEGATIVE` |

## What the RCT showed

1. **Manipulation check favored treatment**  
   `DNN_TARGET_FRESH_WITHIN_3`: T ≈ 0.460 vs C ≈ 0.226.

2. **Primary ITT did not favor treatment**  
   `FRESH_TARGETED_PASS_WITHIN_15`: SUCCESS 22/63 (0.349) vs 26/62 (0.419).

3. **Effect estimate**  
   - RD (T−C) = **−0.070**  
   - IC95 ≈ **[−0.30, +0.17]**  
   - permutation p ≈ **0.82**

4. **The pilot does not prove harm.** The CI includes zero and large positive values; safety gates (contamination, body/view/intention, sequence) passed.

5. **The pilot also does not demonstrate benefit.** Point estimate of the primary is negative and below the pre-specified PROMISING bar (RD ≥ +0.10 with CI lower > −0.05).

## Binding consequences

- **No basis for enable-by-default** of `UseNextPassDNNNeckRandomizedPilot`, `UseNextPassDNNNeckActuationSanity`, or `UsePredictionDNN`.
- **Do not retune** eligibility, washout, FOV, stale, or scoring thresholds on this dataset.
- **Do not change the primary** outcome definition post hoc.
- **Do not reclassify** no-pass / FAILURE cases to inflate rates.
- **Do not promote** per-protocol / applied-only / selected-only analyses to primary status.
- **Do not integrate** DNN class probabilities into ActionChain utility on the strength of this pilot.
- **Do not run a “V2” confirmatory analysis** that reuses this same randomized dataset for a new primary claim.

## Flags

All related flags remain **false**, including:

- `UsePredictionDNN=false`
- `UseNextPassDNNNeckRandomizedPilot=false`
- `LogNextPassDNNNeckRandomizedPilot=false`
- `UseNextPassDNNNeckActuationSanity=false`
- `LogNextPassDNNNeckActuation=false`
- all K0 flags false

## Integrity note

Prior protocols, plan, ledger, and match archives must remain **byte-identical**. Any follow-up transfer audit is labeled `EXPLORATORY_POST_RCT` and cannot overturn this enable decision.
