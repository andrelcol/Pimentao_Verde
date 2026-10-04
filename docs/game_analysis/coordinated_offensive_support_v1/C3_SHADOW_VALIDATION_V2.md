# C3 Shadow Validation V2

**Verdict: `C3_SHADOW_VALIDATED`**

Prospective shadow-only smoke after parity repair. No treatment, no RCT, F15/V222 false, apply flags false.

## Prospective archive

- **out:** `/tmp/pv_debug/batch_runs/c3_hybrid_shadow_smoke_20260928_203614`
- **persist:** `~/Desktop/pv_debug_archives/c3_hybrid_shadow_smoke_20260928_203614`
- **Monitor:** `rcssmonitor -c --server-host=localhost --server-port=44000`
- **schema:** `c3_hybrid_shadow_v2` (IEEE754 `hex:` bit-pattern doubles; `candidate_id=r{unum}_g{gen}`)

## Parity (exact, no rounding)

| Metric | Value |
|--------|-------|
| runtime ↔ C++ replay decision | **1.0** (4996/4996) |
| target exact | **1.0** (4996/4996) |
| candidate identity | **1.0** (4996/4996) |
| component / decision | **1.0** |
| engine | `c3_parity_replay` → `evaluateC3HybridDecision` (shared static lib) |

## Exposure / safety strata (gates unchanged)

| Quantity | N | Rate (of eligible) |
|----------|---|--------------------|
| eligible possessions | 51 | — |
| OUTLET_AVAILABLE (util∧safety) | 4 | 0.078 |
| NO_SUPPORT_REGION | 47 | 0.922 |
| utility-pass ∧ safety-pass | 4 | 0.078 |
| utility-pass ∧ safety-fail | **20** | 0.392 |
| utility-empty | 27 | 0.529 |

Defensive failure gates among util∧¬safety: `open_central_corridor` 16, `home_displacement` 16, `players_ahead` 2.

Runner share among OUTLET: 10 → 50%, 11 → 50%.

Fallback among NO_SUPPORT: CONTROLLED_DRIBBLE 25, LATERAL_ESCAPE 18, SAFE_BACK_PASS 4.

## Runtime / purity

- p50/p90/p99: see `C3_SHADOW_RESULTS_V2.json` (p99=269 µs ≤ 1200)
- purity markers all false; zero OUTLET/fallback applied
- FIXTURES_OK (repair suite + base suite)
- lifecycle: safe kickoff / coach_w_referee (per match preflight)

## Old archive (frozen, not overwritten)

`/tmp/pv_debug/batch_runs/c3_hybrid_shadow_smoke_20260928_191835` remains the pre-repair smoke:

- prior Python dual-impl parity 1731/1733 = 0.9988 (`RUNTIME_OFFLINE_PARITY_FAILED`)
- after C++ replay: **decision 1733/1733 = 1.0**; residual target bit gaps on v1 dumps → **`LOG_PRECISION_PREVENTS_OLD_REPLAY`**
- OUTLET/NO_SUPPORT counts unchanged (5/27); util∧¬safety=19 preserved

## Repair summary

1. MM1/MM2 root cause: `CPP_PYTHON_OPERATION_ORDER` (Python dual-impl) → fixed by C++ dump replay.
2. Serialization: RapidJSON `RawNumber` quoted; final schema uses `hex:` binary64 strings for bit-exact IO.
3. Shared `c3_hybrid_shadow_eval_lib` linked by `sample_player` and `c3_parity_replay` (`-O3 -ffp-contract=off`).
4. `candidate_id` = `r{unum}_g{gen}`; target logged separately.

## RCT status

**Blocked.** Zero treatment. Next step may specify **one** treatment — stratified design points to **stratum B (carrier fallback)** for higher exposure — without freezing PRE_EXPERIMENT here.

## Artifacts

- `C3_PARITY_REPAIR_MANIFEST.json`
- `C3_PARITY_ROOT_CAUSE.md`
- `C3_PARITY_BEFORE_AFTER.json`
- `C3_RUNTIME_PARITY_V2.json`
- `C3_SHADOW_RESULTS_V2.json`
- `parity_mismatch_events/MM{1,2}_*`
- `build/src/c3_parity_replay`
