# Resume Implementation Report — V2.2.2 Possession-Randomized Acquire

**Verdict: `RESUME_IMPLEMENTATION_VALIDATED`**

Operational resume only. Plan, outcomes, stopping rule, F15/C++, and randomization are unchanged. No acquire match was started in this task.

## What changed

| File | Role |
|---|---|
| `script/run_v222_possession_randomized_acquire.sh` | `--resume` and `--resume-dry-run`; preserve `run_id`/ledger/budget; start at match 16; refuse block 15; per-match disk guard; rsync without `--delete` |
| `script/v222_possession_randomized_resume.py` | Fail-closed preflight, disk projection, dry-run report, snapshots |
| `script/test_v222_possession_randomized_resume.py` | Fixtures 01–22 + disposable clone recovery cycle |

Fresh acquire path remains available (default, no flags).

## Fail-closed gates

Resume refuses (no auto-repair) when any of:

- `run_id` / tmp / persist / recovery archive paths diverge
- ledger tmp≠persist or ≠ recovery hashes
- plan hash diverge; `recover_next_index≠19`; `plan[19]≠CONTROL_SHADOW`
- matches attempted≠15; next match≠16; block 16 exists; destination is block 15
- trial 18 missing or would be reused
- priors 1–14 missing match dirs
- residual processes / next port occupied
- free space `< 17.434 GiB`
- versioned flags not false

## Budget continuity

- `max_matches=60` absolute
- attempted=15 → remaining=45
- next match folder: `acquire_block_16` only
- match 61 never started (`match_i >= 60` stops)
- original `started_unix` from `ACQUIRE_LAUNCH.json` kept for wall-clock budget
- stopping rule unchanged

## Ledger continuity

- Same ledger directory and `run_id`
- Next enrollment = index **19** = **CONTROL_SHADOW**
- Trial **18** stays `ENROLLED` / `actual_action=PENDING` (ITT missing; not invented)
- No second ledger; no index reset

## Disk guards

- Initial gate: ≥ **17.434 GiB** free (from `ENOSPC_RECOVERY_MANIFEST.json`)
- Before each match: auditable projection `remaining × p90(138665327) × 2 × 1.5` plus emergency floor `2 × max_match(150202081) × 1.5 + 512MiB`
- On failure: `DISK_CAPACITY_GUARD` — no trial consume, no new partial dir

## Persist sync

`rsync -a` only (no `--delete`). Incremental operational copy; historical files not removed by sync.

## Fixtures

`FIXTURES_OK` covering wrong run_id/index/plan, ledger diverge, trial 18 absent/reuse, block 15/16 guards, budget reset, disk, port, processes, dry-run immutability, CONTROL_SHADOW enroll, sequence `plan[19:]`, ITT missing, match 60/61, crash before/after enroll, byte-identical priors, clone recovery → index 20.

## Clone test (mktemp)

Disposable tree: dry-run → simulate enroll 19 → create block 16 → checkpoint → recover index 20; block 15 hash unchanged. Real archive not used for writes.

## Real dry-run

```text
SAFE_TO_RESUME
run_id=v222_poss_rand_acquire_20260928_063627
matches_attempted=15
next_match=16
trials_consumed=19
next_trial=19
next_arm=CONTROL_SHADOW
matches_remaining=45
free_GiB≈19.66  required_GiB=17.434
DRY_RUN_NO_MUTATION_OK
```

Before/after hashes of ledger, recovery manifest, checkpoint, archive sizes, file counts: **identical**. `acquire_block_16` absent.

Machine record: `RESUME_VALIDATION.json`.

## Exact future resume command (not executed here)

```bash
PV_V222_RESUME=1 \
PV_V222_RESUME_RUN_ID=v222_poss_rand_acquire_20260928_063627 \
PV_V222_TRIAL_TMP=/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627 \
PV_DEBUG_ARCHIVE_ROOT=$HOME/Desktop/pv_debug_archives \
PV_V222_RESUME_NEXT_MATCH_INDEX=16 \
PV_V222_RESUME_MATCHES_ALREADY_ATTEMPTED=15 \
PV_PORT_BASE=45300 \
bash script/run_v222_possession_randomized_acquire.sh --resume
```

Dry-run only:

```bash
# same env as above
bash script/run_v222_possession_randomized_acquire.sh --resume-dry-run
```

## Finalization checklist

- [x] No acquire execution / no real block 16
- [x] Real ledger intact (`recover_next_index=19`)
- [x] Trial 19 not consumed
- [x] Versioned flags false
- [x] No commit
- [x] Verdict `RESUME_IMPLEMENTATION_VALIDATED`
