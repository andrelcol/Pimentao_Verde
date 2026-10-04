# Limiting Diagnostic Errata (K0 V2.1.2)

## Reinterpretation of prior full-shadow verdict

Previous full-match shadow extension remains valid for **decision and bit parity**, but **not** for limiting-opponent semantics:

```text
DECISION_AND_BIT_PARITY_VALIDATED
LIMITING_DIAGNOSTIC_SEMANTICS_INVALID
ACTUATION_NOT_AUTHORIZED
```

Parity 86/86 proved that runtime and replay reproduced the **same bits**, including the (incorrect) aggregate limiting fields. It did **not** prove that “limiting opponent” meant argmin of signed margin.

Historical JSON/Markdown under this directory are **preserved**. This errata does not overwrite them.

## Bug (confirmed independently on evidence pack)

Evidence pack:

```text
$HOME/Desktop/k0_v212_actuation_design_evidence_20260929.tar.xz
SHA256=9d96c0223f7d1d931baf0bec95e2587ae1d6e730476758b04a526c133124020d
```

Independent auditor (`signed_margin = lower_d2 - upper_threshold_d2`, argmin + ascending unum):

| Metric | Value |
|--------|------:|
| events | 86 |
| accepts / rejects | 84 / 2 |
| decision mismatches | 0 / 86 |
| limiting diagnostic mismatches (by unum) | 84 / 86 |

Reported limiting distribution (v1 logger):

```text
unum 1 = 84
unum 10 = 2
```

True limiting distribution:

```text
unum 6 = 28
unum 2 = 24
unum 5 = 13
unum 10 = 13
unum 8 = 8
```

True aggregate margins (86 events):

```text
min ≈ -9.53254
p10 ≈ 15.2147
median ≈ 33.48515
p90 ≈ 74.21785
max ≈ 161.508
nonpositive = 2
```

Example `k0v212-904-9-dir-90_r2.0_k0`:

```text
reported: limiting_unum=1, aggregate_margin≈1600.83
true:     limiting_unum=5, aggregate_margin≈40.4846
```

Decision SAFE was still correct because every evaluated opponent had positive margin.

## Root cause

Aggregate `limiting_opponent_unum` was selected by **worst `CertificateType` enum**, then lowest unum among ties. On SAFE accepts every opponent shares `CERTIFIED_SAFE_…`, so the lowest unum (typically 1) was reported.

## Corrected definition (v2)

```text
signed_margin_i = lower_d2_i - upper_threshold_d2_i
limiting = argmin(signed_margin_i), tie-break ascending unum
```

Aggregate margin fields must come from that opponent’s binary values (not rounded text).

Schema: `k0_v212_shadow_v2`. Legacy `k0_v212_shadow_v1` remains readable; its limiting fields on accepts are **not** semantically trustworthy.

## Actuation

Still **not** authorized. Physical actuation sanity requires a separate protocol after this diagnostic repair.
