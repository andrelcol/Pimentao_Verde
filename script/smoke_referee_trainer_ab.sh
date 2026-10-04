#!/usr/bin/env bash
# Smoke A/B: trainer force_play_on vs no trainer — measure referee health via RCG/RCL.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${PV_REFEREE_SMOKE_OUT:-/tmp/pv_debug/referee_trainer_ab_$(date +%Y%m%d_%H%M%S)}"
DUR="${PV_SMOKE_DURATION:-180}"
PORT_BASE="${PV_PORT_BASE:-41000}"
mkdir -p "${OUT}"

export PV_DEBUG_ARCHIVE_ROOT="${PV_DEBUG_ARCHIVE_ROOT:-$HOME/Desktop/pv_debug_archives}"
export PV_OPPONENT=helios2025
export PV_ADVANCED_OFFENSIVE_SUPPORT_V22_ENABLE=true
export PV_ADVANCED_SUPPORT_V22_ENABLE_REACHABLE_POCKET=true
export PV_ADVANCED_OFFENSIVE_SUPPORT_V221_POCKET_SEARCH=false
export PV_ADVANCED_OFFENSIVE_SUPPORT_V222_REGION_POCKET=false
export PV_LOG_ADVANCED_SUPPORT_ACTUATION=false
export PV_LOG_ADVANCED_SUPPORT_V222_WORLDMODEL_SHADOW=false
export PV_CENTRALITY_REWARD_ENABLE=false
export PV_APPROACH_CENTRAL_REWARD_ENABLE=false
export PV_TIEBREAK_ENABLE=false

run_arm() {
  local name="$1" trainer="$2" port="$3"
  local dest="${OUT}/${name}"
  rm -rf "${dest}"
  mkdir -p "${dest}"
  export PV_ARCHIVE_DIR="${dest}"
  export PV_PORT_BASE="${port}"
  if [ "${trainer}" = "off" ]; then
    export PV_TRAINER_SCENARIO=off
  else
    export PV_TRAINER_SCENARIO=force_play_on
  fi
  echo "===== ARM ${name} trainer=${PV_TRAINER_SCENARIO} port=${port} dur=${DUR}s ====="
  bash "${ROOT}/script/run_real_match_batch_parallel.sh" 1 "${DUR}" 1 \
    >"${dest}/batch_runner.log" 2>&1 || true
  python3 - <<'PY' "${dest}" "${name}" "${OUT}/summary.jsonl"
import json, re, sys
from pathlib import Path
dest=Path(sys.argv[1]); name=sys.argv[2]; out=Path(sys.argv[3])
mds=sorted([p for p in dest.glob("match_*") if p.is_dir() and (p/"match_meta.jsonl").is_file()])
md=mds[0] if mds else None
row={"arm": name, "ok": False, "match_dir": str(md) if md else None}
if not md:
    row["error"]="no_match"; open(out,"a").write(json.dumps(row)+"\n"); print(json.dumps(row)); sys.exit(0)
rcgs=list(md.rglob("*.rcg")); rcls=list(md.rglob("*.rcl"))
if not rcgs:
    row["error"]="no_rcg"; open(out,"a").write(json.dumps(row)+"\n"); print(json.dumps(row)); sys.exit(0)
rcg=rcgs[0]
BALL=re.compile(r"\(\(b\)\s+([-\d.eE+]+)\s+([-\d.eE+]+)")
SHOW=re.compile(r"^\(show\s+(\d+)")
PM=re.compile(r"^\(playmode\s+(\d+)\s+(\S+)\)")
REF=re.compile(r"\(referee\s+([^)]+)\)")
n=oob=0; pms=[]; refs={}; maxstreak=streak=0; first_oob=None
for line in rcg.open(encoding="utf-8", errors="replace"):
    m=PM.match(line)
    if m: pms.append((int(m.group(1)), m.group(2))); continue
    if not SHOW.match(line): continue
    n+=1
    b=BALL.search(line)
    if not b: continue
    x,y=float(b.group(1)), float(b.group(2))
    is_oob=abs(x)>52.7 or abs(y)>34.2
    if is_oob:
        oob+=1
        if streak==0: first_oob=int(line.split()[1])
        streak+=1; maxstreak=max(maxstreak,streak)
    else:
        streak=0
if rcls:
    for line in rcls[0].open(encoding="utf-8", errors="replace"):
        m=REF.search(line)
        if m: refs[m.group(1)]=refs.get(m.group(1),0)+1
# healthy referee signals
stop_keys=sum(v for k,v in refs.items() if any(s in k for s in ("kick_in","corner","goal_kick","goal_l","goal_r","free_kick","foul","offside","back_pass","time_over","drop_ball")))
halfish=sum(1 for _,m in pms if m in ("time_over","before_kick_off","kick_off_l","kick_off_r") and _>100)
row.update({
  "ok": True,
  "n_show": n,
  "ball_oob": oob,
  "ball_oob_pct": round(100*oob/max(n,1),2),
  "max_oob_streak": maxstreak,
  "first_oob_cycle": first_oob,
  "rcg_playmodes": pms,
  "rcl_referees": refs,
  "referee_stoppage_events": stop_keys,
  "healthy": bool(stop_keys>0 or (oob>0 and maxstreak < n*0.5)),
})
# stricter: if ball goes out, referee must react (streak not whole match)
if oob>20 and maxstreak > 0.8*n:
    row["healthy"]=False
    row["diagnosis"]="ball_left_and_never_returned_play_on_stuck"
elif stop_keys>0:
    row["healthy"]=True
    row["diagnosis"]="referee_stoppages_observed"
elif oob<=20:
    row["healthy"]="inconclusive_ball_rarely_left"
    row["diagnosis"]="ball_stayed_in_cannot_confirm_kick_in"
else:
    row["diagnosis"]="mixed"
open(out,"a").write(json.dumps(row)+"\n")
print(json.dumps(row, indent=2))
PY
}

rm -f "${OUT}/summary.jsonl"
# Kill leftover servers on our port band (avoid matching this shell's cmdline)
for pid in $(pgrep -f '/rcssserver ' || true); do
  if tr '\0' ' ' <"/proc/${pid}/cmdline" 2>/dev/null | grep -qE 'server::port=410|port=410'; then
    kill "${pid}" 2>/dev/null || true
  fi
done
sleep 1

run_arm "A_with_trainer" "on" "${PORT_BASE}"
sleep 5
run_arm "B_no_trainer" "off" "$((PORT_BASE + 40))"

python3 - <<'PY' "${OUT}/summary.jsonl" "${OUT}/VERDICT.md"
import json,sys
from pathlib import Path
rows=[json.loads(l) for l in Path(sys.argv[1]).read_text().splitlines() if l.strip()]
by={r["arm"]:r for r in rows}
a=by.get("A_with_trainer",{}); b=by.get("B_no_trainer",{})
md=[]
md.append("# Referee trainer A/B smoke")
md.append("")
md.append(f"- A with trainer force_play_on: oob={a.get('ball_oob_pct')}% max_streak={a.get('max_oob_streak')} stoppages={a.get('referee_stoppage_events')} playmodes={a.get('rcg_playmodes')} refs={a.get('rcl_referees')} → {a.get('diagnosis')}")
md.append(f"- B no trainer: oob={b.get('ball_oob_pct')}% max_streak={b.get('max_oob_streak')} stoppages={b.get('referee_stoppage_events')} playmodes={b.get('rcg_playmodes')} refs={b.get('rcl_referees')} → {b.get('diagnosis')}")
md.append("")
# recommendation
rec="INCONCLUSIVE"
if b.get("healthy") is True and a.get("healthy") is False:
    rec="USE_NO_TRAINER"
elif a.get("healthy") is True and b.get("healthy") is not True:
    rec="KEEP_TRAINER"
elif b.get("healthy") is True and a.get("healthy") is True:
    rec="BOTH_OK_PREFER_NO_TRAINER_IF_SIMPLER"
elif a.get("diagnosis")=="ball_left_and_never_returned_play_on_stuck" and b.get("diagnosis")!="ball_left_and_never_returned_play_on_stuck":
    rec="USE_NO_TRAINER"
md.append(f"**Recommendation:** `{rec}`")
Path(sys.argv[2]).write_text("\n".join(md)+"\n")
print("\n".join(md))
print("OUTDIR", Path(sys.argv[1]).parent)
PY

# cleanup env
unset PV_TRAINER_SCENARIO PV_NO_TRAINER PV_ARCHIVE_DIR || true
echo "DONE out=${OUT}"
