"""Benchmark on disjoint quantum test molecules. Do not use predictions as labels."""

import argparse
import json

import numpy as np
from scipy import sparse

from online_api import v7_tasks as web
from online_api.quantum_ensemble import Quantum, domain, labels
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import ROOT, digest
from scripts.quantum_data import DEST, GRID


def unit(y):
    return y / np.linalg.norm(y, axis=1, keepdims=True).clip(min=1e-10)


def baseline(smi, task):
    if task == "uv":
        x = np.stack([web._mol_fp_w2(s, 1024) for s in smi])
        net = web._load_res_mlp("mindspec_uvvis_qm9s_fwd.pt")
        assert np.allclose(web._meta()["qm9s_uvvis_grid_ev"], GRID)
        with web.torch.inference_mode():
            return web.torch.sigmoid(net(web.torch.tensor(x))).numpy()
    x = np.stack([web._mol_fp_w2(s, 512) for s in smi])
    vals = [
        web._load_lgb(f"mindspec_{name}_lgb.txt").predict(x, num_threads=1)
        for name in ["dipole", "polarizability"]
    ]
    return np.round(np.maximum(np.column_stack(vals), [0, 0.1]), 3)


def run(source, task):
    web.torch.set_num_threads(1)
    folder = DEST / (source + "_" + task)
    model = Quantum(folder)
    assert all(
        digest(folder / c["file"]) == c["sha256"] for c in model.config["components"]
    )
    ds = np.load(DEST / (source + ".npz"))
    x = sparse.load_npz(DEST / (source + "_x.npz"))
    result = dict(
        source=source,
        task=task,
        model_sha256=digest(folder / "training.json"),
        training=model.config,
    )
    y = labels(ds, task)
    primary = ds["exact"] if source == "qm9s" else np.zeros(len(y), bool)
    for split in ["val", "test"]:
        idx = np.where(ds["split"] == split)[0]
        if source == "chembl":
            idx = idx[np.argsort(ds["ik14"][idx])[:5000]]
        smi, groups = ds["smiles"][idx], ds["scaffold"][idx]
        print(source, task, split, len(idx), flush=True)
        web_pred = baseline(smi, task)
        pred = np.vstack(
            [
                model.predict(x[sub].toarray())
                for sub in np.array_split(idx, 1 + len(idx) // 512)
            ]
        )
        metrics = {}
        mask = np.ones(len(idx), bool)
        subsets = {
            "all": mask,
            "applicable": np.array([domain(str(s)) == source for s in smi]),
        }
        if source == "qm9s":
            subsets.update(reference=primary[idx], additional=~ds["reference"][idx])
        for key, select in subsets.items():
            stats = dict(n=int(select.sum()), n_scaffolds=len(set(groups[select])))
            if task == "uv":
                cos = [
                    np.sum(unit(v[select]) * unit(y[idx][select]), axis=1)
                    for v in (web_pred, pred)
                ]
                old, new = cos
                stats["cosine"] = dict(
                    web=float(old.mean()),
                    selected=float(new.mean()),
                    gain=float((new - old).mean()),
                    ci95=interval(new - old, groups[select], repetitions=2000),
                )
            else:
                for axis, field in enumerate(["dipole_debye", "polarizability_a3"]):
                    old, new = [
                        np.abs(v[select, axis] - y[idx][select, axis])
                        for v in (web_pred, np.round(pred, 3))
                    ]
                    stats[field] = dict(
                        web=float(old.mean()),
                        selected=float(new.mean()),
                        gain=float((old - new).mean()),
                        ci95=interval(old - new, groups[select], repetitions=2000),
                    )
            metrics[key] = stats
            print(key, stats, flush=True)
        result[split] = metrics
    (ROOT / f"results/precision_{source}_{task}.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("models", nargs="+")
    for key in p.parse_args().models:
        run(*key.split("_"))
