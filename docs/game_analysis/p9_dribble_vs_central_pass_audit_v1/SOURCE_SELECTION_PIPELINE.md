# SOURCE_SELECTION_PIPELINE — P9 dribble vs central pass

Read-only code map for `P9_DRIBBLE_VS_CENTRAL_PASS_AUDIT_V1`. No behavior changes.

## 1. Who builds the ActionChain

| Stage | Module | Role |
|-------|--------|------|
| Graph search | `ActionChainGraph::calculateResultBestFirstSearch` (`src/chain_action/action_chain_graph.cpp`) | Expands first-step actions, scores with `FieldEvaluator`, fills `M_first_step_candidates` |
| Pass generation | `StrictCheckPassGenerator` / actgen pass courses | Produces Pass cooperative actions with `danger`, `safeWithNoise` |
| Dribble generation | `ShortDribbleGenerator` / `ActGen_ShortDribble` | Produces Dribble actions (`shortDribbleAdvance`, etc.) with race-based `danger` |
| Entry | `Bhv_ChainAction::execute` | Invokes graph, then executes first action of result chain |

Probe logger (`game_analysis_finalists_attack_inspired_probe.cpp`) dumps the **first-step candidate list** with rank by evaluation, plus `final_choice_reason` and selected action fields.

## 2. Best action of the Chain

Two channels:

1. **Safe best (`M_best_chain`)** — first action with `safeWithNoise() && danger() <= 0` whose adjusted evaluation exceeds **`current_evaluation`** (hold / stay). Initial `M_best_chain` is an empty path; if no safe action beats hold, `M_best_chain.empty()` stays true.
2. **Danger best (`M_best_chain_danger`)** — actions that fail the safe predicate; threshold starts at `-1000`.

Then:

- If safe empty → `M_final_choice_reason = "choose_better_from_danger"` → `add_nosafe_to_result()` → `choose_better_action()`.
- Else → `"choose_better_from_safe"` → `choose_better_action()`.

Later optional preferences (line-break, center-inside, penalties) may rewrite the reason when their flags/settings apply. In this archive experimental offensive flags are false.

## 3. Rank of best central pass

In probe logs, `chain_candidates[].rank` is the order of **first-step evaluations**, not “safe-best order”. An accepted central FORWARD pass can sit at rank ≫ 1 while a danger dribble occupies rank 1.

`has_central_forward_accepted` is true iff some Pass has `accepted && corridor∈{CENTER,HALF_SPACE} && direction==FORWARD`, with `accepted = safeWithNoise && danger<=0`.

## 4. Dribble candidate inside the Chain

Yes — dribbles are first-step candidates (`category` Dribble / `route_type` DRIBBLE). Selected P9 body action in the audit cohort is almost always `shortDribbleAdvance` present in that list.

## 5. Order: Chain → pass behavior → dribble behavior → fallback

Inside `Bhv_ChainAction::execute` (simplified):

1. Build / take Chain graph result.
2. Special cut-in / improved dribble hooks (settings-gated).
3. If first action is Pass → pass kick / find-receiver path.
4. If first action is Dribble → `Bhv_NormalDribble` / `Bhv_ImprovedDribble`.
5. Hold / stop / clear fallbacks if execution fails.

For this audit cohort, `final_choice_reason` is only `choose_better_from_danger` or `choose_better_from_safe` — i.e. arbitration **inside** the graph, not a later pass-behavior override of a Chain-top pass.

## 6. Modules that can override

| Module | Can override Chain top? | Observed in 58? |
|--------|-------------------------|-----------------|
| `choose_better_action` | Yes, among result candidates | Possible within channel; selected still a Chain dribble |
| one-kick pass injection | Yes | Not the selected action here |
| line-break / center-inside preference | Yes when active | Reason strings absent |
| `Bhv_NormalDribble` execute failure → fallback | Yes | Not indicated |
| Independent pass behavior ignoring Chain | Would show selected pass ≠ Chain | Not observed for accepted central top |

## 7. Final body command

Logged as `selected_action` / `selected_description` / `selected_target_attack` on the probe event (same decision cycle). Physical server command is not separately mirrored; body semantics inferred from Chain selection + execute path.

## 8. First divergent module (Chain recommendation vs executed)

Operational definition used by the audit:

- If rank-1 candidate is an **accepted central FORWARD pass** but body is dribble → diverge at **post-search selection / execute** (`A_CHAIN_TOP_PASS_OVERRIDDEN`).
- Else if `choose_better_from_danger` → diverge at **safe vs danger arbitration** (pass below hold threshold / safe channel empty).
- Else → diverge at **evaluation ranking inside safe channel** (dribble beats central on FieldEvaluator score).

## Implications for cause classes

- **A** requires accepted central at Chain top, then later overwrite — rare/absent here.
- **B/C** cover in-graph ranking / thresholding while a geometrically accepted central pass exists lower in the list.
- Evaluation scores are comparable on one FieldEvaluator scale; **danger integers are not comparable across pass vs dribble** (`SCORES_NOT_COMPARABLE`).
