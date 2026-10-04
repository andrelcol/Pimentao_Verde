# May 20 Rinobot version recovery audit

**Verdict: `PARTIAL_MAY20_RECOVERY_CANDIDATE_FOUND`**

## Logs

All four files are under `/home/andrelcol/Desktop/elite/`. SHA256 matches the reference:

| File | SHA256 |
| --- | --- |
| Game1 RCG | `7d56206ca75bbc9f78055cade3c418e90cc2936035feba512e8cd438182130c4` |
| Game1 RCL | `284e2701853de7e8253cbd2f8dcf2a2b198516826573ce3dc2b018b169c17e3b` |
| Game2 RCG | `e86cb43e0527551948284dce1c92efd804273e348322e753f4f402c85008df23` |
| Game2 RCL | `ae6fb750ccf9e97c4bccf67405a9a1620875ddf308689e7e2b723ef1c1156ac2` |

Victories confirmed: Rinobot-Team 1–0 TitasDaRobotica (`goal_l` 4177, `time_over` 6000); HELIOS2025 0–1 Rinobot-Team (`goal_r` 5821, `time_over` 6000). Protocol 18 both times. Game2 opponent used version 19.

## Common signature

Same `Rinobot-Team` identity, protocol 18, identical 224 `team_graphic` tiles (join SHA `385b0932…`), identical R-shape BKO (Game2 RIGHT = `-x,-y` of Game1 LEFT). Claimed normalized hashes `6564037c…` / `e017acf3…` were **not** reproduced. Player types **differ** between the two matches.

BKO coordinates are hardcoded in `src/setplay/bhv_custom_before_kick_off.cpp` at HEAD `2a7d845` (SHA `630ba7e2…`), unchanged in the worktree.

## Git

Primary candidate: **`2a7d845` 2026-05-19 13:30** “Adicionando sistema de log”. Still HEAD. No 20/05 commit. Stash empty. Unreachable objects are amend leftovers / README / later experiment blobs, not a May20 tree.

## Cursor

Workspace `b26c1a54…` = this repo. Only May snapshots: `pimentao_verde.json`. Last pre-match: **StC7 19/05 18:00** (UseSmartShoot true, UseShootSafe false, UseSideAwareShootGoal true). No C++ snapshots.

## Binaries / builds / backups

No `sample_player` with mtime 2026-05-20. July copies exist (Build IDs `e96c1602…` / `ff8ae899…`) built from this repo paths but too late. March copy too early. Current builds are Sep/Oct. Timeshift absent. Trash empty of relevant files.

## Best candidate and confidence

**Git `2a7d845` + Cursor `StC7.json` overlay.** Internal confidence: **HIGH** for source/BKO/protocol, **MEDIUM** for settings at kickoff, **LOW** for executable identity. Not `EXACT` (no binary hash; settings not frozen at 01:07/14:22; claimed graphic/formation hashes unmatched). Not Cursor-only reconstruction.

## Available / missing

Available: authenticated logs, full May19 Git tree, settings history, formation C++. Missing: May20 ELF, C++ local-history, Timeshift, matching claimed hashes.

## Potential diffs vs now

Dirty tree vs `2a7d845`: large uncommitted deltas in pass/dribble/shoot/offensive-move/settings/P9. Using the live tree would not replay May20.

## Environment

Disk ~15 GiB free of 238 GiB. Related processes: none (`rcssserver` / players / monitors). Pareto protocol hashes recorded in `CURRENT_STATE.json`. Preexisting dirty tree: **536** short-status lines. **Zero matches, zero restores, zero commits, no branch, index untouched.**

New files only under `docs/game_analysis/may20_version_recovery_audit/`.
