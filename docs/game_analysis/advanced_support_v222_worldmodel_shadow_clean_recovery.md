# advanced_support_v222_worldmodel_shadow_clean — analyzer recovery

**Verdict:** `ANALYZER_RECOVERED_NO_COMMON_SUPPORT`

Outcomes for all 18 treated episodes were recovered after fixing an analyzer
schema bug. Matching remains **3/18** under the frozen caliper (1.5) and
`min_adequate_pairs=10`, so **no causal effect** is confirmed or denied.
Descriptive treated funnel/classes are reported below.

Preliminary (buggy) report preserved:
`docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean.md`

Recovered artifacts:
`docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean_recovered/`

## Etapa 1 — Traceback (first episode)

```
File script/analyze_advanced_support_v222_p9_behavior.py, line 819, in simulate_episode
    "key": ep["key"],
KeyError: 'key'
```

- Block / arm / match: `block_2` / `experiment_applied` /
  `match_1_match_20260927_235222_Rinobot-Team_vs_unknown_right`
- Cycle 866, runner unum 11, carrier 9
- All **18/18** treated episodes failed with the identical `KeyError: 'key'`
  (caught by a bare `except Exception` and stored as `error: "'key'"` →
  blanket `H_NOT_OBSERVABLE`)

Minimal reproduction: synthetic episode dict built by
`analyze_advanced_support_v222_worldmodel_shadow_behavior.py` omitted `key`,
then called `p9b.simulate_episode`. Adding
`key = f"{archive}|{match}|{runner}|{cycle}"` alone recovers simulation for
all 18 (pre-fix proof run: 0 exceptions).

## Etapa 2 — Schema audit

| Source | Role | Has `key`? | Notes |
|--------|------|------------|-------|
| `v222_worldmodel_shadow` dump | selection / assignment | **no** | `decision.assignment_created`, `selected_target`, candidates, positions |
| `advanced_offensive_support` | actuation log | **no** | parallel type; not required for this bridge |
| `advanced_support_actuation` | actuation | **no** | |
| RCG | posterior geometry | **no** | used by `simulate_episode` windows |
| p9 extractor episode | retrospective | **yes (derived)** | `f"{aid}\|{'{'}md.name{'}'}\|{runner}\|{cyc}"` |
| WM-shadow synthetic `syn` (buggy) | bridge into simulate | **missing** | caused KeyError |

`key` is **not** a raw event field. It is a **derived join id** used when
returning/matching retrospective episodes. Absence is an analyzer bridge bug,
not missing onboard telemetry.

Across blocks 1–5, all 18 treated dumps have `decision.assignment_created`,
`selected_index`, `selected_target`, candidates; RCG present. No mixed-schema
divergence caused the KeyError.

## Etapa 3 — Classification

**`ANALYZER_SCHEMA_MISMATCH`** (join-key omission on synthetic episode)

Evidence: raw dumps lack `key` by design; p9 extractors always derive it;
WM-shadow bridge forgot to; `simulate_episode` required `ep["key"]` only for
the return payload (not for lane/outcome math).

Raw data **was** sufficient to classify 14/18 episodes into A/G (and 4
legitimate H). Not `RAW_DATA_MISSING`.

## Etapa 4 — Minimal fix

1. `script/analyze_advanced_support_v222_worldmodel_shadow_behavior.py`
   - derive `episode_key(...)` into synthetic episode
   - structured `H_NOT_OBSERVABLE` (`error_type`, `missing_field`, `stage`, …)
   - `--strict` aborts with traceback on first failure
   - no change to A–H rules, windows, or thresholds
2. `script/analyze_advanced_support_v222_p9_behavior.py`
   - `simulate_episode` derives `key` if absent (defensive; criteria unchanged)

Classes/windows/thresholds untouched (`option_persist_min_cycles=2`, etc.).

## Etapa 5 — Fixtures

`python3 script/test_v222_worldmodel_shadow_behavior_recovery.py` → **`FIXTURES_OK`**

Includes anonymized fixture of the real block_2 / cycle 866 KeyError case.

## Etapa 6 — Offline reprocess

Read-only archive:
`~/Desktop/pv_debug_archives/advanced_support_v222_worldmodel_shadow_clean_20260927_195509/acquire`

Outputs written only under
`docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean_recovered/`:

- `episode_dataset.json`, `treated_outcomes.json`, `shadow_outcomes.json`
- `parity_details.json`, `matching_diagnostics.json`, `behavioral_summary.json`
- `analysis_errors.json` (empty list — 0 structured errors after fix)
- `lineage.json` (archive fingerprint, analyzer hashes, criteria hash,
  `raw_files_modified=false`)

`--strict` reprocess completed with exit 0.

## Etapa 7 — Before / after

| Métrica | Antes | Depois | Motivo |
|---------|------:|-------:|--------|
| treated | 18 | 18 | unchanged acquisition |
| shadow-selectable controls | 67 | 67 | unchanged |
| episódios observáveis (not H) | 0 | **14** | KeyError fixed |
| H_NOT_OBSERVABLE | 18 | **4** | 14 recovered; 4 true H |
| approached (min dist ≤5m) | 0* | **12** | *was blocked by exception |
| reached (`RUNNER_REACHED_USEFUL_REGION`) | 0* | **1** | recovered |
| target useful | 0* | **6** | recovered |
| real option + persist ≥2c | 0* | **2** | recovered |
| pass-to-runner | 0* | **1** | recovered |
| ball progression ≥1.5m (window) | 0* | **11** | continuous metric |
| used-and-progressed (class F) | 0* | **0** | no F after recovery |
| pares candidatos / aceitos | 3 / 3 | 3 / 3 | matcher unchanged |
| common support | inadequate | inadequate | still 3 < 10 |
| mean pair distance | 1.343 | 1.343 | identical pairs |
| parity gen/val/sel | 1.0 | 1.0 | unchanged |
| analysis `error: "'key'"` | 18 | **0** | bug fixed |

Class counts after recovery: `A=7`, `G=7`, `H=4` (bottleneck descriptive: MIXED).

## Etapa 8 — Matching (frozen)

- Covariates / caliper **1.5** / NN / no-replacement primary / replacement sensitivity
- `min_adequate_pairs=10` **not** relaxed
- Result: **3 matched**, **15 unmatched**

Why 15 unmatched:

- Nearest-control distance (any runner) for all 15 is **> 1.5** (range ≈ 1.52–7.53)
- Dominant feature diffs among unmatched: `runner_carrier_dist` (5),
  `runner_abs_y` (4), `offside_line` (3), `ball_x` (2), `runner_x` (1)
- Problem is **lack of common support in covariate space**, not missing control
  logs (67 controls available). Block 3 is control-heavy selectable but treated
  live in blocks 2/4/5 with different geometry.

Balance on the 3 accepted pairs unchanged (mean distance 1.343).

## Etapa 9 — Verdict

**`ANALYZER_RECOVERED_NO_COMMON_SUPPORT`**

Rationale:

- Analyzer bug resolved; outcomes no longer blanket-H
- Still only 3 adequate matched pairs (< 10) → no causal confirmation/negation
- Descriptive: many targets not useful (A) or possession ends early (G);
  one pass-to-runner without F progression; zero F

Not used: `ANALYZER_RECOVERED_BEHAVIORAL_EFFECT_CONFIRMED` /
`…_NO_BEHAVIORAL_EFFECT` (would require ≥10 pairs).

## Recommendation (do not implement here)

1. Keep F15 / thresholds frozen.
2. If a confirmatory causal claim is required, redesign acquisition for denser
   overlap (more experiment exposure in geometries that appear in control), or
   accept descriptive-only conclusions under current support.
3. Do **not** widen caliper post-hoc to manufacture 10 pairs.
4. Optionally add a unit guard that fails CI if `simulate_episode` is called
   without a derivable key (already covered by fixtures + `--strict`).

## Finalization

- No new matches; no C++/runner/manifest/F15 changes
- Raw archive intact (`lineage.json`)
- Preliminary clean.md preserved
- Versioned flags false
- No commit

### Git (this correction vs pre-existing)

Current-task paths (untracked/modified for recovery):

- `script/analyze_advanced_support_v222_worldmodel_shadow_behavior.py`
- `script/analyze_advanced_support_v222_p9_behavior.py`
- `script/test_v222_worldmodel_shadow_behavior_recovery.py`
- `docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean_recovered/`
- `docs/game_analysis/advanced_support_v222_worldmodel_shadow_clean_recovery.md`

Pre-existing dirty tree (unchanged by this task) remains numerous under `src/`,
other `script/analyze_*`, historical `docs/game_analysis/*`, etc.
