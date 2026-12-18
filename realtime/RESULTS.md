# Finga Tracer Live: measured results

Measured on 2026-12-18 in a cloud container: 4 CPU cores, **no GPU**, Python
3.13, OpenCV 4 (CPU). Clips are your raw 2560×1440, 50 fps recordings.
Nothing here is estimated; every number comes from `fingatracer_live.bench`.

## Accuracy (19 clips, held-out)

Reference paths: shot 432 hand-checked; the other 18 (shots 415–442) taken
from your approved offline trail videos (`tools/gt_from_trail.py`). The ball
model was trained in 4 folds and **each clip is scored by a model that never
saw it**. A drawn point is *wrong* if it is more than 3% of the frame width
(77 px) from the ball. *Extra* points sit on the ball's path but before or
after the stretch the reference covers (they are the ball, but unscored).

| | Flight frames traced | Roll frames traced | Drawn points wrong |
|---|---|---|---|
| Motion rules only (first version) | 232 / 540 (43%) | 134 / 318 (42%) | 165 / 721 (23%) |
| **Rules + trained ball model (now)** | **344 / 554 (62%)** | **213 / 318 (67%)** | **70 / 850 (8%)** |
| same, `--fast-confirm` | 359 / 554 (65%) | 217 / 318 (68%) | 105 / 920 (11%) |

Per clip (current default):

| Shot | Flight | Roll | Drawn | Wrong |
|---|---|---|---|---|
| 415 | 23/39 | 29/29 | 82 | 19 |
| 416 | 0/11 | 0/12 | 0 | 0 |
| 417 | 29/33 | 11/11 | 68 | 1 |
| 418 | 4/23 | 18/27 | 66 | 29 |
| 420 | 13/40 | 3/6 | 34 | 0 |
| 422 | 21/46 | 1/16 | 22 | 0 |
| 423 | 12/16 | 21/25 | 55 | 4 |
| 424 | 24/30 | 4/4 | 91 | 7 |
| 425 | 15/35 | 0/3 | 16 | 0 |
| 426 | 10/12 | 19/20 | 33 | 0 |
| 428 | – | 21/27 | 43 | 1 |
| 429 | 67/69 | 32/33 | 132 | 2 |
| 430 | 32/58 | 6/6 | 38 | 0 |
| 432 | 13/14 | – | 13 | 0 |
| 433 | 3/3 | 39/39 | 45 | 2 |
| 435 | 37/44 | 0/6 | 40 | 1 |
| 438 | 20/44 | 4/29 | 29 | 4 |
| 440 | 21/31 | 5/5 | 43 | 0 |
| 442 | 0/6 | 0/20 | 0 | 0 |

Where it misses: 416 and 442 (ball never confirmed), 418 (someone walking
through the right edge is traced; the ball arrives from the top of the frame
and is found only on the green), and the first part of the flight in 420,
425, 430 and 440, where the ball is small against a busy background or right
beside the player, so the line starts late (24–39 frames in). It never fills
a gap with a guessed path: a missed stretch is simply not drawn.

The thresholds (0.5 / 0.95 / 0.9 / 0.92 and 16 blobs per frame) were chosen
on this same 19-clip suite, so expect slightly lower numbers on new footage
until more clips are added to training.

## Speed and latency (camera-like playback)

`--preload` decodes each clip into memory first and then releases frames on
the clip's own 50 fps clock, as a camera would. Frames the tracker can't take
in time are dropped, never queued.

| Shot | Frames processed / dropped | Processed fps | Capture → tracer latency p50 / p95 / max | Whole-frame scan | Window search |
|---|---|---|---|---|---|
| 432 | 263 / 19 | 46.6 | 27 / 41 / 47 ms | 18 ms | 6 ms |
| 429 | 274 / 40 | 43.5 | 10 / 47 / 59 ms | 23 ms | 5 ms |
| 417 | 154 / 23 | 43.3 | 24 / 49 / 60 ms | 23 ms | 5 ms |
| 435 | 153 / 10 | 47.1 | 27 / 41 / 50 ms | 19 ms | 5 ms |
| 420 | 207 / 34 | 42.9 | 30 / 47 / 53 ms | 22 ms | 5 ms |
| 423 | 142 / 37 | 39.5 | 34 / 50 / 57 ms | 23 ms | – |

- **FPS target (≥30): met.** 40–47 fps processed on 4 CPU cores; a 30 fps
  camera would drop nothing, a 50/60 fps one drops 5–20% of frames on this
  machine (the tracker handles the gaps with a variable time step).
- **Latency target (<100 ms): met.** p95 41–50 ms, worst frame 60 ms.
- **Impact → first tracer:** the line appears once 7 agreeing frames are seen
  (≈140 ms at 50 fps after the ball is clear of the player; median 9 frames
  across the suite, 7 with `--fast-confirm`). Its earlier points are drawn at
  once, so the line "catches up" to the ball within that first fifth of a
  second and then follows it frame by frame.
- Once the ball is found, each frame searches only a small window around the
  prediction (5–6 ms instead of ~20 ms).

## Limits found, and what fixes them

1. **No GPU here.** All of this is CPU. On a Mac with Apple silicon the same
   code is expected to run faster (more and faster cores); nothing needs a GPU.
2. **Frame rate of the live feed.** Live tracking needs a camera that hands
   frames over as they're taken: a webcam, a capture card, or iPhone via
   Continuity Camera (30 fps, some models 60). iPhone slo-mo (120/240 fps) is
   written to a file by the phone and can't be streamed live. At 30 fps a hard
   shot moves far between frames, so 60 fps is the biggest single upgrade.
3. **Video decoding.** Reading a 1440p H.264 file costs ~18 ms per frame on
   this machine, which is why file playback without `--preload` drops ~14% of
   frames. A live camera has no decode step.
4. **The player.** While the ball is in the hand/club zone it can't be
   separated from it; the line starts once it is clear.
5. **Training data.** 19 clips. Adding more (especially approach shots coming
   in from the top of the frame, like 416/418/442) is the most direct way to
   raise accuracy: run the three commands in README "Retrain the ball model".

Demo renders (held-out model): `shot432_live_tracer.mp4`,
`shot429_live_tracer.mp4`.
