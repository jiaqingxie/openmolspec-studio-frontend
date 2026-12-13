"""Fit a robust residual correction from unassigned training spectra only."""

import json
import sys
import time
from collections import Counter
import numpy as np
import lightgbm as lgb
from rdkit import RDLogger
from online_api.multi_shifts import features, prior_ppm
from scripts.data_precision_multi import WORK, read, digest
from scripts.model_precision_multi import metrics


def pack(nuc, rows, p):
    x = []
    offset = 0
    for _, smi, _, g, sol, y, _ in rows:
        n = len(g)
        x.append(features(smi, nuc, sol, g, p[:, offset : offset + n]))
        offset += n
    assert p.shape == (4, offset)
    return np.vstack(x)


def batch(nuc, role):
    path = WORK / nuc
    rows = read(nuc, role)
    file = path / ("seed.npz" if role == "train" else role + "_base.npz")
    with np.load(file) as data:
        assert data["rows"] == digest(path / (role + ".jsonl"))
        p = (
            data["priors"]
            if role == "train"
            else np.vstack((data["web"], data["prior"]))
        )
    cached = path / (role + "_features.npz")
    src = digest(WORK.parents[2] / "online_api/multi_shifts.py")
    if cached.exists():
        with np.load(cached) as c:
            if c["source"] == src and c["prior"] == digest(file):
                return rows, p, c["x"]
    x = pack(nuc, rows, p)
    np.savez_compressed(cached, x=x, source=src, prior=digest(file))
    print(nuc, role, x.shape, time.ctime(), flush=True)
    return rows, p, x


def target(rows, guess):
    start = 0
    values = []
    for r in rows:
        y = np.sort(r[5])
        ranks = np.argsort(np.argsort(guess[start : start + len(y)], kind="stable"))
        values.extend(y[ranks])
        start += len(y)
    return np.asarray(values)


def train(nuc):
    path = WORK / nuc
    print("fit", nuc, time.ctime(), flush=True)
    train, p, x = batch(nuc, "train")
    val, q, v = batch(nuc, "val")
    bt = prior_ppm(p)
    bv = prior_ppm(q)
    counts = Counter(r[0] for r in train)
    weights = np.concatenate(
        [np.full(len(r[3]), 1.0 / (len(r[3]) * counts[r[0]])) for r in train]
    )
    weights /= weights.mean()
    models = []
    for rep, mode in enumerate(("regression_l1", "huber", "regression_l1")):
        initial = (bt, p[0], p[1:].mean(0))[rep]
        cfg = dict(
            objective=mode,
            learning_rate=0.065,
            num_leaves=[16, 20, 32][rep],
            seed=821 + rep,
            verbosity=-1,
            num_threads=1,
            force_col_wise=True,
            feature_fraction=0.82,
            bagging_fraction=0.9,
            bagging_freq=3,
            lambda_l2=0.35,
            min_data_in_leaf=min([15, 8, 7][rep], max(3, len(train) // 65)),
            alpha=0.95,
            deterministic=True,
        )
        record = []
        best = float("inf")
        steps = 220 if nuc == "19F" else 140
        fitted = None
        for epoch in range(3):
            y = target(train, initial)
            ds = lgb.Dataset(x, label=y - bt, weight=weights)
            m = lgb.train(cfg, ds, num_boost_round=steps)
            for num in (20, 60, 100, steps):
                pred = bv + m.predict(v, num_iteration=num, num_threads=1)
                loss = float(metrics(val, pred)[1].mean())
                record.append([epoch, num, loss])
                if loss < best:
                    best = loss
                    fitted = m.model_to_string(num_iteration=num)
            initial = bt + m.predict(x, num_threads=1)
        out = path / f"tree_{rep}.txt"
        out.write_text(fitted)
        models.append(
            dict(
                file=out.name,
                sha256=digest(out),
                score=best,
                validation=record,
                objective=mode,
            )
        )
        print(nuc, rep, best, time.ctime(), flush=True)
    spec = dict(
        nucleus=nuc,
        components=models,
        source=digest(path / "data.json"),
        pretrained=digest(WORK.parent / "solution" / nuc / "ensemble.json"),
    )
    (path / "trees.json").write_text(json.dumps(spec, indent=2) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    for name in sys.argv[1:]:
        train(name)
