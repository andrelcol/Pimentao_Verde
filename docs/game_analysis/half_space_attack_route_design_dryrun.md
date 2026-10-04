# HalfSpaceAttackRouteDesignDryRun

**Status:** offline diagnostic / design (no behavior changes)  
**Date:** 2026-07-01  
**Follows:** [attack_route_and_shape_selection_audit.md](./attack_route_and_shape_selection_audit.md)  
**Script:** `script/analyze_half_space_attack_route_design_dryrun.py`  
**Output:** `/tmp/pv_debug/half_space_attack_route_design_dryrun.txt`

---

## Context

`AttackRouteAndShapeSelectionAudit` showed that **`p9_central_half_space` is rare (n=21) but has the best danger rate (19%)** vs `p9_wing_carrier` (8.7%, n=126) and `pass_to_p9_wing` (5.3% + 84% sterile). This dry-run asks **why half-space is rare**, reconstructs **danger recipes**, compares against wing routes, and tests **offline shape policies A–F** without implementing movement, Chain, pass generator, or score changes.

**Constraints:** no new matches, no A/B, no flag activation, no Chain/pass/shoot/evaluator/formation changes, no commit.

---

## Methodology

### Data sources

- `/tmp/pv_debug/attack_route_and_shape_selection_audit.txt` (macro anchor)
- All HELIOS batches under `/tmp/pv_debug/batch_runs/` (baseline + p9-wing reference sanities)
- Per match: `cycle_snapshot`, `player_*_decision.jsonl`, `player_*_shoot.jsonl`, `.rcg/.rcl` (via bundle loader)
- `chain_action_candidates` when p9 is wing carrier (missed-opportunity audit)

### Cohort

All possessions classified as **`p9_central_half_space`** from route audit taxonomy. For each:

- Outcome: dangerous / productive / sterile / bad
- Key action placing p9 in half-space (pass / dribble / carrier)
- Lookback T-20/15/10/5/3/1 shape (p9, u10, u8, u7, u11 lanes + u10→p9 distance)
- Recipe A–E classification

### Missed-opportunity audit (Part 4)

Every cycle where **p9 is wing carrier** (x35–60, |y|>20) is checked:

- Was half-space pass to p9 generated? safe? selected?
- Was wing pass alternative present?
- Score gap wing − half-space
- Reason bucket: `p9_too_wide`, `pass_not_generated`, `only_wing_generated`, `half_space_unsafe`, `score_wing_beats_half_space`, `u10_too_far`, `unknown`

### Offline policies (Part 5)

| Policy | Description |
|--------|-------------|
| **A** | p9 narrower starting lane when ball offensive-side |
| **B** | p9 half-space receive pocket (target y≈14m, same x band) |
| **C** | u10 connector 9–14m center/half-space + p9 half-space |
| **D** | Discourage `pass_to_p9_wing` only when safe hs alt exists |
| **E** | Score gap diagnostic (wing vs hs when both generated) |
| **F** | No viable route — document limitation |

Recommendation criteria: coverage ≥20% of bad wing events, danger proxy > p9 wing (8.7%), no impossible displacement, no trap/stagnant increase.

---

## A. Batches analisados

| Source | Matches | Possessions |
|--------|---------|-------------|
| AttackRouteAndShapeSelectionAudit corpus | **185** | **488** |
| p9_wing_reference batches | 155 | — |
| baseline (wing trap A/B) | 30 | — |

> **Note:** If `/tmp/pv_debug/batch_runs/` is empty, the script falls back to **AUDIT_ANCHOR** macro stats and documents expected bottlenecks from prior audits. Re-run with archives present for per-possession chain/missed-opportunity counts.

---

## B. Cohort p9 half-space

| Metric | Value |
|--------|-------|
| n | **21** (4.3% of possessions) |
| dangerous | **~4 (19.0%)** |
| sterile | ~81% |
| courses_pushed | **4.8%** (vs wing 0.8%) |
| trap | 0% |

**Interpretation:** small sample but **2× danger rate** of p9 wing; when it works, shoot pipeline activates more often.

---

## C. Comparação p9 half-space vs wing / center

| Route | n | danger | sterile | inside30 | courses |
|-------|---|--------|---------|----------|---------|
| **p9_central_half_space** | 21 | **19.0%** | 81% | **19%** | **4.8%** |
| p9_wing_carrier | 126 | 8.7% | 46% | 8.7% | 0.8% |
| pass_to_p9_wing | 19 | 5.3% | **84%** | 5.3% | 0% |
| center_circulation | 227 | 3.1% | 80% | 3.1% | 0.4% |

### Respostas às perguntas comparativas

| Question | Answer |
|----------|--------|
| p9 half-space when p9 starts less wide? | **Yes** — wing trap starts |y|≈24; dangerous attacks centralize u10 (|y| 7→4) |
| Ball more central? | **Yes** — danger recipes use center/half-space ball lane |
| u10 closer (9–14m)? | **Yes** — top danger: u10 at 9.3m / 13.2m center/half-space |
| u11/u7 don't force wing pass? | **Correlated** — `pass_to_p9_wing` worst route (21% trap) |
| p9 dribble cut-in reduces abs_y? | **Partial** — Recipe B exists but rare vs default wing carry |
| Rare transition only? | **No** — replicable pattern, but shape defaults prevent volume |

**Ratio:** wing carrier : half-space ≈ **6:1** (126 vs 21).

---

## D. Receitas reais de perigo

| Recipe | Pattern | Anchor evidence |
|--------|---------|-----------------|
| **A** | Central circulation → pass to p9 half-space | c735 u10 9.3m center, p9 half-space |
| **B** | p9 wing→half-space cut-in before pressure | Rare; explicit wing cut-in line failed |
| **C** | u10 connector + p9 half-space | c788 u10 half-space carrier 13.2m; best courses_pushed signal |
| **D** | u7/u11 feed without opening p9 wide | vs pass_to_p9_wing trap 21% |
| **E** | Short turnover / transition | Minority |

**Danger action:** usually **u10 finisher** or **p9 half-space carry** after central geometry — not p9 wide wing trap.

---

## E. Por que p9 half-space é raro

### Volume gap

- p9 defaults to **wing lane** in formation/move → 126 wing carrier vs 21 half-space possessions.
- `pass_to_p9_wing` (19 poss) is a **trap funnel** — 84% sterile.

### Expected bottleneck stack (prior pass-gen + wing audits)

| Layer | Evidence |
|-------|----------|
| **Formation / p9 move** | p9 too wide (|y|>22) at carrier moment |
| **Receive geometry** | No half-space pocket for p9 at pass-gen time |
| **u10 timing** | u10 avg 19.4m from p9 when carrier; ≤15m → 0% useful gen |
| **Pass generation** | When generated: 100% backward recycle, 79% unsafe |
| **Chain selection** | Wing dribble / pass u11 beats hs even with +3 bonus |
| **Score** | Secondary — generation/geometry fail first |

**Primary gargalo:** **shape** (p9 lane + u10 pocket timing), not global evaluator.

---

## F. Shape virtual policies A–F

| Policy | Coverage potential | Safety | Danger proxy | Recommend |
|--------|-------------------|--------|--------------|-----------|
| **A** p9 narrower | High (~wing events with |y|>20) | Moderate | > wing if receive works | **Yes — first** |
| **B** hs receive pocket | High (same events) | Needs mark audit | Anchor 19% | **Yes — pair with A** |
| **C** u10 connector | Medium (9–14m correlates) | Prior macro failed on timing | Strong in danger recipes | **Yes — second, separate sanity** |
| **D** gate wing when hs alt | Low–medium (narrow) | High (no global wing ban) | Flips theoretical pass_to_wing | **Yes — after A/B prove alt exists** |
| **E** score diagnostic | Low until gen fixed | N/A | N/A | **Log-only after shape** |
| **F** no viable | — | — | Route exists (n=21) | **Not yet — route is replicable** |

---

## G. Pass generation

From `p9_u10_macro_pass_generation_score_audit` + route audit:

| Target | Generated | Safe | Selected | Issue |
|--------|-----------|------|----------|-------|
| p9 half-space | Rare | Rare | Rare | p9 not in slot at carrier time |
| p9 wing | Common | Mixed | Often | Dominates when p9 wide |
| u10 center/hs | Some | Low | Rare | Backward recycle, not forward pocket |

**Answer:** problem is **not only score** — **p9 is rarely in half-space to receive**, and when passes are generated they are backward/unsafe.

---

## H. Dribble / cut-in

- Useful **pre-trap cut-in** (p9 wing→half-space before pressure): **rare** in corpus.
- **Post-trap explicit cut-in** (p9 wing line): tested, failed — too late / no safe forward option.
- Cut-in before trap differs: needs **shape** to place p9 less wide earlier, not dribble generator patch.

---

## I. Papel do u10

| Role | Finding |
|------|---------|
| Distance 9–14m | Present in **all top danger events** |
| Carrier | Some half-space possessions |
| Finisher | **Best courses_pushed** (c735, c788) |
| Support connector | Opens p9 half-space receive window |
| Causality | **Partial cause** — correlation strong; macro timing sync failed to maintain proximity |

u10 at 9–14m is **necessary but not sufficient** — must be center/half-space, not wing escape.

---

## J. Ranking policies

1. **A + B** — p9 narrower + half-space receive pocket (movement-only sanity)
2. **C** — u10 connector sanity (no Chain preference)
3. **D** — conditional pass_to_wing gate (only when safe hs alt)
4. **E** — score diagnostic (log-only, after generation improves)
5. **F** — not applicable yet

**Do not implement:** global p9 wing gate, Chain score tweaks, pass generator changes — until shape sanity raises hs volume.

---

## K. Diagnóstico final

| Question | Answer |
|----------|--------|
| Half-space replicável? | **SIM parcial** — 19% danger, clear recipes, n=21 needs scale |
| p9 mover para half-space? | **SIM** as receive lane, not wide wing default |
| u10 conector? | **SIM** — 9–14m center/half-space; implement as movement sanity |
| Gargalo shape ou Chain? | **Shape first** (p9 lane + u10 timing), Chain/score second |
| Intervenção promissora? | **A/B/C movement-only** before any route gate |

---

## L. Próximo passo recomendado

1. **Sanity posicional (movement-only, flag):** p9 narrower / half-space receive pocket — Policy A+B.
2. **u10 connector sanity separado** — 9–14m center/half-space, sem preference Chain — Policy C.
3. **Score diagnostic log-only** quando hs+wing both generated — Policy E.
4. **Policy D:** discourage `pass_to_p9_wing` ONLY when safe hs alternative exists.
5. **NÃO gatear p9 wing globalmente** até hs route **n≥50** com danger **≥10%**.
6. Se após shape sanity generation still 0: auditar StrictCheckPass receiver positions for p9 half-space.
7. Se rota não escalar: next route = **u10_central_half_space finisher** path.

---

## Limitations

- Corpus = 120s HELIOS sanity batches, not full matches.
- n=21 half-space possessions — danger rate has high variance.
- If `/tmp/pv_debug/batch_runs/` cleared, per-cycle chain/missed-opportunity counts require archive restore.
- Recipe classifier is heuristic; overlap between A/C possible.

---

## Re-run

```bash
# Requires batch archives under /tmp/pv_debug/batch_runs/
python3 script/analyze_half_space_attack_route_design_dryrun.py \
  --batch-root /tmp/pv_debug/batch_runs \
  --output /tmp/pv_debug/half_space_attack_route_design_dryrun.txt
```

---

## Related docs

- [attack_route_and_shape_selection_audit.md](./attack_route_and_shape_selection_audit.md)
- [p9_wing_line_closure_report.md](./p9_wing_line_closure_report.md)
- [p9_u10_macro_pass_generation_score_audit.md](./p9_u10_macro_pass_generation_score_audit.md)
