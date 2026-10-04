# PRIMARY_OUTCOME_V1_REPORT

## Verdict

`K0_V2_1_2_PILOT_REQUIRED_BEFORE_RCT`

Prior unresolved verdict **preserved** (byte-identical): `PRIMARY_OUTCOME_CONTRACT_UNRESOLVED`.

## Protocol freeze

- Primary id: `K0_TOUCH_RETAINED_POSSESSION_WITH_NONNEGATIVE_BALL_PROGRESS_AT_10`
- Alias: `RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS`
- SHA256(`PRIMARY_OUTCOME_PROTOCOL_V1.json`) = `77e532ef146ffe2d40026c1ef9cee3bd09b6737a2d731e354d732edf9d4da662`
- Carry contract: cited only; **not inherited**
- `FIXTURES_OK` = true (dual runs identical; RIGHT-side + permutation OK)

## Counts (descriptive only; **no causal comparison**)

### Actuation — 25 `K0_V212_APPLIED`

| Label | n |
|-------|---|
| SUCCESS | 8 |
| FAILURE | 17 |
| NOT_OBSERVABLE | 0 |

- Observable rate: **100%**
- Primary success among observable: **0.32** (Wilson95 ≈ 0.172–0.516)
- Categories: CD 7 / LE 18

### Shadow — first SAFE per P9 possession (n=29)

| Label | n |
|-------|---|
| SUCCESS | 16 |
| FAILURE | 13 |
| NOT_OBSERVABLE | 0 |

- Observable rate: **100%**
- Primary success among observable: **0.552** (Wilson95 ≈ 0.375–0.716)
- Descriptive baseline only; not an effect estimate vs actuation archive

## Sensitivities (exploratory; not primary)

| Metric | Actuation | Shadow |
|--------|-----------|--------|
| S1 meaningful Δx≥0.5 | 0.96 | 0.76 |
| S2 Δx≥−1.5 | 0.96 | 0.90 |
| S3 retention only | 0.32 | 0.59 |
| S4 ball/carrier mean | 4.51 | 3.00 |

## Observability gate

All bars passed (≥95% observable both arms, 100% deterministic dual pass, no unresolved duplicates, zero counted-window overlaps, RIGHT fixtures OK, explicit missing taxonomy unused because missing=0).

## Future study sizing (not confirmatory authorization)

- MDE +15 pp, α=0.05 two-sided, power 80%
- Central baseline ≈0.55 → ~160/arm raw; cluster-adjusted (ICC 0.05) ≈**230/arm**
- ≈24 matches/arm, ≈48 matches, ≈9.6 h, ≈22 GiB with 2 copies ×1.5
- Confirmatory size is large relative to current free disk (~13.4 GiB) and ops load → **pilot randomizado não confirmatório** first

Pilot may validate enrollment, balance, contamination, washout, outcome completeness, ledger/resume, CD/LE exposure. Pilot **cannot** declare efficacy.

Manifest: `DRAFT_PRE_EXPERIMENT_MANIFEST_V1.json` = `DRAFT_NOT_EXECUTABLE`.

## Preservation

- No C++ / flags / gate / targets / speeds / physics / actuation protocol edits
- Archives immutable; no matches; no deletes; no commit
- Unresolved artifacts + conflict fixtures unchanged
