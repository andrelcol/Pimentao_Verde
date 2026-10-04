# K0 V2.1.2 Opponent Contract Proof

## Inherited geometry (unchanged from V2.1.1)

\[
R_{\mathrm{conservative}}=L_{\max}+W,\quad
T=\mathrm{up}(\mathrm{up}(R+r)+10^{-12}),\quad
\mathrm{SAFE}\iff \underline{d^{2}}>\overline{T^{2}}
\]

Double-conservative \(r\) (interval expand **and** \(+r\) in \(T\)) preserved. No trig/pow/sqrt/hypot/BnB.

## Normative change only

Let \(N=\) `evaluated_valid_opponent_count` after taxonomy filtering.

| \(N\) | Outcome |
|------:|---------|
| \(=0\) | **REJECT** `NO_VALID_OPPONENT` (never SAFE) |
| \(\ge 1\) | Aggregate per-opponent certificates by deterministic priority |

Valid ghosts **increment** \(N\) and are evaluated with frozen ghost radius \(\times 2\).

## Taxonomy

| State | Action |
|-------|--------|
| Absent from WM | Do not invent |
| `valid=false` | Skip; do not increment \(N\) |
| `valid=true`, finite, non-ghost | Evaluate; \(N{+}{+}\) |
| `valid=true`, finite, ghost | Evaluate (ghost \(r\)); \(N{+}{+}\) |
| `valid=true`, non-finite | `INVALID_OPPONENT_STATE` |
| Overflow/NaN in arithmetic | `NUMERIC_CERTIFICATION_FAILED` |

V1 / `pressureAt` unchanged.

## Priority (high → low)

1. `INVALID_SERVER_PARAMS`
2. `INVALID_OPPONENT_STATE`
3. `NUMERIC_CERTIFICATION_FAILED`
4. `NO_VALID_OPPONENT`
5. `WITHIN_CONSERVATIVE_TACKLE_ENVELOPE`
6. `CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE`

Opponents normalized by ascending `unum` before aggregation; limiting opponent is stable under list permutation.

## Certified-safe meaning

Geometric and numeric certification conditioned on the frozen WorldModel uncertainty model — not an absolute guarantee of the opponent’s physical pose.
