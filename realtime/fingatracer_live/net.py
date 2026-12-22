"""The patch network: a very small convolutional network that looks at the
picture around a motion blob (patches.py) and says how sure it is that the blob
is the ball. Trained by tools/train_net.py; runs here with NumPy alone and in
the iPhone app with the same arithmetic in C++."""

import base64

import numpy as np

from .patches import SIZE


def _conv(x, w, b):
    """3x3 same-size convolution + ReLU + 2x2 max pool; x is N,H,W,C."""
    n, h, wd, c = x.shape
    p = np.zeros((n, h + 2, wd + 2, c), np.float32)
    p[:, 1:-1, 1:-1] = x
    out = np.broadcast_to(b, (n, h, wd, len(b))).copy()
    for dy in range(3):
        for dx in range(3):
            out += p[:, dy:dy + h, dx:dx + wd] @ w[dy, dx]
    np.maximum(out, 0, out)
    return out.reshape(n, h // 2, 2, wd // 2, 2, len(b)).max(axis=(2, 4))


class PatchNet:
    needs_patches = True

    def __init__(self, d):
        if d.get("size") != SIZE or d.get("version") != 1:
            raise SystemExit("This training file needs a newer Finga Tracer.")
        W = {k: np.frombuffer(base64.b64decode(v["data"]), "<f4").reshape(v["shape"])
             for k, v in d["weights"].items()}
        # torch keeps conv weights as out,in,y,x; here y,x -> in,out
        self.conv = [(W[f"c{i}.weight"].transpose(2, 3, 1, 0).copy(), W[f"c{i}.bias"]) for i in (1, 2, 3)]
        self.fc = [(W[f"f{i}.weight"].T.copy(), W[f"f{i}.bias"]) for i in (1, 2)]
        self.feats = d["feats"]
        self.info = d.get("info", {})

    def predict(self, X, patches):
        """X: N x 12 detector features, patches: N x 4 x SIZE x SIZE uint8."""
        n = len(X)
        if n == 0:
            return np.zeros(0)
        f = np.asarray(X, np.float32)[:, self.feats].copy()
        f[:, 0] /= 6.0
        f[:, 1] /= 4.0
        f[:, 3] = np.log1p(f[:, 3]) / 3.0
        x = np.asarray(patches, np.float32)
        g = x[:, :3]
        g = (g - g.mean(axis=(1, 2, 3), keepdims=True)) / 64.0
        x = np.concatenate([g, x[:, 3:] / 128.0], axis=1).transpose(0, 2, 3, 1)
        for w, b in self.conv:
            x = _conv(x, w, b)
        x = np.concatenate([x.transpose(0, 3, 1, 2).reshape(n, -1), f], axis=1)
        x = np.maximum(x @ self.fc[0][0] + self.fc[0][1], 0)
        z = (x @ self.fc[1][0] + self.fc[1][1])[:, 0]
        return 1.0 / (1.0 + np.exp(-z.astype(np.float64)))
