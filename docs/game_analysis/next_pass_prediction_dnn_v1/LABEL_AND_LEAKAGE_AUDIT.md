# LABEL_AND_LEAKAGE_AUDIT

## Integrity verdict

`OK` — no future leakage into features detected by construction and code path audit.

## Etapa 0 checklist

1. **Feature collection cycle**: t0 = `WorldModel` at `NextPassDNNShadow::maybeLogAfterDecision` (after body/neck/view queued in `SamplePlayer::actionImpl`).
2. **Inference cycle**: same t0 (synchronous private `DeepNueralNetwork` forward).
3. **Label pass cycle**: first OUR `(kick` in RCL with cycle ∈ (t0, t0+10].
4. **Max horizon to locate next pass**: 10 cycles (receiver confirm within +10 after kick).
5. **Interruptions**: leave `play_on` before pass → `censored_*`; opp kick before teammate receive → `pass_intercepted_proxy`; no OUR kick in window → `no_pass_in_window`.
6. **1014 evals / labels**: 1014 = raw shadow rows; completed-pass event labels = 442 (smoke reported ~446; reconstruction here = 442 with horizon=10).
7. **Evals without label**: retained as no-pass (199) / censored (60) / other; excluded from pass Top-1 denominators.
8. **Class 0 = no-pass**: present in 12-way softmax; production neck mapping excludes index 0; evaluated via argmax on `no_pass_in_window` rows.
9. **Repeated future-pass labels**: max event evals sharing same (pass_kick, passer, receiver) = **3** → episode first-eval required.
10. **No post-inference features**: `OffensiveDataExtractor::get_data` reads only current `DEState`/`WM`; RCL labels are after t0 and never inputs; `features_hex` is t0 dump only.

## Timeline

| Step | Cycle |
|------|-------|
| Feature collection | t0 |
| Inference | t0 |
| Label pass kick | (t0, t0+10] |
| Label receiver | (pass_kick, pass_kick+10] |

## Counts

- Event completed-pass: 442
- Episode completed-pass: 392
- Event no-pass: 199
- Event censored: 60

## Archive gaps (mechanism)

- `current_neck_target`: null → **NOT_OBSERVABLE** (blocks gate-eligible B/C)
- `dnn_would_change_neck`: null → **NOT_OBSERVABLE**
- True receiver `posCount` at t0: **NOT_OBSERVABLE**
- View width / ball visibility flags: **NOT_OBSERVABLE**

Prediction/leakage analysis does **not** require new matches. Neck-mechanism gate does.

## Model

- Path: `data/deep/pass_prediction_yushan_w_fw.txt`
- SHA256: `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2`
