"""Reproduce public Simply2D shifts on CPU with verified MIT source and CC BY 4.0 weights.

Kratena, Gartlgruber, Fröschl and Gärtner (2026), DOI 10.48436/3grjr-bv496.
"""

import json
import sys
import numpy as np
import torch
from rdkit import RDLogger
from online_api.simply_model import WORK, load, forward, digest


def predict_rows(model, rows):
    out = []
    for i in range(0, len(rows), 32):
        batch = rows[i : i + 32]
        pred = forward(model, [(r["graph"][1], r["solvent"]) for r in batch])
        for p, r in zip(pred, batch):
            out.extend(float(np.mean(p[g])) for g in r["graph"][3])
    return np.array(out)


def replay(nuc):
    print("replay", nuc, flush=True)
    model = load(nuc)
    folder = WORK / nuc
    records = list(map(json.loads, (folder / "recent.jsonl").read_text().splitlines()))
    y = np.concatenate([r["refs"]["Simply2D"] for r in records])
    p = predict_rows(model, records)
    e = np.abs(y - p)
    print(
        nuc,
        e.shape,
        np.quantile(e, [0, 0.5, 0.9, 0.99, 1]),
        e.mean(),
        np.corrcoef(y, p)[0, 1],
        flush=True,
    )
    np.savez_compressed(
        folder / "simply.npz", pred=p, reference=y, rows=digest(folder / "recent.jsonl")
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    for nuc in sys.argv[1:]:
        replay(nuc)
