"""Turn a run's per-frame log into the numbers that matter."""

import math

import numpy as np


def _pct(a, q):
    return round(float(np.percentile(a, q)), 1) if len(a) else None


def summarize(res, gt=None, impact_seq=None, tol_px=None, kinds=None):
    fr = res["frames"]
    n = len(fr)
    lat = [1000 * (f["t_rendered"] - f["t_capture"]) for f in fr]
    proc = [f["proc_ms"] + f["draw_ms"] for f in fr]
    roi = [f["proc_ms"] for f in fr if f["roi"]]
    full = [f["proc_ms"] for f in fr if not f["roi"]]
    span = fr[-1]["t_rendered"] - fr[0]["t_capture"] if n > 1 else 0
    out = {
        "frames_processed": n,
        "frames_from_source": res["source_captured"],
        "frames_dropped": res["source_captured"] - n,
        "processed_fps": round(n / span, 1) if span else None,
        "source_fps": round(res["fps_source"], 1),
        "latency_ms_capture_to_tracer": {"p50": _pct(lat, 50), "p95": _pct(lat, 95),
                                         "max": round(max(lat), 1) if lat else None},
        "work_ms_per_frame": {"p50": _pct(proc, 50), "p95": _pct(proc, 95)},
        "track_ms_full_frame_scan": _pct(full, 50),
        "track_ms_window_search": _pct(roi, 50),
        "segments": [[s[0][0], s[-1][0], len(s)] for s in res["segments"]],
        "events": res["events"],
    }
    if gt:
        out.update(accuracy(res, gt, impact_seq, tol_px, kinds))
    return out


def accuracy(res, gt, impact_seq=None, tol_px=None, kinds=None):
    """gt: {seq: (x, y)} reference ball positions (full-res px).

    kinds (optional): {seq: "flight" | "roll"} to report the two separately.
    A drawn point counts as wrong if it is further than tol from the reference
    at that frame (reference interpolated between its frames), or if it is
    drawn more than 3 frames before or after the reference path.
    """
    W = res["width"]
    tol = tol_px or 0.012 * W
    drawn = {}
    for seg in res["segments"]:
        for s, x, y in seg:
            drawn[s] = (x, y)
    gs = sorted(gt)
    gmin, gmax = gs[0], gs[-1]

    def ref(s):
        if s in gt:
            return gt[s]
        for a, b in zip(gs, gs[1:]):
            if a < s < b:
                t = (s - a) / float(b - a)
                return (gt[a][0] + t * (gt[b][0] - gt[a][0]),
                        gt[a][1] + t * (gt[b][1] - gt[a][1]))
        return None

    def err(s):
        r = ref(s)
        return None if r is None else math.hypot(drawn[s][0] - r[0], drawn[s][1] - r[1])

    hit = [s for s in gt if s in drawn and err(s) <= tol]
    errs = [err(s) for s in drawn if ref(s) is not None]
    wrong = [s for s in drawn if (ref(s) is not None and err(s) > tol) or
             (ref(s) is None and not (gmin - 3 <= s <= gmax + 3))]
    by_seq = {f["seq"]: f for f in res["frames"]}
    first_draw = next((f for f in res["frames"] if f["trail_pts"] > 0), None)
    o = {
        "gt_frames": len(gt),
        "gt_frames_traced": len(hit),
        "ball_detection_rate": round(len(hit) / len(gt), 3),
        "drawn_points": len(drawn),
        "drawn_points_wrong": len(wrong),
        "wrong_frames": sorted(wrong)[:20],
        "position_error_px": {"median": _pct(errs, 50), "max": round(max(errs), 1) if errs else None},
        "tolerance_px": round(tol, 1),
    }
    if kinds:
        for k in ("flight", "roll"):
            ks = [s for s in gt if kinds.get(s) == k]
            if ks:
                o[f"{k}_frames"] = len(ks)
                o[f"{k}_traced"] = sum(1 for s in ks if s in hit)
    if first_draw is not None:
        ref0 = impact_seq if impact_seq is not None else gmin
        o["first_tracer_frame"] = first_draw["seq"]
        o["first_visible_ball_frame"] = gmin
        o["frames_from_first_visible_to_tracer"] = first_draw["seq"] - gmin
        if ref0 in by_seq:
            o["ms_first_visible_to_tracer_on_screen"] = round(
                1000 * (first_draw["t_rendered"] - by_seq[ref0]["t_capture"]), 1)
    return o
