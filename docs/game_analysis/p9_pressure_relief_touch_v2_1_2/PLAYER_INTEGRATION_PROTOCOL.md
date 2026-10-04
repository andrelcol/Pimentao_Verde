# K0 V2.1.2 Player Integration Protocol (Shadow Only)

## Preconditions (Etapa 0) — verified

| Check | Result |
|-------|--------|
| `OPPONENT_CONTRACT_PROTOCOL_V2_1_2.json` full SHA | `cb5f0b06e6c80633f50418cfc2cbd9fe94a7b14b364c3721938fb9d8729d42fa` |
| `OFFLINE_DESIGN_MANIFEST.json` full SHA | `354fbc905b88ddb94e987ea0f674df4f6f281422e242b0dbf9981eca5b997f55` |
| Frozen offline docs edited? | **No** |
| Audited server SHA | `e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9` |
| Hook order | P9 kickable → C3 `NO_SUPPORT` → V1 exclusions/eligible → **V2.1.2 shadow** → normal tree |

## Shared library

`p9_pressure_relief_touch_k0_v212_gate_lib` (`src/debug/p9_pressure_relief_touch_k0_v212_gate.{h,cpp}`)

Used by: `sample_player`, `k0_v212_fixtures`, `k0_v212_benchmark`, `k0_v212_parity_replay`.

Geometry = V2.1.1; aggregation adds `NO_VALID_OPPONENT` when `evaluated_valid_opponent_count==0`.

`FE_TONEAREST` is **checked**, never globally rewritten by the library.

## Shadow flag

`LogP9PressureReliefTouchK0V212Shadow` default **false** (`setting.h` / `setting.cpp` / `pimentao_verde.json`).

No `Use…V212`. `K0_V212_APPLIED` stays 0. No body command / intention from this path.

## Dump

`type=k0_v212_shadow` with decimal+`hex:` for all parity-critical doubles; logs even when reject / `NO_VALID_OPPONENT`.

## Authorization

Even `K0_V2_1_2_FULL_SHADOW_VALIDATED` does **not** authorize actuation, RCT, or behavioral acquisition.
