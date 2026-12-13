"""Cross-fit the robust RBF model by molecule inside training. No test scores for selection."""

import json
import hashlib
import numpy as np
import torch
from rdkit import RDLogger
from collections import Counter
from scripts.select_precision_silicon import (
    FOLDER,
    prepare,
    encode,
    blocks,
    digest,
    macro,
    baseline,
    affinity,
    robust_fit,
)


def main():
    base, data = prepare("29Si")
    train, rows = data["train"], data["val"]
    ty = np.array([r[4] for r in train])
    vy = np.array([r[4] for r in rows])
    folds = np.array(
        [
            int(hashlib.sha256(("si-cv:" + r[0]).encode()).hexdigest(), 16) % 5
            for r in train
        ]
    )
    counts = Counter(r[0] for r in train)
    wt = np.array([1 / counts[r[0]] for r in train])
    tr, va = blocks(
        [encode(r[1], r[3]) for r in train], [encode(r[1], r[3]) for r in rows]
    )
    web = baseline(base, rows)

    def val_loss(p):
        return float(macro(rows, abs(vy - p))[1].mean())

    scores = []
    for scale in (0.5, 1.0, 1.5, 2.0):
        K = affinity(tr, "rbf", scale)
        for reg in (0.0003, 0.003, 0.03):
            for robust in (0.5, 1.5, 4.0):
                pred = np.zeros(len(train))
                for fold in range(5):
                    a = folds != fold
                    coef, center = robust_fit(
                        K[np.ix_(a, a)], ty[a], reg, robust, wt[a]
                    )
                    pred[~a] = K[np.ix_(~a, a)] @ coef + center
                loss = macro(train, abs(ty - pred))[1]
                scores.append(
                    dict(
                        kind="rbf",
                        scale=scale,
                        reg=reg,
                        robust=robust,
                        cv_mae=float(loss.mean()),
                    )
                )
        print(
            scale, min(s["cv_mae"] for s in scores if s["scale"] == scale), flush=True
        )
    scores.sort(key=lambda m: m["cv_mae"])
    top = scores[:5]
    predictions = []
    coefs = []
    for m in top:
        coef, center = robust_fit(
            affinity(tr, "rbf", m["scale"]), ty, m["reg"], m["robust"], wt
        )
        m["center"] = center
        predictions.append(affinity(va, "rbf", m["scale"]) @ coef + center)
        coefs.append(coef)
    v = np.mean(predictions, axis=0)

    def blend(w):
        return val_loss(web + w * (v - web))

    weight = float(min(np.arange(0.0, 1.001, 0.05), key=blend))
    f = FOLDER / "cv.npz"
    np.savez_compressed(
        f,
        smiles=[r[1] for r in train],
        solvents=[r[3] for r in train],
        coefs=np.array(coefs),
    )
    spec = dict(
        nucleus="29Si",
        baseline=digest(base / "model.json"),
        components=[dict(file=f.name, sha256=digest(f))],
        models=top,
        weight=weight,
        identities=len(counts),
        schema=1,
    )
    (FOLDER / "cv.json").write_text(json.dumps(spec, indent=2) + "\n")
    first = json.loads((FOLDER / "validation.json").read_text())
    report = dict(
        sha256=digest(FOLDER / "cv.json"),
        web=val_loss(web),
        mean_kernel=val_loss(v),
        selected=blend(weight),
        weight=weight,
        grid=scores,
    )
    # Audit both estimators, with preference fixed before inspecting either test set.
    chosen = "cv" if report["selected"] <= first["selected"] else "ensemble"
    decision = dict(spec=chosen, validation={"cv": report, "ensemble": first})
    (FOLDER / "decision.json").write_text(json.dumps(decision, indent=2) + "\n")
    print(chosen, {k: v for k, v in report.items() if k != "grid"})


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
