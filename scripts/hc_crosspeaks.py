"""Frozen external and scaffold split for testing H/C coordinates on experimental HSQC."""

import json, sys, time
import numpy as np
from rdkit import RDLogger
import torch
from scripts.score_precision_hsqc import records, DIR, SOURCE, SOLVENT_CLASS
from scripts.hc_public_panels import WORK, ROOT
from scripts.prepare_hsqc_benchmarks import matched_count
from openmolspec_bench.nmr_cosine import peak_profile_cosine
from online_api.warm_worker import _run_transpeaknet
from online_api import precision, hsqc_ensemble

DEST = WORK / "hsqc_portable"
DEST.mkdir(exist_ok=True)


def measure(pred, target):
    hits = matched_count(pred, target, [2.0, 0.2])
    return [
        2 * hits / (len(pred) + len(target)),
        peak_profile_cosine(pred, target, [1.0, 0.05]),
        hits / len(target),
    ]


def previous(split, rows):
    parent = DEST / split
    parent.mkdir(exist_ok=True)
    metrics = np.load(DIR / f"hsqc_{split}.npz")
    assert list(metrics["ik14"]) == [r["ik14"] for r in rows]
    cfg = precision.MANIFEST["hsqc"]
    pos = next(
        i for i, w in enumerate(metrics["weights"]) if np.allclose(w, cfg["weights"])
    )
    model, _ = precision.hmbc_model()
    for j, r in enumerate(rows):
        file = parent / (r["ik14"] + ".json")
        if file.exists():
            cached = json.loads(file.read_text())
            assert (
                cached["revision"] == precision.REVISION
                and cached["smiles"] == r["smiles"]
            )
            continue
        s = r["smiles"]
        sol = {
            "C5D5N": "pyridine-d5",
            "MeOD": "CD3OD",
            "methanol-d4": "CD3OD",
            "Methanol-d4": "CD3OD",
        }.get(r["solvent"], r["solvent"])
        if sol not in SOLVENT_CLASS:
            sol = "unknown"
        base = _run_transpeaknet(dict(smiles=s, source=SOURCE, solvent=sol))
        xy, idx = hsqc_ensemble.mixed_sites(base, model, cfg["weights"])
        target = np.array([[p["c"], p["h"]] for p in r["peaks"]])
        old = metrics["scores"][j, pos]
        new = np.array(measure(xy, target))
        if not np.allclose(old, new, atol=1e-6):
            print(
                "difference", split, j, r["ik14"], sol, old, new, new - old, flush=True
            )
        assert np.allclose(old, new, atol=1e-6)
        rec = dict(
            revision=precision.REVISION,
            smiles=s,
            solvent=sol,
            group=r["scaffold"],
            ik14=r["ik14"],
            peaks=base["hsqc_predicted"],
            precision=xy.tolist(),
            ids=idx,
            target=target.tolist(),
        )
        tmp = file.with_suffix(".pending")
        tmp.write_text(json.dumps(rec, allow_nan=False))
        tmp.replace(file)
        if j % 100 == 0:
            print(split, j, time.ctime(), flush=True)
    print("verified", split, len(rows), flush=True)


def load(split):
    keys = np.load(DIR / f"hsqc_{split}.npz")["ik14"]
    return [json.loads((DEST / split / (k + ".json")).read_text()) for k in keys]


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    data, _ = records()
    for split in ("val", "test", "external"):
        previous(split, data[split])
