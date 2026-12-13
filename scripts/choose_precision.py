"""Freeze neural mixture weights using original and expanded validation scaffolds."""

from __future__ import annotations

import argparse
import json

import numpy as np

from online_api.forward_ensemble import Candidate, blend
from scripts.forward_benchmark_data import OUT, digest, web_prediction
from scripts.precision_data import WORK, rows


def validation(task, stage, data, source):
    index = data["ik14"]
    domain = data["domain"]
    old = np.load(OUT / f"{task}_paired.npz")
    known = {
        key: value
        for key, value, split in zip(old["ik14"], old["candidate"], old["split"])
        if split == "val"
    }
    use = np.isin(index, list(known))
    if use.sum() != len(known):
        raise ValueError("Original validation coverage changed")
    if task != "uv":
        from scipy import sparse

        from online_api import v7_tasks

        v7_tasks.torch.set_num_threads(1)
        # Select a deterministic subset up front for exact web replay on the new domain.
        fresh = np.where(domain == 1)[0]
        fresh = fresh[np.argsort(index[fresh])[:2000]]
        wanted = set(index[fresh])
        records = {
            r["ik14"]: r
            for _, r, d in rows(task, WORK / source, {"val"})
            if d and r["ik14"] in wanted
        }
        meta = np.load(WORK / stage / (task + "_ids.npz"))
        xv = sparse.load_npz(WORK / stage / (task + "_x.npz"))[meta["split"] == "val"]
        if not np.array_equal(meta["ik14"][meta["split"] == "val"], index):
            raise ValueError("Stale feature order")
        candidate = Candidate(OUT / task)
        clean = np.array(
            [web_prediction(task, records[key])[1] for key in index[fresh]]
        )
        baseline = candidate.batch(
            xv[fresh, :2106] if task == "rt" else xv[fresh], clean
        )
        known.update(zip(index[fresh], baseline))
        use[fresh] = True
    return use, np.asarray([known[k] for k in index[use]])


def choose(task, stage, source):
    folder = WORK / stage / task
    config = json.loads((folder / "training.json").read_text())
    data = np.load(folder / "val.npz")
    use, prev = validation(task, stage, data, source)
    domains, target = data["domain"][use], data["y"][use]
    ensemble = data["preds"][:, use].mean(0)

    def metric(y):
        return [
            float(np.mean(np.abs(target[domains == k] - y[domains == k])))
            for k in np.unique(domains)
        ]

    options = []
    for i in range(21):
        weight = i / 20
        errors = metric(blend(task, [prev, ensemble], [1 - weight, weight]))
        options.append((float(np.mean(errors)), weight, errors))
    _, weight, errors = min(options)
    config.update(
        weight=weight,
        validation=dict(
            counts=np.bincount(domains).tolist(),
            reference=metric(prev),
            neural=metric(ensemble),
            selected=errors,
        ),
    )
    path = folder / "ensemble.json"
    path.write_text(json.dumps(config, indent=2) + "\n")
    print(task, weight, config["validation"], digest(path), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tasks", nargs="+")
    parser.add_argument("--stage", default="stage1")
    parser.add_argument("--source", default="stage1.jsonl")
    args = parser.parse_args()
    for task in args.tasks:
        choose(task, args.stage, args.source)
