"""Evaluate larger residual atom networks against the installed solution-shift ensembles."""

from __future__ import annotations

import argparse
import gzip
import json
import time
from collections import Counter
from copy import deepcopy

import numpy as np
import torch
from rdkit import RDLogger
from torch.nn import functional as F

from online_api.hc_ensemble import ShiftNetwork, graph
from openmolspec.phosphorus_gnn import GraphIndex, graph_batch, index_tensor
from openmolspec.solution_shifts import (
    SolutionShiftPredictor,
    analyte,
    feature_matrix,
    root_estimate,
)
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import ROOT, digest
from scripts.precision_data import WORK
from scripts.train_hc_precision import batch


def prepare(nuc):
    base = ROOT.parent / "runs/solution-shifts-selected" / nuc
    path = (
        ROOT
        / ".runtime"
        / ("solution-shifts" if nuc in ["19F", "31P"] else "forward-tuning")
        / (nuc + ".jsonl.gz")
    )
    cfg = json.loads((base / "model.json").read_text())
    assert (
        digest(path)
        == json.loads(path.with_suffix(".manifest.json").read_text())["output_sha256"]
    )
    assert digest(base / "identity-splits.tsv.gz") == cfg["identity_splits_sha256"]
    with gzip.open(base / "identity-splits.tsv.gz", "rt") as f:
        roles = dict(line.split() for line in f)
    data = {k: [] for k in ("train", "val", "test")}
    ids = set()
    seen = set()
    with gzip.open(path, "rt") as f:
        for key, smiles, scaffold, sites, obs in map(json.loads, f):
            role = roles[key]
            if role not in data or len(sites) != 1:
                continue
            group, codes, descriptors = sites[0]
            labels = {}
            for src, _, sol, peaks, _ in obs:
                if len(peaks) == 1:
                    labels.setdefault(
                        sol if role == "train" else (src, sol, peaks[0]), set()
                    ).add(peaks[0])
            if not labels:
                continue
            if role == "train":
                ids.add(key)
            mol, _ = analyte(smiles, nuc)
            for condition, values in labels.items():
                if role == "train":
                    signature = (key, condition, tuple(codes))
                    if signature in seen:
                        continue
                    seen.add(signature)
                    sol = condition
                else:
                    sol = condition[1]
                y = float(np.median(list(values)))
                data[role].append(
                    (
                        key,
                        smiles,
                        group[0],
                        sol,
                        y,
                        (*graph(mol), np.array([[group[0], sol, 0, y]])),
                        None if role == "train" else (codes, descriptors),
                    )
                )
    print(
        nuc,
        {k: len(v) for k, v in data.items()},
        len(ids),
        cfg["training_identities"],
        flush=True,
    )
    assert len(ids) == cfg["training_identities"]
    return base, data


@torch.inference_mode()
def baseline(base, rows):
    predictor = SolutionShiftPredictor(base)
    index = GraphIndex()
    centers, conds, solvents = [], [], []
    for key, smi, atom, sol, y, _, _ in rows:
        mol, _ = analyte(smi, predictor.nucleus)
        ids, cond = index.add(mol, [atom])
        centers.append(ids[0])
        conds.append(cond)
        solvents.append(sol)
    arrays = index.arrays()
    out = np.zeros(len(rows))
    for model, w in predictor.components:
        if model._graph_model is None:
            raw = model.booster.predict(
                feature_matrix((r[-1][1], r[3]) for r in rows), num_threads=1
            )
            tables = model.tables
        else:
            net = model._graph_model
            tables = net.tables
            raw = []
            for i in range(0, len(rows), 512):
                s = slice(i, i + 512)
                v = net.model(
                    graph_batch(arrays, centers[s]),
                    torch.tensor(conds[s], dtype=torch.float32),
                    index_tensor(solvents[s]),
                )
                raw.extend(v.numpy() * net.scale + net.center)
        alpha = model.config["environment_weight"]
        for i, r in enumerate(rows):
            local = root_estimate(tables, r[-1][0])
            out[i] += w * (
                raw[i] if local is None else (1 - alpha) * raw[i] + alpha * local
            )
    return out


def macro(rows, loss):
    keys, inv = np.unique([r[0] for r in rows], return_inverse=True)
    return keys, np.bincount(inv, weights=loss) / np.bincount(inv)


def fit(nuc, runs):
    folder = WORK / "solution" / nuc
    folder.mkdir(exist_ok=True, parents=True)
    base, data = prepare(nuc)
    train = data["train"]
    np.random.default_rng(1758).shuffle(train)
    targets = np.array([r[4] for r in train])
    center = float(np.median(targets))
    scale = float(max(np.std(targets), 1.0))
    bs = min(384, max(64, len(train) // 50))
    groups = {
        k: [batch([r[5] for r in rows[i : i + bs]]) for i in range(0, len(rows), bs)]
        for k, rows in data.items()
    }
    counts = Counter(r[0] for r in data["val"])
    weights = torch.tensor([1 / counts[r[0]] for r in data["val"]], device="cuda")
    specs = []
    predictions = {k: [] for k in ("val", "test")}
    for rep in range(runs):
        seed = 516 + rep * 71
        rng = np.random.default_rng(seed)
        torch.manual_seed(seed)
        width, depth = [(96, 4), (128, 5), (128, 6)][rep % 3]
        net = ShiftNetwork(width, depth).cuda()
        opt = torch.optim.AdamW(net.parameters(), lr=0.002, weight_decay=0.008)
        sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, factor=0.45, patience=5)
        best, chosen = float("inf"), 0
        for epoch in range(1, 111):
            net.train()
            for i in rng.permutation(len(groups["train"])):
                a, b, c, sol, _, y = groups["train"][i]
                solvent = sol.masked_fill(torch.rand(len(y), device="cuda") < 0.12, 0)
                pred = net(a, b, c, solvent)[:, 0]
                loss = F.smooth_l1_loss(pred, (y - center) / scale, beta=0.015)
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                opt.step()
            net.eval()
            with torch.inference_mode():
                err = torch.cat(
                    [
                        (net(a, b, c, s)[:, 0] * scale + center - y).abs()
                        for a, b, c, s, _, y in groups["val"]
                    ]
                )
                metric = float((err @ weights) / weights.sum())
            sched.step(metric)
            if metric < best - 1.0e-5:
                state = deepcopy(net.state_dict())
                best, chosen = metric, epoch
            if epoch % 10 == 0:
                print(nuc, rep, epoch, chosen, best, time.ctime(), flush=True)
            if epoch - chosen >= 14:
                break
        net.load_state_dict(state)
        path = folder / f"model_{rep}.pt"
        torch.save(
            dict(net=state, width=width, depth=depth, center=center, scale=scale), path
        )
        specs.append(
            dict(file=path.name, sha256=digest(path), seed=seed, epoch=chosen, val=best)
        )
        with torch.inference_mode():
            for role in predictions:
                p = torch.cat(
                    [
                        net(a, b, c, s)[:, 0] * scale + center
                        for a, b, c, s, _, _ in groups[role]
                    ]
                )
                predictions[role].append(p.cpu().numpy())
    summary = {}
    for role in ("val", "test"):
        rows = data[role]
        y = np.array([r[4] for r in rows])
        orig = baseline(base, rows)
        new = np.mean(predictions[role], axis=0)
        group, a = macro(rows, np.abs(y - orig))
        if role == "val":
            grid = np.arange(21) / 20
            weight = float(
                min(
                    grid,
                    key=lambda w: macro(rows, np.abs(y - (1 - w) * orig - w * new))[
                        1
                    ].mean(),
                )
            )
            config = dict(
                nucleus=nuc,
                components=specs,
                weight=weight,
                baseline=digest(base / "model.json"),
            )
            (folder / "ensemble.json").write_text(json.dumps(config, indent=2) + "\n")
        _, b = macro(rows, np.abs(y - (1 - weight) * orig - weight * new))
        _, d = macro(rows, np.abs(y - new))
        summary[role] = dict(
            identities=len(group),
            n=len(y),
            weight=weight,
            web=a.mean(),
            graph=d.mean(),
            selected=b.mean(),
            ci95=interval(a - b, group, repetitions=2000),
        )
        print(nuc, role, summary[role], flush=True)
        if role == "test":
            old = json.loads(
                (ROOT / f"results/forward_selection_{nuc}.json").read_text()
            )["test"]["selected"]
            np.testing.assert_allclose(
                a.mean(), old["molecule_macro_mae_ppm"], atol=1.0e-4
            )
    (ROOT / f"results/precision_solution_{nuc}.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    p = argparse.ArgumentParser()
    p.add_argument("nuclei", nargs="+")
    p.add_argument("--runs", type=int, default=3)
    args = p.parse_args()
    for name in args.nuclei:
        fit(name, args.runs)
