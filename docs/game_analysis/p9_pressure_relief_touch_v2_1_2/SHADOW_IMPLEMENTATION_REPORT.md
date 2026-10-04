# K0 V2.1.2 Shadow Implementation Report

**Verdict:** `K0_V2_1_2_PROSPECTIVE_LOW_EXPOSURE`

**Actuation authorized:** **false**

## What shipped

| Component | Path |
|-----------|------|
| Shared lib | `p9_pressure_relief_touch_k0_v212_gate_lib` |
| Sources | `src/debug/p9_pressure_relief_touch_k0_v212_gate.{h,cpp}` |
| Fixtures / bench / replay | `build/src/k0_v212_{fixtures,benchmark,parity_replay}` |
| Shadow flag | `LogP9PressureReliefTouchK0V212Shadow` (default false) |
| Hook | `P9PressureReliefTouchK0::shadowMaybeLog` → V2.1.2 after V1 eligible |
| Dump | `type=k0_v212_shadow` with decimal+hex fields |

No `Use…V212`. `K0_V212_APPLIED` always 0. No body command / intention from this path.

## Pre-hook regression

- `FIXTURES_OK` (shared lib)
- Historical C++ replay: 47→41→29→**23**; 1218 reject; evaluated_min=11
- Symbol audit on gate `.o`: no sin/cos/tan/pow/hypot/sqrt
- Shared-lib bench p99 ≪ 400 µs
- Frozen offline protocol hashes unchanged

## Prospective smoke

| Arm | Result |
|-----|--------|
| A (flags off) | 0 V2.1.2 events |
| B (C3 on, V212 off) | 0 V2.1.2 events |
| C lifecycle (6× short half_time=25) | **6/6** `valid_complete_match`; 0 V212 events (sparse NO_SUPPORT) |
| C opportunistic (truncated wall-clock) | **8** V212 events; applied=0 |

Opportunistic corpus parity (shared C++ replay): **8/8** bit-exact (decision, reason, limiting unum, evaluated count, hex certificates). Split: 5 accept / 3 envelope reject; evaluated_min=11.

Exposure bars on lifecycle-valid matches unmet within the 6-match budget → `PROSPECTIVE_LOW_EXPOSURE` (allowed).

## Archives

`~/Desktop/pv_debug_archives/k0_v212_shadow_smoke_20260929_final/`
`{infra_short,lifecycle,opportunistic}`

## Non-actions

No actuation, RCT, PRE_EXPERIMENT, long acquisition, or commit. Flags restored false. No leftover smoke servers observed.
