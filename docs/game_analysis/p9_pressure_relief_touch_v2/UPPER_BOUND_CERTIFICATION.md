# K0 V2 — Upper Bound Certification

**Date:** 2026-09-29  
**Protocol under audit:** `COLLISION_GATE_PROTOCOL_V2_DRAFT.json` / `script/k0_v2_collision_gate_offline.py::upper_bound_threat`  
**Verdict:** `K0_V2_UPPER_BOUND_NOT_CERTIFIED`

## What the frozen protocol computes

```text
upper_bound := max nominal_tackle_probability over
  position ∈ {center} ∪ {8 equally spaced points on uncertainty circle}
  body     ∈ reported_body ± [0..body_hw] stepped by 5°
             (or full −180..180 / 5° when stale/ghost)
```

The protocol **names** this quantity `upper_bound_tackle_probability` and rejects when it exceeds `1e-15`.

## Mathematical status

The intended uncertainty set is continuous:

- position disk of radius `pos_radius_m`;
- body angle interval of half-width `body_halfwidth_deg` (or full circle).

Let \(f(p,\theta)\) be tackle success probability. The quantity needed for a sound reject/accept gate is

\[
U = \sup_{(p,\theta)\in\mathcal{U}} f(p,\theta).
\]

The implemented value is

\[
\tilde U = \max_{(p,\theta)\in S} f(p,\theta), \quad S\subset\mathcal{U}\ \text{finite}.
\]

Always \(\tilde U \le U\). Therefore \(\tilde U\) is a **lower approximation of the continuous maximum**, not a certified upper bound on \(U\).

Rejecting when \(\tilde U > \varepsilon\) is still safe (sound reject).  
**Accepting when \(\tilde U \le \varepsilon\) is not safe** — it can false-accept states with \(U > \varepsilon\).

## Audit answers

| # | Question | Answer |
|---|----------|--------|
| 1 | Continuous or discrete? | Specified continuous; computed discrete. |
| 2 | Sampled max vs upper bound? | Sampled max is a lower approx of the continuous max. |
| 3 | Center / interior / boundary? | Center + 8 **boundary** points only; no interior cover. |
| 4 | Ball inside disk → p≈1? | Not guaranteed. Boundary can overshoot into the back half (`tackle_back_dist=0` ⇒ fault); interior optima are missed. |
| 5 | Can 5° miss a threat? | **Yes.** Fixture `angular_maximum_exactly_between_5deg_samples`: continuous \(p>10^{-15}\), all 5° samples \(p=0\). |
| 6 | False-accept guarantee near fail=1? | **None.** |

## Fixtures (see `UPPER_BOUND_CERTIFICATION_FIXTURES.json`)

Critical counterexamples:

1. **Angular gap / false accept** — ball `(1.75, 1.25)`, full 5° sweep → sampled `0`; fine body search → \(p\approx 1.3\cdot10^{-3}\).
2. **Ball inside disk** — continuous disk proxy max `1.0`; discrete under-estimates.
3. **Interior optimum** — boundary sample overshoots past the ball into back region (`p=0`); interior just behind ball reaches `p=1`.
4. **Uncertainty radius > ball–opp distance** — same interior/near-coincident issue.
5. Boundary inside/outside, exponents `{1,2,6,12}`, `tackle_back_dist` 0 vs 0.5 — parametric coverage only; they do not rescue the bound.

## What is *not* acceptable (and was not done)

- Increasing sample count and still calling the result a certified upper bound.
- Choosing angular step from datasets.
- Keeping the name `upper_bound` for `sampled_max`.

## Acceptable paths for a certified continuous bound (V2.1)

Any one of:

- interval arithmetic on \((p,\theta)\mapsto f\);
- analytical conservative maximization over the disk×angle set;
- branch-and-bound with a certified error tolerance \(\le\varepsilon\);
- cell discretization with a derived per-cell analytical bound.

## Decision

- **Preserve** the offline V2 protocol and its `K0_V2_COLLISION_GATE_FEASIBLE` decision record as historical offline work.
- **Do not** integrate the V2 gate into production C++ under the current bound.
- **Open** offline proposal **V2.1** with a certified continuous bound, new hash/version, and mandatory offline/fixture rerun before any C++ shadow work.

**Implementation gate for this task:** STOP. No C++ evaluator, no flags, no smoke.
