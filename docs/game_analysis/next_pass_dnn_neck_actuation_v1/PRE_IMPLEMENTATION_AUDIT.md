# PRE_IMPLEMENTATION_AUDIT — neck actuation semantics

Protocol SHA256: `58007086b488c25acbf2ca0c711a9839c5b9f1e760376edb562d42dfeb428e1d`

## 1. `UsePredictionDNN` scope

Only read in `NeckDecisionWithBall::init` → `M_use_pass_predictor`.
Sole consumer: `addPredictorTargets`.
`NextPassPredictor::pass_predictor_neck` exists but has **zero call sites**.
No body / ActionChain / view / communication reads this flag.

## 2. `addPredictorTargets`

Adds up to 2 receiver `Vector2D` candidates with eval=20, plus nearby pass-danger opponents.
Does **not** call `setNeckAction` itself.
With `IgnoreChainPass=false` / `IgnoreChainPassByDist=false` (pimentao_verde): does **not** suppress chain pass targets.
Only used from `advancedWithBall` (types: `intercept`, `dribbling`).

## 3. Candidate representation

`ObserveTargetEval{ Vector2D target, double eval }` in `M_target`.
DNN contributes teammate **position** (not unum) via `NextPassPredictor::nextReceiverCandidates`.

## 4. Scoring / selection

`neckEvaluator`: sweeps neck angles in 10° steps over body±90°, scores sum of targets inside FOV weighted by `dirCount`; optionally requires ball in FOV.
`execute`: if valid → `Neck_TurnToPoint` toward `self+polar(10,best_neck)`; else ball or (debug-only) scan.

## 5. Final neck enqueue

`setNeckAction` during role body path → later `PlayerAgent::doNeckAction` → `doTurnNeck` → effector command → `makeCommand`.

## 6. Duration

One cycle: `NeckAction` executes once then resets. No multi-cycle neck ownership from this path.

## 7. SoccerIntention

`NeckDecisionWithBall` / `NextPassPredictor` never call `setIntention`.

## 8. Body vs neck order

Role sets body command first, then `NeckDecisionWithBall::setNeck`. Body already queued when candidates are added.

## 9. Same-cycle body isolation

Adding candidates / `setNeckAction` does not rewrite body effector commands.

## 10. Isolation without global `UsePredictionDNN=true`

New flag `UseNextPassDNNNeckActuationSanity` gates offering inside `advancedWithBall` while `UsePredictionDNN` stays false.

## Verdict

`OK` — no semantics conflict for neck-only isolation.
`DNN_NECK_ACTUATION_SEMANTICS_CONFLICT` not applicable.
