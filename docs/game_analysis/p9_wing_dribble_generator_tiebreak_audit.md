# P9WingDribbleGeneratorTieBreakAudit

Diagnóstico offline: por que o gerador / tie-break de dribble não cria ou não preserva opções de cut-in / half-space quando o p9 está na wing (|y| alto, dist-to-goal 35–60 m).

**Escopo:** apenas análise de código + logs existentes. Sem implementação, partidas, A/B, nem alteração de flags.

**Script:** `script/analyze_p9_wing_dribble_generator_tiebreak_audit.py`  
**Output:** `/tmp/pv_debug/p9_wing_dribble_generator_tiebreak_audit.txt`

**Batches usados:**

| Batch | Matches |
|-------|---------|
| `p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349/experiment` | 9 |
| `…/baseline` | 9 |
| `p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237/experiment` | 5 |
| `…/baseline` | 5 |
| `p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333` | 5 |

**Referências cruzadas:**

- `P9WingDribbleRerouteTieBreakAudit` — reroute wing→wing da penalty (259 penalty_applied, 92.3% sem cut-in no pool)
- `P9WingDribbleIncentiveAudit` — baseline de incentivos

**Ciclos analisados:** 511 eventos p9 kickable, |y|≥18, dist 35–60 m, ação dribble/hold/pass (sem chute terminal).

---

## A. Código analisado

### Pipeline de seleção (ordem)

```
BFS first_step_candidates
  → raw_original (vencedor evaluator)
  → apply_central_lane_raw_best_tiebreak (opcional)
  → raw_best
  → choose_better_action()          # re-tie-break só entre dribbles em M_all_dribble
  → applyP9WingTrapDribblePenalty() # pós tie-break; PAUSADO em baseline
  → final_selected
```

### ActGen_SimpleDribble (`actgen_simple_dribble.cpp`)

| Parâmetro | Valor |
|-----------|-------|
| Ângulos | 8 (0°, 45°, …, 315° — frame **mundo**) |
| Distâncias | 3 × 1.75 m (1.75, 3.5, 5.25) |
| Total teórico | 24 alvos / chamada |
| Filtro opp | `o_step - bonus_step(2) <= holder_reach_step` → descarta |
| Filtro campo | `|x| > pitchHalfLength-1` ou `|y| > pitchHalfWidth-1` |
| Skips defensivos | `x<16` e \|angle\|>100°; `x<-36` centro e \|angle\|>45° |

### ActGen_ImprovedDribble

Mesma grade 8×3, mesmos filtros opp/campo.

### ShortDribbleGenerator

Até **32 ângulos** body-relative com simulação de dash; entra em `M_all_dribble` só quando BFS gera cadeia de **um** dribble.

### M_all_dribble (`action_chain_graph.cpp` ~4453)

```cpp
else if (candidate_series.size() == 1
         && candidate_series[0].action().category() == CooperativeAction::Dribble)
    M_all_dribble.push_back(candidate_series[0]);
```

Critério: candidato de **primeiro passo** dribble single-step na expansão BFS.

### choose_better_action (`action_chain_graph.cpp` ~673–716)

| Zona | Critério entre `M_all_dribble` |
|------|--------------------------------|
| Perto da linha (`dist(ball,(52,-10))<10`) | max `ball_x + goal_dist_bonus` |
| Midfield (p9 wing típico) | max `4×opp_min_dif_cycle − 4×out_target` entre dribbles a **<3 m** do alvo BFS |

- **Não** compara pass vs dribble.
- **Não** usa evaluation do field evaluator — só opp_cycle / ball_x local.
- Pode trocar dribble forward (evaluator) por outro com melhor margem opp (frequentemente **menos x**).

### Ranking BFS

`evaluation` = `SampleFieldEvaluator` (**ball_x** dominante) − danger − spend.

### Respostas diretas (Parte 1)

| Pergunta | Resposta |
|----------|----------|
| Gerador cria inward/cut-in? | **Sim geometricamente** — ângulos 45°/135°/225°/315°; mas a 1.75–3.5 m desde \|y\|≈30 m muitos alvos ainda são `wing`. |
| Filtrados antes do ranking? | **Sim** — opp filter + fora do campo; inward sob pressão costuma cair. |
| Rank dos que sobrevivem? | **Baixo** — `half_space_dribble`/`center_dribble` quase ausentes no pool agregado. |
| choose_better descarta por x? | Em midfield usa **opp_cycle**, não ball_x; troca forward por mais seguro (muitas vezes menos x). |
| Favorece widening? | **Evaluator ball_x** favorece +x na wing; BFS ranqueia wing_progression alto. |
| Penalidade mesma wing? | Só via `P9WingTrapDribblePenalty` (pausada). |
| Targets por ângulo/dist? | 8×3=24 (Simple/Improved) + ShortDribble 32. |
| Top-5 dominado por wing? | **99.5%** das linhas dribble no top-5 são `wing` lane. |

---

## B. Batches / logs analisados

| Fonte | Uso |
|-------|-----|
| `chain_action_candidates` | pool counts, top-5, scores, lanes, safety |
| `chain_action_final_choice` | raw_best vs final, reason |
| `p9_wing_trap_dribble_penalty_audit` | estado pré-penalty (experiment arms) |
| `blocked_wing_inside_dribble_selection_trace` | inside vs line, choose_better_overrode |
| `blocked_wing_inside_dribble_safety_audit` | inside_safe, gates |

**Limitações:** top-N tipicamente 5; `M_all_dribble` completo não logado; grid sweep offline não replica filtro opp exato sem WorldModel.

---

## C. Candidate pool (511 ciclos)

| Métrica | Valor |
|---------|-------|
| avg wing candidates / pool | 139.6 |
| avg half_space (any) | 19.2 |
| avg center | 3.3 |
| avg half_space_dribble | 0.3 |
| avg center_dribble | 0.0 |
| **sem cut-in dribble no pool** | **490/511 (95.9%)** |
| top-N dribble rows wing | 2091/2101 (**99.5%**) |
| grid inward/cut-in / ciclo (8×3 sweep) | ≈ 4.1 |
| grid out-of-pitch / ciclo | ≈ 3.3 |
| melhor non-wing dribble no top-5 | **5/511** |
| top-5 dribble kinds | wing_progression 484, wider_wing 917, half_space_cut_in 215, slight_inside 344, backward 141 |

**Interpretação:** geometricamente existem ~4 alvos inward/ciclo no grid, mas o pool real quase nunca contém `half_space_dribble` / `center_dribble`. O top-5 logado tem linhas `half_space_cut_in` (classificação por target), mas o **pool agregado** reporta quase zero — indica que cut-in dribbles **não entram** em `first_step_candidates` ou são filtrados antes do log.

---

## D. Onde cut-in morre

| Motivo (contagem aproximada) | n |
|------------------------------|---|
| não entra no pool / filtrado na geração | 490 |
| inside marcado unsafe (safety_audit) | 274 |
| trace: multistep prefere linha | 126 |
| trace: choose_better_overrode | 106 |
| filtrado do top-5 | 16 |
| competitivo mas perde score | 5 |

**inside_loses_reason** (selection_trace):

- `multi_step_future_score_prefers_line`: 126 — BFS multi-step prefere dribble na linha vs inside first-step
- `choose_better_overrode`: 106
- `first_step_score_lower`: 6
- `safe_candidate_filter`: 3

**Conclusão D:** cut-in morre principalmente em **geração + filtro opp + ausência no pool** (95.9%), não no tie-break. Segundo lugar: **score ball_x / multistep** prefere linha. Tie-break mata cut-in em **2** casos explícitos cut-in→wing.

---

## E. Impacto do choose_better_action

| Métrica | Valor |
|---------|-------|
| raw_best → pós-choose_better mudou (>0.5 m) | 270 |
| trocas para mais wing (\|y\|) | 29 |
| trocas para menos wing | 196 |
| cut-in/half-space → wing | **2** |
| motivo opp_cycle menos x | 150 |
| motivo opp_cycle inward | 24 |
| motivo penalty (subset) | 65 |

**final_choice reason:**

- `choose_better_from_safe`: 308
- `p9_wing_trap_dribble_penalty`: 125
- `choose_better_from_danger`: 67

**Conclusão E:** `choose_better_action` é **ativo** (270 trocas) mas **não é o vilão principal do cut-in** — na maioria troca wing-forward por wing mais seguro (menos x), não corta para dentro. Apenas 2 casos cut-in→wing.

---

## F. Policies A–E (offline, sem implementar)

| Policy | Descrição | would_change | leaves_wing | center_hs | abort/still_wing | risco |
|--------|-----------|--------------|-------------|-----------|------------------|-------|
| **A** gap≤2 | preservar melhor non-wing dribble | 5/511 | 5 | 5 | abort 506 | baixo |
| **A** gap≤3 | idem threshold 3 | 5/511 | 5 | 5 | abort 506 | baixo |
| **B** | lane-aware tie-break (não ball_x wing vs cut-in) | 5/511 | 2 | 2 | still 509 | baixo |
| **C** | candidatos virtuais x+1..3, inward 4–10 | **304/511** | 0 | 304 | abort 207 | **180 risky** |
| **D** | penalizar todos wing dribbles | 105/511 | 105 | 20 | still wing 396 | médio |
| **E** | abort penalty sem cut-in/pass seguro | 254/511 | 254 | 0 | abort 257 | — |

**Leitura:**

- **A / B / reward half-space:** inúteis agora — quase sem candidato competitivo no top-5 (5 ciclos).
- **C:** maior alavanca teórica — muitos alvos virtuais half-space/center, mas **180/304** marcados risky pelo safety_audit existente → precisa sanity de geração + safety antes de qualquer feature.
- **D:** muda 105 mas **396** permanecem wing — confirma reroute audit.
- **E:** ~50/50 abort vs change — penalty com guard E ainda não é claramente segura.

---

## G. Diagnóstico final

| Hipótese | Veredito |
|----------|----------|
| Problema é **gerador**? | **Sim (principal)** — 95.9% sem cut-in dribble no pool; grid mostra inward possível mas não sobrevive. |
| Problema é **tie-break** choose_better? | **Secundário** — muitas trocas, mas raramente mata cut-in (2 casos); opp_cycle favorece segurança, não widening. |
| Problema é **evaluator ball_x**? | **Sim** — wing +x domina top-5; multistep prefere linha (126 traces). |
| Falta alternativa **segura** real? | **Frequentemente sim** — safety_audit unsafe em 274 ciclos; Policy C risky em 59% dos que mudariam. |
| Intervenção local segura possível? | **Apenas sanity de explicit cut-in candidates (C)** com gates de safety; não penalty / reward half-space agora. |

**Problema composto:** geração + filtro opp → pool sem cut-in → evaluator ball_x ranqueia wing → penalty (se ativa) reroute wing→wing.

---

## H. Próximo passo recomendado

1. **Implementar sanity (não produção):** explicit cut-in candidates — Policy C — `target x = ball.x + {1,2,3}`, `inward = {4,6,8,10}` com logging de safety/opp.
2. **Não fazer agora:** reward half-space; preserve gap≤2/3; penalty 3/cap5; reativar u10/u11/u8; lane-aware tie-break (só 5 casos).
3. **Manter pausado:** `UseP9WingTrapDribblePenalty=false` (confirmado em `pimentao_verde.json` e `helios2025.json`).
4. **Se sanity C mostrar alvos seguros com score competitivo:** dry-run de geração local antes de qualquer A/B.
5. **Se sanity C falhar (unsafe ou score baixo):** documentar limitação estrutural; voltar ao design de formação/coletivo (suporte half-space).

---

## Comandos

```bash
python3 script/analyze_p9_wing_dribble_generator_tiebreak_audit.py
# output: /tmp/pv_debug/p9_wing_dribble_generator_tiebreak_audit.txt
```

---

## Decisões herdadas (RerouteTieBreakAudit)

- `P9WingTrapDribblePenalty` **permanece pausado**
- Não testar penalty 3/cap5
- Não reward half-space
- Não reativar u10/u11/u8
- Foco: **por que o pool não contém / preserva cut-in**
