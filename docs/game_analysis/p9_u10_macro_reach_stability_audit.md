# P9U10MacroReachStabilityAudit

Diagnóstico offline: por que `P9U10MacroHalfSpaceSupport` melhora a **geometria** do u10, mas não produz **reach real**, pocket sustentado ou passe p9→u10.

**Escopo:** análise de logs do sanity macro only. Sem implementação, partidas, A/B, Chain/pass generator/evaluator, nem commit.

**Script:** `script/analyze_p9_u10_macro_reach_stability_audit.py`  
**Output:** `/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt`

**Batch primário:**  
`/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_sanity_20260630_155036`

**Refs offline:**  
`p9_wing_macro_shape_support_design_dryrun.txt`, `p9_pre_entry_collective_support_dryrun.txt`, `p9_wing_trap_entry_decision_audit.txt`

---

## Contexto sanity macro

| Shape (promissor) | Execução (falhou) |
|-------------------|-------------------|
| u10 dist→p9 21.4→13.2 m | trigger_matched = 27 ciclos |
| gap≤15m = **66.7%** (alvo 40%) | reached_slot = **0** |
| safe_fwd proxy = **70.4%** | p9→u10 gen/safe/sel = **0** |
| lane 100% half-space | followups = **0** |
| move from home avg 12.6 m | janela única ~c700–730 (1 match) |

**Conclusão preliminar:** slot macro está certo; **trigger/release/reach/persistência** impedem pocket real.

---

## A. Batches analisados

5 partidas válidas; **100% dos 27 triggers** concentrados em `match_3` (~c700–730). Demais partidas: 0 triggers (condições p9_wide + ball wing simultâneas raramente satisfeitas).

---

## B. Trigger audit

| Classe | N | % dos audit rows |
|--------|--:|-----------------:|
| `defensive_third` (ball.x&lt;15) | 1324 | 88% |
| `no_possession` | 153 | 10% |
| `trigger_matched` (applied) | 19 | 1.3% |
| `slot_marked` (trigger ok, apply blocked) | 8 | 0.5% |

**Respostas:**

| Pergunta | Resposta |
|----------|----------|
| Trigger estreito? | **Sim** — 27 ciclos / 5 partidas; 1 janela temporal |
| `defensive_third` bloqueia build-up? | **Sim** — 1324 skips; gate ball.x&lt;15 muito agressivo |
| `no_possession` conservador? | **Parcial** — 153 skips; release imediato |
| Liga tarde / desliga cedo? | **Sim** — T-8/T-10 = 0% macro active antes de p9 carrier wing; T-5 = 43% |
| Target só perto do evento? | **Sim** — macro ativo ±2c em apenas **1.6%** dos p9 carrier wing |

---

## C. Release/hold audit

- **2 assignments** reconstruídas (duração 3–19 ciclos, avg 11)
- Release: 100% `defense_or_lost_possession`
- **Hold offline** (freeze target, 1.0 m/c, sem release precoce):

| hold_min | reached ≤3 m |
|----------|-------------|
| 3 | 0/2 |
| 5 | 0/2 |
| 8 | 0/2 |
| **10** | **1/2 (50%)** |

→ Persistência mínima ~10 ciclos necessária para 1 assignment alcançar pocket teórico.

---

## D. Reach audit

| Métrica | Valor |
|---------|------|
| gap→slot médio (applied) | 10.9 m |
| dist→p9 after target gap≤15m | **94.7%** (18/19) |
| gap reduzindo cycle-a-cycle | 12 steps |
| reached_slot runtime | **0** |

**Por que reached_slot=0:**

1. Distância inicial ~11–13 m → ~11 ciclos contínuos necessários
2. Release por ball.x&lt;15 ou perda de posse interrompe movimento
3. `slot_marked` bloqueia apply em 8/27 triggers
4. Target move quando p9 se desloca
5. 4/5 partidas nunca entram em trigger

---

## E. Slot variants (offline, 19 applied events)

| Variante | gap≤15m | safe_fwd | cycles_est | Nota |
|----------|--------:|---------:|-----------:|------|
| **V1 atual** (dx0, in10, max15) | **94.7%** | 100% | 10.9 | Melhor geometria |
| V2 conservative (dx-2, in8, max12) | 15.8% | 0% | 8.5 | **Piora** gap — não usar |
| V3 early ball-ref (in8) | 52.6% | 100% | 14.8 | Build-up mais cedo, mais longe |
| V4 hold + V1 | 94.7% | 100% | 10.9 | hold5 reach sim ~10% |
| V5 combined (in8, max12) | 73.7% | 94.7% | 9.9 | Compromisso |

**Slot atual está correto geometricamente.** O gargalo não é inward/dx — é **tempo de persistência**.

---

## F. Overlap p9 wing carrier

- 189 eventos p9 carrier wing (todas partidas)
- macro active ±2c: **3/189 (1.6%)**
- u10 dist→p9 at carrier: avg **19.8 m** (macro inativo na maioria)
- Chain p9→u10 (observação): **4** linhas em `top_candidates` (p9 kickable), **0 safe**, **0 selected**; 0% no overlap wing carrier

→ Geometria offline boa, mas **macro quase nunca coincide** com p9 carrier wing; quando coincide, Chain **não gera** passe utilizável.

---

## G. Diagnóstico

| Fator | Veredito |
|-------|----------|
| Slot geometry | ✅ CORRETO |
| Trigger | ❌ ESTREITO + TARDIO |
| Release | ❌ AGRESSIVO |
| Reach físico | ❌ INSUFICIENTE (sem hold) |
| Override movimento | ⚠️ possível (gap oscila) |
| Chain | ❌ p9→u10 ausente (observação) |

**Verdict geral:** `TRIGGER+RELEASE` — shape promissor, execução bloqueada por janela curta e release precoce.

---

## H. Recomendação (sem implementar neste passo)

Ordem sugerida:

1. **V4 hold mínimo 8–10 ciclos** + hysteresis release (ball.x / possession) — hold10 sim = 50% reach
2. **Ampliar trigger build-up** — relaxar `defensive_third` (ex. ball.x 20–25) ou hysteresis; early ball-ref só se T-10 precisar subir
3. **Não** adotar V2 conservative (destrói gap≤15m)
4. Se após hold+trigger u10 gap≤15m em carrier wing mas Chain continua 0 → **P9→U10 pass generation/score audit**
5. Se trigger continua &lt;50/partida após gates → pausar linha macro ou combinar com formation shift conservador

**Não mexer em Chain neste passo** — primeiro estabilizar reach/persistência.

---

## Como reproduzir

```bash
python3 script/analyze_p9_u10_macro_reach_stability_audit.py \
  --root /tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_sanity_20260630_155036
```

Output: `/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt`
