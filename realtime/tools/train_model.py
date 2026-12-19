#!/usr/bin/env python3
"""Train the ball classifier from datasets made by build_dataset.py.

    python3 tools/train_model.py ds/*.npz --out fingatracer_live/ball_model.json
    python3 tools/train_model.py ds/*.npz --folds 4 --fold-dir models/   # held-out models

Needs scikit-learn for training only; the saved JSON runs with NumPy alone.
"""

import argparse
import json
import os

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier

PARAMS = dict(max_iter=150, max_depth=5, learning_rate=0.1,
              class_weight="balanced", l2_regularization=1.0, random_state=0)


def fit(Xs, ys, max_neg=60000):
    X = np.concatenate(Xs); y = np.concatenate(ys)
    rng = np.random.default_rng(0)
    neg = np.nonzero(y == 0)[0]; pos = np.nonzero(y == 1)[0]
    sel = np.concatenate([pos, rng.choice(neg, min(len(neg), max_neg), replace=False)])
    return HistGradientBoostingClassifier(**PARAMS).fit(X[sel], y[sel]), len(pos), len(sel) - len(pos)


def export(m, path, info):
    trees = []
    for it in m._predictors:
        nodes = it[0].nodes
        trees.append({"feature": nodes["feature_idx"].astype(int).tolist(),
                      "threshold": nodes["num_threshold"].astype(float).tolist(),
                      "left": nodes["left"].astype(int).tolist(),
                      "right": nodes["right"].astype(int).tolist(),
                      "leaf": nodes["is_leaf"].astype(bool).tolist(),
                      "value": nodes["value"].astype(float).tolist(),
                      "nan_left": nodes["missing_go_to_left"].astype(bool).tolist()})
    base = float(np.ravel(m._baseline_prediction)[0])
    json.dump({"baseline": base, "max_depth": PARAMS["max_depth"] + 2, "trees": trees,
               "info": info}, open(path, "w"), separators=(",", ":"))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", nargs="+")
    p.add_argument("--out")
    p.add_argument("--folds", type=int, default=0)
    p.add_argument("--fold-dir")
    a = p.parse_args()
    D = {}
    for f in a.data:
        z = np.load(f)
        D[os.path.basename(f)[:-4]] = (z["X"], z["y"])
    names = sorted(D)
    if a.out:
        m, npos, nneg = fit([D[n][0] for n in names], [D[n][1] for n in names])
        export(m, a.out, {"clips": names, "balls": npos, "not_balls_sampled": nneg})
        print("saved", a.out, "from", len(names), "clips")
    if a.folds:
        os.makedirs(a.fold_dir, exist_ok=True)
        split = {}
        for k in range(a.folds):
            held = names[k::a.folds]
            m, _, _ = fit([D[n][0] for n in names if n not in held],
                          [D[n][1] for n in names if n not in held])
            path = os.path.join(a.fold_dir, f"fold{k}.json")
            export(m, path, {"held_out": held})
            for n in held:
                split[n] = path
        json.dump(split, open(os.path.join(a.fold_dir, "split.json"), "w"), indent=1)
        print("fold models in", a.fold_dir)


if __name__ == "__main__":
    main()
