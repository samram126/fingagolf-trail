#!/bin/bash
R="/mnt/user-data/uploads/Downloads/Fingagolf/Videos/2026-12 December"
cd /home/claude/fingagolf-trail/realtime
out=/home/claude/work/runs/$1; mkdir -p $out
for n in 432 415 416 417 418 420 422 423 424 425 426 428 429 430 433 435 438 440 442; do
  if [ $n = 432 ]; then f=/home/claude/work/432.mp4; else f=$(ls "$R"/*shot\ $n.mp4); fi
  M=/home/claude/work/$(python3 -c "import json;print(json.load(open('/home/claude/work/${MD:-models}/split.json'))['$n'])")
  python3 -m fingatracer_live.bench "$f" --fast --model $M $EXTRA --gt /home/claude/work/gt/$n.json --out $out/$n.json > $out/$n.log 2>&1 &
  if (( $(jobs -r | wc -l) >= 2 )); then wait -n; fi
done
wait
python3 - "$out" <<'PY'
import json,sys,glob,os
tot={}
for p in sorted(glob.glob(sys.argv[1]+'/*.json')):
    n=os.path.basename(p)[:-5]
    if n=='432': gtn='/home/claude/fingagolf-trail/realtime/testdata/shot432_gt.json'
    d=json.load(open(p))
    print(n,'flight %s/%s'%(d.get('flight_traced'),d.get('flight_frames')),'roll %s/%s'%(d.get('roll_traced'),d.get('roll_frames')),'drawn',d['drawn_points'],'wrong',d['drawn_points_wrong'],'err',d['position_error_px'],'first',d.get('frames_from_first_visible_to_tracer'),'fps',d['processed_fps'])
    for k in ['flight_traced','flight_frames','roll_traced','roll_frames','drawn_points','drawn_points_wrong']:
        tot[k]=tot.get(k,0)+(d.get(k) or 0)
print(tot)
PY
