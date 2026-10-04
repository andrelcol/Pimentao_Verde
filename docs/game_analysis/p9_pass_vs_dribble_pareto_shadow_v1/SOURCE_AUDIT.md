# SOURCE_AUDIT — P9_PASS_VS_DRIBBLE_PARETO_SHADOW_V1

## Dual-action capture

| Role | Source | Notes |
|------|--------|-------|
| Real dribble | `ActionChainGraph::getFirstAction()` when category=Dribble / selected_action=dribble | target, durationStep, dash/kick counts, firstBallSpeed, description, rank/eval from first-step list |
| Alt central pass | Best **accepted** Pass in `firstStepCandidates` with corridor CENTER/HALF_SPACE and FORWARD (dx≥0.5) | Same cycle; not regenerated |

## Acceptance / hard gates

Production Chain already encodes lane/race/path/offside/reach/safety into `safeWithNoise` + `danger`.  
Shadow eligibility uses **`accepted = safeWithNoise && danger<=0`** on the existing candidate.  
Offline route evaluator is **not** used (parity failed previously).

## Replayability

Pass is `P9_PASS_COMPARATOR_ACTION_NOT_REPLAYABLE` only if required production fields are missing (target, receiver, firstBallSpeed, duration, description).  
Shadow **never** executes the pass (`PARETO_APPLIED=0`).

## Shared evaluator

`src/debug/p9_pass_vs_dribble_pareto_common.{h,cpp}` — pure inputs/outputs, no WM globals.  
Runtime adapter: `game_analysis_p9_pass_vs_dribble_pareto_shadow.cpp`.  
Fixtures binary links the same common translation unit.

## Mutation guarantees

When `LogP9PassVsDribbleParetoShadow=false`: early return before any evaluation.  
When true: log-only append to `support_analysis.jsonl`; no candidate reorder; no body/neck/view change.
