# ENOSPC Recovery Report — V2.2.2 Possession-Randomized Acquire

**Document type:** operational recovery audit (not an experiment redesign)  
**Run ID:** `v222_poss_rand_acquire_20260928_063627`  
**Archive (persist):** `~/Desktop/pv_debug_archives/advanced_support_v222_possession_randomized_acquire_20260928_063627`  
**Archive (tmp twin):** `/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627`  
**Machine-readable twin:** `ENOSPC_RECOVERY_MANIFEST.json`  
**Audit actions:** read-only only — no deletes, moves, resume, commits, or runner/manifest/plan changes.

## Verdicts

| Verdict | Applies? |
|---|---|
| `INSUFFICIENT_DISK_CAPACITY` | **Yes** (~6.1 GiB free; need ≥ 17.4 GiB) |
| `RUNNER_RESUME_NOT_SUPPORTED` | **Yes** (acquire script always fresh ledger / `match_i=0`) |
| `SAFE_TO_FREE_SPACE_AND_RESUME` | **No** (blocked by the two above) |
| `LEDGER_RECOVERY_AMBIGUOUS` | No |
| `PRIOR_MATCHES_CORRUPTED` | No |
| `ENOSPC_AUDIT_INCONCLUSIVE` | No |

After (1) freeing ≥ **17.4 GiB** on `/` and (2) adding a fail-closed resume mode that reuses this `run_id` / archive / ledger and continues at trial **19** / match **16**, resume would be operationally valid. Partial effect must not change stopping rule or design.

---

## Etapa 1 — Nothing still writing

- tmux session `pv-v222-randomized-final`: **absent** (no tmux server).
- Captured PIDs all **DEAD**: runner `92429`, related `92444`/`92485`/`92487`, `rcssserver`/`trainer`/`teams`/`tee` set `90731`/`90749`/`90892`/`49540`.
- No process kill performed (nothing alive to terminate).
- Archive sizes stable over 3 s: tmp **1 685 252 612** B; persist **1 685 330 015** B.
- `lsof +L1`: no large deleted regular files holding blocks on the data FS (only unrelated pipewire memfd / portal noise).

## Etapa 2 — Disk inventory

**Failure mode:** block exhaustion on `/dev/nvme0n1p5` (`/` = `/tmp` = Desktop). Inodes OK (~14% used). Not deleted-open retention.

```
Filesystem     Size  Used Avail Use% Mounted on
/dev/nvme0n1p5 238G  219G  6.2G  98% /
```

No other writable large filesystem is mounted. Unmounted candidate: `/dev/nvme0n1p3` (NTFS label `Acer`, ~233.8 G) — not mounted this audit.

| caminho | tamanho | tipo | necessário preservar | candidato a mover/compactar | motivo |
|---|---:|---|---|---|---|
| `/tmp/.../v222_possession_randomized_acquire_20260928_063627` | ~1.69 GiB | acquire tmp | sim | não | cópia de trabalho principal |
| `~/Desktop/pv_debug_archives/..._acquire_20260928_063627` | ~1.69 GiB | acquire persist | sim | não | archive principal |
| `..._smoke_20260928_031448` | ~465 MiB | smoke validado | sim | não | sem segunda cópia verificada |
| `acquire_block_15` (tmp) | ~4.3 KiB | parcial ENOSPC | sim | não | evidência de falha |
| `/tmp/.../worldmodel_shadow_clean_20260927_195509` | ~1.19 GiB | histórico tmp | não* | sim* | possível duplicata do Desktop; hash parcial só |
| `~/Desktop/.../worldmodel_shadow_clean_20260927_195509` | ~1.40 GiB | histórico | preferir preservar | mover p/ outro FS | estudo encerrado |
| `~/Desktop/.../worldmodel_shadow_20260927_133727` | ~926 MiB | histórico | preferir preservar | mover/compactar | estudo encerrado |
| `~/Desktop/.../confirmatory_ab_20260927_070917` | ~818 MiB | histórico | preferir preservar | mover/compactar | estudo encerrado |
| `~/Desktop/.../extension_20260927_103311` | ~696 MiB | histórico | preferir preservar | mover/compactar | estudo encerrado |
| `~/Desktop/.../worldmodel_shadow_clean_20260927_182427` | ~684 MiB | histórico | preferir preservar | mover/compactar | estudo encerrado |
| `pimentaoVerde/build` | ~730 MiB | build | não | regenerável | rebuild antes do resume |
| `/tmp/pv_parallel_{logs,runtime,debug,opponent}` | 0 | efémero | — | — | já vazio |

\*Só após verificação completa da árvore vs Desktop (neste audit: apenas `PRE_EXPERIMENT_MANIFEST.json` bateu).

## Etapa 3 — Space estimate (matches 1–14 only)

| métrica | bytes |
|---|---:|
| média | 120 354 230 |
| mediana | 116 479 414 |
| p90 | 138 665 327 |
| máxima (m7) | 150 202 081 |
| ledger | ~10 KiB |
| checkpoints | ~215 KiB |

- Tentadas: **15**; restantes no pior caso até 60: **45**.
- `/tmp` e Desktop no **mesmo** FS ⇒ cada partida futura ocupa ~2× (tmp + persist).
- Necessário: `45 × p90 × 2 × 1.5` ≈ **17.43 GiB**.
- Piso inicial de 15 GiB **substituído** por **17.4 GiB**.
- Livre agora ≈ **6.1 GiB** → insuficiente.

## Etapa 4 — Match 15

**Classificação: `INVALID_ENOSPC_AFTER_ENROLLMENT`**

| artefato | estado |
|---|---|
| `batch_runner.log` | presente (241 B) |
| `match_1.runner.log` | presente, **truncado a 4096 B** |
| dir `match_*` / RCG / RCL / WorldModel | **ausentes** |
| kickoff / “Match a correr 750s…” | sim (log) |
| `cp: cannot create directory...` | sim (ENOSPC na finalização do archive) |
| `time_over` | não observado |
| último ciclo conhecido | enrollment **398** |
| trial | index **18**, `TREATMENT_APPLY`, possession `01afffa318e3655e`, state `ENROLLED`, `actual_action=PENDING` |

Não completar arquivos manualmente. Não sobrescrever `acquire_block_15`.

## Etapa 5 — Ledger reconciliation

- Append-only ledger íntegro; tmp ↔ persist **mesmo sha256** de `ledger_events.jsonl`.
- `audit_integrity.ok` / `sequence_parity` = true; `recover_next_index()` = **19**.
- Índices **0–18** todos `ENROLLED`; 0 `RESERVED` órfão; 0 `INVALID`; 0 `COMPLETED` rows (normal pré-analyzer terminal append).
- Braços observados = `plan[0:19]` = `TTCCCCTTTTCCTTCCCTT` (T/C enrolled **10/9**).
- **Próximo braço:** `plan[19]` = **`CONTROL_SHADOW`**.
- Trial **18** permanece consumido no ITT com primary **missing** (archive incompleto / missing RCG) conforme `missing_rules` do manifesto; **não** reutilizar índice; **não** reatribuir braço.
- Checkpoint persistido após match 14: enrolled 18, obs 9/8 — coerente (trial 18 ainda não existia no checkpoint).

## Etapa 6 — Matches 1–14

Reexecução read-only: referee lifecycle complete, behavioral-valid, `force_play_on=0`, starts=2, contaminação controlo=0, washout=0, sequence parity OK em todos os blocos 1–14.

Observáveis recomputados ITT: T=9 / C=8 (trial 5 = `H_NOT_OBSERVABLE`; trial 18 = sem dir). Casa com último checkpoint. ENOSPC na 15 **não** corrompeu 1–14.

## Etapa 7 — Plano de liberação (não executado)

Ordenado por segurança:

1. **Montar outro FS e mover archives históricos encerrados** (ex.: Acer NTFS) — ~4.5 GiB+ candidatos Desktop; verificar sha antes/depois.
2. **Compactar** históricos já encerrados (manter original até extract OK).
3. **Remover só cópia /tmp comprovadamente duplicada** do clean `..._195509` após `rsync -anc` completo (~1.19 GiB).
4. **Limpar `build/` regenerável** (~730 MiB) — rebuild obrigatório antes do resume.
5. **Reduzir retenção futura** só se não violar artefatos do manifesto congelado.

Nunca apagar: acquire atual, ledger, plano, manifestos, checkpoints, logs de outcome, evidência match 15, smoke validado sem cópia verificada.

### Comandos propostos (não corridos)

```bash
# 1) outro FS (exemplo) — NÃO EXECUTAR nesta tarefa
# sudo mkdir -p /mnt/acer && sudo mount -t ntfs3 /dev/nvme0n1p3 /mnt/acer
# rsync -aH --info=progress2 \
#   ~/Desktop/pv_debug_archives/advanced_support_v222_worldmodel_shadow_clean_20260927_195509/ \
#   /mnt/acer/pv_debug_archives/advanced_support_v222_worldmodel_shadow_clean_20260927_195509/
# (verificar hashes; só então remover origem — fora desta tarefa)

# 3) duplicata tmp — NÃO EXECUTAR
# rsync -anc --delete \
#   /tmp/pv_debug/batch_runs/advanced_support_v222_worldmodel_shadow_clean_20260927_195509/ \
#   ~/Desktop/pv_debug_archives/advanced_support_v222_worldmodel_shadow_clean_20260927_195509/
# (inspecionar; remover tmp só se idêntico)

# 4) build — NÃO EXECUTAR
# rm -rf /home/andrelcol/Desktop/pimentaoVerde/build
```

Mesmo somando candidatos locais sem outro FS (~1.19 + 0.73 GiB), **não** atinge 17.4 GiB; mover históricos para fora de `/` é necessário.

## Etapa 8 — Recovery checkpoint

Registrado em `ENOSPC_RECOVERY_MANIFEST.json`:

- causa externa ENOSPC (blocos);
- último match completo: **14**;
- match 15: `INVALID_ENOSPC_AFTER_ENROLLMENT`;
- trials consumidos: **0–18**; próximo: **19** (`CONTROL_SHADOW`);
- hashes de plan/ledger/manifest/protocol/checkpoint/launch;
- orçamento: 15/60 tentadas; 45 restantes;
- outcomes e stopping rule: **inalterados**.

## Etapa 9 — Resume preparado (não executado)

`script/run_v222_possession_randomized_acquire.sh` **não** tem resume:

- gera novo `TS` / `RUN_ID` / paths;
- exige ledger vazio e `next_available_index == 0`;
- `match_i` começa em 0.

Ajuste necessário (descrição apenas; **não implementado**):

1. Modo `--resume` / env com `run_id`, `tmp_batch`, `persist`, `ledger` existentes.
2. Saltar init; exigir `recover_next_index()==19`, parity, hashes congelados.
3. Continuar `match_i` em **16** (`acquire_block_16`); **nunca** escrever em `acquire_block_15`.
4. Descontar 15 tentadas do orçamento absoluto `max_matches=60`.
5. Fail-closed se `free_gib < 17.4`, hashes divergirem, ou ledger não reconciliar.

### Comando preparado (bloqueado)

```bash
# BLOCKED: precisa ≥17.4GiB livres + runner com --resume (ainda inexistente)
export PV_V222_RESUME=1
export PV_V222_RESUME_RUN_ID=v222_poss_rand_acquire_20260928_063627
export PV_V222_TRIAL_TMP=/tmp/pv_debug/batch_runs/v222_possession_randomized_acquire_20260928_063627
export PV_DEBUG_ARCHIVE_ROOT=$HOME/Desktop/pv_debug_archives
export PV_V222_RESUME_NEXT_MATCH_INDEX=16
export PV_V222_RESUME_MATCHES_ALREADY_ATTEMPTED=15
export PV_PORT_BASE=45300
# bash script/run_v222_possession_randomized_acquire.sh --resume   # NÃO EXISTE; NÃO EXECUTAR
```

## Confirmações finais

- Nenhuma exclusão / compactação / movimentação executada.
- Nenhuma nova partida.
- Nenhum segundo ledger; plano/manifesto/outcomes/stopping rule/F15/C++/runners intocados.
- Sem commit.
- Resultado parcial **não** usado para encerrar ou redesenhar o experimento.
