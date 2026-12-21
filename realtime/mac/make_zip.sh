#!/bin/bash
# Build "Finga Tracer Live (Mac).zip": double-click launchers + the tracer code.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; RT="$HERE/.."; OUT="${1:-$PWD/Finga Tracer Live (Mac).zip}"
T=$(mktemp -d); D="$T/Finga Tracer Live"
mkdir -p "$D/app/realtime" "$D/app/skill/fingergolf-trail/scripts"
cp "$HERE"/*.command "$HERE/READ ME.txt" "$D/"; cp "$HERE/setup.sh" "$D/app/"
cp -r "$RT/fingatracer_live" "$D/app/realtime/"; rm -rf "$D/app/realtime/fingatracer_live/__pycache__"
cp "$RT/../skill/fingergolf-trail/scripts/trailstyle.py" "$D/app/skill/fingergolf-trail/scripts/"
chmod +x "$D"/*.command "$D/app/setup.sh"
(cd "$T" && zip -qr -X "$OUT" "Finga Tracer Live"); rm -rf "$T"; echo "$OUT"
