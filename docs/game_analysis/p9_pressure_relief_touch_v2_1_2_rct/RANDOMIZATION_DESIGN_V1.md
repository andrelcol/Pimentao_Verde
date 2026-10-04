# RANDOMIZATION_DESIGN_V1

**Status:** design only; not executable in this task.  
**Primary:** `K0_TOUCH_RETAINED_POSSESSION_WITH_NONNEGATIVE_BALL_PROGRESS_AT_10` (protocol SHA256 `77e532ef146ffe2d40026c1ef9cee3bd09b6737a2d731e354d732edf9d4da662`).

## Unit
First `K0_V2_1_2 SAFE` of a new P9 possession.

## Arms
- `TREATMENT_APPLY`: execute K0 V2.1.2
- `CONTROL_SHADOW`: log same decision, do not execute K0, continue normal tree

## Assignment
- 1:1 ITT from enrollment
- `Body_KickOneStep.execute()` failure remains on treatment
- One assignment per possession; no rerandomization
- Washout ≥15 cycles after enrollment
- No overlapping primary windows
- Strata before randomization: `CONTROLLED_DRIBBLE`, `LATERAL_ESCAPE`
- Permuted blocks of size 4 within stratum
- Pregenerated sequence ≥256 per stratum; new seed recorded before acquisition
- Append-only ledger + `flock`; persistent index across matches/resumes
- New run id / plan / ledger / archive; never reuse V222 ledger

## Analysis (future)
- ITT risk difference RD = P(primary|TREATMENT) − P(primary|CONTROL)
- IC95%; block/stratum-respecting permutation test
- Cluster-robust sensitivity by match
- Missing separate; no optimistic imputation
