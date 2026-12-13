"""Fit and freeze graph/fingerprint mixing ratios on validation molecules only."""

import argparse
import json
import multiprocessing as mp
import time
from copy import deepcopy

import numpy as np
import torch
import torch.nn.functional as F
from rdkit import RDLogger
from scipy import sparse

from online_api.quantum_ensemble import Quantum, labels
from online_api.quantum_graph import QuantumGraph, decode, encode, pack
from scripts.forward_benchmark_data import digest
from scripts.quantum_data import DEST


def errors(y, pred):
    result = (y[:, :2] - pred[:, :2]).abs().mean(0)
    if y.shape[1] > 2:
        result = torch.cat(
            [result, 1 - F.cosine_similarity(y[:, 2:], pred[:, 2:]).mean().view(1)]
        )
    return result


def fit(source, count):
    folder = DEST / (source + "_graph")
    folder.mkdir(exist_ok=True)
    ds = np.load(DEST / (source + ".npz"))
    x = sparse.load_npz(DEST / (source + "_x.npz"))
    split, smiles = ds["split"], ds["smiles"]
    y = labels(ds, "props")
    if source == "qm9s":
        y = np.column_stack([y, labels(ds, "uv")])
    train = np.where(split == "train")[0]
    val = np.where(split == "val")[0]
    for col in ("ik14", "scaffold"):
        fields = ds[col]
        assert not set(fields[train]) & set(fields[val])
        assert not set(fields[split == "test"]) & set(fields[np.r_[train, val]])
    train = np.random.default_rng(95113).permutation(train)
    ids = np.r_[train, val]
    print(source, len(train), len(val), time.ctime(), flush=True)
    with mp.get_context("fork").Pool(5) as pool:
        graphs = pool.map(encode, smiles[ids], chunksize=256)
    d = torch.as_tensor(x[ids, 2048:].toarray(), dtype=torch.float32, device="cuda")
    tr, vd = d[: len(train)], d[len(train) :]
    mean, std = tr.mean(0), tr.std(0).clamp(min=0.15)
    features = ((d - mean) / std).clamp(-5, 5)
    target = torch.as_tensor(y[ids], device="cuda", dtype=torch.float32)
    v = target[len(train) :]
    ref = (
        torch.linalg.lstsq(
            tr[:, :25].cpu().double(),
            target[: len(train), 1:2].cpu().double(),
            driver="gelsd",
        )
        .solution.float()
        .cuda()
    )
    t = target[: len(train)].clone()
    t[:, 1:2] -= tr[:, :25] @ ref
    center, scale = t[:, :2].mean(0), t[:, :2].std(0).clamp(min=0.03)
    t[:, :2] = (t[:, :2] - center) / scale

    def batches(start, end, step):
        for a in range(start, end, step):
            b = min(end, a + step)
            yield (*pack(graphs[a:b], "cuda"), features[a:b]), slice(a, b)

    training = list(batches(0, len(train), 512 if source == "chembl" else 768))
    validation = list(batches(len(train), len(ids), 1024))
    graphs.clear()
    print(source, "ready", time.ctime(), flush=True)
    outputs = []
    components = []
    for i in range(count):
        seed = 4431 + 17 * i
        torch.manual_seed(seed)
        rng = np.random.default_rng(seed)
        args = ([128, 160, 128][i % 3], [5, 6, 4][i % 3], y.shape[1])
        net = QuantumGraph(*args).cuda()
        opt = torch.optim.AdamW(net.parameters(), lr=0.002, weight_decay=0.008)
        sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, patience=4, factor=0.5)
        best, epoch0 = float("inf"), 0
        for epoch in range(1, 86):
            net.train()
            for j in rng.permutation(len(training)):
                inputs, idx = training[j]
                pred = net(*inputs)
                loss = F.smooth_l1_loss(pred[:, :2], t[idx, :2], beta=0.12)
                if source == "qm9s":
                    bands = pred[:, 2:].sigmoid()
                    loss = (
                        loss
                        + 3 * (1 - F.cosine_similarity(bands, t[idx, 2:]).mean())
                        + 0.5 * F.mse_loss(bands, t[idx, 2:])
                    )
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0)
                opt.step()
            net.eval()
            with torch.inference_mode():
                p = decode(
                    torch.cat([net(*args_) for args_, _ in validation]),
                    vd,
                    center,
                    scale,
                    ref,
                )
                stats = errors(v, p)
                score = (stats[:2] / scale).mean().item() + (
                    3 * stats[2].item() if source == "qm9s" else 0
                )
            sched.step(score)
            if score < best - 1.0e-5:
                best, epoch0 = score, epoch
                state = deepcopy(net.state_dict())
                chosen = p.cpu()
            if epoch % 5 == 0:
                print(
                    source, i, epoch, epoch0, stats.tolist(), time.ctime(), flush=True
                )
            if epoch - epoch0 >= 13:
                break
        path = folder / f"graph_{seed}.pt"
        torch.save(
            dict(
                state=state,
                args=args,
                ref=ref,
                center=center,
                scale=scale,
                mean=mean,
                std=std,
            ),
            path,
        )
        components.append(
            dict(file=path.name, sha256=digest(path), seed=seed, epoch=epoch0)
        )
        outputs.append(chosen)
    pred = torch.stack(outputs).mean(0)
    dense = []
    for task in ["props", "uv"] if source == "qm9s" else ["props"]:
        model = Quantum(DEST / (source + "_" + task))
        dense.append(
            np.vstack(
                [model.predict(x[idx].toarray()) for idx in np.array_split(val, 30)]
            )
        )
    anchor = torch.as_tensor(np.column_stack(dense))
    v = v.cpu()
    grid = torch.arange(21) / 20
    scores = torch.stack([errors(v, anchor * (1 - w) + pred * w) for w in grid])
    weights = grid[scores.argmin(0)]
    report = dict(
        source=source,
        n_val=len(val),
        components=components,
        weights=weights.tolist(),
        dense=scores[0].tolist(),
        graph=scores[-1].tolist(),
        selected=scores.min(0).values.tolist(),
    )
    print(report, flush=True)
    (folder / "ensemble.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    p = argparse.ArgumentParser()
    p.add_argument("source", choices=["qm9s", "chembl"])
    p.add_argument("--count", type=int, default=2)
    args = p.parse_args()
    fit(args.source, args.count)
