# WingToHalfSpaceProgressionAudit

Offline diagnosis of **u11/u7 wing progression** route replicability on an **extended clean HELIOS baseline corpus**.

**No behavior, no experimental flags, no A/B.**

## Context

Prior audits concluded:

- p9 cut-in, setup touch, U10HalfSpaceConnector, P9HalfSpaceReceivePocket: **discarded/paused**
- Best remaining route signal: `u11_u7_wing_progression` (n=8, danger 25%, dist≤30 25% in original 60-match corpus — high variance)

This audit expands the baseline corpus and re-evaluates the route with lower variance.

## Corpus extension (Part 0)

| Item | Value |
|------|-------|
| Original | `/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327` |
| Extension | `/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_<timestamp>/` |
| Opponent | HELIOS2025 |
| Duration | 120s/match |
| Initial | +60 valid matches |
| Extend | +20 blocks until poss≥300 OR u11_u7 n≥20 OR 140 total matches |
| Flags | UseSmartShoot=true, EnableGameAnalysisLog=true, all experimental **false** |

### Collection script

```bash
bash script/run_helios_baseline_wing_progression_ext.sh
```

### Disk & time estimates

| Resource | Estimate |
|----------|----------|
| Disk | ~45–60 MB/match → 80 matches ≈ 3.6–4.8 GB (check ≥5 GB free) |
| Build | ~3–5 min |
| Initial 60 matches | ~2.5 h (@ ~2.5 min/match incl. overhead) |
| Full extension (+80) | ~4–5 h total |
| Worst case (140 combined) | ~6 h |

## Audit

```bash
python3 script/analyze_wing_to_half_space_progression_audit.py \
  --original /tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327 \
  --extension /tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_<timestamp> \
  --output /tmp/pv_debug/wing_to_half_space_progression_audit.txt
```

## Parts

| Part | Content |
|------|---------|
| 0 | Corpus extension + validation |
| 1 | Route cohort `u11_u7_wing_progression` |
| 2 | Possession metrics (dist, lane, outcome, sweep) |
| 3 | Trajectory T-20…T-1 reconstruction |
| 4 | Missed opportunities / blockers |
| 5 | Virtual policies A–F (offline) |
| 6 | Comparison vs p9_wing, p9_hs, u10_hs, center |
| 7 | Feature criteria (n≥20, danger vs p9_wing, safe cov≥15%) |

## Virtual policies

| Policy | Description |
|--------|-------------|
| A | u11/u7 inward carry 2m + 1m x |
| B | diagonal half-space entry (+2.5m x, 3m inward) |
| C | pass to p9 half-space/center |
| D | pass to u10 central |
| E | recycle avoidance when alt exists |
| F | no viable (document HELIOS blocks) |

## Output

- `/tmp/pv_debug/wing_to_half_space_progression_audit.txt`
- Extension report: `<ext_batch>/wing_progression_ext_report.txt`
- Validation: `<ext_batch>/batch_validation_summary.json`

## Constraints

- Do **not** implement behavior
- Do **not** enable experimental flags
- Do **not** change Chain, pass generator, ShootGenerator, evaluator, movement
- Do **not** reopen discarded p9/U10 lines
