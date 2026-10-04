# Trig Interval Certification Audit (K0 V2.1)

**Verdict:** `K0_V2_1_TRIG_INTERVAL_NOT_CERTIFIED`  
**Code:** `src/debug/p9_pressure_relief_touch_k0_v21_gate.cpp` → `cosSinInterval`  
**Fixtures:** `TRIG_INTERVAL_FIXTURES.json`  
**Algorithm/thresholds unchanged** (no V2.1.1 implemented in this task).

## Method actually used

```text
for θ in {uniform samples of [θ_lo, θ_hi]} ∪ {k·90° inside interval}:
    rad ← θ · π / 180   // double multiply
    c,s ← std::cos(rad), std::sin(rad)
hull ← [min,max] of samples
interval ← nextafter-outward(hull) ∩ [-1,1]
if span ≥ 360° → return [-1,1]×[-1,1]
```

Then body-relative maps use these intervals with outward `nextafter` on `+`/`*`.

## Answers to audit questions

| # | Question | Answer |
|---|----------|--------|
| 1 | Certified interval library? | **No.** Hand-rolled intervals; trig via libm samples. |
| 2 | Only `nextafter` on `std::sin`/`std::cos`? | **Yes** (plus grid sampling and 90° critical injection). |
| 3 | Known max error for libm/toolchain consumed? | **No.** C++ does not require correctly rounded `sin`/`cos`. No documented error bound is applied in the gate. |
| 4 | Is one `nextafter` enough under such a guarantee? | **N/A / No** — there is no formal guarantee in use; one ulp is not a certificate. |
| 5 | Extremes π/2, π, 3π/2 and ±π wrap? | Full ±180° sweep forces `[-1,1]`. Other intervals inject 90° multiples, but evaluation at those degrees uses inexact `deg→rad` and non-certified libm, so enclosure of mathematical extrema is **not certified**. |

## Why this is not a continuous upper bound certificate

1. **Sampling** of a transcendental on a continuum is a lower approximation of the true range unless every critical point is evaluated in exact arithmetic.
2. **Degree→radian** (`θ * M_PI / 180`) is not exact; `cos(90°·π/180)` in double is not `cos(π/2)=0` (see fixture `deg_to_rad_90`).
3. **`std::sin` / `std::cos`** are not specified as correctly rounded; padding by one `nextafter` does not follow from the language standard.
4. Therefore C2/C3 **accept** paths that rely on these intervals are **not** formally fail-closed w.r.t. continuous trigonometry.

Note: C1 outer-radius accepts do not use this trig path. The certification hole is specifically the **interval / BnB accept** path (`CERTIFIED_SAFE_INTERVAL`) and any reject/accept classification that depends on trig-bounded `upper_p`.

## Fixtures (summary)

See `TRIG_INTERVAL_FIXTURES.json`:

- intervals containing 0°, 90°, 180°, 270°;
- wrap `[-180,180]` → unit box;
- narrow intervals;
- deg→rad non-exactness at 90°;
- coarse-grid miss illustration without critical injection;
- LEFT/RIGHT point bodies;
- search vs dense mpmath (method remains non-certified even if empirical under-coverage is rare).

## Allowed next steps (not this task)

Without changing frozen V2.1 protocol in place, a **new** protocol revision (e.g. V2.1.1) could:

1. Use a **certified interval library** (e.g. MPFI / CR-LIBM / filib) for `sin`/`cos` with directed rounding; or
2. Adopt a **conservative C2 policy**: never return `CERTIFIED_SAFE_INTERVAL` (only C1 outer accept, else reject / unresolved) until trig is certified; or
3. Replace sampling with an **analytical** range of `sin`/`cos` on degree intervals using exact critical-point logic in a verified model.

Any of these requires new pre-count hashes and offline rerun — **not** implemented here.

## Gate action

- **Stop** full prospective / actuation authorization path.
- Prior `K0_V2_1_SHADOW_VALIDATED` artifact retained but reclassified in
  `SHADOW_EVIDENCE_COMPLETION_ADDENDUM.md` as
  `IMPLEMENTATION_AND_STRUCTURAL_SHADOW_VALIDATED` +
  `PROSPECTIVE_FULL_PARITY_PENDING`, now further blocked by trig certification.
- No K0 apply, no PRE_EXPERIMENT/RCT, no algorithm edit, no commit.
