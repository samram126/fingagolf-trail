#!/usr/bin/env python3
"""Train the patch network (fingatracer_live/net.py) from build_patches.py sets.

    python3 tools/train_net.py ds/*.npz --out ball_net.json
    python3 tools/train_net.py ds/*.npz --folds 5 --fold 0 --fold-dir nets/   # held-out

Every example is tilted, mirrored, zoomed, shifted and re-lit each time it is
used, and some balls are drawn onto other backgrounds, so the network learns the
ball itself and not one camera position. Needs PyTorch for training only."""
import argparse, base64, json, math, os, re, time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as TF

BIG, SIZE = 48, 32
# indices into the detector's 12 features; height in frame and absolute
# brightness are left out on purpose (they describe the camera, not the ball)
FEATS = [0, 1, 2, 3, 4, 5, 6, 7, 10]
C1, C2, C3, HID = 12, 24, 32, 48


def feats(F):
    f = F[:, FEATS].astype(np.float32).copy()
    f[:, 0] /= 6.0; f[:, 1] /= 4.0; f[:, 3] = np.log1p(f[:, 3]) / 3.0
    return f


class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.c1 = nn.Conv2d(4, C1, 3, padding=1)
        self.c2 = nn.Conv2d(C1, C2, 3, padding=1)
        self.c3 = nn.Conv2d(C2, C3, 3, padding=1)
        self.f1 = nn.Linear(C3 * 16 + len(FEATS), HID)
        self.f2 = nn.Linear(HID, 1)
        self.drop = nn.Dropout(0.3)

    def forward(self, x, f):
        for c in (self.c1, self.c2, self.c3):
            x = TF.max_pool2d(TF.relu(c(x)), 2)
        x = torch.cat([x.flatten(1), f], 1)
        return self.f2(self.drop(TF.relu(self.f1(self.drop(x))))).squeeze(1)


def prep(x):
    """uint8-range patch -> network input: greys relative to the patch's own
    average (so overall exposure doesn't matter), colourfulness 0-1."""
    g = x[:, :3]
    m = g.mean(dim=(1, 2, 3), keepdim=True)
    return torch.cat([(g - m) / 64.0, x[:, 3:4] / 128.0], 1)


def augment(x, f, y, rng_bg):
    n = len(x)
    # some balls are drawn: a lit, blurred disc pasted on a not-ball background
    syn = (y > .5) & (torch.rand(n) < 0.2)
    k = int(syn.sum())
    if k and len(rng_bg):
        bg = rng_bg[torch.randint(len(rng_bg), (k,))].float()
        yy, xx = torch.meshgrid(torch.arange(BIG) - 23.5, torch.arange(BIG) - 23.5, indexing="ij")
        r = torch.exp(torch.empty(k).uniform_(math.log(2.0), math.log(9.0)))[:, None, None]
        th = torch.rand(k)[:, None, None] * math.pi
        ln = (torch.rand(k)[:, None, None] ** 2) * 2.5 * r      # motion streak half length
        off = (torch.randn(k, 2) * 1.2)
        dx, dy = xx[None] - off[:, :1, None], yy[None] - off[:, 1:, None]
        u = dx * torch.cos(th) + dy * torch.sin(th); v = -dx * torch.sin(th) + dy * torch.cos(th)
        d = torch.sqrt((u.abs() - ln).clamp(min=0) ** 2 + v ** 2)
        a = torch.sigmoid((r - d) / 0.7) * (r / (r + 0.6 * ln))
        base = torch.empty(k, 1, 1).uniform_(110, 250); shade = torch.empty(k, 1, 1).uniform_(0, 60)
        ball = (base - shade * (dy / r).clamp(-1, 1)).clamp(0, 255)
        cur = bg[:, 1] * (1 - a) + ball * a                      # was background a frame ago
        sat = bg[:, 3] * (1 - a) + torch.empty(k, 1, 1).uniform_(5, 80) * a
        x[syn] = torch.stack([cur, bg[:, 1], bg[:, 2], sat], 1)
    ang = torch.empty(n).uniform_(-0.7, 0.7); z = torch.exp(torch.empty(n).uniform_(-0.45, 0.45))
    fl = torch.where(torch.rand(n) < .5, -1., 1.)
    s = SIZE / BIG * z
    th = torch.stack([torch.stack([fl * s * torch.cos(ang), -s * torch.sin(ang), torch.randn(n) * .03], 1),
                      torch.stack([fl * s * torch.sin(ang), s * torch.cos(ang), torch.randn(n) * .03], 1)], 1)
    x = TF.grid_sample(x, TF.affine_grid(th, (n, 4, SIZE, SIZE), align_corners=False),
                       padding_mode="border", align_corners=False)
    g = (x[:, :3] / 255.0).clamp(1e-3, 1) ** torch.exp(torch.empty(n, 1, 1, 1).uniform_(-.5, .5))
    g = g * 255 * torch.exp(torch.empty(n, 1, 1, 1).uniform_(-.4, .3)) + torch.randn_like(g) * 2.5 * torch.rand(n, 1, 1, 1)
    x = torch.cat([g.clamp(0, 255), (x[:, 3:] * torch.exp(torch.empty(n, 1, 1, 1).uniform_(-.35, .35))).clamp(0, 255)], 1)
    f = f.clone()
    f[:, 0] += -2 * torch.log(z) / 6.0
    f = f * (1 + .1 * torch.randn_like(f))
    f[(torch.rand(n) < .35) | syn] = 0.0        # often judge on the picture alone
    return x, f


def fit(sets, epochs, seed=0, log=print):
    torch.manual_seed(seed)
    X = torch.from_numpy(np.concatenate([s[0] for s in sets])); F = torch.from_numpy(np.concatenate([s[1] for s in sets]))
    Y = torch.from_numpy(np.concatenate([s[2] for s in sets]).astype(np.float32))
    pos, neg = torch.nonzero(Y > .5)[:, 0], torch.nonzero(Y < .5)[:, 0]
    bg = X[neg[torch.randperm(len(neg))[:8000]]]
    net = Net(); B = 256; steps = epochs * (len(neg) // (B * 3 // 4))
    opt = torch.optim.AdamW(net.parameters(), 2e-3, weight_decay=1e-3)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, 4e-3, total_steps=steps + 1)
    hard = torch.ones(len(neg)); run = 0.; t0 = time.time()
    for i in range(steps):
        # a quarter balls; not-balls it still gets wrong come up more often
        pi = pos[torch.randint(len(pos), (B // 4,))]
        nj = torch.multinomial(hard, B * 3 // 4, replacement=True) if len(neg) < 2 ** 24 else torch.randint(len(neg), (B * 3 // 4,))
        ix = torch.cat([pi, neg[nj]])
        x, f = augment(X[ix].float(), F[ix], Y[ix], bg)
        out = net(prep(x), f)
        loss = TF.binary_cross_entropy_with_logits(out, Y[ix] * .98 + .01)
        opt.zero_grad(); loss.backward(); opt.step(); sch.step()
        with torch.no_grad():
            hard[nj] = 0.5 * hard[nj] + 0.5 * (0.15 + 3 * torch.sigmoid(out[B // 4:]))
        run = .99 * run + .01 * float(loss)
        if i % 500 == 499:
            log(f"step {i+1}/{steps} loss {run/(1-.99**(i+1)):.4f} {time.time()-t0:.0f}s", flush=True)
    return net.eval()


@torch.no_grad()
def score(net, X, F):
    a = (BIG - SIZE) // 2
    # centre SIZE of the 48 px patch is exactly what the live tracer cuts
    x = torch.from_numpy(X[:, :, a:a + SIZE, a:a + SIZE]).float()
    return torch.cat([torch.sigmoid(net(prep(x[i:i + 4096]), torch.from_numpy(F[i:i + 4096]))) for i in range(0, len(x), 4096)]).numpy() if len(x) else np.zeros(0)


def export(net, path, info):
    w = {k: {"shape": list(v.shape), "data": base64.b64encode(v.numpy().astype("<f4").tobytes()).decode()}
         for k, v in net.state_dict().items()}
    json.dump({"type": "patchnet", "version": 1, "size": SIZE, "feats": FEATS, "weights": w, "info": info}, open(path, "w"))


def base_name(n):
    return re.sub(r"[ab]$", "", n)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", nargs="+"); p.add_argument("--out"); p.add_argument("--epochs", type=int, default=8)
    p.add_argument("--folds", type=int, default=0); p.add_argument("--fold", type=int); p.add_argument("--fold-dir")
    p.add_argument("--never", default="", help="comma list of clips never trained on, only scored")
    p.add_argument("--bias", type=float, default=1.5,
                   help="Added to the saved network's score. Training shows it 3 not-balls per ball, which makes it "
                        "shy; 1.5 traced the most of each shot for almost no extra wrong points (RESULTS.md).")
    p.add_argument("--always", default="", help="comma list of name prefixes trained on in every fold, never scored")
    p.add_argument("--threads", type=int, default=0); p.add_argument("--seed", type=int, default=0)
    a = p.parse_args()
    if a.threads:
        torch.set_num_threads(a.threads)
    D = {}
    for f in a.data:
        z = np.load(f)
        if len(z["y"]):
            D[os.path.basename(f)[:-4]] = (z["X"], feats(z["F"]), z["y"])
    never = set(filter(None, a.never.split(",")))
    names = sorted(n for n in D if n not in never)
    always = tuple(filter(None, a.always.split(",")))
    held = set([n for n in names if not (always and n.startswith(always))][a.fold::a.folds]) if a.folds else set()
    tr = [n for n in names if n not in held]
    net = fit([D[n] for n in tr], a.epochs, a.seed)
    out = a.out or os.path.join(a.fold_dir, f"fold{a.fold}.json")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with torch.no_grad():
        net.f2.bias += a.bias
    export(net, out, {"clips": tr, "held_out": sorted(held), "never": sorted(never),
                      "balls": int(sum((D[n][2] == 1).sum() for n in tr))})
    for lab, ns in (("held-out", held), ("never-trained", never & set(D))):
        if not ns:
            continue
        P = np.concatenate([score(net, D[n][0], D[n][1]) for n in sorted(ns)]); Y = np.concatenate([D[n][2] for n in sorted(ns)])
        o = np.argsort(-P); tp = np.cumsum(Y[o] == 1); fp = np.cumsum(Y[o] == 0)
        ap = float(np.sum((tp / (tp + fp))[Y[o] == 1]) / max(1, (Y == 1).sum()))
        print(f"{lab}: {len(ns)} clips AP {ap:.4f} recall@.5 {(P[Y==1]>.5).mean():.3f} false@.5 {(P[Y==0]>.5).mean():.4f} recall@.9 {(P[Y==1]>.9).mean():.3f} false@.9 {(P[Y==0]>.9).mean():.5f}")


if __name__ == "__main__":
    main()
