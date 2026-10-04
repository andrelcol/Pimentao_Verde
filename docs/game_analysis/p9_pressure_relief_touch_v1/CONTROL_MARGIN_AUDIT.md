# CONTROL_MARGIN_AUDIT

**Status:** APPROVED — continue shadow implementation  
**Metric reported offline:** `median_kickable_margin_t1 = 0.044283958448998684 m`

## Definitions (required separation)

```text
raw_kickable_reserve =
    kickable_area - predicted_self_ball_distance_t1

net_control_reserve =
    raw_kickable_reserve - required_control_margin
```

Frozen constants (`OFFLINE_DESIGN_MANIFEST.json`):

| Symbol | Value |
|--------|------:|
| `kickable_area` | 1.085 m |
| `required_control_margin` (`CM_PROP_KICKABLE_15`) | 0.16275 m |

Eligibility constraint used offline:

```text
predicted_self_ball_distance_t1  <=  kickable_area - control_margin
⇔  net_control_reserve  >=  0
```

## What was the reported 0.044 m?

In `script/pressure_relief_touch_offline.py`, the field stored as `kickable_margin_t1` was computed as:

```text
kickable_area - control_margin - self_ball_dist_t1
```

That expression is exactly **`net_control_reserve`**.

Cross-check on the 29 frozen eligible events:

| Quantity | Median | Min |
|----------|-------:|----:|
| `predicted_self_ball_distance_t1` | 0.877966 | — |
| `raw_kickable_reserve` | 0.207034 | 0.162753 |
| **`net_control_reserve` (reported “kickable margin”)** | **0.044284** | **≈ 2.7e-6** |

Identity check: for every eligible event,  
`stored kickable_margin_t1 == net_control_reserve` (bit-level within float construction).

## Classification

**Answer: B — `net_control_reserve` after reserving `control_margin`.**

Not A (`raw_kickable_reserve`); raw median would be ≈ 0.207 m.

## Gate rules applied

| Rule | Result |
|------|--------|
| Interpretation is B | Yes |
| All eligible have `net_control_reserve >= 0` | Yes (min ≈ 2.7e-6) |
| Reduce `control_margin` | **Forbidden / not done** |
| Drop adverse states to keep n=29 | **Forbidden / not done** |
| Verdict `K0_CONTROL_MARGIN_MISINTERPRETED` | **Does not fire** |

## Shadow / C++ reporting requirement

Future K0 shadow events and the pure evaluator **must emit both**:

- `raw_kickable_reserve`
- `required_control_margin`
- `net_control_reserve`

Do not rename historical offline field `kickable_margin_t1`; treat it as an alias of `net_control_reserve` when comparing to frozen `OFFLINE_RESULTS.json`.

## Decision

**Continue** to ETAPA 1+ (integrity hashes → C++ shadow evaluator).
