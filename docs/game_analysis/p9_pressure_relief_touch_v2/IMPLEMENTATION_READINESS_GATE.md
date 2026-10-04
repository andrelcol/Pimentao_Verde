# K0 V2 — Implementation Readiness Gate

**Task:** certify readiness; implement C++/shadow **only if approved**.  
**Final gate decision:** **STOP — do not implement C++ / flags / smoke.**

## Checklist

| Gate | Result | Artifact |
|------|--------|----------|
| Server provenance (binary ↔ audited source) | **FAIL** `K0_V2_SERVER_PROVENANCE_MISMATCH` | `IMPLEMENTATION_READINESS_SERVER_PROVENANCE.json` |
| Client vs RCG tackle params | PASS (numeric match) | same |
| Continuous upper bound certified | **FAIL** `K0_V2_UPPER_BOUND_NOT_CERTIFIED` | `UPPER_BOUND_CERTIFICATION.md`, `UPPER_BOUND_CERTIFICATION_FIXTURES.json` |
| Event 1218 WM observability separated | PASS (`WM_REPLAY_REJECTED`) | `EVENT_1218_WM_OBSERVABILITY.json` |
| V1 artifacts unmodified | PASS (read-only) | V1 tree untouched |
| No K0 apply in this task | PASS | — |

## Primary stop verdicts

1. `K0_V2_UPPER_BOUND_NOT_CERTIFIED` — discrete `sampled_max` is not a continuous upper bound; false-accept fixture exists.
2. `K0_V2_SERVER_PROVENANCE_MISMATCH` — audited tree `rcssserver-18.0.0` vs runtime/binary `rcssserver-19.0.0`.

Either alone blocks Etapas 1–7. Both apply.

## Not produced (by gate)

- `CPP_IMPLEMENTATION_REPORT.md`
- `CPP_FIXTURES.json`
- `HISTORICAL_PARITY.json` / `PROSPECTIVE_PARITY.json`
- `SHADOW_VALIDATION.json` / `COMPUTE_BUDGET_RUNTIME.json`
- Any C++ evaluator / new flags / smoke

## Preserved

- Offline V2 protocol + `K0_V2_COLLISION_GATE_FEASIBLE` decision record
- V1 `K0_PHYSICS_PREDICTION_FAILED`
- Proposal: `V2_1_CERTIFIED_BOUND_PROPOSAL.md`

## Finalization

- All V1/V2 apply flags remain false (none added)
- C3 apply / F15 / V222 remain false
- No PRE_EXPERIMENT, RCT, long acquire, or commit
