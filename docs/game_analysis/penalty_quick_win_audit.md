# PenaltyQuickWinAudit

Auditoria estática do comportamento de **penalty shootout** — sem alterar open play, Chain, pass generator ou movement geral.

**Output gerado:** `/tmp/pv_debug/penalty_quick_win_audit.txt`  
**Script:** `script/analyze_penalty_quick_win_audit.py`

## Objetivo

Encontrar melhorias rápidas e isoladas no comportamento de penaltes (disputa de pênaltis / shootout), sem mexer no jogo aberto.

## A. Código encontrado

| Componente | Local | Papel |
|---|---|---|
| Dispatch penalty mode | `src/sample_player.cpp:535-540` | `isPenaltyKickMode()` → `Bhv_PenaltyKick().execute()` |
| Behavior principal | `src/setplay/bhv_penalty_kick.cpp` (~2300 linhas) | Cobrador + goleiro shootout |
| State machine | `lib/rcsc/player/penalty_kick_state.cpp` | Taker order, contadores |
| Strategy | `src/strategy.cpp:998` | `PenaltyKick_Situation` |
| Set play (campo) | `src/setplay/bhv_set_play.cpp` | Penalti de jogo (`PenaltyOnfield_`, fouls) — **separado** |
| Chain em penalty | `doDribbleWhitball` | `Bhv_ChainAction` só se `penAllowMultKicks=true` |
| Shoot generators | `shoot_generator.cpp`, `actgen_shoot.cpp` | Guards `isPenaltyKickMode()` |

**Play modes cobertos por `Bhv_PenaltyKick`:**

- `PenaltySetup_`, `PenaltyReady_`, `PenaltyTaken_`, `PenaltyScore_`, `PenaltyMiss_`
- `PenaltyOnfield_`, `PenaltyFoul_` → `break` vazio (não tratados aqui)

## B. Comportamento atual do cobrador

```
PenaltyTaken_ + isKickTaker
  → StrictCheckShoot(0.5) / (0.3)
  → se !penAllowMultKicks: doOneKickShoot
  → senão: intercept + doDribbleWhitball (chain, hold, doforceshoot, doShoot)
```

**`doOneKickShoot` (path one-kick):**

- Alvo: canto com margem `goalHalfWidth - 1.8`
- Escolhe lado oposto ao goleiro (pos Y ou body hint)
- Potência: `ballSpeedMax * 0.96` via `Body_SmartKick`
- Sem randomização determinística por match/cycle

**Path multi-kick (legacy):** dribble lateral, hold ball, chain action — imprevisível e acoplado a open-play chain.

## C. Comportamento atual do goleiro

- **Setup:** centro da linha, respeitando `penMaxGoalieDistX`
- **Taken:** catch → tackle → intercept (vel>1.8) → `getPoint` + `Body_GoToPoint`
- **`getPoint`:** posição na bissetriz bola→centro do gol; clamp `x ≥ 30`; correções laterais
- **`doGoalieBasicMove`:** existe mas não é o path principal em `PenaltyTaken_`
- **Log:** `..//..//log//Penalti.txt` sob `#if log` (desligado)

## D. Gaps / bugs

1. Sem flags `UsePenaltyKickQuickWin` / `UsePenaltyGoalieQuickWin` no JSON
2. Sem telemetria `game_analysis` para penalty
3. `getShootTarget` sem goleiro → alvo **central** (risco em multi-kick)
4. `strategy.cpp`: branch duplicado `isPenaltyKickMode()` (dead code)
5. Sem runner de shootout dedicado no repo

## E. Policies P1–P5

| Policy | Resumo | Veredito |
|---|---|---|
| **P1** Canto alternado | Estender `doOneKickShoot` com seed por match | Quick win candidato |
| **P2** Evitar centro | Guard no fallback sem GR | Complementar a P1 |
| **P3** GR escolhe lado | Refatorar `doGoalie` | Precisa teste; não hoje |
| **P4** GR cobre centro | Fallback conservador | Secundário (P3) |
| **P5** Log-only | Probe JSONL antes de mudar behavior | **Fazer primeiro** |

## F. Melhor quick win

**P5 + P1**, gated:

```json
"UsePenaltyKickQuickWin": false,
"EnablePenaltyDecisionProbe": false
```

- Escopo: `isPenaltyKickMode() && PenaltyTaken_ && isKickTaker`
- Arquivo: `doOneKickShoot` em `bhv_penalty_kick.cpp`
- Não tocar `doGoalie` na primeira iteração

## G. Implementar hoje?

**Não** — esta frente parou na auditoria. Próximo passo: P5 log-only → P1 gated → build → smoke shootout.

## H. Como testar

1. `./script/build_all.sh`
2. Criar runner mínimo de shootout (não existe ainda)
3. Validar JSONL: `target`, `corner_side`, `penAllowMultKicks`, `game_mode`
4. Confirmar zero efeito em open play

Regenerar relatório:

```bash
python3 script/analyze_penalty_quick_win_audit.py
```

## I. Confirmações

- Open play: **intocado**
- Flags produção: `UseCenterInsideSelectionPreference=false`, `EnableU10SecondLineRunnerProbe=false`
- Penalty flags: **não existem ainda** (default false quando criadas)
- Commit: **não automático**
