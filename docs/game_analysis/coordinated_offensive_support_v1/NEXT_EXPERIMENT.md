# Next experiment — coordinated offensive support / carrier hybrid

**Offline verdict:** `SUPPORT_AND_CARRIER_HYBRID_REQUIRED`  
**Single next component to implement (when authorized):** `C3_SUPPORT_OR_CARRIER_FALLBACK`  
**This file does not authorize C++ work or matches.** No confirmatory RCT manifesto is frozen here.

## Component definition

1. **Support path (first):** dynamic best OUTLET among {10,11} (C0 core); optional static/coordinated STRETCH only if it passes frozen hard gates and compute budget after a v2 budget trim.  
2. **Else:** emit shadow-only `NO_SUPPORT_REGION` (no P9 mutation in the first slice).  
3. **Follow-on slice:** P9 carrier policy driven by that signal (`SHIELD_AND_WAIT` / `LATERAL_ESCAPE` / `SAFE_BACK_PASS` / `CONTROLLED_DRIBBLE`), with support/F15/V222 remaining disabled except diagnostic shadow.

Do **not** implement J0. Do **not** relax useful/defense bars post-hoc; redesign them under a new versioned freeze if needed.

## RCT prerequisites (all required before freeze)

1. Full WorldModel dump (complete perceived opponents + confidence/age)  
2. Runtime/offline decision parity = 100% on dumps (not RCG proxy)  
3. Exposure smoke under production perception  
4. Defensive-transition bars passing (open corridor currently fails offline)  
5. Compute budget within cycle (C2/C3 p90 currently > 1200 µs offline)  
6. New `run_id` / seed / randomization plan / archive — never reuse V222 ledger  

## Proposed future experiment shape (not frozen)

| Field | Support-capable arm | Residual carrier arm |
|-------|---------------------|----------------------|
| Randomization | possession | possession |
| Treatment | apply C3 support structure when non-empty | apply P9 fallback when `NO_SUPPORT_REGION` |
| Control | shadow same decision | shadow same decision |
| Primary (candidate) | `SAFE_OUTLET_PERSISTED_GE_2` if outlet-centric; else keep `REAL_OPTION_PERSISTED_GE_2` only if semantically identical | retention + progression **without** increased turnovers |
| P9 | frozen while validating support-only enrollments | only then enable fallback policy |
| F15 / V222 | false | false |

## Explicit non-goals now

- No C++  
- No matches  
- No final RCT manifesto  
- No expansion of eligible set to all players (7/8 only via future v2 freeze if audited)  
- No use of future outcomes as runtime inputs  
