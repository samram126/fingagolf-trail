"""Frame sources that behave like a live camera.

Every source runs its own capture thread and hands the processing side only the
*newest* frame. If tracking ever falls behind, old frames are dropped instead of
queueing up, so latency stays bounded rather than growing for the whole shot.
Each frame is stamped with the moment it came off the camera/decoder, which is
what the latency numbers are measured from.
"""

import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Frame:
    seq: int             # index in the source (camera frame counter / file frame)
    image: np.ndarray    # BGR, full resolution
    t_capture: float     # time.perf_counter() when the frame became available
    t_video: float       # seconds since the source started (frame time)


class _Threaded:
    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._latest = None
        self._stopped = False
        self.dropped = 0
        self.captured = 0
        self.fps = 30.0
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _publish(self, frame):
        with self._cond:
            if self._latest is not None:
                self.dropped += 1          # consumer never took the previous one
            self._latest = frame
            self.captured += 1
            self._cond.notify_all()

    def _finish(self):
        with self._cond:
            self._stopped = True
            self._cond.notify_all()

    def read(self, timeout=1.0):
        """Newest frame not yet handed out; None once the source has ended."""
        with self._cond:
            end = time.perf_counter() + timeout
            while self._latest is None and not self._stopped:
                left = end - time.perf_counter()
                if left <= 0:
                    return None
                self._cond.wait(left)
            f, self._latest = self._latest, None
            return f

    @property
    def ended(self):
        with self._lock:
            return self._stopped and self._latest is None

    def stop(self):
        self._stopped = True


class CameraSource(_Threaded):
    """A webcam, capture card or iPhone Continuity Camera (by index)."""

    def __init__(self, index=0, width=None, height=None, fps=None):
        super().__init__()
        self.cap = cv2.VideoCapture(index)
        if not self.cap.isOpened():
            raise SystemExit(f"Could not open camera {index}")
        if width:
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        if height:
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        if fps:
            self.cap.set(cv2.CAP_PROP_FPS, fps)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)   # don't let the driver queue
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0

    def _run(self):
        t0 = time.perf_counter()
        seq = 0
        while not self._stopped:
            ok, img = self.cap.read()
            if not ok:
                break
            now = time.perf_counter()
            self._publish(Frame(seq, img, now, now - t0))
            seq += 1
        self.cap.release()
        self._finish()


class LiveFileSource(_Threaded):
    """Plays a recorded clip *as if it were a camera*.

    Frames are released on the clip's own clock (50 fps footage arrives every
    20 ms), never faster, and never waits for the tracker. If processing is too
    slow the frames it missed are simply gone, exactly as with a real camera.
    This is the honest way to measure real-time behaviour on recorded footage.
    `realtime=False` releases frames as fast as they decode (for benchmarks of
    raw throughput) but still one at a time.
    """

    def __init__(self, path, realtime=True, start_frame=0, preload=False):
        super().__init__()
        self.preloaded = None
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise SystemExit(f"Could not open {path}")
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.realtime = realtime
        self.start_frame = start_frame
        self.n_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self._taken = threading.Event()
        self._taken.set()
        if preload:
            # Benchmark only: decode the clip into memory first so the run
            # measures what a camera (which hands over raw frames) would see,
            # without this machine's software video decoder in the way.
            self.preloaded = []
            while True:
                ok, img = self.cap.read()
                if not ok:
                    break
                self.preloaded.append(img)

    def read(self, timeout=1.0):
        f = super().read(timeout)
        self._taken.set()
        return f

    def _run(self):
        seq = 0
        if self.preloaded is None:
            while seq < self.start_frame:
                if not self.cap.grab():
                    break
                seq += 1
        else:
            seq = self.start_frame
        t0 = time.perf_counter()
        while not self._stopped:
            if self.preloaded is not None:
                if seq >= len(self.preloaded):
                    break
                img = self.preloaded[seq]
            else:
                ok, img = self.cap.read()
                if not ok:
                    break
            if self.realtime:
                due = t0 + (seq - self.start_frame) / self.fps
                delay = due - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
            else:
                # one frame in flight: wait until the consumer took the last
                self._taken.wait(5.0)
                self._taken.clear()
            now = time.perf_counter()
            self._publish(Frame(seq, img, now, seq / self.fps))
            seq += 1
        self.cap.release()
        self._finish()
