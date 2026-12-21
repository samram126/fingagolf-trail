#!/bin/bash
cd "$(dirname "$0")/app" || exit 1
source ./setup.sh || exit 1
IN=$(osascript -e 'POSIX path of (choose file with prompt "Pick a shot video to trace" of type {"public.movie"})') || exit 0
OUT="$OUTDIR/$(basename "${IN%.*}") traced.mp4"
echo "Tracing $IN (window shows it live; q = stop)..."
cd realtime && "$PY" -m fingatracer_live --video "$IN" --record "$OUT" "${MODEL_ARGS[@]}" > /dev/null
echo "Done. Saved: $OUT"
open -R "$OUT" 2>/dev/null
