"""Watch for the ball sitting still, and notice the moment it leaves.

The offline tracer's most reliable trick was that the ball always rests on the
mat before it is hit. That works live too, without looking at the future:

* A slow running average of the picture (about two seconds of memory) keeps
  whatever has been still. Small, round spots that stand out brightly from
  their surroundings in *both* the current frame and that average are things
  at rest: the ball, but also lights and toys. They are kept as "resting
  spots", each with a small picture of itself.
* Every frame, each resting spot is compared with its picture. When one stops
  matching, something left or covered it. That is a *launch event* at a known
  place and frame.

A launch event is a strong prior: a fast, small object leaving that spot a
moment later is the struck ball, even if it flies straight past the player.
The trail can then start exactly where the ball sat.
"""

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Spot:
    x: float            # full-res px
    y: float
    r: float            # radius, full-res px
    wx: int             # working-res centre / radius
    wy: int
    wr: int
    tmpl: np.ndarray
    seen: int           # how many scans found it
    first_seq: int
    gone: int = 0


@dataclass
class Launch:
    seq: int
    x: float
    y: float
    r: float


class RestWatch:
    def __init__(self, scale, wh, ww, scan_every=5, alpha=0.02, lift=22,
                 min_area=3, max_area=400, max_spots=40, gone_thresh=28.0):
        self.s = scale
        self.ww, self.wh = ww, wh
        self.bg = None
        self.alpha = alpha
        self.scan_every = scan_every
        self.lift = lift
        self.min_area, self.max_area = min_area, max_area
        self.max_spots = max_spots
        self.gone_thresh = gone_thresh
        self.spots = []
        self.launches = []
        self.n = 0

    def update(self, seq, g, active=False):
        """g: current working-res grey frame (uint8). Returns new launches."""
        self.n += 1
        f = g.astype(np.float32)
        if self.bg is None:
            self.bg = f.copy()
            return []
        cv2.accumulateWeighted(f, self.bg, self.alpha)
        new = []
        # 1) has any resting spot just been vacated?
        keep = []
        for sp in self.spots:
            y0, y1 = sp.wy - sp.wr, sp.wy + sp.wr + 1
            x0, x1 = sp.wx - sp.wr, sp.wx + sp.wr + 1
            patch = g[y0:y1, x0:x1]
            if patch.shape != sp.tmpl.shape:
                continue
            d = float(np.mean(cv2.absdiff(patch, sp.tmpl)))
            if d > self.gone_thresh:
                sp.gone += 1
                if sp.gone == 1 and sp.seen >= 3:
                    ev = Launch(seq, sp.x, sp.y, sp.r)
                    self.launches.append(ev)
                    new.append(ev)
                if sp.gone > 3:
                    continue      # it's gone; forget it
            else:
                sp.gone = 0
            keep.append(sp)
        self.spots = keep
        self.launches = [e for e in self.launches if seq - e.seq < 60]
        # 2) periodically look for (more) things at rest
        if not active and self.n % self.scan_every == 0:
            self._scan(seq, g)
        return new

    def _scan(self, seq, g):
        bg = self.bg.astype(np.uint8)
        sig = 5
        lift_c = cv2.subtract(g, cv2.GaussianBlur(g, (0, 0), sig))
        lift_b = cv2.subtract(bg, cv2.GaussianBlur(bg, (0, 0), sig))
        still = cv2.absdiff(g, bg) < 14
        m = ((lift_c > self.lift) & (lift_b > self.lift) & still).astype(np.uint8)
        n, _, st, ce = cv2.connectedComponentsWithStats(m, connectivity=8)
        found = []
        for i in range(1, n):
            a = st[i, cv2.CC_STAT_AREA]
            if not (self.min_area <= a <= self.max_area):
                continue
            w, h = st[i, 2], st[i, 3]
            if not (0.5 < w / float(h) < 2.0) or a / float(w * h) < 0.45:
                continue
            cx, cy = ce[i]
            wr = int(max(w, h) / 2 + 3)
            wx, wy = int(round(cx)), int(round(cy))
            if wx - wr < 0 or wy - wr < 0 or wx + wr >= self.ww or wy + wr >= self.wh:
                continue
            found.append((float(lift_c[wy, wx]), wx, wy, wr))
        found.sort(reverse=True)
        for _, wx, wy, wr in found[:self.max_spots]:
            hit = next((sp for sp in self.spots
                        if abs(sp.wx - wx) <= 2 and abs(sp.wy - wy) <= 2), None)
            if hit:
                hit.seen += 1
                if hit.gone == 0:
                    hit.tmpl = g[wy - wr:wy + wr + 1, wx - wr:wx + wr + 1].copy() \
                        if hit.wr == wr else hit.tmpl
                continue
            if len(self.spots) >= self.max_spots * 2:
                continue
            self.spots.append(Spot((wx + 0.5) / self.s - 0.5, (wy + 0.5) / self.s - 0.5,
                                   (wr - 3) / self.s, wx, wy, wr,
                                   g[wy - wr:wy + wr + 1, wx - wr:wx + wr + 1].copy(),
                                   1, seq))

    def recent(self, seq, window):
        return [e for e in self.launches if 0 <= seq - e.seq <= window]
