"""Build training-only site priors from single-environment models."""

from __future__ import annotations
import sys
import json
import time
import numpy as np
import torch
from rdkit import RDLogger
from scripts.data_precision_multi import WORK, read, base, digest, ROOT
from scripts.cache_precision_multi import neural, original
from scripts.model_precision_multi import metrics


def seed(k):
    folder = WORK / k
    rows = read(k, "train")
    path = WORK.parent / "solution" / k
    assert (
        digest(path / "ensemble.json")
        == json.loads((ROOT / "online_api/precision_models.json").read_text())[
            "solution"
        ][k]
    )
    spec = json.loads((path / "ensemble.json").read_text())
    assert digest(base(k) / "model.json") == spec["baseline"]
    pieces = []
    print("start", k, len(rows), time.ctime(), flush=True)
    for i in range(0, len(rows), 2400):
        group = rows[i : i + 2400]
        f = folder / f"seed_{i}.npz"
        if not f.exists():
            nets = neural(path, spec, group)
            web = original(k, group)
            np.savez_compressed(
                f,
                priors=np.vstack((web, nets)),
                rows=digest(folder / "train.jsonl"),
                model=digest(path / "ensemble.json"),
            )
        with np.load(f) as d:
            assert d["rows"] == digest(folder / "train.jsonl") and d["model"] == digest(
                path / "ensemble.json"
            )
            pieces.append(d["priors"])
        print(k, i, time.ctime(), flush=True)
    p = np.hstack(pieces)
    print(
        "completed",
        k,
        p.shape,
        metrics(rows, p[0])[1].mean(),
        metrics(rows, p[1:].mean(0))[1].mean(),
        flush=True,
    )
    np.savez_compressed(
        folder / "seed.npz",
        priors=p,
        rows=digest(folder / "train.jsonl"),
        model=digest(path / "ensemble.json"),
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    for k in sys.argv[1:]:
        seed(k)
