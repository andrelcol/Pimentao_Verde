# K0 V2.1.2 Diagnostic Repair Report

**Verdict:** `K0_V2_1_2_DIAGNOSTIC_SEMANTICS_REPAIRED`  
**Actuation authorized:** **false**

## 0. Pre-change reproduction

Evidence pack SHA256 validated:

```text
9d96c0223f7d1d931baf0bec95e2587ae1d6e730476758b04a526c133124020d
```

| Metric | Observed | Expected |
|--------|---------:|---------:|
| events | 86 | 86 |
| accepts / rejects | 84 / 2 | 84 / 2 |
| decision mismatches | 0 | 0 |
| limiting diagnostic mismatches (unum) | 84 | 84 |
| reported limiting | 1→84, 10→2 | same |
| true limiting | 6→28, 2→24, 5→13, 10→13, 8→8 | same |
| true margin min / p10 / med / p90 / max | -9.53254 / 15.2147 / 33.48515 / 74.21785 / 161.508 | same |
| nonpositive margins | 2 | 2 |

Example 904: reported unum=1 margin≈1600.83; true unum=5 margin≈40.4846.

Protocol frozen before C++ edit: `DIAGNOSTIC_REPAIR_PROTOCOL.json`, `DIAGNOSTIC_REPAIR_PRECHANGE_HASHES.json`.

## 1. Corrected definition

```text
signed_margin_i = lower_d2_i - upper_threshold_d2_i
limiting = argmin(signed_margin_i), tie-break ascending unum
```

Decision aggregation by worst `CertificateType` is **unchanged**. Only diagnostic aggregate fields changed.

Special cases: `NO_VALID_OPPONENT` / `INVALID_SERVER_PARAMS` → limiting null; validation failures use `failure_opponent_unum`, never overload `limiting_opponent_unum`.

Logger schema: `k0_v212_shadow_v2` (v1 readable; v1 limiting on accepts untrusted).

## 2. Decision before / after

```text
decisions unchanged = 86/86
accepts = 84
rejects = 2
diagnostics corrected = 86/86
```

Any decision divergence would have stopped with `K0_V2_1_2_DIAGNOSTIC_REPAIR_DECISION_REGRESSION`.

## 3. Limiting distribution (after)

```text
6:28
2:24
5:13
10:13
8:8
```

## 4. True margins

All 86:

```text
min ≈ -9.53254
p10 ≈ 15.2147
median ≈ 33.48515
p90 ≈ 74.21785
max ≈ 161.508
nonpositive = 2
```

First SAFE event per possession (n=29) — diagnostic only, **no new threshold**:

```text
min ≈ 3.3419
p10 ≈ 14.59482
median ≈ 36.3419
p90 ≈ 61.13454
max ≈ 161.508
```

## 5. Fixtures

```text
FIXTURES_OK
decision permutation mismatches = 0
limiting permutation mismatches = 0
margin permutation mismatches = 0
```

Includes two-SAFE closer-limits, permutation, exact-tie lower unum, one/two rejects, NO_VALID null, INVALID failure_unum, event 904, both prospective rejects, random permutation bit-equality, RCG↔WM coordinate negation check.

## 6. Benchmark

Shared-library microbenchmark (synthetic empty/one/eleven):

```text
combined_p99_us ≈ 5.07  (budget 400)  PASS
```

Prospective corpus `gate_runtime_us` already observed (86 events, unchanged by diagnostic-only repair):

```text
p99 ≈ 209.765 µs
max ≈ 443.902 µs
budget p99 = 400 µs
```

Max above 400 is **not** an automatic fail; frozen bar is p99. Both reported.

## 7. Hashes (object change is diagnostic-only)

| Artifact | Before | After |
|----------|--------|-------|
| `p9_pressure_relief_touch_k0_v212_gate.cpp` | `31c935e6594c867b93edce52457eaacf875e05fb6b776cc7843968aaaaf34484` | `870a06d1f63b15a29bcc79aebbd58aa18b868c4068c5fbfd7746d2424d111aa2` |
| `p9_pressure_relief_touch_k0_v212_gate.h` | `73bf2fa351e1afe3c84d1554141e25e51b8017f9983b4d67fad68e3e5b02ae06` | `326cb0262fa6f06a7deba85e544b5d8eae94795791ba9626d46fe61e887ef547` |
| gate `.o` | `081544856c8b8874aa66bebf1d51778ce210443b526e2420c664c352e3f65507` | `7aa062a460c9faa49658d6221dfb75c156f133b3659cfa5a545ab3678e94d600` |

Hash delta is exclusively from limiting diagnostic selection + aggregate margin fields. Geometry / accept-reject path unchanged on the 86-event corpus.

## 8. Possession / latch exposure (estimate only)

```text
86 events
29 possession_ids
29 first events / 29 first SAFE
match exposure if latch reused: 7 / 13 / 9
```

Future latch must set only after `Body_KickOneStep.execute()` success. **Not implemented** here.

## 9. Flags / servers

```text
UseP9PressureReliefTouchK0 = false
UseP9PressureReliefTouchK0V21 = false
LogP9PressureReliefTouchK0V212Shadow = false
rcssserver / sample_player = none active
```

## 10. Artifacts

- `DIAGNOSTIC_REPAIR_PROTOCOL.json`
- `DIAGNOSTIC_REPAIR_PRECHANGE_HASHES.json`
- `LIMITING_DIAGNOSTIC_ERRATA.md`
- `DIAGNOSTIC_FIXTURES.json`
- `DIAGNOSTIC_REPLAY_BEFORE_AFTER.json`
- `COORDINATE_FRAME_AUDIT.md`
- `ACTUATION_EXPOSURE_SUMMARY.json`
- `DIAGNOSTIC_REPAIR_REPORT.md` (this file)

Prior full-shadow reports preserved; see errata for reinterpretation.
