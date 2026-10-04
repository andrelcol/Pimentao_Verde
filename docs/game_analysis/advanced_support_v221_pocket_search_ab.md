# Advanced Support V2.2.1 Reachable Pocket Search — A/B Report

**Archive:** `/home/andrelcol/Desktop/pv_debug_archives/advanced_support_v221_pocket_search_ab_20260926_235229`  
**Tmp batch:** `/tmp/pv_debug/batch_runs/advanced_support_v221_pocket_search_ab_20260926_235229`  
**Git:** `2a7d8450f7bd8d2a2727607144e0d67c1fee030f`  
**Analyzer:** `script/analyze_advanced_support_v221_pocket_search.py`  
**Verdict:** **REJECT**

---

## 1. Hipótese

Quando o target ideal falha por `target_too_far` e o pocket primário V2.2 é rejeitado (gargalo C — `no_reachable_slot`), uma busca determinística pequena de pockets angular/radialmente próximos do pocket projetado deve recuperar assignments úteis **sem** relaxar distância de adversário, hold, CarrierMinX, nem mudar semântica de slot.

## 2. Implementação

- Flag: `UseAdvancedOffensiveSupportV221PocketSearch` (default **false**; leitura defensiva `IsBool`).
- Nome de versão ao selecionar alternativa: `v2_2_1_reachable_pocket_search`.
- Ativa **somente** se: ideal `target_too_far` → pocket V2.2 habilitado → pocket primário falha → flag true.
- Candidatos (≤15): ângulos `{0, ±15, ±30}°` × radiais `{1.0, 0.85, 0.70}` do **offset do pocket primário**, pulando o primário exato (0°/100%) → até 14.
- Unidades: metros no campo do servidor; rotação 2D do vetor runner→pocket; `x` reclamped a `[runner.x, max_safe_x]`.
- Escolha entre válidos: (1) menor dist. ao ideal, (2) menor deslocamento do runner, (3) índice de geração.
- Helpers de semântica (limites de lane inalterados: center `|y|<10`, half-space `10≤|y|<20`):
  - `same_side_half_space_ahead` / `central_ahead` / `opposite_half_space_ahead`.
- Logs de busca condicionados a `pocket_search_attempted` (flag false → schema de support event idêntico ao V2.2+pocket).
- `match_meta` registra versão, flag, max candidatos, offsets e critério de sort.

**Não alterado:** CarrierMinX, MaxAssignmentDistance, HoldCycles, releases, MaxRunnerCarrierDistance, min opponent dist, offside, target safety, formação, runners 10/11, unmark/scape, ChainAction, passes/dribbles/shoot, scoring da chain.

## 3. Isolamento da variável

| Braço | V22 | ReachablePocket | V221 search | LogActuation |
|---|---|---|---|---|
| Controle | true | true | **false** | true |
| Experimento | true | true | **true** | true |

Demais experimentos (centrality/tiebreak/P9/…) desligados via env. Partidas de controle **novas** (não reutilizou o archive `acquire_20260926_223748`).

## 4. Configuração efetiva

- Adversário: HELIOS2025; lado right; duração 300 s; 5 pares válidos (+ smoke 120 s).
- JSON versionado: `UseAdvancedOffensiveSupportV22=false`, `UseAdvancedOffensiveSupportV221PocketSearch=false`, `LogAdvancedSupportActuation=false`.
- Runtime patch apenas via `PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE` / `PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH` / `PV_LOG_ADVANCED_SUPPORT_ACTUATION`.
- Seeds: `rcssserver` 19 tem `server::random_seed` **comentado** → seeds de simulador não fixáveis; pares por índice com seeds **registrados** pós-hoc (não replay bit-a-bit).

## 5. Testes

- `script/test_advanced_support_v221_pocket_search.py` — semântica, ordem de geração, tie-break, funil analyzer, flag-false schema, legacy traces: **OK**.
- `script/test_advanced_support_assignments.py`: **OK**.
- Build `sample_player` sem clean: **OK**.
- Smoke: flags control/exp corretas no `match_meta`; infra OK (zero assignment não aborta).

## 6. Funil controle vs experimento (agregado 5 pares)

| Estágio | Controle | Experimento |
|---|---:|---:|
| `no_reachable_slot` | 71 | 10 |
| assignments únicos | 14 | 4 |
| `pocket_search_attempted` | 0 | 12 |
| `alternative_candidate_selected` | 0 | **0** |

Rejeições de alternativas (experimento): `runner_target_too_far` 112, `slot_semantics_violation` 40, `teammate_congestion` 10, `opponent_too_close` 6.  
Origem dos pockets buscados: `same_side_half_space_ahead` (12).

Cadeia NRS prévia (archive acquire, Etapa 1): **66/66** observáveis como  
`ideal target_too_far → pocket_attempted → reject → no_reachable_slot`  
(56 `opponent_too_close`, 6 `slot_occupied`, 4 `target_too_far`). Campos ausentes naquele archive: array por-candidato (só V221).

## 7. Métricas pareadas

| pair | ctrl seed | exp seed | Δ NRS (count) | rel NRS-rate drop | Δ assigns | valid |
|---:|---|---|---:|---:|---:|:---:|
| 1 | 1790477850 | 1790478179 | 0 | n/o | 0 | yes |
| 2 | 1790478509 | 1790478839 | −56 | **−0.089** (piora) | −9 | yes |
| 3 | 1790479168 | 1790479497 | 0 | n/o | 0 | yes |
| 4 | 1790480534 | 1790480863 | −5 | n/o | −1 | yes |
| 5 | 1790481850 | 1790482179 | 0 | n/o | 0 | yes |

Mediana da queda relativa da **taxa** NRS: **−8.9%** (taxa não melhorou). Assignments: deltas `[0,−9,0,−1,0]`.

Queda absoluta de NRS no par 2 acompanha menos exposições/evals no experimento (seeds distintas), **não** seleções V221 (0 selected).

## 8. Occupancy (≤3 m)

Agregado únicos: controle **8/14** @15 ciclos; experimento **pior** nos pares com volume (Δpp ocupancy @15: −58 pp / −100 pp nos pares observáveis). Critério PROMISING (≥ −5 pp) **falha**.

## 9. Utilidade

Controle: useful (reached+approached) **11**; invalidated_before_arrival **3**.  
Experimento: useful **menor** com bem menos assignments; useful_rate deltas negativos onde observável.

## 10. Player 9

Safe-forward options sob carrier avançado permanecem ~0 na maioria dos snapshots em ambos os braços. Support-gap sob assignment ativo pode cair sem criar opções centrais/half-space — **não** conta como melhora isolada. Passes/dribbles/do_shoot: `not_observable` neste analyzer.

## 11. Guardrails

- Alternativas **não** relaxam `MinOpponentDistToSlot` (ainda rejeitam `opponent_too_close`).
- Releases controle: expired 2, target_unsafe 2, offside_risk 1, no_likely_possession 8, carrier_changed 1.  
  Experimento: offside_risk 2, no_likely_possession 1, carrier_changed 1 (amostra menor).
- Sem evidência de contorno de safety; falha é de **alcance/semântica**, não de bypass.
- Process failures: pair 4 attempt1 control stuck goalie / missing support (repetido); pair 5 attempt1 control missing support_analysis (repetido). Ambos recuperados.

## 12. Placares

Todos os 10 braços: **0–0**.

## 13. Limitações

- Seeds de simulador não pareáveis de forma bit-a-bit (param removido no rcssserver).
- Exposição ao gate concentrada em poucos pares (par 2 domina o volume).
- Busca angular/radial a partir do pocket primário frequentemente produz pontos com `runner_target_too_far` após clamp, ou viola half-space same-side.
- Amostra pequena: intervalos por par reportados; médias agregadas não devem guiar sozinhas.

## 14. Verdict

**REJECT**

- Taxa `no_reachable_slot` não melhora (mediana relativa negativa).
- **0** alternativas selecionadas em 12 buscas.
- Assignments e occupancy/utilidade não melhoram (pioram onde há volume).
- Não depende de relaxar validações — a busca simplesmente não encontra candidatos válidos sob as restrições atuais.

## 15. Recomendação

Não promover V2.2.1. Manter flag **false**. Se revisitar o gargalo C:

1. Instrumentar distância pós-rotação vs `PocketMaxAssignmentDistance` (dominância de `runner_target_too_far`).
2. Avaliar offsets **mais curtos / menos angulares** ou pivot no ponto médio runner–ideal **sem** afrouxar opponent dist.
3. Separar falhas de semântica vs alcance antes de nova busca.

Não abrir V2.3 / mudanças táticas nesta linha até haver candidato que sobreviva às validações existentes.
