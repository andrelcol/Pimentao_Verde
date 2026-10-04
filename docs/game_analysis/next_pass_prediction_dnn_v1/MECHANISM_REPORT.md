# MECHANISM_REPORT — next_pass DNN neck value

## Verdict

`DNN_PREDICTIVE_BUT_NOT_ACTIONABLE`

## Event-level vs episode-level

| | Event | Episode (canonical) |
|--|------:|--------------------:|
| Rows | 1014 | 850 |
| Completed-pass labels | 442 | 392 |
| DNN Top-1 | 0.3891 | 0.3903 |
| DNN Top-3 | 0.6946 | 0.6862 |
| Chain Top-1 | 0.27601809954751133 | 0.28316326530612246 |
| Majority Top-1 | 0.16289592760180996 | 0.16071428571428573 |

Canonical unit: `match|rcg_possession|carrier|first_eligible_cycle`.

## Strongest baseline

**GEOM_NEAREST** @ episode Top-1 = **0.2908**

DNN episode Top-1 = **0.3903** → lift = **9.95 pp**

Current neck baseline: `NOT_OBSERVABLE` in archive.

## Actionable divergences (gate-eligible)

- Count B+C with logged `current_neck_target`: **0**
- By match: {}
- Exploratory chain-proxy divergences (NOT gate): **109** by match {'match_1': 34, 'match_2': 44, 'match_3': 31}
- Chain divergences (predictive): 290 (DNN correct 92 / Chain correct 50)

Gate actionability requires live neck target. Archive logs `current_neck_target:null` → zero gate-eligible B/C.

## P9

- P9 completed episodes: 32
- DNN Top-1 P9: 0.5625
- Chain Top-1 P9: 0.25
- P9 mechanism: {'G_NOT_OBSERVABLE': 91, 'A_ALREADY_FRESH_NO_INCREMENT': 5, 'D_NECK_GEOMETRY_INFEASIBLE': 2, 'F_NO_PASS_WITHIN_HORIZON': 22}

## Mechanism classes (episode)

- `A_ALREADY_FRESH_NO_INCREMENT`: 40
- `D_NECK_GEOMETRY_INFEASIBLE`: 38
- `E_BALL_OR_CRITICAL_OBJECT_CONFLICT`: 6
- `F_NO_PASS_WITHIN_HORIZON`: 184
- `G_NOT_OBSERVABLE`: 582

Exploratory chain proxy:
- `PROXY_B_VS_CHAIN`: 31
- `PROXY_C_VS_CHAIN`: 78

## Gate checklist

- PASS: temporal_integrity_ok
- PASS: mapping_parity
- PASS: n_unique_labeled_episodes>=100
- FAIL: n_actionable_divergences>=30
- FAIL: actionable_in_>=3_matches
- PASS: top1_lift_pp>=5
- PASS: top3_not_below_strongest_baseline
- PASS: dnn_wins_on_chain_divergences
- PASS: zero_accepted_critical_conflicts
- PASS: not_single_class_player_match

## New matches

**Not run.** Archive answers prediction + leakage. Neck-mechanism gate blocked by absent fields
(`current_neck_target`, `dnn_would_change_neck`, true-receiver posCount, view width).
Upgrading to `DNN_NECK_MECHANISM_SUPPORTED` would require a counterfactual neck probe
(`LogNextPassPredictionDNNNeckMechanism`) and new matches — not executed in this task.
`FUTURE_NECK_ONLY_PILOT_DRAFT.md` **not** written (gate failed).

## Disk

- Free at analysis time: see host `df` (~8.6 GiB)
- Archive used: `next_pass_dnn_smoke_20261004_012254` (~348 MiB, read-only)

## Flags / processes

- `UsePredictionDNN=false`, `LogNextPassPredictionDNNShadow=false`, all K0 false
- No servers started
- No commit
- Model SHA unchanged: `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2`
