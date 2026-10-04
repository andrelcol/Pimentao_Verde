# K0 V2.1 Decision Record

**Verdict:** `K0_V2_1_CERTIFIED_GATE_FEASIBLE`  
**Production-ready:** false  
**Compute:** `CERTIFIED_OFFLINE_RUNTIME_BUDGET_PENDING` (`K0_V2_1_COMPUTE_NOT_RUNTIME_COMPARABLE`)

## Immutable history

- V1: `K0_PHYSICS_PREDICTION_FAILED`
- V2 offline: `K0_V2_COLLISION_GATE_FEASIBLE` (sampled_max preserved; not implementation-ready)

## Provenance

`K0_V2_1_SERVER_PROVENANCE_RESOLVED` — isolated `tools/rcssserver-19-audited/bin/rcssserver`.

## Funnel

| Stage | N |
|-------|--:|
| NO_SUPPORT | 47 |
| structural prefilter | 41 |
| K0 V1 eligible | 29 |
| V2.1 eligible | 29 |
| dry rate (structural) | 0.29268292682926833 |

Certificate mix (V1 eligible): outer_safe=29, interval_safe=0,
nominal_threat=0, unc_threat=0, unresolved=0.

## Safety

- Fixtures OK; property false-accepts = 0
- Event 1218 WM reject = True
- Actuation 11: reject=1, accept=10

## Bars

fails=[]

## Next (not this task)

- C++ interval/BnB with runtime-comparable budget
- Shadow-only flags default false
- No apply until compute + shadow validated


## C++ / Shadow closeout

**Verdict:** `K0_V2_1_SHADOW_VALIDATED`

- Interval paths validated (`INTERVAL_PATH_FIXTURES.json`)
- Schema errata recorded (`PROTOCOL_SCHEMA_ERRATA.md`)
- C++ fixtures OK; compute p99 ≪ 400 µs
- Audited server pinned (`SERVER_RUNTIME_PIN.json`)
- Historical parity PASS; event 1218 WM `NOMINAL_TACKLE_THREAT`
- Shadow smoke: zero `K0_V21_APPLIED`; flags remain false
