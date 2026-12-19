#!/usr/bin/env python3
"""Collect every motion blob the live detector sees in a clip, labelled
ball / not-ball from a reference path, for training the ball classifier.

    python3 tools/build_dataset.py clip.mp4 ref.json out.npz

Label rule (tol = 1.2% of frame width, or 0.6x the blob's size if larger):
  ball      within tol of the reference position at that frame
            (reference interpolated between its frames)
  not ball  more than 3x tol from it, or in a frame >3 frames outside the
            reference path (before the strike / after the ball stopped)
  skipped   anything in between (ambiguous)
"""

import json
import math
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fingatracer_live.detector import MotionDetector  # noqa: E402


def main():
    clip, ref, out = sys.argv[1:4]
    # optional "lo:hi": only label frames in this range (clips holding other,
    # unreferenced shots)
    lo, hi = (map(int, sys.argv[4].split(":")) if len(sys.argv) > 4 else (0, 10 ** 9))
    g = json.load(open(ref))
    gt = {int(k): v for k, v in g["points"].items()}
    gs = sorted(gt)

    def refpos(s):
        if s in gt:
            return gt[s]
        for a, b in zip(gs, gs[1:]):
            if a < s < b:
                t = (s - a) / float(b - a)
                return (gt[a][0] + t * (gt[b][0] - gt[a][0]), gt[a][1] + t * (gt[b][1] - gt[a][1]))
        return None

    cap = cv2.VideoCapture(clip)
    det = None
    X, Y, META = [], [], []
    i = 0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if det is None:
            det = MotionDetector(f.shape[1], f.shape[0])
            det.keep_all = True
            det.max_blobs = 10 ** 6  # every blob, not just the strongest
            tol0 = 0.012 * f.shape[1]
        det.push(f)
        if i > hi:
            break
        if i < lo - 40:
            i += 1
            continue
        cands, _ = det.detect()
        if i < lo:
            i += 1
            continue
        r = refpos(i)
        for c in cands:
            tol = max(tol0, 0.6 * math.sqrt(c.area))
            if r is None:
                if gs[0] - 3 <= i <= gs[-1] + 3:
                    continue
                y = 0
            else:
                d = math.hypot(c.x - r[0], c.y - r[1])
                y = 1 if d <= tol else (0 if d > 3 * tol else -1)
            if y < 0:
                continue
            X.append(c.feat); Y.append(y); META.append((i, c.x, c.y))
        i += 1
    np.savez_compressed(out, X=np.array(X, np.float32), y=np.array(Y, np.int8),
                        meta=np.array(META, np.float32))
    print(os.path.basename(out), "frames", i, "blobs", len(Y), "ball", int(np.sum(Y)))


if __name__ == "__main__":
    main()
