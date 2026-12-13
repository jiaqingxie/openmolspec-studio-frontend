"""Fit compact ensembles for TD-DFT bands, dipole magnitude and polarizability."""

from __future__ import annotations

import argparse
import json
import time
from copy import deepcopy

import numpy as np
from scipy import sparse

from scripts.forward_benchmark_data import digest
from scripts.quantum_data import DEST, prepare


def fit(source, task, runs):
    import torch
    import torch.nn.functional as F

    from online_api.dense_ensemble import inputs, network
    from online_api.quantum_ensemble import decode, labels

    ds = np.load(DEST / (source + ".npz"))
    x = sparse.load_npz(DEST / (source + "_x.npz"))
    out = DEST / (source + "_" + task)
    out.mkdir(exist_ok=True, parents=True)
    y = labels(ds, task)
    train, val = (ds["split"] == name for name in ("train", "val"))
    # Excluded aliases are never in an evaluation or training matrix.
    test = ds["split"] == "test"
    for key in ("ik14", "scaffold"):
        sets = [set(ds[key][mask]) for mask in (train, val, test)]
        if any(sets[i] & sets[j] for i, j in [(0, 1), (0, 2), (1, 2)]):
            raise ValueError(f"Overlapping active partitions: {key}")
    xt, xv = [
        torch.as_tensor(x[t].toarray(), device="cuda", dtype=torch.float32)
        for t in [train, val]
    ]
    yt, yv = [
        torch.as_tensor(y[t], device="cuda", dtype=torch.float32) for t in [train, val]
    ]
    print(source, task, len(yt), len(yv), time.ctime(), flush=True)
    center, scale = xt[:, 2048:].mean(0), xt[:, 2048:].std(0).clamp(min=0.15)
    # Learn polarizability as a correction to an additive reference
    # obtained on training structures only.
    if task == "props":
        ref = (
            torch.linalg.lstsq(
                xt[:, 2048:2073].double().cpu(),
                yt[:, 1:2].double().cpu(),
                driver="gelsd",
            )
            .solution.float()
            .cuda()
        )
        yt[:, 1:2] -= xt[:, 2048:2073] @ ref
    else:
        ref = torch.zeros((25, 1), device="cuda")
    mean, sigma = yt.mean(0), yt.std(0).clamp(min=0.02)
    if task == "props":
        yt = (yt - mean) / sigma
    records, outputs = [], []
    for rep in range(runs):
        seed = 8401 + rep * 37
        torch.manual_seed(seed)
        binary = rep % 3 == 1
        a, b = inputs(xt, center, scale, binary), inputs(xv, center, scale, binary)
        hidden = [768, 512, 1024, 768][rep % 4]
        net = network(
            a.shape[1], yt.shape[1], hidden, [0.12, 0.18, 0.16, 0.10][rep % 4]
        ).cuda()
        opt = torch.optim.AdamW(net.parameters(), lr=0.002, weight_decay=0.01)
        scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            opt, patience=4, factor=0.4, min_lr=0.00001
        )
        best, chosen = float("inf"), 0
        for epoch in range(1, 111):
            net.train()
            for idx in torch.randperm(len(a), device="cuda").split(768):
                if len(idx) < 2:
                    continue
                p = net(a[idx])
                if task == "props":
                    loss = F.smooth_l1_loss(p, yt[idx], beta=0.2 if binary else 0.08)
                else:
                    p = p.sigmoid()
                    loss = (
                        1
                        - F.cosine_similarity(p, yt[idx]).mean()
                        + 0.3 * F.mse_loss(p, yt[idx])
                    )
                opt.zero_grad(set_to_none=True)
                loss.backward()
                opt.step()
            net.eval()
            with torch.inference_mode():
                pred = decode(task, net(b), xv, mean, sigma, ref)
                score = (
                    (1 - F.cosine_similarity(pred, yv).mean()).item()
                    if task == "uv"
                    else ((pred - yv).abs().mean(0) / sigma).mean().item()
                )
            scheduler.step(score)
            if score < best - 1.0e-6:
                best, chosen = score, epoch
                weights = deepcopy(net.state_dict())
                prediction = pred.cpu().numpy()
            if epoch - chosen >= 13:
                break
        file = f"net_{rep}.pt"
        torch.save(
            dict(
                net=weights,
                hidden=hidden,
                binary=binary,
                mean=mean,
                sigma=sigma,
                center=center,
                scale=scale,
                reference=ref,
                width=a.shape[1],
                outputs=yt.shape[1],
            ),
            out / file,
        )
        records.append(
            dict(
                file=file, sha256=digest(out / file), seed=seed, epoch=chosen, loss=best
            )
        )
        print(source, task, rep, chosen, best, time.ctime(), flush=True)
        outputs.append(prediction)
    pred = np.mean(outputs, axis=0)
    err = (
        1
        - np.sum(pred * y[val], 1)
        / np.maximum(
            np.linalg.norm(pred, axis=1) * np.linalg.norm(y[val], axis=1), 1e-9
        )
        if task == "uv"
        else np.abs(pred - y[val])
    )
    meta = dict(
        task=task,
        source=source,
        n_train=len(yt),
        n_val=len(yv),
        components=records,
        validation=np.mean(err, axis=0).tolist(),
    )
    (out / "training.json").write_text(json.dumps(meta, indent=2) + "\n")
    print("validation", source, task, meta["validation"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("sources", nargs="+", choices=["qm9s", "chembl"])
    p.add_argument("--runs", type=int, default=4)
    args = p.parse_args()
    for source in args.sources:
        if not (DEST / (source + ".npz")).exists():
            prepare(source, 7)
        for model in ["uv", "props"] if source == "qm9s" else ["props"]:
            fit(source, model, args.runs)
