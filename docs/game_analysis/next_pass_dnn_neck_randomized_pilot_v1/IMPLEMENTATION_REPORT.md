# IMPLEMENTATION_REPORT

Integration: `NeckDecisionWithBall::advancedWithBall` via `next_pass_dnn_neck_randomized_pilot`.

Order: eligibility (blind) → presnap log → flocked ledger ENROLLED → reveal arm →
TREATMENT inserts `addTarget(dnn,20)` once; CONTROL shadows without insert.

Primary: `FRESH_TARGETED_PASS_WITHIN_15` from ActionChain Pass + receiver pos_count≤1.

Washout: possession change AND ≥15 cycles since prior enrollment.

Flags default false; env enables isolated runs only.
