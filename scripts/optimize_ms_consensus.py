"""Seek simultaneous, paired improvements on both released MS/MS metrics."""

import json
from itertools import product

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold

from openmolspec_bench.ms import spectrum_metrics
from scripts.benchmark_ms_blend import load, mass_bins
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import ROOT
from scripts.precision_data import WORK


def pooled(peaks):
    bins = mass_bins(peaks)
    valid = (bins >= 0) & (bins < 150000) & (peaks[:, 1] > 0)
    bins, peaks = bins[valid], peaks[valid]
    order = np.lexsort((-peaks[:, 1], bins))
    idx = order[np.unique(bins[order], return_index=True)[1]]
    return bins[idx], peaks[idx]


def prep(a, b, ref):
    raw = [pooled(q) for q in (a, b, np.asarray(ref))]
    keys = np.unique(np.concatenate([bins for bins, _ in raw]))
    mat = np.zeros((3, len(keys)))
    mz = np.zeros(len(keys))
    for i in [2, 1, 0]:
        bins, p = raw[i]
        ix = np.searchsorted(keys, bins)
        mat[i, ix] = p[:, 1]
        mz[ix] = p[:, 0]
    for i in (0, 1):
        order = np.argsort(-mat[i], kind="stable")
        mat[i, order[100:]] = 0
        mat[i] /= max(1e-10, np.linalg.norm(mat[i]))
    return (*mat, mz)


def metric(p, y):
    cosine = p @ y / (np.maximum(np.linalg.norm(p, axis=1), 1e-12) * np.linalg.norm(y))
    a, b = p / np.maximum(p.sum(1, keepdims=True), 1e-12), y / y.sum()
    # Entropy similarity as a sum over the intersection of supports.
    j = a + b
    ent = (
        (
            j * np.log(j.clip(min=1e-30))
            - a * np.log(a.clip(min=1e-30))
            - b * np.log(b.clip(min=1e-30))
        ).sum(1)
    ) / np.log(4)
    return np.stack([cosine, ent], axis=1)


def predict(a, b, configs):
    mix, novel, power, count = np.asarray(configs).T[:, :, None]
    scores = (1 - mix) * a + mix * b
    scores = np.where(a == 0, scores * novel, scores) ** power
    order = np.argsort(-scores, axis=1, kind="stable")
    rank = np.empty_like(order)
    np.put_along_axis(rank, order, np.arange(len(a))[None, :], axis=1)
    return np.where(rank < count, scores, 0)


def scores(split, configs):
    left, right = [load(k, split) for k in ["glacier", "iceberg"]]
    assert set(left) == set(right)
    result, groups = [], []
    for key in sorted(left):
        row, x = left[key]
        other, y = right[key]
        assert (
            row["reference_peaks"] == other["reference_peaks"]
            and row["spec_id"] == other["spec_id"]
        )
        ref = row["reference_peaks"]
        a, b, target, mz = prep(x, y, ref)
        p = predict(a, b, configs)
        values = metric(p, target)
        if len(result) < 10:
            for i in [0, -1]:
                actual = spectrum_metrics(x if i == 0 else np.stack([mz, p[i]], 1), ref)
                np.testing.assert_allclose(
                    values[i],
                    [actual["cosine_similarity"], actual["entropy_similarity"]],
                    atol=1.0e-7,
                )
        result.append(values)
        groups.append(
            MurckoScaffold.MurckoScaffoldSmiles(mol=Chem.MolFromSmiles(row["smiles"]))
            or key
        )
    return np.asarray(result), np.asarray(groups), set(left)


def main():
    RDLogger.DisableLog("rdApp.*")
    configs = [(0.0, 0.0, 1.0, 100)] + list(
        product(
            [0.1, 0.2, 0.3, 0.4, 0.5],
            [0.0, 0.15, 0.4, 0.7, 1.0],
            [0.85, 1.0, 1.15, 1.3],
            [30, 60, 100],
        )
    )
    val, vg, vkeys = scores("val", configs)
    gain = val - val[:, 0:1]
    # Require improvements in both metrics, penalize noisy estimates.
    reward = (gain.mean(0) - gain.std(0) / np.sqrt(len(val))).min(1)
    best = int(reward.argmax())
    report = dict(
        n_val=len(val),
        trials=len(configs),
        config=configs[best],
        val_baseline=val.mean(0)[0].tolist(),
        val_selected=val.mean(0)[best].tolist(),
        gain_floor=float(reward[best]),
    )
    (WORK / "ms_choice.json").write_text(json.dumps(report, indent=2))
    print(report, flush=True)
    if best:
        test, g, keys = scores("test", [configs[0], configs[best]])
        assert not keys & vkeys
        valid = ~np.isin(g, vg)
        test, g = test[valid], g[valid]
        report.update(n_test=len(test), n_scaffolds=len(set(g)))
        for i, name in enumerate(["cosine", "entropy"]):
            d = test[:, 1, i] - test[:, 0, i]
            report[name] = dict(
                web=float(test[:, 0, i].mean()),
                selected=float(test[:, 1, i].mean()),
                gain=float(d.mean()),
                ci95=interval(d, g),
            )
        print(report, flush=True)
    (ROOT / "results/precision_ms_consensus.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
