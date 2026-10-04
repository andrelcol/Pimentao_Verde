# FUTURE_P9_CHOICE_SHADOW_DRAFT

**status:** `DRAFT_NOT_EXECUTABLE`

**verdict:** `P9_DRIBBLE_RANKING_BOTTLENECK`

## Intent

Pass-versus-dribble comparator shadow; do not change weights in that draft.

## Constraints

- No production enable in this draft.
- No weight retune in this task.
- Log-only / shadow comparison only if later implemented.
- Preserve MIXED_NO_DOMINANT_ATTACK_BOTTLENECK prior probe verdict.
- Offline evaluator remains OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED — do not use it to mint new passes.
