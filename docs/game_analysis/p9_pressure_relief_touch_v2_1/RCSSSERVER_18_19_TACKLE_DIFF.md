# RCSSServer 18 vs 19 — Tackle Diff

## Region / fail probability

The block computing `tackle_dist`, fault on `L≈0`, exponent, and

```text
prob = (|x|/L)^e + (|y|/W)^e
```

is **identical** between:

- `/home/andrelcol/Downloads/rcssserver-18.0.0/src/player.cpp`
- `tools/rcssserver-19-audited-src/rcssserver-rcssserver-19.0.0/src/player.cpp`

Automated check: `FAIL_BLOCK_IDENTICAL = true`.

**Implication for K0 V2.1:** same-cycle tackle *capability* (region membership / success probability before Bernoulli) is unchanged 18→19. Offline formula parity with prior V2 semantics remains valid once provenance pins 19.

## Non-region differences in `Player::tackle`

| Change | Impact on gate |
|--------|----------------|
| `M_left_leg.tackle(); M_right_leg.tackle();` added in 19 | Bookkeeping only |
| Accel / power-rate comment and nearby control-flow edits | Affects ball accel **after** success, not region test |
| Surrounding clang / fault flag placement diffs in file context | Outside fail predicate |

## Defaults

`TACKLE_DIST=2`, `TACKLE_BACK_DIST=0`, `TACKLE_WIDTH=1.25`, `TACKLE_EXPONENT=6` — same in both.

## Semantics verdict

**Not** `K0_V2_1_SERVER_SEMANTICS_CHANGED` for the gate predicate.

Acceleration-after-success differences are out of scope for the certified capability gate (which only asks whether fail can be `< 1` under uncertainty).
