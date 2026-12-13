"""Freeze count and position mixtures before running a new NMRGym transfer check."""

import gzip
import hashlib
import json
import pickle
from collections import Counter

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold

from online_api.proton_ensemble import ProtonEnsemble
from openmolspec.nmrgym_proton import resample
from openmolspec_bench.nmr_cosine import peak_profile_cosine
from openmolspec_bench.peak_evaluation import matching_errors
from scripts.evaluate_forward_candidates import interval
from scripts.fit_proton_positions import DATA, DIR, ROOT, V4, digest
from scripts.select_precision_hc import excluded, metrics


def select():
    spec = json.loads((DIR / "training.json").read_text())
    assert digest(V4 / "model.json") == spec["base"]
    assert all(digest(DIR / c["file"]) == c["sha256"] for c in spec["components"])
    model = ProtonEnsemble(DIR, V4, spec)
    keys = np.load(DATA / "val-keys.npy").astype(str)
    x = np.load(DATA / "val-x.npy")
    sites = np.load(DATA / "val-counts.npy")[:, 0]
    labels = {k: ref for k, s, ref in map(json.loads, (DATA / "val.jsonl").open())}
    truth = [labels[k] for k in keys]
    a, b, c, d = model.outputs(x, sites)
    trials = []
    for w in np.arange(6) / 5:
        for q in np.arange(6) / 5:
            rows = [
                resample(v, int(n))
                for v, n in zip((1 - w) * a + w * c, np.rint((1 - q) * b + q * d))
            ]
            trials.append((float(matching_errors(rows, truth, 1.0).mean()), w, q))
    error, w, q = min(trials)
    spec.update(
        positions=w,
        counts=q,
        n_val=len(keys),
        val_before_library=error,
        anchor_before_library=trials[0][0],
    )
    print("validation", spec, flush=True)
    (DIR / "ensemble.json").write_text(json.dumps(spec, indent=2) + "\n")
    return model


def fresh():
    used = excluded()
    for role in ("train", "val"):
        with (DATA / (role + ".jsonl")).open() as f:
            used.update(row[0] for row in map(json.loads, f))
    for panel in ("published_980", "additional_1000"):
        with gzip.open(V4 / (panel + ".jsonl.gz"), "rt") as f:
            used.update(r["connectivity"] for r in map(json.loads, f))
    with (ROOT.parent / "data/align_eval/nmrgym_test/test.jsonl").open() as f:
        for row in map(json.loads, f):
            m = Chem.MolFromSmiles(row["smiles"])
            if m:
                used.add(Chem.MolToInchiKey(m).split("-")[0])
    path = ROOT.parents[1] / "data/benchmarks/NMRGym_test_balanced_dedup.pkl"
    assert (
        digest(path)
        == json.loads((DATA / "split.json").read_text())["sources"]["official_test"]
    )
    with path.open("rb") as f:
        source = pickle.load(f)
    out = []
    counts = Counter()
    for row in source:
        mol = Chem.MolFromSmiles(row["smiles"])
        if not mol or not any(
            a.GetAtomicNum() > 1 and a.GetTotalNumHs(includeNeighbors=True)
            for a in mol.GetAtoms()
        ):
            counts["invalid_or_no_sites"] += 1
            continue
        key = Chem.MolToInchiKey(mol).split("-")[0]
        if key in used:
            counts["previous_or_duplicate"] += 1
            continue
        if not key or not len(row["h_shift"]) or not np.isfinite(row["h_shift"]).all():
            counts["missing"] += 1
            continue
        used.add(key)
        out.append((key, row["smiles"], row["h_shift"]))
    out.sort(
        key=lambda r: hashlib.sha256(("fresh-proton-467:" + r[0]).encode()).digest()
    )
    return out, dict(counts)


def main():
    RDLogger.DisableLog("rdApp.*")
    model = select()
    data, excluded_counts = fresh()
    print("eligible", len(data), excluded_counts, flush=True)
    keys, smiles, truth = zip(*data[:1500])
    groups = []
    old, new = [], []
    for i, smi in enumerate(smiles):
        mol = Chem.MolFromSmiles(smi)
        groups.append(MurckoScaffold.MurckoScaffoldSmiles(mol=mol) or keys[i])
        old.append(model.base.predict(smi)["prediction_ppm"])
        new.append(model.predict(smi))
        if i % 250 == 0:
            print("test", i, flush=True)

    def calculate(values):
        return np.column_stack(
            [
                metrics(values, truth, 1.0),
                [peak_profile_cosine(a, b, 0.05) for a, b in zip(values, truth)],
            ]
        )

    a, b = calculate(old), calculate(new)
    stats = dict(
        n=len(keys),
        eligible=len(data),
        excluded=excluded_counts,
        groups=len(set(groups)),
        sha256=digest(DIR / "ensemble.json"),
    )
    for i, name in enumerate(
        ["penalized_ppm", "set_similarity", "vector_similarity", "cosine_fwhm_005"]
    ):
        stats[name] = dict(
            previous=a[:, i].mean(),
            selected=b[:, i].mean(),
            gain_ci95=interval((b[:, i] - a[:, i]) * (-1 if i == 0 else 1), groups),
        )
    print(stats, flush=True)
    np.savez_compressed(
        DIR / "fresh.npz", groups=groups, ik14=keys, previous=a, selected=b
    )
    (ROOT / "results/precision_proton_fresh.json").write_text(
        json.dumps(stats, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
