# Current P9 Decision Audit

**Purpose:** Locate insertion points for future `PRESSURE_RELIEF_CARRY` without editing code.  
**Scope:** unum 9 (role `Player` / `RolePlayer`) with kickable ball in PlayOn.

## Pipeline (kickable)

```
SamplePlayer::actionImpl
  → Strategy::update / ActionChainHolder::update
  → doPreprocess (may return before role)
      1. ChainPlannedSecondStepShoot
      2. doShoot (Bhv_SmartShoot ladder → Bhv_OpenGoalShoot)
      3. doIntention (queued IntentionNormalDribble, etc.)
      4. doForceKick (contested)
  → RolePlayer::execute → doKick
      1. Bhv_OneVsOneFeint
      2. Bhv_OpenGoalShoot
      3. Bhv_StrictCheckShoot (Titas + ball.x>20)
      4. Bhv_ChainAction
      5. Bhv_BasicOffensiveKick (fallback)
```

Citations: `src/sample_player.cpp` (~767–894, 932–998), `src/roles/role_player.cpp` (~149–221).

## Chain path (`Bhv_ChainAction`)

After best chain is known:

1. `doTurnToForward` (`Body_GoToPoint` / `Body_TurnToPoint`)
2. Final-approach cut-in (P9-gated; may replace non-shoot first action with `Bhv_NormalDribble`)
3. Blocked-wing inside preference (may replace selection)
4. Switch on first category: **Shoot → Dribble → Hold → Pass → Move**

Dribble execution uses `Bhv_NormalDribble` / `Bhv_ImprovedDribble` + `IntentionNormalDribble` — **not** `Body_Dribble`.

Hold may call `Body_HoldBall2008`, `Body_ClearBall`, `Body_StopBall`.

`ActGen_SelfPass` is commented out in the live generator list.

## Fallback path (`Bhv_BasicOffensiveKick`)

Order: forward/safe pass → pressured pass → **`Body_Dribble` variants** → pass retry → weak dribble → hold → **`Body_AdvanceBall`** (logged as clear).

### `Body_Dribble` (= `Body_Dribble2008`) parameters

| Param | Role | Typical values in fallback |
|-------|------|----------------------------|
| `target_point` | Geometric aim | body+5m, or wing `(50, ±y)` |
| `dist_thr` | Hold when close | **1.0** |
| `dash_power` | Dash intensity | `maxDashPower` or ×0.4 / ×0.2 |
| `dash_count` | Queued dashes | 1, 2, or ≤5 |
| `dodge` | Avoid opponents | **default true** |

API: `src/basic_actions/body_dribble2008.h` ctor `(target, dist_thr, dash_power, dash_count, dodge=true)`.

## Insertion point for PRESSURE_RELIEF_CARRY (frozen)

**Primary (A):** After chain first-action category is known, sibling to cut-in / blocked-wing hooks in `bhv_chain_action.cpp`, **only if** category ∉ {Shoot, Pass}, C3 == `NO_SUPPORT_REGION`, and carry eligible.

**Secondary (D):** In `bhv_basic_offensive_kick.cpp` after pass attempts and before first `Body_Dribble` — only when chain returned false.

Do **not** insert before preprocess shoot, before `Bhv_ChainAction`, or as an unweighted chain generator.

## Modules that can override

| Module | Effect |
|--------|--------|
| Preprocess shoot / intention / force kick | Above role |
| OneVsOneFeint / OpenGoal / StrictCheckShoot | Before chain |
| Cut-in / blocked-wing inside | Overrides chain execution under flags |
| PassKickFindReceiver | Chain pass |
| NeckDecisionWithBall | Parallel neck |
| Advanced support F15/V222 | Off-ball only (flags remain false) |
| C3 hybrid shadow | Evaluate-only; no mutation |

## Existing logs

- `kick_decision`, `chain_action_candidates`, final-approach / blocked-wing audits when `GameAnalysis` log enabled
- C3 shadow dumps (`c3_hybrid_shadow_v2`) with full perceived WM + `carrier_fallback_class`
- Prospective archive used for offline carry design: `c3_hybrid_shadow_smoke_20260928_203614` (no `player_decision.jsonl` in that smoke — historical action exploratory only)

## Reusable primitives for future implementation

1. **`Body_Dribble(target, 1.0, power, dash_count=2, dodge=true)`** — matches D0 one-action carry  
2. Chain-style **`Bhv_NormalDribble`** with synthetic cooperative action (as blocked-wing preference) — closer to D2  
3. Hold remains current behavior when carry ineligible (`Body_HoldBall` / shield)

## C3 shadow link

C3 already classifies `NO_SUPPORT_REGION` and a carrier fallback label (`CONTROLLED_DRIBBLE` / `LATERAL_ESCAPE` / `SAFE_BACK_PASS` / …). Treatment unifies the first two into one geometric policy; **SAFE_BACK_PASS stays untreated**.
