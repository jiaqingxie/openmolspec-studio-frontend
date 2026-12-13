"""Improve peak-set calibration with an explicit count head and profile loss on training labels."""

import json
import os
import time
from copy import deepcopy

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from openmolspec.nmrgym_proton import GRID
from openmolspec_bench.peak_evaluation import matching_errors
from scripts.forward_benchmark_data import ROOT, digest
from scripts.precision_data import WORK

DATA = ROOT.parent / "runs/nmrgym-specialist/1H-source-data-v2"
DEVICE = os.environ.get("PROTON_DEVICE", "cuda")
FAST = DEVICE == "cpu"
DIR = WORK / ("proton_cpu" if FAST else "proton")
V4 = DATA.parent / "1H-source-v4"


def load(name):
    files = json.loads((DATA / "split.json").read_text())
    assert digest(DATA / (name + ".jsonl")) == files["split_digests"][name]
    x, y, n = [
        torch.as_tensor(
            np.load(DATA / (name + "-" + tag + ".npy"), mmap_mode="c"), device=DEVICE
        ).float()
        for tag in ("x", "ref", "counts")
    ]
    keys = np.load(DATA / (name + "-keys.npy")).astype(str)
    assert len(keys) == len(x)
    return x, y, n, keys


def profile(pred, y, mask, width):
    def overlap(x, z):
        delta = (x[:, :, None] - z[:, None, :]) / (2 * width)
        return ((-delta.square()).exp() * mask[:, :, None] * mask[:, None, :]).sum(
            (1, 2)
        )

    return (
        1
        - (
            overlap(pred, y)
            / (overlap(pred, pred) * overlap(y, y)).sqrt().clamp(min=1.0e-9)
        ).mean()
    )


def decoded(curve, count):
    return [
        np.interp(np.linspace(0, 1, int(n)) if n > 1 else [0.5], GRID, v)
        for n, v in zip(count, curve)
    ]


def main():
    DIR.mkdir(exist_ok=True)
    x, y, n, keys = load("train")
    vx, vy, vn, vkeys = load("val")
    assert not set(keys) & set(vkeys)
    print(x.shape, y.shape, n.shape, time.ctime(), flush=True)
    val = {k: v for k, _, v in map(json.loads, (DATA / "val.jsonl").open())}
    refs = [val[k] for k in vkeys]
    rows = {k: sorted(v) for k, _, v in map(json.loads, (DATA / "train.jsonl").open())}
    cap = 36
    peaks = torch.tensor(
        [(rows[k] + [0.0] * cap)[:cap] for k in keys],
        dtype=torch.float32,
        device=DEVICE,
    )
    del rows
    base = x[:, -192:-128]
    target = torch.log(n[:, 1] / n[:, 0])
    pos = torch.arange(cap, device=DEVICE)[None, :]
    counts = n[:, 1:2].clamp(1, cap)
    mask = (pos < counts).float()
    idx = torch.where(counts > 1, 63 * pos / (counts - 1).clamp(min=1), 31.5).clamp(
        0, 63
    )
    specs = []
    architectures = (
        [(3648, 192), (3649, 256)] if FAST else [(3571, 384), (3572, 512), (3573, 256)]
    )
    for seed, h in architectures:
        torch.manual_seed(seed)
        net = nn.Sequential(
            nn.Linear(x.size(1), h),
            nn.ReLU(),
            nn.Linear(h, 192),
            nn.ReLU(),
            nn.Linear(192, 65),
        ).to(DEVICE)
        nn.init.zeros_(net[-1].weight)
        nn.init.zeros_(net[-1].bias)
        opt = torch.optim.AdamW(net.parameters(), lr=0.0014, weight_decay=0.002)
        best, chosen = 1.0e9, 0
        for epoch in range(1, 27 if FAST else 42):
            net.train()
            width = 0.25 if epoch <= 9 else (0.12 if epoch <= 20 else 0.055)
            if epoch in (13, 25, 35):
                for group in opt.param_groups:
                    group["lr"] *= 0.45
            for i in torch.randperm(len(x), device=DEVICE).split(1024 if FAST else 512):
                p = net(x[i])
                curve = torch.sort(base[i] + p[:, :64], 1).values
                loss = F.smooth_l1_loss(curve, y[i], beta=0.10) + 2 * F.smooth_l1_loss(
                    p[:, -1], target[i], beta=0.07
                )
                if epoch > 4:
                    if FAST:
                        i = i[:32]
                        curve = curve[: len(i)]
                    t = idx[i]
                    z = torch.lerp(
                        curve.gather(1, t.long()),
                        curve.gather(1, (t.long() + 1).clamp(max=63)),
                        t - t.long(),
                    )
                    loss = loss + 0.23 * profile(z, peaks[i], mask[i], width)
                opt.zero_grad(set_to_none=True)
                loss.backward()
                opt.step()
            net.eval()
            with torch.no_grad():
                raw = net(vx)
                q = (raw[:, :64] + vx[:, -192:-128]).sort(1).values
                nc = (vn[:, 0] * raw[:, -1].clamp(-3, 3).exp()).round().clamp(1, 128)
                pred = decoded(q.cpu().numpy(), nc.cpu().numpy())
                e = matching_errors(pred, refs, 1.0).mean()
            if e < best:
                best = e
                chosen = epoch
                state = deepcopy(net.state_dict())
            if epoch == 1 or epoch % 5 == 0:
                print(seed, epoch, chosen, best, e, time.ctime(), flush=True)
            if epoch - chosen >= 10:
                break
        net.load_state_dict(state)
        file = DIR / f"adapter_{seed}.npz"
        np.savez_compressed(
            file,
            **{
                k: p.detach().cpu().numpy()
                for k, p in zip(
                    ["w1", "b1", "w2", "b2", "out", "bias"], net.parameters()
                )
            },
        )
        specs.append(
            dict(file=file.name, sha256=digest(file), seed=seed, val=best, epoch=chosen)
        )
    (DIR / "training.json").write_text(
        json.dumps(
            dict(components=specs, device=DEVICE, base=digest(V4 / "model.json")),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    torch.set_num_threads(2 if FAST else 1)
    main()
