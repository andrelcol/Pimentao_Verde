# P9WingTrapEntryDecisionAudit

Diagnóstico offline: **qual decisão coloca o p9/bola na wing trap** e se havia alternativa segura **antes** da entrada no trap.

**Escopo:** apenas análise de logs existentes + mapa de código. Sem implementação, partidas, A/B, alteração de flags, nem commit.

**Script:** `script/analyze_p9_wing_trap_entry_decision_audit.py`  
**Output:** `/tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt`

**Contexto da linha (resumo):**

- Wing advance visualmente promissor, mas não converte (trap/stagnant alto; inside30/chute ~nulos).
- Micro-features **pós-entry** pausadas: `P9WingTrapDribblePenalty`, explicit cut-in, u10/u11/u8.
- Hipótese: não há saída individual segura **depois** do trap; a causa está na **decisão de entrada**.

---

## Definição de evento

### Trap anchor (ciclo T)

- `PlayOn`
- p9 ou bola na wing ofensiva: dist-to-goal **35–60 m**, `|y| ≥ 18`
- p9 carrier/kickable ou envolvido via `offensive_support_snapshot` / `player_09_decision`

### Follow-up obrigatório (+3 ou +5)

- bola permanece `wing`
- `trap` (dist não avança) ou `stagnant`
- **sem** `inside30`
- **sem** chute (`shoot_generator_summary`)

### Entry point (reconstrução)

Primeiro ciclo anterior em que bola/p9 **entra** na zona wing crítica (x35–60, |y| alto), via:

- posição da bola
- p9 vira carrier/kickable na wing
- ação selecionada que leva bola/p9 para a zona

Registra-se: `cycle_entry`, `cycle_trap`, holder, ação, target, lane antes/depois, score, top chain candidates, lookbacks T−20/10/5/3/1.

### Cohort de comparação (“good”)

Entradas wing do p9 (mesma zona) cujo follow-up **não** vira trap/stagnant: saída para center/half-space, inside30, ou chute.

---

## A. Batches analisados

| Batch | Matches |
|-------|---------|
| `p9_explicit_wing_cut_in_dribble_sanity_20260630_131907` | 5 |
| `p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349` (experiment + baseline) | 18 |
| `p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237` (experiment + baseline) | 10 |
| `p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333` | 5 |
| `p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250` | 5 |
| `p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038` | 7 |
| `p9_presupport_u10_intermediate_slot_sanity_20260629_114757` | 10 |
| **Total** | **60** |

Fontes por match: `progression_analysis.jsonl`, `support_analysis.jsonl`, `player_09_decision.jsonl`, `chain_action_candidates`, `kick_decision` / `cycle_snapshot` (via `analyze_pre_wing_trap_circulation`).

**Nota técnica:** lotes com `arm_meta.json` na raiz exigiam filtrar `arm_*` só a diretórios em `discover_match_dirs` (corrigido no script).

---

## B. Trap entries identificadas

| Métrica | Valor |
|---------|-------|
| Eventos trap (definição acima) | **447** |
| Good wing entries (cohort comparação) | **231** |

---

## C. Distribuição dos tipos de entry (trap cohort)

| Tipo | N | % |
|------|---:|---:|
| `pass_to_p9_wing_entry` | 270 | **60.4%** |
| `p9_repeated_wing_dribble_entry` | 141 | 31.5% |
| `p9_self_dribble_entry` | 6 | 1.3% |
| `teammate_dribble_to_p9_wing_side` | 15 | 3.4% |
| `lateral_pass_entry` | 4 | 0.9% |
| `forced_clearance_or_no_alternative` | 7 | 1.6% |
| `unknown` | 4 | 0.9% |

**Ações no ciclo de entry:** dribble 301, pass 114, hold 7, vazio 24.

**Leitura:** a entrada no trap é dominada por **passe para o p9 na wing** (60%). Drible repetido do p9 na wing soma **33%** — tipicamente progressão wing após já estar na faixa lateral, não entrada “fria” por self-dribble isolado (1.3%).

---

## D. Tempo entre entry e trap

| Métrica | Ciclos |
|---------|--------|
| Mediana entry→trap | **8** |
| p25 / p75 | 2 / 17 |
| ≤3 ciclos | 127/447 (28.4%) |
| ≤5 ciclos | 168/447 (37.6%) |

Há janela teórica para intervenção **antes** do trap consolidar, mas em ~28% o trap já está a ≤3 ciclos da entry — suporte estrutural dificilmente “chega” nesse intervalo.

---

## E. Estado de suporte no entry (trap)

| Métrica | Média |
|---------|------:|
| Safe forward passes | 0.1 |
| Teammates ahead central/half-space | 0.2 |
| Mates within 15 m | 0.9 |
| Nearest opponent (m) | 5.9 |
| Dist p9→u7 | 29.5 m |
| Dist p9→u8 | (amostra esparsa nos logs) |
| Dist p9→u10 | 28.4 m |
| Dist p9→u11 | 30.4 m |

**Conclusão E:** suporte **forward/central passável** quase inexistente; u10/u11 **~28–30 m** do p9 no entry — visualmente podem existir linhas, mas não como opção safe no chain top-5.

---

## F. Alternativas disponíveis no entry (trap)

| Alternativa no top-5 chain | Eventos |
|----------------------------|--------:|
| `safe_switch` | 10/447 |
| `safe_backward` / recycle | 5/447 |
| `safe_pass_10_11` | 8/447 |
| `safe_central_dribble` | **0/447** |
| Sem nenhuma safe no top-5 | **434/447 (97.1%)** |

Perguntas do brief:

| Pergunta | Resposta |
|----------|----------|
| Existia pass safe central? | Quase nunca (≤13 eventos com switch/recycle/pass10-11) |
| Existia recycle seguro? | 5/447 |
| Existia dribble half-space? | 0/447 |
| Existia hold melhor? | Não mensurável como “melhor” — hold raro no entry |
| Existiva shoot? | Excluído pelo follow-up (sem chute pós-trap) |
| Alternativa tiraria da wing? | Nos poucos casos com alt safe, sim — mas score gap grande |

---

## G. Comparação trap vs non-trap (good cohort)

| Métrica | Trap | Good |
|---------|-----:|-----:|
| `pass_to_p9_wing_entry` | **60.4%** | **9.1%** |
| Entradas p9 dribble (self + repeated) | 36.2% | **83.5%** |
| Avg safe forward passes | 0.1 | 0.2 |
| Avg dist p9→u10 | 28.4 m | ~0* |

\*Distância u10 no good cohort frequentemente &lt;15 m (p9 já com suporte próximo) — amostra com posição válida.

**O que diferencia entrada ruim de boa:**

1. **Trap:** decisão de **terceiro** passando para p9 isolado na wing (60%).
2. **Good:** p9 **já** na wing por drible próprio com contexto menos “recepção isolada” (83% dribble).
3. Suporte passável marginalmente melhor no good, mas ambos com safe_fwd ≈ 0 — o discriminador forte é **tipo de entry**, não volume de safe passes.

---

## H. Policies offline A–E

Simulação **sem implementar** — flips teóricos se a policy trocasse selected por melhor alt safe no chain top-5.

| Policy | Affected | Would flip | Leaves wing | Abort |
|--------|--------:|-----------:|------------:|------:|
| **A** entry trap risk (sem suporte + mates longe + pressão) | 447 | 200 | **7** | 247 |
| **B** pass-to-p9 gate gap≤1 | 270 | 8 | 7 | 262 |
| **B** gap≤2 | 270 | 8 | 7 | 262 |
| **B** gap≤3 | 270 | 8 | 7 | 262 |
| **B** gap≤5 | 270 | 11 | 10 | 259 |
| **C** p9 self-dribble gate | 147 | **0** | 0 | 147 |
| **D** recycle-before-trap | 447 | 12 | 12 | 435 |
| **E** no safe alternative | 447 | **434** | 0 | 13 |

### Interpretação por policy

| Policy | Veredicto |
|--------|-----------|
| **A** | Penalidade de entry mudaria decisão em 45%, mas **só 7** sairiam da wing — risco de reroute wing→wing (eco do `P9WingTrapDribblePenalty`). |
| **B** | `PassTo9TrapRiskPenalty` alinhado ao root cause, mas **≤11 flips** mesmo com gap 5 — faltam alvos safe no pool. |
| **C** | Inútil no estado atual: zero `safe_central_dribble`, recycle insuficiente. |
| **D** | Recycle teórico em 12 eventos apenas. |
| **E** | **97%** dos traps = **sem alternativa safe estrutural** no momento da entry. |

**Melhor opção teórica:** nenhuma policy micro resolve em escala; **B** é a direção correta *se* o pool ganhar alternativas safe (coletivo/formação), não como tweak isolado.

---

## I. Diagnóstico final

Respostas às perguntas do brief:

| Pergunta | Resposta |
|----------|----------|
| Entrada vem mais de passe para p9 ou drible do p9? | **Passe para p9 (60%)** no trap cohort; drible repetido é segundo (32%). |
| Acontece cedo demais para suporte chegar? | **Sim** — u10/u11 ~28–30 m; ≤28% trap em ≤3 ciclos após entry. |
| Havia suporte visual mas não passável? | **Provável** — `ahead_central` baixo, safe_fwd ≈ 0; chain não lista passes safe. |
| Faltava alternativa segura já no entry? | **Sim em 97%** dos casos (Policy E). |
| Chain condenado à wing por falta de opção? | **Sim** — top-5 sem recycle/switch/cut-in safe. |
| Intervenção correta antes do p9 receber? | **Sim** — bloquear/penalizar **pass-to-p9 wing entry** só ajuda se existir alt; hoje quase não existe. |

### Causa raiz (síntese)

```
Terço final / meio avançado
    → passe para p9 na wing (60% dos traps)
    → u8/u10/u11 longe + sem passe safe forward/central
    → p9 progride por dribble wing repetido (32%)
    → trap/stagnant; inside30/chute nulos
```

Não é primariamente:

- scoring ball_x pós-entry (problema é **antes** do trap);
- `P9WingTrapDribblePenalty` / cut-in / u11 escape (atuam **depois**);
- falta de trigger geométrico (entrada **acontece**; conversão não).

É primariamente:

1. **Decisão coletiva de alimentar p9 na wing sem suporte passável**
2. **Limitação estrutural de formação/timing** (u8 longe, u10/u11 fora de raio de passe safe)

---

## J. Próximo passo recomendado

| Condição | Ação |
|----------|------|
| pass_to_p9 dominante **e** havia alternativa safe | Retomar **entry gate** (`PassTo9TrapRiskPenalty`), não trap penalty pós-entry |
| p9 self-dribble dominante **e** havia alternativa | Sanity entry-dribble gate |
| **Sem alternativa safe (caso atual: 97%)** | **Pausar micro-features**; documentar limitação; **design formação/coletivo** |

**Recomendação deste audit:** terceira linha — **pausar micro-features** e investir em:

- posicionamento u8/u10/u11 para **reach passável** antes do passe para p9;
- reduzir frequência de `pass_to_p9_wing_entry` via movimento off-ball, não só penalty;
- dry-run futuro de `PassTo9TrapRiskPenalty` **só após** simular pool com suporte coletivo melhorado.

**Não retomar agora:** `P9WingTrapDribblePenalty`, explicit cut-in, u10/u11/u8 escapes, preference de passe.

---

## Parte 2 — Inspeção de código

### Onde a decisão de entrada é tomada

| Decisão | Local |
|---------|-------|
| Passe para p9 na wing | `StrictCheckPassGenerator` → candidatos no BFS `ActionChainGraph` |
| Drible p9 para wing | `ShortDribbleGenerator`, `ActGen_ImprovedDribble`, `ActGen_SimpleDribble` |
| Repeated wing dribble | Mesmos geradores; **sem memória** de trap state |
| Score unificado | `SampleFieldEvaluator` (**ball_x** dominante) − danger − spend |
| Tie-break dribble | `choose_better_action` (opp_cycle / ball_x local) |
| PassTo9TrapRiskPenalty | Hook em pass evaluation — **`UsePassTo9TrapRiskPenalty: false`** |
| P9WingTrapDribblePenalty | Pós-seleção rerank — **`UseP9WingTrapDribblePenalty: false`** |
| Explicit cut-in | Injeção pós-`generate` — **`UseP9ExplicitWingCutInDribbleCandidates: false`** |

### Gates existentes?

| Gate | Existe? |
|------|---------|
| “Passar para p9 isolado na wing” | **Parcial** — `PassTo9TrapRiskPenalty` (off); exige safe alt + trap risk score |
| “Entrar na wing sem suporte” | **Não** no evaluator runtime; só snapshots offline |
| Penalidade por deixar p9 em trap state | **Não** no evaluator global |
| Detectar trap **antes** de entrar | **Não** — progression/support medem estado corrente, não projeção de isolamento |

### Flags experimentais (confirmado `false`)

`UsePassTo9TrapRiskPenalty`, `UseP9WingTrapDribblePenalty`, `UseP9ExplicitWingCutInDribbleCandidates`, `UseP9U11ShortEscape*`, `UseP9HalfSpaceSupportPreSupportU10`, etc.

---

## Parte 3 — Relação com linhas anteriores

Eventos trap que **teriam sido candidatos** a features pausadas (marcação estrutural, não efeito medido):

| Feature | Trap events marcados |
|---------|---------------------:|
| `PassTo9TrapRiskPenalty` | 270 |
| `P9WingTrapDribblePenalty` / explicit cut-in | 147 |
| u11 short escape / u10 presupport / u8 collective | 447 (todos — suporte sempre longe) |

Nenhuma feature pausada ataca o **pass-to-p9 entry** com alternativa disponível; u10/u11/u8 falham por **distância estrutural**, não por toggle off.

---

## Referências cruzadas

| Audit | Relevância |
|-------|-----------|
| `P9WingDribbleGeneratorTieBreakAudit` | Pós-entry: pool 99.5% wing dribble no top-5 |
| `P9WingDribbleRerouteTieBreakAudit` | Penalty reroute wing→wing |
| `P9ExplicitWingCutInDribbleCandidates` sanity | 0 accepted — safety 100% pós-trap |
| `PreWingTrapCirculationAudit` | Origem circulatória / pass_to_9 |

---

## Como reproduzir

```bash
python3 script/analyze_p9_wing_trap_entry_decision_audit.py
# output: /tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt
```

Batches customizados:

```bash
python3 script/analyze_p9_wing_trap_entry_decision_audit.py \
  --roots /tmp/pv_debug/batch_runs/<batch_dir> \
  --max-slot 9
```
