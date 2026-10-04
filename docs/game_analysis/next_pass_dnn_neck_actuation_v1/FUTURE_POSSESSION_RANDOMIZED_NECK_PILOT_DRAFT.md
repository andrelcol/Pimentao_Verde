# FUTURE_POSSESSION_RANDOMIZED_NECK_PILOT_DRAFT

Status: `DRAFT_NOT_EXECUTABLE`

Not a manifesto. Not a runner. No RCT implemented here.

## Design sketch

- Unit of randomization: possession episode
- At first eligible event (runtime gates only; no future RCG leakage):
  - Treatment: `DNN_CANDIDATE_ENABLED` (offer into normal neck selector)
  - Control: `NORMAL_NECK` (no DNN candidate)
- Washout until possession change; ≤1 assignment per possession
- Primary intermediate: freshness / geometric coverage of predicted next receiver
- Tactical outcomes (pass completion, progression, score): secondary only
- New `run_id`, ledger, archive; keep `UsePredictionDNN=false`
- Do not force `setNeckAction`; keep candidate-competition semantics
