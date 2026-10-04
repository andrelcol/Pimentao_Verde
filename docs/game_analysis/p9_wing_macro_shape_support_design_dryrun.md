# P9WingMacroShapeSupportDesignDryRun

Diagnóstico/design offline: **forma ofensiva macro** para u7/u8/u10/u11 estarem em posições úteis **antes** do passe para p9 na wing — sem depender de reação T−5.

**Escopo:** mapa de código + replay de logs + policies macro virtuais. Sem implementação, partidas, A/B, Chain/pass generator/evaluator, nem commit.

**Script:** `script/analyze_p9_wing_macro_shape_support_design_dryrun.py`  
**Output:** `/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt`

**Contexto:**

- `P9PreEntryCollectiveSupportDryRun`: suporte reativo T−5 não escala (14% reach T−10)
- `P9WingTrapEntryDecisionAudit`: 60% traps = `pass_to_p9_wing_entry`
- `P9WingFormationLineLagAudit`: u8 mediana 33m, 0/398 ≤15m

**Features permanecem `false`:** todas micro-features p9 wing listadas nos audits anteriores.

---

## Pergunta central

> Qual mudança de shape/posicionamento faria o p9 receber na wing com pelo menos uma opção safe e passável em half-space/center ou recycle central?

**Resposta curta:** **u10 ball-side half-space persistente** — teoricamente safe em 100% dos slots macro, mas só **~26%** dos eventos já estão ≤15m do slot alvo (gap mediano ~10m). **u8 trailer não viável.** Passer follow-underlap ajuda **~6.5%**.

---

## A. Código/shape analisado

### Pipeline movimento sem bola

```
Bhv_BasicMove → Strategy::getPosition(unum)
  → pimentao_verde_offensive_move (se ofensivo)
  → Strategy::updatePosition → Formation::getPositions(ball_inertia)
  → GoToPoint(home) + unmark/scape_voronoi
```

### Roles F433 (`strategy.cpp:1408–1415`)

| Unum | PostLine | Post |
|------|----------|------|
| u7 | half | pp_lh |
| u8 | forward | pp_rh |
| u9–u11 | forward | pp_lf / pp_cf |

### Por que cada jogador falha hoje

| Jogador | Causa estrutural |
|---------|------------------|
| **u8** | Home pp_rh **central/half-space** na inércia da bola; ~32m do p9 wing; sem regra trailer; excluído de v2Support/scape/presupport |
| **u10** | Home CF **central**; trap ~20m vs good ~15m do p9; fora half-space passável |
| **u11/u7** | ~11m visualmente; **passam** para p9 (55%+37%) mas passe **p9→passador não gerado/safe** no Chain |
| **Formação** | Delaunay na **bola**, não no p9; sem ball-side compactness |

### Respostas Parte 1

| Pergunta | Resposta |
|----------|----------|
| Home position? | **Sim** — principal driver |
| Regra por linha? | u7 half não scape; u8 pp_rh longe em y |
| Ball-side compactness? | **Ausente** |
| Second-line trailer? | **Não existe** |
| Atraso? | Offset **estrutural**, não T−5 |
| Conflito passador? | **Sim** — u11/u7 passam mas não são outlet passável |

---

## B. Cohorts analisados

| Cohort | N |
|--------|---|
| Trap `pass_to_p9_wing_entry` | **269** |
| Good pass-to-p9 (non-trap) | **72** |
| Good p9 wing dribble | **143** |

60 matches, 7 lotes (mesmos do entry/pre-entry audit).

Refs: `p9_pre_entry_collective_support_dryrun.txt`, `p9_wing_trap_entry_decision_audit.txt`, `p9_wing_formation_line_lag_audit.txt`, `p9_wing_dribble_generator_tiebreak_audit.txt`

---

## C. Diferença trap vs good

| Métrica | Trap | Good pass | Good dribble |
|---------|-----:|----------:|-------------:|
| u8 dist→p9 | 31.9 m | 29.5 m | 32.9 m |
| **u10 dist→p9** | **19.9 m** | **15.5 m** | 18.2 m |
| u11 dist→p9 | 10.8 m | — | 8.9 m |
| safe_fwd | 0.06 | 0.29 | 0.20 |
| compact ≤15m | 1.1 | 2.1 | — |

**Discriminador forte:** **u10 mais perto** nos good pass (~15m vs ~20m). u8 **igualmente longe** em todos os cohorts — não diferencia trap vs good.

**Passers trap:** u11 148, u7 100, u10 13, u5 8.

---

## D. Por que u8/u10/u11/u7 estão fora de função

1. **u8:** formação mantém pp_rh centralizado; 0% ≤15m do p9 (formation lag audit)
2. **u10:** CF centralizado; good pass tem u10 ~4m mais perto — correlaciona com não-trap
3. **u11/u7:** proximidade visual não gera passe p9→suporte no Chain (0 gen/safe)
4. **safe_fwd ≈ 0:** pool não vê forward; shape não compacta ball-side **antes** do passe

---

## E–I. Policies macro virtuais

Simulação: **shape persistente** — jogador **já** no slot macro no momento do passe (reach=0 teórico). Métrica de viabilidade real: **gap** = distância posição actual → slot macro.

### Critérios candidatos a implementação

- Cobrir ≥40–50% com gap ≤15m
- Safe pass after receive ≥30%
- Não depender de T−5
- Não usar u8 se sem reach
- Não só backward wing recycle

### Policy A — u10 ball-side half-space

Slots: dx −2/0/+2, inward 8/10/12 vs target p9.

| Métrica | Valor |
|---------|-------|
| macro_safe (teórico) | **269/269 (100%)** |
| **gap ≤15m** | **70/269 (26.0%)** |
| gap mediano | 10.3 m |
| recycle central | 100% |
| Veredicto | **MARGINAL** |

### Policy B — u8 second-line trailer

Slots: dx −10/−8/−6, inward 10/12/14.

| Métrica | Valor |
|---------|-------|
| macro_safe | **0/269 (0%)** |
| gap ≤15m | 0% |
| gap mediano | 20.3 m |
| Veredicto | **NÃO VIÁVEL** |

Slots backward/recycle inviáveis na distância física p9→u8.

### Policy C — passer follow-underlap (u7/u11)

Underlap inside após passe; 248 eventos com passer 7/11.

| Métrica | Valor |
|---------|-------|
| macro_safe | **16/248 (6.5%)** |
| lost_risk | 12 |
| Veredicto | **NÃO VIÁVEL** (subset estreito) |

### Policy D — compact mini-block (u10 + u8 + passer)

| Métrica | Valor |
|---------|-------|
| macro_safe teórico | 269/269 |
| gap ≤15m | 26.0% |
| def_hole | 8/269 |
| Veredicto | **MARGINAL** — u8 não contribui safe |

### Policy E — conservative formation shift

u10 dx 0/+1/+2; u8 dx −6/−4; passer dx 0/+1.

| Métrica | Valor |
|---------|-------|
| macro_safe teórico | 269/269 |
| gap ≤15m | **72/269 (26.8%)** |
| gap mediano | 9.5 m |
| Veredicto | **MARGINAL** |

### Policy F — no viable macro

**0/269** sem safe teórico em A/B/C — macro shape **cobre** todos teoricamente via u10; limitação é **gap posicional**, não geometria do slot.

---

## J. Melhor desenho macro offline

| Rank | Policy | macro_safe | gap≤15m | Notas |
|------|--------|----------:|--------:|-------|
| 1 | **A u10 half-space** | 100% | 26% | Melhor trade-off |
| 2 | E conservative | 100% | 27% | Similar, menos agressivo |
| 3 | D mini-block | 100% | 26% | u8 não agrega |
| — | C passer follow | 6.5% | — | Subset only |
| — | B u8 trailer | 0% | 0% | Descartar |

---

## K. Riscos

| Risco | Detalhe |
|-------|---------|
| Gap posicional | 74% dos traps: u10 **>15m** do slot macro ideal |
| Bloco compacto | Concentração same-side; 8 def_hole em Policy D |
| u8 trailer | Exposição transição; 0% safe |
| Passer follow | 6.5% — underlap geometry often lateral/backward |
| Chain disconnect | Shape macro não garante passe gerado — proxy físico ≠ pass generator |

---

## L. Recomendação final

| Prioridade | Ação |
|------------|------|
| **1** | **Sanity posicional u10 macro half-space** (Policy A/E) — offset formação ball-side, **sem Chain preference** |
| **2** | Medir se gap≤15m sobe de 26% → 40%+ antes de bloco |
| **3** | **Não implementar u8 trailer** como eixo (0% safe) |
| **4** | Passer follow-underlap: subset 6.5% — só como complemento, não root fix |
| **5** | Se sanity u10 macro não atingir 40% gap≤15m: **pausar linha p9 wing** e documentar limitação |
| **6** | Despriorizar p9 wing como caminho ofensivo até redesign F433 ball-side |

**Não retomar:** micro-features reativas (pre-entry T−5, trap penalty, cut-in, u11 escape, presupport).

### Próximo passo concreto (se aprovado)

Implementar **sanity posicional u10 macro** — alterar target u10 quando bola no lado do p9 + posse + p9 wide, **sem** mexer em Chain/scoring. Critério de sucesso: gap≤15m ≥40% nos mesmos 269 eventos replay.

---

## Como reproduzir

```bash
python3 script/analyze_p9_wing_macro_shape_support_design_dryrun.py
# output: /tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt
```
