"""Cross-scaffold EI mass spectra from structure, benchmark the actual returned peaks."""
from __future__ import annotations

import json
from itertools import product

import numpy as np
from online_api.ei_ensemble import (
    EICandidate as EICandidate, apply_kernel, encode, kernel, peak_list, reindex, unit,
)

from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import DATA, OUT, ROOT, digest


def components(train_x, train_mass, train_y, query_x, query_mass):
    # Kernel regression on counts, once on absolute masses and once on neutral losses.
    left, right = train_x.astype(float), query_x.astype(float)
    k = kernel(left, left)
    kq = kernel(right, left)
    mz = np.rint(train_mass).astype(int)[:, None] - np.arange(-5, 515)
    loss = reindex(train_y, mz, 15)
    targets = np.hstack((unit(train_y), unit(loss)))
    for alpha in (.03, .3, 3.):
        weights = np.linalg.solve(k + alpha*np.eye(len(k)), targets)
        yield alpha, weights, *apply_kernel(kq @ weights, query_mass)


def scores(y, prediction):
    return (unit(y)*unit(prediction)).sum(1)


def search(train, val, x, mass, y, base):
    best = (-1, None)
    for alpha, _, absolute, neutral in components(x[train], mass[train], y[train], x[val], mass[val]):
        for a, b in product(range(6), repeat=2):
            if a+b > 5:
                continue
            p = peak_list(((5-a-b)*unit(base[val]) + a*absolute + b*neutral)/5, mass[val])
            cosine = float(scores(y[val], p).mean())
            if cosine > best[0]:
                best = (cosine, dict(alpha=alpha, weights=[(5-a-b)/5, a/5, b/5]))
    return best


def report(y, base, pred, group):
    new = scores(y, pred)
    old = scores(y, base)
    result = {"n": len(old), "scaffolds": len(set(group)), "web": float(old.mean()),
              "candidate": float(new.mean()), "delta": float((new-old).mean()),
              "ci95": interval(new-old, group)}
    for name, p in [("web", base), ("candidate", pred)]:
        result[name+"_base_peak_accuracy"] = float(np.mean(y.argmax(1) == p.argmax(1)))
        result[name+"_sqrt_cosine"] = float(scores(np.sqrt(y), np.sqrt(p)).mean())
    return result


def main():
    from online_api import v7_tasks as web

    web.torch.set_num_threads(1)
    path = DATA / "massbank_eims.jsonl"
    rows = list(map(json.loads, path.read_text().splitlines()))
    splits = np.array([r["split"] for r in rows])
    groups = np.array([r["scaffold"] for r in rows])
    for field in ("ik14", "scaffold"):
        owner = {}
        for row in rows:
            if not row[field] or owner.setdefault(row[field], row["split"]) != row["split"]:
                raise ValueError(f"Missing or overlapping {field}")
    train, val, test = (splits == s for s in ("train", "val", "test"))
    fps, masses = zip(*(encode(r["smiles"]) for r in rows))
    x, mass = np.stack(fps), np.asarray(masses)
    y = np.stack([web._bin_peaks_1da(r["peaks"]) for r in rows]).astype(float)
    base = np.zeros_like(y)
    for i in np.where(~train)[0]:
        peaks = web._task_eims_forward({"smiles": rows[i]["smiles"]})["peaks"]
        base[i] = web._bin_peaks_1da([(p["mz"], p["intensity"]) for p in peaks])
    if np.any(y.max(axis=1) <= 0):
        raise ValueError("Empty target spectrum")
    score, config = search(train, val, x, mass, y, base)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ei_model.json").write_text(json.dumps(config, indent=2)+"\n")
    print("validation", score, config, flush=True)
    a, b, c = config["weights"]
    pred = np.zeros_like(base)
    for alpha, coef, absolute, neutral in components(x[train], mass[train], y[train], x[~train], mass[~train]):
        if alpha == config["alpha"]:
            pred[~train] = peak_list(a*unit(base[~train])+b*absolute+c*neutral, mass[~train])
            np.savez_compressed(OUT / "ei_model.npz", train_fp=x[train], coef=coef, weights=[a, b, c])
            break
    result = dict(selection=config, n_train=int(train.sum()), data_sha256=digest(path),
                  worker_sha256=digest(web.CPU_CKPT_DIR / "mindspec_eims_fwd.pt"))
    for label, mask in [("val", val), ("test", test)]:
        result[label] = report(y[mask], base[mask], pred[mask], groups[mask])
        print(label, result[label], flush=True)
    np.savez_compressed(OUT / "ei_paired.npz", y=y[~train], web=base[~train], candidate=pred[~train],
                        split=splits[~train], scaffold=groups[~train])
    (ROOT / "results/ei_candidates_20261213.json").write_text(json.dumps(result, indent=2)+"\n")


if __name__ == "__main__":
    main()
