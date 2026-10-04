# K0 V2.1.2 Actuation Sanity Report

**Verdict:** `K0_V2_1_2_ACTUATION_SANITY_VALIDATED`

**Mechanical actuation validated:** YES
**Behavioral/tactical effect established:** NO
**RCT authorized:** NO
**Feature default:** remains `false`

## Protocol

`ACTUATION_PROTOCOL.json` SHA256=`25d9f5deb591571e1b7495cac3fd4e699f91f703162a8e599dcc393ff36f5baa` (unchanged)

## Command / archives

```text
python3 script/k0_v212_actuation_sanity_run.py
runtime: /tmp/pv_debug/batch_runs/k0_v212_actuation_sanity_20261003_185413
persist: /home/andrelcol/Desktop/pv_debug_archives/k0_v212_actuation_sanity_20261003_185413
ports: 47000, 47020, 47040
```

## Disk

| Phase | GiB |
|-------|----:|
| before recovery | 4.745 |
| after recovery | 13.898 |
| min during matches | 12.545 |
| final | 13.544 |

Removed SAFE `/tmp/pv_parallel_{opponent,runtime,debug}`; kept `/tmp/pv_parallel_logs` (unique RCG/RCL).

## Matches

| # | port | Rinobot-HELIOS | lifecycle | applied |
|---|-----:|----------------|-----------|--------:|
| 1 | 47000 | 0-0 | VALID | 9 |
| 2 | 47020 | 0-1 | VALID | 11 |
| 3 | 47040 | 0-1 | VALID | 5 |

W-D-L (informative only): **0-1-2**

## Mechanical exposure

- applied: 25
- observable: 25
- not observable: 0
- classes (obs): {'CONTROLLED_DRIBBLE': 7, 'LATERAL_ESCAPE': 18}
- physics fails: 0
- ball_err_wm max: 0.2767 (tol 0.35)
- ball_err_rcg max: 0.2308 (tol 0.25)
- P9 kickable t+1: 25/25
- opp kickable t+1: 0
- intentions: 0
- repeat episodes: 0
- reject acted: 0
- valid matches: 3

## Verdict rationale

All counted applies executed `Body_KickOneStep` successfully once per episode, with RCL kick, no SoccerIntention, normal tree at t+1, ball in field, P9 kickable and no opponent kickable at t+1, and physics errors within frozen V1 tolerances. Gate/diagnostic semantics unchanged; 1218 remains REJECT.

This validates mechanical actuation only. It does **not** authorize RCT, default enablement, or tactical improvement claims.

