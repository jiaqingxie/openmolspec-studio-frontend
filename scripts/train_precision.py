"""Train multiple predictor families. Selection uses validation only."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from copy import deepcopy

import numpy as np
from scipy import sparse

from scripts.forward_benchmark_data import digest
from scripts.precision_data import GRID, WORK, build


def ir_labels(y):
    # Soft targets on a 5 cm-1 grid. No assignment or intensity labels are assumed.
    from scipy.ndimage import gaussian_filter1d

    values = np.zeros((len(y), len(GRID)), dtype=np.float32)
    i, j = np.where(y > 0)
    values[i, np.rint((y[i, j] - 400) / 5).astype(int)] = 1
    return (gaussian_filter1d(values, 2.5, axis=1, mode="constant") * 6.27).clip(max=1)


def run(task, args):
    root = WORK / args.name
    folder = root / task
    folder.mkdir(exist_ok=True, parents=True)
    if task == "uv":
        from scripts.fit_forward_candidates import load

        data, x = load(task)
        keep = np.isin(data["split"], ["train", "val"])
        x = x[keep]
        y, split, ids = (data[k][keep] for k in ["y", "split", "ik14"])
        domain = np.zeros(len(split), dtype=int)
    else:
        if not (root / (task + "_ids.npz")).exists():
            build(
                task,
                WORK / args.source,
                root,
                args.workers,
                detailed=args.method_features,
            )
        data = np.load(root / (task + "_ids.npz"))
        x = sparse.load_npz(root / (task + "_x.npz"))
        y, split, ids, domain = (data[k] for k in ["y", "split", "ik14", "domain"])
    import torch
    from torch.nn import functional as fn

    from online_api.dense_ensemble import inputs, network, restore

    device = torch.device(args.device)
    if device.type == "cuda":
        torch.set_float32_matmul_precision("high")
        print(torch.cuda.get_device_name(), flush=True)
    if not set(split) == {"train", "val"}:
        raise ValueError("Invalid partition")
    print(task, x.shape, time.ctime(), flush=True)
    train = split == "train"
    val = ~train
    xv, xt = [
        torch.tensor(x[ix].toarray(), device=device, dtype=torch.float32)
        for ix in [val, train]
    ]
    del x
    if task == "ir":
        y = ir_labels(y)
    yt, yv = (
        torch.as_tensor(y[ix], device=device, dtype=torch.float32)
        for ix in [train, val]
    )
    if task == "rt":
        yt = yt.log1p()
    mean, sigma = yt.mean(0), yt.std(0).clamp(min=0.15)
    if task != "ir":
        yt = (yt - mean) / sigma
    center, scale = xt[:, 2048:].mean(0), xt[:, 2048:].std(0).clamp(min=0.15)
    groups = [
        torch.tensor(domain[val] == i, device=device) for i in np.unique(domain[val])
    ]
    specs, predictions = [], []
    for rep in range(args.runs):
        seed = 2077 + 97 * rep
        torch.manual_seed(seed)
        binary = rep % 2 == 1
        hidden = [512, 384, 768, 512][rep % 4]
        dropout = [0.3, 0.25, 0.4, 0.35][rep % 4]
        net = network(xt.shape[1], yt.shape[1], hidden, dropout).to(device)
        optimizer = torch.optim.AdamW(net.parameters(), lr=0.002, weight_decay=0.012)
        scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer, patience=4, factor=0.42, min_lr=2e-5
        )
        batch = 256 if len(yt) < 60000 else (1536 if len(yt) > 240000 else 768)
        xvb = inputs(xv, center, scale, binary)
        xtb = inputs(xt, center, scale, binary)
        best, epoch_best = float("inf"), 0
        for epoch in range(1, 121):
            net.train()
            for ix in torch.randperm(len(xt), device=device).split(batch):
                if len(ix) < 2:
                    continue
                est = net(xtb[ix])
                if task == "ir":
                    loss = fn.binary_cross_entropy_with_logits(est, yt[ix])
                else:
                    loss = fn.smooth_l1_loss(
                        est, yt[ix], beta=[0.08, 0.15, 0.35, 0.05][rep % 4]
                    )
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0)
                optimizer.step()
            net.eval()
            with torch.no_grad():
                pred = restore(task, net(xvb), mean, sigma)
                errors = (
                    (1 - fn.cosine_similarity(pred, yv))
                    if task == "ir"
                    else (pred - yv).abs().mean(1)
                )
                metric = (
                    torch.stack([errors[group].mean() for group in groups])
                    .mean()
                    .item()
                )
            scheduler.step(metric)
            if metric < best - 1e-6:
                epoch_best, best = epoch, metric
                best_state = deepcopy(net.state_dict())
                best_val = pred.detach().cpu().numpy()
            if epoch - epoch_best >= 14:
                break
        name = f"net_{rep}.pt"
        state = dict(
            net=best_state,
            center=center,
            scale=scale,
            mean=mean,
            sigma=sigma,
            binary=binary,
            hidden=hidden,
            width=xt.shape[1],
            outputs=yt.shape[1],
        )
        torch.save(state, folder / name)
        specs.append(
            dict(
                file=name,
                sha256=digest(folder / name),
                best=best,
                epoch=epoch_best,
                seed=seed,
            )
        )
        print(task, specs[-1], time.ctime(), flush=True)
        predictions.append(best_val)
        del xtb, xvb, net, optimizer, best_state, state
    np.savez_compressed(
        folder / "val.npz",
        preds=np.stack(predictions),
        ik14=ids[val],
        domain=domain[val],
        y=y[val],
    )
    manifest = dict(
        task=task,
        components=specs,
        method_features=bool(task == "rt" and args.method_features),
        n_train=int(train.sum()),
        n_val=int(val.sum()),
        ids_sha256=hashlib.sha256("\n".join(ids[train]).encode()).hexdigest(),
    )
    (folder / "training.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tasks", nargs="+", choices=["uv", "rt", "j", "ir"])
    parser.add_argument("--method-features", action="store_true")
    parser.add_argument("--name", default="stage1")
    parser.add_argument("--source", default="stage1.jsonl")
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--runs", type=int, default=6)
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args()
    for task in args.tasks:
        run(task, args)
