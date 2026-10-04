# K0 V2.1.2 Full Match Shadow Extension Report

**Verdict:** `K0_V2_1_2_FULL_SHADOW_VALIDATED`

**Actuation authorized:** **false** (sanity de atuação exige protocolo separado)

## Summary

| Item | Value |
|------|-------|
| Partidas executadas | 3 |
| Partidas válidas | 3 |
| Partidas inválidas | 0 |
| V1 candidates | 86 |
| Accepts | 84 |
| Rejects | 2 |
| Partidas com evento V212 | 3 |
| Paridade | **1.0** (86/86) |
| K0_V212_APPLIED | **0** |
| Duração total | 2361.4 s |
| Archive | `~/Desktop/pv_debug_archives/k0_v212_shadow_full_match_extension_20260929_023529` |

## Scores

| Match | Porta | Placar final | Time over | Lifecycle válido | V1 candidates | Accept | Reject |
|---:|---:|---|---|---|---:|---:|---:|
| 1 | 46000 | Rinobot-Team 0 x 0 HELIOS | true | true | 30 | 30 | 0 |
| 2 | 46020 | Rinobot-Team 0 x 3 HELIOS | true | true | 30 | 29 | 1 |
| 3 | 46040 | Rinobot-Team 0 x 1 HELIOS | true | true | 26 | 25 | 1 |

- Placar agregado: **Rinobot-Team 0 x 4 HELIOS**
- W-D-L: 0-1-2
- Placares são descritivos; V2.1.2 esteve somente em shadow.

## Lifecycle / flags

- `half_time=300`, `nr_extra_halfs=0`, `penalty_shoot_outs=false`, `golden_goal=false`
- 2 starts, `time_over`, zero `force_play_on`, zero OOB frozen (válidas)
- Arm C only: C3 + `LogP9PressureReliefTouchK0V212Shadow` runtime true; applies false
- Flags versionadas restauradas / permanecem false

## Paridade

Todos os 86 eventos das partidas válidas: bit-exact via `k0_v212_parity_replay` (inputs hex, evaluated set, decision, reason, limiting opponent, certificate fields).

## Disk

| Check | GiB |
|-------|----:|
| Inicial | 5.92 |
| Menor observado | 4.65 |
| Final | 4.49 |

Temporários redundantes pré-limpos sob `/tmp/pv_debug/batch_runs/` (cópias já em archives canônicos). Nenhum archive canônico removido. Ver `DISK_CLEANUP_AUDIT.json`.

## Confirmations

```text
K0_V212_APPLIED=0
flags=false
nenhum servidor ativo
nenhum archive canônico removido
sem alteração C++/gate/thresholds
```

Stopping rule atingida após partida 3 (rejects cumulativos = 2); partida 4 não executada.
