# FINAL_REPORT — May20 candidate isolated screening

**Veredito: `NO_CLEAR_WINNER_SCREENING`**

Screening de oito partidas, não confirmação estatística. Não substitui a versão de competição.

`PARETO_APPLIED=0`. `LogP9PassVsDribbleParetoShadow=false`. Sem shadow Pareto novo.

## Protocolo

- `SCREENING_PROTOCOL.json` SHA256 `a2b517a8cc7ea0c327daa8e4e15b62f350b9ebc756ac4f66a0f68fed64746f7f`
- `MATCH_SCHEDULE.json` SHA256 `57c568836138eeb56d58bfd26f73a2055632be61bbe15447bd3b6737245f6f68`
- `PRE_EXPERIMENT_MANIFEST.json` SHA256 `8042776f6fa8735ddbdb287d26586e5e962c487217f3754bd2860d06a3c285e5` (hashes de adversário/servidor gerados antes das builds)

## StC7

- Path: `~/.config/Cursor/User/History/6c8c3c70/StC7.json`
- Timestamp: 2026-05-19 18:00:07
- SHA256: `cad306bef02a105234173caca8d23eccd0ae41b53066ef6ae4da61cd4d991d44`
- Overlay só no worktree isolado `src/data/settings/pimentao_verde.json`
- Confirmado: UseSmartShoot=true, UseShootSafe=false, UseSideAwareShootGoal=true
- Outras diffs vs `2a7d845`: EnableGameAnalysisLog false→true; `_comment` equipa/equipe

## Builds

| Arm | ELF SHA256 | Build ID | size |
| --- | --- | --- | ---: |
| MAY20 | `eb29ecd61b41e3faf605a2c22ecd443974880efa87717917ebe8bb528fbc8c0a` | `714d56e18237a6f2a49e96e93716013e9a3de347` | 2818272 |
| CURRENT | `86eaf80c2c743474e936bb96f39200b7edd04a38b4424ed84165cb6e025afece` | `1ea58d5c163f20a1c0ade15e9a299a43963c447b` | 5693824 |

Arm A: detached worktree `/tmp/pv_may20_candidate_20261004_102943` em `2a7d845`, librcsc própria, sem C++ da working tree. Sem `MAY20_CANDIDATE_REQUIRES_SOURCE_REPAIR`.

Arm B: cmake isolado em `/tmp/pv_may20_current_20261004_102943` a partir da dirty tree; flags experimentais false.

Kickoff: `sample_trainer` **atual** só como infra (`probe=0`, dois `(start)`). Não faz parte do ELF do Arm A.

## Fingerprint canónico v1

Serialização nova: primeiros `(move)` por unum (JSON `unum,x,y` com `-0`→`0`, 3 casas) + tiles `team_graphic` ordenados.

| Fonte | formation | team_graphic | tiles | version |
| --- | --- | --- | --- | --- |
| Hist Titas | `ca53d1b9…` | `9544b525…` | 224 | 18 |
| Hist HELIOS | igual | igual | 224 | 18 |
| Arm A smokes | igual | igual | 224 | 18 |
| Arm B smokes | igual | igual | 224 | 18 |

`MAY20_CANDIDATE_STARTUP_FINGERPRINT_MISMATCH` = false. Hist Titas vs hist HELIOS: iguais nesta serialização.

## Adversários

`OPPONENT_VERSION_NOT_EXACTLY_PROVEN`. HELIOS em `Downloads/HELIOS2025` (`helios_player` `d7873de0…`, pasta 20250720). Titas arquivo 2026-04-22 (`sample_player` `64cbce4c…`). Servidor `rcssserver-19.0.0` SHA `640ecb36…`. Sem seed compartilhada.

## Oito partidas (todas VALID, cycle 6000, time_over)

Placar **Rinobot–adversário** (o `SCORE=` ao vivo bateu em `goal_kick`; valores abaixo vêm dos nomes dos logs e de `goal_l_`/`goal_r_`).

| # | Arm | Opp | Porta | Lado | Placar | Pts |
|---|---|---|---:|---|---|---:|
| 1 | MAY20 | HELIOS | 49700 | LEFT | 0–1 | 0 |
| 2 | CURRENT | HELIOS | 49720 | RIGHT | 0–0 | 1 |
| 3 | CURRENT | HELIOS | 49740 | LEFT | 0–1 | 0 |
| 4 | MAY20 | HELIOS | 49760 | RIGHT | 0–1 | 0 |
| 5 | MAY20 | Titas | 49800 | LEFT | 1–0 | 3 |
| 6 | CURRENT | Titas | 49820 | RIGHT | 0–1 | 0 |
| 7 | CURRENT | Titas | 49840 | LEFT | 0–1 | 0 |
| 8 | MAY20 | Titas | 49860 | RIGHT | 0–0 | 1 |

## W-D-L / pontos

| | W-D-L | Pts | GF | GC | GD |
|---|---|---:|---:|---:|---:|
| MAY20 | 1-1-2 | 4 | 1 | 2 | −1 |
| CURRENT | 0-1-3 | 1 | 0 | 3 | −3 |

Critérios numéricos do candidato passam (pts +3, saldo +2, GC não maior), mas o resultado **depende do adversário**: Titas favorece May20; HELIOS favorece Current (1 ponto e distância de fingerprint menor). Por isso **não** `MAY20_SCREEN_FAVORS_CANDIDATE`.

## Distância comportamental (proxies RCL/RCG, pesos iguais)

`BEHAVIORAL_FINGERPRINT_DISTANCE` = média de `|Δ|/max(|x|,|y|,1)` em kicks, passes estimados, dribble seq, p9 kicks, final-third.

| | HELIOS | Titas | média |
|---|---:|---:|---:|
| MAY20 | 0.3825 | 0.2037 | 0.2931 |
| CURRENT | 0.3088 | 0.1532 | 0.2310 |

Current está **mais próximo** dos logs de 20/05 nesses proxies. May20 marcou contra Titas (como o histórico 1–0); nenhum arm reproduziu o 1–0 histórico contra HELIOS.

P9: kicks do unum 9 são proxy, não WorldModel. May20 Titas LEFT: 163 p9 kicks; histórico Titas: 85.

## Disco / limpeza / archive

Livre ~15 GiB no início, ~13 GiB no fim. `required=8 GiB`. `DISK_CLEANUP_AUDIT.actions=[]`. Nada histórico apagado.

Archive: `~/Desktop/pv_debug_archives/may20_candidate_isolated_screening_20261004_103500/` (novo, não anexado a archives antigos).

Worktree isolado **preservado** em `/tmp/pv_may20_candidate_20261004_102943`.

## Árvore atual

- `git status --short`: 536 antes, 539 depois (+3 scripts `script/may20_screening_*.py` e `run_may20_screening_match.py`; `docs/` já era untracked)
- Sem commit, sem branch nova, sem StC7 na working tree, `teams.conf` versionado intocado
- Flags experimentais no JSON atual continuam false
- Processos rcssserver/player/monitor: nenhum ao terminar
- Kickoff trainer só nos PIDs da partida

Arquivos desta tarefa em `docs/game_analysis/may20_candidate_isolated_screening/` e os três scripts em `script/`.
