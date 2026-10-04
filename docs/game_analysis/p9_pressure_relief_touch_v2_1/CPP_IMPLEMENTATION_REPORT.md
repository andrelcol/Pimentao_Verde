# K0 V2.1 C++ Implementation Report

**Date:** 2026-09-29T01:15:03  
**Library:** `p9_pressure_relief_touch_k0_v21_gate_lib`  
**Shared by:** runtime (`sample_player`), `k0_v21_fixtures`, `k0_v21_benchmark`, `k0_v21_parity_replay`

## ETAPA 0

- Interval path fixtures: `INTERVAL_PATH_FIXTURES.json` → VALIDATED
- Schema errata: `PROTOCOL_SCHEMA_ERRATA.md` (SAFE_ACCEPT vs REJECT)
- Preservation hashes recorded; historical V1/V2/V2.1 offline not rewritten

## Algorithm

C1 Hölder outer radius → C2 interval arithmetic (nextafter outward) → C3 BnB
(node_limit=2000, depth_limit=24). Fail-closed on limits.

## Flags (default false)

- `LogP9PressureReliefTouchK0V21Shadow`
- `UseP9PressureReliefTouchK0V21` (never true this task; no KickOneStep apply path)

## Validation

- C++ FIXTURES_OK
- Compute combined p99 = 48.312 µs (budget 400)
- Historical parity PASS (47/29/11; 1218 NOMINAL reject)
- Server pin: tools/rcssserver-19-audited/bin/rcssserver

## Purity

Shadow logs only; `K0_V21_APPLIED` counter remains 0; Use flags false.
