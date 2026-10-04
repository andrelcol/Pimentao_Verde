# SOURCE_AUDIT — FinalistsAttackInspiredProbe v1

## Scope

Log-only / offline. No offensive preference, formation change, new pass, off-ball movement, or Chain mutation.

## Chain candidate pipeline (mapped)

| # | Question | Answer |
|---|----------|--------|
| 1 | Full candidate list creation | `ActionChainGraph::calculateResultBestFirstSearch` → `M_action_generator->generate` (`action_chain_graph.cpp` ~4351). First-step rows stored in `M_first_step_candidates` (~4565). |
| 2 | Accepted candidates remaining | `graph.firstStepCandidates()` after `ActionChainHolder::update`. Post-search overrides may change `M_best_chain` without pruning the first-step list. |
| 3 | Rejection loci | ActGen filters (`ActGen_DirectPass` + `SimplePassChecker`); search prune (`max_evaluate_limit` / time); post-search overrides (`M_final_choice_reason`). |
| 4 | Observable reject reasons | Final choice reason via `chain_action_final_choice`. Per-candidate ActGen reject reasons are mostly **NOT_OBSERVABLE** without regenerating. Wing reject audit re-runs `StrictCheckPassGenerator::generate` — **forbidden** for this probe. |
| 5 | Scores / components | `ActionChainFirstStepCandidate::evaluation` + optional `gameAnalysisBuildCandidateScoreBreakdown` (read-only recompute). |
| 6 | Tie-break | BFS max-heap by eval; central-lane raw tie-break; `choose_better_action`; one-kick / preference overrides. |
| 7 | Chosen action | `graph.getFirstAction()` / `getAllChain()`; `finalChoiceReason()`. |
| 8 | Pass target / receiver | `CooperativeAction::targetPoint()`, `targetPlayerUnum()`. |
| 9 | Direct / lead / through | Implemented in `StrictCheckPassGenerator`, but default `sample_player` stack uses **`ActGen_DirectPass`** (`"actgenDirect"`). Lead/through often **NOT_OBSERVABLE** unless `description()` exposes them. |
| 10 | Logging side effects | Const-read of `firstStepCandidates()` / `getAllChain()` after update is safe. Must **not** call mutable `StrictCheckPassGenerator::generate` for logging. |

## Safe hook

`logChainKickDecision` in `bhv_chain_action.cpp` after existing probes — append `gameAnalysisLogFinalistsAttackInspiredProbe` when `LogFinalistsAttackInspiredProbe=true`.

## Corridors

Probe freezes CENTER `|y|<=8.5`, HALF_SPACE `(8.5,20]`, WING `>20` (attack frame). Existing game_analysis lane helper uses `|y|<10` center — **not reused** for this probe’s corridor labels.

## Offline evaluator

Pure Python/C++-mirrored hard gates from `SimplePassChecker` constants. Parity checked against logged chain candidates before any `CANDIDATE_GENERATION_GAP` claim.
