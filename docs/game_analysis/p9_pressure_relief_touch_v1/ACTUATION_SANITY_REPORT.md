# K0 Actuation Sanity Report

## Verdict

**`K0_PHYSICS_PREDICTION_FAILED`**

Mechanical actuation path worked (kick-only, latch, zero intention), but **1/11**
accepted applies exceeded the pre-registered physics tolerances on WM t+1
(ball position / self–ball distance / first-speed estimate). No retune was
performed.

## Archive

- tmp: `/tmp/pv_debug/batch_runs/k0_touch_actuation_sanity_20260928_233848`
- persist: `~/Desktop/pv_debug_archives/k0_touch_actuation_sanity_20260928_233848`

Aborted prior run (premature latch): `..._20260928_233016_ABORTED_LATCH`

## ETAPA 0 — possession episode

Fork from V222 shape; **not** `POSSESSION_EPISODE_SEMANTICS_CONFLICT`.
Errata: intercept-only end reopened episodes after touch; replaced with
`!play_on | opp_kickable | (dist>4 ∧ nearer opp)` after flicker.
See `ACTUATION_PROTOCOL.md`.

## Counts

| Item | N |
|------|--:|
| Phase A k0 shadow events | 1 |
| Actuation log events | 69 |
| **K0_APPLIED** | **11** (≥8 required) |
| Blocked already-applied | 58 |
| Execution failed | 0 |
| Outcomes t+1 | 11 (assoc miss 0) |
| Physics metric fails | 3 (same touch) |
| Touches with any physics fail | 1 |

## Mechanical gates

| Gate | Result |
|------|--------|
| Exactly one kick / apply | pass (all `queued_body_command=kick`) |
| SoccerIntention from K0 | 0 |
| Repeat K0 in episode | 0 (max 1 / episode; 58 blocked) |
| Plan target/first_speed logged | rate 1.0 |
| Lifecycle | ok (support_analysis present) |
| Ball out @ t+1 | 0 |
| Opp kickable @ t+1 | 0 |
| Normal tree hint @ t+1 | 11/11 `normal_tree` |
| Physics within frozen tol | **FAIL** (1 touch) |
| Versioned flags false | pass |

## Physics fail sample

Touch `k0touch-k0poss-live-1218-1218-dir-90_r5.0_k0`:

| Metric | Error | Tol |
|--------|------:|----:|
| ball_pos WM | 0.883 m | 0.35 |
| self_ball_dist | 0.841 m | 0.25 |
| first_speed est | 0.709 m/s | 0.25 |

Remaining 10/11 applies were within tolerance. Fail rate max was pre-registered at **0.0**.

## Observational (not gates)

- P9 kickable @ t+1: 10/11
- Our probable possession @ t+1: 11/11
- t+10 / lead-pass: not used as gates (descriptive hooks only)

## Finalization

| Flag / item | Value |
|-------------|-------|
| UseP9PressureReliefTouchK0 | false (versioned) |
| LogP9PressureReliefTouchK0Shadow | false |
| LogP9PressureReliefTouchK0Actuation | false |
| C3 apply | false |
| F15 / V222 | false |
| PRE_EXPERIMENT / RCT / long acquire | none |
| Commit | none |
| D0 / IntentionDribble | still rejected |
