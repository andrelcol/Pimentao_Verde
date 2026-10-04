# P9PreEntryCollectiveSupportDryRun

Diagnóstico/design offline: **suporte coletivo antes do passe para p9 na wing**, para que o passe não resulte em trap sem saída.

**Escopo:** apenas análise de logs + simulação de slots/policies virtuais. Sem implementação, partidas, A/B, alteração de Chain/pass generator/evaluator, nem commit.

**Script:** `script/analyze_p9_pre_entry_collective_support_dryrun.py`  
**Output:** `/tmp/pv_debug/p9_pre_entry_collective_support_dryrun.txt`

**Contexto (`P9WingTrapEntryDecisionAudit`):**

- 60.4% dos traps = `pass_to_p9_wing_entry`
- u10/u11 ~28–30 m no entry; 97% sem alternativa safe no top-5
- Micro-features pós-trap pausadas; causa = **coletivo antes do passe**

**Features permanecem `false`:** `P9WingTrapDribblePenalty`, explicit cut-in, u10/u11 escape, presupport u10, half-space, `PassTo9TrapRiskPenalty`, AdvancedOffensiveSupport.

---

## Evento base

- `PlayOn`
- Passe selecionado (ou candidato) **para p9** com target wing x35–60, |y| alto
- Follow-up → trap/stagnant/wing (cohort trap) ou não (cohort good)
- Suporte safe forward/center ausente ou muito baixo

**269 eventos trap** alinhados ao entry audit (270 `pass_to_p9_wing_entry`).

---

## A. Batches analisados

| Batch | Matches |
|-------|---------|
| `p9_explicit_wing_cut_in_dribble_sanity_20260630_131907` | 5 |
| `p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349` | 18 |
| `p9_wing_trap_dribble_penalty_guarded_ab_20260630_041237` | 10 |
| `p9_wing_trap_dribble_penalty_guarded_sanity_20260629_212333` | 5 |
| `p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250` | 5 |
| `p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038` | 7 |
| `p9_presupport_u10_intermediate_slot_sanity_20260629_114757` | 10 |
| **Total** | **60** |

Ref cruzada: `/tmp/pv_debug/p9_wing_trap_entry_decision_audit.txt`

---

## B. pass_to_p9_wing_entry

| Cohort | N |
|--------|---|
| Trap (passe → trap/stagnant) | **269** |
| Good (passe wing p9, não trap) | **72** |

---

## C. Quem passa para o p9 (trap)

| Métrica | Valor |
|---------|-------|
| Passer dominante | **u11 (148)**, u7 (100), u10 (13), u5 (8) |
| Target lane | 100% wing |
| Pass safe no chain | **0/269** |
| Sem alternativa safe top-5 | **269/269 (100%)** |

**Leitura:** o passe para p9 na wing é escolhido **sem** alternativa safe no pool — gate offline só funcionaria se existisse alt (não existe hoje).

---

## D. Estado do suporte no momento do passe (trap)

| Jogador | dist→p9 | mark | gen/safe pass p9→mate |
|---------|--------:|-----:|------------------------|
| **u11** | **10.8 m** | 3.8 m | 0 / 0 |
| u7 | 10.9 m | 5.9 m | 0 / 0 |
| u10 | 19.9 m | 5.2 m | 0 / 0 |
| **u8** | **31.9 m** | 4.7 m | 0 / 0 |

| Snapshot | Média |
|----------|------:|
| safe_fwd | 0.06 |
| within_15 m | 0.50 |

**Paradoxo aparente:** u11/u7 **perto** (~11 m) mas **nenhum** passe p9→suporte gerado/safe no chain. Suporte visual ≠ passável.

---

## E. Timing / triggers

| Trigger | Mediana | Detectável |
|---------|--------:|-----------:|
| **pass_to_9_candidate** (chain) | **T−5** | **206/269 (77%)** |
| team_on_p9_side | T−5 | 116/269 |
| ball_wing_progression | T−3 | 70/269 |
| p9_wide_target | T−10 | 33/269 |
| p9_wing_isolated | T−3 | 10/269 |

### Reach virtual slot (posição histórica em T−N → slot no target p9)

| Trigger | u11/u10/u8 reach físico |
|---------|-------------------------|
| T−10 | **38/269 (14.1%)** |
| T−8 | 16/269 (5.9%) |
| T−5 | 21/269 (7.8%) |
| T−3 | 11/269 (4.1%) |

**Janela real:** candidato pass-to-9 detectável ~5 ciclos antes, mas **reach pré-entry T−10 só ~14%** — tarde demais na maioria.

---

## F. Resultado por jogador (slots virtuais, trap)

Grids testados (relativos ao target p9):

| Jogador | Grid dx / inward | reach≤8 (no passe) | safe_proxy | leaves_wing |
|---------|------------------|-------------------:|-----------:|------------:|
| **u11** short escape | +1/+2/+3 × 6/8/10 | **153/269 (57%)** | **50/269 (19%)** | 266/269 |
| u10 half-space | 0/+2/+4 × 8/10/12 | 41/269 | 37/269 | 269/269 |
| **u8** trailer | −8/−6/−4 × 10/12/14 | **0/269** | 0/269 | 269/269 |
| u7 safety | −6/−4/−2 × 6/8/10 | 56/269 | 0/269 | 269/269 |

**Melhor actor individual:** **u11** — único com safe_proxy material (~19%) quando já perto no momento T.

**u8:** structuralmente **fora** — 32 m médios, zero reach em qualquer grid trailer.

---

## G. Resultado por combinação

| Combo | all_reach T−10 | any_safe | leaves_wing |
|-------|---------------:|---------:|------------:|
| u11 + u8 | **0/269** | 50/269 | 269/269 |
| u11 + u10 | 17/269 | 56/269 | 269/269 |
| u10 + u8 | 0/269 | 37/269 | 269/269 |
| mini-block (11+10+8) | **0/269** | 56/269 | 269/269 |

**Bloco mínimo com 2 jogadores:** só **u11+u10** tem reach conjunto em 17 eventos (~6%) — **insuficiente**.

---

## H. Policies offline A–E

| Policy | covered | reach (pass ou early) | safe após recepção | leaves_wing | gate / no_viable |
|--------|--------:|----------------------:|-------------------:|------------:|-----------------:|
| **A** u11 pre-entry | 269 | 180 | **50** | 266 | — |
| **B** u11 + u8 | 269 | 55 | 50 | 269 | — |
| **C** mini-block | 269 | 64 | **56** | 269 | — |
| **D** delay/gate passe | 269 | 0 | 0 | 0 | gate **0**, no_viable **116** |
| **E** no support T−10 | 269 | — | — | — | **no_viable 231 (86%)** |

### Interpretação

| Policy | Veredicto |
|--------|-----------|
| **A** | u11 **parcial** — se já perto no passe, slot safe em ~19%; pré-entry T−10 só ~14% |
| **B** | u8 **puxa reach down** (55 vs 180) — trailer não chega |
| **C** | +6 safe vs A; bloco não melhora reach (0 all_reach T−10) |
| **D** | **Inútil** — 0 alternativas safe para redirecionar passe |
| **E** | **86%** sem suporte viável mesmo com 10 ciclos de aviso |

---

## F2. Trap vs good pass-to-p9

| Métrica | Trap | Good |
|---------|-----:|-----:|
| u11 dist→p9 | 10.8 m | 10.0 m |
| u10 dist→p9 | 19.9 m | **15.5 m** |
| safe_fwd | 0.06 | **0.29** |
| u11 virtual reach≤8 | 153/269 | 62/72 |

**Diferença:** good não é “u11 mais perto” — é **u10 mais perto** e **mais opções forward safe**. Trap = passe para p9 **sem** contexto passável mesmo com u11 próximo.

---

## I. Diagnóstico final

| Pergunta | Resposta |
|----------|----------|
| Suporte pré-entry é viável? | **Parcial só u11** (~19% safe slot); **não** em escala (>80% sem reach T−10) |
| Quem se move primeiro? | **u11** (short escape); u10 secundário; **u8 não** |
| Bloco ou um jogador? | **u11 alone** — bloco falha por u8 distance |
| Atrasar/gatear passe? | **Inútil hoje** — 100% sem alt safe no top-5 |
| Formação inteira? | **Sim** — u8 a 32 m é limitação estrutural |

### Causa em camadas

```
T−5: pass_to_9 candidate aparece (77%)
     u11/u7 ~11 m mas passe p9→mate não gerado/safe
T:   passe u11/u7 → p9 wing (269 traps)
     safe_fwd ≈ 0
T+3: trap/stagnant, sem inside30/chute
```

Micro-slot u11 **pós-recepção** (escape pausado) chega tarde; **pré-entry** precisa trigger em T−8/T−10 mas posição atual não permite reach em 86%.

---

## J. Próximo passo recomendado

| Prioridade | Ação |
|------------|------|
| 1 | **Documentar limitação estrutural** (u8 longe; passe para p9 sem pool safe) |
| 2 | **Não implementar** sanity posicional pre-entry até trigger T−10 com reach >50% (hoje 14%) |
| 3 | Se explorar linha estreita: **u11-only pre-entry sanity** (~19% teórico), sem preference/scoring/chain |
| 4 | **Não** perseguir mini-block u11+u10+u8 para reach — 0% all_reach T−10 |
| 5 | Design macro: **formação** (u8 second line), **u10 mais perto antes do passe**, gate `PassTo9` só após pool ter recycle |
| 6 | Considerar **pausar linha p9 wing** micro-features; foco coletivo + gate passe |

**Não retomar:** trap dribble penalty, cut-in, u10/u11 escape, presupport, half-space, pass preference.

---

## Parte 2 — Mapa de código (sem implementação)

| Componente | Onde actuaria | Estado |
|------------|---------------|--------|
| u11 pre-entry short escape | `bhv_offensive_move` / unmark antes do passe | off |
| u10 half-space pre-entry | presupport pocket | off |
| u8 second-line trailer | move_off collective | off |
| PassTo9TrapRiskPenalty | pass evaluation chain | off |
| AdvancedOffensiveSupport V/V2/V22 | move_off | off |

Nenhum gate runtime exige “suporte pronto antes de pass_to_p9”.

---

## Slots virtuais testados

| Jogador | dx (vs target p9) | inward | Objetivo |
|---------|-------------------|--------|----------|
| u11 | +1, +2, +3 | 6, 8, 10 | short escape passável |
| u10 | 0, +2, +4 | 8, 10, 12 | half-space progressivo |
| u8 | −8, −6, −4 | 10, 12, 14 | recycle/truncated |
| u7 | −6, −4, −2 | 6, 8, 10 | safety trailer |

Proxy físico: shift/speed, mark_dist, ball_toward, angle≤110°, dist 8–22 m.

---

## Como reproduzir

```bash
python3 script/analyze_p9_pre_entry_collective_support_dryrun.py
# output: /tmp/pv_debug/p9_pre_entry_collective_support_dryrun.txt
```
