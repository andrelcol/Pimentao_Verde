# OUTPUT_MAPPING — evidence from code

`output_mapping_version`: `next_pass_predictor_predict_pass_v1`

## Evidence (not inferred from “12” alone)

From `NextPassPredictor::predict_pass` (`src/neck/next_pass_predictor.cpp`):

```cpp
for (int i = 0; i < 12; i++){
    if (i == 0){
        // log NOK(0) — NOT pushed into predict
    }else if (/* i not in ignored_player */){
        predict.push_back(pass_prob(pass_prediction->mOutput(i), kicker, i));
    }else{
        // log NOK(ignored)
    }
}
std::sort(predict.begin(), predict.end(), pass_prob::ProbCmpBiggestFirst);
```

Consumers:

- `next_receiver` → `passes.front().pass_getter` as teammate unum.
- `nextReceiverCandidates` → `wm.ourPlayer(p.pass_getter)->pos()` for top probs.

## Mapping table

| Output index | Meaning | Used as neck candidate? |
|-------------:|---------|-------------------------|
| 0 | No-pass / null class (`NOK(0)`) | **No** |
| 1 | Teammate uniform number 1 | Yes, if not ignored |
| 2 | Teammate uniform number 2 | Yes, if not ignored |
| … | … | … |
| 11 | Teammate uniform number 11 | Yes, if not ignored |

## Labels for prospective analysis

Prospective labels must use the **first exclusive controlling teammate after the next team pass kick** within t+10 — not the Chain-selected receiver — and may be compared descriptively to DNN top-1 unum under this mapping.
