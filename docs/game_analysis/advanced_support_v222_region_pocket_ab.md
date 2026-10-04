# Advanced Offensive Support V2.2.2 Region-Aware Pocket A/B

**Verdict: MARGINAL** — V2.2.2 selected candidates and cut NRS rate where exposed, but gain is concentrated in a single pair/seed and occupancy/utility against control are not broadly observable.

Archive: `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v222_region_pocket_ab_20260927_013852`

Offline precursor: `docs/game_analysis/advanced_support_v222_region_pocket/`  
Feasible-region diagnosis: `docs/game_analysis/advanced_support_feasible_region_analysis.md` (A — FEASIBLE_REGION_EXISTS_SEARCH_MISSED)

---

## 1. Offline geometry (TREINO only)

Canonical NRS states: 66 train (acquire) / 109 validation (ab_control+ab_experiment).

Best valid mesh point relative to runner (train, n=66):

| metric | p10 | p25 | p50 | p75 | p90 |
|--------|-----|-----|-----|-----|-----|
| radius / 8 m | 0.76 | 0.94 | **0.97** | 0.99 | 0.99 |
| ang vs runner→ideal (°) | −27.4 | −7.2 | **1.9** | 8.9 | **23.8** |

Full tables: `docs/game_analysis/advanced_support_v222_region_pocket/v222_train_geometry_audit.json`

## 2. Frozen generator F15

Chosen on TREINO only (validation holdout):

| param | value |
|-------|-------|
| version | `v2_2_2_region_aware_pocket` |
| radials | `0.95, 0.80, 0.65` |
| angles_deg | `0, +15, −15, +30, −30` |
| max candidates | 15 (≤24) |
| reach | 8.0 m (`PocketMaxAssignmentDistance`) |
| center | **runner**, not primary pocket |
| selection | first valid in generation order |

Fixture: `docs/game_analysis/advanced_support_v222_region_pocket/v222_frozen_params.json`

Offline gate (`script/analyze_advanced_support_v222_region_pocket.py`):

| split | recall |
|-------|--------|
| TREINO | **0.894** (≥0.75) |
| VALIDAÇÃO | **0.970** (≥0.70) |
| TOTAL | 0.939 |

→ **OFFLINE_PASS** → C++ authorized.

## 3. Implementation

- Flag `UseAdvancedOffensiveSupportV222RegionPocket` (default **false**)
- Fallback only after primary pocket reject; does not replace a valid primary
- V2.2.1 remains false in this experiment; control = V2.2+pocket
- Logging only when V2.2.2 search runs (`search_version`, candidates, primary reject, selection)
- Env patch: `PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET`

## 4. A/B protocol

| arm | V22 | pocket | V221 | V222 | LogActuation |
|-----|-----|--------|------|------|--------------|
| control | true | true | false | false | true |
| experiment | true | true | false | **true** | true |

- Opponent HELIOS2025, 5 accepted pairs × 300 s, smoke 120 s first
- Smoke: flags OK; 0 selections (low exposure) — batch continued
- One infra miss on pair3 attempt1 (`no_support_analysis`); pair retaken after `set -e` fix

## 5. Primary metrics (5 pairs)

| metric | control Σ | experiment Σ |
|--------|-----------|--------------|
| eligible evals | 5 | 74 |
| no_reachable_slot | 5 | 11 |
| V2.2.2 searches | 0 | **18** |
| V2.2.2 selected | 0 | **7** |
| unique assignments | 0 | **14** |

- Median relative NRS-rate drop (pairs with rates): **~85%** (driven by pair 5)
- Pair 5 experiment: NRS rate 0.149, assigns 14, occupancy≤3 m @15c = 28.6%, useful_rate = 0.5
- Pairs 1–4: essentially no eligible exposure on either arm

### Concentration

| runner | V222 searches | carrier | slot |
|--------|---------------|---------|------|
| 10: 11, 11: 7 | mostly carrier 9 | `same_side_half_space_ahead` only |

Candidate first-failures (experiment searches): semantics 66, teammate congestion 47, other 46, opponent_too_close 12 — no threshold relaxation.

## 6. Guardrails

- No evidence of accepted `opponent_too_close` / semantics violations under relaxed thresholds (same validators as V2.2.1 alt)
- Defaults remain false in versioned JSON
- Control arm never emitted V2.2.2 search events
- CPU: max 15 candidates, early-stop on first valid; no cycle-time regression flagged in smoke/batch infra

## 7. Player 9

Exposure too sparse for a stable P9 central-support verdict outside pair 5. Do not claim support-gap win from this batch alone.

## 8. Verdict rationale

| PROMISING bar | observed |
|---------------|----------|
| selections > 0 | yes (7) |
| NRS rate −25% | yes on the one measurable pair |
| assignments up | yes, but **one seed** |
| occupancy/utility multi-pair | not observable |
| multi-seed gain | **no** |

→ **MARGINAL** (not REJECT: search works and selects; not PROMISING: seed-concentrated, thin exposure).

## 9. Artifacts

```
docs/game_analysis/advanced_support_v222_region_pocket/
  v222_frozen_params.json
  v222_offline_generator_eval.json
  v222_train_geometry_audit.json
docs/game_analysis/advanced_support_v222_region_pocket_ab.md
script/analyze_advanced_support_v222_region_pocket.py
script/analyze_advanced_support_v222_region_pocket_ab.py
script/test_advanced_support_v222_region_pocket.py
script/run_advanced_support_v222_region_pocket_ab.sh
```

Persistent archive includes both arms, seeds, configs, logs, rcg/rcl, reports, checksums, git hash.

## 10. Defaults (post-run)

Versioned: V22 / V221 / V222 / `LogAdvancedSupportActuation` = **false**.  
Runtime env patches unset. No commit.
