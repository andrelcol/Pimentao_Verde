# P9 Wing Dribble Incentive Audit

Por que Chain/evaluator escolhe dribble/hold wing com p9 sem gerar inside30/chute.

**Contexto:** após pausar u10/u11/u8 e confirmar lag de formação, o gargalo passa a ser o **incentivo ao drible lateral** do p9.

## Conclusão

| Área | Achado |
|------|--------|
| **Evaluator** | `ball_x` + dist_gol dominam; **sem** penalidade wing trap/stagnant; centrality pausada |
| **403 eventos wing** | dribble 297, pass 92; +3 trap 58.8%, stagnant 57.2%, inside30 **0%** |
| **Dribble wing** | 309 seleções; trap/stagnant +3 **41.4%**; útil (inside30/shoot) **0%** |
| **vs passe** | 57/59 audits: `dribble_final_x_better`; ball_x gap med **+6.0** |
| **Alternativas** | pass safe 41/403; cut-in 111/403; **355/403** sem alternativa passável real |
| **Policies A–B** | ~28–30% flips teóricos → cut-in; stagnant follow-up persiste (~28%) |

**Recomendação:** sanity local **wing-trap penalty** + revisar tie-break dribble; manter u10/u11/u8 pausados.

Regenerar:

```bash
python3 script/analyze_p9_wing_dribble_incentive_audit.py \
  -o /tmp/pv_debug/p9_wing_dribble_incentive_audit.txt \
  --doc docs/game_analysis/p9_wing_dribble_incentive_audit.md
```

## Relatório

```text
========================================================================
P9WingDribbleIncentiveAudit
========================================================================

A. Código analisado
## Fluxo Chain / evaluator (p9 carrier wing)

1. `Bhv_ChainAction::execute` monta `ActionChainGraph`, escolhe first-step (`bhv_chain_action.cpp`).
2. Candidatos: dribble (`ShortDribbleGenerator`, `ImprovedDribble`), pass (`StrictCheckPassGenerator`), shoot, hold.
3. Score final = field evaluator + danger/spend/intercept + bonuses (centrality, approach-central — **flags pausadas**).
4. `SampleFieldEvaluator::evaluate_state` (`sample_field_evaluator.cpp`):
   - `point_x` = ball.x (termo dominante de avanço);
   - `point_goal` = max(0, 40 − dist_gol);
   - `point_out` = bônus canais laterais (27,±15);
   - `point_line` = bônus linha de gol (48,±7 / 52,0) ×2.5;
   - shoot bonus +1e6 se `can_shoot_from`.
5. **Sem penalidade explícita de wing trap/stagnant** no evaluator base.
6. `compute_centrality_reward` (`action_chain_graph.cpp`) — recompensa centralizar quando flag ativa; **pausada**.
7. `PassTo9TrapRiskPenalty` — só passes **para** p9, não dribble do p9.
8. Tie-break dribble wing: prefere maior x + dist_gol quando perto da linha (`action_chain_graph.cpp` ~672).
9. `wing_dribble_vs_support_pass_score` log: dribble vence pass u10/u11 principalmente por **`dribble_final_x_better`** (ball_x).
10. Fallback: `Bhv_BasicOffensiveKick` se Chain falha.

## Respostas diretas

| Pergunta | Resposta |
|----------|----------|
| Termos favorecem avanço em x? | **Sim** — `ball_x` + `point_goal` + tie-break x. |
| Penalidade continuar na wing? | **Não** no evaluator; só danger/spend por candidato. |
| Penalidade lateral trap? | **Não** no score; audits offline detectam trap **depois**. |
| Recompensa centralizar? | Centrality/approach-central existem mas **flags false** nos sanities. |
| Suporte futuro no score? | **Não** — passes u10/u11 comparados por field state, não reach de linha. |
| Dribble vs passe mesma função? | **Sim** — `ActionChainFirstStepCandidate.evaluation` unificada. |
| Lookahead trap/stagnant? | **Não** — só simulação de estado final do candidato. |
| Por que dribble wing vence? | **ball_x maior** que passes safe (often backward/lateral u10/u11); mantém posse; sem inside30 não há shoot bonus. |

B. Batches/logs analisados
  batches: 9
    p9_presupport_u10_physical_slot_sanity_20260629_111206: 52 wing carrier events
    p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213: 68 wing carrier events
    p9_u11_short_escape_sanity_20260629_131210: 75 wing carrier events
    p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613: 55 wing carrier events
    p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038: 53 wing carrier events
    p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250: 46 wing carrier events
    p9_u11_short_escape_unmark_sanity_20260629_135706: 54 wing carrier events
  total events: 403
  with chain_action_candidates @ cycle: 403/403
  p9 selected actions: {'dribble': 297, 'pass': 92, 'hold': 14}
  follow-up +3 wing/trap/stagnant: 80.9%/58.8%/57.2%
  follow-up +3 center_hs/inside30/shoot: 1.6%/0.0%/0.0%

C. Efetividade dribble/hold wing (selected)
  dribble/hold selected: 311/403
  wing lane selected: 309/403
  outcome buckets: {'dribble_wing_neutral': 179, 'dribble_wing_trap_stagnant': 130, 'selected_pass': 92, 'dribble_wing_lost': 2}
  +1 kept=77.2% trap=0.0% stagnant=67.9% wing=76.8% inside30=0.0%
  +3 kept=79.4% trap=57.0% stagnant=54.7% wing=79.8% inside30=0.0%
  +5 kept=63.4% trap=30.1% stagnant=26.9% wing=66.1% inside30=0.0%
  +10 kept=59.5% trap=11.8% stagnant=7.2% wing=67.3% inside30=0.0%

D. Alternativas existentes (chain @ h0)
  pass candidate: 66/403
  pass safe: 41/403
  cut-in dribble candidate: 111/403
  shoot gen tested: 0/403
  no real alternative: 355/403
  score_gap sel−best_cutin med=-0.77 pts
  best_cutin beats logged sel score: 70/94
  cut-in perde por 0–3 pts (wing ainda vence score): 0/309

  wing_dribble_vs_support_pass audits: 59
    win_class: {'dribble_final_x_better': 57, 'unknown': 2}
    ball_x gap dribble−pass med=6.06
  wing_progression_choice (dribble selected): 119
    has_safe_pass_10_11: 76/119
    probable_loss_reason: {'unknown': 58, 'pass_candidate_exists_safe_and_selected': 44, 'lower_base_field_score': 59, 'higher_danger': 9, 'lower_safety_margin': 1, 'higher_spend_time': 4}

E. Diagnóstico
  dribble wing → trap/stagnant +3: 128/309 (41.4%)
  dribble wing → useful (+inside30/shoot): 0/309
  ball_x supervalorization audits: 57/59
  trap/stagnant sem alternativa real: 128/128
  cut-in candidate present: 94/309
  → vs passe: **ball_x** domina (gap med +6.0); passes safe u10/u11 often backward.
  → vs cut-in: tie-break pode escolher alvo wing subótimo; trap não entra no score.
  → 88% sem alternativa passável real; suporte coletivo continua pré-requisito.

F. Policies offline A–E
  A_wing_trap_penalty: events=309 flipped=86 (27.8%) leaves_wing=86 center_hs=0 still_stagnant=26 loss_risk=1 avg_gap=-0.92 alts={'dribble_cutin': 86}
  B_center_reward: events=309 flipped=94 (30.4%) leaves_wing=94 center_hs=0 still_stagnant=26 loss_risk=2 avg_gap=-0.91 alts={'dribble_cutin': 94}
  C_repeated_cap: events=309 flipped=52 (16.8%) leaves_wing=52 center_hs=0 still_stagnant=17 loss_risk=1 avg_gap=-0.82 alts={'dribble_cutin': 52}
  D_require_support: events=311 flipped=94 (30.2%) leaves_wing=94 center_hs=0 still_stagnant=26 loss_risk=2 avg_gap=-0.91 alts={'dribble_cutin': 94}
  E_no_change: events=311 flipped=0 (0.0%) leaves_wing=0 center_hs=0 still_stagnant=0 loss_risk=0 avg_gap=0.00 alts={'best_available': 311}

G. Recomendação
  → Próximo sanity: **wing-trap penalty** (Policy A) + revisar tie-break dribble (top score vs x).
    Opcional: reward cut-in/half-space local (Policy B) — flags isoladas, sem u10/u11 preference.
  → Manter u10/u11/u8 pausados; flags false; não reativar Chain preference/scoring global.
```
