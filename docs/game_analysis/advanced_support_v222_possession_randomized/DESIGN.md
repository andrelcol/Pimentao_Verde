# V2.2.2 within-match possession randomization — design

**Feasibility verdict:** `POSSESSION_RANDOMIZATION_FEASIBLE`

This document designs a prospective randomized experiment that estimates the
causal effect of **applying** frozen V2.2.2/F15 support, without between-match
propensity matching. **No implementation in this task.**

Prior study (`ANALYZER_RECOVERED_NO_COMMON_SUPPORT`) remains unchanged as a
historical/descriptive result: 15/18 treated episodes fell outside caliper 1.5
when matching to other matches' controls.

Artifacts:

| File | Role |
|------|------|
| `DESIGN.md` | this document |
| `PRE_EXPERIMENT_MANIFEST.json` | frozen pre-experiment decisions |
| `RANDOMIZATION_PLAN.json` | pre-generated 1:1 permuted-block sequence |
| `OFFLINE_FEASIBILITY.json` | enrollment replay on clean archive |

---

## Etapa 1 — Causal unit comparison

| Unit | Common support | Carryover | Interference | Expected N/match | Full outcome window | Impl. complexity | Causal validity |
|------|----------------|-----------|--------------|------------------|---------------------|------------------|-----------------|
| **A. Event** | Excellent (same state) | High (assignment changes next events) | High among runners | ~2.0 after washout (similar to possession here) | OK if washout≥15 | Medium | Valid only with strong washout; else contaminated |
| **B. Possession episode (first eligible)** | Excellent | Contained in episode + washout | Limited if latch+washout hold | **~2.0** (exp timelines) | Good (19/19 observable in replay) | Medium | **Preferred** — ITT on episode |
| **C. Half** | Good within match | Severe within half | High | 1–2 / match | Partial (censor at half end) | Low | Weaker: few units, long carryover |
| **D. Match** | Randomization balances in expectation | Low between matches | Low | 1 / match | Full match | Lowest | Valid but needs many matches; does not fix geometry rarity |

### Preference test (not automatic)

Possession-first-eligible was tested offline on the five clean blocks
(`OFFLINE_FEASIBILITY.json`):

- RCG possession reconstruction: 177 P9 possessions → 20 eligible → **19 enrolled** (washout 10–30 unchanged).
- Dump-cluster enrollment (runtime-aligned, gap≤25): **10 enrolled on experiment matches** (mean **2.0**/match); 2/5 experiment matches dry (blocks 1 & 3 had 0 applied historically too).
- Event-level with same washout ≈ 20 all-match enrollments — **almost no N gain** over possession clustering because selectable dumps already clump.

**Conclusion:** Possession episode is viable and nearly as efficient as
event-level after washout, with cleaner non-interference semantics.
→ **Chosen unit: B.**

---

## Etapa 2 — Principal design

1. While `play_on` and P9 is carrier, frozen V2.2.2 search runs (both arms).
2. If a first-valid F15 candidate exists (`selected_index ≥ 0`), identify the
   current **P9 possession episode**.
3. Only the **first** eligible event of that episode may be randomized.
4. Draw 1:1 from the pre-frozen sequence:
   - `TREATMENT_APPLY` — create assignment / hold exactly as today’s apply path.
   - `CONTROL_SHADOW` — log the identical virtual target; **no** assignment, **no**
     command change, **no** persistent support state.
5. Latch the arm until possession ends.
6. No new draw while assignment active (treatment), outcome window open
   (`eligible_cycle … +15`), or washout incomplete (`+15` cycles after
   `max(possession_end, window_end)`).
7. Observe the **same POST15 window** for both arms.
8. Analyze all enrolled episodes under the **assigned** arm (ITT), including
   early possession ends and non-arrivals.

### Possession / window definitions (reuse frozen)

From `advanced_support_v222_p9_behavior/ANALYSIS_MANIFEST.json`:

| Concept | Definition |
|---------|------------|
| Possession start | `play_on` and ball within **2.5 m** of P9 |
| Possession end | ball >4 m from P9 and nearer opponent; or leave `play_on`; or goal/out; or carrier≠9 |
| Ambiguous flicker | merge; do not re-randomize |
| Outcome window | POST15 = cycles `[0,+15]` from eligible index |
| Washout | **15 cycles** after `max(poss_end, index+15)` |
| Halftime / time_over | censor open windows; no enrollment across boundary |
| Restart | no enrollment unless `play_on` |
| Noncompliance | assigned TREATMENT but apply failed → still ITT TREATMENT; log `actual_action` |
| Incomplete logs | primary missing; see missing rules in manifesto |

---

## Etapa 3 — Reproducible randomization

- **Method:** permuted blocks of size 4 (TTCC shuffled), 1:1.
- **Seed:** `20260928` (manifest + `RANDOMIZATION_PLAN.json`), independent of
  `server::random_seed`.
- **Sequence:** 128 pre-generated arms frozen before acquire; consume next index
  at enrollment; never reshuffle post-hoc.
- Optional sensitivity: runner-stratified parallel streams (10 / 11 / other) in
  the same plan file — primary analysis uses the **global** stream (runner mix
  historically ~95% unum 11).

Required trial log fields: `trial_id`, `possession_id`, `eligible_cycle`,
`runner`, `target`, `seed`, `randomization_index`, `assigned_arm`,
`actual_action`, `noncompliance_reason`.

Offline replay of dumps + seed + enrollment order must reproduce **100%** of arms.

Alternatives considered: Bernoulli (more imbalance risk), alternating (predictable),
runner-stratified primary (overkill given 11-dominance).

---

## Etapa 4 — Interference / carryover

Persistent state a TREATMENT assignment can alter:

- active assignment / hold / target / owner module
- runner trajectory and unmark/scape intent
- P9 pass decision set
- next possession geometry

Independence rule: next trial only after latch clear **and** washout 15.

Offline: washout 10→30 did not reduce enrolled N (episodes already sparse) →
washout 15 is affordable, not N-maximizing.

If future acquires show multi-possession contamination in diagnostics, escalate
to half-crossover; not indicated by current replay.

---

## Etapa 5 — Outcomes (frozen semantics)

**Primary:** `REAL_OPTION_PERSISTED_GE_2` =
`ANY_REAL_PASS_OPTION_CREATED` with `OPTION_LIFETIME ≥ 2` in POST15
(existing geometric lane; **not** SimplePassChecker).

Rationale: measures whether support created a usable option for P9, without
requiring current P9 pass policy to fire.

**Secondary:** approached (≤5 m; **not** tactical success), reached,
real option (any lifetime), pass-to-runner, possession progression,
used-and-progressed (class F), possession-ended-before-effect (G),
target-not-useful (A), min distance, time-to-real-option.

Denominator: all enrolled ITT episodes. Missing POST window → missing primary
(sensitivity: as failure). Multiple runners: first eligible runner wins the
episode. Indirect passes: not counted as `passed_to_runner` (unchanged).

---

## Etapa 6 — Offline feasibility (enrollment only)

Archive:
`~/Desktop/pv_debug_archives/advanced_support_v222_worldmodel_shadow_clean_20260927_195509`

### Block table (dump-cluster, washout=15) — experiment matches

Enrollment simulation only. `T`/`C` = arms that the frozen seed-`20260928`
sequence would have assigned if these 10 enrollments were consumed in
block/match order (not a causal contrast).

| bloco | posses P9 | elegíveis | enrolled | excluídos (washout) | T | C | outcomes completos |
|------:|----------:|----------:|---------:|--------------------:|--:|--:|-------------------:|
| 1 | 19 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2 | 25 | 5 | 5 | 0 | 2 | 3 | 5 |
| 3 | 14 | 0 | 0 | 0 | 0 | 0 | 0 |
| 4 | 17 | 2 | 2 | 0 | 1 | 1 | 2 |
| 5 | 16 | 3 | 3 | 0 | 3 | 0 | 3 |
| **Σ** | **91** | **10** | **10** | **0** | **6** | **4** | **10** |

RCG recon (all 10 matches, washout 15): 177 P9 possessions → 20 eligible → 19
enrolled / 19 observable (mean 1.9).  
**Prospective expectation (search always on):** ≈ **2.0 enrolled / match**.

| Target | Matches | Wall hours (@750s) |
|--------|--------:|-------------------:|
| 20 / arm | 20 | ~4.2 |
| 30 / arm | 30 | ~6.3 |
| 50 / arm | 50 | ~10.4 |

Worst case: ~40% dry matches (as blocks 1 & 3) → budget max 60 matches /
14 h; DATA_INSUFFICIENT if <20 observable primaries/arm.

**Do not** use simulated arms to recompute historical causal effects.

---

## Etapa 7 — Statistical plan (no propensity matching)

- Estimator: absolute risk difference on primary (ITT).
- CI: Newcombe/Wilson-type for RD; plus **permutation test** along the frozen
  sequence (reassign arms under same enrollment order).
- Cluster by match for SEs.
- Sensitivity: missing-as-excluded vs missing-as-failure; per-protocol
  (actual_action) as secondary only.
- Minima: ≥30 observable primaries/arm; ≥10 matches with both arms.
- Stop: targets met OR max 60 matches OR referee abort.
- Practical MDE: **+15 pp** absolute.
- Verdicts: positive / null / inconclusive / DATA_INSUFFICIENT per manifesto.

---

## Etapa 8 — Safety audit checklist

| Gate | Requirement |
|------|-------------|
| CONTROL_SHADOW | no commands; no persistent assignment/hold/owner |
| TREATMENT_APPLY | frozen F15/V2.2.2 only |
| Referee | coach_w_referee; exactly 2×`(start)`; extras=0; pens=false; golden_goal=false |
| Abort | time_extended, force_play_on, OOB stuck, 3rd start |
| Randomization | no draw on restart; one trial/possession; offline replay 100% |
| Flags | versioned defaults remain false |

---

## Etapa 9 — Design comparison

| Desenho | Common support | Interferência | Exposição | Validade | Recomendação |
|---------|----------------|---------------|-----------|----------|--------------|
| A/B entre partidas (atual) | **Poor** (15/18 out of caliper) | Low between matches | High treated counts | Matching failed | Retire for causal claim |
| Match randomization | Good in expectation | Low | 1 unit/match | Valid, slow | Fallback if possession latch unsafe |
| Half crossover | Medium | High within half | 2/match | Weak carryover | Only if possession N collapses |
| **Possession randomization** | **Excellent** | Controlled by latch+washout | ~2/match | Strong ITT | **Primary recommendation** |
| Event + washout | Excellent | Needs longer washout | ≈possession here | OK | No material N gain vs possession |

**Why this fixes 15/18 out-of-caliper:** controls are no longer borrowed from
other matches’ geometries. Each trial’s counterfactual is the same possession
with apply suppressed.

---

## Etapa 10 — Manifesto (design only)

Frozen under
`docs/game_analysis/advanced_support_v222_possession_randomized/`:

- hypothesis, unit, eligibility, washout, arms, F15, outcomes, ITT analysis,
  missing rules, stopping rule, budget, seed/sequence hashes.

**Implementation is a separate task** (C++/runner wiring + smokes + acquire).

---

## Finalization

- No C++/runner/F15/caliper changes; no matches; no commit
- Prior recovery report not reinterpreted
- Feasibility verdict: **`POSSESSION_RANDOMIZATION_FEASIBLE`**
