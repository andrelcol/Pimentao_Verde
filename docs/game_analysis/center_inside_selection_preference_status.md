# CenterInsideSelectionPreference — status consolidado

**Status:** `SANITY_PASS / AB_UNDERPOWERED`  
**Default produção:** `UseCenterInsideSelectionPreference=false`  
**PR #2:** intacto (branch `feature/center-inside-selection-preference`, default false)

## Sanity comportamental gated — PASS

| Métrica | Valor |
|---|---|
| Batch | `center_inside_selection_preference_sanity_20260704_122531` |
| Partidas válidas | 60/60 (estendido de 30) |
| `override_applied` | 21 |
| Possessions com override | 17 |
| lost | 0% |
| trap/stagnant | neutro (+1 pp vs baseline) |
| center_circulation sterile | −2.5 pp vs baseline probe |
| center_recycle | −147 eventos vs baseline |
| dist≤30 | +4 vs baseline |

**Veredicto:** feature comportamental **plausível** com gates atuais; não é FAIL.

Relatório: `/tmp/pv_debug/center_inside_selection_preference_sanity.txt`

## A/B confirm — UNDERPOWERED (smoke completo)

| Métrica | Valor |
|---|---|
| Batch smoke | `center_inside_selection_preference_ab_confirm_20260704_171431` |
| Arm A / B válidas | 5/5 cada |
| B `override_applied` | 1 (1 possession) |
| Analyzer | OK |
| Tempo smoke | ~35 min (jobs=1) |

**Sinal indicativo B vs A (n pequeno, não conclusivo):**

| Métrica | Δ (B−A) |
|---|---|
| center_circulation sterile | **−14.3 pp** |
| dist≤30 | **+2** |
| lost | 0 |
| trap/stagnant | +5 pp (ruído) |

Relatório: `/tmp/pv_debug/center_inside_selection_preference_ab_confirm.txt`

## A/B 10/arm — interrompido

| Item | Valor |
|---|---|
| Batch parcial | `center_inside_selection_preference_ab_confirm_20260704_174949` |
| Progresso | ~A 3/10, B 4/10 |
| Motivo | tempo (~1h30) + interrupção manual |
| Infra | processos órfãos encerrados; `/tmp/pv_parallel_*` limpo |

**Não considerar FAIL de feature** — amostra insuficiente, não regressão confirmada.

## Probe log-only (referência histórica)

| Métrica | Valor |
|---|---|
| Batch | `center_inside_selection_preference_probe_collect_20260702_234343` |
| probe_events | 1485 |
| would_override | 32 possessions |
| rank mediano | 1.0 |
| gap mediano | −2.63 |
| receivers marcados | 0 |

Relatório: `/tmp/pv_debug/center_inside_selection_preference_probe.txt`

## Decisão operacional

1. **Manter default false** — não ativar em produção.
2. **Não alterar gates** neste ciclo.
3. **A/B maior depois** — alvo 20/arm, jobs=1, disco ≥25 GB, override≥10.
4. **U10SecondLineRunner** — pausado (MARGINAL, log-only apenas).
5. **Não commit automático** — revisar diff antes de qualquer merge.

## Próximo passo recomendado

- Quando houver tempo/disco: `PV_AB_TARGET_PER_ARM=20 PV_PARALLEL_JOBS=1 ./script/run_center_inside_selection_preference_ab_confirm.sh`
- Paralelo: frente **PenaltyQuickWinAudit** (isolada, não depende de batch longo)
