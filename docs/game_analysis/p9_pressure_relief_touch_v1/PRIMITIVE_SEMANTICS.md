# PRIMITIVE_SEMANTICS — kick-only audit for K0

**Line:** `K0_ONE_CYCLE_CONTROLLED_TOUCH`  
**Status:** independent respec after `D0_ACTUATION_SEMANTICS_CONFLICT`  
**Scope:** code inspection only; no production C++ / flags / shadow.

## Decision context (preserved)

`D0_ONE_ACTION_CARRY` used `Body_Dribble` with `dash_count=1|2`, which installs `IntentionDribble2008`.  
`doIntention()` runs after `doShoot` and before `RolePlayer::doKick`, so multi-cycle intention can block new passes — contradicting “create space then re-evaluate pass”.  
**This line does not accept IntentionDribble multi-cycle.** D0 remains rejected in history.

## Candidate: `Body_KickOneStep`

Sources: `src/basic_actions/body_kick_one_step.{h,cpp}` (mirror under `lib/rcsc/action/`).

### Constructor parameters

| Param | Member | Meaning |
|-------|--------|---------|
| `target_point` | `M_target_point` | Global point the ball should reach / pass through (defines kick angle) |
| `first_speed` | `M_first_speed` | Desired ball release speed (capped by `ballSpeedMax`) |
| `force_mode` | `M_force_mode` | If true, unknown vel → assume 0; over-power → clamp to `maxPower` instead of Hold/Stop |

Results after execute: `ballResultPos()`, `ballResultVel()`, `M_kick_step=1`.

### Q1 — Does it install any `SoccerIntention`?

**No.** `execute()` never calls `agent->setIntention(...)`.  
Failure fallbacks call `Body_StopBall` or `Body_HoldBall2008`, which also only issue `doKick` (no intention).

### Q2 — Exactly one body command this cycle?

**On the success path:** yes — a single `agent->doKick(kick_power, kick_dir)`.  
Player body actions are mutually exclusive (kick XOR dash XOR turn); no dash/turn is queued by this class.

### Q3 — Can it alter later cycles?

**Not via intention.** No persistent `SoccerIntention` is installed.  
Only physical world state changes (ball/self kinematics). Next cycle returns to the normal decision tree.

### Q4 — Target / first_speed / force_mode

- **Target:** `(M_target_point - ball.pos()).th()` → kick angle.  
- **first_speed:** desired `|first_vel|`; if `KickTable::calc_max_velocity` cannot reach it, angle is kept and speed is reduced to the max possible.  
- **force_mode:** controls unknown-vel and over-power fallbacks (see Q5).

Desired accel: `first_vel - ball_vel`;  
`kick_power = |accel| / kickRate`; `kick_dir = accel.th() - body`.

### Q5 — When can `execute()` fail / diverge?

| Condition | Behavior |
|-----------|----------|
| `!self.isKickable()` | `return false` (no command) |
| `!ball.velValid()` and `!force_mode` | `Body_StopBall` |
| `!ball.velValid()` and `force_mode` | treat vel as `(0,0)` |
| `kick_power > maxPower` and tiny first_speed | `Body_StopBall` |
| `kick_power > maxPower` and `!force_mode` | `Body_HoldBall2008` (still one kick; not the planned release) |
| `kick_power > maxPower` and `force_mode` | clamp power to `maxPower` |

**K0 policy:** only accept plans where `kick_power ≤ maxPower` with valid ball vel, so the success `doKick` path is taken. Treat Hold/Stop fallbacks as `KICK_NOT_FEASIBLE`. Prefer `force_mode=false` with pre-validated feasibility (do not rely on force clamp).

### Q6 — Other kick-only / equally stateless alternatives?

| Primitive | Intention? | Notes |
|-----------|------------|-------|
| `Body_KickOneStep` | No | Clearest one-step release toward a global target |
| `Body_KickToRelative` | No | Relative keep/adjust; weaker fit for directional relief |
| `Body_SmartKick` | No | Uses `KickTable`; still one `doKick` per execute; may HoldBall; designed for passes/shots, not minimal controlled touch |
| `Body_HoldBall2008` | No | Hold, not progressive relief |
| `Body_StopBall` | No | Stop only |

**No new primitive in this task.** Candidate for K0 actuation (future, not this task): **`Body_KickOneStep`**.

## Gate result

`Body_KickOneStep` guarantees **absence of SoccerIntention** on all inspected paths.  
**Gate `STATELESS_TOUCH_PRIMITIVE_NOT_AVAILABLE` does not fire.**

## `PlayerAgent::doKick` / command queue

`PlayerAgent::doKick(power, rel_dir)` validates kickable/frozen, then enqueues the server `kick` command for the current cycle only.  
`setIntention` only stores a `SoccerIntention` pointer — unused by `Body_KickOneStep`.

## Server / PlayerType constants used offline (defaults)

| Symbol | Default |
|--------|---------|
| `player_size` | 0.3 |
| `player_decay` | 0.4 |
| `ball_size` | 0.085 |
| `ball_decay` | 0.94 |
| `ball_speed_max` | 3.0 |
| `ball_accel_max` | 2.7 |
| `kickable_margin` | 0.7 |
| `kick_power_rate` | 0.027 |
| `max_power` | 100 |
| `kickable_area` | 1.085 (`size+margin+ball`) |

Kick rate (PlayerType):

```text
kickRate = kickPowerRate * (1 - 0.25*|dir_diff|/180
          - 0.25*(ball_dist - ball_size - player_size)/kickable_margin)
```

`KickTable::calc_max_velocity(target_angle, krate, ball_vel)` = ray–circle intersection with radius `min(maxPower*krate, ballAccelMax)`.
