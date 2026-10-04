# PRESSURE_RELIEF_CARRY — Design (spec only)

**Verdict:** `ONE_ACTION_CARRY_FEASIBLE`  
**Chosen specification:** `D0_ONE_ACTION_CARRY`  
**Treatment id:** `PRESSURE_RELIEF_CARRY`  
**Status:** offline specification — **no C++**, **no RCT freeze**, **no matches**

## Hypothesis

When C3 reports `NO_SUPPORT_REGION` and no superior shoot/pass exists, a short controlled carry into the lowest-risk corridor increases chance of retaining possession and non-negative progress vs current P9 behavior — without “always dribble forward.”

## One policy

Unifies shadow labels **CONTROLLED_DRIBBLE** + **LATERAL_ESCAPE** into a single geometric selector.  
Out of treatment: **SAFE_BACK_PASS**, **SHIELD_AND_WAIT**, **NO_SAFE_ACTION** (current behavior).

## Eligibility (all required)

1. P9 kickable  
2. `play_on`  
3. C3 `NO_SUPPORT_REGION`  
4. No priority shoot (approx offline; runtime uses existing shoot path first)  
5. No priority safe pass to **any** teammate  
6. Fallback ≠ `SAFE_BACK_PASS`  
7. ≥1 hard-safe carry corridor  
8. Not mandatory-clear zone  
9. No active trial/outcome window  
10. First eligible eval in possession  

Offline exclusions on V2 archive (47 NO_SUPPORT): `safe_back_pass_preferred` 4, `priority_safe_pass` 2, `no_safe_corridor` 6 → **eligible 35**.

## Candidates

Attack-frame directions: ±90, ±60, ±30, ±15, 0°. Radii: 2.0 / 3.5 / 5.0 m (≤27 raw). Hard gates reject before score. Utility favors pressure relief and dangerous-opponent distance; progression capped; indefinite lateral penalized.

## Duration choice

| Spec | Idea | Offline |
|------|------|---------|
| **D0 ONE_ACTION_CARRY** | One `Body_Dribble`-equivalent (`dash_count=2`, power≈0.6×); next cycle normal | **Selected** — passes all frozen bars |
| D1 SHORT_LOCKED | Lock ≤3 cycles with early release | Same geometry; unnecessary persistence for v1 |
| D2 EXISTING_PRIMITIVE | Full `Body_Dribble` / NormalDribble intention | Feasible; more persistence; not minimal |

## Insertion (future)

After chain category known, only if not Shoot/Pass; else after passes in `Bhv_BasicOffensiveKick` before first `Body_Dribble`. See `CURRENT_P9_DECISION_AUDIT.md`.

## Offline comparison (geometry only)

| Metric | Current | D0 | D1 | D2 |
|--------|---------|----|----|-----|
| Eligible | 0 (no treat) | **35** | 35 | 35 |
| Safe-candidate events | — | 41 | 41 | 41 |
| Dry rate (structural) | — | 0.15 | 0.15 | 0.15 |
| Median progress x (m) | — | 3.03 | 3.03 | 4.33 |
| Median pressure Δ | — | +3.07 | +3.07 | +3.75 |
| Median sideline margin | — | 2.21 | 2.21 | 2.30 |
| Kind mix | CD/LE/SBP shadow | L/D/F ~43/29/29% | same | F higher |
| Runtime p99 (µs est.) | — | 94 | 94 | 121 |

Robustness (D0): selected→empty 0.5%, direction flip 7.2%, gate flip 0.8% (pass).

## Primary (future RCT)

`RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS` (window 10). See `OUTCOME_DEFINITION.md`.

## Explicit non-goals

No implementation, no randomization plan, no PRE_EXPERIMENT, C3 stays shadow/default false, F15/V222 false.
