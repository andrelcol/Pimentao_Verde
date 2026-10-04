# Advanced Support V2.2.2 Confirmatory A/B

**Verdict: INCONCLUSIVE_LOW_EXPOSURE** — V2.2.2 continues to select candidates on new seeds (4/10 pairs, 16/25 searches), but total searches (25) remain below the preregistered bar of 40. No safety regression. No F15 retune.

Archive: `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v222_confirmatory_ab_20260927_070917`

Prior exploratory (MARGINAL): `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v222_region_pocket_ab_20260927_013852`

---

## 1. Pre-experiment manifest

Written **before** the first match:

- `docs/game_analysis/advanced_support_v222_confirmatory_ab/PRE_EXPERIMENT_MANIFEST.json`
- archive copy: `.../PRE_EXPERIMENT_MANIFEST.json`

| field | value |
|-------|-------|
| git hash | `2a7d8450f7bd8d2a2727607144e0d67c1fee030f` |
| F15 params sha256 | (see manifest) |
| planned pairs | 10 + 10 reserves |
| prior seeds excluded | 10 seeds from exploratory AB |
| algorithm change | **forbidden** |

## 2. Hashes and frozen parameters

F15 unchanged:

- radials: `0.95, 0.80, 0.65`
- angles: `0, +15, −15, +30, −30`
- max candidates: 15
- runner-centered; first-valid order
- only after primary pocket rejection

## 3. Operational validity

| item | result |
|------|--------|
| Accepted pairs | **10 / 10** |
| Matches | 20 (+ 1 invalid pair4 attempt1 preserved) |
| Flags | control V222=false; experiment V222=true; V221=false; V22+pocket; LogActuation=true |
| Side | Rinobot-Team **right** (fixed) |
| Duration | 300 s |
| Substitutions | none (pair4 retry used same planned label, not a reserve) |
| Prior-seed collision | **none** (20 unique post-hoc seeds) |

### Platform limitations (declared in manifest)

1. **rcssserver-19.0.0 has no `server::random_seed`** → cannot set or share seed within a pair; seeds recorded post-hoc from `Simulator Random Seed`.
2. **Side alternation not supported** by the isolated runner (HELIOS=LEFT, Rinobot=RIGHT always). Declared; server not changed.

## 4. Exposure by pair

| pair | c_seed | e_seed | c_elig | e_elig | e_searches | e_sel | c_nrs_rate | e_nrs_rate | e_assigns |
|------|--------|--------|--------|--------|------------|-------|------------|------------|-----------|
| 1 | 1790503902 | 1790504233 | 0 | 0 | 0 | 0 | 0.0 | — | 0 |
| 2 | 1790504565 | 1790504894 | 0 | 0 | 0 | 0 | — | 0.0 | 2 |
| 3 | 1790505224 | 1790505554 | 0 | 1 | 1 | 1 | — | 0.0 | 1 |
| 4 | 1790506542 | 1790506871 | 0 | 4 | 4 | 3 | — | 0.045 | 4 |
| 5 | 1790507200 | 1790507530 | 3 | 16 | 16 | 9 | 1.0 | 0.041 | 30 |
| 6 | 1790507860 | 1790508190 | 0 | 0 | 0 | 0 | — | — | 0 |
| 7 | 1790508521 | 1790508850 | 0 | 4 | 4 | 3 | — | 0.091 | 3 |
| 8 | 1790509180 | 1790509508 | 0 | 0 | 0 | 0 | — | — | 0 |
| 9 | 1790509837 | 1790510167 | 0 | 0 | 0 | 0 | — | — | 0 |
| 10 | 1790510497 | 1790510826 | 3 | 0 | 0 | 0 | 0.051 | — | 0 |

**Pre-intervention exposure is sparse** on most pairs. Pair 5 again carries the bulk of searches (16/25). Analysis type tags: ITT = all 10 pairs; exposed = pairs with any eligible; post-intervention trajectories may diverge after first selection.

## 5. Primary metrics (preregistered)

| metric | value |
|--------|-------|
| V2.2.2 searches (exp) | **25** (bar ≥40 → not met) |
| Selections | **16** |
| Search selection rate | **0.64** (Wilson 95% CI ≈ 0.45–0.80) |
| Independent seeds with selection | **4** (pairs 3,4,5,7) — bar ≥3 ✓ |
| Seeds with eligible exposure | **4** |
| Assignments unique Σ | control **12** / experiment **40** |
| Median rel NRS drop (exposed w/ rates) | **~0.96** (driven by pair 5: 1.0 → 0.041) |
| Unsafe accepts | **0** |

Answers to the study questions:

1. **Continues finding candidates on new seeds?** Yes — 16 selections across 4 pairs.
2. **Gain in ≥3 independent pairs?** Yes for selections (3,4,5,7).
3. **NRS rate down under comparable exposure?** Suggestive on pair 5; most pairs lack dual-arm eligible exposure for a paired rate comparison.
4. **Added assignments reach the slot?** Experiment useful rates where observable: 0.5, 1.0, 0.5, 0.63, 0.0 (mixed; not a clean multi-pair win).
5. **Useful for player 9?** Carrier-9 dominates search carriers (23 vs 2); P9 outcome deltas not stable enough across pairs to claim improvement beyond support activation.
6. **Defensive / disciplinary / CPU regression?** No unsafe accepts; scores all 0-0; no crash/stability REJECT signal in this batch.

## 6. Secondary metrics

- Fail-first on rejected candidates: `other` 70, `slot_semantics_violation` 53, `opponent_too_close` 30, `teammate_congestion` 6
- Runner mix on searches: u11=16, u10=9
- Occupancy ≤3 m @15c (exp pairs with assigns): 0.5, 0.0, 0.25, 0.3, 0.0 — paired Δ vs control mostly not observable
- No threshold relaxation (same validators)

## 7. Player 9

Carrier-9 appears in most V222 search events. Snapshot-level P9 safe-forward / support-gap contrasts remain **descriptive** and sparse outside high-exposure pairs. Do **not** declare a P9 win from support-gap alone.

## 8. Guardrails

| check | result |
|-------|--------|
| accepted opponent_too_close | **0** |
| accepted semantics violation | **0** |
| accepted out-of-reach | **0** |
| crashes / fatal | none observed |
| scores | all 0–0 |

Cycle-time / `canProcessMore` instrumentation was not separately instrumented beyond existing logs; no operational REJECT from CPU in this batch.

## 9. ITT (all 10 valid pairs)

Includes zero-exposure pairs. Aggregate: searches 25, selections 16, selection rate 64%, assignments up on experiment, but many pairs contribute zeros.

## 10. Exposed-pairs

5 pairs with any eligible signal on either arm. Selection activity on 4 experiment arms. NRS paired drop only cleanly measurable on pair 5.

## 11. Pre-intervention matched

Most pairs have little pre-intervention eligible volume. After first selection, experiment exposure inflates (especially pair 5) — **not** interpretable as identical randomization of the same state.

## 12. Seed concentration

```
selections_by_pair: {3:1, 4:3, 5:9, 7:3}  (others 0)
searches_by_pair:   {3:1, 4:4, 5:16, 7:4}
```

Pair 5 = 56% of searches and 56% of selections.

## 13. Scores

All pairs control/experiment: **0–0**.

## 14. Limitations

- Cannot share server seed within pair (rcssserver-19).
- Single side only.
- 300 s → limited advanced-carrier exposure on many seeds.
- Counterfactual eligibility on control uses primary-rejection signals only.
- Classifier applies **preregistered** bars: searches &lt; 40 ⇒ INCONCLUSIVE even if selection rate and seed replication look encouraging.

## 15. Verdict

**INCONCLUSIVE_LOW_EXPOSURE**

Preregistered rule: fewer than 40 total V2.2.2 searches (observed **25**), without a REJECT-level guardrail failure.

Directional signals (positive but not confirmatory under the registered bars):

- selection rate 64%
- selections on 4 independent pairs
- large NRS-rate drop on the main exposed pair
- zero unsafe accepts
- F15 untouched

## 16. Recommendation

- Keep `UseAdvancedOffensiveSupportV222RegionPocket` **default false**.
- **Do not retune F15** from this batch.
- If a further confirmatory is desired, increase **duration or match count only** (no parameter change) until ≥40 searches under the same frozen generator.
- Do not promote to production enablement on this evidence alone.

---

### Finalization

- No commit
- Versioned defaults: V22 / V221 / V222 / LogActuation = **false**
- Runtime env patches cleared
- teams.conf not modified
