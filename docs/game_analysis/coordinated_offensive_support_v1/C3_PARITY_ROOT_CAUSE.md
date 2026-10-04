# C3 Parity Root Cause

**Status:** repaired — prospective `C3_SHADOW_VALIDATED` (exact parity 1.0)  
**Policy:** serialization/replay only — eligibility, candidates, thresholds, utility, safety, tie-break, fallback semantics, and player behavior unchanged  
**RCT:** blocked

## Frozen mismatches (pre-repair)

| ID | Cycle | Runtime | Offline (Python dual-impl) | First divergent component |
|----|-------|---------|----------------------------|---------------------------|
| MM1_cycle_298 | 298 | OUTLET runner=11 | OUTLET runner=10 | `funnel_util/safe` for runner 11 (runtime 28/11 vs python 29/5) → selection diverges |
| MM2_cycle_967 | 967 | OUTLET runner=10 | NO_SUPPORT (`utility_pass_safety_fail`) | `funnel_util` for runner 10 (runtime 4/2 vs python 1/0) |

Prior aggregate: **1731/1733 = 0.9988** (`RUNTIME_OFFLINE_PARITY_FAILED`).

## Classification

### MM1 — `CPP_PYTHON_OPERATION_ORDER`

- C++ replay of the frozen dump via `evaluateC3HybridDecision` reproduces runtime: `OUTLET_AVAILABLE`, runner `11`, funnel `util=28/safe=11`.
- Python dual-implementation diverged on utility/safety counts; no eligibility/threshold change was required.
- **Fix:** parity oracle is `c3_parity_replay` (same pure evaluator), not Python gates.

### MM2 — `CPP_PYTHON_OPERATION_ORDER`

- Same proof: C++ replay → `OUTLET_AVAILABLE`, runner `10`, funnel `util=4/safe=2`.
- Python path under-counted utility/safety and classified `NO_SUPPORT_REGION`.
- **Fix:** identical to MM1.

### Old-smoke residual — `LOG_PRECISION_PREVENTS_OLD_REPLAY`

- C++ replay on frozen **v1** archive: **decision parity 1733/1733 = 1.0**.
- Continuous target bit-identity on v1 dumps is incomplete (lossy decimal serialization + separate `-O3` object copies historically).
- Old dumps preserved; not rewritten; not used to claim prospective 1.0 by exclusion.

### Prospective serialization — bit-exact

- RapidJSON `Writer::RawNumber` **quotes** in this tree (number-as-string); unsuitable for round-trip.
- v2 dumps store doubles as `"hex:<16 hex digits>"` IEEE754 bit patterns.
- `sample_player` and `c3_parity_replay` link one static lib `c3_hybrid_shadow_eval_lib` (`-O3 -ffp-contract=off`).
- Prospective smoke `..._203614`: decision/target/candidate_id parity **all 1.0** on 4996 events.

## Non-causes (ruled out)

- Not epsilon/threshold relaxation.
- Not intentional tie-break change once funnel counts match.
- Not unordered-container order (opponents sorted; inverted-order fixtures stable).

## Repair surface (allowed only)

1. Pure POD API + `evaluateC3HybridDecision`.
2. `c3_parity_replay` reusing that function (shared lib).
3. Hex bit-pattern JSON doubles + `candidate_id=r{u}_g{i}`.
4. Python analyzer orchestrates schema + subprocess compare.

## Evidence packs

- `parity_mismatch_events/MM1_cycle_298_dump.json`, `MM2_cycle_967_dump.json`
- `script/test_c3_parity_repair_fixtures.py` → `FIXTURES_OK`
- `C3_PARITY_REPAIR_MANIFEST.json`, `C3_PARITY_BEFORE_AFTER.json`
- `C3_SHADOW_VALIDATION_V2.md`
