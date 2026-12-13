"""Estimate weights on the two released networks' validation predictions. Separate audit on fold 2."""

import csv
import json
import sys
from collections import Counter
import numpy as np
from online_api.simply_model import WORK, SRC, digest, NAMES
from scripts.evaluate_forward_candidates import interval


def decide(nuc):
    dest = WORK / nuc
    dest.mkdir(exist_ok=True)
    files = SRC / "data/heteronuclei/predictions" / nuc
    sums = SRC / "SHA256SUMS.txt"
    if (
        digest(sums)
        != "64ea640532d3789b7df59bd47ed385c22c83eee402b3538f29254a6a07e278bd"
    ):
        raise ValueError("Bad manifest")
    expected = {
        r.split()[1]: r.split()[0] for r in sums.read_text().splitlines() if r.strip()
    }
    preds = []
    for name in ("ours", "scratch"):
        path = files / (name + ".csv")
        if digest(path) != expected[str(path.relative_to(SRC))]:
            raise ValueError(name)
        with path.open() as f:
            records = [r for r in csv.DictReader(f) if r["fold"] in ("1", "2")]
        preds.append(
            {
                (int(r["fold"]), r["smiles"], int(r["rank"])): (
                    float(r["y"]),
                    float(r["pred"]),
                )
                for r in records
            }
        )
        assert len(preds[-1]) == len(records)
    a, b = preds
    assert a.keys() == b.keys()
    assert not {x for i, x, k in a if i == 1}.intersection(x for i, x, k in a if i == 2)
    spec = dict(
        nucleus=nuc,
        parameter="fraction of scratch model",
        sha256={
            m: expected["models/heteronuclei/" + NAMES[nuc] + "_" + m + ".pt"]
            for m in ("finetune", "scratch")
        },
    )
    for fold in (1, 2):
        keys = sorted(k for k in a if k[0] == fold)
        x = np.array([a[k] for k in keys])
        y = np.array([b[k] for k in keys])
        assert np.allclose(x[:, 0], y[:, 0], atol=1e-5)
        ref = x[:, 0]
        groups = np.array([k[1] for k in keys])

        def loss(w):
            return abs((1 - w) * x[:, 1] + w * y[:, 1] - ref)

        if fold == 1:
            l = [float(loss(w / 20).mean()) for w in range(21)]
            w = float(np.argmin(l) / 20)
            spec.update(weight=w, val_count=len(keys), val_grid=l)
            (dest / "pair.json").write_text(json.dumps(spec, indent=2) + "\n")
        else:
            scores = dict(
                n=len(keys),
                molecules=len(set(groups)),
                weight=w,
                finetune=float(loss(0).mean()),
                scratch=float(loss(1).mean()),
                pair=float(loss(w).mean()),
                gain_ci=interval(loss(0) - loss(w), groups),
                decision=digest(dest / "pair.json"),
            )
            print(nuc, scores, flush=True)
            (dest / "pair_test.json").write_text(json.dumps(scores, indent=2) + "\n")


if __name__ == "__main__":
    for n in sys.argv[1:]:
        decide(n)
