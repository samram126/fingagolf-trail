#!/bin/bash
# all 30 clips; long new clips run only on the window around their shots
R="/mnt/user-data/uploads/Downloads/Fingagolf/Videos/2026-12 December"
cd /home/claude/fingagolf-trail/realtime
out=/home/claude/work/runs/$1; mkdir -p $out
for n in 432 415 416 417 418 420 422 423 424 425 426 428 429 430 433 435 438 440 442 421 427 434 436 437 439 441 443 444 445 446; do
  if [ $n = 432 ]; then f=/home/claude/work/432.mp4; else f=$(ls "$R"/*shot\ $n.mp4); fi
  M=/home/claude/work/$(python3 -c "import json;print(json.load(open('/home/claude/work/${MD:-models3}/split.json'))['$n'])")
  WIN=$(python3 -c "import json;w=json.load(open('/home/claude/work/windows.json')).get('$n');print(f'--start-frame {w[0]} --end-frame {w[1]}' if w else '')")
  python3 -m fingatracer_live.bench "$f" --fast --model $M $WIN $EXTRA --gt /home/claude/work/gt/$n.json --out $out/$n.json > $out/$n.log 2>&1 &
  if (( $(jobs -r | wc -l) >= 3 )); then wait -n; fi
done
wait
