# PRE_IMPLEMENTATION_AUDIT — neck pipeline

Protocol SHA256: `68951eaf17b568ac2fbaafa784f9efcba14fda585aeaadfc87f5453cd3511697`

## 1. Where `NeckDecisionWithBall` starts

`NeckDecisionWithBall::setNeck(agent, type)` in `src/neck/neck_decision.cpp`.
Entry from roles / intercept / pass paths (e.g. `sample_player` intercept at kickable, chain pass receiver neck, offensive move).

## 2. `setNeckAction` call graph (relevant)

- `NeckDecisionWithBall::{simpleWithBall,neckToReceiver,execute}` → `agent->setNeckAction(...)`
- Many body behaviors and setplays also call `setNeckAction` (ball/scan/point/player-or-scan).
- `PlayerAgent::setNeckAction` **overwrites** prior pending action (last write wins).

## 3. Overrides after first proposal

Multiple `setNeckAction` in one cycle are normal. Final pending action is whatever remains in `Impl::neck_action_` after `actionImpl()`.

## 4. When final neck action is known

After `actionImpl()` returns, before `Impl::doNeckAction()`.
The concrete `NeckAction*` type is knowable at that instant; after `doNeckAction()` the pointer is reset.

## 5. When neck moment enters the effector

`doNeckAction()` → `NeckAction::execute` → `agent->doTurnNeck(moment)` → `ActionEffector::setTurnNeck` (moment clamp + neck-angle clamp + `rint`).

Order in `PlayerAgent::action()`:

1. `actionImpl()` (sets neck action; previous shadow logged here — **too early for effector moment**)
2. `doArmAction` / `doViewAction` / `doNeckAction` / `doFocusAction`
3. `communicationImpl`
4. `makeCommand` + send
5. `handleActionEnd` ← **effector still holds turn_neck; safe observational hook**
6. `clearAllCommands`

## 6. Action representations

| Class | Probe enum |
|-------|------------|
| `Neck_TurnToBall` | `TURN_TO_BALL` |
| `Neck_TurnToPoint` | `TURN_TO_POINT` |
| `Neck_ScanField` / `Neck_ScanPlayers` | `SCAN_FIELD` |
| `Neck_TurnToBallOrScan` | `BALL_OR_SCAN` |
| `Neck_TurnToPlayerOrScan` / `Neck_TurnToBallAndPlayer` / `Neck_TurnToGoalieOrScan` / `Neck_TurnToLowConfTeammate` | `PLAYER_OR_SCAN` or `TURN_TO_PLAYER` |
| `Neck_TurnToReceiver` | `TURN_TO_PLAYER` (chain receiver) |
| `Neck_TurnToRelative` | `KEEP_CURRENT` / `OTHER` |
| no action | `NO_COMMAND` |

`target_unum=null` is **valid** for scan/ball/point — not `NOT_OBSERVABLE`.

## 7. Multiple decisions per cycle

Yes. Probe records `neck_override_count` via observational hook on every `setNeckAction`.

## 8. Final action, not first

Hook records each set; last classification wins. Effective moment/FOV taken from `effector().turnNeckCommand()` at `handleActionEnd`.

## Instrumentation validity

Observing final effective command and FOV is possible **without** mutating commands by:

1. optional null-default observer in `PlayerAgent::setNeckAction` (no-op when unset);
2. log-only work in `SamplePlayer::handleActionEnd`.

If either path cannot observe `turn_neck` when a neck action executed → `DNN_NECK_INSTRUMENTATION_INVALID`.

## Frozen freshness

`STALE_POS_COUNT_GE_2` (protocol).
