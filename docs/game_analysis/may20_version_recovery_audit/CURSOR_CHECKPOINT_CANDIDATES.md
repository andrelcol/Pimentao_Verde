# Cursor checkpoint candidates

Workspace `b26c1a543420e4e03a8cc0b2693b25c3` maps to `/home/andrelcol/Desktop/pimentaoVerde`. SQLite was opened read-only. Composer headers count is 0. Prompt/token contents were not dumped.

## Only May 2026 local-history file

`src/data/settings/pimentao_verde.json` (history folder `6c8c3c70`).

Timeline vs Git 2a7d845 (13:30:04, UseShootSafe true, UseSmartShoot false, GameAnalysis log false):

1. **NLW0** 13:33 — still UseShootSafe true / UseSmartShoot false, but EnableGameAnalysisLog true (minutes after the commit).
2. **VD18** 14:05 — both shoot flags true.
3. **HR0f** 15:54 — UseShootSafe false, UseSmartShoot true.
4. **StC7** 18:00 — same as HR0f plus `UseSideAwareShootGoal: true`. Last snapshot before Game1 (01:07 next day).

No further settings snapshots exist between 18:00 on 19/05 and the 20/05 matches.

## Missing

- No May snapshots of `src/**/*.cpp`, formations-dt, CMakeLists, teams.conf, or start scripts.
- No chat checkpoint that freezes a full tree.

## Reconstruction possibility

**Partial.** Overlay `StC7.json` onto Git `2a7d845` is the strongest settings hypothesis, not a proven kickoff config. Do not restore these files onto the live tree.
