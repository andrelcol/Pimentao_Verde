# Target Utility Gate v1 — Design (offline)

## Relationship to V222 close-out

V222 confirmatory RCT is closed (`PRACTICALLY_RELEVANT_EFFECT_NOT_CONFIRMED`). Mechanism diagnosis: **`TARGET_GEOMETRY_BOTTLENECK`**.  
This document designs a **post-F15 utility module** that must not modify F15 generation, validations, or runner actuation.

## Architecture (Etapa 1)

```
WorldModel (cycle) → F15 generate+validate (UNCHANGED) → [primary + valid set]
                                                         ↓
                                              Utility Gate v1
                                                         ↓
                          ACCEPT_PRIMARY | SELECT_EXISTING_ALTERNATIVE | REJECT_NO_USEFUL_TARGET
                                                         ↓
                                              existing apply/hold/release (UNCHANGED)
```

- **No invented targets outside the F15 candidate set** in v1.
- Gate uses only perceived WM quantities available at enrollment (see manifest).
- RCG is for offline audit/proxy only when dumps lack full opponent sets.

## Offline verdict

**`EXISTING_F15_CANDIDATES_INSUFFICIENT`**

Evidence (frozen bars in `OFFLINE_EVALUATION_MANIFEST.json`, replay in `OFFLINE_RESULTS.json`):

| Variant | Accept rate | Useful among accepted | Mean accepts/match |
|---|---:|---:|---:|
| G0 FILTER_ONLY | 0.0 | — | 0 |
| G1 FIRST_USEFUL | ≈0.015 | 0 | ≈0.022 |
| G2 RANK | ≈0.015 | 0 | ≈0.022 |

- Mean F15 **valid** candidates/enrollment ≈ **5.49** (generation is not empty).
- Among 373 valid F15 candidates: onside/reach/pass/shape almost always OK; **lane_ok≈184**; **race_ok≈47**; **lane∧race≈41**; **full hard-pass≈1**.
- Dominant structural conflict: candidates that clear **lane+defender race** fail **progression** (safe points sit regressive relative to P9). Progressive F15 points lose the race/lane.

Therefore: **do not implement G0/G1/G2 as the next ship**. Relaxing utility only to increase accepts is forbidden. Next design must be a **new candidate generator** (separate manifesto), optionally composed with a utility gate once the set contains jointly feasible points.

## Errata absorbed from V222 mechanism report

Team-advance subsample: `mean_ahead_success≈0.56 < mean_ahead_lost≈1.51`; `mean_pressure` is nearest-opponent **distance** (larger ⇒ less crowding). Does not alter geometry bottleneck.

## What was frozen before compare

`OFFLINE_EVALUATION_MANIFEST.json` (with amendment_1 on runner speed proxy 1.0→7.0 for ETA physics consistency with F15 reach≤8 m and 1.5 s window — not tuned on primary outcome).

## Prospective path (not implemented here)

See `PRE_EXPERIMENT_MANIFEST.json`: new generator + possession RCT, new run_id/plan/archive, primary unchanged, control = shadow of the **same new selector**.

## One-sentence implementation directive

**Do not implement a post-F15 utility-only gate on the current candidate set; implement a new prospective candidate generator (with utility constraints in-generator) under a fresh manifesto/RCT.**
