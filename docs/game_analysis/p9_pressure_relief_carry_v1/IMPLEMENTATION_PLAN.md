# Implementation plan — D0 ONE_ACTION_CARRY (not executed now)

**Specification chosen:** `D0_ONE_ACTION_CARRY` / verdict `ONE_ACTION_CARRY_FEASIBLE`  
**Do not implement in this task.**

## Flag sketch (defaults false)

- `EnablePressureReliefCarry` (OffensiveMove)  
- `LogPressureReliefCarry` (GameAnalysis)  
- Optional: `ApplyPressureReliefCarry` separate from evaluate/log for shadow-first

## Code path (planned)

1. Pure POD evaluate `evaluatePressureReliefCarry(view)` (mirrors offline geometry/gates).  
2. Hook **A** in `bhv_chain_action.cpp` after category known; skip if Shoot/Pass.  
3. Hook **D** in `bhv_basic_offensive_kick.cpp` after passes, before `Body_Dribble`.  
4. Actuation: `Body_Dribble(target, 1.0, maxDashPower*0.6, dash_count=2, dodge=true)`.  
5. Dump schema v1 with hex doubles + candidate_id; `c3_parity`-style replay binary.  
6. No Intention lock (D0). No SAFE_BACK_PASS override.

## Validation ladder

1. Fixtures (threshold, ULP, opponent order, determinism) → FIXTURES_OK  
2. Shadow evaluate+log, apply false  
3. Parity 1.0 runtime↔replay  
4. Prospective smoke: exposure + safety strata + p99  
5. Only then RCT architecture → PRE_EXPERIMENT  

## Explicitly deferred

- D1 lock state machine  
- D2 NormalDribble intention reuse  
- SAFE_BACK_PASS treatment  
- OUTLET (stratum A)  

## Dependencies

- C3 hybrid shadow remains available for stratum gate (`NO_SUPPORT_REGION`)  
- C3 apply remains false  
- F15/V222 false  
