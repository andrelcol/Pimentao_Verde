# PassGenerationInsideOptionAudit

Offline diagnosis of **why inside/forward passes are not generated** when offensive shape audits suggest opportunity exists.

**No behavior, no new matches, no experimental flags.**

## Context

`OffensiveShapeRootCauseAudit` found:

- Wing progression: `pass_not_generated = 63/63`
- P9 wing: `no_inside_option = 1608`, 1292 isolated events
- Center circulation: 837 recycle vs 8 vertical passes
- Policy E (forward option proxy): 19 possessions (7.3%) — mostly unverified

This audit determines whether the gap is **shape**, **pass generator**, **StrictCheck**, or **score/selection**.

## Corpus

`/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129`

- 89 match folders, 260 possessions
- Clean baseline, all experimental `false`

## References

- `/tmp/pv_debug/offensive_shape_root_cause_audit.txt`
- Prior audit outputs in `/tmp/pv_debug/`
- `docs/game_analysis/*.md`

## Cohorts

| Cohort | Description |
|--------|-------------|
| A | u11/u7 wing progression, offensive wing |
| B | p9 carrier wing/half-space |
| C | center circulation recycle/lateral |
| D | Policy E possessions (forward proxy from shape audit) |

## Parts

| Part | Content |
|------|---------|
| B | Pass pipeline map (StrictCheckPass → Chain top-k) |
| C | Cohort event counts |
| D | Real inside option vs proxy false positive |
| E | Generation classification |
| F | Selection/score (only if safe inside generated) |
| G | By route |
| H | By receiver |
| I | Blocker ranking |
| J–K | Diagnosis + next step |

## Run

```bash
python3 script/analyze_pass_generation_inside_option_audit.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129 \
  --output /tmp/pv_debug/pass_generation_inside_option_audit.txt
```

## Output

`/tmp/pv_debug/pass_generation_inside_option_audit.txt`

## Constraints

- Do **not** implement behavior
- Do **not** change Chain, pass generator, ShootGenerator, evaluator, movement
- Do **not** reopen discarded micro-features
