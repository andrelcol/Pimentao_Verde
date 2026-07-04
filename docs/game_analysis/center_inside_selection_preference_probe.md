# CenterInsideSelectionPreference — probe, sanity, and A/B

Gated **center inside selection preference**: when center circulation would recycle/lateral, prefer an existing safe inside pass from the Chain first-step pool. Default **off** (`UseCenterInsideSelectionPreference=false`).

## Motivation

- Center circulation / recycle was often **sterile** despite viable inside options in the pool.
- Offline and probe data showed **inside safe not selected** at relevant volume (rank median 1.0, no marked receivers).

## Log type

`center_inside_selection_preference_probe` in `player_*_decision.jsonl`

## Gates (all required for `would_override=true`)

- center circulation (carrier lane center/half-space)
- selected action recycle-like (backward/lateral/hold/dribble/sterile pass)
- inside safe pass candidate exists in Chain first-step pool
- inside quality `forward_inside_marginal` or better
- inside rank ≤ 3
- score gap (selected − inside) ≤ 8
- receiver ∈ {7,8,9,10,11}
- no shoot/final-approach priority (dist≤30 + shoot candidate)

## Settings (default false)

```json
"UseCenterInsideSelectionPreference": false,
"CenterInsideSelectionPreferenceScoreMargin": 8.0,
"CenterInsideSelectionPreferenceMaxInsideRank": 3
```

Probe logs when `EnableGameAnalysisLog` is true. Behavior applies only when `UseCenterInsideSelectionPreference` is true at runtime.

## Safety

- Does **not** create new candidates
- Does **not** relax StrictCheckPass or pass generator
- Does **not** change global Chain evaluator or ShootGenerator
- Does **not** change movement/formation
- Does **not** override shoot/clear/emergency
- Only replaces front of chain with an **existing** inside candidate when gates pass

## Evidence summary

### Probe (log-only)

| Item | Result |
|------|--------|
| Matches | 60/60 |
| Probe events | 1485 |
| `would_override` possessions | 32 |
| Rank median | 1.0 |
| Marked receivers | 0 |

### Sanity (behavior ON)

| Item | Result |
|------|--------|
| Matches | 60/60 |
| `override_applied` | 25 |
| Verdict | PASS |
| Center recycle Δ vs probe | −149 |
| Center sterile Δ | −6.06 pp |
| Lost/trap | neutral |

### A/B confirm (A=log-only, B=behavior)

| Item | Original 20+20 | Extended 60+60 |
|------|----------------|----------------|
| Valid/arm | 20 | 60 |
| `override_applied` (B) | 4 | 24 |
| Verdict | UNDERPOWERED | **PASS** |
| `behavioral_conclusion` | False | True |

Key aggregate deltas (B − A): center_recycle −141, final_third +5, productive +6 pp, lost −2.5 pp, trap/stagnant neutral.

Full closure: [center_inside_selection_preference_closure_report.md](center_inside_selection_preference_closure_report.md)

## Analyze

```bash
# Probe
python3 script/analyze_center_inside_selection_preference_probe.py \
  --batch-root /tmp/pv_debug/batch_runs/<batch>

# Sanity
python3 script/analyze_center_inside_selection_preference_sanity.py \
  --batch-root /tmp/pv_debug/batch_runs/<sanity> \
  --baseline /tmp/pv_debug/batch_runs/<probe>

# A/B (verdicts: FAIL_INFRA, UNDERPOWERED, MARGINAL_LOW_VOLUME, PASS, FAIL_BEHAVIOR)
python3 script/analyze_center_inside_selection_preference_ab_confirm.py \
  --batch-root /tmp/pv_debug/batch_runs/<ab_batch>
```

## Runners

| Script | Purpose |
|--------|---------|
| `run_center_inside_selection_preference_probe_collect.sh` | Log-only batch |
| `run_center_inside_selection_preference_sanity.sh` | Behavior ON sanity |
| `run_center_inside_selection_preference_ab_confirm.sh` | Parallel A/B confirm |
| `run_center_inside_selection_preference_ab_extend_until_volume.sh` | Extend until override_applied ≥ 20 |

All runners restore `UseCenterInsideSelectionPreference=false` on exit.

## Tests

```bash
python3 script/test_center_inside_selection_preference_sanity_metrics.py -v
```

Requires sanity batch at `/tmp/pv_debug/batch_runs/center_inside_selection_preference_sanity_20260703_094327` (skipped if absent).

## Next steps (future)

- Larger evaluator when disk/time allows
- Keep default **false** until operational sign-off
- Gate tuning only after sustained volume ≥20 overrides — **not** in current commit scope
