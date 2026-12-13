"""Compare web 13C peaks with the frozen five-fold NMRNet++ benchmark predictions."""
from __future__ import annotations

import json
import pickle
from types import SimpleNamespace

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold

from online_api.warm_worker import _run_peak_spectrum
from openmolspec_bench.data import readonly_lmdb
from openmolspec_bench.peak_evaluation import matching_errors
from openmolspec_bench.runner import read_prediction_folds
from scripts.compare_assigned_hc import DATASETS, reference
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import ROOT, OUT, digest

ASSIGNED = ROOT.parent / "runs/forward-tuning/13C-assigned"
MODELS = ROOT.parents[1] / "models/nmrnetpp"


def evaluate(name, occupied, prior):
    args = SimpleNamespace(nucleus="13C", external=ROOT.parent / "data/align_eval")
    refs = reference(args, name)
    folder = MODELS / "results" / (name+"_C")
    files = sorted(folder.glob("cv_seed_42_fold_*/*.out.pkl"))
    if len(files) != 5:
        raise ValueError("Missing NMRNet++ folds")
    folds = read_prediction_folds(files)
    with readonly_lmdb(MODELS / "data_ours" / (name+"_C") / "valid.lmdb") as env:
        with env.begin() as tx:
            smiles = [pickle.loads(v)["smiles"] for _, v in tx.cursor()]
    old, new, y, groups, ids = [], [], [], [], []
    for i in sorted(set.intersection(*map(set, folds))):
        smi = smiles[i]
        mol = Chem.MolFromSmiles(smi)
        canon = Chem.MolToSmiles(mol)
        key = Chem.MolToInchiKey(mol).split("-")[0]
        if key in occupied or canon not in refs:
            continue
        result = _run_peak_spectrum(dict(model_dir=str(ASSIGNED), nucleus="13C", smiles=smi))
        carbons = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() == 6]
        raw = np.stack([f[i] for f in folds])
        if raw.shape != (5, len(carbons)):
            raise ValueError("Carbon atom mismatch")
        atom = dict(zip(carbons, raw.mean(axis=0)))
        ranks = Chem.CanonicalRankAtoms(mol, breakTies=False, includeChirality=True)
        sites = {}
        for idx in carbons:
            sites.setdefault(ranks[idx], []).append(atom[idx])
        if result["model"] != "assigned_shifts":
            raise ValueError("Unexpected web predictor")
        old.append(result["records"][0]["prediction_ppm"])
        new.append(sorted(float(np.mean(values)) for values in sites.values()))
        y.append(refs[canon])
        occupied.add(key)
        ids.append(key)
        groups.append(MurckoScaffold.MurckoScaffoldSmiles(mol=mol) or key)
    web = matching_errors(old, y, 10)
    archived = matching_errors(new, y, 10)
    expected = prior["datasets"][name]
    if len(y) != expected["molecules"]:
        raise ValueError(f"Different sample for {name}")
    np.testing.assert_allclose(archived.mean(), expected["candidate"]["count_penalized_error_ppm"], atol=1.e-5)
    np.savez_compressed(OUT / (name+"_carbon.npz"), web=web, folds=archived, groups=groups, ik14=ids)
    return dict(n=len(y), n_scaffolds=len(set(groups)), web=float(web.mean()),
                five_folds=float(archived.mean()), gain=float((web-archived).mean()),
                ci95=interval(web-archived, groups), fraction_improved=float(np.mean(web>archived)),
                fold_hashes=[digest(path) for path in files])


def main():
    RDLogger.DisableLog("rdApp.*")
    prior = json.loads((ROOT / "results/forward_carbon_folds.json").read_text())
    if prior["selected_setting"] != [5, 0, 0]:
        raise ValueError("Benchmark setting changed")
    OUT.mkdir(parents=True, exist_ok=True)
    occupied = set()
    result = dict(web_model=digest(ASSIGNED / "model.json"), selection=DATASETS[0], penalty_ppm=10)
    for name in DATASETS:
        result[name] = stats = evaluate(name, occupied, prior)
        print(name, {k:v for k,v in stats.items() if k != "fold_hashes"}, flush=True)
    (ROOT / "results/web_carbon_20261213.json").write_text(json.dumps(result, indent=2)+"\n")


if __name__ == "__main__":
    main()
