# FEATURE_SCHEMA — OffensiveDataExtractor (production options)

`input_schema_version`: `ode_pass_prediction_yushan_w_fw_v1`

Source of options: `OffensiveDataExtractor::setOptions()` in `offensive_data_extractor.cpp`.

## Count

With production options, reconstructed header length = **463** (matches model input and `MatrixXd input(463,1)`).

## Order

1. **Ball** (`ball_pos=true`): `ball_pos_x, ball_pos_y, ball_pos_r, ball_pos_t` (4)
2. **Offside count** (`offside_count=true`): 1
3. **Teammates unum 1..11** (`sort_players3` fixed unum slots), each with (side options = TM where enabled):
   - `unum` (BOTH)
   - `body` (BOTH)
   - `pos_x, pos_y` (BOTH)
   - `pos_r, pos_t` (polarPos BOTH)
   - `kicker_x, kicker_y, kicker_r, kicker_t` (relativePos BOTH)
   - `in_offside` (TM)
   - `is_kicker` (TM)
   - `is_ghost` (TM)
   - open-angle pass block (11 floats, TM)
   - nearest opp dist/angle/diffbody (3 floats, TM)
   - `open_goal_angle` (TM)
4. **Opponents**: up to 15 slots, sorted by decreasing `pos.x` when `playerSortMode=X`, padded with nulls; OPP-enabled fields only (`unum`, `body`, `pos*`, `relativePos`).

`cycle`, `ball_vel`, `ball_kicker_pos`, player `type`/`vel`/`face`/counts history are **off** in production options.

## Normalization (`use_convertor=true`)

| Group | Transform |
|-------|-----------|
| x | `min(max((x+52.5)/105, 0), 1)` |
| y | `min(max((y+34)/68, 0), 1)` |
| dist | `dist/123` |
| dist_x / dist_y | `/105` / `/68` |
| angle | `(angle+180)/360` |
| ball speed | `/3` |
| ball vel x/y | `(v+3)/6` |
| player speed | `/1.5`; pvx/pvy `(v+1.5)/3` |
| unum | `/11` (via `convertor_unum`) |
| counts | via `convertor_counts` |
| invalid / null slot | sentinel **`-2.0`** (`invalid_data_`) |

## Invalid / ghost / unseen

- Missing teammate unum slot → `nullptr` → `add_null_player(-2.0, TM|OPP)` fills that slot’s features with `-2.0` (unum field gets the sentinel argument).
- Ghost: `is_ghost ∈ {0,1}` for teammates when present.
- Selection ignore list (separate from features): null / unum\<1 / invalid pos / self.

## LEFT/RIGHT

No dedicated mirror step in `OffensiveDataExtractor`. Features use WorldModel coordinates as presented. Half-time side change is whatever RCSS/WM already encodes.
