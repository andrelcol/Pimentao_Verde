# FinalApproachEntryOpportunityAudit

**Status:** offline diagnostic (no behavior changes)  
**Date:** 2026-07-02  
**Corpus:** HELIOS baseline clean — `helios_baseline_corpus_20260702_042327`  
**Script:** `script/analyze_final_approach_entry_opportunity_audit.py`  
**Output:** `/tmp/pv_debug/final_approach_entry_opportunity_audit.txt`

---

## Context

`ShootGenerationOpportunityAudit` established:

- `courses_pushed=0` is physical gating, not a logging bug
- 98.8% of kickable events are `self_distance > 30m` — sweep never runs
- When sweep runs (dist≤30m), all 25 targets blocked by opponent/goalie
- Chain has zero shoot candidates because container stays empty

**This audit asks:** where do possessions die before shooting zone, and which routes best approach dist≤30/17?

**Constraints:** no matches, no A/B, no flags, no Chain/pass/shoot/movement changes, no commits.

**References:**

- `/tmp/pv_debug/shoot_generation_opportunity_audit.txt`
- `/tmp/pv_debug/half_space_route_opportunity_audit.txt`

---

## Methodology

### Distance thresholds (possession funnel)

For each reconstructed possession, scan kicks + `offensive_progression_snapshot` cycles:

| Threshold | Meaning |
|-----------|---------|
| ≤35m | final approach band |
| ≤30m | ShootGenerator sweep eligible |
| ≤25m | inside penalty area proxy |
| ≤22m | close chance band |
| ≤17m | ActGen_Shoot max dist |

Track best cycle per threshold: carrier, lane, selected action, follow-up (kept/lost/trap).

### Routes compared

`center_circulation`, `p9_wing_carrier`, `p9_central_half_space`, `u10_central_half_space`, `u11_u7_wing_progression`, `pass_to_p9_wing`, `switch_recycle`, `other_unknown`

### Near-shot events (Part 3)

Kickable cycles with `dist_to_goal ≤ 35` joined with shoot summary, kick_decision, possession route.

Classification: `direct_shot_blocked`, `setup_touch_needed`, `cutin_needed`, `recycle_chosen`, `final_pass_needed`, `lost_under_pressure`, etc.

### Focus audits

| Part | Focus |
|------|-------|
| E | p9 dist 35–45 wing/half-space — inward dribble candidates, cut-in observed |
| F | `u11_u7_wing_progression` route possessions |
| G | `center_circulation` — sterile near 35 without reaching 25 |
| H | Setup touch 17–30m offline (inward/forward/diag/lateral/hold proxies) |

### Opportunity taxonomy (Part 8)

Possession death blockers: `too_far_before_sweep`, `wing_trap`, `center_recycle`, `pressure_lost`, `shot_blocked_when_close`, `near_miss_30_35`, etc.

### Policies A–F (offline)

| Policy | Trigger |
|--------|---------|
| A | p9 cut-in dry-run — p9 35–45 wing with plausible cut-in |
| B | u11/u7 wing-to-half-space progression |
| C | center final pass/dribble when near but sterile |
| D | setup touch 17–30m when proxy improves angle |
| E | shoot gate log margins when close but blocked |
| F | no feature — corpus/metrics revision |

---

## How to run

```bash
python3 script/analyze_final_approach_entry_opportunity_audit.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327 \
  --output /tmp/pv_debug/final_approach_entry_opportunity_audit.txt
```

---

## Report sections (A–L)

| Section | Content |
|---------|---------|
| A | Corpus |
| B | Approach funnel dist≤35/30/25/22/17 → sweep → courses → shoot |
| C | Route comparison |
| D | Near-shot events |
| E | p9 carry/cut-in half-space |
| F | u11/u7 progression |
| G | center circulation |
| H | setup touch 17–30m |
| I | Taxonomy |
| J | Policies A–F |
| K | Final diagnosis |
| L | Recommended next audit |

---

## Expected findings (baseline 152 poss)

| Finding | Implication |
|---------|-------------|
| ~95% never dist≤30 | Primary bottleneck is **route/entry**, not shoot thresholds |
| u11 route best dist30% | Small n — conditional `WingToHalfSpaceProgressionAudit` |
| p9 hs carry dangerous but rare | `P9FinalApproachCutInDryRun` if cut-in coverage sufficient |
| center high volume, low dist30 | `FinalApproachFromCenterAudit` only if near-sterile cohort large |
| 8 poss inside30, 0 courses | Secondary bottleneck = physical block when close |

---

## Related docs

- [shoot_generation_opportunity_audit.md](./shoot_generation_opportunity_audit.md)
- [half_space_route_opportunity_audit.md](./half_space_route_opportunity_audit.md)
