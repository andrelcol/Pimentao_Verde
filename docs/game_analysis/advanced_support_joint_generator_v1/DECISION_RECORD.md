# Decision record — joint useful-region generator v1

**Date:** 2026-09-28  
**Status:** CLOSED  
**Verdict retained:** `JOINT_USEFUL_REGION_TOO_RARE`

## Closure

| Item | Decision |
|------|----------|
| J0 REACHABLE_LATTICE | Rejected |
| J1 PASS_LANE_SEEDED | Rejected |
| J2 JOINT_BOUNDARY_SEARCH | Rejected |
| J0 post-hoc approval | **Forbidden** — not via rounding, threshold nudge, or gate relaxation |
| Manifesto RCT confirmatório | **None frozen** |
| Target-only generator line | **Ended** |
| Dataset role | Exploratory / development only (`rcg_proxy_offline_only`) |
| F15 / V222 production | Remain **disabled** (`false`) |
| Utility PRE_EXPERIMENT | Remains `DRAFT_NOT_READY_FOR_RCT` |

## Locked evidence (do not re-litigate)

- J0 selection rate ≈ 0.37; useful among selected ≈ 0.64
- J0 dry match fraction ≈ **0.54** (fails pre-registered ≤ 0.50)
- J0 max runner share ≈ **0.96** (fails pre-registered ≤ 0.75)
- J1/J2 insufficient exposure
- F15 under identical joint gates: 0/68
- Criteria were not relaxed after results

## Interpretation carried forward

Viability is not only target geometry. It depends on **which player** receives the support role and on **simultaneous positioning** of the other attackers. Next offline track: `docs/game_analysis/coordinated_offensive_support_v1/` (roles, dynamic runner, coordinated pair, carrier fallback diagnosis). **Do not implement J0 in C++.**

## Non-goals of this closeout

- No C++ changes
- No matches
- No commit
- No confirmatory RCT freeze
