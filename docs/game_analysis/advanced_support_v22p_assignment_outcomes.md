# Advanced Support V2.2+pocket — Assignment Outcomes

**Archive:** `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_acquire_20260926_223748`  
**Analyzer:** `script/analyze_advanced_support_assignments.py`  
**JSON:** `.../assignment_outcomes.json`  
**C++ / thresholds / partidas novas:** nenhum nesta tarefa  

**Gargalo dominante: C — `no_reachable_slot`**

---

## 1. Resumo executivo

Deduplicação canónica `match_id|self_unum|assignment_created_cycle` mostra **18 assignments únicos** (não 36). Os 36 “creates” do relatório anterior eram flags em `advanced_offensive_support` + `advanced_support_actuation` (18×2); com `persistence` o bruto sobe a **54**. Releases únicos: **18/18**.

Occupancy (únicos): reached ≤3 m em 3/7/15 ciclos = **2/6/6 de 18** (11% / 33% / 33%). Redução activa média **1.11 m** (mediana 0.64). Duração mediana **8** ciclos (HoldCycles); 5/18 duram ≤3 ciclos.

Match 5 concentra **84/86** ciclos activos e **16/18** assignments — não é artefacto de ID; é maior volume de posse avançada. Match 4 é **inválida para exposição** (stall em `goalie_catch`).

Funil: após carrier avançado, a perda dominante nas avaliações de runner é **`no_reachable_slot` (66)**, com coocorrência `ideal=target_too_far` e `pocket=opponent_too_close`. Criações (18) são menores que esses skips.

Apoio ao 9: gap da support-line melhora sob assignment activo, mas opções safe-forward permanecem ~0 nos snapshots — slots chegam/aproximam sem traduzir em opções ofensivas claras.

---

## 2. Validação / deduplicação

### Identidade

`assignment_id` no C++ = `"{self_unum}_{assignment_created_cycle}"` (actuation).  
Chave canónica usada: **`match_id|self_unum|assignment_created_cycle`**.

### Por que 36 creates ≠ 18 IDs

| Logger | Papel |
|---|---|
| `advanced_offensive_support` | create/release/hold do módulo |
| `advanced_support_actuation` | create no 1º ciclo + ciclos activos + release |
| `advanced_offensive_support_persistence` | espelho de create/release |

Não há: parser a ler o mesmo ficheiro duas vezes; ID partilhado entre jogadores; reinício de ID entre unums. IDs **podem** colidir entre partidas (mesmo unum+ciclo) — por isso `match_id` é obrigatório.

| Métrica | Bruto | Único | Regra |
|---|---:|---:|---|
| assignment_created | 54 | 18 | Bruto = support+actuation+persistence; único = chave canónica via actuation |
| assignment_created (sem persistence) | 36 | 18 | Equivale ao número citado no relatório de cobertura |
| assignment_active cycles | 86 | not_observable | Ciclos não se deduplicam |
| assignment_released | 48 | 18 | Bruto multi-logger; único com `release_cycle` |
| assignments completos | not_observable | 18 | Todos os 18 têm release |
| assignments sem release | not_observable | 0 | — |

---

## 3. Qualidade das cinco partidas

| Partida | Seed | Score | PlayOn est. | Qualidade | Unique assigns | Válida p/ exposição? |
|---|---|---|---:|---|---:|---|
| match_1 | 1790473069 | 0-0 | 2852 | normal | 2 | sim |
| match_2 | 1790473400 | 0-0 | 2852 | normal | 0 | sim |
| match_3 | 1790473730 | 0-0 | 2901 | normal | 0 | sim |
| match_4 | 1790474060 | 0-0 | 442 | **stuck_goalie_catch_low_play_on** | 0 | **não** |
| match_5 | 1790474389 | 0-0 | 2901 | normal | 16 | sim |

**Match 4:** após ~ciclo 546 o modo fica em `goalie_catch` (49/60 cycle_snapshots). RCG/RCL grandes e wall-time 300 s → servidor não morreu cedo; **stall de jogo / baixa exposição PlayOn**. Flags runtime V22 ok; archive_validation INVALID só por ausência de `player_09_decision` (pouca decisão ofensiva). **Não tratar como equivalente** às outras para taxas de assignment.

**Match 5 vs resto:** 16 assigns vs 2+0+0+0; 84 vs 2 ciclos activos — correlaciona com mais snapshots de posse avançada (237 context vs 34–159) e mais avaliações, não com bug de dedupe.

---

## 4. Funil de suporte

Unidades misturadas de propósito (snapshot ≠ eval ≠ assignment).

### Conversão global (matches com dados; NRS/creates de support events)

```
context snapshots (A)
→ carrier detectado
→ carrier_x > 18
→ summary triangle_triggered
→ advanced_offensive_support eval
   ├─ skip no_reachable_slot     66
   ├─ created (único)            18
   ├─ active hold logs           68
   └─ released                   17
→ actuation active cycles        86
→ min_dist≤3m em ≤15 ciclos      6/18 únicos
```

**Fecho 275 “avaliações”:** no relatório de cobertura, B = summaries + support events (não só skips+creates). Partition de `advanced_offensive_support` apenas: skip 66 + created 18 + released 17 + active_hold 68 ≈ 169; o restante de B são **summaries** (`triangle_triggered`).

### `no_reachable_slot` (66) — decomposição observável

| Coocorrência no mesmo evento | Contagem |
|---|---:|
| ideal_slot_rejected_reason=`target_too_far` | 73 (global ideal rejects; NRS subset alto) |
| pocket=`opponent_too_close` | 56 |
| pocket=`target_too_far` | 4 |
| pocket=`slot_occupied` | 6 |
| runner_too_far_from_carrier | presente em flags quando true |

**not_observable no trace actual:** offside explícito por slot, out-of-field, crowding, array per-slot de rejeições. Campos úteis a adicionar *numa tarefa futura de logger* (sem implementar agora).

---

## 5. Tabela dos assignments (18 únicos)

Ver também `assignment_outcomes.json` → `assignments`.

| match | unum | carrier | slot | create→release | dur | d0 | min15 | red | outcome | release |
|---|---:|---:|---|---|---:|---:|---:|---:|---|---|
| (detalhe completo no JSON/MD gerado; resumo) | 10×9 / 11×9 | 14× carrier9 | quase todos `reachable_half_space_pocket` | — | med 8 | med ~5.2 | 6≤3m | med 0.64 | ver §9 | expired9 / nlp7 / unsafe1 / offside1 |

Runners **10 e 11: 9 cada** — sem desequilíbrio G.

---

## 6. Occupancy 3 / 7 / 15 (assignments únicos)

### all_unique (n=18)

| Métrica | count/n | rate | mean | median | min | max |
|---|---|---|---:|---:|---:|---:|
| ≤3 m em ≤3 cic | 2/18 | 0.11 | — | — | — | — |
| ≤3 m em ≤7 cic | 6/18 | 0.33 | — | — | — | — |
| ≤3 m em ≤15 cic | 6/18 | 0.33 | — | — | — | — |
| ≤2 m em ≤15 cic | 4/18 | 0.22 | — | — | — | — |
| dist inicial | — | — | 4.84 | 5.18 | 1.18 | 7.16 |
| redução activa | — | — | 1.11 | 0.64 | −0.33 | 4.12 |
| duração | — | — | 6.17 | 8 | 1 | 11 |
| ciclos activos | — | — | 4.78 | 4.5 | 1 | 8 |

**Por release:** `expired` (n=9) reached≤3m@15 = 5/9 (0.56); `no_likely_possession` (n=7) = 1/7 (0.14).  
**Por runner:** unum10 reached@15 = 4/9; unum11 = 2/9.  
**Match1:** 0/2 reached (só 1 ciclo activo cada).

Distância pós-release até 15 ciclos: parcial / frequentemente **not_observable** (poucos snapshots do runner após release).

---

## 7. Resultado por jogador e slot

- Runners: `{10: 9, 11: 9}`
- Slots: quase exclusivamente `reachable_half_space_pocket`
- Releases únicos: `expired=9`, `no_likely_possession=7`, `target_unsafe=1`, `offside_risk=1`

---

## 8. Resultado específico do player 9

Fonte: `offensive_support_snapshot` com `ball_carrier_unum=9`, separado por relação com assignment (A/C/D). Passes/dribles/chutes via `.rcl`: **not_observable** neste analyzer.

### Match 5 — carrier9 com x≥18 (amostra pequena de snapshots)

| Bucket | n | safe_fwd mean | central_ahead mean | none_ahead | support_gap_x mean |
|---|---:|---:|---:|---:|---:|
| A sem assignment | 4 | 0 | 0.25 | 2 | ~10.1 |
| C assignment activo | 4 | 0 | 0 | 4 | **~0.0** |
| D ≤15 após create | 1 | 0 | 0 | 1 | ~1.9 |

Interpretação: sob assignment activo o **gap da linha de apoio colapsa** (companheiros mais alinhados em x), mas **não aparecem opções safe-forward** nem 10/11 “ahead” nos flags do snapshot. Melhoria geométrica ≠ utilidade de passe medida.

---

## 9. Utilidade dos slots

### Critérios (aplicados antes da classificação)

- **ahead:** `target.x - carrier.x > 1`
- **behind:** `< -1`; **lateral:** `|dx|≤1` e `|dy|>1`
- **plausible_pass_lane:** dist carrier–target ∈ [5,22] e (ahead ∨ lateral)
- **reached:** min dist ≤3 m nos ages activos
- **approached:** redução activa >0.5 m
- **invalidated_before_arrival:** release ∈ {no_likely_possession, target_unsafe, offside_risk} sem reach
- **useful:** plausible_pass_lane ∧ (ahead ∨ lateral)

### Contagens (18 únicos)

| Outcome | n |
|---|---:|
| slot_reached_and_useful | 5 |
| slot_reached_but_not_useful | 1 |
| approached_and_useful | 3 |
| approached_but_not_useful | 1 |
| not_reached | 2 |
| invalidated_before_arrival | 6 |
| not_observable | 0 |

Recebeu passe / pass request / corredor bloqueado / offside fino: **not_observable** no trace actual.

---

## 10. Gargalo dominante

**C. `no_reachable_slot`**

Evidência: 66 skips NRS vs 18 creates únicos; pocket frequentemente `opponent_too_close` após ideal `target_too_far`.  
Secundários (não dominantes sozinhos): assignments curtos por `no_likely_possession` (7); occupancy 33% ≤3 m @15; utilidade mista (8 useful vs 6 invalidated).

Não é A (exposição existe: 109 carrier_x>18 no batch). Não é H após dedupe.

---

## 11. Próximo experimento mínimo

**Uma dimensão:** geração/alcance do **reachable pocket** (ex.: tolerância a `opponent_too_close` / geometria do pocket), **sem** mudar HoldCycles, execução corporal, nem seleção 10/11.

Não implementar nesta tarefa.

---

## 12. Limitações

- `queued_body_command_type=unknown` → dash/turn not_observable  
- Match 5: 4 linhas JSONL truncadas (ignoradas)  
- Pós-release occupancy incompleta  
- Utilidade sem confirmação de passe no `.rcl`  
- Sem A/B pareado com baseline histórico  
- Match 4 excluída de interpretação de taxa de create  

---

## Comandos

```bash
python3 script/test_advanced_support_assignments.py

python3 script/analyze_advanced_support_assignments.py \
  /home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_acquire_20260926_223748 \
  --json-out /home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_acquire_20260926_223748/assignment_outcomes.json \
  --md-out docs/game_analysis/advanced_support_v22p_assignment_outcomes.md
```
