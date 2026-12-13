"""Tune unresolved peak merging and mixture on separate spectra. Preserve atom identities."""

from __future__ import annotations

import gzip
import hashlib
import json
import pickle
from types import SimpleNamespace

import numpy as np
import torch
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold
from scipy.optimize import linear_sum_assignment

from online_api.hc_ensemble import HCEnsemble
from openmolspec.assigned_shifts import (
    PeakSpectrumPredictor,
    combine_sites,
    merge_peaks,
)
from openmolspec_bench.carbon import group_carbon_shifts
from openmolspec_bench.data import readonly_lmdb
from openmolspec_bench.peak_evaluation import matching_errors
from openmolspec_bench.runner import read_prediction_folds
from scripts.compare_assigned_hc import DATASETS, reference
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import ROOT, digest
from scripts.train_hc_peak_learning import read_rows
from scripts.train_hc_precision import ASSIGNED, DEST

WEAK = ROOT / ".runtime/forward-tuning/hc-peak-learning"
PROTON = ROOT.parent / "runs/peak-models-selected/1H"
FOLDS = ROOT.parents[1] / "models/nmrnetpp"


def order(key):
    return hashlib.sha256(("mindspec-peaks-v1/" + key).encode()).digest()


def excluded():
    with gzip.open(ASSIGNED, "rt") as f:
        skip = {row[0] for row in map(json.loads, f)}
    for role in ("train", "val"):
        path = WEAK / (role + ".pkl.gz")
        assert (
            digest(path)
            == json.loads((WEAK / "manifest.json").read_text())["files"][role]
        )
        if role == "train":
            skip.update(row[0] for row in read_rows(path))
    return skip


def fold_records(name):
    files = sorted(
        (FOLDS / "results" / (name + "_C")).glob("cv_seed_42_fold_*/*.out.pkl")
    )
    assert len(files) == 5
    folds = read_prediction_folds(files)
    with readonly_lmdb(FOLDS / "data_ours" / (name + "_C") / "valid.lmdb") as env:
        with env.begin() as tx:
            smiles = [pickle.loads(v)["smiles"] for _, v in tx.cursor()]
    for i in sorted(set.intersection(*map(set, folds))):
        yield smiles[i], np.stack([fold[i] for fold in folds]).mean(0)


def examples(name, nuc, skip):
    if name == "val":
        for key, smi, _, _, _, hp, _ in read_rows(WEAK / "val.pkl.gz"):
            if key not in skip:
                skip.add(key)
                yield key, smi, hp, None
        return
    refs = reference(
        SimpleNamespace(nucleus=nuc, external=ROOT.parent / "data/align_eval"), name
    )
    records = fold_records(name) if nuc == "13C" else ((s, None) for s in refs)
    for smi, raw in records:
        mol = Chem.MolFromSmiles(smi)
        if not mol:
            continue
        canon = Chem.MolToSmiles(mol)
        if canon not in refs:
            continue
        key = Chem.MolToInchiKey(mol).split("-")[0]
        if not key or key in skip:
            continue
        if nuc == "1H" and not any(
            a.GetAtomicNum() > 1 and a.GetTotalNumHs(includeNeighbors=True)
            for a in mol.GetAtoms()
        ):
            continue
        skip.add(key)
        yield key, smi, refs[canon], raw


def sample(name, nuc, skip, base, net, limit=1200):
    data = sorted(examples(name, nuc, skip), key=lambda r: order(r[0]))
    print(name, nuc, len(data), flush=True)
    rows = []
    for key, smi, ref, raw in data[:limit]:
        mol = Chem.MolFromSmiles(smi)
        if nuc == "1H":
            old = base.predict(smi)["sites"]
        else:
            old = sorted(
                group_carbon_shifts(mol, raw), key=lambda s: s["atom_indices"][0]
            )
        new = net.predict(smi, nuc)
        assert [s["atom_indices"] for s in old] == [s["atom_indices"] for s in new]
        scaffold = MurckoScaffold.MurckoScaffoldSmiles(mol=mol) or key
        rows.append((key, scaffold, old, new, ref))
    return rows, len(data)


def metrics(peaks, truth, penalty):
    # Analytic integral of products of equal-width Gaussian peaks.
    width = 0.3 if penalty == 1 else 2.0

    def overlap(a, b):
        return np.exp(-np.square(np.subtract.outer(a, b) / (2 * width))).sum()

    sims = []
    for a, b in zip(peaks, truth):
        d = np.abs(np.subtract.outer(a, b))
        i, j = linear_sum_assignment(d)
        sims.append(
            [
                np.exp(-d[i, j].mean() / penalty),
                overlap(a, b) / np.sqrt(overlap(a, a) * overlap(b, b)),
            ]
        )
    return np.column_stack([matching_errors(peaks, truth, penalty), sims])


def predict(rows, w, gap):
    return [
        [p["shift_ppm"] for p in merge_peaks(combine_sites(a, b, w), gap)]
        for _, _, a, b, _ in rows
    ]


def run(nuc, skip, net, specs):
    proton = nuc == "1H"
    base = PeakSpectrumPredictor(PROTON) if proton else None
    penalty, default = (1, 0.03) if proton else (10, 0.0)
    gaps = [0.0, 0.015, 0.03, 0.05, 0.07, 0.1] if proton else [0.0, 0.1, 0.2, 0.3, 0.5]
    report = {}
    for name in (["val"] if proton else [DATASETS[0]]) + list(DATASETS[1:]):
        rows, pool = sample(name, nuc, skip, base, net)
        keys, groups, _, _, truth = zip(*rows)
        if not report:
            scores = [
                (matching_errors(predict(rows, w, gap), truth, penalty).mean(), w, gap)
                for w in np.arange(11) / 10
                for gap in gaps
            ]
            _, weight, gap = min(scores)
            spec = dict(
                nucleus=nuc,
                weight=float(weight),
                gap=gap,
                selection=name,
                components=specs,
                baseline=digest(PROTON / "model.json")
                if proton
                else digest(ROOT / "src/openmolspec/assets/carbon-folds.json"),
            )
            (DEST / (nuc + ".json")).write_text(json.dumps(spec, indent=2) + "\n")
        prev = metrics(predict(rows, 0, default), truth, penalty)
        selected = metrics(predict(rows, weight, gap), truth, penalty)
        graph = metrics(predict(rows, 1, default), truth, penalty)
        result = dict(
            pool=pool, n=len(rows), weight=weight, gap=gap, scaffolds=len(set(groups))
        )
        for i, metric in enumerate(
            ["penalized_ppm", "set_similarity", "vector_similarity"]
        ):
            gain = (selected[:, i] - prev[:, i]) * (-1 if i == 0 else 1)
            result[metric] = dict(
                base=float(prev[:, i].mean()),
                graph=float(graph[:, i].mean()),
                selected=float(selected[:, i].mean()),
                ci95=interval(gain, groups, repetitions=2000),
            )
        report[name] = result
        print(name, weight, gap, result["penalized_ppm"], flush=True)
        np.savez_compressed(
            DEST / (name + "_" + nuc + ".npz"),
            ik14=keys,
            groups=groups,
            base=prev,
            graph=graph,
            selected=selected,
        )
        (ROOT / ("results/precision_peaks_" + nuc + ".json")).write_text(
            json.dumps(report, indent=2) + "\n"
        )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    specs = json.loads((DEST / "training.json").read_text())
    assert len(specs) == 4 and all(
        digest(DEST / s["file"]) == s["sha256"] for s in specs
    )
    model = HCEnsemble(DEST, specs)
    reserved = excluded()
    for nucleus in ("1H", "13C"):
        run(nucleus, reserved.copy(), model, specs)
