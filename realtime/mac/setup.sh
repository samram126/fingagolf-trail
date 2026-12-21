#!/bin/bash
# Shared setup for the Finga Tracer Live launchers (macOS).
# Makes a private Python environment the first time (about a minute), then reuses it.
SUP="$HOME/Library/Application Support/FingaTracerLive"
VENV="$SUP/venv"
mkdir -p "$SUP"
if ! /usr/bin/python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
  echo "Python 3 is needed. A box will pop up to install Apple's free developer tools."
  echo "Click Install, wait for it to finish, then double-click this launcher again."
  xcode-select --install 2>/dev/null
  read -r -p "Press Enter to close."
  exit 1
fi
if [ ! -f "$VENV/.ready" ]; then
  echo "First run: setting up (about a minute, needs internet)..."
  rm -rf "$VENV"
  /usr/bin/python3 -m venv "$VENV" || { read -r -p "Setup failed. Press Enter to close."; exit 1; }
  "$VENV/bin/python" -m pip install --quiet --upgrade pip
  "$VENV/bin/python" -m pip install --quiet "numpy" "opencv-python" "imageio-ffmpeg" \
    || { read -r -p "Setup failed (check internet). Press Enter to close."; exit 1; }
  touch "$VENV/.ready"
  echo "Setup done."
fi
PY="$VENV/bin/python"
MODEL_ARGS=()
if [ -f "$SUP/ball_model.json" ]; then
  MODEL_ARGS=(--model "$SUP/ball_model.json")
  echo "Using imported training: $SUP/ball_model.json"
fi
OUTDIR="$HOME/Movies/Finga Tracer"
mkdir -p "$OUTDIR"
