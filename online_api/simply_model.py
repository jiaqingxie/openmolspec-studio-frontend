"""Reproduce public Simply2D shifts on CPU with verified MIT source and CC BY 4.0 weights.

Kratena, Gartlgruber, Fröschl and Gärtner (2026), DOI 10.48436/3grjr-bv496.
"""

import json
import hashlib
import sys
import zipfile
from functools import lru_cache
import numpy as np
import torch
from torch import nn
from pathlib import Path

WORK = Path(__file__).resolve().parents[1] / ".runtime/precision/multi"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


SRC = WORK / "simply"
NAMES = {"19F": "f19", "31P": "p31", "11B": "b11", "29Si": "si29"}


@lru_cache(maxsize=1)
def source():
    f = SRC / "simply2d_code.zip"
    if digest(f) != "7be4108322dacd38b28630a3177a8d13d7f0574d056f03d386019392786e30f8":
        raise ValueError("Incorrect Simply2D source")
    folder = SRC / "model_code"
    folder.mkdir(exist_ok=True)
    with zipfile.ZipFile(f) as z:
        for name in (
            "build_pe_sidecar",
            "rdkit_cip_dump",
            "graphgps_het",
            "sgnn_reference",
            "solvents",
        ):
            code = z.read("simply2d/simply2d/" + name + ".py")
            if (
                not (folder / (name + ".py")).exists()
                or (folder / (name + ".py")).read_bytes() != code
            ):
                (folder / (name + ".py")).write_bytes(code)
    sys.path.insert(0, str(folder))
    from graphgps_het import GraphGPS
    from build_pe_sidecar import _rwse_and_spd
    import rdkit_cip_dump
    from solvents import solvent_id

    rdkit_cip_dump._init("canonical")
    return GraphGPS, rdkit_cip_dump.featurize, _rwse_and_spd, solvent_id


@lru_cache(maxsize=8)
def load(nuc, mode="finetune"):
    if mode not in ("scratch", "finetune"):
        raise ValueError("Unknown model")
    name = "models/heteronuclei/" + NAMES[nuc] + "_" + mode + ".pt"
    sums = SRC / "SHA256SUMS.txt"
    if (
        digest(sums)
        != "64ea640532d3789b7df59bd47ed385c22c83eee402b3538f29254a6a07e278bd"
    ):
        raise ValueError("Checksum manifest mismatch")
    ref = {
        line.split()[1]: line.split()[0]
        for line in sums.read_text().splitlines()
        if line.strip()
    }
    if digest(SRC / name) != ref[name]:
        raise ValueError("Checkpoint mismatch")
    data = torch.load(SRC / name, map_location="cpu", weights_only=True)
    dims = data["dims"]
    net = source()[0](
        **{
            k: dims[k]
            for k in ("hid", "heads", "depth", "pred_hid", "hetero", "solvent")
            if k in dims
        }
    )
    net.load_state_dict(data["model"])
    h = dims["pred_hid"]
    head = nn.Sequential(
        nn.Linear(dims["hid"], h),
        nn.GELU(),
        nn.Linear(h, h),
        nn.GELU(),
        nn.Linear(h, 1),
    )
    head.load_state_dict(data["head"])
    return net.eval(), head.eval(), data["head_y_std"], data["head_y_mean"]


@torch.inference_mode()
def forward(model, inputs):
    _, encode, positions, solvent_id = source()
    net, head, scale, center = model
    nf, ef, src, dst, rw, sp, sol = [], [], [], [], [], [], []
    offset = 0
    for smi, solvent in inputs:
        features = encode(smi)
        if features[0]:
            raise ValueError("Unsupported Simply2D chemistry")
        _, _, atom, bond, i, j, *_ = features
        n = len(atom)
        if n > 256:
            raise ValueError("Graph too large for desktop")
        p, dist = positions((n, i, j, 16, 20))
        nf.append(atom)
        ef.append(bond)
        src.append(i + offset)
        dst.append(j + offset)
        rw.append(p)
        sp.append(dist.reshape(n, n))
        sol.append(solvent_id(solvent))
        offset += n
    sizes = [len(x) for x in nf]
    b = len(sizes)
    length = max(sizes)
    grid = np.full((b, length, length), 22, dtype=np.int64)
    for i, n in enumerate(sizes):
        grid[i, :n, :n] = np.minimum(sp[i], 20)
        np.fill_diagonal(grid[i, :n, :n], 21)
    mask = np.arange(length)[None, :] < np.array(sizes)[:, None]
    h = net.encode(
        torch.tensor(np.vstack(nf), dtype=torch.float32),
        torch.tensor(np.vstack(rw), dtype=torch.float32),
        torch.tensor(np.concatenate(src), dtype=torch.long),
        torch.tensor(np.concatenate(dst), dtype=torch.long),
        torch.tensor(np.vstack(ef), dtype=torch.float32),
        torch.tensor(np.flatnonzero(mask)),
        torch.tensor(np.repeat(np.arange(b), sizes)),
        torch.tensor(grid),
        torch.tensor(mask),
        b,
        length,
        solvent=torch.tensor(sol),
    )
    pred = (head(h).flatten() * scale + center).numpy()
    if not np.isfinite(pred).all():
        raise ValueError("Non-finite chemical shift")
    return np.split(pred, np.cumsum(sizes)[:-1])
