# Protocol Schema Errata (V2.1)

**Date:** 2026-09-29  
**Scope:** Documentation correction only. Frozen `COLLISION_GATE_PROTOCOL_V2_1.json` is **not** silently edited.

## Defect

`COLLISION_GATE_PROTOCOL_V2_1.json` field `decision_logic.reject_codes` incorrectly lists:

- `CERTIFIED_SAFE_OUTER_RADIUS`
- `CERTIFIED_SAFE_INTERVAL`

Those codes are **SAFE accept** certificates, not rejects.

## Correct taxonomy

### SAFE_ACCEPT (may accept K0 V2.1)

- `CERTIFIED_SAFE_OUTER_RADIUS`
- `CERTIFIED_SAFE_INTERVAL`

### REJECT (must reject K0)

- `NOMINAL_TACKLE_THREAT`
- `UNCERTAINTY_TACKLE_THREAT`
- `TACKLE_BOUND_UNRESOLVED`
- `INVALID_SERVER_PARAMS`

## Offline semantics audit

The offline evaluator (`script/k0_v2_1_certified_gate_offline.py`) treats:

- `resolved_safe=True` only for the two SAFE_ACCEPT codes;
- any other decision as reject (`gate_event.reject=True`).

Historical `OFFLINE_RESULTS.json` funnel counts match this corrected taxonomy
(29/29 V1 eligible accepted via `CERTIFIED_SAFE_OUTER_RADIUS`; event 1218 rejected
as `NOMINAL_TACKLE_THREAT`). No evidence that the misnamed JSON array altered decisions.

**Verdict:** schema errata recorded; **not** `K0_V2_1_PROTOCOL_SEMANTICS_AMBIGUOUS`.
