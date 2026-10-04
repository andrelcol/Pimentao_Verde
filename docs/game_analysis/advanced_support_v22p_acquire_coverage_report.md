# Advanced Support V2.2+pocket — Coverage Audit + Acquisition Batch

**Date:** 2026-09-26  
**Smoke archive audited:** `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_actuation_20260926_222642`  
**Acquisition archive:** `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_acquire_20260926_223748`  
**C++ changes this task:** none  
**Tactical thresholds changed:** none  
**Conclusion:** **F — Obtivemos assignments suficientes para analisar atuação**

---

## Etapa 1 — Auditoria do smoke arquivado

| Métrica | Valor |
|---|---|
| Duração configurada | 120 s wall |
| Duração real (proxy) | ~1200 ciclos máx. em `cycle_snapshot` (≈10 Hz) |
| Ciclos totais (proxy) | 0–1200 |
| Ciclos PlayOn (est. por fracção de snapshots×max) | ≈1104 |
| Ciclos com bola válida (em cycle_snapshot) | 25/25 |
| Snapshots ofensivos com provável posse (A) | 9 |
| Carriers detectados (C) | 9 |
| Carrier por unum | 7→2, 10→3, 11→4 |
| carrier_x min / mean / median / p75 / p90 / max | −0.14 / 5.39 / 1.97 / 9.30 / 9.43 / 15.11 |
| Buckets `<0` / `0–10` / `10–15` / `15–18` / `18–20` / `≥20` | 1 / 7 / 0 / 1 / 0 / 0 |
| Skip reasons exactos em `advanced_offensive_support` | **{}** (nenhum evento B) |
| Maior sequência snapshots com posse | 9 |
| Maior sequência carrier_x≥10 / ≥15 / ≥18 | 1 / 1 / 0 |

### Gate exacto (código + runtime, não só agregado)

- Runtime efectivo: `AdvancedSupportV22CarrierMinX = 18.0` (`match_meta` + JSON runtime).
- Código (`v22CarrierAdvancedOrProgressing`): falha se `carrier_pos.x <= min_x`.
- Nos 9 context snapshots, **max carrier_x = 15.11 ≤ 18** → reconstrução: **9/9 falhariam `carrier_not_advanced`**.
- Limite: contagens *por ciclo* de avaliação do gate **não estão no trace** — `v22LogSupportEvent` só corre com `result.candidate==true`. Isto é limitação de logging pré-existente; **não** se alterou C++ nesta tarefa.

---

## Etapa 2 — Configuração runtime (smoke)

| Check | Evidência |
|---|---|
| JSON base | `settings_file=data/settings/pimentao_verde.json` |
| Patch runtime | `UseAdvancedOffensiveSupportV22=true`, `LogAdvancedSupportActuation=true`, pocket=true |
| Ordem SetTeamName | Rinobot→`pimentao_verde.json` depois override HELIOS→`helios2025.json` |
| Override silencioso? | **Não** — ambos patchados com os mesmos valores V22/pocket/LogAct/CarrierMinX=18 |
| teams.conf runtime | `Rinobot-Team`→`pimentao_verde.json`, `HELIOS2025`→`helios2025.json` |
| teams.conf working-tree | **intacto** (continua `titas_v2.json`; sha `be9f7ee16d221ea2…`) |
| Defaults versionados | `V22=false`, `LogActuation=false` |
| Equipa / adversário / lado | Rinobot-Team vs HELIOS2025, right |
| Seed smoke | 1790472403 |

**Veredicto:** V2.2+pocket + instrumentação **estavam correctamente carregadas**. Batch de aquisição autorizado.

---

## Etapa 3 — Por que só 9 snapshots?

`GameAnalysisLogger::writeOffensiveSupportSnapshot` (player 1, cada ciclo) filtra:

1. `ball_pos.x <= 0` e não final-third → return  
2. sem carrier de posse → return  
3. se não kickable: só escreve quando `cycle % 10 == 0`

`cycle_snapshot` (intervalo 50): 25 linhas; `ball_x>0` em apenas 8/25. Os 9 `offensive_support_snapshot` são o subconjunto com posse nossa em campo avançado — **não** perda de parser.

| Tipo | Smoke | Significado |
|---|---:|---|
| A context snapshots | 9 | Logger ofensivo |
| B eval support events | 0 | Sem `candidate` / summary |
| C carriers | 9 | Em A |
| D assignment active | 0 | — |
| E actuation | 0 | — |

Ausência de B/D/E **≠** ausência de A/C.

---

## Etapa 4–5 — Política do runner + fixtures

Novos scripts (só Python/bash):

- `script/run_advanced_support_v22p_acquire.sh` — smoke ≠ exige assignment; `SMOKE_VALID_BUT_NO_EXPOSURE`; acquire até 8 assignments ou 5 partidas; archive imediato
- `script/analyze_advanced_support_exposure.py` — cobertura A–E
- `script/test_advanced_support_acquire_runner.py` — fixtures

Fixtures: `FIXTURES_OK` (valid_no_assignment→allow; invalid_config→abort; no_log→abort; with_assignment→allow).

**Bug operacional no 1º acquire run:** `ls match_*` apanhou `match_1.runner.log`. Corrigido para `match_*/`. Dados das 5 partidas estavam intactos; `accum.json` foi reconstruído post-hoc (`accum_buggy_runner.json` preservado).

---

## Etapa 6 — Batch de aquisição

```bash
export PV_DEBUG_ARCHIVE_ROOT=/home/andrelcol/Desktop/pv_debug_archives
export PV_SKIP_PRE_SMOKE=1   # smoke arquivado já validado
export PV_ACQUIRE_DURATION=300
export PV_ACQUIRE_MAX_MATCHES=5
export PV_ACQUIRE_TARGET_ASSIGNMENTS=8
export PV_PORT_BASE=27400
script/run_advanced_support_v22p_acquire.sh acquire
```

Condições: V22+pocket+LogActuation; lado right; HELIOS2025; 300 s; CarrierMinX=18 (JSON). Seeds e checksums em `match_runtime_summary.json` / `checksums.sha256`.

Placares: todas **0–0**.

---

## Etapa 7 — Cobertura (5 partidas)

| Métrica | Total | Por partida |
|---|---:|---|
| Ciclos PlayOn (est.) | 11948 | 2852, 2852, 2901, 442, 2901 |
| Posses/context (A) | 465 | 159, 34, 34, 1, 237 |
| Carriers (C) | 465 | 159, 34, 34, 1, 237 |
| Carrier x≥10 | 276 | 105, 9, 4, 1, 157 |
| Carrier x≥15 | 190 | 56, 5, 0, 0, 129 |
| Carrier x≥18 | 109 | 37, 2, 0, 0, 70 |
| Carrier x > CarrierMinX(18) | 109 | 37, 2, 0, 0, 70 |
| Tentativas/eval (B) | 275 | 60, 3, 0, 0, 212 |
| Rejeições exactas (`no_reachable_slot`) | 66 | 19, 0, 0, 0, 47 |
| Assignments criados | 36 | 4, 0, 0, 0, 32 |
| Unique assignment ids | 18 | — |
| Ciclos activos (D) | 86 | 2, 0, 0, 0, 84 |
| Releases | 35 | 4, 0, 0, 0, 31 |

Classes: `assignment_released`×2, `exposed_but_rejected`×1, `no_exposure`×2.

Histogramas carrier_x / unum: ver `exposure_report.txt` e `exposure_aggregate.json`.

Smoke curto (120 s) vs acquire (300 s): o smoke era **C** (curto demais para trigger raro); em 300 s há exposição clara a CarrierMinX.

---

## Etapa 8 — Decisão

### **F. Obtivemos assignments suficientes para analisar atuação.**

(18 assignment ids únicos; 86 ciclos activos; 104 eventos de actuation.)

#### Análise de actuação (quando assignment activo)

| Aspecto | Resultado |
|---|---|
| Método `off_gotopoint` chamado | 86/86 |
| `off_gotopoint_result=true` | 70/86 |
| Fallback `doTurn(0)` | 16/86 |
| `queued_body_command_type` | **sempre `unknown`** (API effector não distingue dash/turn neste ponto de log) |
| Classificação dash / turn / already_at_target | **not_observable** via comando enfileirado |
| Progresso físico médio Δdist (início→fim assignment) | **+1.11 m** redução |
| Deslocamento médio / ciclo | **0.39 m** |
| Deslocamento em direção ao alvo / ciclo | **0.30 m** |
| Tempo até 1º dash classificado | **not_observable** (nunca `actuation_outcome=dash`) |
| Release reasons | expired 9, no_likely_possession 7, target_unsafe 1, offside_risk 1 |
| Skip dominante quando há eval | **`no_reachable_slot`** (66) |

**Causa dominante da “falha de execução” observável:** não é ausência de movimento físico (há progresso ~0.3–1.1 m), mas (1) janelas curtas / releases (`expired`, `no_likely_possession`) e (2) instrumentação do **tipo** de comando corporal inconclusiva (`queued_body_command_type=unknown`). Sem alterar C++ nesta tarefa, dash vs turn permanece not_observable.

Não se recomenda mudança tática (CarrierMinX / pocket / slots) só com este batch; a exposição ao gate ≥18 existe e gera assignments.

---

## Smoke vs acquire (síntese causal)

| Pergunta | Resposta |
|---|---|
| Runtime smoke incorrecto? | Não → não é A |
| Logger/analyzer perdia tudo? | Não (A existia; B/D/E ausentes por trigger) → não é B |
| Smoke curto demais? | Sim para trigger → explica F inconclusivo anterior; agora C no smoke, F no acquire |
| Quase nunca CarrierMinX em 5 jogos? | Não (109 exposições) → não é D |
| Exposição mas outros gates? | Parcialmente (`no_reachable_slot`) → contribuinte, mas F prevalece |
| Operacional? | Glob bug no accum (corrigido; dados OK) → não invalida F |

---

## Finalização

**Alterações desta tarefa (separadas do working-tree antigo):**

```
?? script/run_advanced_support_v22p_acquire.sh
?? script/analyze_advanced_support_exposure.py
?? script/test_advanced_support_acquire_runner.py
?? script/run_advanced_support_v22p_actuation_sanity.sh   # política smoke actualizada
?? docs/game_analysis/advanced_support_v22p_acquire_coverage_report.md
```

`src/data/settings/teams.conf` continua modificado **antes** desta tarefa (titas_v2); **não** foi alterado aqui.

**Defaults:** `LogAdvancedSupportActuation=false`, `UseAdvancedOffensiveSupportV22=false`.

**Commit:** não feito.

**Archives:**

- Smoke: `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_actuation_20260926_222642`
- Acquire: `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_acquire_20260926_223748`
- Relatório: `docs/game_analysis/advanced_support_v22p_acquire_coverage_report.md`
