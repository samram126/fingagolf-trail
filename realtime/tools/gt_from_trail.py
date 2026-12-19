#!/usr/bin/env python3
"""Recover reference ball positions from a finished offline trail video.

The offline skill's trail videos (checked frame by frame before they were
published) draw the line progressively: in each frame the newly lit pixels
are where the ball was. Comparing the trail video with the raw clip it was
made from recovers those positions, which gives a ground truth for the live
tracker on real footage without hand-labelling every frame.

1. Align: the trail video is trimmed, so find the raw frame that matches its
   first frame (grey, downscaled, mean abs difference).
2. For each frame, the trail mask = pixels coloured like the trail that differ
   strongly from the raw frame.
3. The head = the newly lit pixel farthest from the previous frame's mask.

Writes {"points": {raw_frame: [x, y]}, "kind": {raw_frame: "flight"|"roll"}}.
"""

import argparse
import json

import cv2
import numpy as np


def frames(path, scale=None):
    cap = cv2.VideoCapture(path)
    while True:
        ok, f = cap.read()
        if not ok:
            break
        yield f


def main():
    p = argparse.ArgumentParser()
    p.add_argument("raw"); p.add_argument("trail"); p.add_argument("--out", required=True)
    p.add_argument("--hold", type=int, default=60, help="Frozen frames at the end.")
    p.add_argument("--red", action="store_true",
                   help="Older trails drawn in pure red: only count red pixels as trail.")
    a = p.parse_args()
    small = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (320, 180)).astype(np.int16)
             for f in frames(a.raw)]
    tr_iter = frames(a.trail)
    first = next(tr_iter)
    t0 = cv2.resize(cv2.cvtColor(first, cv2.COLOR_BGR2GRAY), (320, 180)).astype(np.int16)
    scores = [np.abs(s - t0).mean() for s in small]
    off = int(np.argmin(scores))
    raw_it = frames(a.raw)
    for _ in range(off):
        next(raw_it)
    r0 = next(raw_it)
    H, W = r0.shape[:2]
    raw_it = iter([r0] + [None])  # placeholder, replaced below
    cap = frames(a.raw)
    for _ in range(off):
        next(cap)
    pts, kind = {}, {}
    prev = np.zeros((H, W), np.uint8)
    i = 0
    rest = [first] + list(tr_iter)
    rest = rest[:max(1, len(rest) - a.hold)]            # drop the frozen hold
    for t in rest:
        k = off + i
        i += 1
        rf = next(cap, None)
        if rf is None:
            break
        if t.shape[:2] != (H, W):
            t = cv2.resize(t, (W, H))
        d = cv2.absdiff(t, rf).max(axis=2)
        b, g, r = [t[:, :, c].astype(np.int16) for c in range(3)]
        blue = (b > 160) & (b - r > 40) & (g > 120)      # rollout #7D9BD3
        mask = (d > 60).astype(np.uint8) * 255           # trail colour varies
        if a.red:
            red = (r > 170) & (g < 90) & (b < 90) & (r - g > 110)
            mask[~red] = 0
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        new = cv2.subtract(mask, cv2.dilate(prev, np.ones((5, 5), np.uint8)))
        if cv2.countNonZero(new) > 15:
            dist = cv2.distanceTransform(255 - prev, cv2.DIST_L2, 5) if prev.any() else None
            ys, xs = np.nonzero(new)
            if dist is not None:
                j = int(np.argmax(dist[ys, xs]))
            else:
                j = len(xs) // 2
            x, y = int(xs[j]), int(ys[j])
            pts[k] = [x, y]
            kind[k] = "roll" if blue[y, x] else "flight"
        prev = cv2.max(prev, mask)
    json.dump({"raw": a.raw, "trail": a.trail, "offset": off, "align_score": round(float(min(scores)), 2),
               "points": pts, "kind": kind,
               "note": "Reference positions recovered from the offline trail video."},
              open(a.out, "w"), indent=0)
    print(a.out, "offset", off, "score", round(float(min(scores)), 2), "points", len(pts),
          "flight", sum(1 for v in kind.values() if v == "flight"))


if __name__ == "__main__":
    main()
