"""Train graph networks on experimentally assigned shifts with shared atom embeddings."""

from __future__ import annotations

import gzip
import json
import time
from collections import defaultdict
from copy import deepcopy

import numpy as np
import torch
from rdkit import RDLogger
from torch.nn import functional as F

from online_api.hc_ensemble import MEAN, SCALE, ShiftNetwork, graph, sites
from scripts.forward_benchmark_data import ROOT, digest
from scripts.precision_data import WORK

ASSIGNED = ROOT / ".runtime/forward-tuning/hc-assigned.jsonl.gz"
DEST = WORK / "hc_graph"


def examples(excluded=frozenset()):
    if (
        digest(ASSIGNED)
        != json.loads(ASSIGNED.with_suffix(".manifest.json").read_text())[
            "output_sha256"
        ]
    ):
        raise ValueError("Changed assigned corpus")
    roles, labels = {}, defaultdict(lambda: defaultdict(set))
    with gzip.open(ASSIGNED, "rt") as f:
        for key, role, smi, nuc, sol, values in map(json.loads, f):
            if roles.setdefault(key, role) != role:
                raise ValueError("Connectivity overlap")
            if key in excluded or role not in ("train", "val"):
                continue
            for idx, y in values:
                labels[key, role, smi, nuc, sol][idx].update(y)
    samples = defaultdict(list)
    for (_, role, smi, nuc, sol), records in labels.items():
        mol, groups = sites(smi, nuc)
        head = int(nuc == "13C")
        labels_here = []
        for group in groups:
            values = {v for i in group for v in records.get(i, ())}
            if values:
                target = (float(np.median(list(values))) - MEAN[head]) / SCALE[head]
                labels_here.append((group[0], sol, head, target))
        if labels_here:
            samples[role].append((*graph(mol), np.asarray(labels_here)))
    return samples


def batch(rows):
    atoms, edges, labels = [], [], []
    start = 0
    for a, b, c in rows:
        atoms.append(a)
        edges.append(b + [start, start, 0])
        labels.append(c + [start, 0, 0, 0])
        start += len(a)
    indices, solvent, head, y = np.vstack(labels).T
    return tuple(
        torch.as_tensor(data, dtype=torch.long, device="cuda")
        for data in [np.vstack(atoms), np.vstack(edges), indices, solvent, head]
    ) + (torch.as_tensor(y, dtype=torch.float32, device="cuda"),)


def train(samples, width, depth, seed, dest=DEST):
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)
    training = samples["train"]
    rng.shuffle(training)
    train_set = [batch(training[i : i + 192]) for i in range(0, len(training), 192)]
    val = [
        batch(samples["val"][i : i + 192]) for i in range(0, len(samples["val"]), 192)
    ]
    model = ShiftNetwork(width, depth).cuda()
    opt = torch.optim.AdamW(model.parameters(), lr=0.0025, weight_decay=0.008)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, patience=4, factor=0.5)
    best, chosen = 1e9, 0
    for epoch in range(1, 101):
        model.train()
        for index in rng.permutation(len(train_set)):
            atoms, edges, centers, solvent, head, y = train_set[index]
            masked = solvent.masked_fill(torch.rand(len(y), device="cuda") < 0.28, 0)
            scores = (
                model(atoms, edges, centers, masked).gather(1, head[:, None]).flatten()
            )
            weights = torch.where(head == 0, 2.5, 1.0)
            loss = (
                F.smooth_l1_loss(scores, y, beta=0.022, reduction="none") * weights
            ).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
        model.eval()
        with torch.inference_mode():
            errors = []
            for atoms, edges, centers, solvent, head, y in val:
                scores = (
                    model(atoms, edges, centers, solvent)
                    .gather(1, head[:, None])
                    .flatten()
                )
                errors.append(torch.stack([head.float(), (scores - y).abs()]))
            h, e = torch.cat(errors, dim=1)
            metrics = [float(e[h == i].mean().item() * SCALE[i]) for i in [0, 1]]
        score = metrics[0] + metrics[1] / 10
        scheduler.step(score)
        if score < best - 1e-5:
            best, chosen = score, epoch
            best_values = metrics
            state = deepcopy(model.state_dict())
        if epoch % 5 == 0:
            print(seed, epoch, chosen, metrics, time.ctime(), flush=True)
        if epoch - chosen >= 15:
            break
    path = dest / f"net_{seed}.pt"
    torch.save(dict(net=state, width=width, depth=depth), path)
    return dict(
        file=path.name,
        sha256=digest(path),
        seed=seed,
        epoch=chosen,
        val_mae=best_values,
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    DEST.mkdir(exist_ok=True)
    rows = examples()
    print("assigned spectra", {k: len(v) for k, v in rows.items()}, flush=True)
    specs = []
    for width, depth, seed in [
        (128, 5, 329),
        (192, 6, 330),
        (128, 4, 331),
        (160, 5, 332),
    ]:
        specs.append(train(rows, width, depth, seed))
        print(specs[-1], flush=True)
        (DEST / "training.json").write_text(json.dumps(specs, indent=2) + "\n")
