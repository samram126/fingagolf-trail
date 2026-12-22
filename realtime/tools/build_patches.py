#!/usr/bin/env python3
"""Collect the training set for the patch network: every motion blob in a clip
with its picture patch, features and position, labelled from a reference path.

    python3 tools/build_patches.py clip.mp4 ref.json out.npz [lo:hi]

Same label rule as build_dataset.py. Patches are kept at 48 px so training can
tilt, zoom and shift them before the 32 px centre is cut."""
import json, math, os, sys
import cv2, numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fingatracer_live.detector import MotionDetector  # noqa: E402
from fingatracer_live.patches import cut, sat_plane, side_for  # noqa: E402

BIG = 48
NEG_PER_FRAME = 14


def main():
    clip, ref, out = sys.argv[1:4]
    lo, hi = (map(int, sys.argv[4].split(":")) if len(sys.argv) > 4 else (0, 10 ** 9))
    gt = {int(k): v for k, v in json.load(open(ref))["points"].items()}
    gs = sorted(gt)

    def refpos(s):
        if s in gt:
            return gt[s]
        for a, b in zip(gs, gs[1:]):
            if a < s < b:
                if b - a > 6:
                    return "gap"
                t = (s - a) / float(b - a)
                return [gt[a][j] + t * (gt[b][j] - gt[a][j]) for j in (0, 1)]
        return None

    rng = np.random.default_rng(0)
    cap = cv2.VideoCapture(clip)
    det, i = None, -1
    X, F, Y, M = [], [], [], []
    while True:
        ok, f = cap.read()
        i += 1
        if not ok or i > hi:
            break
        if i < lo - 40:
            continue
        if det is None:
            det = MotionDetector(f.shape[1], f.shape[0])
            det.keep_all = True
            det.max_blobs = 60
            tol0 = 0.012 * max(f.shape[:2])
        det.push(f)
        cands, _ = det.detect()
        if i < lo or not cands:
            continue
        r = refpos(i)
        if r == "gap" or (r is None and gs[0] - 3 <= i <= gs[-1] + 3):
            continue
        small = f if det.scale == 1 else cv2.resize(f, (det.ww, det.wh), interpolation=cv2.INTER_AREA)
        planes = [det.hist[2], det.hist[1], det.hist[0], sat_plane(small)]
        pos, neg = [], []
        for c in cands:
            tol = max(tol0, 0.6 * math.sqrt(c.area))
            d = 1e9 if r is None else math.hypot(c.x - r[0], c.y - r[1])
            if d <= tol:
                pos.append(c)
            elif d > 3 * tol:
                neg.append(c)
        if len(neg) > NEG_PER_FRAME:
            # the strongest are what the live scan looks at; the rest at random
            neg.sort(key=lambda c: -c.strength)
            h = NEG_PER_FRAME // 2
            neg = neg[:h] + [neg[j] for j in rng.choice(np.arange(h, len(neg)), h, replace=False)]
        for c, y in [(c, 1) for c in pos] + [(c, 0) for c in neg]:
            s = det.scale
            side = side_for(c.w * s, c.h * s) * BIG / 32.0
            X.append(cut(planes, (c.x + .5) * s - .5, (c.y + .5) * s - .5, side, BIG))
            F.append(c.feat); Y.append(y); M.append((i, c.x, c.y, c.area))
    np.savez_compressed(out, X=np.array(X, np.uint8), F=np.array(F, np.float32),
                        y=np.array(Y, np.int8), meta=np.array(M, np.float32))
    print(os.path.basename(out), "frames", i, "blobs", len(Y), "ball", int(np.sum(Y)))


if __name__ == "__main__":
    main()
