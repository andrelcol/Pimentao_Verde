# U10HalfSpaceConnectorRouteDryRun

**Status:** offline diagnostic / design (no behavior changes)  
**Date:** 2026-07-02  
**Follows:** [half_space_attack_route_design_dryrun.md](./half_space_attack_route_design_dryrun.md)  
**Pauses:** `P9HalfSpaceReceivePocket` (V1/V1.1 failed reach/receive gates)  
**Script:** `script/analyze_u10_half_space_connector_route_dryrun.py`  
**Output:** `/tmp/pv_debug/u10_half_space_connector_route_dryrun.txt`

---

## Context

`P9HalfSpaceReceivePocket` was paused after parametric sanity:

| Version | trigger | reached_pocket | receive half-space |
|---------|---------|----------------|-------------------|
| V1 | 0 | 0 | 0 |
| V1.1 (9×120s) | 18 | 0 | 0 |

Dominant gates: `p9_x_out_of_range`, `no_possession`. Further relaxation would change p9 formation globally — out of scope.

Prior audits showed **dangerous half-space attacks correlate with u10 in center/half-space at 9–14m** from p9/carrier — often as **connector or finisher**, not as p9 wing support. This dry-run isolates that hypothesis.

**Constraints:** no matches, no A/B, no Chain/pass/shoot/evaluator changes, no p9 wing/pocket work, no commit, all flags false.

---

## Central questions

1. When u10 is center/half-space at 9–14m, is the attack more dangerous?
2. Is u10 carrier, receiver, passer, connector, or consequence of a good attack?
3. Does u10 help generate p9 half-space, inside30, shoot, or courses_pushed?
4. Is u10 far in sterile attacks?
5. Is there a replicable u10 slot independent of p9 wing?
6. Would intervention be movement-only or need Chain/pass generation?

---

## Methodology

### Data sources

- `/tmp/pv_debug/half_space_attack_route_design_dryrun.txt`
- `docs/game_analysis/attack_route_and_shape_selection_audit.md`
- P9 pocket sanity batches (context only, feature paused)
- All HELIOS archives under `/tmp/pv_debug/batch_runs/`
- Per match: `cycle_snapshot`, `player_*_decision.jsonl`, `player_*_shoot.jsonl`, `support_analysis.jsonl`, `progression_analysis.jsonl`, `.rcg/.rcl`

### Part 1 — u10 connector cohort

Possessions where u10 at start:

- lane ∈ {center, half_space}
- distance to p9 or ball carrier ∈ [9, 14] m
- offensive ball x ≥ 15 (build-up / final third)
- team in possession

Outcomes: dangerous / productive / sterile / bad. Metrics: inside30, shoot, courses_pushed, trap, lost, lanes.

### Part 2 — u10 role classification

| Role | Definition |
|------|------------|
| carrier | u10 dominant carrier in possession |
| receiver | pass received by u10 |
| passer | u10 forward pass to attack line |
| finisher | u10 shoot selected |
| support_option | connector slot, not carrier |
| decoy/spacing | wing or >18m from p9 |
| absent/too_far | no valid position |

### Part 3 — dangerous vs sterile

Compare u10→p9, u10→ball, mark_dist, lane, x across outcomes. Distance bands: 8–12, 9–14, 12–18, 18+ m.

### Part 4 — missed opportunities

Sterile `p9_wing_carrier` / `center_circulation` possessions where u10 was wing or >18m but virtual connector slot (Policy B) was reachable at T-10/T-8/T-5.

### Part 5 — offline policies (no behavior)

| Policy | Slot |
|--------|------|
| **A** | central connector: x = ball+4, \|y\| = 4–10 |
| **B** | half-space connector: x = ball+4, \|y\| = 10–16 |
| **C** | p9-pair: dx ≈ -2 from p9, inward |
| **D** | final-third finisher: central zone when ball in final third |
| **E** | no viable — safe_proxy < 30% |

### Part 6 — Chain observation

When u10 in connector slot at carrier cycle: pass_to_u10 generated/safe/selected, top-candidate presence, forward vs backward, relation to courses_pushed. **Read-only.**

### Part 7 — recommendation criteria

| Verdict | Criteria |
|---------|----------|
| **Promising** | connector cohort n≥15 or hs+u10_close≥3; danger rate > wing baseline |
| **Movement-only sanity** | slot reach T-10≥40%, safe_proxy≥30% |
| **Chain audit needed** | u10 in slot but pass not selected |
| **Correlation only** | no replicable slot / low coverage |

---

## Relationship to paused features

| Line | Status | Relation to u10 connector |
|------|--------|---------------------------|
| P9HalfSpaceReceivePocket | **PAUSED** | p9 shape first — failed gates |
| P9U10MacroHalfSpaceSupport | paused | wing support — different geometry |
| U10HalfSpaceConnector | **this dry-run** | central connector, not wing escape |

---

## Report sections

The script emits sections **A–I**:

- **A** Data analyzed  
- **B** u10 connector cohort  
- **C** u10 role in dangerous possessions  
- **D** dangerous vs sterile discrimination  
- **E** Missed opportunities  
- **F** Policies A–E offline  
- **G** Chain/pass observation  
- **H** Final diagnosis  
- **I** Recommended next step  

Run:

```bash
python3 script/analyze_u10_half_space_connector_route_dryrun.py
```

---

## Expected findings (anchor)

From prior `HalfSpaceAttackRouteDesignDryRun` / route audit when archives sparse:

- u10 at 9–14m center/half-space appears in top dangerous half-space recipes
- p9 receive pocket did not create the route — u10 connector is **orthogonal**
- u10 hs passes may exist in Chain but often backward/recycle
- Best intervention candidate: **movement-only u10 connector sanity (Policy B/C)** before any pass preference

See generated output for fresh counts from current `/tmp/pv_debug/batch_runs/`.

---

## Corpus recovery (2026-07-02)

`U10HalfSpaceConnectorCorpusRecovery` attempted to restore the **185-match / 488-possession** HELIOS baseline used by `AttackRouteAndShapeSelectionAudit`.

| Check | Result |
|-------|--------|
| Script | `script/find_helios_baseline_archives.py` |
| Report | `/tmp/pv_debug/u10_half_space_connector_corpus_recovery.txt` |
| Scan JSON | `/tmp/pv_debug/helios_baseline_archives_scan.json` |
| Roots scanned | `/tmp/pv_debug`, `~/pv_debug`, doc-cited paths — **all MISSING** |
| Batches found | **0** |
| Valid matches | **0** |
| Possessions | **0** |
| Baseline clean batches | **0** |
| Prior pocket-sanity corpus | also gone (was 33 matches / 74 poss) |

**Decision:** archive recovery **failed**. `/tmp/pv_debug` absent; cited batches from `p9_wing_line_closure_report` and route audit do not exist on disk. Dry-run rerun **skipped**. Anchor (185/488) remains only reference for u10 9–14m hypothesis.

**Next:** execute clean baseline collection plan (recovery report §D) — **not run in this step**:

```bash
export PV_OPPONENT=helios2025
export PV_BATCH_REQUIRE_VALID=1
export PV_ENABLE_GAME_ANALYSIS_LOG=true
export PV_USE_SMART_SHOOT=true
# all PV_* experimental flags false (see export_flags_off in sanity runners)
export PV_ARCHIVE_DIR=/tmp/pv_debug/batch_runs/helios_baseline_corpus_$(date +%Y%m%d_%H%M%S)
./script/run_real_match_batch.sh 60 120

python3 script/find_helios_baseline_archives.py --rerun-dryrun
```

**Unblock criteria:** corpus ≥150 poss; u10 connector cohort >0; policy B/C ≥20% coverage; safe/reach plausible.

