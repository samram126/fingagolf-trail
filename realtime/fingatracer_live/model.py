"""The learned ball classifier: small gradient-boosted trees, run with NumPy.

Trained (tools/train_model.py) on motion blobs from real fingagolf clips,
labelled ball / not-ball from reference paths. It scores each blob from its
size, shape, contrast against the noise floor, whether it got brighter or
darker, how bright and how colourless it is, how much motion surrounds it and
how much the area has been moving lately. No ML library is needed to run it:
the trees are stored as JSON and evaluated here in a few NumPy operations.
"""

import json
import os

import numpy as np

FEATURES = ["log_area", "aspect", "fill", "contrast_x_noise", "recent_motion",
            "clutter_around", "inside_body", "got_brighter", "brightness",
            "saturation", "local_contrast", "height_in_frame"]

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ball_model.json")


class BallModel:
    def __init__(self, path=DEFAULT_PATH):
        d = json.load(open(path))
        self.base = float(d["baseline"])
        T = d["trees"]
        L = max(len(t["leaf"]) for t in T)

        def pad(key, dtype, fill):
            a = np.full((len(T), L), fill, dtype)
            for i, t in enumerate(T):
                a[i, :len(t[key])] = t[key]
            return a
        # all trees side by side, so one pass per depth level scores them all
        self.feat = pad("feature", np.int64, 0)
        self.thr = pad("threshold", np.float64, 0.0)
        self.left = pad("left", np.int64, 0)
        self.right = pad("right", np.int64, 0)
        self.leaf = pad("leaf", bool, True)
        self.value = pad("value", np.float64, 0.0)
        self.nan_left = pad("nan_left", bool, True)
        self.depth = int(d.get("max_depth", 16)) + 1
        self.info = d.get("info", {})
        self.tix = np.arange(len(T))[:, None]

    def predict(self, X):
        X = np.asarray(X, np.float64)
        n = len(X)
        if n == 0:
            return np.zeros(0)
        idx = np.zeros((len(self.feat), n), np.int64)
        cols = np.arange(n)[None, :]
        t = self.tix
        for _ in range(self.depth):
            live = ~self.leaf[t, idx]
            if not live.any():
                break
            x = X[cols, self.feat[t, idx]]
            go_left = (x <= self.thr[t, idx]) | (np.isnan(x) & self.nan_left[t, idx])
            nxt = np.where(go_left, self.left[t, idx], self.right[t, idx])
            idx = np.where(live, nxt, idx)
        raw = self.base + self.value[t, idx].sum(axis=0)
        return 1.0 / (1.0 + np.exp(-raw))


def load(path=None):
    if path:
        if not os.path.exists(path):
            raise SystemExit(f"Ball model not found: {path}")
    elif os.path.exists(DEFAULT_PATH):
        path = DEFAULT_PATH
    else:
        return None
    with open(path) as fh:
        d = json.load(fh)
    if d.get("type") == "patchnet":
        from .net import PatchNet
        return PatchNet(d)
    return BallModel(path)
