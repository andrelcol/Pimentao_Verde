# P9U11SlotGeometryV1ReachStabilityAudit

Offline diagnosis: why SlotGeometryV1 improved selection but failed to sustain pocket.

**Script:** `script/analyze_p9_u11_slot_geometry_v1_reach_stability_audit.py`  
**V1 batch:** `/tmp/pv_debug/batch_runs/p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613`  
**Prior batch:** `/tmp/pv_debug/batch_runs/p9_u11_short_escape_sanity_20260629_131210`

Run: `python3 script/analyze_p9_u11_slot_geometry_v1_reach_stability_audit.py`

---

## Executive summary

V1 **melhora seleção Chain** (selected 5→9, safe mantido, target_marked releases 0) mas **não sustenta pocket** porque:

1. **Target churn alto** — 131 retargets em 88 assignments; 61 durante handoff; 69% dos high-churn nunca chegam (`reached`).
2. **u11 persegue slot** — 49/60 `receiver_marked` ocorrem com u11 **>4m** do target; gap target_mark − body_mark mediano **1.4m**.
3. **Slot preferido (dx=4/in=10) tem pior reach** — 26% reached mas **0 pocket@+3**; mais retargets (2.2/assignment).
4. **Generated cai** não por distância (similar ao prior) mas por **receiver_marked** (60 vs 41).

**Recomendação:** V2 com **handoff freeze + stability penalty** (Policy 3+2), não mais grid inward.

---

## A. Lotes

| Batch | Events | Assignments |
|-------|--------|-------------|
| V1 | 765 | 88 |
| Prior (mark-only, no unmark) | 745 | 154 |

---

## B. Target churn / estabilidade

| Métrica | V1 |
|---------|-----|
| Retargets/assignment (mediana) | 0.5 |
| Target changes/assignment (média) | 1.18 |
| Movimento médio entre targets | 1.4 m |
| Retarget antes de `reached` | 94 |
| Retarget durante handoff (+0..+3) | **61** |
| Retarget sem heavily_marked | 131 |
| u11 reduzindo dist ao target no retarget | 49 |
| High-churn (≥3 retarget ou ≥2 moves) | 29 (33%) |
| High-churn & not reached | **20 (69% dos high-churn)** |

**Conclusão:** retarget não é só desmarque reativo — acontece **enquanto u11 ainda está convergindo**, inclusive na janela p9 carrier. Churn correlaciona fortemente com falha de reach.

---

## C. Reach estimado vs real

| Métrica | V1 | Prior |
|---------|-----|-------|
| `reach_cycle_estimate` med (create) | 6.3 cyc | n/a |
| `cycles_to_reach` med (real) | 3.0 | 2.0 |
| Erro estimador (est − real) med | +0.5 cyc | — |

O estimador é levemente **pessimista** no agregado (+0.5), mas slots escolhidos (dx=4/in=10) têm **reach_est alto** e **muitos retargets** que resetam convergência.

### Reached / pocket@+3 por slot (V1 create)

| Slot | Created | Reached | pocket@+3 |
|------|---------|---------|-----------|
| dx=4/in=10 | 23 | 6 (26%) | **0** |
| dx=4/in=8 | 9 | 1 (11%) | 0 |
| dx=3/in=10 | 11 | 1 (9%) | 0 |
| dx=3/in=8 | 2 | 0 | 0 |
| other | 43 | 6 (14%) | 0 |

**Único pocket@+0:** dx=4/in=8 (1 evento). Nenhum pocket@+3 em nenhum slot.

---

## D. Receiver body vs target

| Métrica | Valor |
|---------|-------|
| target_mark_dist med | 4.84 m |
| u11 body mark med | 3.20 m |
| gap (target − body) med | **1.42 m** |
| target livre (≥5m) mas body marcado | 27 casos |
| receiver_marked u11 longe (>4m) | **49** |
| receiver_marked u11 perto (≤4m) | 11 |

Target slot pode estar OK; **corpo do u11 chega marcado ou não chega**. Caminho/tempo é gargalo principal.

---

## E. Handoff timing

| Métrica | Valor |
|---------|-------|
| alive_to_carrier med | 2 cyc |
| alive_to_p9+3 med | 5 cyc |
| release antes p9+3 | 0 |
| retarget in handoff | **61** |

Assignments sobrevivem até p9+3, mas **retarget durante handoff** impede estabilização no pocket.

---

## F. Generated regression

| | V1 | Prior |
|---|-----|-------|
| generated | 22.7% | 41.3% |
| safe | 11.4% | 11.5% |
| u11→target dist med | 6.44 m | 6.65 m |
| receiver_marked | 60 | 41 |
| receiver_position_not_good_enough | 7 | 18 |

Distância **não** explica queda de generated. **`receiver_marked` subiu** — V1 expõe mais janelas mas u11 body não fica passável.

---

## G. Políticas offline (counterfactual)

Baseline V1: reached=14, pocket@+3=0, receiver_marked=60

| Policy | reached_est | pocket@+3_est | recv_marked_est | blocked retargets |
|--------|-------------|---------------|-----------------|-------------------|
| 1 Reach-first (gate ≤4) | 17 | 0 | 36 | 96 |
| 2 Stability (>2m move) | 23 | 1 | 52 | 32 |
| **3 Handoff freeze** | **34** | **4** | 45 | 61 |
| 4 dx/in cap (4/8 vs 4/10) | 14 | 0 | 58 | 11 |
| 5 Body-aware | 22 | 0 | 54 | 24 |
| **Combo 2+3+1** | **46** | **8** | 13 | 189 |

Policy 3 (congelar target após p9 carrier) tem melhor trade-off isolado para pocket@+3.

---

## H. Causa principal (ranking)

1. **Target churn durante handoff** — u11 nunca estabiliza
2. **Marcação no caminho** — body mark << target mark enquanto u11 longe
3. **Slot dx=4/in=10** — bom para score V1, ruim para pocket (0/@+3)
4. **receiver_marked** bloqueia generated (não distância)
5. Reach estimator OK no agregado; problema é **reset por retarget**, não erro sistemático

---

## I. Recomendação

### Implementar V2 reach-stability (sem preference/scoring Chain)

1. **Handoff freeze (Policy 3)** — após p9 kickable, congelar target 3 ciclos; retarget só se heavily_marked.
2. **Stability penalty (Policy 2)** — não retarget se novo target >2m do atual e atual não heavily_marked.
3. **dx/in soft cap (Policy 4)** — penalizar dx=4/in=10 quando reach_est>5; preferir dx=4/in=8 ou dx=3/in=8.
4. **Opcional:** reach-first hard gate ≤5 ciclos no score V1.

### Não fazer agora

- Mais inward / grid expansion
- Preference/scoring p9→u11
- Pausar u11 imediatamente — selected 9 prova valor; falta **estabilidade**, não existência

### Se V2 pocket@+3 ainda 0

Pausar u11 e olhar **u8/linha coletiva** + incentivo corte do 9 (trap@+3).

---

## Campos de log úteis para V2 validation

- `target_pos` em todo executed (já existe)
- `u11_distance_to_target` por ciclo executed
- `retarget_blocked_reason` quando policy impede retarget
- `handoff_freeze_active` flag
- `cycles_since_last_target_change`
