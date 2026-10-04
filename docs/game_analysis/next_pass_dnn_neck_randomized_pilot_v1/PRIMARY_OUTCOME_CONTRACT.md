# PRIMARY_OUTCOME_CONTRACT — FRESH_TARGETED_PASS_WITHIN_15

Frozen before first enrolled trial. ITT by assigned arm.

## Primary name

`FRESH_TARGETED_PASS_WITHIN_15`

## Window

Enrollment cycle `t0` inclusive through `t0+15` inclusive (15 cycles after enrollment).

## SUCCESS (all must hold)

1. The enrolled carrier executes a body action classified as **pass** within the window.
2. `receiver_unum` is valid (1–11) and is a teammate.
3. At the pass decision cycle, the carrier WorldModel representation of that receiver has `pos_count <= 1`.

## FAILURE (observable)

Any of:

- no pass within 15 cycles;
- possession lost/ended before a SUCCESS pass;
- pass with stale receiver (`pos_count > 1`);
- shot / dribble / hold-recycle without pass until window end;
- tackle/turnover / ball out ending possession;
- a different carrier executes the pass;
- kick without valid receiver for behavioral reasons.

"No pass" is FAILURE, never NOT_OBSERVABLE.

## NOT_OBSERVABLE (instrumentation only)

- WorldModel / body decision dump absent;
- lifecycle truncation prevents completing the window;
- log corruption;
- irrecoverable inconsistency among records.

## Pass classification contract (internal primary; RCL/RCG validation)

Primary source: enrolled carrier's ActionChain / cooperative action at decision cycle.

| Label | Internal rule |
|------:|---------------|
| pass | `CooperativeAction::Pass` selected as first chain action AND `targetPlayerUnum` in 1..11 teammate |
| shoot | `CooperativeAction::Shoot` selected |
| dribble | `CooperativeAction::Dribble` (or equivalent dribble kick) selected |
| clear | clear / advance-without-receiver kick selected |
| hold | hold ball / no kick release |
| kick_no_receiver | kick-like action without valid teammate receiver unum |

### Divergence rule (frozen)

If internal classification says **pass** with valid receiver, but RCL/RCG later shows no teammate kickable/receive within 8 cycles of the kick:

- keep internal label for primary SUCCESS/FAILURE freshness test;
- mark `rcl_validation=DIVERGE_NO_RECEIVE` as secondary integrity flag;
- do **not** reclassify primary after seeing arm.

If internal says non-pass but RCL shows a completed pass by the enrolled carrier in-window:

- primary remains FAILURE (internal is source of truth for decision);
- mark `rcl_validation=DIVERGE_PASS_EXTERNAL` secondary.

## ITT rule

`OFFERED_NOT_SELECTED` on TREATMENT remains TREATMENT.
CONTROL never inserts the candidate.
