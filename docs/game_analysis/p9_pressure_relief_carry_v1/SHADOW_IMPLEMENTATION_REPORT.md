# D0 SHADOW implementation report

**Verdict: `D0_ACTUATION_SEMANTICS_CONFLICT`**

## Scope executed

| Step | Status |
|------|--------|
| ETAPA 0 — Body_Dribble semantics audit | **Done** → conflict |
| ETAPA 1 — Preserve frozen artifacts + hashes | **Done** |
| ETAPA 2–7 — C++ evaluator, flags, shadow hook, fixtures, V2 replay, prospective smoke | **Not started** (fail-closed) |

## Why stopped

Frozen D0 requests:

```text
Body_Dribble(target, dist_thr=1.0, power≈0.6*max, dash_count=2, dodge=true)
```

and claims the next cycle returns to the normal Shoot/Pass/Move tree.

Code evidence (`DRIBBLE_PRIMITIVE_SEMANTICS.md`):

- Successful `Body_Dribble` paths call `setIntention(new IntentionDribble2008(..., dash_count, ...))`.
- With `dash_count=2`, up to **two later cycles** can execute intention dashes.
- `doIntention()` runs **after** `doShoot()` but **before** `RolePlayer::doKick`, so a live intention can **block pass/chain** while shoot remains re-checked.

This contradicts the frozen “one action / next cycle normal” causal model.  
Per fail-closed rules: **no silent `dash_count=1`**, **no new primitive**, **no further implementation in this task**.

## Frozen artifact clarification (no retroactive edits)

| Phrase in offline package | Meaning |
|---------------------------|---------|
| `safe events = 41` | Events with ≥1 geometrically hard-safe carry **candidate** |
| `eligible = 35` | Final funnel after SAFE_BACK_PASS / priority pass / no corridor / other exclusions |
| `progress x` / `pressure delta` | **Projected** geometry metrics only — not causal treatment effects |

Hashes recorded before any implementation attempt: `FROZEN_ARTIFACT_HASHES_BEFORE_SHADOW.json`.

## What was not done (by design)

- No `evaluateP9PressureReliefCarryD0` C++ library  
- No `LogP9PressureReliefCarryD0Shadow` / `UseP9PressureReliefCarryD0` flags added  
- No shadow hook in `bhv_chain_action` / `bhv_basic_offensive_kick`  
- No FIXTURES_OK suite for D0 runtime  
- No reprocess of 47 NO_SUPPORT with a new C++ evaluator  
- No prospective smoke  
- No PRE_EXPERIMENT / RCT / long acquire / commit  

## Environment finalization check

| Flag / policy | Required | Status |
|---------------|----------|--------|
| Apply C3 / OUTLET | false | unchanged (prior defaults) |
| F15 / V222 | false | unchanged |
| UseP9PressureReliefCarryD0 | false | **not introduced** |
| LogP9PressureReliefCarryD0Shadow | false | **not introduced** |
| Treatment applied | none | yes |
| Intention installed by D0 | none | yes (no D0 code) |

## Recommended next task (outside this scope)

Choose **one** explicit respecification, then restart shadow validation:

1. Accept multi-cycle `IntentionDribble2008` and redefine D0 ITT/primary accordingly, **or**  
2. Replace actuation with a documented one-cycle kick primitive (`Body_KickOneStep` or equivalent) and re-freeze offline bars.

Until then, D0 remains **not shadow-validated**.
