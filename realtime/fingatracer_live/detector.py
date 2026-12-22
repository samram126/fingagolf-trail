"""Ball candidates from motion, computed causally (only past frames).

The old pipeline built a median background from the *whole clip* — it needed
the future before it could look at the first frame. Here every frame is judged
against the two frames before it:

    motion(t) = min(|f(t) - f(t-1)|, |f(t) - f(t-2)|)

A moving ball differs from both earlier frames where it is *now*, but the spot
it just left differs from only one of them, so the min keeps the ball and
drops its ghost. That needs no warm-up and no future frames.

Work happens on a downscaled grey copy (about 960 px wide); a full-resolution
crop is only used to refine the position of a blob that is already a candidate.
Once a ball is being tracked the search is restricted to a window around where
the tracker predicts it, instead of the whole picture.
"""

import math
from dataclasses import dataclass

import cv2
import numpy as np

from .patches import cut, sat_plane, side_for


@dataclass
class Candidate:
    x: float          # full-resolution pixel coordinates
    y: float
    area: float       # full-resolution px^2
    w: float
    h: float
    strength: float   # peak motion inside the blob (grey levels)
    busy: float = 0.0 # how much the area around it has been moving lately (0-1)
    clean: bool = True  # isolated and not inside a large moving body
    feat: object = None # feature vector for the learned ball classifier
    p: float = 1.0      # classifier's probability that this is the ball


class MotionDetector:
    def __init__(self, full_w, full_h, work_w=1280, min_thresh=12.0,
                 min_area_work=3, max_area_frac=4e-3, body_area_frac=1.2e-2,
                 body_margin_frac=0.03, isolation=0.06, mask=None):
        self.isolation = isolation
        self.model = None        # learned ball classifier (model.py), optional
        self.p_min = 0.15        # drop candidates the model is sure are not the ball
        self.keep_all = False    # dataset collection: keep every blob
        self.last_all = []
        self.max_aspect = 6.0    # longest/shortest side of a blob (a fast ball is a streak)
        self.buf = None          # deque of recent frames for searching the past
        self.bgr_k = 1.0         # cur_bgr pixels per full-res pixel
        self.p_hint = 0.2        # near a forming track: keep blobs scored this high
        self.max_blobs = 16      # per-frame cap on blobs given the full appearance check
        self.p_unclean = None    # with a model: keep cluttered blobs scoring this high
        self.cur_bgr = None
        self.small = None        # current frame at working size, in colour
        self._sat = None         # its colourfulness, made when first needed
        self.full_w, self.full_h = full_w, full_h
        # whole-number shrink factors only: INTER_AREA is ~15x faster for
        # them (0.15 ms vs 2.7 ms for 2560->1280 vs 2560->960 on one core)
        # sized on the long side, so a portrait (phone upright) clip gets the
        # same pixels per ball as a landscape one
        k = max(1, int(round(max(full_w, full_h) / float(work_w))))
        self.scale = 1.0 / k
        self.ww = full_w // k
        self.wh = full_h // k
        self.min_thresh = min_thresh
        self.min_area = min_area_work
        self.max_area = max(30, max_area_frac * self.ww * self.wh)
        self.body_area = body_area_frac * self.ww * self.wh
        self.body_margin = int(body_margin_frac * self.ww)
        self.hist = []            # last frames, working res, int16 grey
        self.kernel = np.ones((3, 3), np.uint8)
        self.noise = min_thresh
        self.ignore = None
        # recent-motion map at 1/8 working resolution: where the player is
        self.act_s = 8
        self.activity = np.zeros((self.wh // self.act_s + 1, self.ww // self.act_s + 1),
                                 np.float32)
        self.act_alpha = 0.06
        self.act_warmup = 25      # frames before the motion map is trusted
        self.act_lag = []         # snapshots, so a ball doesn't see its own wake
        if mask is not None:      # optional ignore-mask (white = ignore)
            self.ignore = cv2.resize(mask, (self.ww, self.wh),
                                     interpolation=cv2.INTER_NEAREST) > 0

    # ------------------------------------------------------------------
    def push(self, bgr, seq=None):
        """Downscale and remember the frame. Returns True once 3 frames exist."""
        g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)          # 0.5 ms at 1440p
        if self.scale != 1.0:                               # area keeps tiny balls
            g = cv2.resize(g, (self.ww, self.wh), interpolation=cv2.INTER_AREA)
        g = cv2.GaussianBlur(g, (3, 3), 0)
        self.hist.append(g)
        self.grey = g
        self.cur_bgr = bgr
        self.small = self._sat = None
        if len(self.hist) > 3:
            self.hist.pop(0)
        if self.buf is not None and seq is not None:
            # the last second or so, at working size, so a newly confirmed
            # ball can be followed backwards to where it was hit
            small = bgr if self.scale == 1.0 else cv2.resize(
                bgr, (self.ww, self.wh), interpolation=cv2.INTER_AREA)
            act = self.act_lag[0] if self.act_lag else self.activity
            self.small = small
            self.buf.append((seq, g, small, act.copy()))
        return len(self.hist) == 3

    def detect_past(self, seq, roi):
        """Candidates in roi of an earlier, buffered frame (None if it's gone).

        Same motion test as live, but only in a small window and with no cap
        on the number of blobs or clutter suppression: the caller already
        knows where the ball must have been."""
        if not self.buf:
            return None
        frames = {q[0]: q for q in self.buf}
        if seq not in frames:
            return None
        idx = [q[0] for q in self.buf].index(seq)
        if idx < 2:
            return None
        trip = [self.buf[idx - 2], self.buf[idx - 1], self.buf[idx]]
        saved = (self.hist, self.cur_bgr, self.bgr_k, self.act_lag, self.keep_all,
                 self.small, self._sat)
        self.small, self._sat = trip[2][2], None
        self.hist = [q[1] for q in trip]
        self.cur_bgr = trip[2][2]
        self.bgr_k = self.scale
        self.act_lag = [trip[2][3]]
        self.keep_all = True
        try:
            out, _ = self.detect(roi=roi, suppress_bodies=False)
        finally:
            (self.hist, self.cur_bgr, self.bgr_k, self.act_lag, self.keep_all,
             self.small, self._sat) = saved
        return out

    def _motion(self, x0, y0, x1, y1):
        f2, f1, f0 = (h[y0:y1, x0:x1] for h in self.hist)
        # Signed on purpose: where the ball *is*, the frame changed the same
        # way against both earlier frames (brighter for a white ball on a
        # darker mat or wall, darker on a white rug). Where it *was*, the
        # change has the opposite sign, so a blurred ball's ghost is dropped.
        up = cv2.min(cv2.subtract(f0, f1), cv2.subtract(f0, f2))
        down = cv2.min(cv2.subtract(f1, f0), cv2.subtract(f2, f0))
        return cv2.max(up, down)

    # ------------------------------------------------------------------
    def detect(self, roi=None, max_area_full=None, suppress_bodies=True, zones=(), hints=()):
        """Candidates in the whole frame, or in roi=(cx, cy, r) (full-res).

        zones: [(x, y, r)] full-res circles (just after a launch) where
        candidates that fail the clutter tests are still returned, marked
        clean=False, because a struck ball leaves from right beside the player.
        """
        if len(self.hist) < 3:
            return [], 0.0
        s = self.scale
        if roi is None:
            x0, y0, x1, y1 = 0, 0, self.ww, self.wh
        elif len(roi) == 4:                  # (x0, y0, x1, y1) rectangle, full-res
            x0 = int(max(0, roi[0] * s)); y0 = int(max(0, roi[1] * s))
            x1 = int(min(self.ww, roi[2] * s)); y1 = int(min(self.wh, roi[3] * s))
            if x1 - x0 < 4 or y1 - y0 < 4:
                return [], 0.0
        else:
            cx, cy, r = roi
            x0 = int(max(0, (cx - r) * s)); y0 = int(max(0, (cy - r) * s))
            x1 = int(min(self.ww, (cx + r) * s)); y1 = int(min(self.wh, (cy + r) * s))
            if x1 - x0 < 4 or y1 - y0 < 4:
                return [], 0.0
        m = self._motion(x0, y0, x1, y1)
        if roi is None:
            # sensor noise / lighting flicker sets the floor; sample sparsely
            n = float(np.median(m[::8, ::8]))
            self.noise = 0.9 * self.noise + 0.1 * max(self.min_thresh, 6.0 * n + 6.0)
        thr = self.noise
        _, bw = cv2.threshold(m, thr, 255, cv2.THRESH_BINARY)
        if self.ignore is not None:
            bw[self.ignore[y0:y1, x0:x1]] = 0
        bw = cv2.dilate(bw, self.kernel)
        if roi is None:
            coarse = cv2.resize(bw, (self.activity.shape[1], self.activity.shape[0]),
                                interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
            coarse = cv2.dilate(coarse, np.ones((3, 3), np.uint8))
            self.act_lag.append(self.activity.copy())
            if len(self.act_lag) > 6:
                self.act_lag.pop(0)
            cv2.accumulateWeighted(coarse, self.activity, self.act_alpha)
            self.act_frames = getattr(self, "act_frames", 0) + 1
        act = self.act_lag[0] if self.act_lag else self.activity
        warm = getattr(self, "act_frames", 0) >= self.act_warmup
        n, lab, st, ce = cv2.connectedComponentsWithStats(bw, connectivity=8)
        area_full_scale = 1.0 / (s * s)
        max_area = self.max_area if max_area_full is None else max_area_full * s * s
        # shape tests for every blob at once; only the survivors get the
        # per-blob work below
        A = st[:, cv2.CC_STAT_AREA].astype(np.float64)
        BW = np.maximum(1, st[:, cv2.CC_STAT_WIDTH]).astype(np.float64)
        BH = np.maximum(1, st[:, cv2.CC_STAT_HEIGHT]).astype(np.float64)
        ok = (A >= self.min_area) & (A <= max_area) & (A / (BW * BH) >= 0.2) \
            & (np.maximum(BW, BH) / np.minimum(BW, BH) <= self.max_aspect)
        ok[0] = False
        keep = np.nonzero(ok)[0]
        near = np.zeros(n, bool)
        if len(hints) and len(keep):
            # blobs where a forming ball track expects its next position
            hx = np.array([h[0] for h in hints]) * s - x0
            hy = np.array([h[1] for h in hints]) * s - y0
            hr = np.array([h[2] for h in hints]) * s
            kx, ky = ce[keep, 0], ce[keep, 1]
            dd = (kx[:, None] - hx[None, :]) ** 2 + (ky[:, None] - hy[None, :]) ** 2
            near[keep[(dd <= (hr * hr)[None, :]).any(axis=1)]] = True
        if len(keep) > self.max_blobs:
            # a noisy frame (exposure change, camera knock): look only at the
            # blobs that changed the most, plus any a forming track expects
            mean = np.bincount(lab.ravel(), weights=m.ravel(), minlength=n)[keep] / A[keep]
            top = keep[np.argsort(-mean)[:self.max_blobs]]
            keep = np.union1d(top, keep[near[keep]])

        integ = cv2.integral(bw) if suppress_bodies else None
        bodies = []
        if suppress_bodies:
            for i in range(1, n):
                if st[i, cv2.CC_STAT_AREA] >= self.body_area:
                    bx, by, bw_, bh = st[i, :4]
                    mg = self.body_margin
                    bodies.append((bx - mg, by - mg, bx + bw_ + mg, by + bh + mg))

        cur = self.hist[-1]
        cbgr = self.cur_bgr
        out = []
        for i in keep:
            a = st[i, cv2.CC_STAT_AREA]
            bx, by, bw_, bh = st[i, :4]
            fill = a / float(bw_ * bh)
            aspect = max(bw_, bh) / float(max(1, min(bw_, bh)))
            if fill < 0.2 or aspect > self.max_aspect:
                continue
            cx, cy = ce[i]
            if integ is not None:
                # a ball in flight is isolated: little other motion around it.
                # Hair, hands, a sweater's texture move in clusters.
                g = int(max(bw_, bh) * 2 + 6)
                ax0, ay0 = max(0, bx - g), max(0, by - g)
                ax1, ay1 = min(bw.shape[1], bx + bw_ + g), min(bw.shape[0], by + bh + g)
                around = (integ[ay1, ax1] - integ[ay0, ax1] - integ[ay1, ax0]
                          + integ[ay0, ax0]) / 255.0
                win = float((ax1 - ax0) * (ay1 - ay0))
                other = around - a
                iso = other / max(1.0, win - a)
                clean = not (other > a and iso > self.isolation)
            else:
                iso, clean = 0.0, True
            inbody = any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in bodies)
            if inbody:
                clean = False
            fx, fy = (x0 + cx + 0.5) / s - 0.5, (y0 + cy + 0.5) / s - 0.5
            if not clean and not self.keep_all and self.p_unclean is None and not near[i]:
                if not any((fx - zx) ** 2 + (fy - zy) ** 2 <= zr * zr for zx, zy, zr in zones):
                    continue
            patch = m[by:by + bh, bx:bx + bw_]
            strength = float(patch.max()) / max(1.0, thr)   # x noise floor
            ax_ = min(self.activity.shape[1] - 1, int((x0 + cx) / self.act_s))
            ay_ = min(self.activity.shape[0] - 1, int((y0 + cy) / self.act_s))
            busy = float(act[ay_, ax_]) if warm else 1.0
            # appearance: how bright and how colourless the blob is now, and
            # whether it got brighter (white ball) or darker than what it covers
            gx0, gy0 = x0 + bx, y0 + by
            inner = cur[gy0:gy0 + bh, gx0:gx0 + bw_]
            mg = max(2, int(max(bw_, bh) * 0.6))
            rx0, ry0 = max(0, gx0 - mg), max(0, gy0 - mg)
            ring = cur[ry0:gy0 + bh + mg, rx0:gx0 + bw_ + mg]
            v_in = float(inner.mean())
            contrast = (v_in - float(ring.mean())) / 255.0
            up = float(cv2.subtract(self.hist[-1][gy0:gy0 + bh, gx0:gx0 + bw_],
                                    self.hist[-2][gy0:gy0 + bh, gx0:gx0 + bw_]).max())
            down = float(cv2.subtract(self.hist[-2][gy0:gy0 + bh, gx0:gx0 + bw_],
                                      self.hist[-1][gy0:gy0 + bh, gx0:gx0 + bw_]).max())
            sat = 0.0
            if cbgr is not None:
                k_ = self.bgr_k
                r_ = max(2, int(0.35 * max(bw_, bh) / s * k_))
                ix, iy = int(fx * k_), int(fy * k_)
                crop = cbgr[max(0, iy - r_):iy + r_ + 1, max(0, ix - r_):ix + r_ + 1]
                if crop.size:
                    mx = crop.max(axis=2).astype(np.float32)
                    mn = crop.min(axis=2).astype(np.float32)
                    sat = float(np.mean((mx - mn) / np.maximum(mx, 1.0)))
            feat = np.array([math.log(a), aspect, fill, min(strength, 30.0), busy,
                             min(iso, 1.0), float(inbody), 1.0 if up >= down else 0.0,
                             v_in / 255.0, sat, contrast, (y0 + cy) / float(self.wh)],
                            np.float32)
            cand = Candidate(fx, fy, a * area_full_scale, bw_ / s, bh / s,
                             strength, busy, clean, feat)
            cand.hint = bool(near[i])
            out.append(cand)
        if self.model is not None and out:
            X = np.stack([c.feat for c in out])
            if getattr(self.model, "needs_patches", False):
                p = self.model.predict(X, self._patches(out))
            else:
                p = self.model.predict(X)
            for c, pi in zip(out, p):
                c.p = float(pi)
            if roi is None:
                self.last_all = list(out)   # unfiltered, for the tracker's look-back
            if not self.keep_all:
                pu = self.p_unclean if self.p_unclean is not None else 0.0
                out = [c for c in out
                       if (roi is not None or c.p >= self.p_min
                           or (c.hint and c.p >= self.p_hint))
                       and (c.clean or c.p >= pu or c.hint or self._in_zones(c, zones))]
        return out, thr

    def _patches(self, cands):
        """The picture around each blob, now and in the two frames before."""
        s = self.scale
        if self.small is None:
            self.small = self.cur_bgr if s == 1.0 else cv2.resize(
                self.cur_bgr, (self.ww, self.wh), interpolation=cv2.INTER_AREA)
        if self._sat is None:
            self._sat = sat_plane(self.small)
        planes = [self.hist[2], self.hist[1], self.hist[0], self._sat]
        return np.stack([cut(planes, (c.x + 0.5) * s - 0.5, (c.y + 0.5) * s - 0.5,
                             side_for(c.w * s, c.h * s)) for c in cands])

    @staticmethod
    def _in_zones(c, zones):
        return any((c.x - zx) ** 2 + (c.y - zy) ** 2 <= zr * zr for zx, zy, zr in zones)

    # ------------------------------------------------------------------
    def refine(self, full_cur, full_prev, full_prev2, c, r=None):
        """Re-centre a candidate using full-resolution pixels around it."""
        if full_prev is None or full_prev2 is None:
            return c
        r = int(r or max(10, 0.8 * max(c.w, c.h)))
        x0 = int(max(0, c.x - r)); y0 = int(max(0, c.y - r))
        x1 = int(min(self.full_w, c.x + r + 1)); y1 = int(min(self.full_h, c.y + r + 1))
        if x1 - x0 < 3 or y1 - y0 < 3:
            return c
        a = cv2.cvtColor(full_cur[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        b = cv2.cvtColor(full_prev[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        d = cv2.cvtColor(full_prev2[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        m = cv2.min(cv2.absdiff(a, b), cv2.absdiff(a, d)).astype(np.float32)
        m -= self.noise
        m[m < 0] = 0
        tot = float(m.sum())
        if tot <= 0:
            return c
        ys, xs = np.mgrid[y0:y1, x0:x1]
        nx = float((m * xs).sum() / tot); ny = float((m * ys).sum() / tot)
        if abs(nx - c.x) > r or abs(ny - c.y) > r:
            return c
        out = Candidate(nx, ny, c.area, c.w, c.h, c.strength, c.busy, c.clean, c.feat, c.p)
        out.hint = getattr(c, "hint", False)
        return out
