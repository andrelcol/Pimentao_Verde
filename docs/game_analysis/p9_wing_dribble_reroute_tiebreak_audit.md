# P9WingDribbleRerouteTieBreakAudit

Diagnóstico offline após A/B simétrico **FAIL** de `P9WingTrapDribblePenalty`.  
**Status:** feature **pausada** (`UseP9WingTrapDribblePenalty=false`). Nenhuma implementação neste passo.

**Script:** `script/analyze_p9_wing_dribble_reroute_tiebreak_audit.py`  
**Output:** `/tmp/pv_debug/p9_wing_dribble_reroute_tiebreak_audit.txt`

---

## Contexto

| Métrica A/B simétrico | Resultado |
|-----------------------|-----------|
| Guard | 137/137 flips de dribble/hold wing; 0 pass→* |
| trap@+3 | **+23.2pp** (piora) |
| stagnant@+3 | **+19.6pp** (piora) |
| wing@+3 | flat |
| Flips wing→wing | **129/137** (94%) |

**Hipótese:** a penalty rerouteia para outro dribble na mesma wing porque o pool/tie-break não oferece cut-in/pass competitivo.

---

## A. Código analisado

### Pipeline de seleção (ordem real)

```
BestFirstSearch → PassTo9TrapRiskPenalty (off)
  → choose_better_action()          [tie-break dribble por x / opp]
  → applyP9WingTrapDribblePenalty   [penaliza + rerank + flip guard]
  → (outras features off)
```

| Etapa | Arquivo | Comportamento |
|-------|---------|---------------|
| Geração dribble | `actgen_simple_dribble.cpp`, `short_dribble_generator.cpp`, `actgen_improved_dribble.cpp` | Grade 8ângos×dist; amostragem radial; **não** força cut-in |
| Score base | `sample_field_evaluator.cpp` | `ball_x` + `point_goal` dominam; bônus lateral |
| Tie-break dribble | `action_chain_graph.cpp` `choose_better_action` ~673–716 | Perto da linha: max `ball_x + goal_bonus`; senão: opp_cycle entre dribbles <3m |
| Penalty | `p9_wing_trap_dribble_penalty.cpp` | Penaliza dribble/hold **wing** com trap risk; rerank **todos** candidatos; flip se alt score pós-penalty > selected pós-penalty |
| Log pool | `game_analysis_decision_log.cpp` `chain_action_candidates` | Top-5 + contagens agregadas do pool |

### Respostas diretas

| Pergunta | Resposta |
|----------|----------|
| Pool contém cut-in/half-space? | No pool **total**, às vezes (~15% half_space em média); no **top-5 logado**, quase nunca |
| Se contém, por que perde? | **evaluation / ball_x** — dribble wing avançado pontua mais |
| Se não contém? | **Geração** — p9 em \|y\|>20 → amostras radiais permanecem wing |
| Penalty só troca wing→wing? | **Sim** — alt típica é dribble wing **não penalizado** (trap_risk menor ou x maior) |
| Penalty antes ou depois do tie-break? | **Depois** — tie-break x já fixou wing dribble “melhor” |

### Mecanismo do reroute wing→wing

1. Selected wing dribble recebe penalty −4…−6.
2. Outro dribble wing no pool **não** recebe penalty (trap_risk < 2, ou `hasSafeForwardSupport` true no pool, ou fora do critério `candidateMaintainsWing`).
3. Rerank escolhe esse dribble wing com score bruto maior que o penalizado.
4. `choose_better_action` já tinha favorecido progressão em x na wing.

---

## B. Batches analisados

| Batch | Matches | penalty_applied |
|-------|---------|-----------------|
| `p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349/experiment` | 9 | ~139 |
| `p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237/experiment` | 5 | ~74 |
| `p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333` | 5 | ~76 |
| **Total dedup** | — | **259** |

Referência cruzada: `p9_wing_dribble_incentive_audit.txt` (403 wing events baseline sem penalty).

- **Flips:** 255/259  
- **Wing→wing:** 218 (~85% dos flips; 94% no symmetric isolado)

---

## C. Distribuição do candidate pool

Ciclos `penalty_applied` com `chain_action_candidates` no mesmo cycle (n=143):

| Métrica | Média/ciclo |
|---------|-------------|
| Pool total | 162 |
| Wing | 136 |
| Half-space (any) | 21 |
| Center | 5 |
| Pass | 75 |
| Dribble | 87 |

**92.3%** dos ciclos: `half_space_dribble + center_dribble == 0` — **sem cut-in dribble gerado**.

Top-5 logado: quase sempre **5× dribble wing** (ex. cycle 1106: 23 candidatos, 0 cut-in dribble, top-5 todos wing).

---

## D. Por que wing→wing domina

| Motivo | Eventos |
|--------|---------|
| Sem não-wing no pool | 155 |
| Não-wing existe mas não no top-5 | 98 |
| Tie-break x progression | 3 |
| Pass não safe | 1 |
| Não-wing já vence score | 2 |

### Classes de flip (n=255)

| Classe | n | % |
|--------|---|---|
| wing_to_wider_wing | 135 | 53% |
| wing_to_same_wing_progression | 49 | 19% |
| wing_to_slightly_inside_still_wing | 20 | 8% |
| no_real_change | 20 | 8% |
| wing_to_pass | 17 | 7% |
| wing_to_half_space | 4 | 2% |
| outros | 10 | 4% |

**Conclusão:** problema **primário = geração + rerank intra-wing**; scoring de não-wing é secundário (raro no top).

---

## E. Melhor alternativa não-wing

| Métrica | Valor |
|---------|-------|
| Ciclos com melhor não-wing no top-5 | **6/259** (2.3%) |
| gap mediano selected−best_nonwing | 0.0 (nos 6 casos, competitivo ≤3pp) |
| pass safe no top-5 (total rows) | 31 |

### Follow-up +3 por classe de flip (progression snapshots)

| Classe | trap | stagnant | lost | wing |
|--------|------|----------|------|------|
| wing_to_wider_wing (135) | 20% | 17% | 6% | 30% |
| wing_to_same_wing_progression (49) | 20% | 20% | 20% | 37% |
| wing_to_pass (17) | 12% | 12% | 6% | 18% |
| wing_to_half_space (4) | 0% | 25% | 0% | 0% |

Wing→wing e wing→pass têm trap/stagnant **similares** — reroute não melhora materialmente o follow-up.

---

## F. Policies A–E (simulação offline)

| Policy | Descrição | would_flip | leaves_wing | center_hs | abort |
|--------|-----------|------------|-------------|-----------|-------|
| **A** | Bloquear reroute wing→wing | 20 | 5 | 5 | 215 |
| **B** | Penalizar **todos** wing dribbles do cohort | 110 | 5 | 5 | 0 |
| **C** (X=1…5) | Best non-wing se gap≤X | 5 | 5 | 5 | 254 |
| **D** (+1/+2/+3 cut-in) | Reward leve em cut-in dribble | 6 | 0 | 6 | 0 |
| **E** | Abort se sem não-wing seguro | 5 | 5 | 0 | 254 |

**Leitura:**

- **A** reduz reroute wing→wing mas **83% aborta** (fica no original penalizado ou sem alt).
- **B** força mais flips mas **ainda 149/259 ficam wing dribble** — penalizar só selected não basta.
- **C/D/E** quase nunca encontram alternativa — confirma **falta de candidato real**.
- **D** com +1…+3 só muda **6** ciclos — reward half-space **não** justificado ainda.

---

## G. Recomendação

### Pausar (confirmado)

- `UseP9WingTrapDribblePenalty=false` em JSON e env.
- **Não** testar penalty 3/cap5.
- **Não** adicionar reward half-space/cut-in ainda.

### Próximos diagnósticos (sem implementar comportamento ainda)

1. **Dribble generator audit** — por que 92% dos ciclos wing não geram `half_space_dribble` / `center_dribble` com p9 em x∈[35,60], \|y\|>18.
2. **`choose_better_action` audit** — tie-break x antes da penalty empurra wing progression.
3. Se for reabrir a feature (futuro, pós-diagnóstico):
   - **Policy A** como guard adicional (proibir flip para dribble wing).
   - **Policy B** (penalizar cohort inteiro de wing dribbles) só após dry-run com logs completos do pool.

### O que não fazer

| Ação | Motivo |
|------|--------|
| Reward half-space leve | Policy D: 6/259 afetados |
| Penalty menor | Problema não é magnitude — é **falta de destino** |
| Reativar u10/u11/u8 | Fora de escopo; não resolve pool dribble |

---

## Como reproduzir

```bash
python3 script/analyze_p9_wing_dribble_reroute_tiebreak_audit.py \
  --out /tmp/pv_debug/p9_wing_dribble_reroute_tiebreak_audit.txt
```

Flags experimentais permanecem **false**. Sem partidas. Sem commit.
