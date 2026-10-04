# K0 Physics Failure Forensics

## Immutable V1 verdict

**`K0_PHYSICS_PREDICTION_FAILED`** — not reclassified as approved.

Archive (read-only): `/home/andrelcol/Desktop/pv_debug_archives/k0_touch_actuation_sanity_20260928_233848/k0_touch_actuation_sanity_20260928_233848`

## Continuation verdict

**`K0_COLLISION_GATE_REDESIGN_REQUIRED`**

Primary cause: **`UNMODELED_PLAYER_BALL_COLLISION`**

## Divergent event (canonical)

| Field | Value |
|-------|-------|
| touch_id | `k0touch-k0poss-live-1218-1218-dir-90_r5.0_k0` |
| candidate_id | `dir-90_r5.0_k0` |
| cycle plan / RCL / RCG affected | 1218 / 1218 / 1219 |
| side | RIGHT |
| relief_class | LATERAL_ESCAPE |
| first_speed | 0.701573 |
| kick command | power=100.0, dir=1.25278 |
| RCL | `(kick 100 1.25278)` bit-matched |
| plan↔RCG error | **0.884574 m** |
| WM↔RCG t+1 align | **0.016814 m** |

## ETAPA 2 — temporal association

Agent cycle **C=1218** issued the kick; RCL shows `Recv Rinobot-Team_9: (kick ...)` at **1218**;
RCG `(show 1218)` is pre-command; `(show 1219)` is first affected.
Analyzer outcome at cycle 1219 matches RCG team-frame ball within ~0.01–0.05 m.

**No analyzer cycle bug.** Errata: none required for association.
All 11 touches: WM↔RCG t+1 alignment OK.

## ETAPA 3 — coordinates (dir-90)

`dir-90_r5.0` is −90° in the **team** frame (lateral −y with attack +x).
Right-side transform `(x,y)→(−x,−y)` is consistent with approved `dir-90_*` events
in the same sanity (those passed V1 physics). The divergent fail is **not** a
LEFT/RIGHT or degrees/radians bug.

## ETAPA 4 — residual decomposition (divergent)

| Residual | Magnitude | Interpretation |
|----------|----------:|----------------|
| plan → reconstructed effector/nominal | small / model-limited | Plan and kick-only nominal agree in direction of a soft lateral touch |
| **nominal (kick-only) → RCG** | **~0.88 m** | **First abnormal layer** |
| plan → WM (V1 metric) | ~0.88 m | Same failure V1 reported |

The break is between **kick-only server nominal** and **observed RCG**, not in
plan↔command association.

## ETAPA 5 — command

- `Body_KickOneStep` success path (latched K0_APPLIED, `ballResult` valid).
- Logged command equals RCL: power **100**, dir **1.25278**.
- `force_mode=false`; no SoccerIntention.
- No second **our** kick; **opponent tackle** same cycle (see below).
- Power at `maxPower` because incoming ball speed ≈1.6 and redirect accel ≈ saturates.

## ETAPA 6 — server randomness

From RCG header: `kick_rand=0.1`, `ball_rand=0.05`, `team_actuator_noise=0`.

Conservative one-step position envelope (analytical, **not** fit to the 11 outcomes):

| Term | Bound |
|------|------:|
| kick_rand on accel | √2 × 0.1 × 2.7 ≈ **0.382 m** |
| ball_rand on vel | √2 × 0.05 × 3.0 ≈ **0.212 m** |
| **combined** | **≈ 0.594 m** |
| **observed error** | **≈ 0.88 m** |

**0.88 m does not fit** the theoretical noise envelope → randomness **eliminated as primary cause**.

## ETAPA 7 — collision / tackle

At RCG t=1218:

| Actor | Dist to ball | Action |
|-------|-------------:|--------|
| Rinobot 9 | 0.54 m | `(kick 100 1.25278)` |
| **HELIOS 5** | **1.04 m** (< `tackle_dist=2.0`) | **`(tackle 0)`** |

At t+1, ball velocity is redirected inconsistently with a kick-only update;
HELIOS 5 carries tackle-related status flags.

**Predictable?** Opponent distance 1.04 m was in the WorldModel geometry at decision
time. The evaluator’s opp-race gate models inertial t+1 positions, **not** same-cycle
tackle. A possible V2 gate (not implemented): reject when any opponent lies inside
`tackle_dist` (+margin).

## ETAPA 8 — exclusive trait vs 10 passes

Among 11 applies, **only** the divergent touch has both:

1. opponent inside `tackle_dist` at t, and  
2. opponent `(tackle …)` in the same RCL cycle, and  
3. V1 physics fail.

Other `dir-90_*` applies without that tackle pattern stayed inside tolerance.

## ETAPA 9 — classification

| Role | Cause |
|------|-------|
| **Primary** | `UNMODELED_PLAYER_BALL_COLLISION` (same-cycle opponent tackle) |
| Secondary | maxPower saturation context; high incoming ball speed; noise model omission (non-explanatory for 0.88 m) |
| Eliminated | analyzer alignment, RCG parse, coordinate transform, actuator≠plan |

## ETAPA 10 — continuation

**`K0_COLLISION_GATE_REDESIGN_REQUIRED`**

- V1 remains `K0_PHYSICS_PREDICTION_FAILED`.
- Do not approve V1 by errata.
- Any remediation → protocol **V2** + **new** archive (not attached to V1).
