# OffensiveFormationAndRoleAudit

Offline diagnosis of **why formation and role assignment produce wide attack, isolated p9, absent u10, and low final-third entry** — without changing runtime behavior.

## Context

`CenterInsideSelectionPreference` (PR #2) fixes a **local** center-recycle selection problem. The **macro** attack funnel remains blocked:

- ~95% of possessions never reach dist≤30
- p9 isolated on wing (`pp_lf` home)
- u10 far from p9 (triangle_rate ≈ 0%)
- wing progression lacks central receiver
- ShootGenerator is a symptom, not the root cause

## Scope

| In scope | Out of scope |
|----------|--------------|
| Formation tables (523/433) | Behavior changes |
| Role posts (pp_lf, pp_rf, …) | JSON edits |
| Offensive move / support modules (read-only) | Chain / pass generator / ShootGenerator |
| Prior audit synthesis | New match collection (initially) |
| Macro policy ranking A–F | CenterInside PR changes |

## Parts

| Part | Content |
|------|---------|
| A | Files/configs analyzed |
| B | Current p7–p11 positioning |
| C | Root causes of bad shape |
| D | Link to prior audits + CenterInside PR |
| E | Tactical snapshots (if corpus available) |
| F | Macro policies A–F |
| G | Ranking |
| H | Recommended next step |
| I | Fresh baseline needed? |

## Corpus

Primary (preferred):

`/tmp/pv_debug/batch_runs/helios_baseline_corpus_wing_progression_ext_20260702_171129`

Fallback (if primary missing):

- `center_inside_selection_preference_probe_collect_20260702_234343`
- `center_inside_selection_preference_sanity_20260703_094327`

## References

- `/tmp/pv_debug/offensive_shape_root_cause_audit.txt`
- `/tmp/pv_debug/pass_generation_inside_option_audit.txt`
- `/tmp/pv_debug/center_inside_selection_preference_ab_confirm.txt`
- `/tmp/pv_debug/wing_progression_central_support_dryrun.txt`
- `docs/game_analysis/offensive_shape_root_cause_audit.md`

## Run

```bash
python3 script/analyze_offensive_formation_and_role_audit.py \
  --output /tmp/pv_debug/offensive_formation_and_role_audit.txt
```

Optional batch override:

```bash
python3 script/analyze_offensive_formation_and_role_audit.py \
  --batch-root /tmp/pv_debug/batch_runs/center_inside_selection_preference_probe_collect_20260702_234343
```

## Output

`/tmp/pv_debug/offensive_formation_and_role_audit.txt`

## Key code map (summary)

| Question | Answer |
|----------|--------|
| Why is p9 wide? | `M_tm_post[9]=pp_lf` + F523 Delaunay wing homes; pocket override disabled |
| Why is u10 far? | `pp_rf`/`pp_cf` opposite-side homes; all u10 support flags false |
| Second central man? | Designed: u10 (V1/V2 triangle) — dormant |
| Compact triangle? | `v2_1_persistent_triangle` exists — disabled |
| p7/u11 wings? | pp_lh/pp_rh + pp_cf; unmark/scape only |

## Macro policies (offline)

- **A** Compact front triangle
- **B** U10 second-line runner
- **C** P9 central pin
- **D** Wing carrier central support
- **E** Center breakout follow-up (complements CenterInside)
- **F** Full strategy rewrite (avoid)

## Constraints

- No behavior implementation
- No JSON changes
- No commits in this step
- Do not modify PR #2 (`CenterInsideSelectionPreference`)
