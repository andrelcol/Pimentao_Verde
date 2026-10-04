# V222 Mechanism Analysis (Offline)

**Primary confirmatory result:** unchanged ITT (`REAL_OPTION_PERSISTED_GE_2`) — see `V222_DECISION_RECORD.md` / `FINAL_REPORT.md`.  
**All intermediate comparisons below:** **EXPLORATORY** / descriptive unless labeled otherwise.  
**Dominant diagnosis:** `TARGET_GEOMETRY_BOTTLENECK`  
**No new matches. No C++/F15/settings changes. Dataset must not “confirm” new thresholds.**

---

## 1. Confirmatory reproduction (Etapa 1)

Recomputed from frozen ledger + archive (exact floats):

| Item | Value |
|---|---|
| Trials | 69 (T=34, C=35) |
| Observable | T=32, C=34 |
| Success | T=9 / C=12 |
| RD | −0.07169117647058826 |
| Wald 95% CI | [−0.2954577100410424, 0.15207535709986583] |
| CI upper − 0.15 MDE | **+0.002075…** → rounded “+0.15” is **not** exact equality to MDE |
| Permutation p | ≈0.605 (5000 shuffles, seed 20260928) |
| Parity / contamination / washout | OK / 0 / 0 |
| Missing | trial 18 `no_dir`; trials 5 & 51 `H_NOT_OBSERVABLE` |

---

## 2. Causal funnel by arm (EXPLORATORY intermediates)

Denominators: SELECTED/H use enrolled-with-archive; APPROACHED→… use observable primaries.

| estágio | T n/N | C n/N | RD exploratória | observação |
|---|---:|---:|---:|---|
| SELECTED | 33/33 | 35/35 | 0 | trial 18 excluded (no archive) |
| APPROACHED (min dist≤5) | 23/32 | 11/34 | +0.395 | T closes more often — still exploratory |
| REACHED (≤3 m) | 10/32 | 5/34 | +0.165 | minority of trials |
| REAL_OPTION (lifetime≥1) | 10/32 | 14/34 | −0.099 | C forms ephemeral options more |
| **REAL_OPTION_PERSISTED_GE_2 (primary)** | **9/32** | **12/34** | **−0.072** | **confirmatory** |
| PASS_TO_RUNNER | 3/32 | 4/34 | −0.024 | rare |
| USED_AND_PROGRESSED | 1/32 | 2/34 | −0.028 | rare |
| POSSESSION_ENDED_EARLY | 7/32 | 9/34 | −0.046 | secondary mass |
| H_NOT_OBSERVABLE | 1/33 | 1/35 | ~0 | plus trial 18 missing archive |

**Interpretation:** Treatment increases approach/reach rates in this sample, but **does not** improve the confirmatory persist-≥2 option rate. The leak is upstream of “P9 forgot to pass.”

---

## 3. First-bottleneck decomposition (EXPLORATORY)

Observable + missing trials classified into a single first bottleneck (A–H / SUCCESS / geometry).  
Counts (both arms, non-SUCCESS): `A_TARGET_GEOM=29`, `G=16`, `C=11`, `E=3`, `H=3`, `D=2`, `F=2`.

**Treated observable failures only (confirms plurality):**

| Class (frozen simulator) | n |
|---|---:|
| **A_TARGET_NOT_USEFUL** | **21** |
| G_POSSESSION_ENDED_BEFORE_EFFECT | 7 |
| D_OPTION_AVAILABLE_NOT_USED | 1 |
| E_OPTION_USED_NO_PROGRESSION | 1 |
| C_OPTION_TOO_SHORT | 1 |

Share of treated failures in `A_TARGET_NOT_USEFUL`: **21/31 ≈ 67.7%** (≥40% dominance bar).

Full rows: `trial_failure_classes.json`.

---

## 4. Target geometry (EXPLORATORY)

At enrollment, “valid under F15/V222 constraints” ≠ useful:

- Large majority of treated failures fail the frozen geometric usefulness predicate at index (`useful_any` false): blocked lane, offside, or non-progressing geometry.
- Among treated observables, reach and primary remain low even when runners later approach (funnel).
- Separation recorded in `mechanism_summary.json` → `geometry`: fractions useful/forward, mean distances, clearance.

**Do not** treat constraint-satisfaction as product value.

---

## 5. Runner movement (EXPLORATORY)

On treatment observables:

- Approach rate high relative to control (+0.40 exploratory RD).
- Among **useful** targets only, arrival/primary still limited — but the **denominator of useful targets is the scarce resource**.
- Therefore: failure mode is **not** primarily “runner never moves”; it is **moving toward targets that were not useful when selected**.
- No recommendation to lengthen hold solely to raise arrival without a usefulness filter.

---

## 6. P9 pass decision (EXPLORATORY; stage-rare)

Only **9** treated trials reach `REAL_OPTION_PERSISTED_GE_2`. Of those, pass-to-runner is uncommon (single-digit).  
**Cannot** attribute the confirmatory null to P9 decision quality: almost no mass reaches that stage.

---

## 7. P9 dribble / progression (EXPLORATORY, match subsample)

Independent RCG possess-segments on sampled blocks (`p9_possession_analysis.json`):

- Loss-class labels are heuristic (`dribble_vs_defensive_overload_or_no_support`, `advance_without_support`, `lost_with_support_present`, etc.).
- **Not causal.** Used only to ask whether the *next* build should bias toward carrier skills vs off-ball support. Given V222’s failure mode is target usefulness, next work should still start with **off-ball target quality**, not a P9 dribble stack rewrite.

---

## 8. Collective advance (EXPLORATORY descriptive)

### ERRATA (team-advance wording)

Confirmed values in `team_advance_analysis.json` (unchanged data):

| Metric | Value |
|---|---:|
| `mean_ahead_success` | ≈ **0.5608** |
| `mean_ahead_lost` | ≈ **1.5073** |
| `mean_pressure_success` | ≈ **6.566** |
| `mean_pressure_lost` | ≈ **2.344** |

**Correction:** natural-success segments in this subsample had *fewer* mean teammates ahead of the ball than lost segments (0.56 vs 1.51). They also had *larger* `mean_pressure`, and in this pipeline `pressure` is **distance to the nearest opponent** — so a larger value means **less** pressure, not more.

Therefore the earlier claim that successes showed “more players ahead and lower pressure” was **wrong**. Correct descriptive reading: successes co-occurred with **more space around P9** (larger nearest-opponent distance) and **not** with denser occupation ahead of the ball.

This errata is exploratory/descriptive only and **does not** change `TARGET_GEOMETRY_BOTTLENECK`.

---

## 9. Representative cases

Deterministic sets (3 each): best/worst treatment; control success; control no-option.  
Figures under `figures/` (`treat_best_*`, `treat_worst_*`, `control_success_*`, `control_no_option_*`) at enrollment / best approach / late window.

---

## 10. Single next bottleneck

### Verdict: `TARGET_GEOMETRY_BOTTLENECK`

| Question | Answer |
|---|---|
| Change | Target **utility gate / selector** (filter or replace geometries that fail frozen usefulness at enrollment) |
| Keep frozen | Runner actuation stack, washout=15, outcome window=15, primary `REAL_OPTION_PERSISTED_GE_2`, possession randomization infra |
| Primary metric | Same confirmatory primary |
| Experimental unit | Possession enrollment (reuse protocol pattern) |
| Causal test | New prospective RCT: new `run_id`, new plan sequence, new archive; arms = new-gate vs shadow/control |
| Defensive risk to monitor | Over-filtering → enrollment starvation; offside/lane aggressiveness; turnover rate under pressure |

**Not chosen:** runner actuation (approach already higher under T), P9 pass decision (stage too rare), pure possession-length extension, collective advance as the *first* lever.

---

## 11. Dataset reuse policy

- This archive: **diagnosis + design only**.
- New thresholds / gates **must not** be tuned and “confirmed” on these trials.
- New algorithm → new pre-experiment manifesto + independent prospective acquire.
- Randomization machinery may be reused with **new** plan, seed record, run_id, and archive.

---

## Outputs

- `V222_DECISION_RECORD.md`
- `MECHANISM_ANALYSIS.md` (this file)
- `mechanism_summary.json`
- `trial_failure_classes.json`
- `p9_possession_analysis.json`
- `team_advance_analysis.json`
- `figures/*.png`
- Analyzer script (read-only consumer): `script/analyze_v222_possession_randomized_mechanisms.py`
