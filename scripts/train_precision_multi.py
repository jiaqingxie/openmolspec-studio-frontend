"""Train on unordered multi-site lists. Test data are not opened during model selection."""

import os
import json
import sys
import time
from copy import deepcopy
import numpy as np
from rdkit import RDLogger
import torch
from torch.nn import functional as F
from online_api.hc_ensemble import ShiftNetwork
from scripts.data_precision_multi import WORK, read, digest, ROOT
from scripts.model_precision_multi import (
    prepare_rows,
    batches,
    ordered,
    shifts,
    metrics,
)


def train(nuc):
    folder = WORK / nuc
    if os.environ.get("MULTI_CPU") == "1":
        folder = folder / "cpu"
        folder.mkdir(exist_ok=True)
    source = WORK.parent / "solution" / nuc
    manifest = json.loads((ROOT / "online_api/precision_models.json").read_text())
    assert digest(source / "ensemble.json") == manifest["solution"][nuc]
    cfg = json.loads((source / "ensemble.json").read_text())
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(nuc, "reading", device, time.ctime(), flush=True)
    rows = read(nuc, "train")
    values = read(nuc, "val")
    tr = prepare_rows(rows, nuc)
    va = prepare_rows(values, nuc)
    bs = {"11B": 32, "31P": 80, "19F": 192}[nuc]
    valid = batches(va, device, bs)
    parts = []
    for rep, c in enumerate(cfg["components"]):
        f = source / c["file"]
        assert digest(f) == c["sha256"]
        seed = 71281 + rep
        torch.manual_seed(seed)
        rng = np.random.default_rng(seed)
        rng.shuffle(tr)
        dest = folder / f"multi_{rep}.pt"
        meta = folder / (dest.name + ".json")
        if device == "cpu" and meta.exists():
            item = json.loads(meta.read_text())
            assert digest(dest) == item["sha256"] and item["seed"] == seed
            assert item.get("source", digest(f)) == digest(f)
            parts.append(item)
            continue
        train_batches = batches(tr, device, bs)
        state = torch.load(f, map_location="cpu", weights_only=True)
        net = ShiftNetwork(state["width"], state["depth"])
        net.load_state_dict(state["net"])
        net.to(device)
        scale, center = state["scale"], state["center"]
        model = (net, center, scale)
        net.eval()
        val0 = float(metrics(values, shifts(model, valid))[1].mean())
        best, epoch0, chosen = val0, 0, deepcopy(net.state_dict())
        opt = torch.optim.AdamW(
            net.parameters(), lr=[0.00025, 0.0005, 0.00015][rep], weight_decay=0.01
        )
        sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, factor=0.4, patience=4)
        print(nuc, rep, "start", val0, time.ctime(), flush=True)
        beta = {"11B": 0.25, "31P": 0.6, "19F": 0.45}[nuc]
        for epoch in range(1, 91 if device == "cuda" else 46):
            net.train()
            for i in rng.permutation(len(train_batches)):
                (a, b, roots, sol), idx, y, w = train_batches[i]
                sol = sol.masked_fill(
                    torch.rand_like(sol, dtype=torch.float32) < 0.12, 0
                )
                pred = net(a, b, roots, sol)[:, 0] * scale + center
                e = F.smooth_l1_loss(ordered(pred, idx), y, reduction="none", beta=beta)
                loss = (e * w).sum() / w.sum()
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 10.0)
                opt.step()
            net.eval()
            score = float(metrics(values, shifts(model, valid))[1].mean())
            sched.step(score)
            if score < best - 1.0e-5:
                best, epoch0, chosen = score, epoch, deepcopy(net.state_dict())
            if epoch % 10 == 0:
                print(nuc, rep, epoch, epoch0, best, time.ctime(), flush=True)
            if epoch - epoch0 >= 14:
                break
        state["net"] = {k: v.cpu() for k, v in chosen.items()}
        dest = folder / f"multi_{rep}.pt"
        torch.save(state, dest)
        parts.append(
            dict(
                file=dest.name,
                sha256=digest(dest),
                start=val0,
                best=best,
                epoch=epoch0,
                seed=seed,
            )
        )
        parts[-1]["source"] = digest(f)
        meta.write_text(json.dumps(parts[-1]))
        print(nuc, rep, parts[-1], flush=True)
    spec = dict(
        nucleus=nuc,
        components=parts,
        pretrained=digest(source / "ensemble.json"),
        baseline=cfg["baseline"],
        data=digest(WORK / nuc / "data.json"),
    )
    (folder / "trained.json").write_text(json.dumps(spec, indent=2) + "\n")
    print("complete", nuc, time.ctime(), flush=True)


if __name__ == "__main__":
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    for k in sys.argv[1:]:
        train(k)
