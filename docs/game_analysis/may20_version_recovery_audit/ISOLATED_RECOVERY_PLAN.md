# Isolated recovery plan (do not execute in this audit)

## Verdict implication

Use Git `2a7d845` as the source tree and Cursor `StC7.json` as the **settings hypothesis**. There is no May20 ELF to copy.

## Isolation

1. Check free disk (~15 GiB at audit time). Do not clone the full dirty tree.
2. `mktemp -d` **or** a new git worktree **outside** this checkout, pointing at `2a7d845` only. Do not create that worktree until a later explicit task.
3. Copy `StC7.json` over `src/data/settings/pimentao_verde.json` **inside the isolated tree**.
4. Do not touch `/home/andrelcol/Desktop/pimentaoVerde` index, flags, or `pimentaoVerde_center_inside_clean`.

## Build / run (future only)

- Compile only in the isolated directory.
- Distinct `rcssserver` ports, log dir under the temp tree, no shared `/tmp/pv_debug` with live experiments.
- Never execute binaries found in Desktop/Downloads as a substitute without hashing against a rebuilt isolated player.

## Comparison set

- May20 candidate (2a7d845 + StC7)
- Current stable committed HEAD (same SHA, different settings)
- Current dirty Pareto/P9 tree (control only; do not mix objects)

Lifecycle: start server → 11 players → monitor optional → scores/disk/monitor → stop all → leave original tree unmodified. Rollback = delete the temp/worktree.

## Still missing for EXACT

- Binary Build ID from 20/05
- Proof settings did not change after 19/05 18:00
- Reproduced claimed formation/team_graphic normalized hashes

No restore, compile, match, or branch in the current task.
