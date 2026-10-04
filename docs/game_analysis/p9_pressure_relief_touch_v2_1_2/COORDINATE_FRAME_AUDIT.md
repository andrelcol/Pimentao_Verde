# Coordinate Frame Audit (K0 V2.1.2 analyzers)

## Transform (RCG global → WorldModel of team RIGHT)

When our team plays on the **RIGHT** side, player WorldModel coordinates are the negation of RCG global show coordinates:

```text
(x, y, vx, vy)_WM_RIGHT = (-x, -y, -vx, -vy)_RCG_global
```

LEFT-side WorldModel aligns with RCG global (no negation).

## Scope

| Layer | Uses which frame? |
|-------|-------------------|
| K0 V2.1.2 gate (`evaluateP9PressureReliefTouchK0V212`) | WorldModel frame already (as logged in shadow dumps) |
| Player logger `ball_pos` / opponent `pos` | WorldModel |
| RCG analyzers / window extractors | Must convert RIGHT-side events before comparing to WM targets |

## Fixture

Event `k0v212-904-9-dir-90_r2.0_k0` (WM RIGHT):

```text
ball_WM = ( 8.0991788452315348, -29.593293665536109)
ball_RCG = (-8.0991788452315348,  29.593293665536109)
```

Covered in `k0_v212_fixtures` as `coord_frame_negation`. The gate is **not** modified to apply this transform — analyzers must.

## Actuation-design warning

Do not compare a planned V1/V212 touch target (WM) against raw RCG ball/player positions without applying the RIGHT-side negation. Doing so invents a false geometric mismatch.
