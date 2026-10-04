# Divergence examples (balanced; neck target NOT_OBSERVABLE)

## 1. DNN correct, chain/attention proxy elsewhere

- match_1|orphan-8-190|8|190: pred=11 chain=8 label=11 h=3
- match_1|orphan-3-820|3|820: pred=9 chain=3 label=9 h=1
- match_1|poss-7-849|7|849: pred=9 chain=7 label=9 h=2

## 2. DNN wrong, chain correct

- match_1|orphan-8-323|8|323: pred=5 chain=6 label=6
- match_1|orphan-9-826|9|826: pred=11 chain=5 label=5
- match_1|poss-3-837|3|840: pred=9 chain=7 label=7

## 3. DNN correct but already fresh (A)

- match_1|orphan-6-327|6|327: pred=5 posCount=1
- match_1|orphan-9-841|9|841: pred=7 posCount=0
- match_1|poss-5-1026|5|1029: pred=9 posCount=0

## 4. Geometry / ball conflict (D/E)

- match_1|orphan-11-195|11|195: D_NECK_GEOMETRY_INFEASIBLE diff=114.51037979752824
- match_1|orphan-3-1783|3|1783: D_NECK_GEOMETRY_INFEASIBLE diff=101.40135698190514
- match_1|orphan-7-1790|7|1790: E_BALL_OR_CRITICAL_OBJECT_CONFLICT diff=91.77079638495516

## 5. P9 cases

- match_1|orphan-9-826|9|826: pred=11 chain=5 label=5 hit=False
- match_1|orphan-9-841|9|841: pred=7 chain=7 label=7 hit=True
- match_1|poss-9-1200|9|1206: pred=11 chain=11 label=9 hit=False
- match_1|poss-9-1739|9|1739: pred=8 chain=10 label=10 hit=False
- match_1|poss-9-1748|9|1755: pred=8 chain=9 label=4 hit=False
