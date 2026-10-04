# Coordinated offensive support v1 — offline design

**Verdict:** `SUPPORT_AND_CARRIER_HYBRID_REQUIRED`  
**Next component:** `C3_SUPPORT_OR_CARRIER_FALLBACK` (dynamic/coordinated support when viable; else shadow `NO_SUPPORT_REGION` → future P9 policy)  
**Status:** design freeze + offline feasibility only. Not an RCT manifesto. F15/V222 remain disabled. J0 not approved.

## Closeout of target-only line

See `../advanced_support_joint_generator_v1/DECISION_RECORD.md`. J0/J1/J2 rejected; dry=0.54; runner share=0.96; no post-hoc relaxation.

## WorldModel limitation (explicit)

Opponents = `rcg_proxy_offline_only`. Offline design ≠ runtime validation. Any future implementation requires complete perceived-opponent dumps and runtime/offline parity = 100% before RCT.

## Roles (frozen)

| Role | Intent | Immediate progression? |
|------|--------|------------------------|
| OUTLET | Safe reachable exit; lateral / lightly regressive OK | Not required |
| STRETCH | Depth/width; may drag marker; not necessarily the pass | No |

Same player cannot hold both roles in one cycle.

## Variants (≤4, frozen pre-replay)

| ID | Method |
|----|--------|
| C0 | Best single OUTLET among {10,11} |
| C1 | C0 + static STRETCH if other already provides width/depth |
| C2 | Joint OUTLET+STRETCH pair search |
| C3 | Prefer C2→C1→C0 else shadow `NO_SUPPORT_REGION` |

J0 column = historical enroll runner + prior joint lattice (diagnostic only).

## Runner dominance diagnosis

J0 selected runner **#11 ≈ 96%**. Historical enroll already **#11 ≈ 96%** of eligible states → primary label **`SAMPLE_CONCENTRATION`** (not automatic ROLE_SPECIALIZATION).

Under C0 (dynamic choice): outlet share **#11 ≈ 60% / #10 ≈ 40%**. Viability: both 31%, only_11 25%, only_10 7%, neither 37%. Non-chosen failures: corredor bloqueado, pior score / já útil, longe demais, offside, race. **50/50 is not a tactical objective.**

## Comparison table

| Métrica | J0 | C0 | C1 | C2 | C3 |
|---------|----|----|----|----|-----|
| states with OUTLET | 0.37 | 0.63 | 0.63 | 0.60 | 0.63 |
| OUTLET+STRETCH | 0 | 0 | 0.29 | 0.60 | 0.60 |
| dry match fraction | 0.54 | 0.28 | 0.28 | 0.28 | 0.28 |
| useful among outlet | 0.64 | 0.23 | 0.23 | 0.22 | 0.23 |
| max outlet runner share | 0.96 | 0.60 | 0.60 | 0.61 | 0.60 |
| runtime p90 (µs) | 486 | 992 | 1029 | 1315 | 1317 |
| NO_SUPPORT_REGION rate | — | — | — | — | 0.37 |
| open central corridor (TO) | 0.92 | 0.93 | 0.93 | 0.88 | 0.88 |

No C-variant clears all pre-registered exposure+defense bars (`useful_fraction`, often `open_corridor`; C2/C3 also `compute_budget`). Criteria not relaxed.

## Decisive questions

1. J0 dry recovered by dynamic runner (C0): **42%** (18/43)  
2. Recovered by coordinated pair (C2): **40%** of J0 dry (17/43)  
3. Still no useful outlet after C0: **37%** (25/68)  
4. Among residual, P9 safe escape class: **96%** (24/25) — mostly CONTROLLED_DRIBBLE / SHIELD_AND_WAIT / LATERAL_ESCAPE / SAFE_BACK_PASS  
5. Bottleneck: **support partially unlocked by runner choice; residual needs carrier policy** → hybrid

## Defensive safety

Turnover simulation shows high open-central-corridor rates (~0.88–0.93) vs bar ≤0.35. Offensive coverage gains must not be shipped without a defensive-transition constraint redesign. Bars were not moved.

## Midfielder exploratory (not primary)

When both 10/11 empty, unums 7/8 add **9** extra outlet hits. Recommendation: consider limited 7/8 only in a **v2 design freeze** after defensive-risk / role-collision audit — **not** mixed into C0–C3 primary now.

## Decision

Do not implement pure C0/C1/C2 as RCT-ready. Next component is **hybrid C3**: emit OUTLET (and stretch when cheap) when the joint structure exists; otherwise shadow `NO_SUPPORT_REGION` for a subsequent P9 protection/dribble/wait policy. Keep F15/V222 false. No confirmatory RCT freeze until full-WM logging + parity + safety bars pass.
