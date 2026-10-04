# V222 Decision Record

**Status:** CLOSED — keep disabled  
**Date context:** post-acquire `v222_poss_rand_acquire_20260928_063627`  
**Primary outcome (unchanged):** `REAL_OPTION_PERSISTED_GE_2`  
**Verdict label:** `PRACTICALLY_RELEVANT_EFFECT_NOT_CONFIRMED`

---

## Hypothesis

Possession-timed application of Advanced Support V2.2.2 region-pocket targeting (treatment) increases the probability that a real pass option to the support runner persists ≥2 cycles during the post-enrollment window, relative to a control that evaluates the same selection logic in shadow without applying assignment.

## Design

- Unit: first F15-selectable P9 possession event per episode rules in the frozen protocol.
- Arms: `TREATMENT_APPLY` vs `CONTROL_SHADOW` (1:1 blocked plan, seed 20260928).
- Analysis: intention-to-treat; missing primary under pre-registered rules (including ENOSPC archive loss and `H_NOT_OBSERVABLE`).
- Stopping: ≥30 observable primaries/arm and ≥10 matches with both arms, or max 60 matches / wall budget.
- Infrastructure docs: `PRE_EXPERIMENT_MANIFEST.json`, `RANDOMIZATION_PLAN.json`, `IMPLEMENTATION_PROTOCOL_V1.json`.

## Result (reproduced from frozen ledger/archive)

| Quantity | Exact value |
|---|---|
| Trials enrolled | 69 (T=34, C=35) |
| Observable primaries | T=32, C=34 |
| Successes | T=9, C=12 |
| Rate T | 0.28125 |
| Rate C | 0.35294117647058826 |
| RD (T−C) | −0.07169117647058826 |
| Wald 95% CI | [−0.2954577100410424, **0.15207535709986583**] |
| CI upper − MDE(+0.15) | **+0.0020753570998658377** (upper bound is *slightly above* MDE; the “+0.15” in rounded reports is cosmetic) |
| Permutation p (two-sided, seed 20260928, 5000 shuffles) | ≈0.605 |
| Sequence parity | 100% |
| Contamination / washout | 0 / 0 |
| Stopping | `targets_met_observable_primaries` at 51 matches |

Missing retained in ITT: trial **18** (ENOSPC, no archive); trials **5** and **51** (`H_NOT_OBSERVABLE`).

## Uncertainty

The CI includes zero and values on both sides of the MDE. The experiment does **not** prove harm, does **not** establish equivalence, and does **not** confirm a practically relevant benefit.

## Decision

**Maintain V222 disabled** (`UseAdvancedOffensiveSupportV222RegionPocket=false`, trial flags false).

Scientific formulation:

> A V222 não demonstrou o ganho mínimo de interesse prático no outcome `REAL_OPTION_PERSISTED_GE_2`. A estimativa não prova dano nem equivalência, mas não sustenta habilitação ou continuação da configuração atual.

## Rejected

- Enabling V222 in default/competition settings.
- Extending the **same** configuration (same F15/V222 pocket params, same primary, same actuation stack) with more matches from this line.
- Replacing ITT with per-protocol as the confirmatory claim.
- Re-defining the primary or windows post hoc.

## Not concluded

- That V222 is harmful in an absolute sense.
- That no offensive-support idea can work.
- That runner actuation or P9 passing is the binding constraint for *this* configuration (mechanism analysis points elsewhere; see `MECHANISM_ANALYSIS.md`).

## Why no extension of the same configuration

1. Confirmatory stopping rule already met.
2. Point estimate and CI fail the pre-registered +15 pp practical bar.
3. Mechanism diagnosis indicates the selected targets are predominantly not useful at enrollment (`A_TARGET_NOT_USEFUL`), so more samples of the same selector are unlikely to change the decision productively.
4. Partial effects during ENOSPC/resume must not drive redesign; the closed ITT already answers the confirmatory question.

## Supporting artifacts / hashes

| Artifact | Role |
|---|---|
| `RANDOMIZATION_PLAN.json` | Frozen sequence (`plan_sha256` = `492595f35f598929…`) |
| `PRE_EXPERIMENT_MANIFEST.json` | Outcomes, stopping, missing rules |
| Acquire ledger `ledger_events.jsonl` / `ledger_header.json` | ITT enrollment (read-only / frozen) |
| `FINAL_REPORT.md` | Acquire close-out |
| `ENOSPC_RECOVERY_*.md/json` | Operational interruption record |
| `RESUME_*` | Resume validation (not a design change) |
| `mechanism_summary.json` | Offline mechanism diagnosis (EXPLORATORY secondaries) |

Runtime settings remain with V222 and trial flags **false**.
