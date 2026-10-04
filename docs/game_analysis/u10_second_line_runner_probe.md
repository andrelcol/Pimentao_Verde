# U10SecondLineRunnerProbe

Log-only runtime probe for **u10 second-line runner** policies B2/B4. No movement, no behavior changes.

## Context

`U10SecondLineRunnerDryRun` verdict: **MARGINAL**. B2/B4 show good reach/timing offline; B5 center recycle excluded (80% trap). This probe validates gates on real matches.

## Setting

```json
"GameAnalysis": {
  "EnableGameAnalysisLog": true,
  "EnableU10SecondLineRunnerProbe": true
}
```

Production default: `EnableU10SecondLineRunnerProbe: false`

## Policies logged

| ID | Slot | Notes |
|----|------|-------|
| B2 | half-space second-line | x+2, \|y\|≈13 |
| B4 | diagonal arrival | x+4.5, pull toward center |
| — | B5 excluded | `excluded_policy=B5_center_recycle_high_trap` in center recycle |

## Run smoke (5×120s)

```bash
./script/run_u10_second_line_runner_probe_smoke.sh
```

## Run collect (30×120s, 2 jobs)

```bash
./script/run_u10_second_line_runner_probe_collect.sh
```

## Analyze

```bash
python3 script/analyze_u10_second_line_runner_probe.py \
  --batch-root /tmp/pv_debug/batch_runs/u10_second_line_runner_probe_collect_<timestamp> \
  --output /tmp/pv_debug/u10_second_line_runner_probe.txt
```

## Go criteria

- ≥15–20 possessions with `would_log_candidate`
- B2/B4 not dominated by `trap_context`
- reach T10/T8 volume real
- mark real acceptable; path_blocked low

## Constraints

- No movement / formation / Chain / pass / shoot changes
- JSON production flags remain false unless env override during collection
