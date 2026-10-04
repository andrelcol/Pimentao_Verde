# FINAL_REPORT — DNN neck transfer audit (EXPLORATORY_POST_RCT)

## Formal decision (pilot directory)

`NEXT_PASS_DNN_NECK_NO_GO_FOR_ENABLE`

See `docs/game_analysis/next_pass_dnn_neck_randomized_pilot_v1/DECISION_RECORD.md`.

## Audit verdict (unique)

`FRESHNESS_NOT_USED_BY_CHAIN`

Close neck DNN; study offensive route selection independently of the model.

## RCT reproduction

- enrolled T/C = 63/62
- observable = 63/62
- SUCCESS = 22/26
- rates = 0.349/0.419
- RD = -0.070
- IC95 = [-0.300, 0.168]
- permutation p = 0.819
- manip fresh T/C = 0.460/0.226
- sequence OK / missing / contamination = True / 0 / 0

## Transfer funnel (T vs C)

| Stage | T rate | C rate | RD |
|------|-------:|-------:|---:|
| ENROLLED | 1.0 | 1.0 | 0.0 |
| DNN_TARGET_FRESH_T3 | 0.4603174603174603 | 0.22580645161290322 | 0.23451100870455707 |
| DNN_TARGET_PRESENT_IN_PASS_CANDIDATES | 0.38181818181818183 | 0.3877551020408163 | -0.005936920222634479 |
| DNN_TARGET_PASS_GEOMETRICALLY_VALID | 0.38095238095238093 | 0.5263157894736842 | -0.14536340852130325 |
| DNN_TARGET_RANKED_COMPETITIVE | 0.8571428571428571 | 1.0 | -0.1428571428571429 |
| PASS_ACTION_SELECTED | 0.7301587301587301 | 0.8225806451612904 | -0.09242191500256025 |
| PASS_TO_DNN_TARGET | 0.18181818181818182 | 0.30303030303030304 | -0.12121212121212122 |
| PASS_COMPLETED | 0.3492063492063492 | 0.41935483870967744 | -0.07014848950332825 |
| POSSESSION_RETAINED | 0.8461538461538461 | 0.8125 | 0.033653846153846145 |
| NONNEGATIVE_PROGRESS | 0.8125 | 0.8181818181818182 | -0.005681818181818232 |

Dominant transfer bottleneck (T, excluding A): `C_TARGET_REFRESHED_NOT_IN_CHAIN`  
Treatment post-manipulation counts: `{'I_PASS_TO_TARGET_USEFUL': 3, 'F_PASS_SELECTED_TO_OTHER_RECEIVER': 4, 'D_TARGET_IN_CHAIN_GEOMETRY_REJECTED': 8, 'B_TARGET_REFRESHED_BUT_WRONG_RECEIVER': 2, 'C_TARGET_REFRESHED_NOT_IN_CHAIN': 11, 'J_NO_PASS_BEFORE_POSSESSION_END': 1}`  
Overall counts: `{'J_NO_PASS_BEFORE_POSSESSION_END': 12, 'A_MANIPULATION_FAILED': 34, 'I_PASS_TO_TARGET_USEFUL': 7, 'F_PASS_SELECTED_TO_OTHER_RECEIVER': 39, 'D_TARGET_IN_CHAIN_GEOMETRY_REJECTED': 11, 'B_TARGET_REFRESHED_BUT_WRONG_RECEIVER': 5, 'C_TARGET_REFRESHED_NOT_IN_CHAIN': 13, 'G_PASS_TO_TARGET_FAILED': 4}`  
Funnel RD freshness=0.235; present_in_candidates=-0.006

## Attention (treatment, among fresh t+3)

- USEFUL: 4
- WRONG_TARGET: 2
- REDUNDANT: 23
- NO_PASS_AFTER_GAIN: 6
- CURRENT_RECEIVER_VISIBILITY_DISPLACED: NOT_OBSERVABLE (gaze-only)

## Decision distribution

T first decisions: {'dribble': 36, 'pass': 21, 'possession_lost': 4, 'hold': 2}  
C first decisions: {'dribble': 39, 'pass': 20, 'possession_lost': 3}  
Any-pass rates T/C: 0.730/0.823

## Geometry

Trials with enrollment geometry from support snapshot: 21/125  
Ahead (dx>0): 6  
Lanes: {None: 104, 'wing': 9, 'half_space': 8, 'center': 4}  
Future-class: {'NO_FUTURE_PASS': 48, 'DNN_TARGET_EQUALS_FUTURE_RECEIVER': 16, 'FUTURE_RECEIVER_NOT_OBSERVABLE': 39, 'DNN_TARGET_DIFFERS_FUTURE_RECEIVER': 22}  
Note: DNN is a receiver predictor, not a utility estimator.

## P9

n=11 bottleneck={'J_NO_PASS_BEFORE_POSSESSION_END': 1, 'A_MANIPULATION_FAILED': 6, 'F_PASS_SELECTED_TO_OTHER_RECEIVER': 2, 'C_TARGET_REFRESHED_NOT_IN_CHAIN': 1, 'G_PASS_TO_TARGET_FAILED': 1}  
Descriptive pattern: `falta_de_observacao` ({'dados_insuficientes': 1, 'falta_de_observacao': 6, 'Chain_considera_mas_nao_escolhe': 2, 'Chain_nao_considera_target': 1, 'execucao': 1})  
No P9-specific statistical claim.

## Not observable (systemic)

- DNN Top-1/2/3 probabilities
- Exact FOV occupancy of arbitrary objects / receiver displacement vs control FOV
- Full Chain candidate list beyond logged top_n
- Pass completion physics beyond primary contract (internal decision is primary)

## Next development line (recommendation only)

`FinalistsAttackInspiredProbe` — classify opponent defense; ignore/central/half-space routes; recycle/hold/wide vs better lane; study normal/linebreak/wallbreak/deepbreak **without** copying binaries and **without** mixing DNN.

YuShan evidence: same model file SHA as ours; that does **not** identify the model as the cause of finalist performance. Here the model improved freshness but not the primary.

## Ops

- zero new matches
- archive not modified
- flags remain false; UsePredictionDNN=false
- no retune; no commit
