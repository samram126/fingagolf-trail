"""Measure the live tracer on recorded clips, played back at real speed.

    python -m fingatracer_live.bench clip.mp4 --gt testdata/clip_gt.json

Frames are released on the clip's own clock and dropped if the tracker can't
keep up, so the numbers are what a camera feed would get on this machine.
"""

import argparse
import json

from .app import parser as app_parser, run
from .metrics import summarize


def main():
    p = argparse.ArgumentParser()
    p.add_argument("video")
    p.add_argument("--gt", help="Hand-checked ball positions (JSON).")
    p.add_argument("--fast", action="store_true")
    p.add_argument("--preload", action="store_true")
    p.add_argument("--model"); p.add_argument("--no-model", action="store_true")
    p.add_argument("--p-track")
    p.add_argument("--record")
    p.add_argument("--out", help="Write the summary JSON here.")
    p.add_argument("--work-width", type=int, default=1280)
    a, extra = p.parse_known_args()
    argv = ["--video", a.video, "--no-display", "--work-width", str(a.work_width)]
    if a.fast:
        argv.append("--fast")
    if a.preload:
        argv.append("--preload")
    if a.model:
        argv += ["--model", a.model]
    if a.no_model:
        argv.append("--no-model")
    if a.p_track:
        argv += ["--p-track", a.p_track]
    if a.record:
        argv += ["--record", a.record]
    args = app_parser().parse_args(argv + extra)
    res = run(args)
    gt = kinds = None
    if a.gt:
        g = json.load(open(a.gt))
        gt = {int(k): tuple(v) for k, v in g["points"].items()}
        kinds = {int(k): v for k, v in g.get("kind", {}).items()} or None
    summ = summarize(res, gt, kinds=kinds)
    summ["trail"] = [[[s, round(x, 1), round(y, 1)] for s, x, y in seg]
                     for seg in res["segments"]]
    print(json.dumps(summ, indent=1))
    if a.out:
        json.dump(summ, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
