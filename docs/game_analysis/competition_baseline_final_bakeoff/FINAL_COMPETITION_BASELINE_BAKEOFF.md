# FINAL COMPETITION BASELINE BAKEOFF

**Veredito: `NO_CLEAR_WINNER_FINAL_BAKEOFF`**

Screening estendido, não prova estatística. Nenhuma feature nova. `PARETO_APPLIED=0`.

Archive (novo, archive anterior intocado):

`~/Desktop/pv_debug_archives/competition_baseline_final_bakeoff_20261004_122200/`

## Congelamento

| Arm | Commit / fonte | ELF SHA256 | Build ID | Settings SHA256 |
| --- | --- | --- | --- | --- |
| MAY20 | `2a7d845` + StC7 overlay | `eb29ecd6…` | `714d56e1…` | `cad306be…` (StC7) |
| CURRENT | dirty worktree snapshot | `86eaf80c…` | `1ea58d5c…` | `aa6b70a1…` |

StC7 diffs vs commit: UseSmartShoot false→true, UseShootSafe true→false, UseSideAwareShootGoal null→true, EnableGameAnalysisLog false→true, `_comment` texto. Ver `frozen_may20/manifests/STC7_DIFF.json`.

CURRENT: `git status --porcelain`, `git diff --binary`, tar fonte `frozen_current/source_snapshot/current_worktree_source.tar.gz` (1109 ficheiros). Sem commit/branch/stash/reset.

Identidade ELF/settings verificada byte-a-byte antes de cada partida.

## Preflight

- Servidor: `tools/rcssserver-19-audited/bin/rcssserver` SHA `e80ceab4ad996508405d9146e7348a1d19f5e96b31ef2711257a0d3af60ee9a9`
- HELIOS `helios_player` `d7873de0…`, Titas `sample_player` `64cbce4c…` (iguais ao screening)
- `OPPONENT_VERSION_NOT_EXACTLY_PROVEN=true`
- coach_w_referee, safe_kickoff, 2×`(start)`, extras=0, penalties=false, golden_goal=false, force_play_on=0
- Flags experimentais false (Pareto/DNN/K0/C3/advanced support/loggers ofensivos)

## Disco

| Momento | free_gib |
| --- | ---: |
| Antes cleanup | 12.82 |
| Após cleanup /tmp redundante | 14.45 |
| Início batch | 14.43 |
| Mínimo | 12.90 |
| Final | 12.90 |

Removidos só runtimes/logs redundantes em `/tmp` (já arquivados no screening). Ver `DISK_CLEANUP_AUDIT.json`. Reserve 8 GiB respeitada. Nunca tocado archive canónico anterior.

## Oito partidas novas

Placar Rinobot–adversário. Match 3: as-run `INVALID` por bug do parser (`re.M` ausente); referee+filename confirmam **0–1**; `lifecycle_corrected=VALID`. Não repetida.

| # | Arm | Opp | Porta | Lado | Score | Pts | Lifecycle as-run |
|---|---|---|---:|---|---|---:|---|
| 1 | CURRENT | HELIOS | 49900 | LEFT | 0–0 | 1 | VALID |
| 2 | MAY20 | HELIOS | 49920 | RIGHT | 0–0 | 1 | VALID |
| 3 | MAY20 | HELIOS | 49940 | LEFT | 0–1 | 0 | INVALID→corrected VALID |
| 4 | CURRENT | HELIOS | 49960 | RIGHT | 0–0 | 1 | VALID |
| 5 | CURRENT | Titas | 50000 | RIGHT | 0–0 | 1 | VALID |
| 6 | MAY20 | Titas | 50020 | LEFT | 0–0 | 1 | VALID |
| 7 | MAY20 | Titas | 50040 | RIGHT | 0–0 | 1 | VALID |
| 8 | CURRENT | Titas | 50060 | LEFT | 0–0 | 1 | VALID |

### Tabela nova (8)

| | W-D-L | Pts | GF | GA | GD | CS | Blank |
|---|---|---:|---:|---:|---:|---:|---:|
| MAY20 | 0-3-1 | 3 | 0 | 1 | −1 | 3 | 4 |
| CURRENT | 0-4-0 | 4 | 0 | 0 | 0 | 4 | 4 |

HELIOS novo: MAY20 1 pt / CURRENT 2 pts. Titas novo: 2–2.

## Combinado (16 = screening + bakeoff)

| | W-D-L | Pts | GF | GA | GD |
|---|---|---:|---:|---:|---:|
| MAY20 | 1-4-3 | 7 | 1 | 3 | −2 |
| CURRENT | 0-5-3 | 5 | 0 | 3 | −3 |

Por adversário (combinado):

| | MAY20 pts (GF-GA) | CURRENT pts (GF-GA) |
|---|---|---|
| HELIOS | 1 (0-3) | 3 (0-1) |
| Titas | 6 (1-0) | 2 (0-2) |

### Regra de decisão

MAY20 lidera por **2** pontos (precisa ≥4), saldo só **+1** vs CURRENT (precisa ≥2), GA empatado (ok). HELIOS: MAY20 **2** atrás (não ≥4). → **não** favorece nenhum braço.

## Métricas externas (descritivas, proxies RCL/RCG)

Ver `COMBINED_RESULTS.json` / campos `metrics` por partida (kicks, passes estimados, dribble seq, final-third, mean ball-x). Sem instrumentação nova nos braços. Sem causalidade.

Históricos 20/05: evidência informativa separada; **fora** das contagens do bakeoff.

## OPERATIONAL_TIEBREAK

Isto é **decisão operacional**, não comprovação estatística.

| Critério | MAY20 | CURRENT |
|---|---|---|
| Reprodutibilidade | Commit + overlay StC7 + worktree destacado | Dirty tree + tar/diff; mais frágil |
| Clareza do delta | Pequeno e documentado (5 keys settings) | Grande delta uncommitted vs HEAD |
| Estabilidade build | ELF menor, build isolada estável | Build maior, depende da dirty tree |
| Lifecycle | 7/8 VALID as-run; 1 INVALID por parser | 8/8 VALID as-run |
| Risco dirty tree | Baixo | Alto (536+ ficheiros sujos) |
| Evidência histórica 20/05 | Mesma assinatura startup; vitórias históricas com esta linha | Mais longe da árvore de maio |
| Robustez entre adversários | Forte vs Titas; fraco vs HELIOS | Melhor vs HELIOS; fraco vs Titas |

**Recomendação operacional para a competição:** congelar e empacotar **MAY20** (`2a7d845`+StC7) como baseline de envio, porque o risco da dirty tree e a proveniência são piores no CURRENT, e o combinado não prova superioridade do CURRENT. Manter CURRENT como referência local de desenvolvimento, sem misturar features.

Não autoriza misturar código entre braços.

## Encerramento

- Processos: zero rcssserver / sample_player / rcssmonitor
- Flags experimentais: false; `PARETO_APPLIED=0`
- Worktree MAY20 preservado em `/tmp/pv_may20_candidate_20261004_102943`
- `teams.conf` versionado intocado
- Sem commit; sem RCT
- Mudanças desta tarefa: `docs/game_analysis/competition_baseline_final_bakeoff/*`, `script/run_competition_baseline_bakeoff_match.py` (separadas da dirty tree preexistente)
- Archive anterior do screening: não modificado
