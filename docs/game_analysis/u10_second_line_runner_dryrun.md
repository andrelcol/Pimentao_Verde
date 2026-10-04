# U10SecondLineRunnerDryRun

Offline simulation of **u10 as dynamic second-line runner** (Policies B1–B5) on the fresh HELIOS baseline corpus.

## Context

`CompactFrontTriangleDryRun` rated Policy A as **MARGINAL** (virtual geometry OK, trap_risk high, mark proxy inflated). This dry-run tests whether u10 works better as a **timed second-line runner** rather than a static connector near p9.

## Hypothesis

- u10 should arrive at T-15/T-10/T-8 as second line in:
  - center recycle
  - wing progression
  - p9 wing/half-space carrier
  - final-third entry
- A3 (p9 central + u10 second-line) failed in triangle dry-run; this separates **dynamic runner timing** from static pin geometry.

## Policies (virtual u10 slots)

| ID | Description | Cohort gate |
|----|-------------|-------------|
| B1 | Central trailing support (x≈ball, \|y\| 4–10m) | all |
| B2 | Half-space second-line (x+0–4, \|y\| 10–16m) | all |
| B3 | Late runner behind p9 | p9 carrier, wing progression |
| B4 | Diagonal arrival toward center | all |
| B5 | Center recycle breakout | center recycle only |
| B6 | No viable runner | fallback |

## Run

```bash
python3 script/analyze_u10_second_line_runner_dryrun.py \
  --batch-root /tmp/pv_debug/batch_runs/fresh_baseline_shape_collect_20260704_031158 \
  --output /tmp/pv_debug/u10_second_line_runner_dryrun.txt
```

Uses the same batch as `FreshBaselineShapeCollect` — **no new matches**.

## Safety / mark handling

Unlike CompactFrontTriangle (default mark=999 → inflated safe), this dry-run:

- Uses **real** `nearest_opponent_dist` from support snapshots / player_10 logs when available
- Labels missing mark as **`unknown_mark`** (not safe)

## Go criteria (future log-only)

- corpus ≥ 250 possessions
- policy covers ≥ 15% possessions
- ≥ 30 possessions with reach T-10/T-8
- mark/passability not majority unknown
- trap risk not dominant
- improves inside/triangle in real volume

## Verdicts

| Verdict | Meaning |
|---------|---------|
| PASS | Log-only runner subpolicy justified |
| MARGINAL | Instrument mark/passability before behavior |
| UNDERPOWERED | Corpus too small |
| FAIL | Discard u10 runner hypothesis |

## Constraints

- No runtime behavior changes
- No JSON changes
- Does not modify Chain / pass generator / ShootGenerator / movement
