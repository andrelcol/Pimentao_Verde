# Certified Bound Proof (K0 V2.1)

## Predicate

Server (rcssserver 19.0.0 audited): success possible iff
`fail = (|x|/L)^e + (|y|/W)^e < 1` with `L` front/back by sign of body-relative `x`.

Gate accepts K0 only if the continuous WM uncertainty set is proven to contain
**no** configuration with tackle probability `> 1e-15`.

## C1 — Outer radius

For `e>2`, Hölder gives Euclidean reach
`R ≤ (L^r + W^r)^(1/r)` with `r = 2e/(e-2)`.
Cases `e=2` and `e<2` use `max(L,W)` and `hypot(L,W)` respectively.
Union over front/back `L`. Outward `nextafter` padding applied.
If `dist(opp,ball) - pos_r > R + margin` → `CERTIFIED_SAFE_OUTER_RADIUS`.

## C2/C3 — Interval BnB

Opponent disk → axis-aligned box (conservative). Body angle continuous interval.
Per cell: outward cos/sin, body-relative intervals, front/back split on `x=0`,
`lower_fail` from min `|x|,|y|`, `upper_p = 1 - lower_fail`.
Cell SAFE iff `upper_p ≤ 1e-15`. On node/depth limit → `TACKLE_BOUND_UNRESOLVED` (reject).

## Empirical certification

- Fixtures: `FIXTURES_OK=True`
- Property tests false accepts: `0`
- Angular gap `(1.75,1.25)` rejected
- Event 1218 WM rejected: `True`

## Provenance

See `RCSSSERVER_19_SOURCE_AUDIT.md` — fail block identical 18↔19; isolated 19 binary hashed.
