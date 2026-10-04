# Advanced Support V2.2.2 Extension Confirmatory

**Technical verdict: TECHNICALLY_CONFIRMED** — preregistered bars met (cumulative searches≥40, ≥5 executions with selection, selection rate>20%, unsafe=0, F15 identical).

**Behavioral verdict: BEHAVIOR_UNPROVEN** — descriptive assignment/occupancy signals exist, but the design is not same-seed causal; P9 tactical benefit is not proven.

**Composite:** `TECHNICALLY_CONFIRMED_BEHAVIOR_UNPROVEN`

Archive: `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v222_extension_20260927_103311`

Historical confirmatory report/verdict: **unchanged**  
`docs/game_analysis/advanced_support_v222_confirmatory_ab.md` remains **INCONCLUSIVE_LOW_EXPOSURE**.

F15 frozen. No C++ behavior change. Flag remains default **false**.

---

## 1. Manifest

Written **before** the first match:

- `docs/game_analysis/advanced_support_v222_extension/PRE_EXPERIMENT_MANIFEST.json`

| field | value |
|-------|-------|
| git hash | (see manifest) |
| F15 sha256 | (see manifest) |
| V222 code fingerprint | (see manifest) |
| Blocks | 5 × 600 s preregistered |
| Early stop | **forbidden** |
| Historical verdict | immutable |
| Cumulative | separate section only |

## 2. Frozen parameters

```json
{
  "radials": [0.95, 0.8, 0.65],
  "angles_deg": [0.0, 15.0, -15.0, 30.0, -30.0],
  "max_candidates": 15,
  "generation": "runner-centered polar toward ideal",
  "selection": "first_valid_in_generation_order"
}
```

## 3. Extension isolated (5 new blocks @ 600 s)

| metric | control | experiment |
|--------|--------:|-----------:|
| PlayOn snaps | 492 | 595 |
| support evaluations | 5 | 54 |
| primary rejected / eligible | 2 | 17 |
| V222 searches | 0 | **17** |
| selected | 0 | **5** |
| selection rate | — | **0.294** (Wilson ≈ 0.13–0.53) |
| blocks with selection | 0 | **2** (blocks 4, 5) |
| unique assignments | 1 | **8** |
| NRS | 2 | 8 |
| NRS rate | 0.40 | 0.148 |
| unsafe accepts | 0 | **0** |

Normalized (experiment):

- searches / 1000 PlayOn: **28.6**
- selections / 1000 PlayOn: **8.4**
- assignments / 1000 PlayOn: **13.4**
- selections / 100 eligible: **29.4**

### Per block

| block | c_seed | e_seed | e_search | e_sel | e_assign | e_nrs_rate | e_occ15 | e_useful | score |
|-------|--------|--------|----------|-------|----------|------------|---------|----------|-------|
| 1 | 1790516100 | 1790516730 | 0 | 0 | 1 | 0.0 | 1.0 | 1.0 | 0-0/0-0 |
| 2 | 1790517360 | 1790517990 | 0 | 0 | 0 | — | — | — | 0-0/0-0 |
| 3 | 1790518620 | 1790519250 | 0 | 0 | 0 | — | — | — | 0-0/0-0 |
| 4 | 1790519881 | 1790520511 | 10 | 4 | 6 | 0.067 | 0.0 | 0.5 | 0-0/0-0 |
| 5 | 1790521140 | 1790521770 | 7 | 1 | 1 | 0.4 | 1.0 | 0.0 | 0-0/0-0 |

Prior-seed intentional reuse: **none** (10 new post-hoc seeds). Substitutions: none. All 5 blocks accepted.

Distribution note: exposure still bursty (blocks 4–5 carry all searches). Low exposure does **not** invalidate blocks.

## 4. Cumulative analysis (exploratory + confirmatory + extension)

Compatibility check:

- F15 identical across batches: **true**
- Same validators / runner-centered V222
- Durations differ (300 s vs 600 s) → use denominators (PlayOn / evals / eligible)
- Prior archives used **only** here; extension result stands alone above

| batch | searches | selected | rate | execs w/ selection | assigns (exp) |
|-------|----------|----------|------|--------------------|---------------|
| exploratory | 18 | 7 | 0.389 | 1 | 14 |
| confirmatory | 25 | 16 | 0.640 | 4 | 40 |
| extension | 17 | 5 | 0.294 | 2 | 8 |
| **Σ** | **60** | **28** | **0.467** | **7** | **62** |

Wilson 95% CI on cumulative selection rate: **≈ 0.35–0.59** (n=60).

Unsafe cumulative: **0**.

## 5. Validity

- 5/5 blocks operationally valid
- Flags confirmed per arm
- Side right confirmed
- RCG/RCL + logs + match_meta present
- Historical confirmatory file not rewritten

## 6–8. Exposure / selection / assignments

- Extension searches execute only when primary pocket is rejected (eligible=17=searches).
- Selection rate extension 29%; cumulative 47%.
- Experiment assignments 8 vs control 1 in extension window.
- Fail-first on rejected candidates (extension): `other` 65, `runner_target_too_far` 57, `slot_semantics_violation` 56, `opponent_too_close` 6.
- Runners on searches: u10=11, u11=6; carriers: mostly 9 (also 5/6 seen).

Assignment outcomes (experiment, where observed): useful rates {1.0, 0.5, 0.0}; median 0.5. Occupancy≤3 m @15c rates {1.0, 0.0, 1.0}; median 1.0 — **sparse and not causally paired**.

## 9–10. Occupancy / utility

Extension alone does **not** establish a clean multi-block occupancy/utility win versus control (control almost never assigns). Treat as descriptive.

## 11. Player 9

Carrier 9 appears often in search events. Snapshot-level safe-forward / ahead / pass-direction contrasts remain **descriptive**. No claim that V2.2.2 *caused* P9 improvement under this non-shared-seed design. Support-gap alone is not success.

## 12. Guardrails

| check | extension | cumulative |
|-------|-----------|------------|
| unsafe opponent accepts | 0 | 0 |
| semantics accepted | 0 | 0 |
| crashes | none | none |
| scores | all 0–0 | — |

## 13. Causal limitations

- Control/experiment do **not** share `server::random_seed` (unsupported on rcssserver-19).
- A “block” is sequential control→experiment, **not** a causal matched pair.
- Post-intervention exposure inflation is trajectory divergence.
- Offline geometry validates candidate feasibility, not full gameplay effect.
- Avoid “V2.2.2 caused X” language for behavioral claims here.

## 14. Technical verdict

**TECHNICALLY_CONFIRMED**

Bars met on **cumulative** frozen-F15 evidence:

- searches 60 ≥ 40
- executions with selection 7 ≥ 5
- selection rate 46.7% > 20%
- unsafe 0
- F15 identical

## 15. Behavioral verdict

**BEHAVIOR_UNPROVEN**

Additional assignments appear and some are useful/occupied, but without same-seed pairing and without replicated P9 tactical metrics across executions, behavioral value is not established.

Composite label: **TECHNICALLY_CONFIRMED_BEHAVIOR_UNPROVEN** (generator OK; tactical benefit not proven).

## 16. Recommendation

- Keep `UseAdvancedOffensiveSupportV222RegionPocket` **default false**.
- Do **not** retune F15.
- Do **not** treat technical confirmation as license to enable in competition without a dedicated behavioral / P9 study under a stronger design (or accept descriptive-only ops bake).
- Optional next step (out of scope): longer exposure collection **without** parameter changes, focused on P9 outcome instrumentation — not “continue until significant” beyond preregistered blocks.

---

### Finalization

- No commit
- Historical confirmatory verdict intact
- Defaults: V22 / V221 / V222 / LogActuation = **false**
- Runtime env cleared
- teams.conf untouched
- No C++ behavior edits in this task
