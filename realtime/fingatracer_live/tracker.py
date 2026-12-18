"""Predict-search-correct tracking of the ball, one frame at a time.

Each candidate track carries a constant-acceleration Kalman filter (position,
velocity, acceleration in x and y). Every frame it:

1. predicts where the ball should be now,
2. looks only for candidates inside a gate around that prediction (the gate
   is the filter's own uncertainty, so it widens when the ball is fast or has
   been missed and tightens when it is behaving),
3. corrects the prediction with the measured position.

A track is only *believed* (confirmed, drawn) once several frames in a row
agree with a smooth, moving path. Random motion — hair, a hand, sensor noise —
does not chain like that. When a believed ball is not found, the filter coasts
for a few frames: those frames are reported as UNCERTAIN and are never drawn.
If it isn't found again the segment ends; the trail keeps only measured points.
"""

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np


def _F(dt=1.0):
    F = np.eye(6)
    F[0, 2] = F[1, 3] = dt
    F[2, 4] = F[3, 5] = dt
    F[0, 4] = F[1, 5] = 0.5 * dt * dt
    return F


F = _F()
_FCACHE = {1: F}


def Fdt(dt):
    """Transition over dt camera frames (dt > 1 when frames were dropped)."""
    dt = max(1, int(dt))
    if dt not in _FCACHE:
        _FCACHE[dt] = _F(dt)
    return _FCACHE[dt]
H = np.zeros((2, 6)); H[0, 0] = H[1, 1] = 1.0


@dataclass
class Point:
    seq: int
    x: float
    y: float
    measured: bool      # False = coasted prediction (uncertain, not drawn)
    area: float = 0.0
    busy: float = 0.0   # recent motion around it (player zone) when measured
    strength: float = 0.0   # peak motion contrast, in units of the noise floor
    p: float = 1.0          # ball classifier's probability for this blob
    contrast: float = 0.0   # brighter (+) or darker (-) than its surroundings
    sat: float = 0.0        # how coloured it is (0 = white/grey)


def _shadowy(c):
    """Darker than its surroundings and keeping the mat's colour."""
    f = getattr(c, "feat", None)
    return f is not None and f[10] < -0.06 and f[9] > 0.33


def _pt(seq, c):
    f = getattr(c, "feat", None)
    return Point(seq, c.x, c.y, True, c.area, c.busy, c.strength, getattr(c, "p", 1.0),
                 float(f[10]) if f is not None else 0.0,
                 float(f[9]) if f is not None else 0.0)


class Track:
    _next = 1

    def __init__(self, seq, c, prev, dt, q_acc):
        self.id = Track._next; Track._next += 1
        vx, vy = (c.x - prev.x) / dt, (c.y - prev.y) / dt
        self.x = np.array([c.x, c.y, vx, vy, 0.0, 0.0])
        sp = math.hypot(vx, vy)
        self.P = np.diag([4, 4, 25 + sp, 25 + sp, 40 + sp, 40 + sp]).astype(float)
        self.q = q_acc
        self.points = [_pt(seq - dt, prev), _pt(seq, c)]
        self.hits = 2
        self.misses = 0
        self.last_seq = seq
        self.anchor = None       # launch event this path left from, if any
        self.n_unclean = int(not getattr(c, "clean", True)) + int(not getattr(prev, "clean", True))
        self.confirmed = False
        self.area = c.area
        self.innov = []
        self.still = 0
        self.ended = None

    # -- Kalman ---------------------------------------------------------
    def predict(self, seq):
        dt = max(1, seq - self.last_seq)
        Fm = Fdt(dt)
        self.x = Fm @ self.x
        q = self.q * (1.0 + 0.02 * self.speed) * dt
        Q = np.diag([0.25, 0.25, 1.0, 1.0, 4.0, 4.0]) * q
        self.P = Fm @ self.P @ Fm.T + Q
        self.last_seq = seq

    @property
    def speed(self):
        return math.hypot(self.x[2], self.x[3])

    @property
    def pos(self):
        return float(self.x[0]), float(self.x[1])

    def meas_sigma(self, c=None):
        size = math.sqrt(max(1.0, (c.area if c else self.area)))
        return max(1.5, 0.12 * size)

    def gate(self, c):
        """Squared Mahalanobis distance of a candidate from the prediction."""
        r = self.meas_sigma(c)
        a = self.P[0, 0] + r * r; b = self.P[0, 1]; d_ = self.P[1, 1] + r * r
        det = a * d_ - b * b
        dx = c.x - self.x[0]; dy = c.y - self.x[1]
        return (d_ * dx * dx - 2 * b * dx * dy + a * dy * dy) / det, None

    def gate_many(self, xs, ys, areas):
        """Vectorised gate for all candidates at once."""
        r2 = np.maximum(1.5, 0.12 * np.sqrt(np.maximum(1.0, areas))) ** 2
        a = self.P[0, 0] + r2; b = self.P[0, 1]; d_ = self.P[1, 1] + r2
        det = a * d_ - b * b
        dx = xs - self.x[0]; dy = ys - self.x[1]
        return (d_ * dx * dx - 2 * b * dx * dy + a * dy * dy) / det

    def search_radius(self):
        sx = math.sqrt(self.P[0, 0]); sy = math.sqrt(self.P[1, 1])
        return 4.0 * max(sx, sy) + 2.0 * math.sqrt(max(1.0, self.area)) + 8.0

    def correct(self, seq, c):
        r = self.meas_sigma(c)
        S = H @ self.P @ H.T + np.eye(2) * r * r
        K = self.P @ H.T @ np.linalg.inv(S)
        z = np.array([c.x, c.y])
        y = z - H @ self.x
        self.innov.append(math.hypot(*y))
        self.x = self.x + K @ y
        self.P = (np.eye(6) - K @ H) @ self.P
        self.points.append(_pt(seq, c))
        self.n_unclean += int(not getattr(c, "clean", True))
        self.hits += 1
        self.misses = 0
        self.area = 0.6 * self.area + 0.4 * c.area
        self.still = self.still + 1 if self.speed < 0.6 else 0

    def coast(self, seq):
        self.misses += 1
        self.points.append(Point(seq, float(self.x[0]), float(self.x[1]), False))

    # -- quality --------------------------------------------------------
    def measured(self):
        return [p for p in self.points if p.measured]

    def looks_like_ball(self, min_travel, min_step=0.0, max_turn_deg=70.0,
                        busy_max=0.03, clear_pts=3, min_contrast=1.8, p_track=None,
                        p_relax=0.85, slow_ok=1.0):
        m = self.measured()
        anchored = self.anchor is not None
        rate_k = 0.35
        if p_track is not None:
            # learned mode: the path must look like a ball to the classifier
            # on average and in its latest frames, AND move like one (the
            # rules below). Only a path it is very sure of may pass through
            # the player's zone.
            ps = [q.p for q in m]
            if np.mean(ps) < p_track or min(ps[-2:]) < 0.5 * p_track:
                return False
            if np.mean(ps) >= p_relax:
                busy_max, min_contrast = 2.0, 0.0
                # a ball the classifier is sure of may be slow (a roll or a
                # putt close to the camera, where it's big and moves little)
                min_step *= slow_ok
                rate_k = 0.35 * slow_ok
            elif self.n_unclean:
                return False
        if anchored and p_track is not None:
            pass
        elif anchored:
            # Seen leaving the spot where the ball sat: it may fly right past
            # the player, so the "clear of the player" tests don't apply. It
            # must still move like a ball, and away from where it sat.
            busy_max = 2.0
            min_contrast = 1.3
            a = self.anchor
            d0 = math.hypot(m[0].x - a.x, m[0].y - a.y)
            d1 = math.hypot(m[-1].x - a.x, m[-1].y - a.y)
            if d1 < d0 + 0.5 * min_travel:
                return False
        elif self.n_unclean and p_track is None:
            return False
        if len(m) < 4:
            return False
        # a shadow: darker than what's around it and keeping the colour of
        # the mat or carpet under it. The ball is white, so it is lighter or
        # colourless. (Its shadow moves just like a ball, so this is the only
        # thing that tells them apart.)
        if np.median([q.contrast for q in m]) < -0.06 and \
                np.median([q.sat for q in m]) > 0.33:
            return False
        # a struck ball is fast when it is first seen (launch or re-entry)
        span = m[-1].seq - m[0].seq
        if span <= 0 or math.hypot(m[-1].x - m[0].x, m[-1].y - m[0].y) / span < min_step:
            return False
        first = self.points.index(m[0])
        if sum(1 for p in self.points[first:] if not p.measured) > 1:
            return False           # at most one miss while confirming
        # a ball moves a good part of its own size each frame; a hand, a
        # sleeve or a shifting edge creeps along by a fraction of its size
        rate = float(np.median([math.hypot(b.x - a.x, b.y - a.y) / (b.seq - a.seq)
                                for a, b in zip(m, m[1:])]))
        diam = float(np.median([math.sqrt(max(1.0, p.area)) for p in m]))
        if rate < rate_k * diam:
            return False
        # The ball must be seen clear of where the player has been moving.
        # A ball launches out of the player's zone and leaves it; hands, hair
        # and club stay inside it. This is what stops body parts that happen
        # to move smoothly for a few frames from ever being drawn.
        if any(p.busy > busy_max for p in m[-clear_pts:]):
            return False
        # A ball stands out from whatever it passes in front of. Flicker on
        # an edge (a trouser leg against a wall) only just clears the noise.
        if np.median([p.strength for p in m]) < min_contrast:
            return False
        # smooth: a quadratic in time fits a real flight closely
        t = np.array([p.seq for p in m], float)
        xs = np.array([p.x for p in m]); ys = np.array([p.y for p in m])
        if len(m) >= 5:
            deg = 2
            rx = xs - np.polyval(np.polyfit(t, xs, deg), t)
            ry = ys - np.polyval(np.polyfit(t, ys, deg), t)
            rms = math.sqrt(float(np.mean(rx * rx + ry * ry)))
            sizes = np.sqrt([max(1.0, p.area) for p in m])
            if rms > 1.5 + 0.12 * float(np.median(sizes)) + 0.08 * float(
                    np.median(np.hypot(np.diff(xs), np.diff(ys)))):
                return False
        travel = math.hypot(m[-1].x - m[0].x, m[-1].y - m[0].y)
        if travel < min_travel:
            return False
        steps = [(b.x - a.x, b.y - a.y) for a, b in zip(m, m[1:])]
        lens = [math.hypot(*s) for s in steps]
        if min(lens) < 0.3 or max(lens) > 6 * max(1.0, np.median(lens)):
            return False
        for (ax, ay), (bx, by) in zip(steps, steps[1:]):
            la, lb = math.hypot(ax, ay), math.hypot(bx, by)
            # steps shorter than a third of the ball are mostly centring
            # jitter (a big, slow ball near the camera), not direction
            if la < max(2.0, diam / 3) or lb < max(2.0, diam / 3):
                continue
            cos = (ax * bx + ay * by) / (la * lb)
            if cos < math.cos(math.radians(max_turn_deg)):
                return False
        if self.innov and np.mean(self.innov[-3:]) > 0.8 * np.median(lens) + 6:
            return False
        return True


@dataclass
class Segment:
    points: list = field(default_factory=list)   # measured Points only
    end_reason: str = ""


class ShotTracker:
    """Turns per-frame candidates into the shot's trail, causally.

    States: IDLE (scanning the whole frame), TRACKING (ball confirmed, search
    only near the prediction), UNCERTAIN (believed ball not found this frame:
    coasting, nothing drawn), WAITING (segment ended — ball left the picture or
    was lost — scanning for it to reappear), DONE (shot finished; trail stays
    up until the next shot starts).
    """

    def __init__(self, fps, frame_w, confirm_hits=None, min_travel_frac=0.012,
                 max_step_frac=0.12, max_coast_s=0.12, reentry_s=1.5,
                 q_acc=0.6, max_tentative=80, min_speed_frac_s=0.18):
        self.fps = fps
        self.W = frame_w
        self.confirm_hits = confirm_hits if confirm_hits else (5 if fps >= 40 else 4)
        self.min_travel = min_travel_frac * frame_w
        self.max_step = max_step_frac * frame_w
        self.min_step = min_speed_frac_s * frame_w / fps   # px per frame
        self.max_coast = max(2, int(round(max_coast_s * fps)))
        self.reentry = max(3, int(round(reentry_s * fps)))
        self.q_acc = q_acc
        self.max_tentative = max_tentative
        self.p_track = None      # set when a ball classifier is in use
        self.p_relax = 0.92      # a path the classifier is this sure of may pass the player
        self.slow_end = 0.0025   # lost slower than this x width per frame = shot over
        self.last_end = None
        self.p_back = 0.3        # lowest ball score accepted when looking back
        self.p_keep = 0.2        # with a classifier: lowest score that extends a ball track
        self.slow_ok = 0.5       # <1: a sure-ball path may move this much slower
        self.fast_confirm = False  # with a classifier, confirm after confirm_hits
        self.use_anchor = False  # tie tracks to rest-spot launch events
        self.launch_window = int(round(1.2 * fps))   # club at address -> strike
        self.launch_r = 0.05 * frame_w
        self.reset()

    def reset(self):
        self.tentative = []
        self.active = None
        self.segments = []
        self.state = "IDLE"
        self.seeds = []          # (seq, candidate) from the last 2 frames
        self.wait_since = None
        self.shot_start_seq = None
        self.first_confirm_seq = None
        self.events = []
        self.history = []        # earlier shots' segments
        self.recent = deque(maxlen=int(1.5 * self.fps))  # (seq, all blobs) for look-back
        self.backfill = True     # on confirming, walk the path back through recent frames

    # ------------------------------------------------------------------
    def search_roi(self, seq=None):
        """(cx, cy, r) for the detector, or None to scan the whole frame."""
        self.next_dt = 1 if (seq is None or self.active is None) else max(1, seq - self.active.last_seq)
        if self.active is not None:
            a = self.active
            Fm = Fdt(self.next_dt)
            cx, cy = (Fm @ a.x)[:2]         # where it should be in this frame
            P = Fm @ a.P @ Fm.T
            r = 4.0 * math.sqrt(max(P[0, 0], P[1, 1])) + 2.0 * math.sqrt(max(1.0, a.area)) + 8.0
            return float(cx), float(cy), min(self.search_radius_cap(), r)
        return None

    def search_radius_cap(self):
        return 0.35 * self.W

    def max_area_hint(self):
        if self.active is None:
            return None
        return max(400.0, 10.0 * self.active.area)

    # ------------------------------------------------------------------
    def _anchor_for(self, seq, c, launches):
        if not self.use_anchor:
            return None
        for L in launches:
            if not (-2 <= seq - L.seq <= self.launch_window):
                continue
            r = max(6.0 * L.r, self.launch_r)
            if (c.x - L.x) ** 2 + (c.y - L.y) ** 2 <= r * r:
                return L
        return None

    def update(self, seq, cands, frame_h, launches=()):
        if self.state == "DONE" and cands:
            pass  # a new shot can start; old trail kept until one confirms
        for t in self.tentative:
            t.predict(seq)
        if self.active is not None:
            self.active.predict(seq)

        used = set()
        # 1) the believed ball gets first pick
        if self.active is not None:
            a = self.active
            best, bd = None, 40.0
            m = a.measured()[-4:]
            recent = [math.hypot(q.x - p.x, q.y - p.y) / max(1, q.seq - p.seq)
                      for p, q in zip(m, m[1:])]
            # a ball doesn't suddenly jump several times further than it has
            # been moving per frame (that is a hand-off to something else)
            max_jump = max(4.0 * float(np.median(recent)), 0.04 * self.W) if recent else None
            px, py = a.pos
            for i, c in enumerate(cands):
                ratio = c.area / max(1.0, a.area)
                if not (0.2 < ratio < 5.0):
                    continue
                if self.p_track is not None and c.p < self.p_keep:
                    continue           # the classifier says this isn't a ball
                if _shadowy(c):
                    continue           # a shadow, not the ball
                if max_jump is not None:
                    gap = max(1, seq - m[-1].seq)
                    if math.hypot(c.x - m[-1].x, c.y - m[-1].y) > max_jump * gap:
                        continue
                d2, _ = a.gate(c)
                if d2 < bd:
                    best, bd = i, d2
            if best is not None:
                a.correct(seq, cands[best]); used.add(best)
                self.segments[-1].points.append(a.points[-1])
                self.state = "TRACKING"
                if a.still >= 5:
                    self._end_active(seq, "stopped")
            else:
                a.coast(seq)
                px, py = a.pos
                out = not (-20 <= px <= self.W + 20 and -20 <= py <= frame_h + 20)
                if out:
                    self._end_active(seq, "left the picture")
                elif a.misses > self.max_coast:
                    self._end_active(seq, "lost")
                else:
                    self.state = "UNCERTAIN"

        # 2) tentative tracks (only while no ball is believed)
        if self.active is None:
            pairs = []
            if cands and self.tentative:
                cx = np.array([c.x for c in cands]); cy = np.array([c.y for c in cands])
                ca = np.array([c.area for c in cands])
                cclean = np.array([getattr(c, "clean", True) for c in cands])
                cshade = ~np.array([_shadowy(c) for c in cands])
                for ti, t in enumerate(self.tentative):
                    ratio = ca / max(1.0, t.area)
                    d2 = t.gate_many(cx, cy, ca)
                    okm = (d2 < 20.0) & (ratio > 0.25) & (ratio < 4.0) & cshade
                    if t.anchor is None and self.p_track is None:
                        okm &= cclean
                    for ci in np.nonzero(okm)[0]:
                        if ci not in used:
                            pairs.append((float(d2[ci]), ti, int(ci)))
            pairs.sort()
            took_t, took_c = set(), set()
            for d2, ti, ci in pairs:
                if ti in took_t or ci in took_c:
                    continue
                took_t.add(ti); took_c.add(ci)
                self.tentative[ti].correct(seq, cands[ci])
            keep = []
            for ti, t in enumerate(self.tentative):
                if ti not in took_t:
                    t.coast(seq)
                if t.misses <= 1 and t.points[-1].seq - t.points[0].seq < 3 * self.fps:
                    keep.append(t)
            self.tentative = keep
            used |= took_c

            # promote the best-qualified tentative track
            def needed(t):
                if self.p_track is not None and self.fast_confirm:
                    return self.confirm_hits          # the classifier vouches for it
                if t.anchor is not None:
                    return max(3, self.confirm_hits - 1)
                if self.state == "WAITING":
                    return self.confirm_hits          # re-entry of this shot
                return self.confirm_hits + 2          # no launch seen: be strict
            ready = [t for t in self.tentative
                     if t.hits >= needed(t) and t.misses == 0
                     and t.looks_like_ball(self.min_travel, self.min_step,
                                           p_track=self.p_track,
                                           p_relax=self.p_relax,
                                           slow_ok=self.slow_ok)]
            if ready and self.state == "WAITING" and self.last_end and self.last_end[1] is not None:
                why, lp, _ = self.last_end
                def plausible(t):
                    f = t.measured()[0]
                    # it reappears near where it was last seen (after a
                    # bounce or a missed stretch) ...
                    if math.hypot(f.x - lp.x, f.y - lp.y) < 0.25 * self.W:
                        return True
                    # ... or comes back in over an edge after leaving
                    e = 0.08 * self.W
                    return why == "left the picture" and \
                        min(f.x, self.W - f.x, f.y, frame_h - f.y) < e
                ready = [t for t in ready if plausible(t)]
            if ready:
                t = max(ready, key=lambda t: (t.hits, -np.mean(t.innov or [0])))
                self._confirm(seq, t)
                used |= took_c

            # 3) new seeds -> new tentative tracks
            if self.active is None:
                new = [c for i, c in enumerate(cands) if i not in used]
                for c in new:
                    for sseq, s in self.seeds:
                        dt = seq - sseq
                        d = math.hypot(c.x - s.x, c.y - s.y)
                        if 1.0 * dt <= d <= self.max_step * dt:
                            ratio = c.area / max(1.0, s.area)
                            if 0.25 < ratio < 4.0:
                                anc = self._anchor_for(sseq, s, launches)
                                if anc is None and self.p_track is None and not (
                                        getattr(c, "clean", True) and getattr(s, "clean", True)):
                                    continue
                                tr = Track(seq, c, s, dt, self.q_acc)
                                tr.anchor = anc
                                self.tentative.append(tr)
                if len(self.tentative) > self.max_tentative:
                    self.tentative.sort(key=lambda t: (-t.hits, -t.points[-1].seq))
                    self.tentative = self.tentative[:self.max_tentative]
                self.seeds = [(q, s) for q, s in self.seeds if seq - q < 2]
                self.seeds += [(seq, c) for c in new]
            else:
                self.seeds = []

        if self.state == "WAITING" and self.wait_since is not None \
                and seq - self.wait_since > self.reentry:
            self.state = "DONE"
            self.events.append((seq, "shot finished"))
        return self.state

    # ------------------------------------------------------------------
    def _confirm(self, seq, t):
        t.confirmed = True
        if self.state in ("IDLE", "DONE"):
            # a new shot: clear the previous trail (kept in history)
            if self.segments:
                self.history.append(self.segments)
            self.segments = []
            self.shot_start_seq = t.points[0].seq
            self.first_confirm_seq = seq
            self.events.append((seq, "ball confirmed"))
        else:
            self.events.append((seq, "ball found again"))
        self.active = t
        pts = [p for p in t.points if p.measured]
        if self.backfill and pts:
            back = self._look_back(pts)
            if back:
                pts = back + pts
                self.events.append((seq, f"found {len(back)} earlier frames"))
                if self.state in ("IDLE", "DONE"):
                    self.shot_start_seq = pts[0].seq
        if t.anchor is not None and self.state != "WAITING" and pts:
            # start the line exactly where the ball sat before it was struck
            a = t.anchor
            pts = [Point(pts[0].seq - 1, a.x, a.y, True, pts[0].area)] + pts
            self.events.append((seq, "launched from rest spot"))
        self.segments.append(Segment(pts))
        self.tentative = []
        self.seeds = []
        self.state = "TRACKING"
        self.wait_since = None

    def remember(self, seq, cands):
        """Keep every blob of recent whole-frame scans for the look-back."""
        self.recent.append((seq, cands))

    def _look_back(self, pts):
        """Once the ball is confirmed, follow its path backwards through the
        last frames, where it was too close to the player or too faint to be
        believed on its own: a smooth fit of the confirmed points says where
        it must have been, and a blob is accepted only right there."""
        frames = {s: c for s, c in self.recent}
        got = list(pts)
        back = []
        misses = 0
        s = got[0].seq - 1
        while s in frames and misses < 2 and len(back) < self.recent.maxlen:
            use = got[:6]
            tt = np.array([q.seq for q in use], float)
            deg = 2 if len(use) >= 5 else 1
            px = float(np.polyval(np.polyfit(tt, [q.x for q in use], deg), s))
            py = float(np.polyval(np.polyfit(tt, [q.y for q in use], deg), s))
            step = math.hypot(use[1].x - use[0].x, use[1].y - use[0].y) / max(1, use[1].seq - use[0].seq)
            diam = math.sqrt(max(1.0, use[0].area))
            r = max(12.0, 0.5 * step, 1.5 * diam)
            best, bd = None, r
            for c in frames[s]:
                if getattr(c, "p", 1.0) < self.p_back or _shadowy(c):
                    continue
                if not (0.25 < c.area / max(1.0, use[0].area) < 4.0):
                    continue
                dd = math.hypot(c.x - px, c.y - py)
                if dd < bd:
                    best, bd = c, dd
            if best is None:
                misses += 1
            else:
                misses = 0
                q = _pt(s, best)
                got.insert(0, q)
                back.insert(0, q)
            s -= 1
        return back

    def _end_active(self, seq, why):
        # drop the coasted tail; keep only measured points
        self.segments[-1].end_reason = why
        self.events.append((seq, f"segment ended: {why}"))
        self.active = None
        self.tentative = []
        self.seeds = []
        m = [p for p in self.segments[-1].points if p.measured][-4:]
        speed = (math.hypot(m[-1].x - m[0].x, m[-1].y - m[0].y)
                 / max(1, m[-1].seq - m[0].seq)) if len(m) >= 2 else 0.0
        self.last_end = (why, m[-1] if m else None, speed)
        if why == "stopped" or (why == "lost" and speed < self.slow_end * self.W):
            # it rolled to a stop (or nearly) and vanished: the shot is over,
            # whatever moves next (a hand picking it up, someone walking) isn't it
            self.state = "DONE"
            self.events.append((seq, "shot finished"))
        else:
            self.state = "WAITING"
            self.wait_since = seq

    # ------------------------------------------------------------------
    def trail(self):
        """Measured points of the current shot, one list per segment."""
        return [[(p.seq, p.x, p.y) for p in s.points] for s in self.segments]

    def all_shots(self):
        return [[[(p.seq, p.x, p.y) for p in s.points] for s in shot]
                for shot in self.history + ([self.segments] if self.segments else [])]

    def current(self):
        if self.active is None:
            return None
        p = self.active.points[-1]
        return p.x, p.y, p.measured
