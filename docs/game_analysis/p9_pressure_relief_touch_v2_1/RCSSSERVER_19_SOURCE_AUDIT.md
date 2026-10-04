# RCSSServer 19.0.0 — Source Audit (K0 V2.1)

**Verdict prerequisite:** `K0_V2_1_SERVER_PROVENANCE_RESOLVED`  
**Date:** 2026-09-29

## Origin

| Field | Value |
|-------|------:|
| Upstream | https://github.com/rcsoccersim/rcssserver |
| Tag | `rcssserver-19.0.0` |
| Commit | `ce870013f2c6` (tag resolved via GitHub API) |
| Tarball URL | `https://github.com/rcsoccersim/rcssserver/archive/refs/tags/rcssserver-19.0.0.tar.gz` |
| Tarball SHA-256 | `fc7056a2f76cd68480f494442caa6ee678bad1df809ba41d4ba5895926cafa1e` |
| Local extract | `tools/rcssserver-19-audited-src/rcssserver-rcssserver-19.0.0/` |
| `configure.ac` / CMake | `VERSION 19.0.0` |

V2 readiness incorrectly audited **18.0.0** against a **19.0.0** binary. This task replaces that with the matching 19 source.

## Audited surfaces

### `Player::tackle` region / success probability

File: `src/player.cpp` (`Player::tackle(double, bool)`).

```text
player_2_ball = rotate(ball.pos - player.pos, -body)

L = (player_2_ball.x > 0) ? tackleDist() : tackleBackDist()
if |L| <= 1e-5 → TACKLE_FAULT (impossible)

fail = (|x|/L)^exponent + (|y|/tackleWidth())^exponent
success iff fail < 1  (Bernoulli draw); else fail outside region
```

**Compared to 18.0.0:** the fail/region block is **byte-identical**. See `RCSSSERVER_18_19_TACKLE_DIFF.md`.

### Defaults (`serverparam.cpp`)

| Param | Value |
|-------|------:|
| `TACKLE_DIST` | 2.0 |
| `TACKLE_BACK_DIST` | 0.0 |
| `TACKLE_WIDTH` | 1.25 |
| `TACKLE_EXPONENT` | 6.0 |

Matches archive RCG `server_param` from K0 actuation sanity match_block_8.

### Kick + tackle same cycle

Distinct players may issue kick and tackle in one cycle. Region membership does **not** depend on tackle DIR; DIR affects acceleration after success. Same conclusion as V2 `SERVER_TACKLE_SEMANTICS.md`, now pinned to 19 source.

### Randomness / ball acceleration

Success is stochastic given `fail < 1`. Acceleration path differs slightly from 18 (leg bookkeeping; accel scaling comments) — **does not change** the region/probability predicate used by the gate.

## Isolated build

See `RCSSSERVER_19_BUILD_MANIFEST.json`.

- Prefix: `tools/rcssserver-19-audited/`
- Binary: `tools/rcssserver-19-audited/bin/rcssserver`
- `/usr/local/bin/rcssserver` **not** overwritten (SHA unchanged).

Future runners should set:

```bash
PV_RCSSSERVER_BIN=/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited/bin/rcssserver
```

(Runners not modified in this task.)

## Provenance verdict

**`K0_V2_1_SERVER_PROVENANCE_RESOLVED`**

- Source identified as 19.0.0  
- Formula audited  
- Isolated build completed  
- Binary hash registered  
- Future runtime can pin this binary via `PV_RCSSSERVER_BIN`
