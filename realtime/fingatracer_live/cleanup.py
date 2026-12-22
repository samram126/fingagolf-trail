"""The clean-up pass: about half a second after a shot is first seen, go back
over its start with what is known now.

Live tracking needs a few clear frames before it believes a path, and right
after the hit there often are none: the ball is a faint streak next to the
player's hand. But by then two things are easy to see that weren't before:

  * where the ball SAT. It is a round, still, bright spot in the frames before
    the hit that is gone in the frames after it. Comparing the two finds it.
  * when it LEFT. The last frame in which that spot still looks the same.

With both ends known (the rest spot and the first tracked point) the missing
frames are filled: sightings of the ball along the way that were too weak to
start a path are used if there are any, and a smooth curve through the rest.

Works on the detector's buffer of recent frames, one comparison per frame, so
the live picture never waits for it. ios/FingaTracer/Core/FingaCore.cpp has
the same code; change both together."""
import math

import cv2
import numpy as np

from .patches import sat_plane
from .tracker import Point, _shadowy

# frames before the first tracked point to compare with (at 50 fps)
BASES = (-40, -30, -25, -20, -16, -12, -9, -6, -4, -2)


class CleanUp:
    def __init__(self, det, trk):
        self.det, self.trk = det, trk
        self.k = trk.fps / 50.0
        self.wait = int(round(25 * self.k))     # frames after the first point
        self.h_max = 22 * self.k                # longest start it will fill
        self.thr = 14                           # grey levels a pixel must change by
        self.min_area, self.max_area_frac = 40, 0.004
        self.max_aspect, self.min_fill = 1.6, 0.6
        self.max_sat, self.min_con = 0.29, 20.0
        self.min_seen = 3                       # comparisons that must agree
        self.min_score, self.sure_score = 200.0, 900.0
        self.min_cos, self.max_step = 0.6, 0.18
        self.p_fill = 0.5                       # sightings along the way
        self.fill_r = 20.0                      # ... at most this far off the curve (working px)
        self.shot = 0                           # last shot looked at
        self.job = None

    def step(self, seq):
        """Call once per frame, after the tracker."""
        t = self.trk
        if t.shot_count < self.shot:            # tracker was reset
            self.shot, self.job = t.shot_count, None
        if self.job is None:
            if t.shot_count == self.shot or not t.segments or not t.segments[0].points:
                return
            first = t.segments[0].points[0].seq
            if seq < first + self.wait:
                return
            self.shot = t.shot_count
            self.job = dict(first=first, i=0, after=self.det.grey.astype(np.int16), spots=[])
        if t.shot_count != self.shot:           # the next shot has begun
            self.job = None
            return
        j = self.job
        if j["i"] < len(BASES):
            self._compare(j, int(math.floor(BASES[j["i"]] * self.k + 0.5)))
            j["i"] += 1
            return
        self.job = None
        seg = t.segments[0]
        new = self._fill(j, seg.points)
        if new:
            seg.points[:0] = new
            t.shot_start_seq = new[0].seq
            t.events.append((seq, f"cleaned up the start ({len(new)} frames)"))

    def finish(self, seq):
        """The video ended: do now what was still to come."""
        t = self.trk
        if self.job is None and t.shot_count > self.shot and t.segments and t.segments[0].points \
                and seq >= t.segments[0].points[0].seq + self.wait // 2:
            seq = max(seq, t.segments[0].points[0].seq + self.wait)
            self.step(seq)
        while self.job is not None:
            self.step(seq)

    # ------------------------------------------------------------------
    def _compare(self, j, base):
        buf = {q[0]: q for q in self.det.buf}
        b = j["first"] + base
        if b not in buf or b - 2 not in buf:
            return
        gb = buf[b][1].astype(np.int16)
        g2 = buf[b - 2][1]
        d = gb - j["after"]
        m = cv2.morphologyEx((d > self.thr).astype(np.uint8), cv2.MORPH_OPEN,
                             np.ones((3, 3), np.uint8))
        n, lab, st, ce = cv2.connectedComponentsWithStats(m, connectivity=8)
        sat = None
        for i in range(1, n):
            x, y, w, h, ar = (int(v) for v in st[i])
            if ar < self.min_area or ar > self.max_area_frac * gb.size \
                    or max(w, h) > self.max_aspect * min(w, h) or ar < self.min_fill * w * h:
                continue
            box = (slice(y, y + h), slice(x, x + w))
            on = lab[box] == i
            con = float(d[box][on].mean())
            if con < self.min_con:
                continue
            here = gb[box][on]
            if np.abs(here - g2[box][on]).mean() > 0.15 * con:
                continue                        # moving: a hand, the club
            if sat is None:
                sat = sat_plane(buf[b][2])
            s = float(sat[box][on].mean()) / 255.0
            if s > self.max_sat:
                continue                        # coloured: a sleeve, the club
            last = b                            # last frame it was still there
            for q in range(b, j["first"] + 6):
                if q in buf and np.abs(buf[q][1][box][on] - here).mean() < 0.35 * con:
                    last = q
            asp = max(w, h) / min(w, h)
            sc = con * math.sqrt(ar) * (1.0 - s) * max(0.0, 1.0 - 1.2 * (asp - 1.0))
            cx, cy = float(ce[i][0]), float(ce[i][1])
            for sp in j["spots"]:
                if math.hypot(cx - sp["x"], cy - sp["y"]) <= 6.0:
                    sp["seen"] += 1
                    sp["last"].append(last)
                    if sc > sp["score"]:
                        sp.update(x=cx, y=cy, area=ar, score=sc)
                    break
            else:
                j["spots"].append(dict(x=cx, y=cy, area=ar, score=sc, seen=1, last=[last]))

    def _rest_spot(self, j, pts):
        """The spot the ball left from: (x, y, last frame there), or None."""
        s = self.det.scale
        first = j["first"]
        p0 = ((pts[0].x + 0.5) * s - 0.5, (pts[0].y + 0.5) * s - 0.5)
        m = pts[:5]
        dt = max(1, m[-1].seq - m[0].seq)
        vx, vy = (m[-1].x - m[0].x) * s / dt, (m[-1].y - m[0].y) * s / dt
        speed = math.hypot(vx, vy)
        big = max(self.det.ww, self.det.wh)
        best = None
        for sp in j["spots"]:
            last = sorted(sp["last"])[len(sp["last"]) // 2]
            gap = first - last
            if sp["seen"] < self.min_seen or gap < 0 or gap > self.h_max \
                    or sp["score"] < self.min_score:
                continue
            dx, dy = p0[0] - sp["x"], p0[1] - sp["y"]
            dist = math.hypot(dx, dy)
            near = dist < 0.8 * math.sqrt(sp["area"])
            if not near:
                if dist > self.max_step * big * max(1, gap) / self.k:
                    continue                    # too far to cover in that time
                cos = (dx * vx + dy * vy) / max(1e-6, dist * speed)
                sure = sp["score"] > self.sure_score
                if cos < self.min_cos and not (sure and sp["seen"] >= 4):
                    continue                    # the path doesn't come from there
                if cos >= self.min_cos and not sure and dist < 0.4 * speed * gap:
                    continue
            if best is None or sp["score"] > best[0]:
                best = (sp["score"], near, sp, last)
        if best is None or best[1]:
            return None                         # nothing found, or the path already starts there
        return best[2]["x"], best[2]["y"], best[3]

    def _fill(self, j, pts):
        if len(pts) < 3 or pts[0].seq != j["first"]:
            return []
        rest = self._rest_spot(j, pts)
        if rest is None:
            return []
        s = self.det.scale
        first = j["first"]
        rx, ry, last = (rest[0] + 0.5) / s - 0.5, (rest[1] + 0.5) / s - 0.5, rest[2]
        if last >= first:
            return []
        t0 = last + 0.5 - first                 # it left between two frames
        near = [(p.seq - first, p.x, p.y) for p in pts[:5]]
        found = {}                              # frame -> sighting
        area = float(np.median([p.area for p in pts[:6]]))

        def curve():
            tt = np.array([t0] + [q[0] for q in near] + sorted(found), float)
            w = np.array([3.0, 3.0] + [1.0] * (len(near) - 1) + [2.0] * len(found))
            A = np.vander(tt, 3) * w[:, None]
            out = []
            for a in (0, 1):
                v = np.array([(rx, ry)[a]] + [q[1 + a] for q in near]
                             + [(found[f].x, found[f].y)[a] for f in sorted(found)])
                out.append(np.linalg.lstsq(A, v * w, rcond=None)[0])
            return out

        def at(c, f):
            return (c[0][0] * f * f + c[0][1] * f + c[0][2],
                    c[1][0] * f * f + c[1][1] * f + c[1][2])

        c = curve()
        if self.p_fill < 1:
            for f in range(-1, last - first, -1):
                x, y = at(c, f)
                r = self.fill_r / s
                cands = self.det.detect_past(first + f, (x, y, r))
                best, bd = None, r
                for q in cands or ():
                    if getattr(q, "p", 1.0) < self.p_fill or _shadowy(q) \
                            or not 1 / 8 < q.area / max(1.0, area) < 8:
                        continue
                    d = math.hypot(q.x - x, q.y - y)
                    if d < bd:
                        best, bd = q, d
                if best is not None:
                    found[f] = best
                    c = curve()
        # the curve, shifted to pass exactly through what was seen
        knots = [(t0, rx, ry)] + [(f, found[f].x, found[f].y) for f in sorted(found)] + [near[0]]
        kt = [q[0] for q in knots]
        off = [(q[1] - at(c, q[0])[0], q[2] - at(c, q[0])[1]) for q in knots]
        out = [Point(last, rx, ry, False, area)]
        for f in range(last - first + 1, 0):
            x, y = at(c, f)
            out.append(Point(first + f, x + float(np.interp(f, kt, [o[0] for o in off])),
                             y + float(np.interp(f, kt, [o[1] for o in off])), False, area))
        return out
