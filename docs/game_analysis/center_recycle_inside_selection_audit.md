# CenterRecycleInsideSelectionAudit

Offline diagnosis of why **center recycle/lateral/hold** wins over **safe inside/forward** Chain candidates — without changing pass generator, Chain, or movement.

## Context

`PassGenerationInsideOptionAudit` found center circulation volume with inside options but recycle selected:

- ~987–1027 center recycle events
- 537+ real_inside geometrically
- 676 inside in Chain top-5
- 293–301 safe inside
- 176–182 `selected_other_higher_score`

`WingProgressionCentralSupportDryRun` concluded wing central support is **not replicable** — this audit pivots to **center recycle selection**.

## Corpus

`/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129`

## Cohort

`center_circulation` possessions where:

- carrier lane is center or half-space
- Chain has ≥1 inside/forward candidate in `top_candidates`
- selected action is recycle-like: backward/lateral pass, hold, dribble, or forward pass without progress

## Questions

1. Are safe inside candidates progressive or merely safe?
2. Does recycle win by score, safety, possession bias, or risk penalty?
3. Why does inside lose — low score, bad receiver, no follow-up?
4. Would inside improve final_third / dist≤35/30?
5. Is there real recycle selection bias?
6. Is a local preference feature justified or is shape still the blocker?

## Policies (offline only)

| Policy | Gate |
|--------|------|
| A | local inside preference: safe forward inside + sterile recycle + moderate gap |
| B | center-to-half-space safe only |
| C | avoid sterile recycle when safe inside exists |
| D | receiver-specific (u10/u8/p9) |
| E | no score issue — inside safe but sterile |
| F | need shape first — no follow-up |

## Feature criteria

Recommend local sanity **only if**:

- ≥30 possessions with safe inside not selected
- ≥15% of those possessions improve attack state (contrafactual proxy)
- score gap small/moderate (median ≤ 8)
- Policy A coverage ≥10 possessions

## Run

```bash
python3 script/analyze_center_recycle_inside_selection_audit.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129 \
  --output /tmp/pv_debug/center_recycle_inside_selection_audit.txt
```

## Output

`/tmp/pv_debug/center_recycle_inside_selection_audit.txt`

## Constraints

- No behavior, no new matches, no experimental flags
- No Chain / pass generator / ShootGenerator / movement / evaluator changes
- No commits
