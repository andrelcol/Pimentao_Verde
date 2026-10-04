# V2.2.2 WorldModel Shadow Dump — Schema `v222_wm_shadow_v1`

Event-driven JSON lines in `support_analysis.jsonl` with `"type": "v222_worldmodel_shadow"`.

## Modes

| mode | When | Assignment |
|------|------|------------|
| `control_shadow` | V222=false, shadow flag=true, after ideal+primary reject | never created |
| `experiment_applied` | V222=true, shadow flag=true, at F15 evaluation | may be created |

## Neutrality fields (control_shadow)

- `decision.assignment_created` = false
- `decision.behavior_applied` = false
- `decision.hold_state_created` = false
- `decision.target_point_unchanged` = true
- `decision.movement_owner_unchanged` = true

## Acquisition marker

`p9_shadow_selectable` = (`carrier_unum == 9` && selected candidate exists)

## Parity source

Reconstruct F15 **only** from this dump (perceived WM). Do not use RCG ground truth for parity.
