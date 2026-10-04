# Numeric Rounding Audit (K0 V2.1.1)

## Requirements (frozen)

| Item | Setting |
|------|---------|
| Format | IEEE754 binary64 |
| `is_iec559` | required true (C++ isolated exe) |
| Rounding mode | `FE_TONEAREST` |
| Contract | `-ffp-contract=off` |
| Fast-math | forbidden |
| Decision transcendentals | **none** (`sin/cos/pow/sqrt/hypot`) |

## Decision arithmetic

For opponent box overapprox of uncertainty disk (axis-aligned square of half-side \(r\), conservative):

1. Build outward intervals for opponent \((o_x,o_y)\) and ball \((b_x,b_y)\).
2. \(dx = b_x - o_x\), \(dy = b_y - o_y\) with interval subtraction (outward).
3. \(\underline{|dx|}\), \(\underline{|dy|}\) (0 if interval contains 0).
4. \(\underline{d^{2}} = \mathrm{down}(\underline{|dx|}^{2} + \underline{|dy|}^{2})\) with outward squares and sum.
5. \(T = \mathrm{up}(\mathrm{up}(L_{\max}+W) + r_{\mathrm{up}} + m)\) with \(m=10^{-12}\).
6. \(\overline{T^{2}} = \mathrm{up}(T^{2})\).
7. SAFE iff \(\underline{d^{2}} > \overline{T^{2}}\); else reject.

Python offline mirrors this with `math.nextafter`. Isolated C++ uses `std::nextafter`.

## Why no sqrt

Comparing \(d^{2}\) to \(T^{2}\) preserves order for nonnegative \(d,T\) and avoids `hypot`/`sqrt`.

## Opponent taxonomy

| State | Meaning | Gate action |
|-------|---------|-------------|
| Absent from WorldModel | No entry in the dump/considered opponent set | Not invented; not evaluated |
| Present, `valid=false` | Observed slot marked invalid | Skip (not considered); vacuous if none remain |
| Ghost + valid | Ghost flag with usable pose | Evaluate with \(2\times\) pos radius |
| Stale | Present/valid with large `posCount` (ageing) | Evaluate; radius uses \(\min(\mathrm{posCount},20)\) — no separate body uncertainty |
| Nonfinite among considered | NaN/Inf in pose used by gate | `INVALID_OPPONENT_STATE` fail-closed |
| Overflow/NaN in arithmetic | Intermediate | `NUMERIC_CERTIFICATION_FAILED` |

Body-angle / `bodyCount` uncertainty is **not** a decision input (orientation-independent envelope).

## Margin

`numeric_margin = 1e-12` frozen in protocol **before** counting (not fit to datasets).
