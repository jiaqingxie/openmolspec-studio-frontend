"""Train on train only and freeze the ensemble using validation MAE only."""
from __future__ import annotations

import argparse
import gc
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
from scipy import sparse

from online_api import forward_features as ff
from online_api import forward_ensemble as model
from scripts.forward_benchmark_data import DATA, OUT, TASKS, digest


def load(task):
    with np.load(OUT / f"{task}_worker.npz") as worker, np.load(OUT / f"{task}_ids.npz") as ids:
        data = dict(worker)
        if not np.array_equal(ids["ik14"], data["ik14"]):
            raise ValueError("Features and labels are out of order")
        if not (data["data_sha256"] == ids["data_sha256"] == digest(DATA / (TASKS[task][0] + ".jsonl"))):
            raise ValueError("Source file changed")
        if not (ids["features_sha256"] == digest(Path(ff.__file__)) and
                data["worker_sha256"] == digest(model.WORKER)):
            raise ValueError("Rebuild stale features or predictions")
        data.update(dict(ids))
    return data, sparse.load_npz(OUT / f"{task}_x.npz")


def fit(task):
    data, x = load(task)
    train, val = (data["split"] == name for name in ("train", "val"))
    xt, xv = x[train], x[val]
    del x
    yt, yv = data["y"][train], data["y"][val]
    if task == "rt":
        yt = np.log1p(yt)
    out = OUT / task
    out.mkdir(exist_ok=True)
    options = [data["clean"][val]]
    filenames = []
    for index, (objective, leaves) in enumerate([("regression", 47), ("regression_l1", 31)]):
        columns, names = [], []
        for k in range(yt.shape[1]):
            params = dict(objective=objective, metric="l1", learning_rate=.065,
                          num_leaves=leaves, min_data_in_leaf=14, lambda_l2=1.5,
                          feature_fraction=.60, bagging_fraction=.90, bagging_freq=1,
                          max_bin=63, seed=387+index, verbosity=-1, num_threads=1,
                          deterministic=True, force_col_wise=True, histogram_pool_size=32)
            dt = lgb.Dataset(xt, label=yt[:, k])
            dv = lgb.Dataset(xv, label=np.log1p(yv[:, k]) if task == "rt" else yv[:, k], reference=dt)
            booster = lgb.train(params, dt, 360, valid_sets=[dv],
                                callbacks=[lgb.early_stopping(40, verbose=False)])
            name = f"{objective}_{k}.txt"
            booster.save_model(str(out / name))
            names.append(name)
            columns.append(booster.predict(xv, num_threads=1))
            print(task, objective, k, booster.best_iteration, flush=True)
            del booster, dt, dv
            gc.collect()
        options.append(model.transform(task, np.column_stack(columns)))
        filenames.append(names)
    # Fit only two global mixture coefficients, shared across the five J outputs.
    best = (float("inf"), None)
    for a in range(11):
        for b in range(11 - a):
            weights = [(10-a-b)/10, a/10, b/10]
            mae = float(np.mean(np.abs(model.blend(task, options, weights) - yv)))
            if mae < best[0]:
                best = (mae, weights)
    validation = {name: float(np.mean(np.abs(p-yv))) for name, p in
                  zip(("web", "no_defaults", "l2", "l1"), [data["current"][val], *options])}
    validation["candidate"] = best[0]
    manifest = dict(task=task, validation=validation, weights=best[1], trees=filenames,
                    lightgbm=lgb.__version__, data_sha256=str(data["data_sha256"]),
                    hashes=model.dependencies(task))
    (out / "model.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(task, validation, best[1], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tasks", nargs="*", default=list(TASKS))
    for key in parser.parse_args().tasks:
        fit(key)
        gc.collect()
