# RCT_READINESS_REPORT — K0_V2_1_2

## Verdict

`PRIMARY_OUTCOME_CONTRACT_UNRESOLVED`

## Why

K0 touch preserves candidate id `RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS` but did **not** freeze it (`OUTCOME_DEFINITION_REVIEW.md`; manifest `frozen_in_this_task=false`). The only nearby frozen `OUTCOME_DEFINITION.md` is for **PRESSURE_RELIEF_CARRY** and disagrees on classification-critical rules (anti-gaming `|Δx|<0.5`, progress subject, role of −1.5 m). Conflict fixtures diverge on the same window.

Stop rule applied: no invented freeze; no counting.

## Baseline gate (passed)

- Protocol SHA256: `25d9f5deb591571e1b7495cac3fd4e699f91f703162a8e599dcc393ff36f5baa`
- Actuation: 25 obs; CD 7 / LE 18; physics 0; P9 kickable t+1 25/25
- Shadow: 86; SAFE 84; REJECT 2; decision/diagnostic parity 1.0
- Flags: all false
- Canonical JSON evidence identical archive↔docs (protocol/events/physics/control)

## Not done (by design)

- No primary counts on 25 actuation episodes
- No shadow first-SAFE baseline
- No sample-size from labels
- No C++ / flags / matches / RCT SM / commit

## Next

Freeze a single K0-touch V2.1.2 outcome definition, then re-run observability + RCT design.

## Disk (measure only)

- Free now: **13.53 GiB** (prior note ~13.5 GiB)
- Mean match size (6 slots): **0.154 GiB**
- Nothing deleted

## Processes

- rcssserver: none
- sample_player: none

## Immutability

Actuation protocol and canonical archive JSON evidence were not modified this task.
