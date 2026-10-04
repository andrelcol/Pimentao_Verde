# P9FinalApproachCutInDryRun

Offline diagnosis of **p9 wing/half-space cut-in** opportunities in the **dist 35–45m** final-approach band on the clean HELIOS baseline corpus.

**No behavior, no new matches, no experimental flags.**

## Purpose

Follow-up to `FinalApproachEntryOpportunityAudit`, which found:

- 264 p9 cycles in wing/half-space at dist 35–45m
- Primary blockers: `dribble_generator_no_cutin`, `cutin_not_selected`, `no_cutin_generated`
- Policy A (p9 cut-in) had ~52.6% possession coverage in the prior audit

This dry-run asks whether that opportunity is **real, safe, and different** from the failed `P9ExplicitWingCutInDribbleCandidates` line.

## Corpus

| Item | Path |
|------|------|
| Batch root | `/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327` |
| 60 matches, 152 possessions | flags experimental `false` |

## References

- `/tmp/pv_debug/final_approach_entry_opportunity_audit.txt`
- `/tmp/pv_debug/shoot_generation_opportunity_audit.txt`
- `/tmp/pv_debug/half_space_route_opportunity_audit.txt`
- `/tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt`
- `docs/game_analysis/p9_wing_line_closure_report.md` (explicit cut-in closure)

## Cohort (Part 1)

- p9 carrier or kickable principal
- wing or half-space lane
- `dist_to_goal` in (35, 45]
- PlayOn, offensive possession, not defensive emergency

Lane bands: `wing_wide`, `wing_narrow`, `half_space`, `center`.

## Parts

| Part | Content |
|------|---------|
| 1 | Cohort + lane split + follow-up (dist≤35/30/25/22/17, trap, sweep) |
| 2 | Selected action classification (dribble wing/inward, pass, recycle, …) |
| 3 | Chain dribble candidates — inward generated/safe/score gap/blockers |
| 4 | Virtual policies **A1–A5** (offline geometry only) |
| 5 | Safety: safe / marginal / unsafe / impossible |
| 6 | ShootGenerator relation for virtual dist≤30 |
| 7 | Compare with `P9ExplicitWingCutInDribbleCandidates` |
| 8 | Per-possession opportunity grouping |
| 9 | Feature justification criteria |

## Virtual policies

| Policy | Move |
|--------|------|
| A1 | 2m inward, same x |
| A2 | +2m x, 2m inward |
| A3 | +3m x, 4m inward |
| A4 | target abs_y 14–18, max 5m |
| A5 | +4m x, 3m inward (skip if pressure increases) |

## Feature criteria (Part 9)

Recommend future sanity **only if**:

- safe or marginal coverage ≥ 15% of possessions
- ≥ 20 possessions with opportunity
- cut-in reduces `dist_to_goal` materially
- increases dist≤30/25 without raising lost/trap proxy
- not mostly `cutin_to_blocked_sweep`
- differentiated from old explicit cut-in failures

Otherwise: score diagnostic, dribble generator audit, discard, or `FinalApproachSetupTouchDryRun`.

## Run

```bash
python3 script/analyze_p9_final_approach_cutin_dryrun.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327 \
  --output /tmp/pv_debug/p9_final_approach_cutin_dryrun.txt
```

## Output

`/tmp/pv_debug/p9_final_approach_cutin_dryrun.txt` — sections A–J.

## Constraints

- Do **not** implement behavior
- Do **not** run new matches or A/B
- Do **not** enable experimental flags
- Do **not** change Chain, pass generator, ShootGenerator, evaluator, movement
- Do **not** reopen `P9ExplicitWingCutInDribbleCandidates`
