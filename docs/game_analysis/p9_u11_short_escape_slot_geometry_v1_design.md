# P9 U11 Short Escape — slot_geometry_v1 Design (Dry-Run)

Offline design for the next positional iteration of **u11 short escape + unmark assist**.
No runtime behavior change in this phase.

**Reference batch:** `/tmp/pv_debug/batch_runs/p9_u11_short_escape_unmark_sanity_20260629_135706`  
**Dry-run script:** `script/analyze_p9_u11_short_escape_slot_geometry_v1_dryrun.py`

---

## 1. Context

### Prior unmark sanity (9×120s vs HELIOS)

| Metric | Before unmark | After unmark |
|--------|---------------|--------------|
| reached | 5 | **17** |
| releases `target_marked` | 83 | **0** |
| pocket@+3 | 0 | **3** |
| `no_unmark_candidate` | — | **51** |
| chain `receiver_marked` | 41 | **66** |
| generated / safe | 41.3% / 11.5% | 20.2% / 8.5% |
| selected natural | 5 | 2 |
| trap@+3 (followup proxy) | 0 | 18 |

### Diagnosis

Unmark assist solved **sustentação** and **release por `target_marked`**, but:

1. **Slot mark ≠ receiver mark** — target slot median ~3.9 m while u11 actual median ~2.1 m at chain evaluation (`receiver_marked`).
2. **`no_unmark_candidate`** — 51 releases when retarget grid cannot beat current mark by >0.05 m (median base/target mark ~3.86 m, above `heavy_mark=3.0` but below chain threshold ~5.0 m).
3. **Pass geometry** — 41/66 `receiver_marked` followups have `pass_direction_class=backward`.
4. **Deep inward rarely wins today** — retarget picks `dx=3,in=10` in 55/106 logged retargets; grid has no inward ≥14.

Next bottleneck: **geometria do slot + critério de escolha**, not Chain scoring/preference.

### Constraints (unchanged)

- `UseP9U11ShortEscapeSupport=false` and `UseP9U11ShortEscapeUnmarkAssist=false` remain JSON defaults.
- No preference, presupport_u10, bonus, cap, pass generator, or ShootGenerator changes.
- This document is design-only; implementation follows a separate sanity.

---

## 2. Where candidates are generated today

All logic lives in `src/move_off/p9_half_space_support.cpp`.

### 2.1 Slot geometry primitive

```cpp
computeU11ShortEscapeSlot(p9_pos, dx, inward)
```

- `x = p9.x + dx`
- `y = inwardYPos(p9.y, inward)` with fallbacks when still on same wing (`inward+2`, clamp at |y|≤18).
- Field clamp: x∈[-52,52], y∈[-33,33].

### 2.2 Initial assignment — `selectU11ShortEscapeTarget()`

Called at assignment **create**. Picks candidate with **maximum `mark_dist`** among valid slots.

| # | dx | inward | tag |
|---|-----|--------|-----|
| 0 | base (3) | base (8) | `base` |
| 1 | 3 | 10 | `inward_plus2` |
| 2 | 3 | max(3, 6) | `inward_minus2` |
| 3 | 5 | 8 | `dx_plus2` |
| 4 | 4 | 8 | `dx_plus1` |
| 5 | 3 | 8 | `dx_zero` |

Validity (`u11SlotValid`): lane `half_space` or `center`; p9→slot 7–18 m; not backward; shift ≤18 m; offside; reject if mark < heavy_mark (3.0).

### 2.3 Unmark retarget — `tryU11MarkEscapeRetarget()`

Called when assignment active and target marked (non-heavy), during handoff suppression window.

| # | dx | inward | observed picks (106 retarget logs) |
|---|-----|--------|-------------------------------------|
| 0 | 3 | 8 | 8 |
| 1 | 3 | 10 | **55** |
| 2 | 3 | 6 | — |
| 3 | 4 | 8 | 22 |
| 4 | 2 | 8 | — |
| 5 | 4 | 6 | 11 |
| 6 | 2 | 10 | 10 |

Validity (`u11UnmarkAssistSlotValid`): stricter than create — **half_space only**; p9→slot 7–18 m; forward x; **not same wing**; shift ≤22 m; not congested; not heavily marked; **`mark_dist > current_mark + 0.05`**.

Selection rule: **max mark_dist only** (same as create path).

### 2.4 Release when retarget fails

`release_reason=no_unmark_candidate` — logged 51 times.  
Observed: median mark ~3.86 m; `candidate_count` **not logged on release events**; `handoff_window_active=false` on all 51 releases.

---

## 3. slot_geometry_v1 proposal

### 3.1 Expanded inward grid

Keep base parameters: `dx=+3`, `inward=8`, `hold=8`, `extend_on_p9_carrier=true`, `extend_cycles=3`, `heavy_mark_dist=3.0`.

**Add inward deltas** relative to base inward=8:

| Delta | inward | Role |
|-------|--------|------|
| +6 | 14 | shallow cut toward half-space |
| +8 | 16 | default deep cut |
| +10 | 18 | max inward before clamp pressure |
| +12 | 20 | aggressive unmark (clamp may nudge y) |

Applied on **both** create and unmark paths, with dx variants `{2, 3, 4}` on unmark only.

**Full v1 unmark grid:** 19 candidates (7 current + 12 new).  
**Full v1 create grid:** 10 candidates (6 current + 4 inward-only at dx=3).

### 3.2 Scored selection (replace mark-only max)

Composite score per valid candidate (higher = better):

```
score = 2.5 * mark_score
      + 1.5 * pass_util
      + 1.2 * forward_bonus
      + 1.0 * lane_clear
      + 0.8 * reach_bonus
      - 1.5 * lateral_pen
      - 1.0 * wing_trap_pen
      - 2.0 * backward_pen
```

| Term | Definition |
|------|------------|
| `mark_score` | `min(1, mark_dist/8)` if mark≥5 else `0.5 * mark/5` |
| `pass_util` | Gaussian peak at p9→slot 12 m (σ=4) |
| `forward_bonus` | +1 forward, +0.2 lateral, −1.5 backward (pass_dx from **ball**) |
| `lane_clear` | ball toward slot in 2 steps + pass angle ≤110° |
| `reach_bonus` | 1.0 if u11 reaches slot within `hold_cycles` (shift/1.05), else decay |
| `lateral_pen` | \|pass_dy\|/(\|pass_dx\|+1) when pass_dx<1.5 |
| `wing_trap_pen` | slot still near wing while \|p9.y\|>15 |
| `backward_pen` | hard flag if pass_dx<−0.5 or slot.x < p9.x−0.5 |

**Hard gates (unchanged):** half_space, p9 dist 7–18 m, not same wing, not heavily marked, shift limits, congestion.

**Tie-break:** higher `mark_dist`, then lower `shift_required`, then prefer dx=3.

### 3.3 Expected behavioral shift

| Current | v1 |
|---------|-----|
| Pick max mark at slot point | Pick best tradeoff mark + pass forward + reach |
| Favors `in=10` at dx=3 (55/106 retargets) | May shift to dx=4/in=14–16 when forward pass + mark proxy better |
| Ignores backward pass from ball | Penalizes backward/lateral-heavy slots |
| Ignores u11 reach time | Requires reachable within hold window |

Dry-run on logged retarget windows: **mark-only vs composite pick differs in 76/106 (72%)** events.

---

## 4. Dry-run results (offline proxy)

Run: `python3 script/analyze_p9_u11_short_escape_slot_geometry_v1_dryrun.py`

### 4.1 Improvement windows extracted from logs

| Source | Count | Meaning |
|--------|-------|---------|
| `no_unmark_candidate` | 51 | Retarget grid exhausted |
| `chain_receiver_marked` | 72 | Chain rejects p9→u11 |
| `assignment_created_low_mark` | 86 | Created slot mark <5 m |
| `pocket_miss_p9_plus_3` | 8 | Handoff extended, u11 not in pocket @+3 |
| **Total** | **217** | |

### 4.2 Proxy estimates (mark geometry only)

| Estimate | Result |
|----------|--------|
| v1 newly valid (current none) | 1/217 (0.5%) |
| v1 improved mark >0.2 m | 8/217 |
| v1 newly chain-ok (mark≥5 m proxy) | 1/217 |
| `no_unmark_candidate` newly valid | 1/51 (2%) |
| create-path improved (low_mark) | 13/86 → mostly `v1_in+6` |

**Interpretation:** Mark proxy alone does not explain the gap — runtime shows **u11_mark (2.1 m) ≪ target_mark (3.9 m)**. v1 value is primarily in **pass direction + reach**, not deeper inward alone.

### 4.3 Composite best-tag distribution (217 windows)

| Tag | Wins |
|-----|------|
| `u_dx4_in8` (dx=4,in=8) | 85 |
| `u_in10` (dx=3,in=10) | 69 |
| `u_dx2_in10` | 38 |
| deep inward v1 (+14..+20) | 9 combined (~4%) |

### 4.4 Chain followup (`receiver_marked`, n=66)

| Field | Value |
|-------|-------|
| u11_mark_dist median | **2.15 m** |
| target_mark_dist median | 3.86 m |
| u11_in_pocket | 12/66 |
| pass_direction backward | **41/66** |

---

## 5. Hypotheses

**H1 — Scored selection reduces backward pass rate** on chain followups.

**H2 — Reach gate closes u11_mark vs target_mark gap** by favoring reachable slots before p9+3.

**H3 — Deep inward (+14..+20) is secondary**; expect dx=4 + in=8–10 to dominate.

**H4 — `no_unmark_candidate` needs opponent-aware per-candidate mark**, not just grid expansion.

**H5 — Wing trap is decoupled from slot mark**; trap@+3 rose with sustain — monitor with `wing_trap_pen`.

---

## 6. Missing log fields

| Field | When | Why |
|-------|------|-----|
| `candidate_scores[]` | retarget + create | Audit composite vs mark-only |
| `candidate_reject_reason` per cell | retarget | Explain `no_unmark_candidate` |
| `candidate_count` | **release** events | Currently null on all 51 releases |
| `nearest_opp_to_pass_path` | followup + retarget | Lane clear proxy |
| `u11_reach_cycle_estimate` | create/retarget | Validate reach gate |
| opponent snapshot / per-candidate `mark_dist` | retarget | Replace offline proxy |
| `chosen_by` | retarget | `mark` \| `score` |
| `projected_receiver_mark_at_arrival` | followup | Slot vs body mark |

---

## 7. Risks

- Mark proxy inaccurate without opponent positions in logs.
- Deep inward may hit p9 dist >18 m on wide wing (hard gate mitigates).
- Scored pick unreachable → pocket miss (add reach hard reject).
- `wing_trap_pen` too strong → fewer triggers.
- generated/safe regression (gate ±5 pp).
- 19 candidates per retarget — acceptable CPU.

---

## 8. Acceptance criteria (next implementation sanity)

1. `no_unmark_candidate` ↓ ≥30% vs 51.
2. `releases target_marked` remain 0.
3. `reached ≥17`, `pocket@+3 ≥3`.
4. Chain `receiver_marked` ↓ ≥20% vs 66.
5. Backward pass rate on marked followups ↓ vs 41/66.
6. generated/safe within −5 pp of 20.2%/8.5%.
7. selected natural ≥2.
8. Experiment flags off except u11 escape + unmark (+ v1 geometry flag).
9. JSON restored false after run.

---

## 9. Implementation order (future, not this phase)

1. Flag `UseP9U11ShortEscapeSlotGeometryV1=false`.
2. `scoreU11ShortEscapeCandidate()` in `p9_half_space_support.cpp`.
3. v1 grids + scored pick on create/retarget.
4. Log fields from §6.
5. Sanity 5×120s vs unmark batch baseline.

---

## 10. Files

| File | Purpose |
|------|---------|
| `docs/game_analysis/p9_u11_short_escape_slot_geometry_v1_design.md` | This document |
| `script/analyze_p9_u11_short_escape_slot_geometry_v1_dryrun.py` | Offline replay |
| `src/move_off/p9_half_space_support.cpp` | Current candidate source (unchanged) |
