# FinalApproachSetupTouchDryRun

Offline diagnosis of **small setup-touch** opportunities when the ball is already in the **17–30m** shooting approach zone (plus **30–35m** near-setup) on the clean HELIOS baseline corpus.

**No behavior, no new matches, no experimental flags.**

## Context

`P9FinalApproachCutInDryRun` concluded that p9 cut-in at 35–45m should be **discarded** (safety + generation + geometry). This dry-run tests the next hypothesis: when already close enough for ShootGenerator sweep (or nearly so), a small setup touch might improve shot geometry before the sweep.

## Corpus

| Item | Path |
|------|------|
| Batch root | `/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327` |
| 60 matches, 152 possessions | flags experimental `false` |

## References

- `/tmp/pv_debug/shoot_generation_opportunity_audit.txt`
- `/tmp/pv_debug/final_approach_entry_opportunity_audit.txt`
- `/tmp/pv_debug/p9_final_approach_cutin_dryrun.txt`
- `/tmp/pv_debug/half_space_route_opportunity_audit.txt`

## Cohort

Kickable cycles with `dist_to_goal` in:

- **Primary:** (17, 30] — setup zone
- **Secondary:** (30, 35] — near-setup

PlayOn, our carrier, offensive possession. Highlight events where ShootGenerator ran full sweep (`target_points_tested=25`).

Distance bands: `17-22`, `22-25`, `25-30`, `30-35`.

## Virtual policies (offline)

| Policy | Move |
|--------|------|
| A | 1.5m inward, no x advance |
| B | 2.5m inward |
| C | +1.5m x, 2m inward |
| D | +2m x, y unchanged |
| E | small lateral to open angle |
| F | hold (baseline) |

## Feature criteria

Recommend future sanity **only if**:

- ≥ 10 possessions with safe/marginal setup
- ≥ 20 safe/marginal events
- meaningful `setup_to_plausible_shot` or `setup_to_final_pass` volume
- lost/trap not dominant
- consistent angle/dist improvement
- not mostly `setup_to_blocked_shot`

Otherwise: discard setup touch, return to route ranking, or `WingToHalfSpaceProgressionAudit`.

## Run

```bash
python3 script/analyze_final_approach_setup_touch_dryrun.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327 \
  --output /tmp/pv_debug/final_approach_setup_touch_dryrun.txt
```

## Output

`/tmp/pv_debug/final_approach_setup_touch_dryrun.txt` — sections A–K.

## Constraints

- Do **not** implement behavior
- Do **not** run new matches or A/B
- Do **not** enable experimental flags
- Do **not** change Chain, pass generator, ShootGenerator, evaluator, movement
- Do **not** reopen: `P9ExplicitWingCutInDribbleCandidates`, `P9FinalApproachCutIn`, `P9HalfSpaceReceivePocket`, `U10HalfSpaceConnector`
