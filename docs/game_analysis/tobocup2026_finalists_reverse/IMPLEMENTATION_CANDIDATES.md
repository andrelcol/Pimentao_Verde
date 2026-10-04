# Implementation candidates from Tobocup 2026 finalists

Status: collection only. Do not enable production paths without a new protocol.

## Already validated here

YuShan-style next-pass DNN as a **neck candidate** (not ActionChain owner):
- gated by isolated sanity flags
- competes in normal `ObserveTargetEval` scoring
- `DNN_NECK_ACTUATION_SANITY_VALIDATED`

## YuShan2026 — next priorities

1. **Production parity flag study** (`UsePredictionDNN=true` only in `yush.json`)
   - Opponent-specific: disabled vs HELIOS (`hel.json`)
   - Keep our isolation: do **not** flip global `UsePredictionDNN` without RCT
2. **`Neck_TurnToLowConfTeammate`**
   - Freshness bias independent of DNN class
   - Useful control arm / non-DNN baseline
3. **`UsePPIfChain` / IgnoreChainPass knobs**
   - Present in YuShan Neck settings; currently false in finals `yush.json`
4. Secondary model `pass_prediction_yushan_w_w.txt` (unmark path; disabled in finals)

## HELIOS2026 — next priorities

1. **`role_actions/neck_default_intercept_neck.cpp::doTurnToReceiver`**
   - Gates: receiver exists, self reach cycle < 2, neck range feasible
   - Distinct from our with-ball advanced selector
2. **`IntentionFindReceiver`** (`sequence_planner+/bhv_pass.cpp`)
   - Persistent intention — incompatible with current no-intention constraint
   - Only consider under a separate protocol that allows washout intentions
3. **`Neck_ChaseBall`**
   - Adaptive view width (narrow/normal/wide/synch) while chasing ball visibility
   - Touch view-width; out of scope for neck-only candidate task
4. **`Bhv_PassRequestMove2026`**
   - Off-ball support / pass request movement, not neck actuation

## Suggested next engineering order

1. Keep DNN candidate path (validated) behind false flags
2. Prototype low-conf teammate freshness as optional non-DNN neck candidate (new flags)
3. Shadow-only compare HELIOS doTurnToReceiver gates vs our stale/FOV gates
4. Do **not** port IntentionFindReceiver without explicit intention-allowed RCT design
