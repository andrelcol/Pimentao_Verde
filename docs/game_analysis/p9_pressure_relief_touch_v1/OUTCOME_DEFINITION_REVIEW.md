# OUTCOME_DEFINITION_REVIEW — primary candidate (not frozen)

**Candidate preserved:** `RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS`, window **10** cycles.  
**This task does not freeze PRE_EXPERIMENT.**

## What must be defined precisely before any future RCT

### 1. Whose possession?

| Option | Meaning | Recommendation for K0 |
|--------|---------|------------------------|
| P9-only | Ball kickable by P9 (or P9 last kicker + team retain) | Too strict after intentional one-touch that may enable a pass |
| **Team possession** | Our team retains ball (any teammate kickable / last kicker ours; opponent never gains) | **Preferred** for “relief then pass” hypothesis |

Document explicitly in any future PRE_EXPERIMENT: **team possession**, with P9-retention as a **secondary**.

### 2. Progress axis

- Attack frame frozen as **+x** (same as C3/D0 geometry).
- Progress = `ball.x(t_end) - ball.x(t0)` in that frame (side-aware if defending left).
- Primary requires **nonnegative** net progress: `Δx ≥ 0`.
- Tolerated regression bar (from prior draft): fail if `Δx < −1.5` even if possession held — keep as safety outcome, not as loosening the primary.

### 3. Passes after the touch

If P9 touches then a teammate receives within the window:

- Counts as **team retained** under preferred definition.
- Progress still measured on **ball** x, not P9 x.
- Must **not** require P9 to keep kickable after a successful outlet — that would punish the intended mechanism.

### 4. Ties and non-observables

| Case | Policy |
|------|--------|
| WM incomplete / missing ball | Exclude from primary (`missing_policy`) |
| Restart / half_end / time_over before cycle 10 | Censor (not success, not failure) |
| Simultaneous contested kickable | Fail (opponent race) |
| Exact `Δx == 0` | Success on progress clause (nonnegative) |

### 5. Ball out of field

- `ball_out` within window → **primary fail** (safety + retention).
- Sideline approach without out → safety secondary only.

### 6. Turnover before cycle 10

- Opponent kickable / tackle / interception → **primary fail**.
- Measure at first failure cycle; do not wait to cycle 10.

### 7. Must not reward indefinite lateral

If possession held but `|Δy|` large and `Δx ≈ 0` for the full window, primary still passes nonnegative progress — add a **secondary** `LATERAL_ONLY_HOLD` flag for monitoring; do not redefine primary in this review without a new freeze.

## Separation from offline K0 metrics

Offline K0 reports **projected** `progress_x` / pressure of the touch itself.  
Those are **not** estimates of `RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS`. Do not claim retention from counterfactual replay.

## Status

- Candidate ID preserved.
- Window 10 preserved.
- PRE_EXPERIMENT **not** written.
- Freeze deferred to a future confirmatory design task.
