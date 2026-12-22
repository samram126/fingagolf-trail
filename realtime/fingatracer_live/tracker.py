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

Once a ball is believed, the frames just before it are re-searched (they are
buffered by the detector): the path is walked back toward the hit, and a shot
first seen coming down from above is linked to the way up it took out of the
picture. Every point added that way was measured in its own frame.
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
    clean: bool = True      # clear of other motion when measured
    up: float = 1.0         # 1 = brighter than what it covers now (a white ball on the mat)


def _shadowy(c):
    """Darker than its surroundings and keeping the mat's colour."""
    f = getattr(c, "feat", None)
    return f is not None and f[10] < -0.06 and f[9] > 0.33


def _pt(seq, c):
    f = getattr(c, "feat", None)
    return Point(seq, c.x, c.y, True, c.area, c.busy, c.strength, getattr(c, "p", 1.0),
                 float(f[10]) if f is not None else 0.0,
                 float(f[9]) if f is not None else 0.0, bool(getattr(c, "clean", True)),
                 float(f[7]) if f is not None else 1.0)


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
        self.bounces = 0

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

    def restart(self, seq, c):
        """Re-start the motion model from the last measured point (bounce)."""
        L = [p for p in self.points if p.measured][-1]
        dt = max(1, seq - L.seq)
        vx, vy = (c.x - L.x) / dt, (c.y - L.y) / dt
        sp = math.hypot(vx, vy)
        self.x = np.array([c.x, c.y, vx, vy, 0.0, 0.0])
        self.P = np.diag([4, 4, 25 + sp, 25 + sp, 40 + sp, 40 + sp]).astype(float)
        self.points.append(_pt(seq, c))
        self.n_unclean += int(not getattr(c, "clean", True))
        self.hits += 1
        self.misses = 0
        self.last_seq = seq
        self.area = 0.6 * self.area + 0.4 * c.area
        self.still = 0

    def coast(self, seq):
        self.misses += 1
        self.points.append(Point(seq, float(self.x[0]), float(self.x[1]), False))

    # -- quality --------------------------------------------------------
    def measured(self):
        return [p for p in self.points if p.measured]

    # self.why names the first test a path failed (debugging aid)
    def looks_like_ball(self, min_travel, min_step=0.0, max_turn_deg=70.0,
                        busy_max=0.03, clear_pts=3, min_contrast=1.8, p_track=None,
                        p_relax=0.85, slow_ok=1.0, window=0, shape_window=0,
                        strict_slow=False):
        # judge the latest stretch only: a ball that came out of the
        # player's clutter has an untidy beginning, which the look-back
        # re-checks frame by frame once the path is believed
        m = self.measured()[-window:] if window else self.measured()
        n_unclean = sum(1 for q in m if not q.clean) if window else self.n_unclean
        anchored = self.anchor is not None
        rate_k = 0.35
        busy_strict, step_strict = busy_max, min_step
        if p_track is not None:
            # learned mode: the path must look like a ball to the classifier
            # on average and in its latest frames, AND move like one (the
            # rules below). Only a path it is very sure of may pass through
            # the player's zone.
            ps = [q.p for q in m]
            if np.mean(ps) < p_track or min(ps[-2:]) < 0.5 * p_track:
                self.why = "rule1"
                return False
            if np.mean(ps) >= p_relax:
                busy_max, min_contrast = 2.0, 0.0
                # a ball the classifier is sure of may be slow (a roll or a
                # putt close to the camera, where it's big and moves little)
                min_step *= slow_ok
                rate_k = 0.35 * slow_ok
            elif n_unclean:
                self.why = "rule2"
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
                self.why = "rule3"
                return False
        elif n_unclean and p_track is None:
            self.why = "rule4"
            return False
        if len(m) < 4:
            self.why = "rule5"
            return False
        # a shadow: darker than what's around it and keeping the colour of
        # the mat or carpet under it. The ball is white, so it is lighter or
        # colourless. (Its shadow moves just like a ball, so this is the only
        # thing that tells them apart.)
        if np.median([q.contrast for q in m]) < -0.06 and \
                np.median([q.sat for q in m]) > 0.33:
            self.why = "rule6"
            return False
        # a struck ball is fast when it is first seen (launch or re-entry)
        span = m[-1].seq - m[0].seq
        if span <= 0 or math.hypot(m[-1].x - m[0].x, m[-1].y - m[0].y) / span < min_step:
            self.why = "rule7"
            return False
        # misses and smoothness may be judged on the latest stretch only: a
        # long path can include a frame where the ball was hidden, and a long
        # roll after a bounce isn't one parabola
        ms = m[-shape_window:] if shape_window else m
        first = self.points.index(ms[0])
        if sum(1 for p in self.points[first:] if not p.measured) > 1:
            self.why = "rule8"
            return False           # at most one miss while confirming
        # a ball moves a good part of its own size each frame; a hand, a
        # sleeve or a shifting edge creeps along by a fraction of its size
        rate = float(np.median([math.hypot(b.x - a.x, b.y - a.y) / (b.seq - a.seq)
                                for a, b in zip(m, m[1:])]))
        diam = float(np.median([math.sqrt(max(1.0, p.area)) for p in m]))
        if rate < rate_k * diam:
            self.why = "rule9"
            return False
        # The ball must be seen clear of where the player has been moving.
        # A ball launches out of the player's zone and leaves it; hands, hair
        # and club stay inside it. This is what stops body parts that happen
        # to move smoothly for a few frames from ever being drawn.
        if strict_slow and rate < step_strict:
            # slow AND in the player's zone: a hand or club moving the ball
            # into place, not a struck ball. Slow is fine away from the
            # player (a roll), and near the player only fast is.
            busy_max = busy_strict
        if any(p.busy > busy_max for p in m[-clear_pts:]):
            self.why = "rule10"
            return False
        # A ball stands out from whatever it passes in front of. Flicker on
        # an edge (a trouser leg against a wall) only just clears the noise.
        if np.median([p.strength for p in m]) < min_contrast:
            self.why = "rule11"
            return False
        # smooth: a quadratic in time fits a real flight closely
        t = np.array([p.seq for p in ms], float)
        xs = np.array([p.x for p in ms]); ys = np.array([p.y for p in ms])
        if len(ms) >= 5:
            deg = 2
            rx = xs - np.polyval(np.polyfit(t, xs, deg), t)
            ry = ys - np.polyval(np.polyfit(t, ys, deg), t)
            rms = math.sqrt(float(np.mean(rx * rx + ry * ry)))
            sizes = np.sqrt([max(1.0, p.area) for p in ms])
            if rms > 1.5 + 0.12 * float(np.median(sizes)) + 0.08 * float(
                    np.median(np.hypot(np.diff(xs), np.diff(ys)))):
                self.why = "rule12"
                return False
        travel = math.hypot(m[-1].x - m[0].x, m[-1].y - m[0].y)
        if travel < min_travel:
            self.why = "rule13"
            return False
        steps = [(b.x - a.x, b.y - a.y) for a, b in zip(m, m[1:])]
        lens = [math.hypot(*s) for s in steps]
        if min(lens) < 0.3 or max(lens) > 6 * max(1.0, np.median(lens)):
            self.why = "rule14"
            return False
        for (ax, ay), (bx, by) in zip(steps, steps[1:]):
            la, lb = math.hypot(ax, ay), math.hypot(bx, by)
            # steps shorter than a third of the ball are mostly centring
            # jitter (a big, slow ball near the camera), not direction
            if la < max(2.0, diam / 3) or lb < max(2.0, diam / 3):
                continue
            cos = (ax * bx + ay * by) / (la * lb)
            if cos < math.cos(math.radians(max_turn_deg)):
                self.why = "rule15"
                return False
        if self.innov and np.mean(self.innov[-3:]) > 0.8 * np.median(lens) + 6:
            self.why = "rule16"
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
        # with the patch network: a path that fails as a whole may still pass
        # on its last this-many points if the network is sure of every one of
        # them (an early miss or a bounce no longer blocks it). 0 = off.
        self.sure_window = 0
        self.p_window = 0.95     # how sure (average over the window)
        self.win_slow = 1.0      # speed limits are multiplied by this there
        self.window = 0          # >0: confirm on the latest this-many points
        self.edge_exit = True    # a ball last seen at the edge heading out has left
        self.jump_gap_cap = 3    # a re-found ball may be at most this many frames' moves away
        self.strict_slow = False # a slow path near the player is never believed
        self.predict_reentry = False     # predict where a ball that went out the top comes back
        self.reentry_hits = 3
        self.reentry_pred = None
        self.bounce = False      # recover the ball near its last spot after a bounce
        self.p_bounce = 0.9
        self.find_launch = False # search back for a ball that went out the top
        self.p_launch = 0.5      # ... blobs at least this ball-like
        self.p_launch_mean = 0.7
        self.launch_min = 5      # ... and a path at least this long
        self.launch_half = 0.3   # ... within this x width of where it came back in
        self.back_polar = False  # look-back: the same brighter/darker change as the ball, never darker than around it
        self.back_dark = -0.03
        # the polarity/darkness tests above are for the ball's shadow, which is
        # on the mat and keeps its colour; a ball against a bright ceiling can
        # darken its spot too, so only test blobs coloured like the mat
        self.back_polar_sat = 0.33
        self.back_area = (0.25, 4.0)  # look-back: size range vs the path's typical size
        self.frame_h = None
        self.shape_window = 0    # >0: misses and smoothness judged on the latest this-many
        self.look = None         # look(seq, (x, y, r)) -> blobs in a buffered frame
        self.back_misses = 2     # look-back gives up after this many empty frames
        self.use_hints = False   # tell the detector where forming tracks go next
        self.exit_hits = 0       # >0: a forming track that leaves the picture with this many points may be drawn
        self.join_gap = 0        # >0: join two stretches of a shot at most this many frames apart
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
        self.shot_count = 0      # shots started since the last reset
        self.recent = deque(maxlen=int(1.5 * self.fps))
        self._back_floor = -10 ** 9  # (seq, all blobs) for look-back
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
            if self.bounce:
                # also cover the ball's last seen spot: after a bounce or a
                # deflection it is near there, not where the old path pointed
                L, R = self._bounce_zone(a, seq or a.last_seq + 1)
                d = math.hypot(L.x - cx, L.y - cy)
                if d + R > r:
                    cx, cy = (cx + L.x) / 2.0, (cy + L.y) / 2.0
                    r = d / 2.0 + max(r, R)
            return float(cx), float(cy), min(self.search_radius_cap(), r)
        return None

    def _heading_out(self, a, frame_h):
        m = a.measured()[-3:]
        if len(m) < 2:
            return False
        L, P = m[-1], m[0]
        dt = max(1, L.seq - P.seq)
        vx, vy = (L.x - P.x) / dt, (L.y - P.y) / dt
        step = math.hypot(vx, vy)
        reach = 1.5 * step + 0.5 * math.sqrt(max(1.0, L.area))
        return (L.y < reach and vy < 0) or (frame_h - L.y < reach and vy > 0) or \
            (L.x < reach and vx < 0) or (self.W - L.x < reach and vx > 0)

    def _bounce_zone(self, a, seq):
        m = a.measured()
        L = m[-1]
        q = m[-4:]
        sp = float(np.median([math.hypot(y.x - x.x, y.y - x.y) / max(1, y.seq - x.seq)
                              for x, y in zip(q, q[1:])])) if len(q) >= 2 else 0.0
        gap = max(1, seq - L.seq)
        return L, max(1.5 * sp * gap, 0.02 * self.W)

    def _bounce_pick(self, seq, a, cands, used):
        """The ball wasn't where its path said: did it bounce? Take a sure
        ball near where it was last seen, moving no faster than before."""
        L, R = self._bounce_zone(a, seq)
        m = a.measured()[-4:]
        if len(m) < 3:
            return None
        vy = (m[-1].y - m[0].y) / max(1, m[-1].seq - m[0].seq)
        sp = math.hypot(m[-1].x - m[0].x, m[-1].y - m[0].y) / max(1, m[-1].seq - m[0].seq)
        if vy <= 0.5:
            return None                        # only a ball coming down bounces
        best, bp = None, self.p_bounce
        for i, c in enumerate(cands):
            if i in used or _shadowy(c):
                continue
            if getattr(c, "p", 1.0) < bp:
                continue
            if not (0.25 < c.area / max(1.0, a.area) < 4.0):
                continue
            if math.hypot(c.x - L.x, c.y - L.y) > R:
                continue
            if c.busy > 0.1 or not getattr(c, "clean", True):
                continue                       # not near the player
            gap = max(1, seq - L.seq)
            if math.hypot(c.x - L.x, c.y - L.y) / gap > 1.2 * sp + 2.0:
                continue                       # a bounce doesn't speed it up
            best, bp = i, getattr(c, "p", 1.0)
        return best

    def _left_frame(self, t, frame_h):
        """The track's prediction is outside the picture and it was last seen
        near that edge, heading out."""
        px, py = t.pos
        if -10 <= px <= self.W + 10 and -10 <= py <= frame_h + 10:
            return False
        m = [q for q in t.points if q.measured]
        if len(m) < 2:
            return False
        last = m[-1]
        step = math.hypot(last.x - m[-2].x, last.y - m[-2].y) / max(1, last.seq - m[-2].seq)
        edge = min(last.x, self.W - last.x, last.y, frame_h - last.y)
        return edge < max(3.0 * step, 0.03 * self.W)

    def hints(self, seq):
        """Where each forming (tentative) track expects the ball this frame."""
        if not self.use_hints or self.active is not None:
            return []
        out = []
        for t in self.tentative:
            Fm = Fdt(max(1, seq - t.last_seq))
            x = Fm @ t.x
            P = Fm @ t.P @ Fm.T
            r = 3.0 * math.sqrt(max(P[0, 0], P[1, 1])) + math.sqrt(max(1.0, t.area)) + 6.0
            out.append((float(x[0]), float(x[1]), min(r, 0.08 * self.W)))
        return out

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

    def use_net_settings(self):
        """Thresholds for the patch network (net.py). It is right far more
        often than the old classifier, so it needs less proof from the path."""
        self.p_track, self.p_relax = 0.75, 0.85
        self.sure_window, self.p_window, self.win_slow = 6, 0.95, 0.4

    def _looks(self, t):
        kw = dict(p_track=self.p_track, p_relax=self.p_relax,
                  shape_window=self.shape_window, strict_slow=self.strict_slow)
        if t.looks_like_ball(self.min_travel, self.min_step, slow_ok=self.slow_ok,
                             window=self.window, **kw):
            return True
        n = self.sure_window
        if not n or self.p_track is None:
            return False
        m = t.measured()[-n:]
        if len(m) < n or sum(q.p for q in m) / n < self.p_window:
            return False
        return t.looks_like_ball(self.min_travel, self.min_step,
                                 slow_ok=self.slow_ok * self.win_slow, window=n, **kw)

    def update(self, seq, cands, frame_h, launches=()):
        self.frame_h = frame_h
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
                    if math.hypot(c.x - m[-1].x, c.y - m[-1].y) > max_jump * min(gap, self.jump_gap_cap):
                        continue
                d2, _ = a.gate(c)
                if d2 < bd:
                    best, bd = i, d2
            bounced = False
            if best is None and self.bounce and a.bounces < 2 and a.misses <= 1:
                best = self._bounce_pick(seq, a, cands, used)
                bounced = best is not None
            if best is not None:
                if bounced:
                    a.bounces += 1
                    a.restart(seq, cands[best])
                    self.events.append((seq, "bounce"))
                else:
                    a.correct(seq, cands[best])
                used.add(best)
                self.segments[-1].points.append(a.points[-1])
                self.state = "TRACKING"
                if a.still >= 5:
                    self._end_active(seq, "stopped")
            else:
                a.coast(seq)
                px, py = a.pos
                if self.edge_exit and self._heading_out(a, frame_h):
                    # last seen right at the edge, moving out: it's gone,
                    # don't let the widening search grab something else
                    px = py = -10 ** 6
                out = not (-20 <= px <= self.W + 20 and -20 <= py <= frame_h + 20)
                if out and self.bounce:
                    # only call it gone if it was last seen heading out near an edge
                    L = a.measured()[-1]
                    out = min(L.x, self.W - L.x, L.y, frame_h - L.y) < 0.06 * self.W
                    if not out and a.misses > self.max_coast:
                        self._end_active(seq, "lost")
                        out = None
                if out is None:
                    pass
                elif out:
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
            exited = []
            for ti, t in enumerate(self.tentative):
                if ti not in took_t:
                    t.coast(seq)
                    if self.exit_hits and self._left_frame(t, frame_h):
                        exited.append(t)
                        continue
                if t.misses <= 1 and t.points[-1].seq - t.points[0].seq < 3 * self.fps:
                    keep.append(t)
            self.tentative = keep
            if exited and self.state in ("IDLE", "DONE"):
                # A path that flew out of the picture before it had been seen
                # long enough to be believed (a ball hit high, out the top):
                # judge it now that it's complete, and draw it if it's a ball.
                ok = [t for t in exited
                      if sum(1 for q in t.points if q.measured) >= self.exit_hits
                      and self._looks(t)]
                if ok:
                    t = max(ok, key=lambda t: t.hits)
                    # drop the coasted exit frame(s) before confirming
                    while t.points and not t.points[-1].measured:
                        t.points.pop()
                    self._confirm(seq, t)
                    self.events.append((seq, "ball left the picture before it was confirmed"))
                    self._end_active(seq, "left the picture")
            used |= took_c

            # promote the best-qualified tentative track
            def needed(t):
                if self.p_track is not None and self.fast_confirm:
                    return self.confirm_hits          # the classifier vouches for it
                if t.anchor is not None:
                    return max(3, self.confirm_hits - 1)
                if self.state == "WAITING":
                    if self.predict_reentry and self._near_reentry(t):
                        return self.reentry_hits      # back where predicted
                    return self.confirm_hits          # re-entry of this shot
                return self.confirm_hits + 2          # no launch seen: be strict
            ready = [t for t in self.tentative
                     if t.hits >= needed(t) and t.misses == 0
                     and self._looks(t)]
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
            self.shot_count += 1
            self.shot_start_seq = t.points[0].seq
            self.first_confirm_seq = seq
            self.events.append((seq, "ball confirmed"))
        else:
            self.events.append((seq, "ball found again"))
        self.active = t
        self._back_floor = -10 ** 9
        self.reentry_pred = None if self.state != "WAITING" else self.reentry_pred
        if self.state == "WAITING" and self.segments and self.segments[-1].points:
            # found again: the look-back may not reach into the stretch the
            # previous segment already drew (that's where it lost the ball)
            self._back_floor = self.segments[-1].points[-1].seq
        pts = [p for p in t.points if p.measured]
        if self.window:
            pts = pts[-self.window:]
        if self.backfill and pts:
            back = self._look_back(pts)
            if back:
                pts = back + pts
                self.events.append((seq, f"found {len(back)} earlier frames"))
                if self.state in ("IDLE", "DONE"):
                    self.shot_start_seq = pts[0].seq
        launch = []
        if self.find_launch and self.look is not None and pts and \
                self.state in ("IDLE", "DONE"):
            launch = self._find_launch(pts)
            if launch:
                self.events.append((seq, f"found the way up ({len(launch)} frames)"))
                self.shot_start_seq = launch[0].seq
        if t.anchor is not None and self.state != "WAITING" and pts:
            # start the line exactly where the ball sat before it was struck
            a = t.anchor
            pts = [Point(pts[0].seq - 1, a.x, a.y, True, pts[0].area)] + pts
            self.events.append((seq, "launched from rest spot"))
        if launch:
            self.segments.append(Segment(launch, "left the picture"))
        if self._joins(pts):
            # lost for a moment and found again: one line, not two
            prev = self.segments[-1]
            a, b = prev.points[-1], pts[0]
            for s in range(a.seq + 1, b.seq):
                f = (s - a.seq) / (b.seq - a.seq)
                prev.points.append(Point(s, a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f, False, a.area))
            prev.points += pts
            prev.end_reason = ""
            self.events.append((seq, f"joined a gap of {b.seq - a.seq - 1} frames"))
        else:
            self.segments.append(Segment(pts))
        self.tentative = []
        self.seeds = []
        self.state = "TRACKING"
        self.wait_since = None

    def _joins(self, pts):
        """Is this path the same flight as the one just lost? Only a short gap,
        with both ends well inside the picture, that the ball could cover."""
        if self.state != "WAITING" or not self.join_gap or not self.segments or not pts:
            return False
        prev = self.segments[-1]
        if prev.end_reason != "lost" or not prev.points:
            return False
        a, b = prev.points[-1], pts[0]
        gap = b.seq - a.seq
        if not 1 <= gap <= self.join_gap:
            return False
        e = 0.03 * self.W
        if any(min(q.x, self.W - q.x, q.y, self.frame_h - q.y) < e for q in (a, b)):
            return False
        sp = 0.0
        for m in (prev.points[-4:], pts[:4]):
            if len(m) >= 2:
                sp = max(sp, math.hypot(m[-1].x - m[0].x, m[-1].y - m[0].y) / max(1, m[-1].seq - m[0].seq))
        return math.hypot(b.x - a.x, b.y - a.y) <= (2.0 * sp + 0.002 * self.W) * gap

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
        limit = self.recent.maxlen
        floor = self._back_floor
        while s > floor and misses < self.back_misses and len(back) < limit and got[0].seq - s <= limit:
            use = got[:6]
            tt = np.array([q.seq for q in use], float)
            deg = 2 if len(use) >= 5 else 1
            px = float(np.polyval(np.polyfit(tt, [q.x for q in use], deg), s))
            py = float(np.polyval(np.polyfit(tt, [q.y for q in use], deg), s))
            step = math.hypot(use[1].x - use[0].x, use[1].y - use[0].y) / max(1, use[1].seq - use[0].seq)
            diam = math.sqrt(max(1.0, use[0].area))
            r = max(12.0, 0.5 * step, 1.5 * diam) * (1.0 + 0.5 * misses)
            if self.look is not None:
                cands = self.look(s, (px, py, r + 2.0 * diam))
            else:
                cands = frames.get(s)
            if cands is None:
                break                  # older than the buffer
            best, bd = None, r
            # motion blobs of one ball vary a lot in size (blur, overlap with
            # its own wake), so compare with the typical size, loosely
            ref = float(np.median([q.area for q in use]))
            polar = float(np.mean([q.up for q in use])) if self.back_polar else None
            for c in cands:
                if getattr(c, "p", 1.0) < self.p_back or _shadowy(c):
                    continue
                f = getattr(c, "feat", None)
                if polar is not None and f is not None and f[9] > self.back_polar_sat and (
                        (polar >= 0.5 and f[7] < 0.5) or (polar < 0.5 and f[7] >= 0.5)
                        or f[10] < self.back_dark):
                    # it darkened the spot while the ball brightens it, or it is
                    # darker than its surroundings: the ball's shadow
                    continue
                if not (self.back_area[0] < c.area / max(1.0, ref) < self.back_area[1]):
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

    def _find_launch(self, pts):
        """The shot was first seen coming down from above the picture: it was
        hit up and out of the top a moment earlier. Look back through the
        buffered frames near the top edge, above where it came in, for the
        ball going up, then follow that path back down toward the hit."""
        H = self.frame_h
        first = pts[0]
        m = pts[:4]
        if len(m) < 3 or first.y > 0.12 * H or m[-1].y <= first.y:
            return []                      # didn't come in over the top
        v_in = math.hypot(m[-1].x - first.x, m[-1].y - first.y) / max(1, m[-1].seq - first.seq)
        half = self.launch_half * self.W
        prev = None                        # (seq, cands) of the later frame
        s = first.seq - 1
        stop = first.seq - self.recent.maxlen
        while s > stop:
            cands = self.look(s, (first.x - half, 0.0, first.x + half, 0.2 * H))
            if cands is None:
                break
            cands = [c for c in cands if getattr(c, "p", 1.0) >= self.p_launch
                     and not _shadowy(c) and c.y < 0.2 * H
                     and 0.25 < c.area / max(1.0, first.area) < 4.0]
            if prev is not None and cands and prev[1]:
                best = None
                for c1 in prev[1]:         # later frame: higher up
                    for c0 in cands:       # earlier frame: lower, going up
                        d = math.hypot(c1.x - c0.x, c1.y - c0.y)
                        if c0.y - c1.y < 2.0 or not (0.3 * v_in <= d <= 3.0 * v_in):
                            continue
                        sc = c0.p + c1.p - abs(d - v_in) / max(1.0, v_in)
                        if best is None or sc > best[0]:
                            best = (sc, c0, c1)
                if best is not None:
                    seed = [_pt(s, best[1]), _pt(s + 1, best[2])]
                    chain = self._look_back(seed) + seed
                    if len(chain) >= self.launch_min and \
                            np.mean([q.p for q in chain]) >= self.p_launch_mean and \
                            self._heads_out_top(chain, v_in):
                        return chain
            prev = (s, cands)
            s -= 1
        return []

    def _heads_out_top(self, chain, v_in):
        """A launch must climb steadily and reach the top edge within a
        couple of frames of its last sighting."""
        a, b = chain[-3], chain[-1]
        vy = (b.y - a.y) / max(1, b.seq - a.seq)
        if vy > -max(2.0, 0.2 * v_in):
            return False                      # not climbing
        return b.y + 3.0 * vy <= 0.0          # out over the top within 3 frames

    def _predict_reentry(self, seq):
        """The ball went out over the top: it will come back down along the
        top edge, drifting sideways the way it was going. (How long it stays
        out can't be told from the picture reliably, so the whole wait is
        covered.) Remember that stretch of the top edge."""
        self.reentry_pred = None
        if not self.segments:
            return
        m = [p for p in self.segments[-1].points if p.measured][-6:]
        if len(m) < 3:
            return
        L = m[-1]
        if L.y > 0.08 * self.frame_h:
            return                              # not out over the top
        vx = (m[-1].x - m[0].x) / max(1, m[-1].seq - m[0].seq)
        x_far = L.x + vx * 0.8 * self.fps       # where sideways drift could take it
        lo, hi = sorted((L.x, x_far))
        pad = 0.08 * self.W
        self.reentry_pred = (L.seq, max(0.0, lo - pad), min(float(self.W), hi + pad))
        self.events.append((seq, f"watching the top edge for it, x {lo - pad:.0f}-{hi + pad:.0f}"))

    def reentry_zone(self, seq):
        """Circles along the top edge where the ball should come back in."""
        if not self.predict_reentry or self.state != "WAITING" or not self.reentry_pred:
            return []
        _, x0, x1 = self.reentry_pred
        r = 0.06 * self.W
        n = max(1, int(math.ceil((x1 - x0) / r)))
        return [(x0 + (i + 0.5) * (x1 - x0) / n, 0.05 * self.frame_h, r) for i in range(n)]

    def _near_reentry(self, t):
        if not self.reentry_pred:
            return False
        _, x0, x1 = self.reentry_pred
        m = t.measured()
        f = m[0]
        return x0 <= f.x <= x1 and f.y < 0.25 * self.frame_h and m[-1].y > f.y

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
            if self.predict_reentry and why == "left the picture":
                self._predict_reentry(seq)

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
