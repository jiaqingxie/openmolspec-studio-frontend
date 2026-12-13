"""Exploratory blends of released checkpoints. Never train on panel targets."""

import json
import numpy as np
from rdkit import RDLogger
from scripts.hc_public_panels import WORK, FILES, REF, panel, predictions, score


def summarize(rows, err, ref):
    labels, codes = np.unique([r["group"] for r in rows], return_inverse=True)
    delta = np.array(ref) - np.array(err)
    sums = np.bincount(codes, weights=delta)
    counts = np.bincount(codes)
    draw = np.random.default_rng(987).integers(len(labels), size=(4000, len(labels)))
    dist = sums[draw].sum(1) / counts[draw].sum(1)
    return dict(
        n=len(rows),
        sources=len(labels),
        mean=float(np.mean(err)),
        gain=delta.mean(),
        interval=np.percentile(dist, [2.5, 97.5]).tolist(),
        wins=int((delta > 0).sum()),
        losses=int((delta < 0).sum()),
    )


def ablation(label):
    rows = panel(label)
    variants = (
        ["h1_dedicated_r1"]
        if label == "OL500_1H"
        else ["round1", "h1trunk_shared_r2", "round0"]
    )
    ref = predictions(label, REF[label])
    keep = set(
        json.loads((WORK / "identities.json").read_text())["panels"][label]["known"]
    )
    rows = [r for r in rows if r["key"] not in keep]
    base = [score(label, r, ref[r["id"]]) for r in rows]
    result = {}
    for name in variants:
        alt = predictions(label, name)
        for w in [0.25, 0.5]:
            err = []
            for r in rows:
                a, b = ref[r["id"]], alt[r["id"]]
                assert a.keys() == b.keys()
                p = {i: ((1 - w) * x + w * b[i]) for i, x in a.items()}
                err.append(score(label, r, p))
            stats = summarize(rows, err, base)
            print(
                label,
                name,
                w,
                round(np.mean(base), 6),
                round(stats["mean"], 6),
                np.round(stats["interval"], 6),
                flush=True,
            )
            result[name + "-" + str(w)] = stats
    return result


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    (WORK / "rounds.json").write_text(
        json.dumps({name: ablation(name) for name in FILES}, indent=2) + "\n"
    )
