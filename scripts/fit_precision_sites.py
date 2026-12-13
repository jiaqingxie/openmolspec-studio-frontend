"""Fit latent per-site peak occupancies and shift residuals on frozen training structures."""

import json
import time
import argparse
import numpy as np
from scipy.optimize import linear_sum_assignment
from online_api.proton_sites import features
from scripts.cache_precision_sites import DIR, GRAPH, WEAK, DATA, digest


def load(role, suffix):
    with np.load(DIR / (role + ".npz")) as f:
        n, m, x, y, keys = [f[k] for k in ("n", "m", "x", "y", "keys")]
    graph = np.load(DIR / (role + suffix + ".npy"))
    a, b, base = features(x, graph, n)
    return a, b, base, n, m, y, keys


def align(a, center, n, m, y):
    # Duplicate the candidate center for a possible second component, but charge a prior cost.
    # Matching is only used to construct noisy targets from the training peak set.
    one = np.where(a[:, 0] > 0.5, 0.0, np.where(a[:, 3] > 0.5, 0.16, 0.32)).astype(
        np.float32
    )
    two = np.where(
        a[:, 0] > 0.5,
        np.where(a[:, 1] > 0.5, 0.16, np.where(a[:, 8] > 0, 0.27, 0.43)),
        0.62,
    ).astype(np.float32)
    costs = np.column_stack((one, two))
    z = np.full((len(center), 2), np.nan, np.float32)
    i, j = 0, 0
    for ns, nt in zip(n, m):
        d = np.abs(center[i : i + ns, None] - y[None, j : j + nt])
        cost = (np.minimum(d, 1.45)[:, None, :] + costs[i : i + ns, :, None]).reshape(
            ns * 2, nt
        )
        # Unmatched candidates have a fixed cost. This avoids forcing bad
        # assignments and then losing a better match at the rejection cutoff.
        cost = np.minimum(cost, 1.20)
        r, c = linear_sum_assignment(cost)
        keep = cost[r, c] < 1.20
        z[i + r[keep] // 2, r[keep] % 2] = y[j + c[keep]]
        i += ns
        j += nt
    assert not np.any(np.isnan(z[:, 0]) & np.isfinite(z[:, 1]))
    return z


def targets(suffix):
    a, b, anchor, n, m, y, keys = load("train", suffix)
    assert not set(keys).intersection(np.load(DIR / "val.npz")["keys"])
    file = DIR / ("labels" + suffix + ".npy")
    if file.exists():
        z = np.load(file)
    else:
        z = align(a, anchor, n, m, y)
        np.save(file, z)
    delta = np.where(np.isfinite(z[:, 1]), z.mean(1), z[:, 0]) - anchor
    spread = np.abs(z[:, 0] - z[:, 1])
    return (
        a,
        b,
        dict(
            count=np.log(np.clip(m / n, 0.33, 2.0)),
            primary=np.isfinite(z[:, 0]).astype(float),
            secondary=np.isfinite(z[:, 1]).astype(float),
            shift=delta,
            spread=spread,
        ),
    )


def train(suffix):
    import lightgbm as lgb

    print("prepare", time.ctime(), flush=True)
    a, b, labels = targets(suffix)
    spec = dict(
        graph=digest(GRAPH / "1H.json"),
        reference=digest(WEAK / "model.json"),
        training=digest(DATA / "train.jsonl"),
        components=[],
        backend="lightgbm",
        suffix=suffix,
    )
    for name, label in labels.items():
        print(name, len(label), np.nanmean(label), time.ctime(), flush=True)
        valid = np.isfinite(label)
        is_count = name == "count"
        objective = "binary" if name in ("primary", "secondary") else "regression_l1"
        x = b if is_count else a
        if not is_count:
            # Deterministic subsample to keep memory bounded on the desktop worker.
            valid &= (
                (np.random.default_rng(1197).random(len(label)) < 0.28)
                if name != "spread"
                else True
            )
        params = dict(
            objective=objective,
            learning_rate=0.075,
            num_leaves=47,
            min_data_in_leaf=90,
            feature_fraction=0.87,
            bagging_fraction=0.87,
            bagging_freq=2,
            seed=1777,
            num_threads=2,
            verbosity=-1,
            max_bin=127,
            force_col_wise=True,
        )
        fit = lgb.train(
            params,
            lgb.Dataset(x[valid], label=label[valid]),
            num_boost_round=120 if name != "spread" else 75,
        )
        file = DIR / (name + ".txt")
        fit.save_model(str(file))
        spec["components"].append(
            dict(file=file.name, sha256=digest(file), name=name, n=int(valid.sum()))
        )
        print("saved", spec["components"][-1], time.ctime(), flush=True)
    (DIR / "training.json").write_text(json.dumps(spec, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--suffix", default="-graph")
    args = p.parse_args()
    train(args.suffix)
