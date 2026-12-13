"""Select a silicon model using training and validation only. Leave both audit sets for a separate script."""

from __future__ import annotations
from collections import Counter
import json
import numpy as np
from scipy.linalg import solve
import torch
from rdkit import RDLogger
from online_api.silicon_kernel import encode, matrix, distances, affinity
from scripts.train_solution_precision import prepare, baseline, macro, WORK, digest

FOLDER = WORK / "silicon"


def robust_fit(kernel, y, reg, robust, weights):
    center = np.median(y)
    target = y - center
    base = reg / weights
    d = base
    for rep in range(5 if robust else 1):
        a = kernel.copy()
        a.flat[:: len(a) + 1] += d
        coef = solve(a, target, assume_a="pos", overwrite_a=True)
        if robust:
            d = base * np.maximum(1.0, np.abs(d * coef) / robust)
    return coef, float(center)


def blocks(train, queries):
    out = []
    for tr, te in zip(zip(*train), zip(*queries)):
        a, na, v = matrix(tr)
        b, nb, _ = matrix(te, v)
        out.append((distances(a, na, a, na), distances(b, nb, a, na)))
    return list(zip(*out))


def main():
    FOLDER.mkdir(exist_ok=True)
    base, data = prepare("29Si")
    train, rows = data["train"], data["val"]
    tx = [encode(r[1], r[3]) for r in train]
    vx = [encode(r[1], r[3]) for r in rows]
    tr, va = blocks(tx, vx)
    ty = np.array([r[4] for r in train])
    vy = np.array([r[4] for r in rows])
    counts = Counter(r[0] for r in train)
    wt = np.array([1 / counts[r[0]] for r in train])
    web = baseline(base, rows)

    def loss(pred):
        return float(macro(rows, abs(vy - pred))[1].mean())

    print("web", loss(web), flush=True)
    models = []
    for kind in ("laplace", "rbf", "joint"):
        for scale in (1.0, 3.0, 6.0):
            kernel = affinity(tr, kind, scale)
            v = affinity(va, kind, scale)
            for reg in (0.0003, 0.003, 0.03):
                for robust in (0.0, 1.5):
                    coef, center = robust_fit(kernel, ty, reg, robust, wt)
                    pred = v @ coef + center
                    cfg = dict(
                        kind=kind,
                        scale=scale,
                        reg=reg,
                        robust=robust,
                        center=center,
                        val=loss(pred),
                    )
                    models.append((cfg, coef, pred))
        print(
            kind, min(m[0]["val"] for m in models if m[0]["kind"] == kind), flush=True
        )
    models.sort(key=lambda m: m[0]["val"])
    # Average the top five distinct settings to reduce validation noise.
    top = models[:5]
    v = np.mean([m[2] for m in top], axis=0)

    def blend(w):
        return loss(web + w * (v - web))

    weight = float(min(np.arange(0.0, 1.001, 0.05), key=blend))
    f = FOLDER / "components.npz"
    np.savez_compressed(
        f,
        smiles=[r[1] for r in train],
        solvents=[r[3] for r in train],
        coefs=np.array([m[1] for m in top]),
    )
    spec = dict(
        nucleus="29Si",
        baseline=digest(base / "model.json"),
        components=[dict(file=f.name, sha256=digest(f))],
        models=[m[0] for m in top],
        weight=weight,
        identities=len(counts),
        schema=1,
    )
    (FOLDER / "ensemble.json").write_text(json.dumps(spec, indent=2) + "\n")
    report = dict(
        sha256=digest(FOLDER / "ensemble.json"),
        train_identities=len(counts),
        train_n=len(train),
        val_identities=len(set(r[0] for r in rows)),
        val_n=len(rows),
        web=loss(web),
        mean_kernel=loss(v),
        selected=blend(weight),
        weight=weight,
        grid=[m[0] for m in models],
    )
    (FOLDER / "validation.json").write_text(json.dumps(report, indent=2) + "\n")
    print({k: v for k, v in report.items() if k != "grid"})


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
