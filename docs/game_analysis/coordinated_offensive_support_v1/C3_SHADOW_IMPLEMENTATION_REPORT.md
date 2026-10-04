# C3 hybrid shadow — implementation report

**Date:** 2026-09-28  
**Task:** shadow-only evaluator + full perceived WorldModel instrumentation  
**Apply OUTLET:** false  
**Apply carrier fallback:** false  
**Randomization / RCT:** false  
**F15 / V222:** false  

## Frozen before code

`C3_SHADOW_IMPLEMENTATION_MANIFEST.json` (written before runtime). Criteria not altered after observing results.

## What was implemented

| Piece | Path |
|-------|------|
| Flags (default false) | `OffensiveMove.EnableC3HybridShadowEvaluation`, `GameAnalysis.LogC3HybridShadow` |
| Env | `PV_ENABLE_C3_HYBRID_SHADOW_EVALUATION`, `PV_LOG_C3_HYBRID_SHADOW` |
| Pure evaluator + logger | `src/debug/c3_hybrid_shadow.{h,cpp}` |
| Hook (no behavior change) | `sample_player.cpp` → `C3HybridShadow::onCycle` |
| Python reference / parity | `script/c3_hybrid_shadow.py`, `analyze_c3_runtime_parity.py` |
| Fixtures | `script/test_c3_hybrid_shadow_fixtures.py` → `FIXTURES_OK` |
| Smoke | `script/smoke_c3_hybrid_shadow.sh` + `analyze_c3_shadow_smoke.py` |
| Schema | `C3_WORLD_MODEL_SCHEMA.json` |
| Future RCT architecture | `FUTURE_STRATIFIED_RCT_DESIGN.md` (not frozen) |

## Algorithm (shadow)

C3 via **C0 OUTLET + defensive safety hard gate** (C2 excluded: offline compute failure).

- Eligible: `play_on`, our ball, P9 carrier/kickable, self=9, one eval/possession  
- Lattice per runner {10,11}; utility gates frozen; safety gates required for `OUTLET_AVAILABLE`  
- Else `NO_SUPPORT_REGION` + shadow fallback class (never executed)  
- Score cannot rescue hard failure  

## Purity

Evaluator does not create assignments, mutate commands, hold/release, P9 decisions, runner state, or consume randomization. Logs always mark `purity_markers.* = false` / `fallback_executed = false`.

## Fixtures

`FIXTURES_OK` covering runner preference, safety fail vs pass, empty region, five fallback classes, stale/ghost, offside, restart/time_over, one-eval/possession, purity, determinism, budget, schema, flags-false.

## Smoke / verdict

See `C3_SHADOW_RESULTS.json` and `C3_RUNTIME_PARITY.json` after smoke.

**Smoke archive:** `/tmp/pv_debug/batch_runs/c3_hybrid_shadow_smoke_20260928_191835/`  
**Persist:** `~/Desktop/pv_debug_archives/c3_hybrid_shadow_smoke_20260928_191835/`

| Metric | Value |
|--------|-------|
| Verdict | `RUNTIME_OFFLINE_PARITY_FAILED` |
| Eligible evaluations | 32 |
| OUTLET_AVAILABLE | 5 (both runners 10/11) |
| NO_SUPPORT_REGION | 27 |
| utility-pass ∧ safety-fail | 19 (rate 0.59) |
| Fallback classes | SAFE_BACK_PASS, LATERAL_ESCAPE, CONTROLLED_DRIBBLE |
| Runtime p99 | 225 µs (≤1200) |
| Purity | OK (zero apply / assignment / P9 mutation) |
| Schema opponents/teammates | complete |
| WM dump parity | 0.9988 (2/1733 mismatches: runner tie-break / safety float) |

Exposure bars for OUTLET/NO_SUPPORT/runners/fallbacks were met. Gates were **not** relaxed. Parity must reach 1.0 (dump-faithful candidate list or identical home/safety float freeze) before any RCT.

## Not done (by design)

- No ApplyC3Outlet / ApplyC3CarrierFallback flags  
- No RCT manifesto freeze  
- No long acquire  
- Flags remain false in versioned settings JSON  
