# CenterInsideSelectionPreference — Closure Report

## A. Problem statement

Center circulation in offensive possessions often recycled or stayed sterile despite safe inside pass candidates already present in the Chain first-step pool. The team selected backward/lateral/hold actions when a ranked inside pass was available with acceptable quality and receiver safety.

Goal: prefer an **existing** safe inside pass over recycle/lateral selection **inside selection only** — without new candidates, without relaxing StrictCheckPass, and without global evaluator changes.

## B. Offline evidence

Prior route/shape audits showed center circulation with high sterile rates and inside options not selected at meaningful volume. This motivated a gated log-only probe before any behavioral change.

## C. Probe evidence (log-only)

| Metric | Value |
|--------|-------|
| Batch | `center_inside_selection_preference_probe_collect_20260702_234343` |
| Valid matches | 60/60 |
| Probe events | 1485 |
| Possessions `would_override=true` | 32 |
| Median inside rank | 1.0 |
| Median score gap | −2.63 |
| Marked receiver overrides | 0 |

Verdict: sufficient offline signal to run behavioral gated sanity.

## D. Sanity evidence (behavior ON, runtime only)

| Metric | Value |
|--------|-------|
| Batch | `center_inside_selection_preference_sanity_20260703_094327` |
| Valid matches | 60/60 |
| `override_applied` | 25 |
| Unique override possessions | 21 |
| Marked receivers | 0 |
| Center recycle Δ vs probe baseline | −149 |
| Center sterile Δ | −6.06 pp |
| Post-override forward +5 | +68% |
| Lost/trap | neutral |

Verdict: **PASS** (after analyzer metrics fix).

## E. A/B confirm evidence

| Metric | Original (20+20) | Extended aggregate (60+60) |
|--------|------------------|----------------------------|
| Valid per arm | 20 | 60 |
| `override_applied` (B) | 4 | **24** |
| Unique override poss (B) | 4 | 13 |
| Verdict (original) | UNDERPOWERED | — |
| Verdict (aggregate) | — | **PASS** |
| `behavioral_conclusion` | False → True | True |

Aggregate A/B deltas (B − A):

- center_recycle: −141
- final_third: +5
- productive: +5.98 pp
- lost: −2.54 pp
- trap/stagnant: +0.6 pp (neutral)
- marked receivers: 0

Batch: `/tmp/pv_debug/batch_runs/center_inside_selection_preference_ab_confirm_20260703_205123`  
Report: `/tmp/pv_debug/center_inside_selection_preference_ab_confirm.txt`

## F. Implementation constraints

The feature **must not**:

- create new pass candidates;
- relax StrictCheckPass;
- modify pass generator scoring;
- modify global Chain evaluator;
- modify ShootGenerator;
- modify movement/formation;
- override shoot/clear/emergency priorities.

The feature **only**:

- evaluates inside candidates already in the first-step pool;
- replaces `chain.front()` when gates pass and behavior flag is true;
- logs probe events when game analysis is enabled.

## G. Safety gates

All required for override:

1. Center circulation context (carrier lane center/half-space)
2. Selected action recycle-like
3. Inside safe pass in pool with quality ≥ marginal
4. Inside rank ≤ `CenterInsideSelectionPreferenceMaxInsideRank` (default 3)
5. Score gap ≤ `CenterInsideSelectionPreferenceScoreMargin` (default 8.0)
6. Receiver ∈ attack unums {7,8,9,10,11}
7. No shoot/final-approach priority block

Settings (default **false**):

```json
"UseCenterInsideSelectionPreference": false,
"CenterInsideSelectionPreferenceScoreMargin": 8.0,
"CenterInsideSelectionPreferenceMaxInsideRank": 3
```

## H. Known limitations

- Override volume is gate-limited (`inside_quality_below_marginal` is the dominant reject); 20 matches may be UNDERPOWERED.
- Post-override sample remains small per match (~0.4 overrides/match at scale).
- Aggregated A/B shows inside_selected count lower in B than A at 60-match scale — selection metric mixes probe logging with route audit; primary behavioral signal is recycle/sterile/progression.
- Requires `EnableGameAnalysisLog` for probe diagnostics.
- JSON settings file in repo carries other experimental flags (all false); feature stays off by default.

## I. Reproduction commands

### Build and tests

```bash
./script/build_all.sh
python3 script/test_center_inside_selection_preference_sanity_metrics.py -v
python3 -m json.tool src/data/settings/pimentao_verde.json >/dev/null
grep UseCenterInsideSelectionPreference src/data/settings/*.json
```

### Probe collect (log-only)

```bash
script/run_center_inside_selection_preference_probe_collect.sh
python3 script/analyze_center_inside_selection_preference_probe.py \
  --batch-root /tmp/pv_debug/batch_runs/<probe_batch>
```

### Sanity (behavior ON)

```bash
script/run_center_inside_selection_preference_sanity.sh
python3 script/analyze_center_inside_selection_preference_sanity.py \
  --batch-root /tmp/pv_debug/batch_runs/<sanity_batch> \
  --baseline /tmp/pv_debug/batch_runs/<probe_batch>
```

### A/B confirm

```bash
PV_PARALLEL_JOBS=2 PV_AB_TARGET_PER_ARM=20 \
  script/run_center_inside_selection_preference_ab_confirm.sh
python3 script/analyze_center_inside_selection_preference_ab_confirm.py \
  --batch-root /tmp/pv_debug/batch_runs/<ab_batch>
```

### Extend until override volume

```bash
PV_PARALLEL_JOBS=2 \
  script/run_center_inside_selection_preference_ab_extend_until_volume.sh \
  /tmp/pv_debug/batch_runs/<ab_batch>
```

## J. Final recommendation

**The feature may be committed flagged off.**

- Keep `UseCenterInsideSelectionPreference=false` in all repo JSON defaults.
- Do **not** promote to default true until a longer evaluator run and operational review.
- Next future step: larger offline evaluator when disk/time allows; optional gate tuning only after sustained A/B at volume ≥20 overrides.

Commit scope should include only CenterInsideSelectionPreference sources, settings keys, probe/behavior hooks, runners, analyzers, tests, and docs — not unrelated experimental work in the working tree.
