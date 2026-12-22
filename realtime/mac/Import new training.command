#!/bin/bash
SUP="$HOME/Library/Application Support/FingaTracerLive"
mkdir -p "$SUP"
F=$(osascript -e 'POSIX path of (choose file with prompt "Pick the new ball_model.json training file" of type {"public.json"})') || exit 0
/usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert ("trees" in d and "baseline" in d) or d.get("type") == "patchnet"' "$F" 2>/dev/null \
  || { osascript -e 'display alert "That is not a Finga Tracer training file."'; exit 1; }
cp "$F" "$SUP/ball_model.json"
osascript -e 'display notification "New training is in. The tracer uses it from the next start." with title "Finga Tracer Live"'
echo "Imported. To go back to the built-in training, run 'Reset training'."
