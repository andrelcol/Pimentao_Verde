# Tobocup 2026 finals binaries — collection notes

Source: `/home/andrelcol/Downloads/bins_final_20260705_0821/bins/`

Collected during neck actuation batch (no production integration in this task).

## YuShan2026

- Player: `YuShan2026_Player` (stripped ELF)
- Neck DNN (vs self profile `yush.json`):
  - `UsePredictionDNN: true`
  - `PredictionDNNPath: data/deep/pass_prediction_yushan_w_fw.txt`
  - SHA256 matches our frozen model: `21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2`
  - Secondary unmark model: `pass_prediction_yushan_w_w.txt` (`UseUnmarkPassPredictionDNN: false`)
- Against HELIOS profile (`hel.json`): DNN neck disabled
- Notable neck actions in binary: `Neck_TurnToReceiver`, `Neck_TurnToLowConfTeammate`, `IntentionTurnToReceiver`, `neck_default_intercept_neck::doTurnToReceiver`

## HELIOS2026

- Player: `helios_player` (stripped, ~6.8MB)
- No YuShan-style `UsePredictionDNN` settings surface
- Notable: `Neck_TurnToReceiver`, `IntentionFindReceiver`, `Bhv_PassRequestMove2026`, `Neck_ChaseBall`, `Neck_ScanOpponent`
- ML assets: `data/neural_network_evaluator/nn.model`, `svmrank_evaluator`, CatBoost intercept evaluator strings
- Opponent-specific strategy includes `523-yushan2026.json`

## Implementation candidates (future, not this task)

1. Keep offering DNN receiver via normal neck candidate list (current sanity path)
2. Study HELIOS `IntentionFindReceiver` / pass-request move for post-pass neck persistence (out of scope for no-intention constraint)
3. YuShan `Neck_TurnToLowConfTeammate` freshness bias as optional non-DNN baseline
