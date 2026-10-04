# RANDOMIZATION_DESIGN — deferred

**Status:** not executable. Blocked by `PRIMARY_OUTCOME_CONTRACT_UNRESOLVED`.

Prospective sketch (future freeze task only):

- Unit: first V2.1.2 SAFE of a new P9 possession
- Arms: `TREATMENT_APPLY` vs `CONTROL_SHADOW` (1:1 ITT)
- Strata: `CONTROLLED_DRIBBLE`, `LATERAL_ESCAPE` before randomization
- Permuted blocks size 4; ≥256 pregenerated assignments/stratum; new seed before acquisition
- Washout ≥15 cycles; no primary window overlap; one assignment/possession; no rerandomization
- Append-only ledger + `flock`; persistent index across matches/resumes
- New run id / plan / ledger / archive; never reuse V222 ledger
- `Body_KickOneStep.execute()` failure stays on treatment (ITT)

Not authorized for implementation until outcome contract is frozen and observability passes.
