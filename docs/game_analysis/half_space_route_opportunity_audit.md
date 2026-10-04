# HalfSpaceRouteOpportunityAudit

**Status:** offline diagnostic (no behavior changes)  
**Date:** 2026-07-02  
**Corpus:** HELIOS baseline clean — `helios_baseline_corpus_20260702_042327`  
**Script:** `script/analyze_half_space_route_opportunity_audit.py`  
**Output:** `/tmp/pv_debug/half_space_route_opportunity_audit.txt`

---

## Context

After closing the p9 wing support line and discarding `U10HalfSpaceConnector` (cohort n=4, policies B/C=0), this audit asks whether **half-space/central routes are replicably promising** on a clean 60-match / 152-possession baseline — and which future intervention (if any) has the best evidence.

**Prior conclusions retained:**

| Item | Status |
|------|--------|
| `U10HalfSpaceConnector` | **Discarded** — u10 appears as rare receiver, not replicable connector |
| `P9HalfSpaceReceivePocket` V1/V1.1 | **Paused** — triggers without real pocket |
| Half-space lane signal | **Promising but low n** — 15% dangerous vs wing 8.6% (dominant lane) |

**Constraints:** no new matches, no A/B, no flag activation, no Chain/pass/shoot/evaluator/movement changes, no commits.

**Reference artifacts:**

- `/tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt`
- `/tmp/pv_debug/u10_half_space_connector_route_dryrun_rerun.txt`
- `docs/game_analysis/p9_wing_line_closure_report.md`

---

## Methodology

### Corpus

| Field | Value |
|-------|-------|
| Batch root | `/tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327` |
| Valid matches | 60 |
| Possessions | 152 |
| Flags | all experimental `false`, `UseSmartShoot=true`, `EnableGameAnalysisLog=true` |

### Half-space cohort (Part 1)

A possession enters the cohort if **any** of:

1. Kick/ball/receiver in `half_space` lane (|y| 10–20m)
2. Route `p9_central_half_space` or `u10_central_half_space`
3. `u11_u7_wing_progression` ending with `min_abs_y < 20`
4. `final_third` with `min_abs_y < 20`

**Outcome classes** (same as AttackRoute audit):

| Class | Criteria |
|-------|----------|
| dangerous | inside30, shoot, `courses_pushed > 0`, or `target_points_tested ≥ 20` |
| productive | final_third progressive, no trap |
| sterile | wing trap/stagnant dominant |
| bad | quick loss |

### Recipe taxonomy (Part 2)

| Code | Label | Definition |
|------|-------|------------|
| A | `p9_half_space_receive` | Pass to p9 in half-space/center |
| B | `p9_carry_cutin_half_space` | p9 dribble/carry into half-space (incl. wing→hs cut-in) |
| C | `u10_central_half_space` | u10 carrier/receiver/passer in central band |
| D | `u11_u7_progression_half_space` | u7/u11 progression connecting to half-space |
| E | `center_circulation_entry` | Center circulation before half-space entry |
| F | `transition_turnover` | Short transition / turnover origin |

Lookbacks: T-20, T-15, T-10, T-5, T-3, T-1 (ball/carrier/p9/u10/u7/u11 lanes, u10→p9).

### Missed opportunities (Part 3)

In **sterile/bad** possessions, scan kick cycles where:

- Selected lane is wing or center
- Chain `top_candidates` had half-space alternative, or p9 half-space pass candidate
- Player positioned in half-space was available

Loss reasons: `pass_not_generated`, `half_space_unsafe`, `score_wing_beats_half_space`, `dribble_generator_no_cutin`, `no_half_space_shape`, `receiver_long_marked`, `unknown`.

Also reports p9 wing-carrier zone misses (from `HalfSpaceAttackRouteDesignDryRun` cohort).

### Route comparison (Part 4)

Routes: `p9_wing_carrier`, `pass_to_p9_wing`, `p9_central_half_space`, `u10_central_half_space`, `u11_u7_wing_progression`, `center_circulation`, `switch_recycle`.

Metrics: volume, danger/productive/sterile/bad rates, lost/trap, inside30, courses, avg min_abs_y, max_x.

### Shape comparison (Part 5)

Dangerous vs sterile half-space cohort at T-5: p9/u10 lanes, u10→p9, u10→ball, u8 height, pressure proxy.

### Shoot/final approach (Part 6)

Audit `shoot_generator_summary` for inside30, `courses_pushed`, `target_points_tested ≥ 20`; correlate with origin route/lane.

### Offline policies (Part 7)

| Policy | Intent |
|--------|--------|
| A | Amplify p9 half-space route when safe candidate exists |
| B | Amplify u10 central/half-space route |
| C | Support u11/u7 progression into half-space |
| D | Center circulation → final approach |
| E | Avoid `pass_to_p9_wing` only when safe hs alt exists |
| F | Shoot/final approach first (global bottleneck) |

Coverage = % possessions or events where policy would apply; danger_proxy = historical danger rate in that slice.

---

## How to run

```bash
python3 script/analyze_half_space_route_opportunity_audit.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327 \
  --output /tmp/pv_debug/half_space_route_opportunity_audit.txt
```

---

## Report sections (A–L)

| Section | Content |
|---------|---------|
| A | Batch root, matches, possessions, refs |
| B | Route/lane summary |
| C | Half-space cohort detail |
| D | Real recipes (dangerous possessions + lookbacks) |
| E | Missed opportunities |
| F | Route comparison + interpretive answers |
| G | Shape dangerous vs sterile |
| H | Shoot/final approach |
| I | Policies A–F |
| J | Ranking (route, recipe, axis, lane, policy, discard) |
| K | Final diagnosis |
| L | Recommended next step (audit only, no implementation) |

---

## Decision framework (K/L)

| Condition | Recommendation |
|-----------|----------------|
| p9 hs opportunities + safe gen coverage ≥15% | Generation audit or movement-only narrower lane — **not** pocket V1.2 |
| u10 route n≥5, danger ≥12% | Reconsider u10 as finisher/carrier route, not connector |
| u11/u7 progression danger ≥15%, n≥5 | Open `WingToHalfSpaceProgressionAudit` |
| center circulation sterile ≥70%, n≥30 | Open `FinalApproachFromCenterAudit` |
| courses_pushed=0 on >95% possessions | Open `ShootGenerationOpportunityAudit` |
| None of above | Larger corpus or refined metrics |

**Default expectation on 152-poss baseline:** shoot/final approach bottleneck dominates; half-space shows danger signal but insufficient volume for movement feature justification.

---

## Related docs

- [attack_route_and_shape_selection_audit.md](./attack_route_and_shape_selection_audit.md)
- [half_space_attack_route_design_dryrun.md](./half_space_attack_route_design_dryrun.md)
- [u10_half_space_connector_route_dryrun.md](./u10_half_space_connector_route_dryrun.md)
- [p9_wing_line_closure_report.md](./p9_wing_line_closure_report.md)
