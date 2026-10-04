# K0 V2.1.1 Decision Record

**Verdict:** `K0_V2_1_1_CONSERVATIVE_GATE_FEASIBLE`

**Name:** `K0_V2_1_1_ORIENTATION_INDEPENDENT_OUTER_ENVELOPE`

**Production-ready:** false (offline specification + evaluation only)

## Immutable history (preserved)

| Line | Status | Must remain intact |
|------|--------|--------------------|
| V1 | `K0_PHYSICS_PREDICTION_FAILED` | yes |
| V2 | sampled_max not a certified upper bound | yes |
| V2.1 | offline FEASIBLE; blocked by `K0_V2_1_TRIG_INTERVAL_NOT_CERTIFIED` | yes |
| V2.1.1 | this record | — |

No V1/V2/V2.1 artifacts were modified. No player C++ integration, no new flags, no matches, no shadow/apply, no PRE_EXPERIMENT/RCT, no commit.

## Motivation (closed)

- V2 `sampled_max` was not an upper bound.
- V2.1 interval/BnB depends on uncertified `sin`/`cos`.
- Path C1 outer-radius is orientation-independent; all 29 historical V2.1 accepts used C1.
- No practical justification to introduce MPFI/CR-LIBM only to recover near-tackle accepts.

## Gate semantics

| Outcome | Code |
|---------|------|
| SAFE_ACCEPT | `CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE` |
| REJECT | `WITHIN_CONSERVATIVE_TACKLE_ENVELOPE` / `INVALID_SERVER_PARAMS` / `INVALID_OPPONENT_STATE` / `NUMERIC_CERTIFICATION_FAILED` |

Not used as decision criteria: `CERTIFIED_SAFE_INTERVAL`, `NOMINAL_TACKLE_THREAT`, `UNCERTAINTY_TACKLE_THREAT`, `sampled_max`, body-angle sweep, C2/C3.

Decision path: no trig, pow, hypot, sqrt, sampling, continuous optimization, or branch-and-bound.

## Bound

\[
R_{\mathrm{conservative}}=L_{\max}+W,\quad L_{\max}=\max(\texttt{tackle\_dist},\texttt{tackle\_back\_dist})
\]

SAFE iff certified \(\underline{d^{2}}>\overline{T^{2}}\) with \(T=\mathrm{up}(R_{\mathrm{conservative}}+r+m)\), \(m=10^{-12}\), \(r\) from frozen pos-count policy (ghost ×2). Body angle unused. See `CONSERVATIVE_BOUND_PROOF.md`, `NUMERIC_ROUNDING_AUDIT.md`.

Live ServerParam validation only (no hardcode of 2.0/0.0/1.25/6 as the sole source of truth). Provenance: rcssserver 19.0.0, source `ce870013f2c6`, audited binary SHA `e80ceab4…` OK.

## Funnel (offline)

| Stage | N |
|-------|--:|
| NO_SUPPORT | 47 |
| structural prefilter | 41 |
| K0 V1 eligible | 29 |
| K0 V2.1.1 eligible | **23** |
| rejected among V1 | 6 (all `WITHIN_CONSERVATIVE_TACKLE_ENVELOPE`) |
| dry rate (structural) | 0.439 (≤ 0.60) |
| selection rate of V1 | 0.793 |

Class mix (eligible): CONTROLLED_DRIBBLE 15, LATERAL_ESCAPE 8.

vs V2.1: V2.1 accepted all 29 via C1; V2.1.1 rejects 6 more under the larger \(L+W\) (+ double-conservative \(r\)). Exposure not recovered by shrinking the envelope.

## Safety / bars

| Bar | Result |
|-----|--------|
| FIXTURES_OK | yes (39 checks) |
| false accepts | 0 |
| event 1218 WM | `WITHIN_CONSERVATIVE_TACKLE_ENVELOPE` |
| NO_SUPPORT ≥ 30 | 47 |
| eligible ≥ 12 | 23 |
| dry rate ≤ 0.60 | 0.439 |
| live params / provenance | OK |
| zero decision transcendentals | OK (Python certify + C++ object `nm` audit) |
| precount hashes intact | yes |

Actuation V1 (11): would_reject=2, would_accept=9 (1218 among rejects).

## Compute

Isolated binary `tools/k0_v211_conservative_gate/k0_v211_gate` (not linked into player):

- `-O3 -ffp-contract=off`, no fast-math
- combined p99 ≪ 400 µs (see `COMPUTE_BUDGET.json`)

## Approval checklist

- [x] Derivation documented
- [x] No trig/transcendental in decision
- [x] Fixtures OK
- [x] false accepts = 0
- [x] Event 1218 rejected by envelope (not by tackle probability)
- [x] Exposure sufficient
- [x] Compute approved
- [x] Precount hashes preserved

## Explicit non-actions

- No C++ integrated into the player
- No new flags; existing apply/shadow flags remain false
- No partida / shadow / apply / PRE_EXPERIMENT / RCT
- Global server / C3 / F15 / V222 apply untouched
- No git commit
