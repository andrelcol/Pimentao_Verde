# P9U10PhysicalFeasibleSlotSweepDryRun

Offline-only diagnostic. **Does not change runtime behavior.**

## Purpose

Pause `UseP9U10WingEscapePreference` and search for a u10 pre-support slot `(dx, inward)` that simultaneously:

1. Yields p9→u10 pass candidates (generated / chain-visible)
2. Passes strict/safe proxies
3. Is not backward / excessively lateral
4. Passes physical gate proxies (ball toward target, receiver cycle, pressure)
5. Exits wing trap geometry without requiring cap>6

## Slot geometry (matches `computePreSupportU10Target`)

```
x = p9.x + dx
y = inwardY(p9.y, inward)   # move |y| toward 0 by inward meters
clamp field; extra inward if |y|>18; cap |y| at 14 if still >17
```

## Virtual pass target

When a logged `best_generated_pass` exists, preserve lead offset from u10→target and apply at virtual slot:

```
pass_target = slot + (logged_target - logged_u10)
```

Otherwise `pass_target = slot`.

## Physical gate proxies (mirror preference gates)

| Gate | Proxy |
|------|--------|
| backward | `target.x < ball.x` or `target.x < p9.x` or `pass_dx < MinForwardDx` |
| ball_toward_target | decaying straight-line ball sim; require +1 or +2 closer |
| smart_kick | `one_step_feasible`: distance/angle heuristic |
| receiver_cycle | logged `normalized_intercept_margin` / generator step ≤ 6 |
| carrier_pressure | nearest opponent to p9 < 5m |

## Evaluation windows

Logged moments with:

- p9 wing offensive band (35–60m to goal)
- u10 present in `wing_support_pass_target_audit` or `p9_to_u10_escape_chain_score_audit`
- presupport active or isolation / wing-trap selected context when available

## Slot families

- **A** aligned escape: dx∈{0,1}, inward∈{6,8,10}
- **B** forward-safe: dx∈{1,2,3}, inward∈{5,6,7,8}
- **C** shallow half-space: dx∈{2,3,4}, inward∈{4,5,6}
- **D** old forward: dx=3, inward∈{9,10,11}
- **E** physical-first: dx∈{2,3,4,5}, inward∈{3,4,5}
- **F** empirical: derived from generated+safe+physical-pass windows

## Output

`script/analyze_p9_u10_physical_feasible_slot_sweep.py` — ranking by physical_gate_pass, combined score, and comparison vs dx=0/in8 and dx=3/in11.
