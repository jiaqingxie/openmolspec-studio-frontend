"""CPU inference with verified Simply2D H and C weights from TU Wien (CC BY 4.0).
Kratena, Gartlgruber, Fröschl & Gärtner, doi:10.48436/3grjr-bv496.
"""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import numpy as np
import torch
from torch import nn
from online_api.simply_model import source, forward

ROOT = Path(__file__).resolve().parents[1] / ".runtime/precision/hc2"
FILES = {
    "13C": {
        2: (
            "simply2d_13c_round2.pt",
            "3e09867877a53dfaa1c389c24af55280fdc41798e2d1dd9488cba4febce44b6f",
        ),
        1: (
            "simply2d_13c_round1.pt",
            "c9683ee0302fa4744ced19ec40be1b8e44904403e124b67d6a0bbe098f6c6517",
        ),
    },
    "1H": {
        2: (
            "h1_dedicated_r2.pt",
            "c5e71c9b21e28cf1cf4e475ce01977491652bfd8d70881bac9bcd1d07221eb95",
        ),
        1: (
            "h1_dedicated_r1.pt",
            "0c6fc89a7409fde3f32b242c312bdda912a22f1b13b6df9dde9cc5cb59169150",
        ),
    },
}


def verify(path, expected):
    h = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != expected:
        raise ValueError("Simply2D weight checksum mismatch")


def build(data, nucleus):
    architecture = source()[0]
    dims = dict(data["dims"])
    for k in ("solvent", "dist3d", "topicity"):
        dims.pop(k, None)
    with torch.device("meta"):
        net = architecture(**dims, solvent="solv_emb.weight" in data["model"])
        if nucleus == "1H":
            h = dims["pred_hid"]
            head = nn.Sequential(
                nn.Linear(dims["hid"], h),
                nn.GELU(),
                nn.Linear(h, h),
                nn.GELU(),
                nn.Linear(h, 1),
            )
        elif nucleus == "13C":
            head = net.head
        else:
            raise ValueError("Expected 1H or 13C")
    net.load_state_dict(data["model"], assign=True, strict=True)
    prefix = ""
    if nucleus == "1H":
        head.load_state_dict(data["head"], assign=True, strict=True)
        prefix = "head_"
    return (
        net.eval(),
        head.eval(),
        float(data[prefix + "y_std"]),
        float(data[prefix + "y_mean"]),
    )


@lru_cache(maxsize=4)
def load(nucleus, cycle):
    file, expected = FILES[nucleus][cycle]
    path = ROOT / file
    verify(path, expected)
    state = torch.load(path, map_location="cpu", weights_only=True, mmap=True)
    return build(state, nucleus)


def predict(nucleus, inputs, weight):
    if not 0 <= weight <= 1:
        raise ValueError("Invalid round 1 fraction")
    y = forward(load(nucleus, 2), inputs)
    if not weight:
        return y
    x = forward(load(nucleus, 1), inputs)
    return [
        b.astype(np.float64) * (1 - weight) + a.astype(np.float64) * weight
        for a, b in zip(x, y, strict=True)
    ]
