# Pass Safety Cycle Semantics

## Generator (`StrictCheckPassGenerator`) fields

- `generator_ball_move_step`: candidate `step` in `createPassCommon()`. This is the ball travel cycle used to evaluate the pass point.
- `generator_receiver_step`: `predictReceiverReachStep()` result for the receiver to the receive point.
- `generator_opponent_step` / `generator_o_step`: `predictOpponentsReachStep()` best opponent cycle to the ball trajectory point under generator assumptions.
- `generator_kick_count`: `FieldAnalyzer::predict_kick_count()` for the passer.
- `generator_opp_minus_receiver_step`: `o_step - receiver_step`.
- `generator_opp_minus_ball_step`: `o_step - step` (most aligned with generator safety gate).
- `generator_opp_minus_kick_count`: `o_step - kick_count`.
- `safe_with_pos_count` and `safeWithNoise`: pass-level safety flag written at pass creation.

Generator safety decision is based on `o_step` vs `step` (and path/noise checks), not on the downstream chain cycles.

## Downstream (`ActionChainGraph`) fields

- `downstream_receiver_reach_cycle` (`receiver_reach_cycle`): from `candidate.M_tm_min_dif_cycle` fallback to `interceptTable().selfStep()`.
- `downstream_opponent_reach_cycle` (`opponent_reach_cycle`): from `candidate.M_opp_min_dif_cycle` fallback to `interceptTable().opponentStep()`.
- `downstream_ball_travel_cycle` (`ball_travel_cycle`): from `candidate.durationStep()`.
- `downstream_opp_minus_receiver_cycle` (`opponent_reach_cycle_diff`): `downstream_opponent_reach_cycle - downstream_receiver_reach_cycle`.

Downstream cycles are not guaranteed to share the same reference frame as generator `o_step/step`.

## Direct comparability

- Direct comparison between `generator_opp_minus_receiver_step` and `downstream_opp_minus_receiver_cycle` is **not reliable** by default.
- Direct comparison between `generator_o_step` and `downstream_opponent_reach_cycle` is **not reliable** by default.
- Current diagnostic marks this as `cycles_directly_comparable=false`.

## Recommended normalized metric for current diagnostics

- Use `normalized_intercept_margin = generator_opp_minus_ball_step`.
- Interpret:
  - `< 0`: opponent reaches before ball arrival point (unsafe by generator physics).
  - `= 0`: same cycle.
  - `> 0`: opponent later than ball arrival point.

Use `normalized_intercept_reason` from generator-side reason when available.
