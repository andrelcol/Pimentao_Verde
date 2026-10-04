# K0 V2.1 — Certified Continuous Bound (Offline Proposal)

**Status:** PROPOSAL ONLY — not implemented in this task  
**Parent offline verdict (immutable):** `K0_V2_COLLISION_GATE_FEASIBLE`  
**Readiness stop reason:** `K0_V2_UPPER_BOUND_NOT_CERTIFIED` (+ `K0_V2_SERVER_PROVENANCE_MISMATCH`)  
**V1 verdict (immutable):** `K0_PHYSICS_PREDICTION_FAILED`

## Why V2.1

V2’s `upper_bound_threat` is `sampled_max` over center+8 boundary points and 5° body steps. That is not a certified upper bound on the continuous uncertainty set. Accept paths can false-accept (fixture: ball `(1.75,1.25)`).

## Proposed change (offline first)

1. **Rename** V2 sampled quantity to `sampled_max_tackle_probability` in any new protocol text (do not silently redefine V2 artifacts).
2. **Define** `certified_upper_probability` via one approved method:
   - preferred starter: polar cell cover of the position disk + angular cells, with per-cell analytical bound on \(f\) using monotonicity of \(|x|^e,|y|^e\) in body-relative coordinates; **or**
   - interval arithmetic over \((p_x,p_y,\theta)\).
3. **Reject rule (unchanged threshold):** reject iff `certified_upper_probability > 1e-15`.
4. **Server params:** consume live/RCG `ServerParam`; never hardcode `2.0/0.0/1.25/6`.
5. **Provenance prerequisite:** audit `Player::tackle` from a source tree that **matches** the runtime binary (currently `rcssserver-19.0.0`), or rebuild/pin binary to the audited tree. Fail-closed: `K0_V2_SERVER_PROVENANCE_MISMATCH`.

## Versioning

- New protocol id: `COLLISION_GATE_PROTOCOL_V2_1`
- New content hash / `PRECOUNT_PROTOCOL_HASHES` entry
- Do **not** mutate V2 draft JSON in place as if certified

## Required offline rerun before any C++ 

- Recompute fixtures including all certification cases in `UPPER_BOUND_CERTIFICATION_FIXTURES.json`
- Replay 47 NO_SUPPORT / 29 V1 / actuation-11 / event 1218 (RCG GT + WM)
- Recalculate funnel bars; **do not** force `29 V2` if certification changes classifications
- Only then: shared C++ evaluator + shadow flags (defaults false, apply false)

## Explicitly out of scope for this task

- C++ integration
- `UseP9PressureReliefTouchK0V2`
- smoke / prospective / RCT / PRE_EXPERIMENT
- any K0 apply
