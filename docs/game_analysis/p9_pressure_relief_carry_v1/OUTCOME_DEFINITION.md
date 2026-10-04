# Outcome definitions — PRESSURE_RELIEF_CARRY

**Status:** frozen for future RCT architecture; not used to retune offline geometry.  
**Chosen primary:** `RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS`

## Primary

### RETAINED_POSSESSION_WITH_NONNEGATIVE_PROGRESS

| Field | Definition |
|-------|------------|
| Window | Cycles `[t0, t0+10]` where `t0` = treatment decision cycle |
| Success | Team retains possession through window **and** net ball/carrier progress in attack +x ≥ **0.0 m** |
| Fail — opponent possession | Opponent kickable or clear opponent control inside window |
| Fail — tackle | Tackle suffered on P9 (or ball stripped) inside window |
| Fail — ball out | Ball leaves pitch inside window |
| Fail — regression | Net progress_x < **−1.5 m** (tolerated regression limit) even if possession held |
| Censoring | Restart / time_over / half_end before window end → censored (exclude from primary risk set) |
| Missing | Incomplete WM / log gap → exclude from primary |
| Anti-gaming | Pure lateral motion with \|progress_x\| < 0.5 over window does **not** count as success even if possession held |

### Rejected alternative (not chosen)

`RETAINED_AND_CREATED_OPTION_WITHIN_WINDOW` — requires a subsequent safe pass/shoot option. Deferred: harder to measure cleanly in first RCT; correlated with secondary “option created.”

## Safety outcomes (always reported)

- Turnover within 3 / 5 / 10 cycles  
- Tackle suffered  
- Interception  
- Ball out  
- Regression > 3.0 m  
- Sideline approach (margin < 1.5 m)  
- Kickability loss while intending carry  
- Stamina drop beyond team baseline  
- Possession lost in vulnerable own half  
- Counter-attack after loss within 10 cycles  

## Secondary outcomes

- Progress in x  
- Pressure reduced (nearest opponent distance gain)  
- Time to next pass  
- Safe option created  
- Shoot created  
- Possession duration  
- Teammates ahead of ball  
- C3 `OUTLET_AVAILABLE` appearing later in same possession  

## Exploratory-only (offline V2 archive)

Archive lacks `player_decision.jsonl`. Historical “what P9 actually did” is **not** observed; exploratory labels mark projected carry kind / pressure Δ only and must not retune gates.
