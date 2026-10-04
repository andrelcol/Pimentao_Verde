# CompactFrontTriangleDryRun

Offline simulation of **compact front triangle** policies (carrier–u10–p9) before any movement implementation.

## Context

`OffensiveFormationAndRoleAudit` ranked **Policy A — Compact front triangle** as the top macro hypothesis. This dry-run validates whether virtual triangle slots are reachable, safe, and useful on a fresh HELIOS baseline corpus.

## Policies (virtual)

| ID | Description |
|----|-------------|
| A1 | Basic triangle: u10 half-space, p9 higher pin |
| A2 | u10 low support + p9 half-space pin |
| A3 | p9 central pin + u10 second-line |
| A4 | Center circulation triangle only |
| A5 | Wing progression triangle only |

## Run

After `FreshBaselineShapeCollect`:

```bash
python3 script/analyze_compact_front_triangle_dryrun.py \
  --batch-root /tmp/pv_debug/batch_runs/fresh_baseline_shape_collect_<timestamp> \
  --output /tmp/pv_debug/compact_front_triangle_dryrun.txt
```

Or automatically via `run_fresh_baseline_shape_collect.sh`.

## Go criteria (future behavior)

- corpus ≥ 250 possessions
- virtual useful triangle ≥ 15% possessions
- ≥ 30 possessions with reach T-10/T-8 plausible
- u10→p9 enters 8–14m band
- passability safe/marginal dominant
- trap/lost not dominant

## Verdicts

| Verdict | Meaning |
|---------|---------|
| PASS | Movement-only experiment plausible (log-only first) |
| MARGINAL | Try U10SecondLineRunnerDryRun |
| UNDERPOWERED | Corpus too small |
| FAIL | Triangle not replicable — revise macro strategy |

## Constraints

- No runtime behavior changes
- No JSON changes
- Does not modify pass generator / Chain / ShootGenerator
