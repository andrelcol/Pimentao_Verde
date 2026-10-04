# FINAL_REPORT — K0 V2.1.2 Randomized Pilot

## Verdict

`K0_V2_1_2_MECHANICAL_SAFETY_FAILED`

## Why

Two `TREATMENT_APPLY` actuations violated the mandatory t+1 bar **P9 kickable**:

| match | apply_cycle | candidate | ball_pos_err | self_err | dist_err | speed_err | p9_kickable_t1 |
|------:|------------:|-----------|-------------:|---------:|---------:|----------:|:--------------:|
| 5 | 4452 | dir-60_r5.0_k0 | 0.2067 | 0.0991 | 0.1995 | 0.0013 | false |
| 8 | 5336 | dir-15_r5.0_k0 | 0.2437 | 0.0166 | 0.2365 | 0.2399 | false |

Numeric physics WM/speed/distance bars were otherwise within limits on all 26 applied t+1 events. Control contamination = 0.

## Declarations

- Causal infrastructure partially exercised (randomization/ledger/ITT/outcomes)
- Mechanical safety bar **failed** → pilot **not** validated
- Efficacy **not confirmed**
- Confirmatory RCT **not started**
- Default enable **not authorized**
- No threshold retune on this dataset
- RD_pilot = -0.037135278514588865 (`EXPLORATORY_NOT_POWERED_FOR_EFFICACY`) — descriptive only; not used for authorization

## Frozen evidence

- Primary: `K0_TOUCH_RETAINED_POSSESSION_WITH_NONNEGATIVE_BALL_PROGRESS_AT_10`
- Primary protocol SHA256: `77e532ef146ffe2d40026c1ef9cee3bd09b6737a2d731e354d732edf9d4da662`
- Actuation protocol SHA256: `25d9f5deb591571e1b7495cac3fd4e699f91f703162a8e599dcc393ff36f5baa`
- Plan SHA256: `e1003e5e1a030753596e8d1a3f03cda5f6fb18964895e7a2e222947b53bfe774`
- Server pin SHA256: `e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9`
- Run id: `k0_v212_randomized_pilot_20261003_202114`
- Historical verdict preserved: `PRIMARY_OUTCOME_CONTRACT_UNRESOLVED`

## Exposure (ITT, descriptive)

- Valid matches: 7 (match_1 INVALID timeout; trials kept consumed)
- Enrolled T/C: 30/30 (incl. match_1)
- Observable T/C on VALID: 26/29
- SUCCESS T/C: 8/10
- CD observable T/C: 9/11
- LE observable T/C: 17/18
- Rates: T=0.3077 C=0.3448
- Wilson95 T: {'low': 0.16501120939792674, 'high': 0.49988611514231246} C: {'low': 0.19940508749190483, 'high': 0.5265522349284402}

## Scores (informative only)

W-D-L (Rinobot) = 0-3-4

| idx | port | Rinobot-HELIOS | life | T | C | primary_T | primary_C |
|----:|-----:|----------------|:----:|--:|--:|-----------|-----------|
| 1 | 48000 | n/a | INVALID | 4 | 1 | 0/0 | 0/0 |
| 2 | 48020 | 0-2 | VALID | 2 | 4 | 1/2 | 3/4 |
| 3 | 48040 | 0-0 | VALID | 5 | 4 | 1/5 | 1/4 |
| 4 | 48060 | 0-2 | VALID | 6 | 7 | 3/6 | 1/7 |
| 5 | 48080 | 0-0 | VALID | 3 | 4 | 1/3 | 1/4 |
| 6 | 48100 | 0-0 | VALID | 4 | 3 | 1/4 | 1/3 |
| 7 | 48120 | 0-4 | VALID | 2 | 4 | 1/2 | 2/4 |
| 8 | 48140 | 0-1 | VALID | 4 | 3 | 0/4 | 1/3 |

## Ops

- Exact command: `PV_PILOT_START_MATCH=<n> PV_PILOT_MATCH_TIMEOUT=1800 PV_PILOT_SKIP_BUILD=1 PV_PILOT_SKIP_FIXTURES=1 python3 script/k0_v212_randomized_pilot_run.py`
- Match runner: `bash script/run_real_match_isolated.sh 1800 <port> <slot> <i>` with pilot env (`PV_USE_P9_PRESSURE_RELIEF_TOUCH_K0_V212_RANDOMIZED_PILOT=true`, unconditional V212=false)
- Monitor: `rcssmonitor -c --server-host=localhost --server-port=<port>`
- Archive: `/home/andrelcol/Desktop/pv_debug_archives/k0_v212_randomized_pilot_20261003_202114`
- Ports: 48000,48020,48040,48060,48080,48100,48120,48140
- Disk GiB resume-session initial/min/final: 11.36 / 9.49 / 9.49 (pre-run free observed ~12.3–13.4 GiB)
- FIXTURES_OK: true
- Flags restored false: true
- Processes cleaned: true
- No commit created
