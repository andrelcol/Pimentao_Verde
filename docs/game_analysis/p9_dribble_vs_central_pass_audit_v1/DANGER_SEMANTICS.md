# DANGER_SEMANTICS — `danger` / `danger_gt_0`

Exploratory code audit. Do **not** read `danger_gt_0` as colloquial “dangerous pass” without this semantics.

## What `danger` is

`CooperativeAction::M_danger` is an **integer heuristic** attached to a candidate during generation. It is **not** the FieldEvaluator float score and **not** a shared unit between Pass and Dribble.

### Pass (`StrictCheckPassGenerator`)

Among other increments (see generator around receiver uncertainty / kick-count / distance):

- Receiver `posCount() > 5` → `danger += ((posCount - 5)/5 + 1)` with reason path toward `receiver_uncertain`.
- Additional increments when kick-count vs opponent timing is adverse, long distance, etc.

So pass `danger` heavily reflects **observation uncertainty and execution timing risk**, not “shot danger” or xG.

### Dribble (`ShortDribbleGenerator::can_opp_reach` path)

- Opponent race: `diff = opp_reach_cycle - ball_cycle`; if `diff <= 3` then `danger = max(3 - diff, 0)`.
- Optional `isDribbleDangerous` / settings (`mDribbleAlwaysDanger*`) can force `worst_danger = 1`.

So dribble `danger` is primarily an **opponent intercept race margin** encoding.

## Sign and scale

- Type: `int`, typically small non-negative (`0`, `1`, `2`, …).
- `danger <= 0` (i.e. `0`) is required for the probe/logger **accepted** bit together with `safeWithNoise`.
- Larger values mean “more danger heuristic”, but **magnitudes are not calibrated across action types**.

## When computed

At **candidate generation** time (pass course creation / dribble course creation), before / during Chain search. The search then buckets:

- unsafe OR `danger > 0` → danger channel (`M_best_chain_danger`), optionally subtracting `calc_danger_eval_for_chain` from the float evaluation when danger-eval is enabled.
- safe AND `danger <= 0` → safe channel (`M_best_chain`), only if float `ev` beats hold/`current_evaluation`.

## Why `danger_gt_0` rejects (probe logger)

In `game_analysis_finalists_attack_inspired_probe.cpp`:

```text
accepted = safeWithNoise && danger <= 0
rejection_reason =
  accepted ? "" :
  !safeWithNoise ? safeWithNoiseReason/unsafe :
  "danger_gt_0"
```

So `danger_gt_0` means: the action is `safeWithNoise` **but** `danger > 0`. It is a **logger label for the accepted predicate**, not a separate physics simulator.

It can appear on:

- selected dribbles that won the danger channel,
- non-accepted pass candidates in the first-step list,
- any first-step action failing `danger <= 0`.

It is **not** exclusively “the central pass was rejected for being dangerous” — accepted central passes in this audit have `danger == 0` by definition.

## Relation to offline evaluator

Offline hard-gates in `finalists_attack_inspired_probe_lib.py` do **not** recompute production `danger`. Parity remains `OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED`. This audit does **not** use the offline evaluator to mint or validate new passes.

## Comparability vs dribble scores

| Quantity | Pass | Dribble | Comparable? |
|----------|------|---------|-------------|
| `evaluation` (FieldEvaluator / chain-adjusted) | yes | yes | **Yes** (same scale) |
| `danger` int | posCount / timing heuristics | race margin / settings | **`SCORES_NOT_COMPARABLE`** |
| `accepted` | safe∧danger≤0 | safe∧danger≤0 | Predicate comparable; meaning of danger behind it is not |

## Minimal fixtures

See `script/fixtures/p9_dribble_vs_central_pass_audit_v1/`:

- `danger_pass_poscount.json` — pass danger from receiver uncertainty pattern.
- `danger_dribble_race.json` — dribble danger from race `diff<=3` pattern.
- `danger_gt_0_logger.json` — logger accepted/rejection mapping.

Run: `python3 script/test_p9_dribble_vs_central_pass_danger_fixtures.py`
