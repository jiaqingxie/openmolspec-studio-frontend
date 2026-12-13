"""Run both fixed proton specialists over every row of the official balanced test file.

The full file is for coverage and context. The separately held-out, disjoint
block is the confirmation experiment. No parameters are fitted here.
"""

import json
import gzip
import pickle
import time
import os
import sys
import numpy as np
import torch
from rdkit import Chem, RDLogger
from online_api.hc_ensemble import graph, HCEnsemble, MEAN, SCALE
from online_api.proton_sites import (
    features,
    site_inputs,
    signals,
    spectrum,
    prior_spectrum,
    read_models,
)
from openmolspec.nmrgym_proton import proton_features, resample
from scripts.fast_precision_sites import accelerate
from scripts.cache_precision_sites import DIR, DATA, ROOT, WEAK, GRAPH, digest
from scripts.select_precision_sites import previous


@torch.inference_mode()
def batch(rows, model, hc, spec, models):
    start = 0
    atoms, edges, centers, inputs, x, n = [], [], [], [], [], []
    for key, mol, truth in rows:
        at, ed = graph(mol)
        idx, values, _ = site_inputs(mol, model.base.weak)
        fp, ns = proton_features(mol, model.base.weak)
        assert ns == len(idx)
        atoms.append(at)
        edges.append(ed + [start, start, 0])
        centers.append(idx + start)
        start += len(at)
        inputs.append(values)
        x.append(fp)
        n.append(ns)
    x, n = np.stack(x), np.array(n)
    i = np.concatenate(centers)
    args = [
        torch.as_tensor(v)
        for v in (np.vstack(atoms), np.vstack(edges), i, np.zeros_like(i))
    ]
    sh = torch.stack([net(*args)[:, 0] for net in hc.nets], 1) * SCALE[0] + MEAN[0]
    a, b, anchor = features(np.vstack(inputs), sh.numpy(), n)
    values, counts = signals(models, a, b, anchor, n)
    curve, prior = prior_spectrum(model, x, n)
    old, new = [], []
    for site, count, c, k, fp in zip(values, counts, curve, prior, x):
        old_peaks = resample(c, max(1, int(np.rint(k))))
        new_peaks = spectrum(site, count, c, k, **spec["params"])
        for out, peaks in ((old, old_peaks), (new, new_peaks)):
            out.append(
                model.base.library.adjust(
                    peaks, fp[:512], model.base.config["training_analogs"]
                )
            )
    return old, new


def main():
    spec = json.loads((DIR / "ensemble.json").read_text())
    assert (
        digest(GRAPH / "1H.json") == spec["graph"]
        and digest(WEAK.parent / "ensemble.json") == spec["previous"]
    )
    assert all(digest(DIR / c["file"]) == c["sha256"] for c in spec["components"])
    parts = json.loads((GRAPH / "1H.json").read_text())["components"]
    assert all(digest(GRAPH / c["file"]) == c["sha256"] for c in parts)
    path = ROOT.parents[1] / "data/benchmarks/NMRGym_test_balanced_dedup.pkl"
    expected = json.loads((DATA / "split.json").read_text())["sources"]["official_test"]
    assert digest(path) == expected
    model = previous()
    accelerate(model)
    hc = HCEnsemble(GRAPH, parts)
    models = read_models(DIR, spec)
    with path.open("rb") as f:
        data = pickle.load(f)
    assert len(data) == 27054
    print("ready", len(data), time.ctime(), flush=True)
    target = DIR / "full-predictions.jsonl.gz"
    partial = target.with_suffix(".gz.partial")
    with gzip.open(partial, "wt") as f:
        for i in range(0, len(data), 160):
            pool = []
            for row in data[i : i + 160]:
                mol = Chem.MolFromSmiles(row["smiles"])
                if not mol or not any(
                    a.GetAtomicNum() > 1 and a.GetTotalNumHs(includeNeighbors=True)
                    for a in mol.GetAtoms()
                ):
                    continue
                key = Chem.MolToInchiKey(mol).split("-")[0]
                if (
                    not key
                    or not len(row["h_shift"])
                    or not np.isfinite(row["h_shift"]).all()
                ):
                    continue
                pool.append((key, mol, np.array(row["h_shift"], float)))
            if pool:
                older, newer = batch(pool, model, hc, spec, models)
                for (key, _, _), left, right in zip(pool, older, newer):
                    f.write(json.dumps([key, left.tolist(), right.tolist()]) + "\n")
            if i % 2400 == 0:
                print("batch", i, time.ctime(), flush=True)
    os.replace(partial, target)
    # Release the model and temporary tensors before reading the full reference set.
    os.execv(
        sys.executable,
        [sys.executable, "-u", str(ROOT / "scripts/rescore_precision_sites.py")],
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
