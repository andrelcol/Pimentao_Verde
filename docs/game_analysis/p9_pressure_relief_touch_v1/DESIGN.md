# K0_ONE_CYCLE_CONTROLLED_TOUCH — DESIGN

**Independent line** after `D0_ACTUATION_SEMANTICS_CONFLICT`.  
Does **not** modify or silently reuse the rejected D0 actuation model.

## Architectural decision

| Rejected | Chosen |
|----------|--------|
| Multi-cycle `IntentionDribble2008` via `Body_Dribble` | Exactly one kick; **no** `SoccerIntention` |

Reason: `dash_count=1|2` installs intention; `doIntention()` precedes `RolePlayer::doKick`; new passes can be blocked — contradicts “create space then re-evaluate pass”.

## Hypothesis

When P9 is `NO_SUPPORT_REGION` without priority shoot/pass:

1. Compute a short pressure-relief direction (frozen carry geometry angles).
2. Apply **one** controlled touch (`Body_KickOneStep` candidate).
3. Install no intention; reserve no future cycles.
4. Next cycle: full normal tree (shoot / pass / dribble / loss).

## Primitive

See `PRIMITIVE_SEMANTICS.md`. Gate: `Body_KickOneStep` is kick-only and intention-free → not `STATELESS_TOUCH_PRIMITIVE_NOT_AVAILABLE`.

## Dynamics

- Self t+1: inertia only (`pos+vel`, `vel*=player_decay`) — kick cycle has no dash.
- Ball t+1: `pos+first_vel`; `vel=first_vel*ball_decay`.
- Control: `dist(self,ball)(t+1) ≤ kickable_area − control_margin`.
- `control_margin = 0.15 * kickable_area = 0.16275` (predefined proportion; **not** outcome-tuned).
- `first_speed` = maximum along the geometric direction that passes all hard gates (binary search). **Not** D0’s `0.6×max` dash power.

## Eligibility exclusions (mutually auditable)

`PRIORITY_SHOT`, `PRIORITY_PASS`, `SAFE_BACK_PASS`, `NO_RELIEF_DIRECTION`, `KICK_NOT_FEASIBLE`, `NEXT_CYCLE_NOT_KICKABLE`, `OPPONENT_RACE_UNSAFE`, `FIELD_BOUNDARY_UNSAFE`, `EXCESSIVE_REGRESSION`, `PRESSURE_INCREASE`, `NO_SAFE_ACTION`, plus structural `NOT_KICKABLE` / `PLAYMODE` / `NOT_NO_SUPPORT`.

## Direction → touch target

```text
geometric_relief_direction  (frozen dirs/radii ranking)
  → maximum_safe_first_speed
  → predicted_ball_position_t1
  → final_touch_target
```

Touch target is **ball at t+1**, not a multi-cycle dribble destination. Deterministic candidate order and LEFT/RIGHT symmetry required.

## Evidence separation

| Layer | Used for eligibility? |
|-------|----------------------|
| Physical projections (t+1) | Yes |
| Geometric classifications | Yes (direction ranking) |
| Observed behavioral replay outcomes | **No** |
| Counterfactual possession claims | **Forbidden** |

## Scope of this package

Offline specification + evaluation only. No production C++, flags, shadow, matches, PRE_EXPERIMENT, or RCT. C3 apply false; F15/V222 false. D0 conflict history preserved under `p9_pressure_relief_carry_v1/`.
