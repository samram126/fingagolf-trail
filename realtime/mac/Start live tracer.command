#!/bin/bash
cd "$(dirname "$0")/app" || exit 1
source ./setup.sh || exit 1
CHOICE=$(osascript -e 'choose from list {"Camera 0", "Camera 1", "Camera 2"} with title "Finga Tracer Live" with prompt "Which camera? (Try 0 first. If it is the wrong one, quit and try 1.)" default items {"Camera 0"}')
[ "$CHOICE" = "false" ] || [ -z "$CHOICE" ] && exit 0
IDX=${CHOICE##* }
OUT="$OUTDIR/live $(date '+%Y-%m-%d %H.%M.%S').mp4"
echo "Starting camera $IDX. Keys in the window: q = quit, r = clear the trail."
echo "The traced video is saved to: $OUT"
cd realtime && "$PY" -m fingatracer_live --camera "$IDX" --cam-fps 60 --record "$OUT" "${MODEL_ARGS[@]}" > /dev/null
echo "Done. Saved: $OUT"
open -R "$OUT" 2>/dev/null
