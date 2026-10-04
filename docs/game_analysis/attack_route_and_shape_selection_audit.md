# AttackRouteAndShapeSelectionAudit

**Status:** offline diagnostic (no behavior changes)  
**Date:** 2026-07-01  
**Follows:** [p9_wing_line_closure_report.md](./p9_wing_line_closure_report.md)  
**Script:** `script/analyze_attack_route_and_shape_selection_audit.py`  
**Output:** `/tmp/pv_debug/attack_route_and_shape_selection_audit.txt`

---

## Context

After pausing the p9 wing micro/macro support line, this audit asks: **which existing offensive routes already produce real danger against HELIOS?** Instead of assuming p9 wing is the best attack axis, we segment possessions, classify routes, and compare danger/productivity/sterility across lanes and players.

**Constraints:** no new matches, no A/B, no flag activation, no Chain/pass/shoot/evaluator/formation changes.

---

## Methodology

### Data sources

- **185 unique valid matches** from `/tmp/pv_debug/batch_runs/` (HELIOS2025)
- Includes **baseline arms** (`p9_wing_trap_dribble_penalty_guarded_ab_* /baseline`) and p9-wing experiment batches as reference
- Logs: `kick_decision`, `offensive_progression_snapshot`, `possession_sequence_summary`, `shoot_generator_summary`, `cycle_snapshot`

### Possession reconstruction

- Group consecutive `kick_decision` (kickable) events with gap ≤ 20 cycles
- Enrich with shoot summaries (deduped per cycle/unum), progression snapshots, possession summaries
- **488 possessions** total; avg duration 102.7c (median 82.5c)

### Outcome classes

| Class | Criteria |
|-------|----------|
| **dangerous** | inside30, shoot selected, `courses_pushed > 0`, or `target_points_tested ≥ 20` |
| **productive** | final_third + progressive, no trap/stagnant |
| **sterile** | wing/stagnant/trap dominant, no inside30/shoot |
| **bad** | quick loss, trap entry |

### Route taxonomy (A–J)

| Route | Label |
|-------|-------|
| A | `p9_wing_carrier` — p9 carries x35–60 wing |
| B | `pass_to_p9_wing` |
| C | `p9_central_half_space` |
| D | `u10_central_half_space` |
| E | `u11_u7_wing_progression` |
| F | `center_circulation` |
| G | `switch_recycle` |
| H | `direct_forward_pass` |
| I | `dribble_cut_in` |
| J | `other_unknown` |

---

## A. Batches analisados

| Category | Matches |
|----------|---------|
| p9_wing_reference batches | 155 |
| baseline (wing trap A/B) | 30 |
| experiment arms | 26 |
| **Unique matches deduped** | **185** |

Full list in TXT output §A.

---

## B. Posses / sequências

| Metric | Value |
|--------|-------|
| Possessions | 488 |
| Danger events (kickable shoot diag) | 2,064 |
| Outcomes | sterile 342 (70%), productive 96, dangerous **26 (5.3%)**, bad 24 |

**Interpretation:** most possessions end sterile; true danger is rare (~1 in 19 possessions).

---

## C. Distribuição de rotas

| Route | Volume | Share |
|-------|--------|-------|
| center_circulation | 227 | **46.5%** |
| **p9_wing_carrier** | 126 | **25.8%** |
| switch_recycle | 33 | 6.8% |
| u11_u7_wing_progression | 29 | 5.9% |
| p9_central_half_space | 21 | 4.3% |
| u10_central_half_space | 21 | 4.3% |
| pass_to_p9_wing | 19 | 3.9% |

Center circulation dominates volume; p9 wing carrier is second.

---

## D. Resultado por rota

| Route | n | final_third | inside30 | dangerous | sterile | trap | courses |
|-------|---|-------------|----------|-----------|---------|------|---------|
| **p9_central_half_space** | 21 | 19% | **19%** | **19.0%** | 81% | 0% | 4.8% |
| p9_wing_carrier | 126 | 57% | 8.7% | 8.7% | 46% | 6.3% | 0.8% |
| pass_to_p9_wing | 19 | 16% | 5.3% | 5.3% | **84.2%** | **21.1%** | 0% |
| u10_central_half_space | 21 | 14% | 4.8% | 4.8% | 86% | 4.8% | 0% |
| u11_u7_wing_progression | 29 | 62% | 3.4% | 3.4% | 38% | 0% | 0% |
| center_circulation | 227 | 17% | 3.1% | 3.1% | **79.7%** | 3.5% | 0.4% |
| switch_recycle | 33 | 0% | 0% | 0% | 97% | 0% | 0% |

**Key findings:**

1. **`p9_central_half_space` has ~2× danger rate of p9 wing** (19% vs 8.7%) but **low volume** (n=21).
2. **`pass_to_p9_wing` is the worst route** — 84% sterile, 21% trap.
3. **`center_circulation` is high volume, low danger** — 46% of possessions, 3.1% dangerous.
4. **p9 wing carrier** reaches final_third often (57%) but rarely converts to inside30/shoot (8.7%).

---

## E. Resultado por lane

| Lane | n | final_third | inside30 | dangerous | sterile |
|------|---|-------------|----------|-----------|---------|
| wing | 183 | **48.6%** | **8.2%** | **8.2%** | 53.0% |
| center | 229 | 17.0% | 3.9% | 3.9% | **79.5%** |
| half_space | 76 | 17.1% | 2.6% | 2.6% | 82.9% |

- **Wing = volume + progression** but still mostly sterile at possession level.
- **Center = volume without danger** — likely recycle loops.
- **Half-space = rare courses_pushed** (2.6%) — small sample signal.

---

## F. Resultado por jogador

| Player | Carrier actions | Danger poss | Productive poss | Shoot danger events (dist≤30) |
|--------|-----------------|-------------|-----------------|-------------------------------|
| u9 | 3798 | 21 | 93 | 1219 (volume artifact — p9 kickable logs) |
| u10 | 2120 | 18 | 73 | **294** (best real shots ≤20m) |
| u11 | 2266 | 21 | 93 | 455 |
| u7 | 1432 | 12 | 73 | 43 |
| u8 | 1242 | 4 | 50 | 27 |

**Answers:**

- **Who appears in best possessions?** u9/u10/u11 tie on dangerous possessions (~18–21 each); u8 rarely.
- **Is p9 only in sterile possessions?** No — p9 leads dangerous possessions by count, but many are half-space/final-third, not wing trap.
- **Does u10 appear when there is danger?** Yes — top `courses_pushed` events are **u10 in center/half-space at 9–14m**.
- **Are u7/u11 just passers to p9?** They also carry/progress (u11 wing progression route) but with low inside30 conversion.

---

## G. Eventos de perigo — receitas reais

Top danger events (inside30 + courses_pushed / target_points_tested):

| Cycle | Player | dist | Lane | T-5 context |
|-------|--------|------|------|-------------|
| 735–737 | **u10** | **9.3m** | center | p9 half-space pass |
| 788–793 | **u10** | 13.2m | half_space | u10 half-space carrier |
| 982–986 | u9 | 13.6m | half_space | p9 half-space dribble/pass |

**Pattern:** real shoot activation happens when ball is **central/half-space inside ~9–14m**, often after **p9 in half-space** (not wing wide), with **u10 as finisher**.

Danger route context (kick-level): p9_wing_carrier 897, center_circulation 746 — wing still dominates kickable volume even when shots come from center geometry.

---

## H. Comparação direta com p9 wing

| Metric | p9 wing carrier | pass_to_p9 wing | p9 half-space |
|--------|-----------------|-----------------|---------------|
| Volume | **126** | 19 | 21 |
| Danger rate | 8.7% | 5.3% | **19.0%** |
| Sterile rate | 46% | **84%** | 81% |
| inside30 | 8.7% | 5.3% | **19.0%** |
| courses_pushed | 0.8% | 0% | **4.8%** |

**Conclusion:** p9 wing is **not the best route** — it has high volume and final_third entry but poor danger conversion. **p9 half-space** shows the best danger rate but is rarely chosen/generated.

---

## I. Shape nos melhores ataques

### Dangerous possessions — start vs final_third

| | u9 x | u9 \|y\| | u10 x | u10 \|y\| | u8 x |
|--|------|----------|-------|----------|------|
| **Dangerous start** | 18.7 | 24.3 | -6.0 | 7.2 | -30.6 |
| **Dangerous final_third** | **44.8** | 22.1 | **30.9** | **4.1** | **18.9** |
| p9_wing start (contrast) | 9.9 | **23.6** | -0.1 | 13.9 | -14.3 |

**Shape differences:**

- Best attacks: **u10 centralizes** (|y| 7→4), **u8 advances** (-30→+19), p9 pushes deep (x 19→45) but not necessarily wide trap.
- p9 wing sterile starts: p9 already wide (|y|≈24), u10/u11 not compacted forward.

**Implication:** danger correlates with **centralization + line advance**, not p9 staying wide.

---

## J. Policies offline (simulação conceitual)

| Policy | Finding |
|--------|---------|
| **A — desprioritize p9 wing** | 145 p9-wing-route possessions; **56.6% sterile/bad** |
| **B — favor top danger route** | `p9_central_half_space` 19% danger but n=21 only |
| **C — half-space shape** | center_circulation danger=7 poss; u10 route danger=1 |
| **D — route gate** | 8 p9-wing possessions lost without inside30 (proxy) |
| **E — no intervention** | Only 26/488 dangerous — global shoot/route generation gap |

---

## K. Ranking final

1. **Best danger rate:** `p9_central_half_space` (19.0%)
2. **Best inside30 rate:** `p9_central_half_space` (19.0%)
3. **Best possession kept +10:** switch_recycle (3.0%) — low absolute value
4. **Worst sterile/trap:** `pass_to_p9_wing` (84.2%)
5. **Best player axis (danger poss):** u9 (21) — tied with u10/u11; u10 leads real shots
6. **Best lane (danger poss):** wing (8.2%) — volume-driven; half-space has better conversion when reached
7. **Intervention:** dry-run `p9_central_half_space` / `HalfSpaceAttackRouteDesignDryRun`

---

## L. Diagnóstico final

### Qual rota parece mais promissora?

**`p9_central_half_space`** — 19% dangerous vs 8.7% p9 wing (n=21, needs more volume validation).

### Qual rota evitar?

**`pass_to_p9_wing`** — 84% sterile, 21% trap; aligns with P9WingLineClosureReport (60% trap entries).

### Qual jogador deve virar eixo?

Not p9-as-wide-winger. **p9 as half-space/final-third carrier** with **u10 as finisher** (best `courses_pushed` at 9–14m center/half-space).

### Qual lane priorizar?

**Half-space / central corridor** for danger conversion; wing for volume only.

### Problema principal?

**Mixed — route selection + shoot generation:**

| Layer | Evidence |
|-------|----------|
| **Shape / route** | p9 wing = 26% possessions, 8.7% danger; pass_to_p9 worst |
| **Chain / pass gen** | center circulation 46% volume, 79% sterile — safe recycle dominates |
| **Shoot gen** | only 26/488 possessions reach dangerous; u10 shots exist but rare |
| **Not micro wing support** | confirmed — pausing p9 wing line was correct |

---

## M. Próximo passo recomendado

1. **`HalfSpaceAttackRouteDesignDryRun`** — p9 in half-space (not wing) as primary route hypothesis.
2. **Audit generation/score** of p9 half-space routes — why n=21 vs n=126 wing? (log-only, no behavior).
3. **Do not gate/desprioritize p9 wing** until half-space route is validated and generated more often.
4. If half-space route still low volume: **global shoot/final-approach audit** (u10 at 9m already pushes courses — selection/Chain may block).

---

## Limitations

- All data from **120s HELIOS sanity batches** — not full-match baseline.
- Route classifier is heuristic; `dribble_cut_in` had no assignments in this corpus.
- Danger events at kick level over-count p9 (kickable carrier); **possession-level metrics are primary**.
- Experimental flags were mostly off in baseline arms, but corpus includes p9-wing experiment batches.

---

## Re-run

```bash
python3 script/analyze_attack_route_and_shape_selection_audit.py \
  --batch-root /tmp/pv_debug/batch_runs \
  --output /tmp/pv_debug/attack_route_and_shape_selection_audit.txt
```

---

## Related docs

- [p9_wing_line_closure_report.md](./p9_wing_line_closure_report.md)
- `/tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt`
- `/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt`
