"""Draws the live trail on each frame.

The trail is a short list of measured points, so redrawing it is a single
polyline call — microseconds — rather than any re-processing of video. Points
are drawn the moment the tracker reports them. Only measured points are ever
joined; frames where the ball was predicted but not seen leave a gap.
"""

import os
import sys

import cv2
import numpy as np

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_here, "..", "..", "skill", "fingergolf-trail", "scripts"))
try:   # same colour names and thickness rules as the offline skill
    from trailstyle import parse_color, line_width  # noqa: E402
except Exception:  # pragma: no cover - fallback if the skill folder moved
    def parse_color(s):
        h = s.lstrip("#")
        return (int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16))

    def line_width(frame_w, width_px=None, thickness=None, default="medium"):
        return float(width_px) if width_px else max(2.0, frame_w * 0.0085)


def _smooth(pts):
    """Light 3-point smoothing of interior points (endpoints kept)."""
    if len(pts) < 3:
        return pts
    out = [pts[0]]
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        out.append(((a[0] + 2 * b[0] + c[0]) / 4.0, (a[1] + 2 * b[1] + c[1]) / 4.0))
    out.append(pts[-1])
    return out


class TrailRenderer:
    def __init__(self, full_w, full_h, display_w=1280, color="red",
                 thickness="medium", hud=True):
        self.s = 1.0 if not display_w else min(1.0, display_w / float(max(full_w, full_h)))  # long side fits
        self.dw = int(round(full_w * self.s)); self.dh = int(round(full_h * self.s))
        self.color = parse_color(color)
        self.width = max(2, int(round(line_width(self.dw, None, thickness))))
        self.hud = hud

    def draw(self, bgr, segments, state, current=None, stats=None):
        if self.s != 1.0:
            img = cv2.resize(bgr, (self.dw, self.dh), interpolation=cv2.INTER_LINEAR)
        else:
            img = bgr.copy()
        s = self.s
        last = None
        for seg in segments:
            pts = _smooth([(x * s, y * s) for _, x, y in seg])
            if len(pts) >= 2:
                arr = np.round(np.array(pts) * 4).astype(np.int32)  # 2-bit subpixel
                cv2.polylines(img, [arr], False, self.color, self.width,
                              cv2.LINE_AA, shift=2)
            if pts:
                last = pts[-1]
        if state == "TRACKING" and last is not None:
            cv2.circle(img, (int(last[0]), int(last[1])), int(self.width * 1.2),
                       self.color, -1, cv2.LINE_AA)
        if state == "UNCERTAIN" and current is not None:
            # where the filter *expects* the ball: shown as a question, not a line
            cx, cy = int(current[0] * s), int(current[1] * s)
            cv2.circle(img, (cx, cy), self.width * 3, (0, 220, 255), 1, cv2.LINE_AA)
            cv2.putText(img, "?", (cx + self.width * 3, cy), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (0, 220, 255), 2, cv2.LINE_AA)
        if self.hud:
            col = {"TRACKING": (80, 255, 60), "UNCERTAIN": (0, 220, 255),
                   "WAITING": (0, 220, 255), "IDLE": (200, 200, 200),
                   "DONE": (255, 255, 255)}.get(state, (255, 255, 255))
            txt = state
            if stats:
                txt += "   %s" % stats
            cv2.putText(img, txt, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                        (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(img, txt, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, col, 2,
                        cv2.LINE_AA)
        return img
