# OffensiveShapeRootCauseAudit

Structural root-cause diagnosis consolidating recent HELIOS baseline audits. Identifies whether the attack fails due to **offensive shape**, **support geometry**, **pass generation**, or **physical shot blockers**.

**No behavior, no new matches, no experimental flags.**

## Context

After discarding/pausing micro-features (p9 cut-in, setup touch, U10 connector, P9 pocket, wing progression behavior), the remaining question is **why possession does not convert to final approach / shot**.

## Corpus

Primary: `/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129`

- 50 valid matches, 148 possessions
- Clean baseline, all experimental flags `false`

Additional baseline batches are merged only if they pass validation (runtime_settings, cycle_snapshot, decision logs).

## References

- `/tmp/pv_debug/wing_to_half_space_progression_audit.txt`
- Prior audit outputs (if present on disk)
- `docs/game_analysis/*.md`

## Parts

| Part | Content |
|------|---------|
| A | Data analyzed |
| B | Prior audit closure table |
| C | Global offensive funnel |
| D | Shape snapshots (start, max_x, min_dist, fail T-10/T-5) |
| E | Dangerous vs sterile shape comparison |
| F | Wing progression root cause |
| G | P9 wing/half-space root cause |
| H | Center circulation root cause |
| I | Virtual macro shape policies A–F |
| J | Next-front ranking |
| K | Final diagnosis |
| L | Recommended next step |

## Run

```bash
python3 script/analyze_offensive_shape_root_cause_audit.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129 \
  --output /tmp/pv_debug/offensive_shape_root_cause_audit.txt
```

## Output

`/tmp/pv_debug/offensive_shape_root_cause_audit.txt`

## Constraints

- Do **not** implement behavior
- Do **not** run new matches or A/B
- Do **not** change Chain, pass generator, ShootGenerator, evaluator, movement
- Do **not** reopen discarded lines (p9 cut-in, setup touch, U10 connector, P9 pocket)
