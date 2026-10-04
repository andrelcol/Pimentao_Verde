# ShootGenerationOpportunityAudit

**Status:** offline diagnostic (no behavior changes)  
**Date:** 2026-07-02  
**Corpus:** HELIOS baseline clean — `helios_baseline_corpus_20260702_042327`  
**Script:** `script/analyze_shoot_generation_opportunity_audit.py`  
**Output:** `/tmp/pv_debug/shoot_generation_opportunity_audit.txt`

---

## Context

`HalfSpaceRouteOpportunityAudit` found half-space routes with better danger rates than wing, but **zero possessions** with `courses_pushed > 0` and **zero** selected shoots. This audit explains why `ShootGenerator` tests target points but never pushes courses.

**Prior conclusion:** do not implement movement features until shoot/final-approach bottleneck is understood.

**Constraints:** no new matches, no A/B, no flag activation, no Chain/pass/shoot/evaluator/movement changes, no commits.

**References:**

- `/tmp/pv_debug/half_space_route_opportunity_audit.txt`
- `/tmp/pv_debug/attack_route_and_shape_selection_audit_rerun.txt`

---

## Key finding (baseline 60 matches)

| Metric | Value |
|--------|-------|
| Kickable `shoot_generator_summary` | ~83k (deduped per match/cycle/unum) |
| `courses_pushed > 0` | **0** |
| `target_points_tested = 25` | 859 (full goal-mouth sweep) |
| Early `gate_failed=self_distance` (>30m) | ~99% of kickable events |
| `do_shoot_success` | **0** |
| Chain `shoot_candidate_count > 0` | **0** |

**Verdict:** `courses_pushed=0` is **not a logging bug**. When within 30m, ShootGenerator runs all 25 target points (`DIST_DIVS=25`); every target is rejected by **opponent reach** (~85%) or **goalie precheck** (~15%). `target_points_tested=25` is a fixed sweep counter, not a quality proxy.

---

## Code map (Part 1)

### ShootGenerator (`shoot_generator.cpp`)

| Stage | Behavior |
|-------|----------|
| Early exit | `not_kickable_intercept`, `game_mode`, **`over_distance`** if self > 30m from attack goal |
| Target sweep | 25 points along goal mouth → `target_points_tested = 25` |
| Per target | `createShoot()` → goalie precheck, opponent reach, speed search |
| Output | `courses_pushed = M_courses.size()` |

### Logging (`game_analysis_shoot_log.cpp`)

- `shoot_generator_summary` on kickable cycles
- `gate_failed`: `self_distance` maps `over_distance` early exit
- `empty_reason`: `all_rejected_by_opponent`, `all_rejected_by_goalie`, etc.
- `target_block_details`: per-target blocker when t25 + courses=0

### Chain integration (`bhv_chain_action.cpp`)

- Shoot candidates only if graph contains Shoot actions (requires non-empty `ShootGenerator` container)
- `chain_shoot_absence_reason`:
  - `actgen_dist_beyond_17m` if dist > 17m
  - `actgen_open_angle_zero` if `can_shoot_from` returns 0
  - `actgen_ok_but_missing_in_graph` otherwise

### SmartShoot / StrictCheckShoot

- `Bhv_StrictCheckShoot`: returns false if `courses(wm).empty()`
- `Bhv_SmartShoot`: `UseSmartShoot=true` → evaluator; falls back to strict
- `do_shoot_all_failed` when no valid course to execute

---

## Methodology

### Event cohorts

1. All kickable `shoot_generator_summary` (deduped)
2. **t25 cohort:** `target_points_tested=25` and `gate_failed=none` (ran full sweep)
3. **inside30:** `self_dist_to_goal ≤ 30`
4. Dangerous possessions from progression/kick reconstruction

### Blocker taxonomy

| Class | Source |
|-------|--------|
| `too_far` | `gate_failed=self_distance` |
| `opponent_blocks` | `empty_reason=all_rejected_by_opponent` or target detail |
| `goalie_blocks` | goalie precheck / blocker_is_goalie |
| `bad_angle_geometry` | inner_failed dominant |
| `game_mode` | stopped play |

### Geometry proxy (offline)

| Class | Rule |
|-------|------|
| `direct_shot_plausible` | courses > 0 |
| `setup_touch_needed` | dist 17–30m or low angle proxy |
| `pass_before_shot_needed` | inside sweep but all blocked, dist > 20m |
| `no_shot_realistic` | >30m or no sweep |

### Offline policies A–F

| Policy | Intent |
|--------|--------|
| A | Logging/bug — verify instrumentation |
| B | Gate diagnostic — opponent/goalie breakdown |
| C | Second-step setup touch |
| D | Final approach route (reach ≤30m) |
| E | Score/selection when shoot exists |
| F | target_points not real opportunity proxy |

---

## How to run

```bash
python3 script/analyze_shoot_generation_opportunity_audit.py \
  --batch-root /tmp/pv_debug/batch_runs/helios_baseline_corpus_20260702_042327 \
  --output /tmp/pv_debug/shoot_generation_opportunity_audit.txt
```

---

## Report sections (A–L)

| Section | Content |
|---------|---------|
| A | Corpus stats |
| B | Code paths + Part 1 answers |
| C | target_points vs courses funnel |
| D | Gate reasons by player/lane/route |
| E | inside30 / dangerous possessions |
| F | Per-player breakdown |
| G | Per-route breakdown |
| H | Geometry proxy classes |
| I | Policies A–F |
| J | Ranking (bug vs gate vs route vs setup) |
| K | Final diagnosis |
| L | Recommended next step |

---

## Decision framework

| Finding | Next step |
|---------|-----------|
| Not logging bug | Do **not** patch ShootGenerator thresholds yet |
| Opponent/goalie blocks all t25 | Optional **log-only** gate margin histogram |
| 99% never reach 30m | **FinalApproachFromCenterAudit** / half-space cut-in route |
| dist 17–30 + no Chain shoot | **FinalApproachSetupTouchDryRun** (offline) |
| Zero Chain shoot candidates | **No** score diagnostic until courses exist |

---

## Related docs

- [half_space_route_opportunity_audit.md](./half_space_route_opportunity_audit.md)
- [attack_route_and_shape_selection_audit.md](./attack_route_and_shape_selection_audit.md)
