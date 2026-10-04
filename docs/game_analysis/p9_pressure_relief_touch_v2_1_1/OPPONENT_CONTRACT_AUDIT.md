# K0 V2.1.1 Player Integration — Opponent Contract Audit (Etapa 0)

**Verdict:** `K0_V2_1_1_NO_VALID_OPPONENT_CONTRACT_UNRESOLVED`

**Date:** 2026-09-29  
**Scope:** Fail-closed pre-integration audit only. No player hook, no new flags, no smoke, no actuation.

## Frozen offline state (intact)

| Artifact | Check |
|----------|--------|
| `PRECOUNT_PROTOCOL_HASHES.json` → `CONSERVATIVE_GATE_PROTOCOL_V2_1_1.json` | hash match |
| `PRECOUNT_PROTOCOL_HASHES.json` → `OFFLINE_DESIGN_MANIFEST.json` | hash match |
| Offline verdict | `K0_V2_1_1_CONSERVATIVE_GATE_FEASIBLE` |
| Funnel | 47 → 41 → 29 → 23; dry 0.439; 1218 reject |
| Audited server SHA | `e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9` |

Historical V1/V2/V2.1 and V2.1.1 offline artifacts were not modified in this audit.

## Hook order (confirmed in code)

Shadow path `P9PressureReliefTouchK0::shadowMaybeLog` (`src/debug/p9_pressure_relief_touch_k0.cpp`):

1. `wm.self().isKickable()` (P9)
2. C3 hybrid eval → require `NO_SUPPORT_REGION`
3. `evaluateP9PressureReliefTouchK0` (structural prefilter + V1 eligibility; shot/pass/back-pass exclusions inside evaluator)
4. Only if V1 `eligible`: V2.1 gate (today); proposed V2.1.1 would sit here

Shot/pass/safe-back-pass remain higher priority via V1 exclusions / normal offensive tree; V2.1.1 would remain shadow-only after V1 eligibility.

## Offline protocol fixture under review

`invalid_skipped_vacuous_safe` in `script/k0_v2_1_1_conservative_gate_offline.py` / `FIXTURES.json`:

- Input: gate with only `valid=false` opponents (or empty considered set)
- Offline behavior: **SAFE accept** (`CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE`) — vacuous

V2.1 runtime library has the same vacuous pattern: skip `!opp.valid`; if none remain, `any_reject=false` → `v21_eligible=true`.

## Data check (historical 29 V1 eligible)

Archive: `/tmp/pv_debug/batch_runs/c3_hybrid_shadow_smoke_20260928_203614`

| Metric | Value |
|--------|------:|
| V1 eligible | 29 |
| Events with zero usable (finite pos, not `valid=false`) opponents | **0** |
| Minimum usable opponents among V1 eligible | **11** |

Empirically, all frozen offline V1 candidates had a non-empty considered set.

## Code check (guarantee?)

**No code invariant guarantees ≥1 valid opponent on the V1-eligible path.**

Evidence:

1. `pressureAt` (`p9_pressure_relief_touch_k0_eval.cpp`): empty → `99.0`; all `!valid` or `ghost` skipped → min stays huge → race / pressure checks can still pass.
2. V1 eligibility does **not** require a valid non-ghost opponent to exist.
3. Ghosts are skipped for V1 pressure but **are** evaluated by the tackle gate when `valid=true` — so “only ghosts” is not empty for V2.1.1. The empty case is specifically **all `valid=false` or no opponent entries**.
4. Runtime snapshot builds from `wm.opponentsFromSelf()` and sets `valid = p->posValid()` (V2.1 hook). All slots can be `!posValid()` while self remains kickable.
5. Therefore it is **possible** to reach a post-V1 gate with an empty considered set.

## Decision rule (per task)

| Condition | Action |
|-----------|--------|
| Guaranteed ≥1 valid opponent | Document + fixture; proceed |
| Possible to reach gate with zero valid | **Do not** silently change protocol; **do not** vacuous-accept in player; **stop** |

Result: **possible** → stop.

Changing empty-set semantics to fail-closed reject (or requiring ≥1 opponent) would diverge from the frozen offline protocol fixture and requires **V2.1.2 + new offline evaluation**, not a silent V2.1.1 player patch.

## What was not done

- No `p9_pressure_relief_touch_k0_v211_gate_lib`
- No `LogP9PressureReliefTouchK0V211Shadow` flag
- No player hook / dump / smoke
- No actuation / RCT / acquisition
- No commit
- Flags and `/usr/local/bin/rcssserver` untouched

## Next (separate task, if desired)

Open **K0 V2.1.2** offline protocol to resolve empty considered-set semantics (recommended: fail-closed `INVALID_OPPONENT_STATE` or explicit `NO_VALID_OPPONENT`), re-freeze hashes, re-run fixtures/replay/exposure, then revisit shadow integration.
