# FINAL_REPORT — next_pass DNN neck randomized pilot

## Verdict

`DNN_NECK_RANDOMIZED_PILOT_NULL_OR_NEGATIVE`

Primary ITT RD ≤ 0. Manipulation check favors treatment (freshness), but behavioral primary does not transfer. **No default enable.** No confirmatory manifesto. No commit.

## Frozen hashes

| Artifact | SHA256 |
|----------|--------|
| PILOT_PROTOCOL.json | `bd0c060e00a4caa5ddd22f647de5f9d0fba284049a6b898497584972a4c308cc` |
| RANDOMIZATION_PLAN.json | `aea2b1ff6e1d35b54d3d93964ac940709078934a90a7fff0041d14da92d1cf64` |
| PRIMARY_OUTCOME_CONTRACT.json | `9d526d8a25c89e0ce1e88b7c6eac83d4c0c34c25b374a5ad4c1dd0d60eb9beb2` |
| Model | `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2` |
| Actuation protocol (prior) | `58007086b488c25acbf2ca0c711a9839c5b9f1e760376edb562d42dfeb428e1d` |

All frozen files verified byte-identical after first enrollment.

## Command / archive

- Runner: `python3 -u script/run_next_pass_dnn_neck_randomized_pilot.py`
- Resume: `python3 -u script/resume_next_pass_dnn_neck_randomized_pilot.py` (after disk cleanup)
- run_id/archive: `next_pass_dnn_neck_randomized_pilot_20261004_091339`
- wall_s: `5125.9` (~1.42 h)
- attempted matches: 7 valid (+ smoke); stopping rule met

## Matches (VALID)

| Match | Port | Score | Cum T | Cum C |
|------:|-----:|------:|------:|------:|
| acq_match_1 | 49300 | 0-1 | 8 | 9 |
| acq_match_2 | 49320 | 0-2 | 16 | 17 |
| acq_match_3 | 49340 | 0-1 | 29 | 30 |
| acq_match_4 | 49360 | 0-0 | 41 | 40 |
| acq_match_5 | 49380 | 0-0 | 51 | 51 |
| acq_match_6 | 49400 | 0-0 | 58 | 57 |
| acq_match_7 | 49420 | 0-2 | 63 | 62 |

W-D-L informative: 0-3-4 | GF-GA: 0-6

## Primary ITT (`FRESH_TARGETED_PASS_WITHIN_15`)

- enrolled T/C: 63/62
- observable T/C: 63/62
- SUCCESS T/C: 22/26
- rates: 0.3492 / 0.4194
- RD (T−C): -0.0701
- IC95: [-0.3001, 0.1677]
- permutation p: 0.8186
- missing T/C: 0/0
- NOT_OBSERVABLE T/C: 0/0

## Manipulation / mechanism

- DNN_TARGET_FRESH_WITHIN_3 rate T/C: 0.460 / 0.226
- offered/selected/applied T: 63/51/51
- control offers: 0 (must be 0)

## Safety / integrity

- contamination C: 0
- body mutation: 0
- sequence==plan: True
- protocol/plan preserved: True/True
- ledger next_index: 125

## P9 (descriptive)

- enrolled as carrier: 11
- applied: 6
- primary SUCCESS: 0
- insufficient for P9-specific claim

## Disk

- cleanup free_after_gib: 8.672
- resume required after INSUFFICIENT_DISK mid-batch; ledger preserved

## Flags final

All pilot/actuation/shadow/K0/`UsePredictionDNN` = false.

## Processes / commit

- zero servers/players/monitors
- ledger frozen
- no default enable
- no confirmatory manifesto
- no commit
