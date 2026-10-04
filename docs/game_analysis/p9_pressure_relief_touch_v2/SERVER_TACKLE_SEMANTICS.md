# Server Tackle Semantics (rcssserver 18 / local archive)

**Purpose:** Exact same-cycle tackle capability model for K0 V2 collision gate.  
**Sources:** `/home/andrelcol/Downloads/rcssserver-18.0.0/src/player.cpp` (`Player::tackle`),  
`lib/rcsc/player/self_object.cpp` (client mirror), archive RCG `server_param` from K0 actuation sanity.

## Parameters (archive-validated)

From divergent match RCG header (`k0_touch_actuation_sanity_20260928_233848`):

| Param | Value | Role |
|-------|------:|------|
| `tackle_dist` | 2.0 | Forward longitudinal half-length of region |
| `tackle_back_dist` | 0.0 | Rear longitudinal half-length (**0 ⇒ no rear tackle**) |
| `tackle_width` | 1.25 | Lateral half-width of region |
| `tackle_exponent` | 6 | Exponent in fail-probability sum |
| `tackle_cycles` | 10 | Ban length after attempt |
| `tackle_power_rate` | (server default) | Scales ball accel on success |
| `tackle_rand_factor` | (server default) | Noise on tackle accel |
| `foul_exponent` | (server) | Foul variant of same geometry |
| `foul_detect_probability` | (server) | Referee foul detection (not used for region) |
| `max_tackle_power` / `max_back_tackle_power` | server | Accel magnitude (v12 angle model) |

## Body-relative geometry

```text
player_2_ball = rotate(ball.pos - player.pos, -player.body)

if player_2_ball.x > 0:
    L = tackle_dist          # front
else:
    L = tackle_back_dist     # back

W = tackle_width
```

## Failure / success probability (server)

```text
fail = (|player_2_ball.x| / L) ^ exponent
     + (|player_2_ball.y| / W) ^ exponent

if L <= 1e-5:
    FAULT (impossible)
elif fail < 1.0:
    success_probability = 1 - fail
    // Bernoulli(success_probability) decides success
else:
    success_probability = 0   // outside region
```

This is **not** a Euclidean disk of radius `tackle_dist`. A point with
`dist < tackle_dist` can still be outside if `|y|/W` is large; a rear ball
with `tackle_back_dist=0` is always outside.

## `(tackle DIR)` argument

- **v12+** (this codebase): `DIR` is the desired kick/tackle angle relative to body;
  effective power interpolates between `max_back_tackle_power` and `max_tackle_power`
  by `|DIR|/π`, then scaled by `tackle_power_rate` and angle-to-ball factor.
- **Region membership / probability does not depend on DIR** — only on body-relative
  ball position. DIR affects acceleration if the tackle succeeds.
- Observed divergent command `(tackle 0)` still requires `fail < 1` first.

## Same-cycle kick + tackle order

Both are mutually exclusive **per player** body commands. Distinct players may
issue kick and tackle in the same cycle. The stadium applies player commands and
accumulates ball accelerations; a successful tackle applies an additional ball
accel that the K0 kick-only predictor does not model.

RCG flags after success typically include tackle-related status bits on the
tackler (observed `0x1001` on HELIOS 5 at t+1 in the forensic package).

## Client parity

`SelfObject::updateBallInfo` uses the **identical** fail formula (and foul
variant with `foulExponent`). Offline `evaluateSameCycleTackleThreat` must match
this formula bit-for-bit on floats (IEEE754 hex in fixtures).

## Implications for K0 V2

The agent cannot observe the opponent’s future command. The gate must reject when
any opponent has **physical same-cycle tackle capability** (`success_probability > 0`
under the perceived/uncertainty-expanded state), not when RCL later shows a tackle.
