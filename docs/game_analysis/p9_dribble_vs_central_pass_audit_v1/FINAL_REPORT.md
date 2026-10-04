# FINAL_REPORT — P9_DRIBBLE_VS_CENTRAL_PASS_AUDIT_V1

## Verdict

`P9_DRIBBLE_RANKING_BOTTLENECK`

Mode: `EXPLORATORY_POST_PROBE`. No counterfactual claim that the unused central pass would have produced a better outcome.

## Reproduction

| Metric | Target | Observed |
|--------|--------|----------|
| P9-carrier snapshots | 232 | 232 |
| P9 with central route in Chain | 88 | 88 |
| P9 dribble despite central route | 58 | 58 |

status=`OK` · by_match={"valid_acq_match_1": {"p9": 81, "central": 27, "dribble_central": 13}, "valid_acq_match_2": {"p9": 63, "central": 24, "dribble_central": 14}, "valid_acq_match_3": {"p9": 88, "central": 37, "dribble_central": 31}}

## Snapshots vs episodes

- Snapshots (logging audit set): **58**
- Decision episodes: **58**
- Observable episodes: **58** (≥30 gate; spans ['valid_acq_match_1', 'valid_acq_match_2', 'valid_acq_match_3'])
- Possession clusters with focus: **36**

Episode split follows possession reclustering + body/dribble-target/best-central changes. In this corpus nearly every focus snapshot is its own episode (targets change each cycle).

## Selection pipeline

See `SOURCE_SELECTION_PIPELINE.md`.

- Builder: `ActionChainGraph::calculateResultBestFirstSearch`
- Choice reasons in cohort: `choose_better_from_danger` (31) / `choose_better_from_safe` (27)
- Executing module for body: `Bhv_ChainAction::execute` → `Bhv_NormalDribble` for selected dribbles
- **Override of an accepted central Chain-top pass: 0 episodes (A=0)**
- First divergent stage: safe↔danger arbitration (C) or in-graph evaluation ranking (B)

## Rank / score

- Rank-1 action is DRIBBLE in nearly all episodes; best accepted central median rank **129** (min 25, max 267)
- Median (dribble_score − central_score) ≈ **11.599**
- Eval scores: `COMPARABLE_FIELD_EVALUATOR_SCALE`
- Danger ints: `SCORES_NOT_COMPARABLE` across pass vs dribble

## Validity generation→execution

{"VALID_AT_GENERATION_AND_EXECUTION": 58}

Same-cycle Chain list still shows the accepted central when the dribble is selected → `VALID_AT_GENERATION_AND_EXECUTION` dominates. No separate execution WM stream; RCG not used as WM substitute.

## Central pass utility

{"CENTRAL_PROGRESSIVE_STRONG": 58}

Frozen FORWARD + accepted + CENTER/HALF_SPACE + danger=0 ⇒ `CENTRAL_PROGRESSIVE_STRONG` for all 58 best centrals. Continuous race/path/pressure margins are **not logged** (not invented). Route mix: mostly `LEAD_PASS` (55), rare `THROUGH_PASS` (2) / `DIRECT_PASS` (1).

## Danger semantics

See `DANGER_SEMANTICS.md` + fixtures (`FIXTURES_OK`).

- Pass danger ≠ dribble danger units
- Logger `danger_gt_0` = `safeWithNoise && danger>0` failing `accepted`
- Accepted centrals in this cohort have `danger=0`; many **selected dribbles** carry `danger>0` and win the danger channel

## Dribble outcomes (real)

{"DRIBBLE_RETAINED_AND_PROGRESSED": 30, "DRIBBLE_OUTCOME_NOT_OBSERVABLE": 6, "DRIBBLE_CREATED_LATER_PASS": 17, "DRIBBLE_RETAINED_NO_PROGRESS": 5}

Descriptive only — not a claim the pass would have done better. Favorable counterexamples exist (`DRIBBLE_RETAINED_AND_PROGRESSED`, `DRIBBLE_CREATED_LATER_PASS`).

## Cause classes

{"C_PASS_BELOW_PRIORITY_THRESHOLD": 31, "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS": 27}

- `C_PASS_BELOW_PRIORITY_THRESHOLD` 31/58 (53%): safe `M_best` empty because accepted centrals evaluate below hold/`current_evaluation`; danger dribble selected
- `B_DRIBBLE_RANKED_ABOVE_STRONG_PASS` 27/58 (47%): safe channel active; dribble wins FieldEvaluator vs strong central
- B+C dominate (≥40%, ≥1.5× any other class, all 3 matches) with material `CENTRAL_PROGRESSIVE_STRONG` → ranking bottleneck

## Shape / receivers

{
  "DEEP_BLOCK": {
    "C_PASS_BELOW_PRIORITY_THRESHOLD": 4,
    "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS": 1
  },
  "UNCLASSIFIED": {
    "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS": 17,
    "C_PASS_BELOW_PRIORITY_THRESHOLD": 23
  },
  "MID_BLOCK": {
    "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS": 9,
    "C_PASS_BELOW_PRIORITY_THRESHOLD": 4
  }
}

{
  "11": {
    "C_PASS_BELOW_PRIORITY_THRESHOLD": 10,
    "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS": 7
  },
  "10": {
    "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS": 8,
    "C_PASS_BELOW_PRIORITY_THRESHOLD": 5
  },
  "other": {
    "B_DRIBBLE_RANKED_ABOVE_STRONG_PASS": 12,
    "C_PASS_BELOW_PRIORITY_THRESHOLD": 16
  }
}

Answers (descriptive):
- P9 dribbles with central available for both recv **10** and **11** (and others); not exclusive to one.
- MID_BLOCK leans more **B** (9 vs 4 C); DEEP_BLOCK small-n leans **C** (4 vs 1 B); UNCLASSIFIED remains valid and largest.
- Lead passes dominate suppression exposure vs direct (55 lead-class routes vs 1 direct in quality set).
- Per shape, action comes from **ranking/threshold inside Chain**, not post-Chain override.

## Non-observable

- continuous race/path/pressure/offside margins
- receiver age on candidate rows
- cross-cycle execution revalidation WM
- danger comparability across action types

## Recommendation

Next step (not implemented): **pass-versus-dribble comparator shadow** — `FUTURE_P9_CHOICE_SHADOW_DRAFT.md` (`DRAFT_NOT_EXECUTABLE`). Do not retune weights in that draft. Do not prefer these centrals blindly without comparator evidence.

Preserve prior probe: `MIXED_NO_DOMINANT_ATTACK_BOTTLENECK` + `OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED`.

## Ops confirmation

- zero matches / smoke / acquisition this task
- disk free ≈ 7.7 GiB
- repo defaults: LogFinalistsAttackInspiredProbe / DNN / neck pilots intended false after probe; this task did not flip settings
- archive acquisition copies retain LogFinalistsAttackInspiredProbe=true (historical, read-only)
- no rcssserver / sample_player / rcssmonitor
- archive support_analysis sha256 unchanged vs PRECOUNT_HASHES
- no C++ / settings / formation / Chain behavior edits in this task
- no commit
- task files under `docs/game_analysis/p9_dribble_vs_central_pass_audit_v1/` + analysis/fixture scripts only (dirty tree otherwise pre-existing)
