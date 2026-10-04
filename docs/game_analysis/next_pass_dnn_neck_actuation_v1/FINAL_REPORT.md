# FINAL_REPORT — next_pass DNN neck actuation sanity

## Verdict

`DNN_NECK_ACTUATION_SANITY_VALIDATED`

Mechanical/safety only. No tactical efficacy claim.

## Protocol / model

- Protocol SHA256: `58007086b488c25acbf2ca0c711a9839c5b9f1e760376edb562d42dfeb428e1d` (byte-identical)
- Prior mechanism protocol SHA: `68951eaf17b568ac2fbaafa784f9efcba14fda585aeaadfc87f5453cd3511697`
- Model: `pass_prediction_yushan_w_fw.txt`
- Model SHA256: `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2`
- Archive: `/home/andrelcol/Desktop/pv_debug_archives/next_pass_dnn_neck_actuation_20261004_054121`

## Flags (final, all false)

- `UsePredictionDNN=false`
- `UseNextPassDNNNeckActuationSanity=false`
- `LogNextPassDNNNeckActuation=false`
- prior shadow/probe/K0 flags false
- `K0_V2_1_2_NO_GO` preserved

## Neck path audit

- Integration: `NeckDecisionWithBall::advancedWithBall` only
- Offer via normal `addTarget(dnn_pos, 20)` into `ObserveTargetEval` list
- Selection via existing `neckEvaluator` / `execute`
- Control counterfactual: pure `evaluatePure` before DNN insert (no double `setNeckAction`)
- No forced `Neck_TurnToPlayer`
- No `SoccerIntention`
- Body command fingerprint unchanged on applied cycles
- View width not mutated by feature

## Fixtures / invariance

- `FIXTURES_OK`
- COMMAND_INVARIANCE_WITH_FLAGS_FALSE=PASS
- NO_BODY_COMMAND_MUTATION=PASS
- NO_VIEW_WIDTH_MUTATION=PASS
- NO_SOCCER_INTENTION=PASS

## Smoke A/B/C

- A flags false: 0 events / 0 applied (reused validated)
- B log-only: shadow events, 0 offered / 0 applied (reused validated)
- C actuation max_applied=5: applied≤5 via team-global counter (reused validated)
- `SMOKE_OK`

## Matches (HELIOS, ports 49200/49220/49240)

| Match | Port | Score (Rino-HEL) | Lifecycle | Offered | Selected | Applied |
|------:|-----:|-----------------:|:--------:|--------:|---------:|--------:|
| acq_match_1 | 49200 | 0-0 | VALID | 27 | 23 | 23 |
| acq_match_2 | 49220 | 0-1 | VALID | 21 | 17 | 17 |
| acq_match_3 | 49240 | 0-0 | VALID | 14 | 11 | 11 |

W-D-L informative only: 0-2-1

## Endpoints

- eligible: 62
- offered: 62
- selected: 51
- applied: 51
- offered_not_selected: 11
- no_op_same_target: 0
- repeated: 0
- blocked_by_reason: `{"target_fresh": 687, "already_in_control_fov": 1132, "not_with_ball_path": 2518, "possession_latched": 268, "neck_geometry_infeasible": 371, "ball_visibility_conflict": 49, "not_play_on": 35, "target_ghost": 19, "critical_object_conflict": 6}`

## APPLIED mechanical checks

- planned vs sent (same `setNeckAction`→`doTurnNeck` path): 100%
- target in treated FOV (selected⇒in FOV): 100% of applied
- seen or age↓ by t+3: 0.922 (47/51)
- ball_valid on post updates: True (bad=0)
- body_unchanged false count: 0
- SoccerIntention true count: 0
- view width mutation: 0
- repeats/possession: 0
- next cycle normal tree: one-shot NeckAction, no intention

## P9

- applied: 4
- offered (unum==9 carrier): 5
- gate miss: False

## Disk

- cleanup audit free_after_gib: None
- formula: max(8, p90×remaining×2×1.5)
- removed only inactive /tmp with canonical archives

## Processes / commit

- servers/players/monitors: none left running
- treatment inactive; flags false; no RCT executed
- commit: none
