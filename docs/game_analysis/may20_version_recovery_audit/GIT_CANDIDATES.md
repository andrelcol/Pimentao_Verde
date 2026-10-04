# Git candidates (May 2026)

## Best reachable snapshot

`2a7d8450f7bd8d2a2727607144e0d67c1fee030f` (2026-05-19 13:30:04 -0300)  
**Adicionando sistema de log** on `feature/game-analysis-logging`.

This is still HEAD. It is the last commit before both victories.

Evidence:

- `src/setplay/bhv_custom_before_kick_off.cpp` encodes the exact 11 BKO coordinates seen in both logs.
- `src/player.conf` uses protocol version 18.
- Identity `Rinobot-Team` is wired through team settings / start scripts.

It is **not** an executable hash. Settings in the working copy and Cursor history diverged after this commit.

## Nearby commits

| SHA | Date | Message | Role |
| --- | --- | --- | --- |
| a43cd43 | 2026-05-19 11:58 | Update team settings | earlier same day |
| a7bf807 | 2026-05-19 13:13 | Ajuste repositorio antigo | parent lineage |
| 86afe15 | 2026-05-19 13:16 | Merge PR smart-shoot-migration | origin/main |
| 2a7d845 | 2026-05-19 13:30 | Adicionando sistema de log | **primary** |

## Dangling / unreachable

- `3897b88` Initial commit (README only) — unrelated.
- `9f93f37` `test` leftover from amend/filter-branch — not a player snapshot.
- 16 unreachable blobs inspected by type/size only; none are a frozen May20 tree.

## Stash

Empty.

## Gap

No commit, stash, or dangling tree dated 2026-05-20. Reconstruction must use 2a7d845 plus a post-commit settings overlay, not a later Git object.
