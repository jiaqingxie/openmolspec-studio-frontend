"""Confirm frozen neural/graph blends using the same molecules and reference methods."""

import argparse
import json

import numpy as np
import torch
from rdkit import RDLogger
from scipy import sparse

from online_api.quantum_ensemble import Quantum, domain, labels, mix
from online_api.quantum_graph import GraphEnsemble
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import ROOT, digest
from scripts.quantum_data import DEST
from scripts.score_quantum_precision import baseline, unit


def run(name):
    ds = np.load(DEST / (name + ".npz"))
    idx = np.where(ds["split"] == "test")[0]
    if name == "chembl":
        idx = idx[np.argsort(ds["ik14"][idx])[:5000]]
    keys = ds["ik14"][idx]
    smiles = ds["smiles"][idx]
    valid = np.array([domain(s) == name for s in smiles])
    x = sparse.load_npz(DEST / (name + "_x.npz"))[idx[valid]]
    smiles = smiles[valid]
    groups = ds["scaffold"][idx[valid]]
    folder = DEST / (name + "_graph")
    config = json.loads((folder / "ensemble.json").read_text())
    assert all(digest(folder / c["file"]) == c["sha256"] for c in config["components"])
    net = GraphEnsemble(folder, config["components"])
    batches = [slice(i, i + 256) for i in range(0, len(smiles), 256)]
    graph = []
    for s in batches:
        graph.append(net.predict(smiles[s], x[s, 2048:].toarray()))
        if s.start % 4096 == 0:
            print(name, s.start, len(smiles), flush=True)
    graph = np.vstack(graph)
    report = dict(
        source=name,
        n=len(smiles),
        pool=len(keys),
        n_scaffolds=len(set(groups)),
        model=config,
        sha256=digest(folder / "ensemble.json"),
    )
    for task in ["props", "uv"] if name == "qm9s" else ["props"]:
        dense = Quantum(DEST / (name + "_" + task))
        anchors = np.vstack([dense.predict(x[s].toarray()) for s in batches])
        ensemble = mix(task, anchors, graph, config["weights"])
        web = baseline(smiles, task)
        y = labels(ds, task)[idx[valid]]
        for k, metric in enumerate(
            ["cosine"] if task == "uv" else ["dipole_debye", "polarizability_a3"]
        ):

            def score(pred):
                if task == "uv":
                    return np.sum(unit(y) * unit(pred), axis=1)
                return np.abs(
                    np.maximum(np.round(pred[:, k], 3), 0.0 if k == 0 else 0.1)
                    - y[:, k]
                )

            a, b, c = map(score, [web, anchors, ensemble])
            gain = 1 if task == "uv" else -1
            item = dict(
                web=float(a.mean()),
                dense=float(b.mean()),
                selected=float(c.mean()),
                ci95=interval((c - a) * gain, groups, 2000),
                vs_dense_ci95=interval((c - b) * gain, groups, 2000),
            )
            prev = json.loads(
                (ROOT / f"results/precision_{name}_{task}.json").read_text()
            )
            assert abs(prev["test"]["applicable"][metric]["web"] - item["web"]) < 1.0e-5
            print(name, metric, item, flush=True)
            report[metric] = item
    (ROOT / f"results/precision_{name}_graph.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )


if __name__ == "__main__":
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    p = argparse.ArgumentParser()
    p.add_argument("names", nargs="+")
    for name in p.parse_args().names:
        run(name)
