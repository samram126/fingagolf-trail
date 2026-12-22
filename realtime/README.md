# Finga Tracer Live (real-time)

Draws the shot tracer **while the ball is flying**: frames are read from the
camera, the ball is found and followed frame by frame, and the line is drawn on
the same frame it was measured in. Nothing is recorded first and analysed
afterwards.

The offline skill in `../skill/fingergolf-trail/` is untouched and still works
as before. This folder adds a second, live path next to it and reuses the
skill's colour and thickness rules (`trailstyle.py`).

## Run it

```bash
pip install opencv-python numpy        # ffmpeg only needed for --record
cd realtime

# live camera (iPhone via Continuity Camera, a webcam or capture card)
python3 -m fingatracer_live --camera 0 --cam-fps 60

# a recorded clip played back at its real speed, as if it were the camera
python3 -m fingatracer_live --video shot.mp4

# trace a clip and save the result (one pass, seconds not minutes)
python3 -m fingatracer_live --video shot.mp4 --fast --no-display \
    --display-width 0 --record shot_trail.mp4
```

Keys in the window: `q`/`Esc` quit, `r` clear the trail.
Options: `--color`, `--thickness` (same names as the skill), `--work-width`
(detection resolution, default 1280), `--metrics run.json`,
`--start-frame N` / `--end-frame N` (trace part of a long clip).

On by default, each with a `--no-...` switch: `--buffer-look-back` (keep the
last 1.5 s of frames and re-search them once the ball is believed),
`--find-launch` (a shot first seen coming down from above: find the way up),
`--back-polar` (refuse the ball's shadow when looking back), `--bounce`
(re-find a bounced ball near where it was last seen), `--clean-up` (half a
second after the hit, go back and fill in the start of the shot). Tested and left off:
`--reentry`, `--window`, `--shape-window`, `--hints`, `--strict-slow`,
`--start-spot`. See `RESULTS.md` for what each did.

## How it works

Three threads: **capture** → **process** (detect, track, draw) → **display**,
plus an optional recorder fed from a queue. Capture keeps only the newest
frame, so if processing ever falls behind, old frames are dropped instead of
queueing up and latency can't grow.

1. **Detect (causal).** Each frame is shrunk to ~1280 px wide (whole-number
   factor, grey) and compared with the two frames before it. Where the ball is
   now, the picture changed the same way against both; where it was, the
   change has the opposite sign, so blurred ghosts drop out. No future frames,
   no whole-clip background.
2. **Score each blob with the trained ball network.** A small neural network
   (`ball_model.json`, run in plain NumPy or C++, a few ms per frame) looks at
   the picture around each motion blob in this frame and the two before it, plus
   nine measurements that don't depend on where the camera is. It was trained
   on tilted, mirrored, zoomed and re-lit copies of 145 clip sets, so it knows the
   ball itself and not one camera position. Blobs it scores below 0.5 are
   ignored; blobs touching other motion are kept only above 0.95.
3. **Reject the player.** A slowly-fading map of where things have been moving
   marks the player's zone. A ball is only believed once it is seen clear of
   that zone, isolated, moving a good part of its own size per frame, and
   standing out from the noise. Hands, hair, a sleeve or an edge flickering
   against a wall don't pass all of these.
4. **Predict → search → correct.** Each candidate path carries a
   constant-acceleration Kalman filter. Every frame it predicts the position,
   searches only a window around that prediction (sized from the filter's own
   uncertainty), and corrects with what it measures. A path becomes the ball
   after 7 agreeing frames at ≥40 fps (6 at 30 fps) whose average ball score
   is at least 0.75 and which pass the motion rules, or whose last 6 points it is
   sure of (0.95); its earlier points are drawn at that moment. `--fast-confirm` confirms 2 frames sooner at the
   cost of a few more wrong lines.
5. **Uncertain is not drawn.** If the ball isn't found where predicted the
   filter coasts a few frames: the window shows `UNCERTAIN` and a "?" ring at
   the expected spot, and nothing is added to the line. If it doesn't come back
   the segment ends there. A ball that leaves the picture and comes back gets
   a new segment; that gap is never filled in.
6. **Clean up the start.** Right after the hit the ball is a faint streak next
   to the hand and is often missed live. Half a second later `cleanup.py`
   compares the frames before the hit with the picture now: the round, still,
   bright spot that is gone is where the ball sat, and the last frame it was
   there is the hit. The frames from there to the first tracked point are
   filled with sightings of the ball where there are any and a smooth curve
   where there aren't. Nothing is added if no such spot is found or the path
   doesn't come from it. Also, a ball lost for at most 0.3 s inside the picture
   and found again is joined into one line.
7. **Draw.** The points are joined, lightly smoothed, redrawn each frame (one
   polyline call).

## Retrain the ball model

```bash
# reference paths from approved offline trail videos
python3 tools/gt_from_trail.py raw.mp4 raw_trail.mp4 --out gt/NNN.json
# picture patches + ball/not-ball labels per clip, then train
python3 tools/build_patches.py raw.mp4 gt/NNN.json ds/NNN.npz [lo:hi]
python3 tools/train_net.py ds/*.npz --out fingatracer_live/ball_model.json
# held-out scores: 5 networks, each blind to a fifth of the clips
python3 tools/train_net.py ds/*.npz --folds 5 --fold 0 --fold-dir nets/
```

`lo:hi` labels only that frame window; stop it at the end of the reference, or
the ball still rolling after it is taught as "not ball". The older tree model
(`build_dataset.py`, `train_model.py`) still loads and keeps its own thresholds.

PyTorch (or `sklearn` for the tree model) is only needed for training; the tracer itself needs only OpenCV
and NumPy.

## Measure it

```bash
python3 -m fingatracer_live.bench clip.mp4 --gt testdata/clip_gt.json --preload
```

Plays the clip on its own clock (frames dropped if the tracker can't keep up)
and reports processed fps, dropped frames, capture→tracer latency, time from
the ball first being visible to the tracer appearing, and — with a
hand-checked ground-truth file — detection rate, wrong points and position
error. `--preload` decodes the clip into memory first, so the run sees raw
frames the way a camera delivers them rather than paying for this machine's
software video decoding. See `RESULTS.md`.

## Limits

- The camera must be still (tripod or propped). Any camera motion is motion.
- One ball at a time.
- At 30 fps a hard strike can cross the frame between two exposures; no
  tracker can draw frames that were never photographed. 60 fps or more helps
  most, and cameras that hand over raw frames (webcam/Continuity Camera) are
  what make live tracking possible; iPhone slo-mo (120/240 fps) is recorded to
  a file by the phone and is not available live.
- While the ball is in the player's hand/club zone it can't be separated from
  it, so the line starts once the ball is clear (typically 3–5 frames after
  impact).
