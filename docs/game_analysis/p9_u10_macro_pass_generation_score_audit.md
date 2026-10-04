# P9U10MacroPassGenerationScoreAudit

Offline diagnosis of **p9→u10** Chain pass generation, safety, and selection after
`P9U10MacroHalfSpaceSupportReachStable` V2 sanity.

**No runtime changes.** Script: `script/analyze_p9_u10_macro_pass_generation_score_audit.py`  
Output: `/tmp/pv_debug/p9_u10_macro_pass_generation_score_audit.txt`

## Inputs

| Source | Path |
|--------|------|
| Primary batch (V2 reach-stable) | `/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301` |
| V1 baseline | `/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_sanity_20260630_155036` |
| Reach stability audit | `/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt` |
| Macro shape dryrun | `/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt` |
| Wing trap entry audit | `/tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt` |

## Context from V2 sanity

| Metric | V1 | V2 |
|--------|----|----|
| `reached_slot` | 0 | 43 |
| `trigger_matched` | 27 | 96 |
| macro T-10 at p9 wing | 0% | 32.8% |
| p9→u10 generated / safe / selected | 0 / 0 / 0 | **14 / 3 / 1** |

V2 solved **u10 movement reach**; Chain still rarely uses p9→u10.

---

## A. Code map

### Pipeline

```
bhv_chain_action.cpp
  └─ ActionChainGraph::calculate()
       ├─ ActGen_StrictCheckPass::generate()     [actgen_strict_check_pass.cpp]
       │    └─ StrictCheckPassGenerator::courses() [strict_check_pass_generator.cpp]
       ├─ SampleFieldEvaluator → evaluation per ActionStatePair
       └─ firstStepCandidates → rank → chain_action_candidates log (top N)
```

### Pass generation (`StrictCheckPassGenerator`)

| Stage | Location | Key filters |
|-------|----------|-------------|
| Receiver list | `updateReceivers()` | dist² ≤ 40m; posCount ≤ 10; not offside/tackling |
| Direct pass | `createDirectPass()` | min/max dist; bounds; dangerous area if recv behind near goal |
| Leading / through | `createLeadingPass()` / `createThroughPass()` | angle sweep; nearest-receiver competition |
| Safety | `createPassCommon()` | opponent vs receiver reach → `safeWithNoise()` |

### Safe / rank / selected

| Concept | Definition |
|---------|------------|
| **Generated** | Course exists in `StrictCheckPassGenerator::courses()` → enters Chain candidates |
| **Safe** | `safeWithNoise() && danger() <= 0` |
| **Top logged** | Best N in `chain_action_candidates.top_candidates` |
| **Selected** | Front of best evaluated chain (`chain_action_final_choice`) |

Reasons for `safeWithNoise=false` (from `strict_check_pass_generator.cpp`):

- `opponent_reaches_before_receiver`
- `opponent_same_cycle`
- `opponent_close_to_path`
- `receiver_uncertain`
- `speed_or_distance_limit`

### Macro half-space support

- **Movement only** (`p9_u10_macro_half_space_support.cpp`).
- **Not connected** to `StrictCheckPassGenerator` — passes target **u10 wm position**, not macro pocket / frozen target.

---

## B. Batch summary

| Batch | Overlap events | generated | safe | selected |
|-------|----------------|-----------|------|----------|
| V2 reach-stable | 67 | 14 | 3 | 1 |
| V1 sanity | (fewer overlaps) | 0 | 0 | 0 |

Logs used per overlap cycle:

- `p9_u10_macro_half_space_support_overlap` (p9 wing carrier)
- `p9_u10_macro_half_space_support_audit` (u10 macro, offline T-10/T-8)
- `chain_action_candidates` / `kick_decision` (score, geometry, pressure)
- `cycle_snapshot.jsonl` (follow-up reconstruction)

---

## C. Overlap: macro + p9 wing carrier

**67** p9 wing carrier / kickable overlap events.

| Metric | Value |
|--------|-------|
| u10 dist→p9 avg | **19.4 m** |
| macro active T-10 / T-8 / T-5 | 22 / 22 / 19 |
| u10 lane at carrier | half_space 40, center 27 |
| pass direction | backward 38, forward 18, aligned 11 |

### Cohorts

| Cohort | Count |
|--------|-------|
| no macro, no pass | 44 |
| macro active, no pass | 4 |
| macro close (≤15m), no pass | **5** |
| generated unsafe | 11 |
| safe not selected | 2 |
| selected | 1 |

**Critical:** macro T-10 + u10≤15m → **0% generation** (5 cycles).  
u10 reaches slot in u10 logs, but at p9 carrier moment u10 is still ~19 m away on average.

---

## D. Generation

### By geometry (overlap cohort)

| Cohort | n | gen | safe | sel |
|--------|---|-----|------|-----|
| u10 dist ≤ 20 m | 37 | 5% | 3% | 0% |
| u10 dist ≤ 15 m | 18 | 6% | 0% | 0% |
| u10 dist ≤ 12 m | 9 | **0%** | 0% | 0% |
| macro T-10 | 22 | 59% | 14% | 5% |
| macro T-10 + dist ≤ 15 m | 5 | **0%** | 0% | 0% |

### Why no generation (heuristic)

| Reason | Count |
|--------|-------|
| pass_generator_did_not_consider | 24 |
| backward_or_lateral geometry | 13 |
| too_far (>22 m) | 14 |
| p9_under_pressure | 2 |

### p9 wing — top logged pass receivers

**u10 never appears** in `top_candidates`:

| Receiver | Pass rows in top |
|----------|------------------|
| u11 | 39 |
| u7 | 15 |
| u10 | **0** |

Wing recycle passes target **u11/u7**, not u10 half-space pocket.

### Generated passes profile (n=14)

- **100% backward** (u10.x < p9.x − 0.5)
- u10 lane: center 10, half_space 4
- avg dist: **22.8 m**
- 13/14 with macro T-10 active

Passes are **recycle behind p9**, not forward half-space support.

---

## E. Safety

| | Count |
|---|-------|
| Generated | 14 |
| Safe | 3 (21%) |
| Unsafe | 11 (79%) |

All 11 unsafe are **backward** passes at ~23 m avg — consistent with opponent reach / recycle risk.

`safeWithNoise_reason` not logged on overlap events; infer from direction + distance + existing StrictCheckPass semantics.

---

## F. Selection / score

- **0/14** generated passes appear in `top_candidates`.
- Safe passes vs best dribble score:

| Cycle | pass score | best_dribble | gap | selected |
|-------|------------|--------------|-----|----------|
| 696 | 10.39 | 15.78 | −5.4 | **yes** (pass) |
| 704 | 11.37 | 16.53 | −5.2 | no (dribble) |
| 710 | 10.64 | 17.75 | −7.1 | no (pass to other) |

The one selected pass (696): u10 at **center** (7.5, −8.1), **24.6 m** from p9, macro T-10 offline true, **backward** recycle — not ideal half-space pocket geometry.

**Policy D (virtual +1/+2/+3 score bonus):** none of the 3 safe passes would beat best dribble even with +3.

Dribble wing / pass u11 still dominates selection when p9 is wing carrier.

---

## G. Follow-up (offline reconstruction)

Selected p9→u10 pass, cycle **696**:

| Horizon | kept | lost | trap | stagnant | ball wing |
|---------|------|------|------|----------|-----------|
| +1 | yes | no | no | yes | yes |
| +3 | no | no | **yes** | yes | yes |
| +5 | no | no | yes | yes | yes |
| +10 | no | no | yes | yes | yes |

Pass was selected but context became **trap/stagnant** within 3 cycles — limited tactical value in this instance.

Direct followup logs (`p9_u10_macro_half_space_support_followup`) = 0 due to anchor/cross-process; overlap + kick_decision used instead.

---

## H. Offline policies (diagnostic only)

| Policy | Result |
|--------|--------|
| **A** — current V2 | 14 gen / 3 safe / 1 sel |
| **B** — virtual feasible pocket (≤15m, half_space, mark≥3, forward/aligned, not generated) | **10 events** physically plausible but **0 generated** |
| **C** — safety threshold relax | 11 backward unsafe; relaxing likely increases bad recycle risk |
| **D** — score +1/+2/+3 on safe | **0** would flip to selected vs dribble |
| **E** — abort if geometry fails | **Applies:** close forward pocket not present at carrier time |

---

## I. Final diagnosis

**Verdict: REACH + GEOMETRY (timing mismatch), then GENERATION shape, then SAFETY**

| Question | Answer |
|----------|--------|
| u10 too far at carrier? | **Yes** — avg 19.4 m; ≤15m + macro → 0% gen |
| Marked? | Partial — not primary blocker when close |
| Backward/lateral? | **Yes — 100% generated backward** |
| opponent_can_reach? | **Yes — 79% unsafe** |
| Bad angle? | Backward recycle dominates |
| Pocket not seen? | **Yes — generator uses wm pos, not macro target** |
| Score loses to dribble? | **Yes — u10 never in top; bonus +3 insufficient** |
| Still reach problem? | **Timing:** slot reach ≠ carrier-moment proximity |

Dominant stack:

1. **Timing/geometry** — u10 reaches macro slot asynchronously; p9 carrier finds u10 behind or far.
2. **Generation shape** — when generated, passes are backward recycle, not forward half-space.
3. **Safety** — most backward passes fail safeWithNoise.
4. **Score** — even safe passes score ~5–7 below best wing dribble.

**Not primarily** a missing Chain preference or small score tweak.

---

## J. Recommended next steps

1. **Do not** implement Chain / pass generator / score preference yet.
2. **Macro movement (before Chain):**
   - Slot timing: u10 should be ≤15 m and **forward/aligned** when p9 becomes wing carrier.
   - Consider `dx ≥ 0` or lead slot when p9 is deep wing (avoid backward-only pocket).
   - Widen trigger spread (still 2/5 matches with triggers).
3. **If forward pocket ≤15 m half_space exists but still no pass:**
   - Run **pass-generation diagnostic candidate** sanity (Policy B) — log-only virtual course, no score boost.
4. **If backward recycle is desired:** document as separate recycle line; half-space **support** needs different geometry.
5. **Safety:** only after forward pocket exists — audit `opponent_reaches_before_receiver` on generated courses.
6. **Score preference:** defer until safe forward passes exist; Policy D shows +3 insufficient today.

---

## Run

```bash
python3 script/analyze_p9_u10_macro_pass_generation_score_audit.py
```

Options: `--batch-v2`, `--batch-v1`, `--out`, `--no-v1`.
