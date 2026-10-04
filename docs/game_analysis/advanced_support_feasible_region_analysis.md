# Advanced Support — Feasible Region Offline Analysis

**Decision:** `A` — **FEASIBLE_REGION_EXISTS_SEARCH_MISSED**

Nos estados reais de `no_reachable_slot`, a região válida sob as restrições de produção **não era vazia** na grande maioria dos casos (170/175). A V2.2.1 amostrava offsets do pocket primário bloqueado e **não alcançava** essa região (distância mediana candidato→ponto válido ≈ 3,2 m).

Archives:
- Acquire NRS: `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_acquire_20260926_223748`
- A/B V221: `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v221_pocket_search_ab_20260926_235229`

Artefatos derivados:
- `docs/game_analysis/advanced_support_feasible_region/feasible_region_results.json`
- `docs/game_analysis/advanced_support_feasible_region/maps/*.png`
- `script/analyze_advanced_support_feasible_region.py`
- `script/test_advanced_support_feasible_region.py`

---

## 1. Estados canônicos

Deduplicação: `match_id|self_unum|cycle|slot_origin` apenas em eventos `advanced_offensive_support` (sem double-count actuation/persistence).

| Fonte | Estados únicos |
|---|---:|
| acquire (V2.2+pocket) | 66 |
| ab_control | 95 |
| ab_experiment (search attempted) | 14 |
| **Total** | **175** |

- Slot de origem: **100%** `same_side_half_space_ahead`
- Reconstruídos via RCG (adversários/companheiros/bola/offside): **175/175**
- Com ≥1 ponto válido na malha 0,50 m (refino 0,25 m se vazio): **170/175** (97,1%)

Parâmetros efetivos (defaults C++ usados offline):  
`PocketMaxAssign=8`, `MaxRunnerCarrier=18`, `MinOpp=3`, `OccupyR=3`, `HalfSpaceY=12`, `blend=0.5`, `forward_step=2`, `max_safe_x=min(42, offside−1)`, pitch ±52,5 / ±34.

---

## 2. Paridade runtime ↔ offline

| Validação | n | agree | rate | Critério |
|---|---:|---:|---:|---|
| **Geral** | 371 | 357 | **96,2%** | ≥95% OK |
| primary_pocket | 175 | 164 | 93,7% | — |
| v221_candidate | 196 | 193 | 98,5% | — |
| claimed `runner_target_too_far` | 116 | 116 | **100%** | OK |
| claimed `slot_semantics_violation` | 50 | 50 | **100%** | OK |

**Divergências (14):** quase todas `primary_pocket` com runtime=`opponent_too_close` e offline=`válido`.  
Causa: adversários no RCG (verdade de campo) vs WM percebido no ciclo (~0–30 cm a metros perto do limiar 3,0). `geom_err` do pocket primário regenerado = 0 (mesma fórmula).  
Três mismatches V221: ordem first_failure muda (`opponent_too_close` vs `offside_risk`) quando `nearest_opp` RCG ≥ 3 e log < 3 — mesma causa de percepção.

**Não** classificado como `VALIDATOR_MISMATCH`: RTF/SEM 100% e geral ≥95%.

---

## 3. Busca exaustiva offline

Malha local: AABB(carrier, runner, ideal, reach) ∩ disco de alcance 8 m; passo 0,50 m; se vazio, 0,25 m.

Validações V221 (sem relaxar): pitch → reach → runner-carrier → semantics → wing/HS → occupancy → opponent → offside → lane improvement (`other`).

| Grupo | Estados | Com ponto válido | Taxa |
|---|---:|---:|---:|
| all_recon | 175 | 170 | 0,971 |
| acquire | 66 | 66 | 1,000 |
| ab_control | 95 | 94 | 0,989 |
| ab_experiment | 14 | 10 | 0,714 |
| runner_10 | 19 | 16 | 0,842 |
| runner_11 | 156 | 154 | 0,987 |
| carrier_9 | 146 | 144 | 0,986 |

Cinco estados vazios: todos rotulados `empty_by_semantics` (sensibilidade: `NO_SEMANTICS` destrava os 5).

---

## 4. first_failure vs all_violations (pontos da malha)

**first_failure (ordem C++):**  
`runner_target_too_far` 72910, `slot_semantics_violation` 69445, `other` 21470, `opponent_too_close` 11189, `teammate_congestion` 9078, `offside_risk` 62.

**all_violations (todas as restrições):**  
`other` 110278, `slot_semantics_violation` 110091, `runner_target_too_far` 72910, `teammate_congestion` 36426, `opponent_too_close` 29191, `offside_risk` 1865.

Interpretação: o log V221 mostrou `runner_target_too_far` dominante **nos candidatos amostrados** (offsets longos do primary). No espaço contínuo, semantics + `other` (lane improvement) cobrem muita área; ainda assim permanece um núcleo **não vazio** de pontos que passam tudo.

Combinações frequentes (estados): distance+semantics e semantics+other coocorrem na maior parte da malha fora da banda HS alcançável.

---

## 5. V2.2.1 vs região válida

Entre 10 estados com search attempted **e** região não vazia:

| Métrica | Valor |
|---|---|
| min dist(candidato V221 → ponto válido) média | 3,10 m |
| mediana | 3,19 m |
| gaps angulares típicos | ~6–37° |
| radial necessário típico | ~0,5–1,15 × offset primary |

A amostragem angular/radial **ancorada no pocket primário** (já longe / bloqueado) não cobre o lóbulo válido mais próximo do runner (muitas vezes radial ~0,5 e ângulo pequeno, ou translação lateral ~metros).

---

## 6. Utilidade dos pontos válidos (amostra)

Contagens agregadas sobre pontos válidos classificados:

| Classe | Contagem |
|---|---:|
| feasible_but_not_forward_option | 20899 |
| feasible_and_potentially_useful | 1581 |
| feasible_but_pass_lane_blocked | 1227 |
| feasible_but_too_far_from_carrier | 722 |

Há pontos geométricos válidos **e** um subconjunto potencialmente útil (à frente/lateral com corredor não trivialmente bloqueado). A existência geométrica **não** implica automaticamente opção de passe segura — mas basta para a decisão A sobre o gerador.

---

## 7. Sensibilidade (um relaxamento por vez)

Estados que estavam vazios e passam a ter ponto válido:

| Cenário | Estados destrancados |
|---|---:|
| NO_SEMANTICS_CONSTRAINT | 5 |
| NO_OPPONENT_CONSTRAINT | 1 |
| NO_REACH_CONSTRAINT | 1 |
| NO_OCCUPANCY_CONSTRAINT | 1 |

Não recomenda remover restrições: o BASE já é não vazio em 97% dos estados.

---

## 8. Mapas

Ver `docs/game_analysis/advanced_support_feasible_region/maps/`:

- 3× nonempty
- 3× empty_semantics
- 3× carrier_9

Cada mapa: runner, carrier, teammates, opponents, ideal, primary, disco de alcance, banda HS, pontos válidos.

---

## 9. Decisão

**A. FEASIBLE_REGION_EXISTS_SEARCH_MISSED**

- Região válida existe em proporção relevante (170/175).
- V2.2.1 não a amostrava (gap ~3 m; geometria errada = offsets do primary bloqueado).
- Não é saturação dominante por adversário/ocupação no BASE.
- Não é conflito reach↔semantics como causa global (só 5 estados vazios).

**Recomendação (não implementar nesta tarefa):**  
novo gerador baseado na **região válida** (ex.: amostrar dentro do disco de alcance ∩ banda semântica ∩ free de opp/teammate), **não** mais offsets angulares/radiais do pocket primário rejeitado.

Alternativas rejeitadas:
- B/C/D — não dominam o conjunto
- E — padrão é homogêneo (região existe, busca erra)
- F — paridade suficiente; RCG reconstrói o mundo

---

## 10. Limitações

- Opp/TM do RCG vs percepção do agente (explica mismatches de `opponent_too_close`).
- Offside = 2º maior x adversário no frame de ataque.
- Malha local, não campo inteiro.
- Checker de passe completo da chain não reproduzido; utilidade é heurística offline.
