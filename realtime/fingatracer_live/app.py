"""Run the live tracer on a camera or on a clip played back as if live.

    python -m fingatracer_live --camera 0                 # live camera window
    python -m fingatracer_live --video shot.mp4           # clip at its real speed
    python -m fingatracer_live --video shot.mp4 --record out.mp4 --metrics m.json

Threads: capture (camera/decoder) -> process (detect, track, draw) -> display.
Recording, if asked for, is a fourth thread fed from a queue so writing a file
never slows the tracker.
"""

import argparse
import json
import queue
import subprocess
import threading
import time

import numpy as np

from .cleanup import CleanUp
from .detector import MotionDetector
from .render import TrailRenderer
from .restwatch import RestWatch
from .model import load as load_model
from .sources import CameraSource, LiveFileSource
from .tracker import ShotTracker


def ffmpeg_exe():
    """ffmpeg from $FFMPEG, the PATH, or the imageio-ffmpeg package."""
    import os
    import shutil
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise SystemExit("Saving a video needs ffmpeg: pip install imageio-ffmpeg")


class Recorder(threading.Thread):
    def __init__(self, path, w, h, fps):
        super().__init__(daemon=True)
        self.q = queue.Queue(maxsize=240)
        self.proc = subprocess.Popen(
            [ffmpeg_exe(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
             "-s", f"{w}x{h}", "-r", f"{fps:.3f}", "-i", "-", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", path],
            stdin=subprocess.PIPE)
        self.start()

    def run(self):
        while True:
            f = self.q.get()
            if f is None:
                break
            self.proc.stdin.write(f.tobytes())
        self.proc.stdin.close()
        self.proc.wait()

    def put(self, img):
        self.q.put(img)

    def close(self):
        self.q.put(None)
        self.join()


def run(args, on_frame=None):
    if args.camera is not None:
        src = CameraSource(args.camera, args.cam_width, args.cam_height, args.cam_fps)
    else:
        src = LiveFileSource(args.video, realtime=not args.fast,
                             start_frame=args.start_frame,
                             preload=getattr(args, "preload", False))
    src.start()
    first = src.read(timeout=120.0)
    if first is None:
        raise SystemExit("No frames from source.")
    H, W = first.image.shape[:2]
    fps = src.fps
    det = MotionDetector(W, H, work_w=args.work_width)
    det.max_blobs = args.max_blobs
    trk = ShotTracker(fps, W)
    clean = None              # the clean-up pass over each shot's start
    if not args.no_model:
        model = load_model(args.model)
        if model is not None:
            det.model = model
            det.p_min = args.p_min
            det.p_unclean = args.p_unclean   # cluttered blobs only if clearly a ball
            trk.p_track, trk.p_relax = 0.9, 0.92
            if getattr(model, "needs_patches", False):
                trk.use_net_settings()
            if args.p_track is not None:
                trk.p_track = args.p_track
            if args.p_relax is not None:
                trk.p_relax = args.p_relax
            if args.sure_window is not None:
                trk.sure_window = args.sure_window
            trk.fast_confirm = args.fast_confirm
            trk.slow_ok = args.slow_ok
            trk.use_anchor = args.start_spot
            trk.backfill = not args.no_look_back
            trk.window = args.window
            trk.use_hints = args.hints
            det.p_hint = args.p_hint
            trk.back_misses = args.back_misses
            trk.exit_hits = args.exit_hits
            trk.shape_window = args.shape_window
            trk.find_launch = args.find_launch
            trk.bounce = args.bounce
            trk.predict_reentry = args.reentry
            trk.strict_slow = args.strict_slow
            trk.back_area = (1.0 / args.back_area, args.back_area)
            trk.launch_half = args.launch_half
            trk.p_back = args.p_back
            trk.back_polar = args.back_polar
            if args.buffer_look_back and trk.backfill:
                from collections import deque
                det.buf = deque(maxlen=trk.recent.maxlen + 3)
                trk.look = det.detect_past
                if args.clean_up:
                    clean = CleanUp(det, trk)
                    trk.join_gap = int(round(0.3 * fps))
    ren = TrailRenderer(W, H, display_w=args.display_width, color=args.color,
                        thickness=args.thickness, hud=not args.no_hud)
    rec = Recorder(args.record, ren.dw, ren.dh, fps) if args.record else None

    show = None
    if args.display:
        import cv2
        show = cv2

    log = []
    rest = None
    prev1 = prev2 = None
    frame = first
    last_seq = first.seq - 1
    t_start = time.perf_counter()
    lat_hist = []
    while frame is not None:
        t0 = time.perf_counter()
        gap = frame.seq - last_seq - 1
        last_seq = frame.seq
        ready = det.push(frame.image, frame.seq)
        if rest is None:
            rest = RestWatch(det.scale, det.wh, det.ww)
        rest.update(frame.seq, det.grey, active=trk.active is not None)
        launches = rest.recent(frame.seq, trk.launch_window)
        zones = [(L.x, L.y, max(6.0 * L.r, trk.launch_r) + trk.max_step) for L in launches]
        roi = trk.search_roi(frame.seq)
        cands, thr = det.detect(roi=roi, max_area_full=trk.max_area_hint(),
                                suppress_bodies=roi is None, zones=zones,
                                hints=(trk.hints(frame.seq) + trk.reentry_zone(frame.seq))
                                if roi is None else ()) if ready else ([], 0)
        if prev2 is not None and len(cands) <= 6:
            cands = [det.refine(frame.image, prev1, prev2, c) for c in cands]
        if ready and roi is None:
            trk.remember(frame.seq, det.last_all)
        state = trk.update(frame.seq, cands, H, launches)
        if clean is not None:
            clean.step(frame.seq)
        t1 = time.perf_counter()
        segs = trk.trail()
        cur = trk.current()
        stat = None
        if lat_hist:
            stat = "%.0f fps  %.0f ms" % (
                len(lat_hist) / max(1e-6, t1 - t_start), 1000 * np.median(lat_hist[-30:]))
        out = ren.draw(frame.image, segs, state, cur, stat)
        t2 = time.perf_counter()
        lat_hist.append(t2 - frame.t_capture)
        if rec:
            rec.put(out)
        if show:
            show.imshow("Finga Tracer Live", out)
            k = show.waitKey(1) & 0xFF
            if k in (27, ord("q")):
                break
            if k == ord("r"):
                trk.reset()
        t3 = time.perf_counter()
        n_pts = sum(len(s) for s in segs)
        log.append({"seq": frame.seq, "missed_before": gap, "state": state,
                    "roi": bool(roi), "cands": len(cands), "trail_pts": n_pts,
                    "pos": None if cur is None else [round(cur[0], 1), round(cur[1], 1), cur[2]],
                    "t_capture": frame.t_capture, "t_tracked": t1,
                    "t_rendered": t2, "t_shown": t3,
                    "proc_ms": 1000 * (t1 - t0), "draw_ms": 1000 * (t2 - t1)})
        if on_frame:
            on_frame(frame, out, trk)
        if args.max_seconds and t3 - t_start > args.max_seconds:
            break
        if args.end_frame and frame.seq >= args.end_frame:
            break
        prev2, prev1 = prev1, frame.image
        frame = src.read(timeout=2.0)
    if clean is not None:
        clean.finish(last_seq)
    src.stop()
    if rec:
        rec.close()
    if show:
        show.destroyAllWindows()
    return {"fps_source": fps, "width": W, "height": H, "frames": log,
            "segments": [s for shot in trk.all_shots() for s in shot],
            "shots": trk.all_shots(), "events": trk.events,
            "source_dropped": src.dropped, "source_captured": src.captured,
            "wall_s": time.perf_counter() - t_start}


def parser():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--camera", type=int, help="Camera index (0 = default).")
    g.add_argument("--video", help="Clip to play back as if it were live.")
    p.add_argument("--cam-width", type=int); p.add_argument("--cam-height", type=int)
    p.add_argument("--cam-fps", type=float)
    p.add_argument("--fast", action="store_true",
                   help="Clip mode: feed frames as fast as they decode "
                        "(throughput test) instead of at the clip's real speed.")
    p.add_argument("--start-frame", type=int, default=0)
    p.add_argument("--preload", action="store_true",
                   help="Benchmark: decode the clip into memory first, so "
                        "playback behaves like a camera handing over raw frames.")
    p.add_argument("--work-width", type=int, default=1280,
                   help="Detection resolution (px wide).")
    p.add_argument("--display-width", type=int, default=1280,
                   help="Width of the window and of --record output (0 = full size).")
    p.add_argument("--display", dest="display", action="store_true", default=True)
    p.add_argument("--no-display", dest="display", action="store_false")
    p.add_argument("--no-hud", action="store_true")
    p.add_argument("--color", default="red")
    p.add_argument("--thickness", default="medium")
    p.add_argument("--record", help="Also save the traced video here.")
    p.add_argument("--metrics", help="Write per-frame timings and the trail as JSON.")
    p.add_argument("--max-seconds", type=float)
    p.add_argument("--model", help="Ball classifier JSON (default: the bundled one).")
    p.add_argument("--no-model", action="store_true",
                   help="Use the hand-written rules instead of the learned classifier.")
    p.add_argument("--end-frame", type=int, default=0,
                   help="Stop after this frame of a --video clip.")
    p.add_argument("--max-blobs", type=int, default=16,
                   help="Most motion blobs per whole-frame scan given the full ball check.")
    p.add_argument("--no-look-back", action="store_true",
                   help="Don't walk a newly confirmed path back to where it started.")
    p.add_argument("--window", type=int, default=0,
                   help="Confirm a forming track on its latest N points (0 = all).")
    p.add_argument("--hints", action="store_true",
                   help="Never let the blob cap drop a blob a forming track expects.")
    p.add_argument("--p-hint", type=float, default=0.2,
                   help="Blobs where a forming track expects the ball are kept if scored this high.")
    p.add_argument("--buffer-look-back", dest="buffer_look_back", action="store_true", default=True,
                   help="Look back by re-searching the last 1.5 s of buffered frames (default on).")
    p.add_argument("--no-buffer-look-back", dest="buffer_look_back", action="store_false",
                   help="Look back only through blobs already found (uses less memory).")
    p.add_argument("--no-clean-up", dest="clean_up", action="store_false", default=True,
                   help="Don't go back over each shot to fill in the frames right after the hit.")
    p.add_argument("--back-area", type=float, default=6.0,
                   help="Look-back accepts blobs up to this many times bigger/smaller than the path's typical size.")
    p.add_argument("--back-polar", dest="back_polar", action="store_true", default=True,
                   help="Look-back rejects the ball's shadow (darkens the spot, darker than around it) (default on).")
    p.add_argument("--no-back-polar", dest="back_polar", action="store_false",
                   help="Don't apply the shadow check when looking back.")
    p.add_argument("--p-back", type=float, default=0.3,
                   help="Lowest ball score the look-back accepts.")
    p.add_argument("--launch-half", type=float, default=0.3,
                   help="Launch search: x range (fraction of width) either side of where the ball came back in.")
    p.add_argument("--strict-slow", action="store_true",
                   help="Never believe a slow path in the player's zone (a hand placing the ball).")
    p.add_argument("--reentry", action="store_true",
                   help="Predict where a ball that left over the top comes back, and look there first.")
    p.add_argument("--bounce", dest="bounce", action="store_true", default=True,
                   help="After a miss, look near the last spot for a ball that bounced (default on).")
    p.add_argument("--no-bounce", dest="bounce", action="store_false",
                   help="Don't look for bounces.")
    p.add_argument("--find-launch", dest="find_launch", action="store_true", default=True,
                   help="When a shot is first seen coming down from above, look back for the way up (default on).")
    p.add_argument("--no-find-launch", dest="find_launch", action="store_false",
                   help="Don't search for the way up.")
    p.add_argument("--shape-window", type=int, default=0,
                   help="Judge misses and smoothness of a forming track on its latest N points.")
    p.add_argument("--exit-hits", type=int, default=5,
                   help="Draw a forming track that flies out of the picture after this many points (0 = off).")
    p.add_argument("--back-misses", type=int, default=3,
                   help="Look-back stops after this many frames in a row without the ball.")
    p.add_argument("--start-spot", action="store_true",
                   help="Find the ball at rest, and start the line there when it is hit.")
    p.add_argument("--slow-ok", type=float, default=0.5,
                   help="Speed rules scale for paths the classifier is sure of (<1 allows slow rolls).")
    p.add_argument("--fast-confirm", action="store_true",
                   help="Confirm a classifier-backed track 2 frames sooner.")
    p.add_argument("--p-min", type=float, default=0.5,
                   help="Drop whole-frame candidates the classifier scores below this.")
    p.add_argument("--p-unclean", type=float, default=0.95,
                   help="Keep blobs touching other motion only if scored this high.")
    p.add_argument("--sure-window", type=int, default=None,
                   help="Confirm on the last N points when the network is sure of them (0 = off).")
    p.add_argument("--p-relax", type=float, default=None,
                   help="A path scored this high may be drawn near the player.")
    p.add_argument("--p-track", type=float, default=None,
                   help="Average classifier score a path needs to be drawn.")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    res = run(args)
    from .metrics import summarize
    summ = summarize(res)
    print(json.dumps(summ, indent=1))
    if args.metrics:
        with open(args.metrics, "w") as fh:
            json.dump({"summary": summ, **res}, fh)


if __name__ == "__main__":
    main()
