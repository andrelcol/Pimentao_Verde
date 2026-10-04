# FINAL_REPORT — next_pass DNN neck FOV probe

## Verdict

`DNN_NECK_COUNTERFACTUAL_MECHANISM_SUPPORTED`

## Protocol

SHA256: `68951eaf17b568ac2fbaafa784f9efcba14fda585aeaadfc87f5453cd3511697`

## Fixtures / invariance

- Fixtures: `FIXTURES_OK`
- Command invariance: `PASS`

## Matches

Smoke + acquisition summarized in `RUN_SUMMARY.json`.
Valid acquisition matches: 3/3

| Match | Port | Score (R-H) | Lifecycle | Probe events |
|------:|-----:|------------:|:-----------:|-------------:|
| acq_match_1 | 49100 | 0-3 | VALID | 472 |
| acq_match_2 | 49120 | 0-0 | VALID | 431 |
| acq_match_3 | 49140 | 0-2 | VALID | 432 |

W-D-L (informative only; DNN not applied): 0-1-2

## Event vs episode

- Events: 1335
- Episodes: 1045
- Completed-pass episodes: 530
- Comparable: 221

## Neck types

{
  "TURN_TO_POINT": 800,
  "TURN_TO_PLAYER": 122,
  "BALL_OR_SCAN": 51,
  "TURN_TO_BALL": 66,
  "KEEP_CURRENT": 3,
  "NO_COMMAND": 3
}

## Coverage

- DNN-only: 36
- Current-only: 13
- Both: 122
- Neither: 50
- NET_INCREMENTAL_RECEIVER_COVERAGE: 0.1041
- IC95 (possession bootstrap): [0.0452, 0.1629]
- Per-match net: {"valid_acq_match_2": 0.08108108108108109, "valid_acq_match_3": 0.16417910447761194, "valid_acq_match_1": 0.075}

## P9

{
  "document": "P9_ANALYSIS",
  "n_completed": 40,
  "n_comparable": 19,
  "coverage": {
    "BOTH_COVER_RECEIVER": 13,
    "NEITHER_COVERS_RECEIVER": 4,
    "DNN_BALL_VISIBILITY_CONFLICT": 17,
    "DNN_GEOMETRY_INFEASIBLE": 4,
    "CURRENT_ONLY_COVERS_RECEIVER": 2
  },
  "top1": 0.55,
  "observable": true
}

## Safety conflicts

272

## Gates

- PASS: fixtures_and_command_invariance_pass
- PASS: 3_lifecycle_valid_matches
- PASS: >=100_unique_labeled_pass_episodes
- PASS: >=80_comparable_episodes
- PASS: >=30_DNN_ONLY_COVERS_RECEIVER
- PASS: NET_INCREMENTAL_RECEIVER_COVERAGE > 0
- PASS: IC95_lower_of_net > 0
- PASS: net_positive_in_>=2_of_3_matches
- PASS: zero_actionable_with_ball_or_critical_conflict
- PASS: not_single_player_concentration
- PASS: P9_mechanism_observable

## Flags

All probe/K0/UsePredictionDNN flags restored to false after run (runner uses env only).

## No commit

## Files touched by this task (vs pre-existing dirty tree)

**New / primary**
- `docs/game_analysis/next_pass_prediction_dnn_neck_probe_v1/**`
- `src/neck/next_pass_dnn_neck_mechanism_probe.{h,cpp}`
- `src/debug/next_pass_dnn_neck_probe_fixtures_main.cpp`
- `script/run_next_pass_dnn_neck_probe.py`
- `script/analyze_next_pass_dnn_neck_probe.py`
- `lib/rcsc/player/player_agent.{h,cpp}` (null-default `setNeckActionObserver`)
- `src/setting.{h,cpp}` + all `src/data/settings/*.json` (`LogNextPassDNNNeckMechanism=false`)
- `src/sample_player.cpp` (register + `handleActionEnd` hook)
- `src/CMakeLists.txt` (probe source + fixtures target)

**Archive**
- `~/Desktop/pv_debug_archives/next_pass_dnn_neck_probe_20261004_021513`

Prior archive `next_pass_dnn_smoke_20261004_012254` not modified.
