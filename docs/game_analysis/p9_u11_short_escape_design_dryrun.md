# P9U11ShortEscapeDesignDryRun

Offline design dry-run. **Does not change runtime behavior.**

## Purpose

After `P9WingAdvanceCompanionAudit` identified u11 as the best immediate support candidate (78% near p9, highest pass_generated/safe), evaluate whether **virtual repositioning slots** can turn u11 into a short escape / passable outlet when p9 advances on the offensive wing — without preference, scoring, or pass-generator changes.

## Base event

Same as wing advance audit, restricted to problematic contexts:

- `PlayOn`, p9 kickable carrier on wing, `35 < dist_to_goal <= 60`
- p9 action ∈ {dribble, hold, lateral wing pass} — no terminal shoot
- Event class ∈:
  - `p9_has_visual_but_not_passable_support`
  - `p9_under_pressure_no_escape`
  - `p9_with_only_lateral_support`
  - `support_generated_but_not_selected`
  - trap/stagnant imminent (`followup[+3].trap` or `followup[+3].stagnant`)

## Virtual slot families (u11)

| Family | Description | Parameters |
|--------|-------------|------------|
| A | short inside escape | dx ∈ {-1,0,+1}, inward ∈ {4,6,8} |
| B | aligned half-space | dx ∈ {0,+1,+2}, inward ∈ {6,8,10} |
| C | slight-forward escape | dx ∈ {+2,+3}, inward ∈ {4,6,8} |
| D | unmark-away-from-opponent | from current u11: 3–6 m inward, avoid opp, dist p9 8–16 m |
| E | conservative current-adjust | if u11 near: small inward shift to half_space, no wing overlap |

## u10 baselines (historical only)

- dx=0/in8, dx=+3/in5, dx=+4/in3 — same geometry engine, receiver u10.

## Proxies (offline)

| Metric | Proxy |
|--------|-------|
| generated_like | match to logged u11 gen target + chain presence |
| safe_proxy | strict geometry + mark + logged safe flag |
| physical_gate | forward pass, ball toward +1/+2, angle, recv cycle, no carrier pressure |
| score_gap | chain pass_score vs selected; cap5/6/7 diagnostic only |
| trap help | slot reduces abs_y + forward x vs current u11 |

## Output

`script/analyze_p9_u11_short_escape_design_dryrun.py` — sections A–L + recommendation.

## Constraints

- No runtime changes, no A/B, no preference/scoring, no pass generator edits.
- Experimental flags remain false.
