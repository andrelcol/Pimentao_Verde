# IMPLEMENTATION_REPORT

## Path

`NeckDecisionWithBall::advancedWithBall` → optional DNN offer → normal selector.

1. `evaluatePure` control on pre-DNN candidates (no effector mutation)
2. `NextPassPredictor::next_receiver` (production mapping; `UsePredictionDNN` stays false)
3. Runtime gates (stale≥2, out of control FOV, geometry, ball, critical)
4. Latch first eligible possession
5. If actuation enabled: `addTarget(dnn_pos, 20.0)`
6. `neckEvaluator` + `execute`
7. Classify SELECTED/APPLIED vs control gaze
8. Post-action t+1..t+3 observation log (wait until improve or horizon)

## Flags

`UseNextPassDNNNeckActuationSanity`, `LogNextPassDNNNeckActuation` (default false).
Env: `PV_USE_NEXT_PASS_DNN_NECK_ACTUATION_SANITY`, `PV_LOG_NEXT_PASS_DNN_NECK_ACTUATION`,
`PV_NECK_ACTUATION_MAX_APPLIED`, `PV_NECK_ACTUATION_APPLIED_COUNTER` (team-global cap).

## Untouched

Model/features/classes/normalization/formation/ActionChain/body/view/comms/pass rules/K0.
