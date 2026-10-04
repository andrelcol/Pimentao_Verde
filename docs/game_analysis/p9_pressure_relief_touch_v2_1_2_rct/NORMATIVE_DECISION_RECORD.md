# NORMATIVE_DECISION_RECORD — K0 Touch primary outcome V1

**Date context:** 2026-10-03  
**Action:** Create a new K0 Touch-specific frozen primary; do not inherit carry.

## Decisions

1. **Ball, not carrier, for progress**  
   After a relief touch the intended mechanism may include an outlet pass. Carrier identity can change inside the window. Progress must track the ball so a successful pass is not punished and a carrier retreat with a progressive ball is not rewarded incorrectly.

2. **`delta_x >= 0` (with 1e-6 numeric epsilon) is literal nonnegative progress**  
   The alias `RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS` means nonnegative ball progress, not “meaningful” progress.

3. **Zero counts as nonnegative**  
   Holding with `delta_x = 0` satisfies the progress clause. The primary does not require displacement magnitude.

4. **0.5 m is sensitivity `S1`, not primary**  
   Meaningful progress is exploratory monitoring only. It must not be promoted after seeing rates.

5. **−1.5 m is sensitivity `S2`, not primary**  
   Noncatastrophic regression is exploratory. Primary rejects any observable `delta_x < -1e-6` when retention otherwise holds (via FAILURE on the progress clause).

6. **Loss then recovery is FAILURE**  
   “Retained” requires absence of opponent possession/control in the window. Any `OPPONENT_CONTROL` is absorbing for the primary.

7. **Intermediate LOOSE/CONTESTED allowed**  
   Passes and the touch itself can leave the ball briefly loose or contested. Those states do not auto-fail unless still unresolved at `t+10` or opponent exclusive control occurs.

8. **Exclusive team control at t+10 is mandatory**  
   Retention at the end of the window means `TEAM_CONTROL`, not merely “opponent never had it.” Loose or contested at `t+10` is FAILURE.

## Explicit non-inheritance from carry

Carry’s anti-gaming `|delta_x|<0.5` and primary −1.5 m regression fail rule are **not** adopted. They appear only as sensitivities S1/S2.

## Preservation

- Prior `PRIMARY_OUTCOME_CONTRACT_UNRESOLVED` artifacts remain unchanged.
- Actuation protocol, archives, C++, flags, gate, targets, speeds, and physics tolerances are untouched.
