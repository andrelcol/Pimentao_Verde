# P9WingLineClosureReport

**Investigation:** p9 wing isolation — micro/macro support lines  
**Date:** 2026-07-01  
**Status:** closed — technical pause  
**Scope:** movement-only experiments, offline audits, sanity batches vs HELIOS2025 (no production behavior committed)

---

## A. Problema original

O p9 avança pela wing com frequência, mas o time não acompanha de forma passável:

- **Isolamento estrutural:** no momento do carrier wing, u7/u10/u11 ficam a ~11–30m; u8 a ~32m (formation lag).
- **Trap/stagnant:** em cohorts de wing advance (x 35–60), follow-up trap/stagnant em +3/+5 é dominante; inside30/chute quase nulos nos follow-ups reconstruídos.
- **Entrada tóxica:** 60.4% dos trap entries começam com **passe para p9 na wing**; mediana entry→trap = 8 ciclos (28.4% em ≤3c).
- **Sem alternativa segura:** 434/447 trap entries sem alternativa safe no top-5 Chain; safe_fwd médio ≈ 0.1.
- **Bola presa:** após entry, p9 dribla repetidamente na wing (31.5% repeated wing dribble entry) ou recebe isolado (60.4% pass_to_p9).

**Fontes principais:** `p9_wing_trap_entry_decision_audit.txt`, `p9_pre_entry_collective_support_dryrun.txt`, `p9_wing_macro_shape_support_design_dryrun.txt`

---

## B. Hipóteses testadas

| # | Linha | Flag / feature |
|---|--------|----------------|
| 1 | Mitigar passe para p9 na wing | `UsePassTo9TrapRiskPenalty` |
| 2 | Escape u10 (presupport / wing escape / macro half-space) | `UseP9HalfSpaceSupportPreSupportU10`, `UseP9U10WingEscapePreference`, `UseP9U10MacroHalfSpaceSupport*` |
| 3 | Escape u11 short | `UseP9U11ShortEscapeSupport*` |
| 4 | Suporte u8 / coletivo | u8 trailer dry-runs, collective support |
| 5 | Penalizar drible wing pós-trap | `UseP9WingTrapDribblePenalty` |
| 6 | Cut-in explícito | `UseP9ExplicitWingCutInDribbleCandidates` |
| 7 | Pre-entry support | design dry-run (não shipped como feature única) |
| 8 | Macro shape u10 half-space | `P9U10MacroHalfSpaceSupport` V1→V5.1 |

**Restrições mantidas em toda a linha:** sem alterar Chain, pass generator, ShootGenerator, evaluator global; sem reward/preference de passe em produção; flags default `false`; sem commit de comportamento experimental.

---

## C. Principais conclusões por linha

### 1. `PassTo9TrapRiskPenalty`

| Campo | Detalhe |
|-------|---------|
| **Artefatos** | `p9_wing_trap_entry_decision_audit.txt`; policy offline A; batches com flag **off** |
| **Melhor resultado** | Offline: policy A afetaria 447 trap events, `would_flip=200`; alinhada com domínio pass_to_p9 (60.4%) |
| **Falha principal** | Não cobre dribble self-entry (36.2%); não cria alternativa safe — só re-pontua; trap/lost não resolvidos em sanities |
| **Decisão** | **Pausado** — mitigação pontual, não root fix |

---

### 2. u10 escape / presupport antigo

| Campo | Detalhe |
|-------|---------|
| **Artefatos** | `p9_presupport_u10_*` batches; `p9_u10_wing_escape_preference_physical_gate_sanity_*`; `p9_wing_collective_support_line_dryrun.txt` |
| **Melhor resultado** | u10 presupport: geometria de slot parcial em dry-run; física/passe ruins no carrier |
| **Falha principal** | p9→u10 majoritariamente backward/lateral; gen/safe baixos; u10 ~20m do p9 no trap cohort (19.9m avg) |
| **Decisão** | **Pausado** — substituído pela linha macro half-space (também pausada) |

---

### 3. u11 short escape

| Campo | Detalhe |
|-------|---------|
| **Artefatos** | `p9_u11_short_escape_sanity_*`, V1/V2/V3 geometry batches; `p9_u11_v1_reach_stability_audit.txt` |
| **Melhor resultado** | **V2:** reached=24, pocket melhorou, executed=210; movimento mais estável que V1 |
| **Falha principal** | selected natural não útil (useful=0); V3 colapsou safe (0%) e pocket (1/0/0 vs V2 12/8/4); alive_to_carrier=0 |
| **Decisão** | **Pausado** |

---

### 4. u8 collective support

| Campo | Detalhe |
|-------|---------|
| **Artefatos** | `p9_wing_collective_support_line_dryrun.txt`; `p9_pre_entry_collective_support_dryrun.txt` §F |
| **Melhor resultado** | Nenhum — u8 trailer reach≤8 = **0/269** em trap pass_to_p9 |
| **Falha principal** | u8 estruturalmente longe (avg 31.9m trap, 35.6m wing events); ≤15m = 0/398; gen/safe/sel = 0/0/0 |
| **Decisão** | **Pausado** |

---

### 5. `P9WingTrapDribblePenalty`

| Campo | Detalhe |
|-------|---------|
| **Artefatos** | `p9_wing_trap_dribble_penalty_*` sanities; `p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349` |
| **Melhor resultado** | Guard OK: 137/137 flips from dribble/hold only; penalty_applied=139 |
| **Falha principal** | A/B simétrico sem ganho claro; reroute majoritário **wing→wing** (129/137); não abre rota central |
| **Decisão** | **Pausado** |

---

### 6. Explicit cut-in candidates

| Campo | Detalhe |
|-------|---------|
| **Artefatos** | `p9_explicit_wing_cut_in_dribble_sanity_20260630_131907`; `p9_wing_dribble_generator_tiebreak_audit.txt` |
| **Melhor resultado** | Geometria gerada (1050 explicit candidates em 70 trigger cycles) |
| **Falha principal** | **accepted=0** — safety bloqueou 100% (opponent_can_reach 481, opponent_too_close 553) |
| **Decisão** | **Pausado** |

---

### 7. Pre-entry support

| Campo | Detalhe |
|-------|---------|
| **Artefatos** | `p9_pre_entry_collective_support_dryrun.txt`; `p9_wing_trap_entry_decision_audit.txt` |
| **Melhor resultado** | u11 virtual reach≤8 em 153/269 trap pass_to_p9 (offline); u10 em 41/269 |
| **Falha principal** | **pass_to_p9 é causa principal** (60.4% traps); 97%+ sem alternativa safe; suporte reativo T-5/T-10 não escala (reach T-10 u10+u11 combo 17/269); Policy E no_viable=231/269 |
| **Decisão** | **Pausado como micro-feature** — problema é pré-entry estrutural, não T-5 slot |

---

### 8. u10 macro half-space (`P9U10MacroHalfSpaceSupport`)

Evolução por versão (sanities 5×120s HELIOS, salvo nota):

| Versão | Batch | Destaques | Veredito |
|--------|-------|-----------|----------|
| **V1** | `..._sanity_20260630_155036` | triggers=27; reached=0; p9→u10 0/0/0; shape proxy OK (gap≤15m 66.7%) | MARGINAL shape / FAIL exec |
| **V2 ReachStable** | `..._reach_stable_sanity_20260630_212301` | triggers=96; reached=43; macro T-10 carrier **0%**; gen 14/3/1 | FAIL timing |
| **V3 LeadPocket** | `..._lead_pocket_sanity_20260630_215228` | triggers=112; gen 31/15/2; macro T-10 10.3%; body ≤15m 4/116 | MARGINAL |
| **V4 TimingSync** | `..._timing_sync_sanity_20260630_224007` | macro T-10 **44%**; reached=73; body pocket 0; gen 6/2/0; dist 23.2m | MARGINAL timing / FAIL body |
| **V5 StageLock** | `..._stage_lock_sanity_20260630_232901` | ball_ref=173 vs V4 7; p9_ref=30 vs 171; T-10 39.5%; gen **31/12/1**; body 2/114; dist 22.1m | **Melhor ponto** — MARGINAL |
| **V5.1 params** | `..._stage_lock_v51_sanity_20260701_081544` | T-10 39.7%; body 0/73; dist **26.0m**; gen 10/4/2; 100% backward | **FAIL** — pior que V5 |

**Audits complementares:**

- `p9_u10_macro_reach_stability_audit.txt` — release precoce, trigger estreito V1
- `p9_u10_macro_pass_generation_score_audit.txt` — generator usa pos WM u10, não macro target; u10 nunca no top receivers (u7/u11 dominam)
- `p9_u10_lead_pocket_timing_sync_audit.txt` — target good + body bad = 12; carrier_without_assignment = 99/116

| Campo | Detalhe |
|-------|---------|
| **Melhor resultado** | **V5 StageLock original** — timing + Chain gen recovery; estrutura ball_ref estável |
| **Falha principal** | Body pocket no carrier nunca ≥10; u10 dist→p9 ~20–26m; p9→u10 **84–100% backward**; macro target ≠ pass generator receiver |
| **Decisão** | **Hipótese pausada** — V5.1 confirma que tweak paramétrico isolado não resolve |

---

## D. Causa raiz consolidada

O problema **não é apenas**:

- scoring / evaluator global
- cut-in explícito (geometria existe, safety bloqueia)
- pass preference isolada
- timing reativo T-5/T-10 sem mudança de forma

**Causa principal:** a estrutura/forma ofensiva **não oferece alternativa segura** antes ou durante o p9 wing carrier.

Evidências convergentes:

1. **60.4%** trap entries = `pass_to_p9_wing_entry`; **97%+** sem safe no top-5 Chain no momento do entry.
2. Formação F433 puxada pela **inércia da bola**, não pelo p9 wing — u8 ~32m, u10 ~20m, sem compactação ball-side (`p9_wing_macro_shape_support_design_dryrun.txt`).
3. Good wing entries (non-trap) são majoritariamente **p9 self-dribble** (83.5%), não recepção isolada — micro-slot não reproduz o padrão bom.
4. u10/u11/u8 **não formam pocket real passável** em tempo útil com ajustes locais de movimento; V5 melhorou target/timing mas corpo no carrier permaneceu ~22m+ do p9.
5. Pass generator usa **posição WM** do receptor; macro half-space move target sem alterar geração — passes backward dominam porque u10 está atrás/lateral na geometria real.

---

## E. Decisão técnica

- **Pausar** a frente `p9 wing isolation` como linha de micro/macro features.
- **Manter** todas as flags experimentais em **default `false`** (`pimentao_verde.json`, `helios2025.json` verificado).
- **Não rodar** A/B adicionais destas features.
- **Não commitar** comportamento experimental em produção.
- **Preservar** scripts, sanities, audits e batches em `/tmp/pv_debug/` como documentação viva.

Código experimental permanece no repositório (flag-gated, reversível) apenas como referência histórica — não ativar em partidas reais sem nova frente estrutural.

---

## F. Melhor ponto experimental (se retomar)

**Base:** V5 StageLock **original** (não V5.1)

| Parâmetro | V5 (usar) | V5.1 (não usar) |
|-----------|-----------|-----------------|
| MinBallRefCycles | 12 | 8 |
| ReachDist | 5.0 | 6.5 |
| BodyPocketTargetDist | 15.0 | 17.0 |

**Se retomar:**

1. Partir de V5 + flags ReachStable + LeadPocket + TimingSync + StageLock.
2. **Não** repetir sweep paramétrico V5.1.
3. Próximo passo só com mudança **estrutural**: formação/shape selection **ou** pass-generation diagnostic **log-only** (entender por que u10 WM nunca é receptor forward-safe).
4. **Não** começar por score/preference/reward.

---

## G. Próxima frente recomendada

### `AttackRouteAndShapeSelectionAudit`

**Objetivo:** parar de otimizar especificamente o p9 na wing; descobrir quais rotas ofensivas geram inside30/chute contra HELIOS.

**Comparar cohorts:**

- ataques pela wing vs centro
- passes para p9 vs dribles do p9 vs circulação u7/u10/u11
- entradas final_third com chute gerado
- situações com safe forward real (não só wing recycle)

**Critério de nova intervenção:** escolher rota que **já possui sinal de perigo** (inside30, chute, safe forward) — não forçar suporte atrás de entry já tóxica.

---

## H. Bug técnico do runner

**Sintoma:** `count_stats` no runner V5.1 (`run_p9_u10_macro_half_space_support_stage_lock_v51_sanity.sh`) falhou no parse pós-batch (`macro_t10=/ (%)`) por `T10_PCT` vazio → `ValueError` no check de extensão.

**Impacto:** análise Python (`analyze_*_sanity.py`) funcionou corretamente; relatório final não afetado.

**Prioridade:** low — corrigir `read`/`count_stats` isoladamente; **não** misturar com mudança tática.

---

## I. Checklist final

| Item | Status |
|------|--------|
| JSON flags experimental `false` | ✓ |
| Sem commit de comportamento | ✓ |
| Artefatos arquivados em `/tmp/pv_debug/` | ✓ |
| Docs gerados | ✓ (este relatório + TXT) |
| Decisão de pausa registrada | ✓ |

---

## Índice de artefatos

### Audits TXT (`/tmp/pv_debug/`)

- `p9_wing_trap_entry_decision_audit.txt`
- `p9_pre_entry_collective_support_dryrun.txt`
- `p9_wing_macro_shape_support_design_dryrun.txt`
- `p9_u10_macro_reach_stability_audit.txt`
- `p9_u10_macro_pass_generation_score_audit.txt`
- `p9_u10_lead_pocket_timing_sync_audit.txt`
- `p9_wing_collective_support_line_dryrun.txt`
- `p9_wing_formation_line_lag_audit.txt`
- `p9_wing_dribble_*_audit.txt`
- `p9_u11_v1_reach_stability_audit.txt`

### Batch runs (`/tmp/pv_debug/batch_runs/`)

- `p9_u10_macro_half_space_support_sanity_20260630_155036` (V1)
- `p9_u10_macro_half_space_support_reach_stable_sanity_20260630_212301` (V2)
- `p9_u10_macro_half_space_support_lead_pocket_sanity_20260630_215228` (V3)
- `p9_u10_macro_half_space_support_timing_sync_sanity_20260630_224007` (V4)
- `p9_u10_macro_half_space_support_stage_lock_sanity_20260630_232901` (V5)
- `p9_u10_macro_half_space_support_stage_lock_v51_sanity_20260701_081544` (V5.1)
- `p9_wing_trap_dribble_penalty_guarded_ab_symmetric_20260630_054349`
- `p9_explicit_wing_cut_in_dribble_sanity_20260630_131907`
- `p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038`
- `p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250`
- (+ sanities u11 V1, presupport u10, wing trap penalty guarded)

---

## Decisão final

```
Decision: PAUSE P9 WING MICRO/MACRO SUPPORT LINE
```

```
Next recommended work: AttackRouteAndShapeSelectionAudit
```
