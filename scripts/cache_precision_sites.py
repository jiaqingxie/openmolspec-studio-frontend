"""Prepare compressed site inputs without reading any final evaluation data."""

import json
import time
import multiprocessing as mp
import os
import numpy as np
from rdkit import RDLogger, Chem
from online_api.proton_sites import site_inputs
from openmolspec.peak_learning import PeakLearningPredictor
from scripts.forward_benchmark_data import ROOT, digest

DATA = ROOT.parent / "runs/nmrgym-specialist/1H-source-data-v2"
DIR = ROOT / ".runtime/precision/sites"
WEAK = DIR.parent / "proton/reference"
GRAPH = DIR.parent / "hc_graph"


def prepare(row):
    key, smiles, truth = row
    mol = Chem.MolFromSmiles(smiles)
    idx, features, codes = site_inputs(mol, weak)
    return key, idx, features, codes, np.asarray(sorted(truth), np.float32)


def raw(role):
    path = DATA / (role + ".jsonl")
    assert (
        digest(path)
        == json.loads((DATA / "split.json").read_text())["split_digests"][role]
    )
    with path.open() as f:
        yield from map(json.loads, f)


def cache(role, pool):
    print(role, time.ctime(), flush=True)
    rows = []
    for row in pool.imap(prepare, raw(role), chunksize=128):
        rows.append(row)
        if len(rows) % 25000 == 0:
            print(role, len(rows), time.ctime(), flush=True)
    keys, i, x, c, y = zip(*rows)
    assert len(keys) == len(set(keys))
    np.savez(
        DIR / (role + ".npz"),
        keys=np.array(keys, dtype="S14"),
        i=np.concatenate(i),
        x=np.vstack(x),
        c=np.vstack(c),
        y=np.concatenate(y),
        n=np.array(list(map(len, i))),
        m=np.array(list(map(len, y))),
    )
    print(role, len(rows), time.ctime(), flush=True)


if __name__ == "__main__":
    DIR.mkdir(exist_ok=True)
    RDLogger.DisableLog("rdApp.*")
    config = json.loads((WEAK / "model.json").read_text())
    weak = PeakLearningPredictor(WEAK, sha256=config["environment_sha256"])
    with mp.get_context("fork").Pool(int(os.environ.get("SITE_WORKERS", "2"))) as pool:
        for name in ("val", "train"):
            cache(name, pool)
