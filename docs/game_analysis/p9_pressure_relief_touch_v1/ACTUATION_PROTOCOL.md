# K0 Actuation Protocol — mechanical sanity (not RCT)

**Line:** `K0_ONE_CYCLE_CONTROLLED_TOUCH`  
**Prerequisite:** `K0_SHADOW_VALIDATED`  
**Scope:** limited real apply of `Body_KickOneStep`; no PRE_EXPERIMENT; no RCT; no causal claim.

## Application semantics (frozen)

| Rule | Definition |
|------|------------|
| Max per episode | At most **one** successful K0 per P9 possession episode |
| Body primitive | Exactly one `Body_KickOneStep(frozen_touch_target, frozen_first_speed, force_mode=false)` |
| Intention | **No** `SoccerIntention`; never `setIntention` / `Body_Dribble` / `IntentionDribble2008` |
| Future reserve | None — latch only suppresses re-apply; it never chooses later commands |
| Next cycle | Full normal tree (Shoot → Pass → chain → BasicOffensiveKick) |
| Latch lifetime | `k0_already_applied` stays true until `possession_episode_end` |

Allowed latch state only: `episode_id`, `k0_already_applied`, `applied_cycle`, `touch_id`.

## Possession episode (K0 latch)

### Relationship to V222 detector

Validated V222 SM (`v222_possession_trial`):

| Aspect | V222 (frozen) | K0 (this protocol) |
|--------|---------------|--------------------|
| Start | `ball_dist_to_p9 ≤ 2.5` and carrier unknown-or-9 | First `play_on` cycle with **P9 kickable** while inactive |
| End | `dist>4` + opp nearer **or** `carrier≠9` **or** `!play_on` / restart | **Team** probable-possession ends **or** opp kickable/carrier **or** `!play_on` / ball-out / goal |
| Flicker | gap ≤ 2 cycles before un-enrolled end | Same **FLICKER_GAP=2** — `!kickable` alone does **not** end |
| Purpose | trial enroll / washout | apply latch only |

**Verdict on conflict:** `POSSESSION_EPISODE_SEMANTICS_CONFLICT` does **not** fire.

Rationale: K0 does **not** claim identity with V222 predicates. It **reuses** the validated shape (Idle→Armed→Latched, flicker gap, deterministic `episode_id`) but **forks** start/end to match the required K0 text:

- start = first kickable P9 cycle after inactive;
- end = team possession loss (not “teammate carrier ends P9 episode”);
- explicitly forbids ending solely because P9 lost kickable for one cycle after the touch.

V222 source remains untouched and continues to mean P9-centric trial enrollment.

### Deterministic definitions

```text
our_team_probable_possession =
    self.isKickable()
    OR kickableTeammate != null
    OR (teammateInterceptStep <= opponentInterceptStep AND ball.posCount <= 3)

p9_kickable_carrier =
    self.unum == 9 AND self.isKickable()

possession_episode_start (cycle c):
    play_on
    AND NOT episode_active
    AND p9_kickable_carrier

possession_episode_end (cycle c) while episode_active:
    NOT play_on
    OR game mode in {goal, ball out / kick-in / corner / goal-kick / offside / ... non-play_on}
    OR kickableOpponent
    OR (NOT our_team_probable_possession
        AND last_our_team_ball_cycle >= 0
        AND c - last_our_team_ball_cycle > FLICKER_GAP)
```

`FLICKER_GAP = 2` (same constant as V222). Losing P9 kickable for ≤2 cycles while team still has probable possession **keeps** the episode and the latch.

### Identifiers

```text
episode_id = "k0poss-{match_tag}-{start_cycle}"
touch_id  = "k0touch-{episode_id}-{applied_cycle}-{candidate_id}"
```

## Actuator contract

1. Priority Shoot/Pass already decided (caller filtered).
2. Shared evaluator `evaluateP9PressureReliefTouchK0` produces the plan (**no retune**).
3. `UseP9PressureReliefTouchK0` must be true (runtime isolated only).
4. `k0_already_applied == false`.
5. Execute **exactly**:
   `Body_KickOneStep(dec.touch_target, dec.requested_first_speed, false).execute(agent)`
6. Accept as `K0_APPLIED` only if:
   - `execute() == true`
   - `ballResultPos().isValid()` (rejects Hold/Stop fallbacks that return true without the planned release)
   - queued body command type is `KICK`
   - no `setIntention` on this path
7. On accept: set latch; return true; do not call another body behavior.
8. On `execute() == false` or non-kick fallback: `K0_EXECUTION_FAILED`; do **not** latch; ensure no reliance on partial command; fall through only if no body command was queued.

**Forbidden:** recalculating `touch_target` / `first_speed` in the actuator; `Body_Dribble`; `IntentionDribble2008`; `setIntention`; second body command.

## Flags

| Flag | Default (versioned JSON) | Sanity use |
|------|--------------------------|------------|
| `UseP9PressureReliefTouchK0` | false | Phase B isolated runtime only |
| `LogP9PressureReliefTouchK0Shadow` | false | Phase A |
| `LogP9PressureReliefTouchK0Actuation` | false | Phase B |
| C3 apply / F15 / V222 | false | always |

## Physics tolerances (pre-registered BEFORE matches)

Frozen in `ACTUATION_SANITY_MANIFEST.json`. Derived from RCG quantization (~0.001–0.01), one-cycle server update, kick-rate / accel quantization, and WM perception lag — **not** from observed errors.

| Quantity | Tolerance |
|----------|----------:|
| `ball_pos` WM vs predicted t+1 | 0.35 m |
| `ball_pos` RCG vs predicted t+1 | 0.25 m |
| `self_pos` WM vs predicted t+1 | 0.40 m |
| `self_ball_dist` WM vs predicted | 0.25 m |
| `|ball_speed|` vs requested first_speed (WM vel at t+1 / decay) | 0.25 m/s |

Mechanical gate fails with `K0_PHYSICS_PREDICTION_FAILED` only if **accepted** applies exceed these rates beyond the manifest threshold (see manifest).

## Stopping rules

Stop at first of: **12** valid `K0_APPLIED`, **8** complete matches, or any safety stop.

Safety stops: intention from K0; repeat K0 in episode; >1 body command; plan≠shadow bits; KickOneStep false with partial command; invalid lifecycle; force_play_on; missing time_over; touch↔t+1 association failure; incomplete archive; disk guard; hash divergence; C3 OUTLET/F15/V222 contamination.

## Observational (not gates)

P9 kickable@t+1, team possession@t+1, next-cycle category, lead-pass candidates, t+10 descriptive outcomes — reported, not required for mechanical validation.

## Errata (actuation sanity)

**Observed during Phase B preflight:** using only C3-style
`our_team_probable` (intercept-table) ended the episode within a few cycles
after a successful K0 because the released ball briefly looked like an
opponent race win — which reopened a new `episode_id` and allowed another
K0 while P9 still controlled the same continuous touch sequence.

**Frozen correction (mechanical latch only; evaluator unchanged):**

```text
possession_episode_end while active:
    NOT play_on
    OR kickableOpponent
    OR (ball_dist_to_p9 > POSS_END_DIST=4.0 AND ball_nearer_opponent)
```

Still **does not** end solely because `!p9_kickable` for ≤`FLICKER_GAP` cycles.
`POSS_END_DIST=4.0` and nearer-opponent are the same end geometry frozen in
the V222 possession detector; start remains kickable-first (K0 fork).
This is **not** `POSSESSION_EPISODE_SEMANTICS_CONFLICT` — it reconciles the
required “one K0 per continuous P9 possession” with the validated V222 end
geometry without adopting V222’s `carrier≠9` teammate-end rule.
