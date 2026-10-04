# V2.2.2 possession-randomized trial — implementation report

**Smoke verdict:** `RANDOMIZED_TRIAL_IMPLEMENTATION_VALIDATED`

## Scope

Implemented the prospective possession-randomized trial per frozen design +
`IMPLEMENTATION_PROTOCOL_V1.json`. Did **not** alter:

- `DESIGN.md`, `PRE_EXPERIMENT_MANIFEST.json`, `RANDOMIZATION_PLAN.json`,
  `OFFLINE_FEASIBILITY.json`
- F15 / first-valid / washout=15 / outcomes
- Versioned flag defaults (remain false)

## Protocol gap closed

Manifest lacked runner↔player index transport. Before any randomized match:

- Wrote `IMPLEMENTATION_PROTOCOL_V1.json` (transport/reservation/persistence only)
- Ledger: append-only JSONL + header, POSIX `flock`, fsync before TREATMENT apply
- Player enrolls under lock; runner initializes header and audits between matches
- Cross-process washout gate: refuse enroll if same-match prior ENROLLED still
  within `eligible + 15 + 15` cycles

## Smoke results (`20260928_031448`)

| Metric | Value |
|--------|------:|
| Matches | 4 |
| Enrolled | 5 |
| Arms | TTCCC (= plan[0:5]) |
| Sequence parity | 100% |
| TREATMENT logs | 2 |
| CONTROL logs | 3 |
| Control contamination | 0 |
| Within-match washout gap | 768 cycles (OK) |

Archive:
`~/Desktop/pv_debug_archives/advanced_support_v222_possession_randomized_smoke_20260928_031448`

## Components

| Piece | Path |
|-------|------|
| Protocol | `IMPLEMENTATION_PROTOCOL_V1.json` |
| Python ledger/SM | `script/v222_possession_trial_{ledger,state}.py` |
| Fixtures | `script/test_v222_possession_randomized_trial.py` → `FIXTURES_OK` |
| C++ | `src/debug/v222_possession_trial.{h,cpp}` + `bhv_offensive_move.cpp` gate |
| Analyzer ITT | `script/analyze_v222_possession_randomized_itt.py` |
| Smoke | `script/smoke_v222_possession_randomized.sh` |
| Prepared acquire | `script/run_v222_possession_randomized_acquire.sh` (**not run**) |
| Smoke manifesto | `SMOKE_MANIFEST.json` |

## Acquisition

30-match acquire **not started**.
