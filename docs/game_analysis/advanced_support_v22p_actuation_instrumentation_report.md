# Advanced Support V2.2+pocket — Actuation Instrumentation Sanity

**Date:** 2026-09-26  
**Goal:** Gameplay-neutral body-actuation tracing during Advanced Offensive Support assignments; reproducible HELIOS sanity of existing **V2.2+pocket** (no V2.3, no tactical changes).  
**Causal category (this batch):** **F — instrumentação inconclusiva** (smoke sem assignments; batch completo de 3 partidas não executado por regra da tarefa).

---

## 1. Arquivos alterados (esta tarefa)

| Arquivo | Papel |
|---|---|
| `src/setting.h` / `src/setting.cpp` | Flag `LogAdvancedSupportActuation` (default `false`, leitura defensiva se chave existir) |
| `src/data/settings/pimentao_verde.json` | `LogAdvancedSupportActuation: false` |
| `src/data/settings/helios2025.json` | `LogAdvancedSupportActuation: false` |
| `src/move_off/bhv_offensive_move.cpp` | Evento JSONL `advanced_support_actuation` + classificação dash/turn/already_at_target/fallback via `ActionEffector` |
| `script/analyze_offensive_support.py` | Modo `--actuation` (compatível com traces antigos → `not_observable`) |
| `script/run_real_match_isolated.sh` | Env `PV_LOG_ADVANCED_SUPPORT_ACTUATION`; **remap runtime-only** de `teams.conf` para o JSON patchado |
| `script/run_advanced_support_v22p_actuation_sanity.sh` | Smoke/full + archive via `PV_DEBUG_ARCHIVE_ROOT` |
| `docs/game_analysis/advanced_support_v22p_actuation_instrumentation_report.md` | Este relatório |

Não criado: V2.3. Não alterados: slots, scores, HoldCycles, MaxAssignmentDistance, MaxRunnerCarrierDistance, pocket geometry, formação, unmark, scape, ChainAction, passes, dribles, Shoot/SmartShoot.

---

## 2. Confirmação gameplay-neutrality

- Decisões de movimento Advanced Support inalteradas: apenas instrumentação em torno de `off_gotopoint` / `Body_GoToPoint` / fallback `doTurn(0)` e log de release **antes** do próximo módulo.
- Flags experimentais/diagnóstico permanecem `false` nos JSON versionados.
- Remap de `teams.conf` é **somente no runtime** (`/tmp/pv_parallel_runtime/...`); o `src/data/settings/teams.conf` local do working tree **não** foi revertido (continua com a alteração preexistente para `titas_v2.json`).

---

## 3. Configuração exacta V2.2+pocket (variante 4/8 occupancy)

Habilitação runtime (sanity):

```bash
PV_ADVANCED_OFFENSIVE_SUPPORT_ENABLE=false
PV_ADVANCED_OFFENSIVE_SUPPORT_V2_ENABLE=false
PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=true
PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=true
PV_LOG_ADVANCED_SUPPORT_ACTUATION=true
```

Parâmetros V2.2 (defaults JSON; **não** sobrescritos no smoke):

| Chave | Valor |
|---|---|
| `UseAdvancedOffensiveSupportV22` | `true` (só runtime) |
| `AdvancedSupportV22EnableReachablePocket` | `true` |
| `AdvancedSupportV22CarrierMinX` | `18.0` |
| `AdvancedSupportV22HoldCycles` | `8` |
| `AdvancedSupportV22MaxAssignmentDistance` | `8.0` |
| `AdvancedSupportV22MaxRunnerCarrierDistance` | `18.0` |
| `AdvancedSupportV22PocketMaxAssignmentDistance` | `8.0` |
| `AdvancedSupportV22PocketForwardStep` | `2.0` |
| `AdvancedSupportV22PocketCenterBlend` | `0.5` |
| `AdvancedSupportV22UseThirdRunner` | `false` |

Defaults versionados (feature **desligada**):

- `UseAdvancedOffensiveSupportV22`: **false**
- `LogAdvancedSupportActuation`: **false**
- `AdvancedSupportV22EnableReachablePocket`: **true** (parâmetro do pocket quando V22 liga; não activa V22 sozinho)

`match_meta` do smoke confirmou `use_advanced_offensive_support_v22=True` e `advanced_support_v22_enable_reachable_pocket=True`.

---

## 4. Comando usado

```bash
export PV_DEBUG_ARCHIVE_ROOT=/home/andrelcol/Desktop/pv_debug_archives
PV_SMOKE_DURATION=120 PV_PORT_BASE=27200 \
  /home/andrelcol/Desktop/pimentaoVerde/script/run_advanced_support_v22p_actuation_sanity.sh smoke
```

Batch completo (`full`, 3×300s) **não** foi executado: smoke sem `assignment_created`.

---

## 5. Compilação

```text
cmake --build . -j$(nproc) --target sample_player
→ [100%] Built target sample_player  (exit 0)
```

(Sem `clean`. Fix prévio: `static_cast<int>` na idade do assignment para `std::max`.)

---

## 6. Testes do analyzer

- Sem suite unitária dedicada no repo.
- Smoke sintético in-memory: 2 eventos `advanced_support_actuation` → relatório com `outcomes: {dash=1, turn=1}`, deltas correlacionados, campos em falta → `not_observable`.
- Analyzer sobre o smoke real: `total actuation events: 0` (esperado sem assignments).

---

## 7. Resultado das partidas

| Run | Resultado |
|---|---|
| Smoke 120s vs HELIOS | Válido (archive + logs); placar **0–0**; **0 assignments** |
| Full 3× HELIOS | **Skipped** (regra: sem assignments no smoke) |

Archive persistente:

`/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v22p_actuation_20260926_222642`

Contém: `run_meta.txt`, `checksums.sha256`, `smoke/` (`.rcg`/`.rcl`, `rcssserver.log`, team logs, `support_analysis.jsonl`, `match_meta.jsonl`, runtime settings, `actuation_report.txt`).

---

## 8–11. Tabelas por assignment / ciclo / dash vs turn / progresso

**not_observable / N/A** — nenhum assignment activo no smoke.

| Métrica | Valor |
|---|---|
| Ciclos `assignment_active` | 0 |
| dash / turn / already_at_target / goto_failure / unknown | 0 / 0 / 0 / 0 / 0 |
| Progresso por ciclo | not_observable |
| Redução total / média por ciclo activo | not_observable |

---

## 12. Releases e falhas de provável posse

- Releases: **0**
- `advanced_offensive_support` com `skip_reason`: **0** (pré-trigger não loga `candidate`)
- Inferência a partir de `offensive_support_snapshot` (9 snapshots play_on):
  - `carrier_x >= 18`: **0/9** (min/med/max ≈ −0.14 / 1.97 / 15.11)
  - Gate dominante inferido: **`carrier_not_advanced`** (`AdvancedSupportV22CarrierMinX=18`)
  - `likely_possession_reason`: `teammate_kickable`×7, `nearest_teammate_controls_ball`×2

---

## 13. Efeito sobre jogador 9

Sem assignments V2.2 activos → sem evidência nova sobre isolamento do 9 neste batch. Não se recomenda mudança tática.

---

## 14. Gols, cartões e placares

- Placar smoke: **HELIOS2025 0 – 0 Rinobot-Team**
- Gols: 0; cartões/sendoffs explícitos no audit: 0

---

## 15. Limitações

1. **`Body_GoToPoint::execute` retorna true** apenas quando um comando corporal útil foi enfileirado (omni-dash / turn / dash). Retorna **false** se já dentro de `dist_thr` (ainda enfileira `doTurn(0)` dummy) ou se power/speed inválidos. Portanto true ≠ “já no alvo”; false ≠ necessariamente “falha sem comando”.
2. Distinção dash vs turn vs already_at_target usa API existente `PlayerAgent::effector().lastBodyCommandType()` + `getDashInfo` / `getTurnInfo` — não inventada.
3. Eventos `advanced_offensive_support` só são emitidos com `result.candidate==true`; skips pré-trigger ficam silenciosos (comportamento pré-existente; não alargado nesta tarefa).
4. Smoke 120s não gerou carrier avançado (≥18); janela curta vs histórico V2.2+pocket (4/8 em 8–15 ciclos) — não prova ausência de actuação, só ausência de assignments neste smoke.
5. Working-tree `teams.conf` aponta para `titas_v2.json`; o runner agora força remap **runtime** para `pimentao_verde.json` / `helios2025.json`. Sem esse fix, o primeiro smoke falhou com “no match dir”.

---

## 16. Conclusão causal

**F. Instrumentação inconclusiva.**

A instrumentação e o analyzer estão prontos e o smoke HELIOS com V2.2+pocket + `LogAdvancedSupportActuation` foi preservado de forma auditável. Não há cycles de assignment activos para classificar A–E (turn vs dash vs posse curta vs pocket vs prioridade). Não recomendar mudança tática sem um batch com assignments (re-correr `.../run_advanced_support_v22p_actuation_sanity.sh full` com `PV_DEBUG_ARCHIVE_ROOT` definido quando o jogo gerar carriers com `x≥18`).

---

## Etapa 1 (auditoria pré-edit) — resumo

- Flags: `UseAdvancedOffensiveSupportV22`, `AdvancedSupportV22EnableReachablePocket`, diagnostics em `GameAnalysis` / `OffensiveMove`.
- Variante histórica **V2.2+pocket** = V22 + pocket reachable (defaults acima); batches `/tmp` V2.1/V2.2 antigos continuam ausentes.
- Flags versionadas: V22/`LogAdvancedSupportActuation` = **false**.

## API corporal (Etapa 3)

| Conceito | Observável? |
|---|---|
| Método chamado / retorno (`off_gotopoint`, `Body_GoToPoint`) | Sim (campos `*_called` / `*_result`) |
| Comando enfileirado | Sim via `ActionEffector::lastBodyCommandType` + dash/turn info |
| Movimento físico ciclo seguinte | Sim via analyzer (`distance_delta`, `displacement_toward_target`, …) |
| Inferência sem API | Não feita |

## Defaults confirmados pós-tarefa

```
pimentao_verde.json / helios2025.json:
  LogAdvancedSupportActuation = false
  UseAdvancedOffensiveSupportV22 = false
```
