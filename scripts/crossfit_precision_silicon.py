"""Learn a correction for multiple silicon environments from unassigned training spectra.

The kernel and backbone see no multi-environment molecules at all. For the
correction, keep all spectra of each connectivity in the same fold, assign
training peaks by rank, and compare only unordered sets in the held-out fold.
"""

from collections import Counter
import hashlib
import json
import numpy as np
import torch
from rdkit import RDLogger
from scripts.train_solution_precision import prepare, baseline, ROOT, digest
from scripts.select_precision_silicon import FOLDER, robust_fit, blocks, affinity
from scripts.audit_precision_silicon import pool, external
from online_api.silicon_kernel import SiliconKernel
from scripts.multisite_precision_silicon import collect, evaluate


def fit(k, panels, prior):
    # Never include the held-out fold's observed shifts or pseudo-labels.
    inds = np.concatenate([np.arange(s.start, s.stop) for _, s, *_ in panels])
    assert len(set(inds)) == len(inds)
    train = k[np.ix_(inds, inds)]
    counts = Counter(p[0] for p in panels)
    weights = np.concatenate(
        [np.full(len(y), 2.0 / (len(y) * counts[key])) for key, _, y, _, _ in panels]
    )
    local = prior[inds]
    shifts = local.copy()
    reassigned = []
    last = None
    for i in range(3):
        targets = []
        start = 0
        for _, _, y, _, _ in panels:
            section = shifts[start : start + len(y)]
            targets.extend(y[np.argsort(np.argsort(section, kind="stable"))])
            start += len(y)
        targets = np.array(targets)
        if i:
            reassigned.append(int((last != targets).sum()))
        last = targets
        coefs, center = robust_fit(train, targets - local, 0.03, 2.0, weights)
        shifts = local + center + train @ coefs
    return inds, coefs, center, reassigned


def stats(panels, web, prior, pred):
    result = evaluate(panels, web, pred, np.ones(len(pred), dtype=bool))
    compare = evaluate(panels, prior, pred, np.ones(len(pred), dtype=bool))
    return dict(
        n=result["n"],
        observations=result["observations"],
        web=result["web"]["mean"],
        prior=compare["web"]["mean"],
        corrected=result["unconditional"],
        ci_vs_prior=compare["unconditional"]["ci95"],
        scaffold_ci_vs_prior=compare["unconditional"]["scaffold_ci95"],
    )


def main():
    base, data = prepare("29Si")
    confirm = json.loads(
        (ROOT / "results/precision_silicon_multisite.json").read_text()
    )
    sha = digest(FOLDER / "cv.json")
    assert sha == confirm["sha256"]
    spec = json.loads((FOLDER / "cv.json").read_text())
    assert digest(base / "model.json") == spec["baseline"]
    assert all(digest(FOLDER / r["file"]) == r["sha256"] for r in spec["components"])
    model = SiliconKernel(FOLDER, spec)
    reserved, roles = pool(base)
    ext, _ = external(roles)
    used = {r[0] for part in [*data.values(), reserved, ext] for r in part}
    rows, features, panels, _ = collect(roles, used)
    assert not used.intersection(r[0] for r in rows)
    web = baseline(base, rows)
    prior = web + spec["weight"] * (model.predict_encoded(features) - web)
    tr, va = blocks(features, features)
    k = affinity(tr, "rbf", 1.0)

    def fold(key):
        return (
            int(hashlib.sha256(("29Si-multi-v1:" + key).encode()).hexdigest(), 16) % 5
        )

    def select(role):
        return [p for p in panels if p[-1] == role]

    train = select("train")
    pred = np.full(len(prior), np.nan)
    folds = []
    for i in range(5):
        learn = [p for p in train if fold(p[0]) != i]
        held = [p for p in train if fold(p[0]) == i]
        assert not set(p[0] for p in learn) & set(p[0] for p in held)
        ids, coef, center, history = fit(k, learn, prior)
        test = np.array(
            [
                j
                for j, r in enumerate(rows)
                if roles[r[0]] == "train" and fold(r[0]) == i
            ]
        )
        assert not set(test) & set(ids) and np.isnan(pred[test]).all()
        pred[test] = prior[test] + center + k[np.ix_(test, ids)] @ coef
        folds.append(
            dict(
                held=len(set(p[0] for p in held)),
                fit=len(set(p[0] for p in learn)),
                reassigned=history,
            )
        )
    assert sum(r["held"] for r in folds) == 335
    ids, coef, center, history = fit(k, train, prior)
    test = np.array([j for j, r in enumerate(rows) if roles[r[0]] != "train"])
    assert np.isnan(pred[test]).all()
    pred[test] = prior[test] + center + k[np.ix_(test, ids)] @ coef
    assert np.isfinite(pred).all()
    out = FOLDER / "multisite.npz"
    np.savez_compressed(
        out,
        smiles=[rows[i][1] for i in ids],
        roots=[rows[i][2] for i in ids],
        solvent=[rows[i][3] for i in ids],
        coef=coef,
        center=center,
    )
    results = dict(
        sha256=sha,
        correction=digest(out),
        folds=folds,
        reassigned=history,
        identity_overlap=0,
        exploratory=True,
        panels={},
    )
    for title, selected in dict(
        crossfit_train=train,
        validation=select("val"),
        test=select("test"),
        all_out_of_fit=panels,
    ).items():
        v = stats(selected, web, prior, pred)
        results["panels"][title] = v
        print(title, v, flush=True)
    np.testing.assert_allclose(
        results["panels"]["all_out_of_fit"]["prior"],
        confirm["stats"]["all_unused"]["unconditional"]["mean"],
    )
    (ROOT / "results/precision_silicon_crossfit.json").write_text(
        json.dumps(results, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
