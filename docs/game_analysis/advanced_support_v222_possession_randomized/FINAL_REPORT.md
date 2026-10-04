# V2.2.2 possession-randomized trial — FINAL REPORT

**Verdict:** `PRACTICALLY_RELEVANT_EFFECT_NOT_CONFIRMED`

**Recommendation:** Keep V222 default-off. Primary RD does not clear the pre-registered +15 pp MDE; CI includes 0; randomization test p≈0.60.

---

## Identity

| Field | Value |
|---|---|
| run_id | `v222_poss_rand_acquire_20260928_063627` |
| plan_sha256 | `492595f35f598929206bd9ad565f6e2095f51e4f3130ad1049fa7a6d49e2f437` |
| seed | 20260928 |
| archive (persist) | `~/Desktop/pv_debug_archives/advanced_support_v222_possession_randomized_acquire_20260928_063627` |
| archive (tmp) | `/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627` |
| ledger | same run — append-only, frozen read-only at end |
| smoke | excluded from ITT |

---

## Timeline (operational phases)

### 1. Initial execution

- Fresh acquire launched with `port_base=45300`, `max_matches=60`, wall budget 14 h.
- Matches **1–14** completed with valid referee lifecycle.
- Trials **0–17** enrolled with sequence parity vs frozen plan.

### 2. ENOSPC interruption

- Match **15** started; trial **18** (`TREATMENT_APPLY`) enrolled at cycle 398.
- Archive finalization failed (`cp` ENOSPC); runner log truncated at 4096 B.
- Classification: **`INVALID_ENOSPC_AFTER_ENROLLMENT`**.
- No complete `match_*` dir / RCG for block 15.
- Stopping rule **not** met; halt was external capacity failure only.

### 3. Recovery (read-only audit → resume implementation)

- Documented in `ENOSPC_RECOVERY_MANIFEST.json` / `ENOSPC_RECOVERY_REPORT.md`.
- Resume mode validated: `RESUME_IMPLEMENTATION_VALIDATED` (`RESUME_VALIDATION.json`).
- Policy frozen: reuse same run_id/ledger; next trial **19** = `CONTROL_SHADOW`; never overwrite block 15; trial 18 remains ITT missing.

### 4. Continuation (resume)

- Single session `pv-v222-randomized-resume` (no second ledger / no new acquire).
- First resume wave produced matches **16–18** (no new enrollment until later eligible possession).
- Block **19** ended empty (operational gap, analogous capacity/archive failure); resume annotation advanced to attempted=19 / next=20.
- Trial **19** first enrollment after ENOSPC: **`CONTROL_SHADOW`** on `acquire_block_20` (plan parity OK; control contamination=0; trial 18 unchanged; block 15 preserved).
- Continuation through match **51**.
- Disk capacity guard evaluated before each match; acquire completed without `DISK_CAPACITY_GUARD` stop.
- Stopping rule met: `targets_met_observable_primaries`.

### 5. Combined ITT dataset

- All enrollments **0 … 68** analyzed jointly under pre-registered ITT.
- Trial **18** retained as missing primary (no archive).
- Match 15 retained in operational history (not deleted, not “completed” for referee).
- No post-hoc matching / re-randomization.

---

## Budget and stop

| Metric | Value |
|---|---|
| matches_run (absolute) | **51** / 60 |
| empty blocks (no match dir) | **15, 19** |
| wall clock (start→log end) | ≈ **11.6 h** (under 14 h) |
| resume segment | from match 16/20 onward on same run_id |
| stop_reason | `targets_met_observable_primaries` |
| hard_fail | none |
| EXIT_CODE | 0 |

Stopping rule (unchanged): both arms ≥30 observable primaries **and** ≥10 matches with both arms, or max_matches, or abort.

---

## Randomization / integrity

| Check | Result |
|---|---|
| sequence parity 0…68 vs plan | **True** |
| ledger integrity | **ok** (frozen `a-w`) |
| control contamination | **0** |
| washout violations | **0** |
| referee lifecycle fails (blocks with match dirs) | **0** |
| force_play_on / extras / penalties / golden goal | gated per SafeKickoff protocol |
| trial 18 | `TREATMENT_APPLY`, `actual_action=PENDING`, ITT **missing** |
| trial 19 | `CONTROL_SHADOW` (plan[19]), no real assignment contamination |

Enrolled arms T/C: **34 / 35**.

---

## Primary outcome (ITT, complete-case)

**Name:** `REAL_OPTION_PERSISTED_GE_2`

| Arm | Observable N | Success | Rate |
|---|---:|---:|---:|
| TREATMENT_APPLY | 32 | 9 | 0.28125 |
| CONTROL_SHADOW | 34 | 12 | 0.3529 |

| Estimand | Value |
|---|---|
| RD (T − C) | **−0.0717** |
| Wald 95% CI | **[−0.2955, 0.1521]** |
| Permutation p (two-sided) | **0.603** |
| Pre-registered MDE | +0.15 absolute |
| RD − MDE | −0.2217 |

CI includes 0; point estimate is **below** control; does **not** exceed +15 pp MDE.

### Missing / censored

| Trial | Arm | Reason |
|---|---|---|
| 5 | CONTROL_SHADOW | `H_NOT_OBSERVABLE` |
| 18 | TREATMENT_APPLY | missing archive (ENOSPC block 15) |
| 51 | TREATMENT_APPLY | `H_NOT_OBSERVABLE` |

Sensitivity (treat `H_NOT_OBSERVABLE` as failure): rate_T≈0.273, rate_C≈0.343 — same qualitative conclusion.

### Behavioral classes (finalize)

| Class | Count |
|---|---:|
| A_TARGET_NOT_USEFUL | 40 |
| G_POSSESSION_ENDED_BEFORE_EFFECT | 16 |
| H_NOT_OBSERVABLE | 3 |
| D_OPTION_AVAILABLE_NOT_USED | 3 |
| F_OPTION_USED_AND_PROGRESSED | 3 |
| E_OPTION_USED_NO_PROGRESSION | 2 |
| C_OPTION_TOO_SHORT | 2 |

Dominant mass is `A_TARGET_NOT_USEFUL` / early possession end — not a clean confirmation of durable option creation under treatment.

### Concentration

Enrollments spread across matches 1–14 and 20–51 (see `finalize_summary.json` `concentration_by_match`). No single-match dominance of the primary signal. Matches 15 and 19 contribute operational gaps only.

---

## Secondary notes

- Analyzer ITT used frozen P9 `ANALYSIS_MANIFEST` + possession-trial ledger; no design change post-ENOSPC.
- Partial RD during resume was informational only; stop triggered solely by pre-registered targets.
- Versioned flags remain **false** after acquire (`UseV222PossessionRandomizedTrial`, V222 region pocket, related logs).

---

## Artifacts

- Ledger (read-only): `…/acquire/trial_ledger/`
- Checkpoints: `…/acquire/checkpoints/`
- Finalize: `…/acquire/finalize_summary.json`
- Recovery: `ENOSPC_RECOVERY_*.md/json`
- Resume validation: `RESUME_IMPLEMENTATION_REPORT.md`, `RESUME_VALIDATION.json`
- This report: `FINAL_REPORT.md`

---

## Finalização

- No git commit performed for this acquire close-out.
- Flags default false.
- Match server/team PIDs gone; resume tmux session terminated after `ACQUIRE_COMPLETE`.
- Archive + ledger preserved.

**Do not enable V222 in production/default settings on the basis of this RCT.**
