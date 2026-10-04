# FINAL_REPORT — FinalistsAttackInspiredProbe v1

## Verdict

`MIXED_NO_DOMINANT_ATTACK_BOTTLENECK`

No dominant class; keep structural analysis without DNN.

## Frozen hashes

{
  "document": "HASHES",
  "frozen": {
    "PROBE_PROTOCOL.json": "2f26fc6bb3820d8e2ce2514fb8c884da46de880bac7eed47b13357ec1831b15b",
    "DEFENSIVE_SHAPE_CLASSIFIER_V1.json": "1a535152ca42d71167c20b36bc923a24169b9c2f2f268a0447f6eb5cfa2dc280",
    "ROUTE_DEFINITIONS.json": "75501337eaff6b5f7a783e7a8401ac0eb778891f84376c13fcc62f98d22a4472",
    "PRE_EXPERIMENT_MANIFEST.json": "0689f7d7b2d86533148dc65a338130586a85fb6426d4488ad7f314116d8fe874"
  },
  "dnn_decision_record_sha256": "4d696856bab99ef4fe0853752d65c458e35023f9f3678a63f82b0b6ebe6e1288",
  "dnn_transfer_audit_final_report_sha256": "36b73284bff1c9525cccd741ea6d09ef2d555baa1f1f2ef6479789f6752ce5ac"
}

## Classifier

Own WorldModel features; categories HIGH_COMPACT_LINE / MID_BLOCK / LOW_WALL / DEEP_BLOCK / UNCLASSIFIED.
Continuous features are primary; labels are a synthesis. Not a HELIOS clone.

## Offline evaluator parity

status=`OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED` agree_rate=0.407 n=60689

## Matches

valid=3 ports/scores=[(49500, 0, 2), (49520, 0, 0), (49540, 0, 0)]
W-D-L = 0-2-1

## Exposure

snapshots=981 p9_carrier=232 shapes={'UNCLASSIFIED': 629, 'MID_BLOCK': 193, 'DEEP_BLOCK': 155, 'HIGH_COMPACT_LINE': 4}

## Selected actions

overall={'dribble': 329, 'pass': 616, 'hold': 32, 'chain_turn_forward': 4}
routes={'DRIBBLE': 330, 'LEAD_PASS': 434, 'DIRECT_PASS': 184, 'HOLD': 32, 'THROUGH_PASS': 1}
p9={'dribble': 164, 'pass': 64, 'hold': 4}

## Bottlenecks

overall={'SUPPORT_GEOMETRY_GAP': 225, 'NO_FORWARD_ROUTE_BUT_VALID_RECYCLE': 52, 'CENTRAL_ROUTE_SELECTED': 138, 'NOT_OBSERVABLE': 222, 'CHAIN_SELECTION_GAP': 344}
p9={'NOT_OBSERVABLE': 55, 'SUPPORT_GEOMETRY_GAP': 80, 'CENTRAL_ROUTE_SELECTED': 14, 'CHAIN_SELECTION_GAP': 74, 'NO_FORWARD_ROUTE_BUT_VALID_RECYCLE': 9}

## Top rejection reasons

[('danger_gt_0', 53556), ('opponent_reaches_before_receiver', 15709), ('opponent_close_to_path', 8942), ('unknown', 1689)]

## P9 / P10 / P11

{
  "n": 232,
  "with_central_in_chain": 88,
  "dribble_when_central_available": 58,
  "p10_ahead": 146,
  "p11_ahead": 142,
  "lead_observable": 31259
}

## Outcomes

Descriptive only; reconstruction status NOT_OBSERVABLE in this pass (no RCG ball parser wired).

## Disk

initial=8.16790771484375 final=7.627666473388672
archive=/home/andrelcol/Desktop/pv_debug_archives/finalists_attack_inspired_probe_20261004_110532

## Ops confirmation

- LogFinalistsAttackInspiredProbe default false; left false after run
- DNN/K0/C3 false
- no offensive behavior change
- no prior archive modified
- no commit


## Ops (final)

- LogFinalistsAttackInspiredProbe default/remains `false`
- UsePredictionDNN / K0 / C3 / neck pilots: false
- zero rcssserver / sample_player / rcssmonitor
- no offensive behavior change applied
- prior archives unmodified (DNN pilot RUN_SUMMARY mtime unchanged)
- no commit
- offline route evaluator: `OFFLINE_ROUTE_EVALUATOR_PARITY_FAILED` → no CANDIDATE_GENERATION_GAP claims
- smoke A/B: LOGGER silent when false; events when true; SMOKE_OK
- acquisition: 3 VALID HELIOS matches ports 49500/49520/49540; STOPPING_RULE_MET
- archive: `~/Desktop/pv_debug_archives/finalists_attack_inspired_probe_20261004_110532`

## Next recommendation (not implemented)

Keep structural attack analysis without DNN. Mixed bottlenecks (Chain selection vs support geometry) dominate overall/P9; generation-gap claims blocked by offline parity failure. Optional next: minimal log-only opponent coords for parity, or shadow ranking on existing accepted central candidates — still no enable.
