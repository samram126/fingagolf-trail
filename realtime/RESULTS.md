# Finga Tracer Live: measured results

Measured on 2026-12-18 in a cloud container: 4 CPU cores, **no GPU**, Python
3.13, OpenCV 4 (CPU). Clips are your raw 2560×1440, 50 fps recordings.
Nothing here is estimated; every number comes from `fingatracer_live.bench`.

## Clean-up pass over the start of each shot (Dec 22)

Of the reference frames still missed, most were right after the hit, where the
ball is a faint streak beside the hand (often no motion blob at all). Half a
second after the first tracked point, `cleanup.py` compares the frames before
the hit with the picture now, finds the round still spot that is gone (the ball
at rest), takes the last frame it was there as the hit, and fills the frames in
between. Same 96 shots, held-out networks, C++ core, counting the line as drawn
(straight between two points of one stretch):

| | Without | With clean-up |
|---|---|---|
| Reference frames traced, all | 3713 / 4160 (89.3%) | **3839 (92.3%)** |
| First 10 frames of each shot | 688 / 960 (72%) | **796 (83%)** |
| Frames missed before the line starts | 294 | **142** |
| Line on the ball from the reference's first frame | 26 shots | **52** |
| ... within 3 frames | 67 | **84** |
| Wrong inside the reference | 105 | 129 |
| More than 77 px from every point of the ball's path | 490 | 515 |

- The extra wrong points have two causes: filled frames where the curve is off
  by more than 77 px (the ball was not seen there, so its timing is a guess), and
  the rest spot itself, which is further than 77 px from the reference on
  fast shots because the reference starts one frame after the hit.
- Checked by eye on 18 shots: where the pass acted, the added start point is on
  the resting ball in all of them. Same on the 17 of 45 clips without a trail
  video where it acted. The iPhone clip already started at the hit; unchanged.
- Curves tried for the fill: straight line, one with the end speed matched, a
  quadratic (kept), and three with perspective (worse).
- Short gaps (0.3 s or less, inside the picture) are now joined into one line.
- C++ and Python give the same trail on 6 clips compared (0.00 px).

## Picture network, trained on every angle (Dec 22)

The old classifier only got 12 measurements per blob, most of which change with
the camera position. It is replaced by a small network that looks at the blob's
picture over three frames. Trained on 96 labelled shots plus 41 clips that never
had a trail video (Sept 17 and 20, Oct 23, Nov 25; paths found by the first round's
network and checked by eye) and the iPhone clip filmed low behind the ball.

96 labelled shots, C++ core. Rows marked held-out: each shot is scored by a
model that never saw it (5 folds).

| | Flight traced | Roll traced | Wrong inside the reference | Wrong, all | Never traced | Starts within 10 frames |
|---|---|---|---|---|---|---|
| Tree model, same 5 folds (held-out) | 2482 / 3341 (74%) | 621 / 819 (76%) | 105 | 457 / 5237 | 11 | 76 / 96 |
| Shipped Dec 21 model (had trained on 55 of these) | 2629 (79%) | 699 (85%) | 132 | 601 / 5672 | 5 | 82 / 96 |
| **Picture network + new confirm rule (held-out)** | **2849 (85%)** | **731 (89%)** | **86** | 471 / 5891 | **2** | **89 / 96** |

- Most of "Wrong, all" is the real ball rolling on after the reference ends
  (checked by eye on 13 clips with the most of them). Real mistakes seen there: a
  ceiling light while the camera was being moved (415), the ball in a hand being
  picked up and a table edge after the shot (427, 307).
- **Confirm rule.** The network often saw the ball for 20 frames while the path
  was rejected for one early miss or a bounce. A path may now also pass on its
  last 6 points if the network is sure of them (`sure_window`).
- **iPhone clip low behind the ball**, never trained on: all 10 fold networks
  trace it from frame 252-255, the hit. Cut off at the top of the flight it
  is already confirmed by 5 of the 10 (the Dec 21 model: not yet).
- Speed (Python, 4 cores, 1440x2560): 36 fps, p95 48 ms (tree model: 47 fps, 36 ms).
  iPhone-size 720x1280: 65 fps. C++ core, one thread: 33 ms and 20 ms per frame.
- C++ and Python give the same trail on all 8 clips compared.
- Still missed: 432 and 306 when held out, and the first few frames off the club.

## 30 more shots from September (Dec 19): kept the 55-shot model

30 more shots with finished trail videos were found: Sept 20 (231–247, 12
shots) and Sept 28 (251–268, 18 shots). These were filmed with the phone
upright (1440x2560). Their trails are the older pure red line, which ends at
landing, so they have no separate roll part. Reference paths were recovered
with `tools/gt_from_trail.py --red` (only red pixels count as trail, so the
moving player is ignored). Each path was checked against the detected blobs.
One clip (240) was 3 frames out and was shifted.

**The current model already handles upright clips.** On these 30 shots, never
trained on: 1038/1311 reference frames traced (79%). Wrong points inside the
reference: 57. The detector now sizes its working copy on the long side, so
an upright clip is worked at 720x1280, the same scale as a landscape one.
Speed: 103 fps processed, p95 45 ms (preload, one clip).

**Retraining with them did not clearly help, so the model was not changed.**
Same held-out folds as before, with the 30 shots added to each training set:

| 66 old clips | 55-shot model (shipped) | + 30 Sept shots |
|---|---|---|
| Reference frames missed | 662 | 636 |
| Wrong points inside the reference | 74 | 94 |
| Wrong points before the shot | 23 | 46 |

| 30 Sept clips (held out) | 55-shot model | 85-shot folds |
|---|---|---|
| Reference frames missed | 273 | 330 |
| Wrong points inside the reference | 57 | 45 |

The bigger model traces a few more frames on the old clips, but draws more wrong
points. Accuracy comes first, so the 55-shot model stays. A first try that also
labelled the rolling ball after the red line ends as "not ball" made roll worse
(October roll 84% → 67%). Labels now stop 3 frames after the reference ends.

## Latest: the whole shot, start to finish (66 clips)

Same model (trained on 55 shots), same 66 test clips, each scored by a model
that never saw it. What changed is how the tracker uses the frames around the
ball, aimed at the stretches it used to miss: the start, bounces, and shots
that fly out of the picture.

| | Before (previous PR update) | Now |
|---|---|---|
| Flight frames traced | 1373 / 2030 (68%) | **1517 / 2030 (75%)** |
| Roll frames traced | 575 / 819 (70%) | **669 / 819 (82%)** |
| Drawn points wrong, all | 265 / 3104 (8.5%) | 298 / 3505 (8.5%) |
| Drawn points wrong on frames the reference covers | 84 (2.7%) | **74 (2.1%)** |
| Reference frames missed at the start of a shot | 313 | **204** |
| ... in the middle | 212 | 176 |
| ... at the end | 198 | **104** |
| ... whole shot never found (6 clips) | 178 | 178 |

By group:

| | Flight | Roll | Wrong |
|---|---|---|---|
| Original 19 December clips | 449 / 554 (81%) | 265 / 318 (83%) | 64 / 1076 (6%) |
| 11 newer December clips (never trained on) | 267 / 376 (71%) | 168 / 221 (76%) | 37 / 656 (6%) |
| 36 October clips | 801 / 1100 (73%) | 236 / 280 (84%) | 197 / 1773 (11%) |

Most of the "wrong" points that remain come after the reference path ends
(200 of 298); on the clips checked by eye these are the ball rolling on or off
the table after the trail video stopped drawing, with a few on the player.

**What made the difference** (each was tested alone on all 66 clips and kept
only if it helped):

1. **The way up, when the ball flies out the top.** On about 10 clips the ball
   was hit up out of the picture before the line could be believed, so only
   the way down was drawn. Now, when a shot is first seen coming down from
   above, the tracker searches the last 1.5 s of buffered frames along the
   top edge for the ball going up and follows that back to the hit
   (`--no-find-launch` turns it off).
2. **Looking back through buffered frames.** The last 1.5 s of frames are
   kept (small copies, ~200 MB). Once the ball is believed, the tracker
   re-searches each earlier frame right where the path says the ball was,
   with no cap on how many moving things are in the picture, so the start
   near the player is filled in (`--no-buffer-look-back`).
3. **The ball's shadow.** Looking back from the roll sometimes followed the
   ball's shadow sliding in to meet it at the landing spot. Blobs that darken
   the spot (the ball brightens it) are now refused there.
4. **Bounces.** When a falling ball isn't where its old path pointed, a sure
   ball close to where it was last seen, no faster than before, is taken as
   the bounce, and the motion model restarts from it (`--no-bounce`).
5. **Leaving the picture.** A ball last seen at the edge and heading out ends
   its line at once, instead of the widening search grabbing something else.

**Tried and left off** (made things worse or changed nothing): predicting
where the ball comes back in over the top edge (`--reentry`; the look-back
already fills that in), judging a forming path only on its latest frames
(`--window`, `--shape-window`), keeping blobs where a forming path expects the
ball (`--hints`), refusing slow paths near the player (`--strict-slow`), and
locking onto the resting ball before the hit (`--start-spot`).

Still missed: six shots are never found at all (306, 313, 359, 368, 371, 442),
mostly a ball moving with the player's hand before it is clear; a very fast
first stretch can blur into a streak the detector doesn't see (310).

## Trained on 55 shots, tested on 66

36 October shots (295–314, 355–371) with their trail videos were added from
the Mac. The ball model was retrained in 5 folds over the 19 original December
clips plus the 36 October clips; each of those is scored by a fold that never
saw it. The 11 newer December clips are still never trained on. The shipped
`ball_model.json` is the one trained on all 55.

| | Flight frames traced | Roll frames traced | Drawn points wrong |
|---|---|---|---|
| Original 19 December clips (held-out folds) | 399 / 554 (72%) | 253 / 318 (80%) | 44 / 976 (5%) |
| 11 newer December clips (never trained on) | 233 / 376 (62%) | 131 / 221 (59%) | 24 / 540 (4%) |
| 36 October clips (held-out folds) | 741 / 1100 (67%) | 191 / 280 (68%) | 197 / 1588 (12%) |
| **All 66 clips** | **1373 / 2030 (68%)** | **575 / 819 (70%)** | **265 / 3104 (9%)** |

Against the previous model (trained on the 19 only), the clips it never saw
improved most: flight on the 11 newer clips went 48% → 62% and wrong points
13% → 4%. The 19 originals lost a little (they were the old model's own
training ground), and all 66 together went from 65% / 71% / 10% to the row above.

**Where the remaining "wrong" points are.** Of the 265, only 72 (2.3% of all
drawn points) are on frames the reference covers. 162 come *after* the
reference path ends, 132 of them on October clips. Checked by eye on shots 298
and 301: there the tracer keeps following the real ball as it rolls off the
green and along or off the table, after the trail video stopped drawing. So
most of those are likely the ball, not a false object, but they can't be
scored automatically.

**Your start-position idea.** Tested two ways:
- *Find the ball at rest before the hit and lock on from there*
  (`--start-spot`): made it worse (wrong points up to 10%, less roll traced)
  because the club, hand and shadow near the tee move at the same moment.
  Left off by default.
- *Once the shot is confirmed, look back toward the hit* (on by default,
  `--no-look-back` turns it off): the tracer keeps the last 1.5 s of
  candidates and walks the confirmed path backwards, adding earlier frames
  that fit. Small gain (flight 63% → 64% on 30 clips).
- Every frame after the first lock is already searched in a window around
  the Kalman prediction. Club-head tracking was not built.

## Shadow filter, tested on 30 clips

The 11 newer clips (shots 421, 427, 434–446, 16 shots with trails) were
pulled from the Mac and used **only as a test set**: the shipped model never
saw them. They showed that most wrong lines were the tracer following the
ball's **shadow** across the mat. A shadow is darker than what's around it
and keeps the mat's colour; the ball is white, so lighter or colourless. Blobs
that look like that are no longer used to start or extend a ball track.

| | Flight frames traced | Roll frames traced | Drawn points wrong |
|---|---|---|---|
| Original 19 clips (held-out folds) | 412 / 554 (74%) | 284 / 318 (89%) | 38 / 977 (4%) |
| 11 new clips (never trained on) | 177 / 376 (47%) | 127 / 221 (57%) | 63 / 486 (13%) |
| **All 30 clips** | **589 / 930 (63%)** | **411 / 539 (76%)** | **101 / 1463 (7%)** |

Retraining on all 30 clips was tried and made results worse (15% wrong), most
likely because the reference paths of the two-shot clips are noisier, so the
shipped model stays the one trained on the original 19. On the new clips the
misses are mostly the early flight (the line starts 24–41 frames in on 427,
437, 443, 445, 446) and shot 446, which is not traced at all.

## Earlier rounds (19 clips, held-out)

Reference paths: shot 432 hand-checked; the other 18 (shots 415–442) taken
from your approved offline trail videos (`tools/gt_from_trail.py`). The ball
model was trained in 4 folds and **each clip is scored by a model that never
saw it**. A drawn point is *wrong* if it is more than 3% of the frame width
(77 px) from the ball. *Extra* points sit on the ball's path but before or
after the stretch the reference covers (they are the ball, but unscored).

| | Flight frames traced | Roll frames traced | Drawn points wrong |
|---|---|---|---|
| Motion rules only (first version) | 232 / 540 (43%) | 134 / 318 (42%) | 165 / 721 (23%) |
| Rules + trained ball model (first PR) | 344 / 554 (62%) | 213 / 318 (67%) | 70 / 850 (8%) |
| **+ slow-ball, hand-off and shot-end fixes (now)** | **397 / 554 (72%)** | **273 / 318 (86%)** | **87 / 1045 (8%)** |

Per clip (current default):

| Shot | Flight | Roll | Drawn | Wrong |
|---|---|---|---|---|
| 415 | 34/39 | 27/29 | 75 | 3 |
| 416 | 7/11 | 11/12 | 69 | 5 |
| 417 | 29/33 | 11/11 | 67 | 0 |
| 418 | 4/23 | 18/27 | 106 | 54 |
| 420 | 13/40 | 3/6 | 38 | 0 |
| 422 | 33/46 | 8/16 | 48 | 0 |
| 423 | 12/16 | 21/25 | 54 | 3 |
| 424 | 24/30 | 4/4 | 56 | 9 |
| 425 | 18/35 | 2/3 | 31 | 0 |
| 426 | 10/12 | 19/20 | 32 | 0 |
| 428 | – | 23/27 | 45 | 7 |
| 429 | 67/69 | 32/33 | 128 | 4 |
| 430 | 31/58 | 6/6 | 37 | 0 |
| 432 | 13/14 | – | 13 | 0 |
| 433 | 3/3 | 39/39 | 45 | 1 |
| 435 | 37/44 | 0/6 | 39 | 0 |
| 438 | 35/44 | 25/29 | 85 | 1 |
| 440 | 21/31 | 5/5 | 43 | 0 |
| 442 | 6/6 | 19/20 | 34 | 0 |

Fixes in this round: a big, slow ball close to the camera (rolls, putts) is
no longer rejected for "moving too little for its size" or for centring
jitter when the classifier is sure of it (416 and 442 went from nothing to
traced); a ball track can't jump to something the classifier rejects or
that moves 4x further than the ball has been; and once the ball rolls to a
stop the shot ends, so a hand picking it up or someone walking past isn't
traced as part of it.

Where it still misses: 418 is most of the remaining wrong points (54 of 87):
the ball's own **shadow** on the green is traced before the ball lands, and a
leg's shadow is later traced as a new shot. Adding brightness-change features
to separate shadows was tried and made things worse on this data, so it was
left out. The first part of the flight in 420, 425, 430 and 440 is still
missed where the ball is small against a busy background or right beside
the player, so the line starts late (24–39 frames in). It never fills
a gap with a guessed path: a missed stretch is simply not drawn.

The thresholds (0.5 / 0.95 / 0.9 / 0.92, 16 blobs per frame, slow-ball 0.5) were chosen
on this same 19-clip suite, so expect slightly lower numbers on new footage
until more clips are added to training.

## Speed and latency (camera-like playback)

`--preload` decodes each clip into memory first and then releases frames on
the clip's own 50 fps clock, as a camera would. Frames the tracker can't take
in time are dropped, never queued.

| Shot | Frames processed / dropped | Processed fps | Capture → tracer latency p50 / p95 / max | Whole-frame scan | Window search |
|---|---|---|---|---|---|
| 432 | 241 / 41 | 42.6 | 31 / 45 / 67 ms | 21 ms | 6 ms |
| 429 | 279 / 35 | 44.3 | 9 / 46 / 50 ms | 23 ms | 5 ms |
| 417 | 154 / 23 | 43.4 | 22 / 47 / 55 ms | 23 ms | 6 ms |
| 435 | 132 / 31 | 40.5 | 33 / 49 / 55 ms | 25 ms | 6 ms |
| 420 | 187 / 54 | 38.6 | 36 / 50 / 63 ms | 23 ms | – |
| 423 | 149 / 30 | 41.5 | 25 / 47 / 59 ms | 24 ms | 6 ms |

- **FPS target (≥30): met.** 39–44 fps processed on 4 CPU cores; a 30 fps
  camera would drop nothing, a 50/60 fps one drops 10–20% of frames on this
  machine (the tracker handles the gaps with a variable time step).
- **Latency target (<100 ms): met.** p95 45–50 ms, worst frame 67 ms.
- **Impact → first tracer:** the line appears once 7 agreeing frames are seen
  (≈140 ms at 50 fps after the ball is clear of the player; median 9 frames
  across the suite, 7 with `--fast-confirm`). Its earlier points are drawn at
  once, so the line "catches up" to the ball within that first fifth of a
  second and then follows it frame by frame.
- Once the ball is found, each frame searches only a small window around the
  prediction (5–6 ms instead of ~20 ms).

Re-checked with the 55-shot model on a quiet machine (nothing else running):

| Shot | Frames dropped | Processed fps | Latency p50 / p95 / max | Whole-frame scan | Window search |
|---|---|---|---|---|---|
| 432 | 0 | 50.1 | 14 / 22 / 26 ms | 13 ms | 4 ms |
| 429 | 0 | 49.9 | 14 / 28 / 39 ms | 16 ms | 3 ms |
| 445 | 1 | 49.9 | 14 / 25 / 42 ms | 13 ms | 3 ms |

The table above it was measured while other test runs shared the CPU.

With everything above turned on (buffered look-back, launch search, bounces),
on a quiet machine:

| Shot | Frames dropped | Processed fps | Latency p50 / p95 / max |
|---|---|---|---|
| 432 | 0 / 282 | 50.1 | 14 / 22 / 27 ms |
| 429 | 3 / 314 | 49.5 | 16 / 33 / 41 ms |
| 445 | 6 / 237 | 49.4 | 15 / 25 / 97 ms |
| 425 | 7 / 203 | 48.1 | 10 / 34 / 89 ms |

The one slow frame per shot (89–100 ms) is the moment the shot is confirmed
and the tracker searches back through the buffered frames; every other frame
stays under ~40 ms.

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

## iPhone app: C++ port check (Dec 21)

The iPhone app (`realtime/ios`) runs the tracker ported to C++ (no OpenCV).
Run with `tools/ftbench.cpp` on all 96 test clips (66 original + 30 September
upright clips, same held-out models as the Python runs v72/v74), it drew
**exactly the same trail points as the Python app on all 96 clips** (same
frames, positions within 1.5 px). Feeding it padded BGRA rows, as the iPhone
camera delivers, gave the same trail as BGR on clip 432.

Speed of the C++ core on this test computer (one thread): about 18.5 ms per
frame at 1280x720 (the size the app asks the camera for), about 36 ms at
2560x1440. Not yet measured on a phone.

The Xcode project built for iPhone with no errors or warnings in Xcode 27.3
on Natalie's Mac (code signing off). Not yet run on a phone.

## First iPhone test: only the way down was traced (Dec 21)

Natalie's first live test on the phone was filmed from low behind the ball,
looking up at the ceiling. The detector found the ball in every frame of the
way up, but the look-back threw those frames out: its shadow test ("the blob
darkens the spot while the ball brightens it") also fires for a cream ball
against a bright ceiling. The shadow test now only applies to blobs coloured
like the mat (`back_polar_sat = 0.33`, same colour test as `_shadowy`).

| | before | after |
|---|---|---|
| her phone clip: trail starts at | frame 274 (top of the flight) | frame 256 (just after the hit) |
| 96 test clips: flight traced | 2555 / 3341 | 2570 / 3341 |
| roll traced | 669 / 819 | 674 / 819 |
| wrong points inside the reference | 122 | 128 |

(C++ core, held-out models; the Python tracker gives the identical trail.)
Bigger starts on 243, 265, 424; later starts on 427 and 440.

Also added: the app can save a clean copy (no trail) of each recording, so
recordings from new camera angles can be labelled and used for training.
