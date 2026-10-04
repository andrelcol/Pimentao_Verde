# Candidate diff summary (not a patch)

Compared **Git `2a7d845` (May19 source candidate)** against the **current dirty worktree** (HEAD is still `2a7d845`; all later work is uncommitted). Nothing was applied.

`git diff --stat 2a7d845` on offensive/settings paths: **45 files, +15774 / −952** in the sampled set (chain_action, move_off, settings, strategy, setting.cpp/h, sample_player.cpp, roles). The full dirty tree is **536** status lines.

## Files / areas changed after May19 commit

- ActionChain: `strict_check_pass_generator` (+575), `pass`, `cooperative_action`, `action_chain_graph` (in broader status).
- Dribble: `bhv_normal_dribble`, `bhv_improved_dribble`.
- Shoot: `shoot_generator` (+685), `bhv_smart_shoot`, `bhv_strict_check_shoot`, `bhv_open_goal_shoot`.
- Offensive move / unmark: `bhv_offensive_move.cpp` (+3819), `bhv_unmark*`, `bhv_scape_voronoi`.
- Settings: `pimentao_verde.json` (+481 in the stat vs commit) plus opponent JSON packs.
- `src/setting.cpp` / `setting.h`, `strategy.cpp`, `role_player.cpp`, `sample_player.cpp`.
- Debug/P9/Pareto/shadow experiments live under untracked `docs/` and extra flags — not in 2a7d845.

## Settings/formations

- Committed May19 settings: UseShootSafe **true**, UseSmartShoot **false**, Formation **523**, GameAnalysis log **false**.
- Cursor StC7 (18:00 May19): UseShootSafe **false**, UseSmartShoot **true**, UseSideAwareShootGoal **true**, GameAnalysis log **true**.
- F523 formation data files were **not** the BKO lineup; BKO is C++ `getPimentaoVerdeRPosition` and is **unchanged** vs 2a7d845.

## What this is not

This is not a May20-vs-May20 binary diff. It is May19 Git vs months of later local experiments. Do not treat the dirty tree as the victory build.
