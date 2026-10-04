# P9U10LeadPocketTimingSyncAudit

Diagnóstico offline: por que o **target V3** é forward/aligned/passável (~11.8m p9→target), mas o **corpo do u10** continua ~20m do p9 no momento em que p9 vira carrier na wing.

**Escopo:** análise de logs existentes. Sem implementação, partidas, A/B, Chain, pass generator, ShootGenerator, evaluator global, rewards/penalties, preference de passe, nem commit.

**Script:** `script/analyze_p9_u10_lead_pocket_timing_sync_audit.py`  
**Output:** `/tmp/pv_debug/p9_u10_lead_pocket_timing_sync_audit.txt`

---

## Inputs

| Source | Path |
|--------|------|
| **Primary (V3 lead-pocket)** | `/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_lead_pocket_sanity_20260630_215228` |
| V2 reach-stable compare | `/tmp/pv_debug/batch_runs/p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301` |
| Pass generation audit | `/tmp/pv_debug/p9_u10_macro_pass_generation_score_audit.txt` |
| Reach stability audit | `/tmp/pv_debug/p9_u10_macro_reach_stability_audit.txt` |
| Macro shape dryrun | `/tmp/pv_debug/p9_wing_macro_shape_support_design_dryrun.txt` |

---

## Contexto V3 sanity

| Target (PASS) | Body no carrier (FAIL) |
|---------------|--------------------------|
| `forward_aligned_pocket_events` = **94** | `reached_slot` **43 → 8** (V2→V3) |
| target: forward 79, aligned 21, backward 12 | u10 dist→p9 avg **19.8m** (≈ V2 19.4m) |
| `p9_to_target_dist` avg **11.8m** | u10 ≤15m: **4/116** |
| Chain reagiu mais: gen 14→**31**, safe 3→**15** | generated ainda **84% backward** |
| | macro T-10 at carrier: **10.3%** (V2 era **32.8%**) |

**Conclusão preliminar:** geometria do target corrigida; falha é **sincronização/timing/reach físico** — u10 não converte target em posição wm no carrier.

---

## A. Batches analisados

| Batch | Matches | Overlap carriers | Audit triggers | fwd pocket audits |
|-------|--------:|-----------------:|---------------:|------------------:|
| V3 lead-pocket | 5 | 116 | 112 | 95 |
| V2 reach-stable | 5 | 67 | 96 | — |

JSON flags permanecem `false` (sem alteração neste passo).

---

## B. Carrier wing events (Parte 1 — timeline)

Para cada overlap `p9_u10_macro_half_space_support_overlap` (p9 carrier/kickable na wing):

| Métrica | V3 | V2 |
|---------|----|----|
| u10 dist→p9 avg | 19.8m | 19.4m |
| body forward/aligned | 42/116 | — |
| body ≤15m | 4/116 | — |
| body ≤15m fwd/aligned | 4/116 | 10/67 |
| reached_slot before carrier | **0/116** | 7/67 |
| macro T-10 (offline) | **12/116 (10.3%)** | **22/67 (32.8%)** |

Campos por evento (script + logs):

- cycle, p9_pos, ball_pos, u10_pos, target (audit ≤15c), slot_family, target_forward_aligned
- u10 dist→p9, dist→target, x relativo, lane, mark_dist
- macro active T-15…T-1 (recomputado offline de `player_10` audits)
- assignment_age, reached_before, pass gen/safe/sel + direction

### Respostas Parte 1

| Pergunta | Resposta |
|----------|----------|
| Target existia cedo o suficiente? | **Parcial.** 95 audits com `pocket_forward_proxy`, mas macro overlap carrier caiu V2→V3 (32.8% → 10.3%). |
| u10 já movia para o target? | **Sim, lentamente.** Gap inicial ~15m, `cycles_to_reach_est` ~15c; hold avg ~12c. |
| p9 avançou mais rápido que u10? | **Sim.** Target ~12m do p9; corpo u10 ~20m — p9 “corre” enquanto u10 persegue pocket. |
| Target à frente demais? | **Parcial.** Lead dx +2/+3/+4 (19 audits agressivos) aumenta gap u10→target vs V2 aligned. |
| Target chasing? | **Baixo.** target_move avg 3.0m; 3 assignments com move >4m. |
| Carrier antes do hold/reach? | **Sim.** reached_slot 8 total, 0 antes do carrier; V3 lead pocket piorou reach vs V2. |

---

## C. Assignment lifecycle (Parte 2)

10 assignments (por `assignment_id` × match), duração avg/med **12.3 / 11.0c**.

| Outcome | N |
|---------|--:|
| no_carrier_after | 6 |
| trigger_too_late | 2 |
| release_before_carrier | 1 |
| target_chasing | 1 |

Classificação de falhas nos **112 carriers com body bad**:

| Classe | N | Interpretação |
|--------|--:|---------------|
| `carrier_without_assignment` | **99** | Macro inativo T-10 — principal gap |
| `trigger_too_late` | 8 | Macro overlap mas assignment jovem (<8c) |
| `target_chasing` | 3 | Target move >4m durante assignment |
| `p9_runs_away` | 1 | p9 dx >> u10 dx entre start e carrier |

---

## D. Target vs body (Parte 3)

Matriz no carrier (target quality = audit `pocket_forward_proxy` ou critérios passáveis ≤15c; body = posição wm u10):

| | body good | body bad |
|---|----------:|---------:|
| **target good** | 0 | **12** ← focus |
| **target bad** | 5 | 99 |

### Sub-causas `target good + body bad` (12 eventos)

| Causa | N |
|-------|--:|
| u10_far_from_p9 (>15m) | 12 |
| body_backward | 12 |
| never_reached_slot | 12 |
| far_from_target (>10m) | 11 |
| young_assignment (<8c) | 9 |

**Interpretação:** nos 12 casos onde macro e target coexistem com carrier, u10 **nunca** atinge slot e permanece longe — problema de **reach físico + timing**, não de geometria do target.

---

## E. Timing

| Lookback | macro active at carrier |
|----------|------------------------:|
| T-15 … T-1 | **12/116 (10.3%)** cada |

Delay first macro → carrier (subset T-10): avg **33.8c**, med **5.0c** (bimodal: poucos overlap longos, maioria sem overlap).

| Evento | Quando |
|--------|--------|
| u10 começa a mover | cycle 0 do assignment (early_build ball.x≥20) |
| p9 vira carrier wing | overlap log — frequentemente **sem** macro ativo |
| Atraso médio efetivo | macro ausente em 85% dos carriers |

---

## F. Falhas classificadas

Ver tabela C. Dominante: **`carrier_without_assignment` (99/112)** — V3 lead pocket **regrediu** overlap temporal vs V2 (10.3% vs 32.8%), apesar de target geometry melhor.

Hipóteses confirmadas:

1. Trigger/persistência não cobre janela carrier wing
2. Lead pocket aumenta gap inicial → `reached_slot` cai
3. p9 advance outpaces u10 convergence (~1m/c)

---

## G. Policies offline (Parte 4 — simulação)

Velocidade assumida: **1 m/cycle** toward frozen target; reach = gap ≤3m.

### Policy A — trigger earlier (−5/−8/−10/−12c)

| Delta | reach_ok (target-good carriers) |
|-------|--------------------------------:|
| −5c | 1/12 |
| −8c | 1/12 |
| −10c | 1/12 |
| −12c | 1/12 |

**Só nos 12 overlap existentes:** early trigger isolado **não basta** — gap inicial ~15m precisa >12c + overlap carrier.

### Policy B — longer hold (12/15/22c)

| hold_min | reached_sim |
|----------|------------:|
| 12 | **8/8** |
| 15 | **8/8** |
| 22 | **8/8** |

**Quando assignment existe**, hold ≥12c **simula reach** — confirma reach stability audit.

### Policy C — freeze longer (12/15c)

| freeze | chasing | reached within freeze |
|--------|--------:|----------------------:|
| 12c | 3 | 5/10 |
| 15c | 3 | 7/10 |

Freeze longer reduz chasing marginal; não resolve ausência de overlap.

### Policy D — mild lead (dx aligned / ≤+2)

| | N audits |
|---|--------:|
| aggressive dx ≥+3 | 19 |
| mild dx ≤+2 | 90 |

Lead agressivo é minoritário; mild lead pode reduzir gap inicial nos 19 casos.

### Policy E — ball_ref early → p9_ref switch

| source | N |
|--------|--:|
| p9_ref | 109 |
| ball_ref | **0** |

V3 usa sempre p9_ref; early build não ancora em ball half-space — candidato V4.

### Policy F — abort

`body ≤15m fwd/aligned` = **4/116** após A–E → **limite físico/forma** se V4 não restaurar overlap ≥30%.

---

## Parte 5 — Chain (observação only)

| Métrica | Valor |
|---------|------:|
| body good events | 5 |
| gen / safe / sel (all carriers) | 31 / 15 / 2 |
| generated direction | backward 26, aligned 3, forward 2 |

**Não recomendar** score/preference: body pocket ≤15m fwd = 4/116 — Chain observation only.

---

## Parte 6 — Side effects (proxy offline)

| Proxy | Valor |
|-------|------:|
| assignment duration avg | 12.3c |
| max duration | 22c |
| avg home shift | 9.3m |

Riscos estimados com hold 12–15c: u10 afastado da home ~10m por ~12c; presença central reduzida durante build; contra-ataque moderado se release tardio.

---

## H. Diagnóstico final

| Dimensão | Veredicto |
|----------|-----------|
| Target pocket quality (V3 geometry) | **PASS** |
| Body pocket quality (carrier moment) | **FAIL** |
| Chain wiring | **Prematuro** (body pocket raro) |

### V4 deve mexer em quê?

| Knob | Recomendação |
|------|--------------|
| **Trigger** | **SIM** — restaurar overlap carrier ≥ V2 (32%+) |
| **Hold** | **SIM** — hold_min 12–15 (sim 8/8 reach) |
| **Freeze** | Secundário — 12–15c se chasing persistir |
| **dx lead** | Secundário — mild/aligned nos 19 casos agressivos |
| **ball_ref early** | **SIM** — two-stage antes de p9 wide/carrier |
| **Chain/score** | **NÃO** neste passo |

**Veredicto V4:** `EARLY_TRIGGER + HOLD` (+ two-stage ball_ref candidate)

---

## I. Próximo passo recomendado

1. **Implementar V4 EarlyBuildLeadPocket:** trigger 8–12c antes + hold_min 12–15 + overlap carrier target ≥30%
2. **Paralelo:** two-stage `ball_ref` (half-space próximo) → switch suave `p9_ref` quando p9 wide/carrier
3. **Se target_chasing >10%:** freeze 12–15c
4. **Se lead dx ≥+3 dominar falhas:** mild lead aligned-only
5. **Se body pocket ≥10 ≤15m fwd:** então abrir pass-generation diagnostic
6. **Se V4 sanity falhar:** pausar macro p9 wing

---

## Comparativo V2 → V3

| Métrica | V2 | V3 | Δ |
|---------|----|----|---|
| macro T-10 at carrier | 32.8% | 10.3% | **−22pp** |
| reached_slot | 43 | 8 | −35 |
| reached before carrier | 7/67 | 0/116 | − |
| u10 dist→p9 avg | 19.4m | 19.8m | +0.4m |
| body ≤15m fwd | 10/67 | 4/116 | pior taxa |
| p9→u10 gen/safe/sel | 14/3/1 | 31/15/2 | Chain ↑ (body ↓) |

**Insight central:** V3 melhorou **target** e **Chain visibility**, mas **piorou timing overlap** — passes backward persistem porque pass generator usa **posição wm**, não target pocket.

---

## Execução

```bash
python3 script/analyze_p9_u10_lead_pocket_timing_sync_audit.py
# output: /tmp/pv_debug/p9_u10_lead_pocket_timing_sync_audit.txt
```
