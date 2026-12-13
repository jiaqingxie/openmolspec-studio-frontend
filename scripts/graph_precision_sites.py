"""Batch the frozen four-fold assigned model on the training and selection panels."""

import os
import time
import json
import multiprocessing as mp
import numpy as np
import torch
from rdkit import Chem, RDLogger
from online_api.hc_ensemble import graph, HCEnsemble, MEAN, SCALE
from scripts.cache_precision_sites import DIR, GRAPH, raw, digest


def molecule(row):
    key, smiles, _ = row
    mol = Chem.MolFromSmiles(smiles)
    return key, graph(mol)


@torch.inference_mode()
def compute(role, model, pool, device):
    with np.load(DIR / (role + ".npz")) as f:
        pos = np.r_[0, f["n"].cumsum()]
        centers = f["i"]
        keys = f["keys"].astype(str)
    size = 256
    out = []
    batch = []
    for j, (key, row) in enumerate(pool.imap(molecule, raw(role), chunksize=96)):
        assert key == keys[j]
        batch.append(row)
        if len(batch) == size or j + 1 == len(keys):
            a = j + 1 - len(batch)
            offsets = np.cumsum([0] + [len(u) for u, v in batch])
            atoms = np.vstack([u for u, v in batch])
            edges = np.vstack([v + [k, k, 0] for (u, v), k in zip(batch, offsets)])
            i = centers[pos[a] : pos[j + 1]] + np.repeat(
                offsets[:-1], np.diff(pos[a : j + 2])
            )
            tensors = [
                torch.as_tensor(v, device=device)
                for v in (atoms, edges, i, np.zeros_like(i))
            ]
            pred = (
                torch.stack([net(*tensors)[:, 0] for net in model.nets], 1) * SCALE[0]
                + MEAN[0]
            )
            out.append(pred.cpu().numpy())
            if j // size % 80 == 0:
                print(role, j + 1, time.ctime(), flush=True)
            batch = []
    values = np.vstack(out)
    assert len(values) == len(centers) and np.isfinite(values).all()
    np.save(DIR / (role + os.environ.get("SITE_SUFFIX", "-graph") + ".npy"), values)
    print(role, values.shape, time.ctime(), flush=True)


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    device = os.environ.get("SITE_DEVICE", "cuda")
    spec = json.loads((GRAPH / "1H.json").read_text())["components"]
    assert all(digest(GRAPH / s["file"]) == s["sha256"] for s in spec)
    with mp.get_context("fork").Pool(int(os.environ.get("SITE_WORKERS", "6"))) as pool:
        model = HCEnsemble(GRAPH, spec)
        for net in model.nets:
            net.to(device)
        for role in ("val", "train"):
            if not (
                DIR / (role + os.environ.get("SITE_SUFFIX", "-graph") + ".npy")
            ).exists():
                compute(role, model, pool, device)
