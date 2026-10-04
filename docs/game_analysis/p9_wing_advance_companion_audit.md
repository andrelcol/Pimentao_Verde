# P9WingAdvanceCompanionAudit

Offline diagnostic. **Does not change runtime behavior.**

## Purpose

Pause the p9→u10 preference line and map **collective accompaniment** when p9 advances on the offensive wing (35–60 m, kickable, wing possession). Identify who should be the primary support player (u7/u8/u10/u11) based on logged geometry, movement, and pass-generation outcomes.

## Base event

- `PlayOn`
- `offensive_support_snapshot` with `ball_carrier_unum=9`, `kickable_by_us=true`
- p9 wing lane, `35 < dist_to_goal <= 60`
- `chain_action_candidates` selected action ∈ {dribble, hold, pass} and **not** shoot
- Selected keeps ball in wing trap geometry (dribble/hold wing, or lateral wing pass)

## Data sources

| Log | Use |
|-----|-----|
| `offensive_support_snapshot` | Mate positions, lanes, mark, forward_support_option |
| `offensive_progression_snapshot` | Pressure, follow-up possession |
| `chain_action_candidates` | p9 selected action, pass candidates per receiver |
| `wing_support_pass_target_audit` | generated/safe per receiver, reject hints |
| `p9_presupport_u10_*` | u10 movement target, skip_reason (support_sufficient, etc.) |
| `p9_to_u10_escape_chain_score_audit` | u10 safe pass score gap (when present) |
| `cycle_snapshot` | Ball follow-up coarse state |
| `player_09_shoot.jsonl` | Exclude terminal shoot windows |

## Support quality proxies

Per mate (u7/u8/u10/u11):

- **central_support** — half_space/center, mark ok, within 15 m
- **forward_support** — ahead of p9, forward_support_option in snap
- **safe_pass_support** — in chain as safe pass OR snap forward_support_option
- **escape_support** — half_space/center + safe + not behind
- **trailer_support** — behind p9, central, safe backward option
- **opposite_support** — opposite wing half-space
- **visual_support_but_not_passable** — nearby but not in chain / not safe

## Event classification

- `p9_supported_effectively`
- `p9_has_visual_but_not_passable_support`
- `p9_isolated`
- `p9_with_only_lateral_support`
- `p9_with_trailer_support`
- `p9_under_pressure_no_escape`
- `formation_lag`
- `support_blocked_by_gate`
- `support_generated_but_not_selected`
- `support_physically_bad`

## Output

`script/analyze_p9_wing_advance_companion_audit.py` — report sections A–K + recommendation.
