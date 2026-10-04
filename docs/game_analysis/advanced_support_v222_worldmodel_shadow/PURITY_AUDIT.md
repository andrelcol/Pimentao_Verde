# F15 / V2.2.2 purity audit (pre-instrumentation)

| Symbol | Classification | Notes |
|--------|----------------|-------|
| `v222EvaluateRegionAwarePocketSearch` | pure / read-only WorldModel | fills `pocket_search_*` only; no accept |
| `v221RejectAlternatePocket` | read-only WorldModel | validators only |
| `v2NearestOpponentToPoint` / `v2NearestTeammateToPoint` | read-only WorldModel | |
| `v22AcceptReachablePocket` | mutates assignment state | sets `target` / pocket_selected |
| `v222TryRegionAwarePocketSearch` | mutates assignment state + logging-only | evaluate → accept → optional dump |
| `v222LogWorldModelShadowEvent` | logging-only | no agent/assignment mutation |
| Control shadow branch in `v22TryReachablePocket` | logging-only | local `V2Assignment shadow`; result not accepted |
| `S_v21_held_assignment` | mutates assignment state | untouched by shadow |
| DebugClient / neck / say | mutates agent | untouched by shadow |

Shadow reuses only evaluate + validators. Application path unchanged when V222=true.
