"""Picture patches for the patch network (net.py): what a blob looks like now
and what was in the same place in the two frames before it.

Four channels, SIZE x SIZE, centred on the blob: grey now, grey one frame ago,
grey two frames ago (working resolution, lightly blurred, as the motion test
uses) and colourfulness now. Small blobs are cut 1:1; a blob bigger than half
the patch is shrunk to fit, so a ball close to the camera looks like a ball far
away."""

import cv2
import numpy as np

SIZE = 32


def side_for(bw, bh, size=SIZE):
    """Width (working px) of the square cut out around a bw x bh blob."""
    return max(float(size), 2.0 * max(bw, bh))


def cut(planes, cx, cy, side, size=SIZE):
    """len(planes) x size x size uint8 patch centred on (cx, cy). Plain bilinear
    sampling written out, so the iPhone app's C++ gives the same numbers."""
    k = side / float(size)
    o = (np.arange(size) - (size - 1) / 2.0) * k
    h, w = planes[0].shape
    xs, ys = np.clip(cx + o, 0, w - 1), np.clip(cy + o, 0, h - 1)
    x0, y0 = np.minimum(xs.astype(int), w - 2), np.minimum(ys.astype(int), h - 2)
    fx, fy = xs - x0, (ys - y0)[:, None]
    ax, bx, ay, by = x0[0], x0[-1] + 2, y0[0], y0[-1] + 2
    P = np.stack([p[ay:by, ax:bx] for p in planes]).astype(np.float64)
    x0, y0 = x0 - ax, (y0 - ay)
    top, bot = P[:, y0], P[:, y0 + 1]
    a = top[:, :, x0] * (1 - fx) + top[:, :, x0 + 1] * fx
    b = bot[:, :, x0] * (1 - fx) + bot[:, :, x0 + 1] * fx
    return (a * (1 - fy) + b * fy + 0.5).astype(np.uint8)


_LUT = np.rint(255.0 * 65536.0 / np.maximum(np.arange(256), 1)).astype(np.int64)


def sat_plane(bgr):
    """(max - min) / max, x255, of a working-resolution colour frame."""
    b, g, r = cv2.split(bgr)
    mx = cv2.max(cv2.max(b, g), r)
    d = cv2.subtract(mx, cv2.min(cv2.min(b, g), r))
    return ((d * _LUT[mx] + 32768) >> 16).astype(np.uint8)
