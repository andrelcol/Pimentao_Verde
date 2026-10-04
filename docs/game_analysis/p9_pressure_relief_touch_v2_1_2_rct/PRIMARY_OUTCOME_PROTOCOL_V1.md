# PRIMARY_OUTCOME_PROTOCOL_V1 — K0 Touch

**Status:** frozen before any real-episode counting.  
**Prior verdict preserved:** `PRIMARY_OUTCOME_CONTRACT_UNRESOLVED` (do not overwrite those artifacts).  
**Carry inheritance:** none.

## Identity

- Primary id: `K0_TOUCH_RETAINED_POSSESSION_WITH_NONNEGATIVE_BALL_PROGRESS_AT_10`
- Human alias: `RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS`

## Unit and time

- Unit: first `K0_V2_1_2 SAFE` of a P9 possession episode.
- `t0`: RCG show snapshot immediately before the enrollment-cycle body command.
- Window: server cycles `t+1` … `t+10` inclusive.
- Do not extend for missing frames; do not replace server cycle by logger index.

## Spatial reference

- `x0 = attack_normalized_ball_x` at start of `t0`.
- Ball only. Never P9 or other carrier for the primary delta.

## Coordinates

- Rinobot/Pimentão-Verde attack = `+x`.
- RIGHT side: `(x,y,vx,vy) → (-x,-y,-vx,-vy)` on ball, players, velocities, targets, and other directional fields before scoring.

## Control states (each cycle)

| State | Rule |
|-------|------|
| `TEAM_CONTROL` | Our kickable exists and no opponent kickable |
| `OPPONENT_CONTROL` | Opponent exclusively kickable; or opponent kick/catch affecting ball; or successful opponent tackle affecting ball; or opponent-awarded restart controlling continuation |
| `CONTESTED` | ≥1 our and ≥1 opponent kickable without exclusive resolution |
| `LOOSE` | No kickable player |

Intermediate `LOOSE`/`CONTESTED` are not automatic loss. Any `OPPONENT_CONTROL` is definitive loss for the primary; later recovery cannot become success. `LOOSE` or `CONTESTED` at `t+10` is `FAILURE`, not `NOT_OBSERVABLE`.

## Primary SUCCESS (all required)

1. No `OPPONENT_CONTROL` in `t+1…t+10`.
2. `TEAM_CONTROL` at `t+10`.
3. `delta_x = ball_x_at_t10 - ball_x_at_t0 >= -1e-6` m (numeric epsilon only).

Therefore: `delta_x = 0` succeeds; no minimum displacement; no `|delta_x|<0.5` filter; no −1.5 m primary tolerance; no carrier progress; carrier change after pass does not change the ball reference.

Any failed observable clause → `FAILURE`.

## Terminal events before t+10

| Event | Label |
|-------|-------|
| Our goal | `SUCCESS` (window ends) |
| Opponent goal | `FAILURE` |
| Restart to opponent | `FAILURE` |
| Restart to us | `SUCCESS` iff ours, no prior `OPPONENT_CONTROL`, and `last_in_play_ball_x - x0 >= -1e-6`; else `FAILURE` |
| Neutral / truncated / unclear lifecycle | `NOT_OBSERVABLE` |

## NOT_OBSERVABLE

Only for missing/inconsistent evidence (missing frame, unalignable RCL/RCG, unknown side, early interrupt without classifiable terminal, unavailable kickable/PlayerType, ambiguous tackle/ball change, unresolvable duplicate key).

Not for loose/contested at t+10, regression, loss-then-recovery, failed pass, zero displacement, or complete-data sporting failure.

## Sensitivities (exploratory only; not primary)

- `S1_MEANINGFUL_PROGRESS`: `delta_x >= 0.5`
- `S2_NONCATASTROPHIC_REGRESSION`: `delta_x >= -1.5`
- `S3_RETENTION_ONLY`: no `OPPONENT_CONTROL` and `TEAM_CONTROL` at t+10
- `S4_BALL_OR_CARRIER`: max(ball progress, terminal carrier progress)

## Immutability

After first real count, do not edit V1. Semantic changes require a future `V2`.
