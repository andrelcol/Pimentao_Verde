# FINAL_REPORT — next_pass_prediction_dnn_v1

## Verdict

`NEXT_PASS_DNN_SHADOW_VALIDATED`

## Declarations

- `UsePredictionDNN` remains **false** on Rinobot/pimentao_verde
- Shadow does **not** alter neck/body/view/Chain
- No A/B started; no offensive improvement claimed
- K0 line remains `K0_V2_1_2_NO_GO` (separate)
- Labels are prospective receiver proxies from RCL kicks (not Chain candidates); exploratory only

## Exposure

- Valid matches: 3
- DNN evals: 1014
- Labeled pass proxies: 446
- Distinct receivers: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
- Top-1: 0.3901345291479821
- Top-3: 0.6928251121076233
- Wilson95 top1: [0.345986474871548, 0.43615906257985704]
- Label status: {'no_pass_in_window': 245, 'pass_completed_proxy': 446, 'pass_without_receiver_control_t10': 323}

## Scores (informative)

W-D-L = 0-1-2

| idx | port | score | life | dnn_eval | labeled | top1 |
|----:|-----:|-------|:----:|---------:|--------:|------|
| 1 | 49000 | 0-1 | VALID | 334 | 141 | 0.3900709219858156 |
| 2 | 49020 | 0-0 | VALID | 380 | 165 | 0.34545454545454546 |
| 3 | 49040 | 0-1 | VALID | 300 | 140 | 0.44285714285714284 |

## Ops

- Command: `PV_LOG_NEXT_PASS_PREDICTION_DNN_SHADOW=true python3 script/next_pass_dnn_prospective_smoke.py`
- Match: `bash script/run_real_match_isolated.sh 1800 <port> <slot> <i>`
- Monitor: `rcssmonitor -c --server-host=localhost --server-port=<port>`
- Ports: 49000,49020,49040
- Archive: `/home/andrelcol/Desktop/pv_debug_archives/next_pass_dnn_smoke_20261004_012254`
- Duration_s: ~2081
- Disk GiB initial/min/final: 9.46 / 8.62 / 8.50
- FIXTURES_OK: true · p99≈12µs
- Model SHA256: `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2`
- Flags restored false: true
- No commit
