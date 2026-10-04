# Safe kickoff helper — referee validation

**Verdict:** `SAFE_KICKOFF_HELPER_VALIDATED`

**Smoke archive:** `/tmp/pv_debug/safe_kickoff_referee_20260927_165630/`  
**Historical audit JSON:** `/tmp/pv_debug/safe_kickoff_referee_20260927_165630/v222_force_play_on_historical_audit.json`

Monitor command used by the smoke (port 42000):

```bash
rcssmonitor -c --server-host=localhost --server-port=42000
```

---

## ETAPA 1 — Auditoria

### Runners / helpers que iniciam partida

| Local | Papel |
|-------|--------|
| `script/run_real_match_isolated.sh` | Inicia `rcssserver`, times, `sample_trainer` (default histórico `force_play_on`) |
| `script/run_real_match.sh` | Runner local; trainer `force_play_on` hardcoded |
| `script/run_safe_kickoff_match.sh` | **Novo** runner isolado com `coach_w_referee` + `safe_kickoff` |
| `src/sample_trainer.cpp` | Offline coach; cenários via `PV_TRAINER_SCENARIO` |
| `lib/rcsc/trainer/trainer_agent.cpp` | `doKickOff()` → `(start)`; `doChangeMode()` → `(change_mode …)` |

### O que o `force_play_on` fazia

- Processo: `sample_trainer` com `PV_TRAINER_SCENARIO=force_play_on`
- Ciclo: `>= 50`
- Comando: `(change_mode play_on)` via `doChangeMode(PM_PlayOn)`
- Efeito: pula o kick-off legal e injeta `play_on`

### Por que sem trainer o jogo ficava em `kick_off_l`

Causa raiz no `rcssserver` (`Stadium::init`):

```cpp
if ( ServerParam::instance().coachMode()
     && ! ServerParam::instance().coachWithRefereeMode() )
{
    // apaga TODOS os referees
    M_referees.clear();
}
```

Com `server::coach=1` e **sem** `coach_w_referee`:

1. O árbitro é desligado.
2. `auto_mode` ainda chama `Stadium::kickOff()` → `kick_off_l`.
3. Um chute move a bola, mas `FreeKickRef::kickTaken` não roda → nunca vira `play_on`.
4. Com `force_play_on`, o trainer força `play_on`, mas bola OOB também não gera `kick_in`/`corner`/`goal_kick` → congelamento OOB (~69.7% no A/B prévio).

Evidência A/B: `/tmp/pv_debug/referee_trainer_ab_20260927_164119/VERDICT.md`.

### Mecanismo oficial Kick Off / Start (não adivinhado)

| Fonte | Comando | Efeito |
|-------|---------|--------|
| `rcssmonitor` `MonitorClient::sendKickOff()` (`Downloads/rcssmonitor-18.0.0/src/monitor_client.cpp`) | `(dispstart)` | `Stadium::kickOff()` |
| Manual / coach protocol | `(start)` | Mesmo `Stadium::kickOff()`; “simulates pressing the kick-off button on the monitor” ([coach docs](https://rcsoccersim.readthedocs.io/en/latest/coach.html)) |
| `librcsc` `TrainerKickOffCommand` / `TrainerAgent::doKickOff()` | `(start)` | Idem |
| Server `monitor.cpp` | `(dispstart)` e `(start)` | Ambos chamam `M_stadium.kickOff()` → `kick_off_l` / `kick_off_r` (**não** `play_on`) |

`play_on` só deve surgir depois de um chute legal (referee), não via `change_mode play_on`.

---

## ETAPA 2 — Implementação

### Cenário `PV_TRAINER_SCENARIO=safe_kickoff`

Em `src/sample_trainer.cpp`:

1. Espera times conectados.
2. Se `before_kick_off`, envia **`(start)`** uma vez (`doKickOff()`).
3. **Nunca** envia `(change_mode play_on)`.
4. Loga: comando, ciclo, wall-clock, modo anterior, primeiro `play_on`, todas as mudanças de playmode.
5. Timeout `PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES` (default 800) → `FAIL timeout_waiting_play_on`.
6. Probe opcional `PV_SAFE_KICKOFF_REFEREE_PROBE=1`: `(move (ball) …)` para exercitar `kick_in` e corner/goal_kick **sem** alterar agentes.

### Runner `script/run_safe_kickoff_match.sh`

- `server::coach=true`
- `server::coach_w_referee=true`  ← mantém FSM do árbitro
- `server::auto_mode=false`       ← kickoff via `(start)` oficial
- Cleanup **somente** por PIDs capturados (`captured_pids.txt` + harvest por binário+porta)
- Sem `pkill`/`pgrep` com padrões que batem no wrapper

### Wiring opcional em `run_real_match_isolated.sh`

Se `PV_TRAINER_SCENARIO=safe_kickoff` ou `PV_SAFE_KICKOFF=1` → liga `coach_w_referee` e `auto_mode=false`. Default histórico `force_play_on` permanece para não quebrar scripts antigos (mas fica marcado como inválido para evidência comportamental).

---

## ETAPA 3 — Smoke

| Caso | Resultado no smoke |
|------|--------------------|
| A início normal | `before_kick_off` → `(start)` → `kick_off_l` → `play_on` @ciclo 4 |
| B lateral | probe → `kick_in_r` @25 → `play_on` @121 (+ kick_ins naturais depois) |
| C linha de fundo | probe → `corner_kick_l` @122 → `play_on` @220 |
| D término | todos PIDs capturados `alive=0` após cleanup |

Critérios:

- zero `force_play_on` / `change_mode play_on`: **pass**
- entrada legal em `play_on`: **pass**
- restart de árbitro: **pass** (`kick_in`, `corner_kick`, free kicks, goal)
- OOB streak **durante `play_on`**: **0** (limite declarado 25). Streak bruto 51 ocorreu sob `goal_l`/`after_goal` (bola na rede) — legal.
- fixtures: `script/test_safe_kickoff_referee.py` — 5/5 OK

---

## ETAPA 4 — Auditoria histórica V2.2.x

Archives sob `~/Desktop/pv_debug_archives/` (somente leitura):

| Experimento | force_play_on usado | OOB preso | restarts observados | validade comportamental |
|-------------|---------------------|-----------|---------------------|-------------------------|
| advanced_support_v22p_actuation_20260926_222642 | sim | sim | não | INVALID_behavior_OOB_stuck_likely |
| advanced_support_v22p_acquire_20260926_223748 | sim | sim | não | INVALID_behavior_OOB_stuck_likely |
| advanced_support_v221_pocket_search_ab_20260926_235229 | sim | sim | não | INVALID_behavior_OOB_stuck_likely |
| advanced_support_v222_region_pocket_ab_20260927_013852 | sim | sim | não | INVALID_behavior_OOB_stuck_likely |
| advanced_support_v222_confirmatory_ab_20260927_070917 | sim | sim | não | INVALID_behavior_OOB_stuck_likely |
| advanced_support_v222_extension_20260927_103311 | sim | sim | não | INVALID_behavior_OOB_stuck_likely |
| advanced_support_v222_worldmodel_shadow_20260927_133727 | sim | sim | não | INVALID_behavior_OOB_stuck_likely |

**Conclusão:** batches V2.2 / V2.2.1 / V2.2.2 / WorldModel Shadow rodados com o runner `force_play_on` + `coach` sem `coach_w_referee` **não** são evidência comportamental válida.

---

## Como rodar / acompanhar

```bash
# smoke completo
PV_SMOKE_DURATION=240 PV_PORT_BASE=42000 bash script/smoke_safe_kickoff_referee.sh

# monitor na porta do smoke
rcssmonitor -c --server-host=localhost --server-port=42000

# acquire futuro (quando autorizado) — NÃO iniciado nesta tarefa
PV_SAFE_KICKOFF=1 PV_TRAINER_SCENARIO=safe_kickoff \
  PV_SAFE_KICKOFF_REFEREE_PROBE=0 \
  bash script/run_real_match_isolated.sh <dur> <port> <archive> <idx>
```

---

## Git — esta tarefa vs preexistente

**Esta tarefa (novos / tocados para safe kickoff):**

- `src/sample_trainer.cpp` — cenário `safe_kickoff` (+ helpers de log/probe)
- `script/run_safe_kickoff_match.sh` (novo)
- `script/smoke_safe_kickoff_referee.sh` (novo)
- `script/analyze_safe_kickoff_referee.py` (novo)
- `script/test_safe_kickoff_referee.py` (novo)
- `script/run_real_match_isolated.sh` — wiring `coach_w_referee` / `safe_kickoff` (arquivo local; não versionado no HEAD)
- `script/smoke_referee_trainer_ab.sh` — A/B diagnóstico prévio (não versionado)
- `docs/game_analysis/safe_kickoff_referee_validation.md` (este relatório)

**Preexistente (não é escopo desta tarefa; preservar):** alterações locais em chain/action, settings JSON, V222 shadow, etc. Flags ofensivas versionadas permanecem `false` (`UseAdvancedOffensiveSupportV222RegionPocket`, `LogAdvancedSupportV222WorldModelShadow`, …).

**Não feito:** commit; batch WorldModel Shadow; retune F15/V222.
