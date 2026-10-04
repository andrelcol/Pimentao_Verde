# SOURCE_CALL_GRAPH — NextPassPredictor

Hypothesis under test: the DNN predicts the next pass receiver to guide **neck/perception**, not Chain scoring.

## Exact call graph

```text
Setting::NeckSetting
  mPredictionDNNPath
  mUsePredictionDNN   (default false; true only in yush.json)
        │
        ▼
NeckDecisionWithBall::init
  M_use_pass_predictor = mUsePredictionDNN
        │
        ▼
NeckDecisionWithBall::advancedWithBall
  → addPredictorTargets(wm)          [gated by M_use_pass_predictor]
        │
        ▼
NextPassPredictor::nextReceiverCandidates(wm)
  → DEState(wm)
  → state.updateKicker(self, ball inertia)
  → ignore unums with null/invalid/self
  → OffensiveDataExtractor::i().get_data(state)   // 463 features
  → NextPassPredictor::predict_pass(features, ignored, self_unum)
        │
        ▼
NextPassPredictor::load_dnn()   // once (static bool)
  → DeepNueralNetwork::ReadFromKeras(mPredictionDNNPath)
        │
        ▼
DeepNueralNetwork::Calculate(MatrixXd 463×1)
  → Layer×4 (ReLU, ReLU, ReLU, Softmax) via CppDNN
  → mOutput (12×1)
        │
        ▼
output mapping in predict_pass:
  i==0 → log only (not a candidate)   // no-pass / null class
  i∈[1,11] and not ignored → pass_prob(prob, kicker, unum=i)
  sort by probability descending
        │
        ▼
CONSUMER (neck only when UsePredictionDNN=true):
  nextReceiverCandidates → positions of top candidates (prob>0.3 or first)
  NeckDecisionWithBall::addPredictorTargets → addTarget(..., 20)
  (optional) NextPassPredictor::pass_predictor_neck → setNeckAction
```

Related but **out of this task’s active YuShan neck path**:

- `bhv_unmarkes::load_dnn` / `predict_pass` gated by `UseUnmarkPassPredictionDNN` (false on YuShan).
- Commented `bhv_unmarkes::load_dnn` in `sample_player.cpp`.

## File index

| Symbol | File |
|--------|------|
| `NextPassPredictor` | `src/neck/next_pass_predictor.{h,cpp}` |
| `load_dnn` / `predict_pass` / `next_receiver` / `nextReceiverCandidates` / `pass_predictor_neck` | same |
| `NeckDecisionWithBall::addPredictorTargets` | `src/neck/neck_decision.cpp` |
| `NeckSetting` / `PredictionDNNPath` / `UsePredictionDNN` | `src/setting.{h,cpp}` |
| Feature builder | `src/data_extractor/offensive_data_extractor.{h,cpp}` `get_data` |
| DEState | `src/data_extractor/DEState.h` |
| Inference class | `/usr/local/include/CppDNN/DeepNueralNetwork.h` |

## Explicit answers

1. **Where are the 463 features built?**  
   `OffensiveDataExtractor::get_data(DEState&)` → `extract_ball` + `extract_kicker` + `extract_players` (`sort_players3`).

2. **Exact order?**  
   See `FEATURE_SCHEMA.md` (ball → offside_count → TM unum 1..11 → OPP slots 15 by X-sort).

3. **Normalization per group?**  
   See converters in `FEATURE_SCHEMA.md` (`convertor_x/y/dist/angle/...`; invalid sentinel `-2.0`).

4. **Invalid / ghost / unseen?**  
   Null/invalid teammates become `nullptr` slots filled by `add_null_player` with `-2.0` (and unum sentinel). Ghost flag is a binary feature for TM (`is_ghost`). Ignored for softmax selection if null/invalid/self in `ignored_player`.

5. **LEFT/RIGHT?**  
   No explicit side-mirror in the feature builder. Coordinates use absolute WM values through `convertor_x/y`. Side swap is whatever the WorldModel already presents after kickoff/half.

6. **How are 12 outputs mapped?**  
   Code in `predict_pass`: index `0` never becomes a candidate; indices `1..11` are teammate **uniform numbers**. Evidence: `pass_prob(..., kicker, i)` with loop `i < 12` and `i == 0` branch logging `NOK(0)`.

7. **Is there a “no pass” class?**  
   Yes — output index `0` is excluded from `predict` candidates (`NOK(0)`).

8. **Do outputs 1–11 represent uniform numbers?**  
   Yes, by direct use of loop index `i` as `pass_getter` unum.

9. **Does the model affect only neck/view?**  
   When `UsePredictionDNN=true`, it only feeds neck target candidates / `pass_predictor_neck`. It does not score Chain actions.

10. **Path into Chain score or pass generation?**  
    No. Chain is only read optionally (`UsePPIfChain`) to *gate* whether predictor targets are added; DNN output is not written into pass generators or evaluators.

11. **Global state / side effects?**  
    Yes in production neck path: static `NextPassPredictor::pass_prediction`, static `load_dnn` flag, `DeepNueralNetwork::{mInput,mOutput}`, and `OffensiveDataExtractor` singleton + `sort_players3` static vector. Shadow must use a **separate** network instance and must not call `setNeckAction` / `addTarget`.

12. **Loaded once or per cycle?**  
    Once per process (`static bool load_dnn`).

13. **Compatible with 463-input file?**  
    Yes — file header `128 463` and code `MatrixXd input(463,1)`; feature schema count with production options = 463.
