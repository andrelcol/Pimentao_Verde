# Implementation plan — joint generator v1

**Gate:** offline verdict = `JOINT_USEFUL_REGION_TOO_RARE` → **no C++ generator implementation** in this track.

## Do not do now

- Implement J0 / J1 / J2 in production C++
- Enable F15 or V222
- Freeze a confirmatory RCT / PRE_EXPERIMENT manifesto claiming exposure
- Relax lane / race / progression / onside bars to force enrollment
- Treat RCG proxy offline results as runtime validation

## Required before any future RCT freeze

Ordered blockers (all must pass):

1. **Redesign or re-scope** — new candidate geometry or eligibility definition that can clear pre-registered exposure bars *without* relaxing hard gates; freeze a new `OFFLINE_DESIGN_MANIFEST` before replay.
2. **Implement** chosen generator in C++ only after offline pass.
3. **Full WorldModel dump** per `WORLD_MODEL_DUMP_SCHEMA.json` (complete perceived opponents + teammates + confidence/age).
4. **Runtime/offline parity = 100%** on dumps (not RCG proxy).
5. **Exposure smoke** under production perception (selection rate, dry matches, runner/match balance).
6. **Zero safety violations** (offside / hard-gate) on smoke.
7. **Then** freeze confirmatory RCT manifesto.

## Immediate engineering (non-RCT)

| Step | Owner artifact | Notes |
|------|----------------|-------|
| Keep F15/V222 false | production flags | unchanged |
| Add prospective WM dump (shadow, no apply) | schema above | enables future parity |
| Retain this offline package | `OFFLINE_*.json`, `DESIGN.md` | development evidence |
| Utility PRE_EXPERIMENT | stay `DRAFT_NOT_READY_FOR_RCT` | do not promote |

## If redesigning geometry later

- Still ≤3 generator families; freeze formulas/budget/bars before replay
- Do not use historical primary to pick parameters
- Do not use RCG at runtime
- Re-run robustness + compute budget gates unchanged unless explicitly versioned as v2 design freeze
