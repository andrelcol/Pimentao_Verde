# P9 Wing Formation Line Lag Audit

Diagnóstico offline — por que u8 fica ~33m atrás quando p9 avança na wing.

**Contexto:** complementa `P9WingCollectiveSupportLineDryRun` (398 janelas, u8 0/398 ≤15m, pass 0/0/0). Nenhum comportamento foi alterado; flags permanecem `false`.

## Conclusão

| Área | Achado |
|------|--------|
| **Código** | u8 = `PostLine::half`; target = `Strategy::getPosition()` ← formação na inércia da bola. Suporte avançado / P9 presupport / u11 escape / scape afetam só u9–u11. u8 nunca entra em scape. |
| **Logs (398 eventos)** | u8→p9 mediana **33.1m**; ponto útil **28.0m**; 377/398 **behind**; lane **center** (340/398). u11 colado (med 10.2m); u8 isolado. |
| **Timing** | Lookback T-10…T-1: dist útil mediana **~29–30m** — u8 já longe antes de h0; antecipação não fecha o gap. |
| **Policies A–E** | **0% safe_proxy**, **0% reach≤8** em h0; A tem reach_h3_proxy **8.8%** se ativada em T-10, insuficiente. |
| **Recomendação** | **Não** implementar u8 slot/pre-support agora. **Abrir `P9WingDribbleIncentiveAudit`**. Manter u10/u11 pausados. |

Regenerar:

```bash
python3 script/analyze_p9_wing_formation_line_lag_audit.py \
  -o /tmp/pv_debug/p9_wing_formation_line_lag_audit.txt \
  --doc docs/game_analysis/p9_wing_formation_line_lag_audit.md
```

## Relatório completo

```text
========================================================================
P9WingFormationLineLagAudit
========================================================================

A. Código analisado
## Fluxo de movimento sem bola (u8)

1. `Bhv_BasicMove::execute` → `target_point = Strategy::i().getPosition(unum)` (`bhv_basic_move.cpp`).
2. Se não intercept/tackle/defesa: `pimentao_verde_offensive_move::execute` (`bhv_offensive_move.cpp`).
3. `Strategy::updatePosition` recalcula `M_positions[]` via `Formation::getPositions(ball_inertia)` (`strategy.cpp`).
4. u8 é `PostLine::half` na formação Helios/F433 (`strategy.cpp` tmLine).
5. Offside clamp reduz `M_positions[unum].x` para todos, incluindo u8.
6. **Advanced offensive support** altera target só para u10/u11 (`strategy.cpp`, flags pausadas).
7. **P9 presupport / u11 escape / half-space** alteram target só u10/u11 (`bhv_offensive_move.cpp`).
8. **v2SupportPlayers** inclui u9–u11, **exclui u8** (`bhv_offensive_move.cpp`).
9. **bhv_scape::can_scape** exige `PostLine::forward` → u8 **nunca** entra em scape (`bhv_scape.cpp:44`).
10. **pers_scap** só u9 ou u11 com bola de u9/u7 → u8 excluído (`bhv_offensive_move.cpp:2284`).
11. u8 segue unmark/scape_voronoi se habilitado, senão `GoToPoint(formation_home)`.
12. Dash power para half: stamina gates conservadores até ball.x>30 (`bhv_offensive_move.cpp:2221`).

## Target base u8 vs bola/p9

- Target = interpolação Delaunay da formação ofensiva (`formations-dt/F433_offense-formation.conf`) na posição **inércia da bola**.
- Ex.: bola wing x≈32 y=34 → home u8 x≈28 y≈26; p9 na mesma amostra x≈43 → **u8 ~15m atrás em x** só pela formação.
- u8 y fica **central/half-space** enquanto p9 está na wing → distância euclidiana sobe para ~25–35m.
- Não há regra que puxa u8 para p9/bola; só formação + unmark local.

## Por que ~33m na prática

- u8 **behind** mediana x_diff ≈ -10m vs p9, pass_distance mediana ≈ 33m (logs).
- 0/398 dentro de 15m: linha de meio não compacta com avanço wing do 9.
- Scape desligado (half); suporte avançado/p9 só nos forwards; unmark não compensa gap estrutural.

B. Logs analisados
  batches: 9
    p9_presupport_u10_physical_slot_sanity_20260629_111206: 52 raw wing events
    p9_u10_wing_escape_preference_physical_gate_sanity_20260629_092213: 68 raw wing events
    p9_u11_short_escape_sanity_20260629_131210: 75 raw wing events
    p9_u11_short_escape_slot_geometry_v1_sanity_20260629_144613: 55 raw wing events
    p9_u11_short_escape_slot_geometry_v2_sanity_20260629_154038: 53 raw wing events
    p9_u11_short_escape_slot_geometry_v3_sanity_20260629_164250: 46 raw wing events
    p9_u11_short_escape_unmark_sanity_20260629_135706: 54 raw wing events
  raw wing events: 403
  filtered collective events: 398
  p9 actions: {'dribble': 297, 'pass': 87, 'hold': 14}
  follow-up +3 wing/trap/stagnant: 80.9%/58.8%/57.2%

C. Diagnóstico do u8
  distância u8→p9 mediana: 33.1m
  distância ao ponto útil mediana: 28.0m
  ≤15m do p9: 0/398
  lane: {'center': 340, 'half_space': 57, 'wing': 1}
  rel: {'behind': 377, 'aligned': 21}
  pass gen/safe/sel: 0/0/0
  too_far (>25m): 381/398
  too_behind: 360/398

  Reach lookback (dist útil mediana por delta):
    T-10: dist_useful med=29.8m  dist_p9 med=34.6m
    T-8: dist_useful med=29.3m  dist_p9 med=33.5m
    T-5: dist_useful med=29.7m  dist_p9 med=34.5m
    T-3: dist_useful med=28.0m  dist_p9 med=32.9m
    T-1: dist_useful med=28.3m  dist_p9 med=33.6m

D. Diagnóstico da linha
  compact ≤15m (u7/8/10/11): med=2/4
  compact ≤22m: med=3/4
  behind count (focus): med=3/4
  avg_x_gap support line med=5.4m
  u7: near≤15m=263/398 gen=10 safe=6 dist_med=12.4m
  u8: near≤15m=0/398 gen=0 safe=0 dist_med=33.1m
  u10: near≤15m=42/398 gen=8 safe=4 dist_med=18.9m
  u11: near≤15m=342/398 gen=33 safe=7 dist_med=10.2m

E. Policies A–E (virtual, posição u8 @ h0)
  A_line_step_early: reach≤8=0.0% reach≤5=0.0% safe=0.0% phys=0.0% leaves_wing=100.0% would_fix_too_far=95.7% useful_central=100.0% reach_h3_proxy=8.8%
  B_second_wave: reach≤8=0.0% reach≤5=0.0% safe=0.0% phys=0.0% leaves_wing=94.0% would_fix_too_far=95.7% useful_central=94.0% reach_h3_proxy=3.3%
  C_compact_block: reach≤8=0.0% reach≤5=0.0% safe=0.0% phys=0.0% leaves_wing=0.0% would_fix_too_far=95.7% useful_central=100.0% reach_h3_proxy=0.0%
  D_form_offset_+8m: reach≤8=0.0% reach≤5=0.0% safe=0.0% phys=0.0% leaves_wing=94.0% would_fix_too_far=95.7% useful_central=86.2% reach_h3_proxy=0.0%
  D_form_offset_+10m: reach≤8=0.0% reach≤5=0.0% safe=0.0% phys=0.0% leaves_wing=94.0% would_fix_too_far=95.7% useful_central=87.4% reach_h3_proxy=0.0%
  E_line_step: reach≤8=0.0% reach≤5=0.0% safe=0.0% phys=0.0% leaves_wing=94.0% would_fix_too_far=95.7% useful_central=94.0% reach_h3_proxy=0.3%

F. Melhor hipótese de implementação futura
  Nenhuma policy atinge safe_proxy; gap é posição real + timing, não só slot.

G. Recomendação
  → Pausar coletivo u8; abrir P9WingDribbleIncentiveAudit — reach inviável mesmo virtual.
  → Manter u10/u11 pausados; não reativar preference/scoring/Chain.
```
