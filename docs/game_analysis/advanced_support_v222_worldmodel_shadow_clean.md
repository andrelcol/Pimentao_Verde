# advanced_support_v222_worldmodel_shadow_clean

**Verdict:** `BEHAVIORAL_DATA_INSUFFICIENT`

Stopping rule met after 5 valid blocks. Referee/lifecycle gates passed on every
arm. Causal effect **not** estimable: only 3/18 treated episodes matched
(caliper, no replacement; `min_adequate_pairs=10`), and all treated posterior
windows classified `H_NOT_OBSERVABLE` (analyzer outcome error `'key'` → funnel
zeros after SELECTED).

## Execution

| Item | Value |
|------|-------|
| Command | `PV_DEBUG_ARCHIVE_ROOT=$HOME/Desktop/pv_debug_archives PV_PORT_BASE=45500 PV_CLEAN_MANIFEST=…/PRE_EXPERIMENT_MANIFEST_V2.json PV_SERVER_NR_EXTRA_HALFS=0 PV_SERVER_PENALTY_SHOOT_OUTS=false PV_SERVER_GOLDEN_GOAL=false bash script/run_advanced_support_v222_worldmodel_shadow_clean_acquire.sh all` |
| Log | `/tmp/pv_clean_acquire_v2.log` |
| Manifest | `docs/…/PRE_EXPERIMENT_MANIFEST_V2.json` (`20260927_195509`) |
| Archive | `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v222_worldmodel_shadow_clean_20260927_195509/acquire` |
| Started | 2026-09-27T23:12:57-03:00 (tmux `pv-v222-clean-v2`) |
| Ended | 2026-09-28T01:23:33-03:00 |
| Wall time | **7836 s (~2.18 h)** |
| Exit | `0` / `STOPPING_RULE_MET` |
| Blocks accepted / rejected | **5 / 0** |
| Invalid blocks | none (no silent retry) |

## Frozen config (verified every match)

- `nr_extra_halfs=0`, `penalty_shoot_outs=false`, `golden_goal=false`
- exactly 2×`(start)`; referee present; both halves `play_on`; `time_over`
- `time_extended_observed=false` on all arms
- `force_play_on_count=0`; OOB play_on cycles=0
- F15 / V2.2.2 / thresholds unchanged; versioned flags remain **false**

## Stopping counts (final)

```json
{
  "treated_p9": 18,
  "shadow_p9": 64,
  "treated_matches": 3,
  "shadow_matches": 5,
  "valid_blocks": 5,
  "blocks_with_exposure": 5,
  "stopping_rule_met": true
}
```

Targets: treated≥15, shadow≥15, matches/group≥3, blocks_with_exposure≥3, max_blocks=15.

## Per-block summary

| Block | Ports C/E | sel P9 | applied P9 | exp events | restarts (ki/ck/gk) | parity | vcm | starts | time_ext | control assigns |
|------:|-----------|-------:|-----------:|-----------:|---------------------|--------|-----|-------:|----------|----------------:|
| 1 (pilot) | 45500/45600 | 3 | 0 | 1 | 14/2/3 | 1.0 | ✓/✓ | 2/2 | false | 0 |
| 2 | 45700/45800 | 9 | 8 | 25 | 12/0/2 | 1.0 | ✓/✓ | 2/2 | false | 0 |
| 3 | 45900/46000 | 33 | 0 | 1 | 11/6/4 | 1.0 | ✓/✓ | 2/2 | false | 0 |
| 4 | 46100/46200 | 17 | 5 | 9 | 15/3/1 | 1.0 | ✓/✓ | 2/2 | false | 0 |
| 5 | 46300/46400 | 2 | 5 | 13 | 17/1/2 | 1.0 | ✓/✓ | 2/2 | false | 0 |

Checkpoints: `…/checkpoints/block_{1..5}.json` (all ACCEPTED / PILOT_ACCEPTED).

## Parity (prospective WM dumps)

- n_events=153 (control_shadow 103, experiment_applied 50)
- generation / validation / selection / target / overall = **1.0** (`pass=true`)
- selected_count=105; no_valid=48; p9_selectable_count=85

## Matching / common support

| Metric | Value |
|--------|-------|
| Treated episodes | 18 |
| Control (shadow-selectable pool used) | 67 |
| Matched (no replacement, caliper 1.5) | **3** |
| Unmatched treated | 15 |
| Mean pair distance | 1.343 |
| `min_adequate_pairs` | 10 |
| Common support | **inadequate** for causal claim |

Concentration (treated by block): b2=8, b4=5, b5=5 (b1/b3 had 0 applied_p9).  
Control selectable by block: b1=6, b2=9, b3=33, b4=17, b5=2 — block 3 dominates control pool.

## Behavioral funnel (treated)

| Stage | Count |
|-------|------:|
| SELECTED | 18 |
| TARGET_USEFUL | 0 |
| REAL_OPTION_CREATED | 0 |
| OPTION_PERSISTED | 0 |
| PASS_TO_RUNNER | 0 |
| POSSESSION_PROGRESSED | 0 |
| OPTION_USED_AND_PROGRESSED | 0 |

Class counts: `H_NOT_OBSERVABLE` = 18 (100%).  
Every treated outcome record includes `error: "'key'"` — posterior option/pass
observability failed closed; no real options / passes / progressions measured.

No CIs reported (n_matched=3 ≪ 10; outcomes non-observable).

## Integrity

- V1 manifesto intact (`timestamp=20260927_182427`)
- Prior `…_182427` pilot / invalid_block_2 **not** mixed (pollution=0)
- Frozen code hashes OK at end of run
- Versioned flags false (`pimentao_verde.json`, `helios2025.json`)
- Runtime PIDs cleaned; no residual rcssserver/agents
- No commit

## Historical classification (unchanged)

| Archive / block | Status |
|-----------------|--------|
| `…_182427` block_1 | `VALID_PILOT_INFORMATIONAL_ONLY` (excluded) |
| `…_182427` invalid_block_2 | `INVALID_EXTRA_TIME_CONFIGURATION` (excluded) |
| This V2 acquire blocks 1–5 | confirmatory dataset candidates (behavior still insufficient) |

## Limitations

1. Blocks alternate control/experiment without shared seed — not causally paired.
2. Common support thin (3 matched pairs < `min_adequate_pairs=10`).
3. Treated outcomes all `H_NOT_OBSERVABLE` with analyzer `error="'key'"` — cannot
   score real option creation / persistence / progression.
4. Treated exposure concentrated in blocks 2/4/5; block 3 control-heavy selectable.
5. Geometric pass-lane outcomes ≠ SimplePassChecker.
6. No confidence intervals under insufficient matched observables.

## Artifacts

- `acquire/stopping_counts.json`
- `acquire/parity_details.json`
- `acquire/behavioral_summary.json`
- `acquire/behavior_out/{behavior_summary,parity_summary,matched_pairs,episode_dataset}.json`
- `checkpoints/block_{1..5}.{json,md}`
- `/tmp/pv_clean_acquire_v2.log`
- `/tmp/pv_clean_acquire_v2_git_status_start.txt` (pre-run porcelain snapshot)

## Finalization

- Archive preserved intact under `…_20260927_195509`
- Flags versioned false
- Environment clean
- **No commit**
