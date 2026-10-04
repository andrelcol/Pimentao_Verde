# FINAL_REPORT — P9_PASS_VS_DRIBBLE_PARETO_SHADOW_V1

## Verdict

`P9_PASS_DRIBBLE_PARETO_SHADOW_VALIDATED`

## Hashes (byte-identical after prospective)

| File | SHA256 |
|------|--------|
| SHADOW_PROTOCOL.json | `ce1fd2e774a1d1b18ba9f432ab2e09f5f5187d417c04e88272b5adfe6bb5f78c` |
| COMMON_METRICS_CONTRACT.json | `67f1b29c204236848dde3c46ded876e5abc4b070c6332187c074f849b9136230` |
| PARETO_COMPARATOR_V1.json | `92c6790e01c69a6b2bf871037434900d1ce231bd4675457c7c95a362e806ed6c` |
| PRE_EXPERIMENT_MANIFEST.json | `684218fb99edc72910b4e6d2d44d56189bcbbbf538d7917c5b994af8cef4f2b3` |

## P0 definition

`P0_PARETO_CENTRAL_RELEASE` recommends `PASS_PREFERRED` only when the accepted central/half-space Chain pass is ≥ the real dribble on all of:

1. `progress_x`
2. `pressure_reserve`
3. `bypassed_opponents`

and is **strictly better** on at least one dimension (`eps=1e-9` for float equality only).  
No weighted sum. No cross-dimension compensation. Never applied (`PARETO_APPLIED=0`).

## Fixtures / parity / budget

- `FIXTURES_OK`
- `CPP_REPLAY_PARITY=1.0`
- `COMMAND_INVARIANCE=PASS`
- `CANDIDATE_ORDER_INVARIANCE=PASS`
- p99 ≈ **0.5 µs** ≪ 400 µs

## Historical replay (informative)

- 58/58 structural parse OK
- complete P0 metrics: **0** (`METRIC_NOT_OBSERVABLE` — missing continuous opponent margins in old probe)
- **no retune** from historical outcomes

## Smoke

| | flag | lifecycle | events |
|--|------|-----------|--------|
| A | false | VALID | 0 |
| B | true | VALID | 18 (PASS_PREFERRED raw 2) |

`SMOKE_OK` · `NO_MUTATION` · `PARETO_APPLIED=0`

## Prospective matches

Archive: `~/Desktop/pv_debug_archives/p9_pass_vs_dribble_pareto_shadow_20261004_120918`

| Match | Port | Score (Rino–HELIOS) | Lifecycle |
|-------|------|---------------------|-----------|
| 1 | 49600 | 0–0 | VALID |
| 2 | 49620 | 0–1 | VALID |
| 3 | 49640 | 0–1 | VALID |
| 4 | 49660 | 0–1 | VALID |

W–D–L = **0–1–3** · `STOPPING_RULE_MET` after 4 matches

## Analysis units (first P0-eligible cycle / possession)

- Units: **55**
- `PASS_PREFERRED`: **50**
- `DRIBBLE_RETAINED`: **5**
- Preferred in matches: 1–4 (all four)
- Strict dims among units: progress_x 55 · pressure_reserve 50 · bypassed_opponents 50
- Receivers: 11:18 · 5:10 · 3:7 · 10:6 · others mixed (not single-receiver concentrated)
- Shapes: UNCLASSIFIED 42 · MID_BLOCK 8 · DEEP_BLOCK 5

## Real dribble outcomes when P0 preferred pass

Descriptive only (executed dribble, not counterfactual pass):

- RETAINED_AND_PROGRESSED: 26
- RETAINED_NO_PROGRESS: 8
- NOT_OBSERVABLE_OR_HANDOFF: 16

## Disk / cleanup

- Freed regenerable `/tmp` + caches (vscode-cpptools, tracker3, yarn, selenium, …)
- Free after cleanup ≈ 15+ GiB; see `DISK_CLEANUP_AUDIT.json`
- Historical finalists archive sha256 unchanged

## Ops confirmation

- `LogP9PassVsDribbleParetoShadow=false` (default + repo settings)
- other experimentals false
- `PARETO_APPLIED=0`
- no rcssserver / sample_player / rcssmonitor left running
- no offensive actuation / weight change
- no commit
- next: `FUTURE_P9_PARETO_PASS_ACTUATION_DRAFT.md` (`DRAFT_NOT_EXECUTABLE`)
