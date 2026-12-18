R="/mnt/user-data/uploads/Downloads/Fingagolf/Videos/2026-12 December"
cd /home/claude/fingagolf-trail/realtime; mkdir -p /home/claude/work/runs/$1
for n in $CLIPS; do
 if [ $n = 432 ]; then f=/home/claude/work/432.mp4; g=testdata/shot432_gt.json; else f="$(ls "$R"/*shot\ $n.mp4)"; g=/home/claude/work/gt/$n.json; fi
 M=/home/claude/work/$(python3 -c "import json;print(json.load(open('/home/claude/work/models/split.json'))['$n'])")
 python3 -m fingatracer_live.bench "$f" --preload --model $M --gt $g --out /home/claude/work/runs/$1/$n.json >/dev/null 2>&1
 python3 -c "
import json;d=json.load(open('/home/claude/work/runs/$1/$n.json'))
print('$n','proc',d['frames_processed'],'drop',d['frames_dropped'],'fps',d['processed_fps'],'lat',d['latency_ms_capture_to_tracer'],'work',d['work_ms_per_frame'],'scan',d['track_ms_full_frame_scan'],'win',d['track_ms_window_search'],'first',d.get('frames_from_first_visible_to_tracer'))"
done
