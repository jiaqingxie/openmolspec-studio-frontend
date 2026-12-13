"""Recompute all scores from the compressed raw outputs, without keeping networks in RAM."""

import json
import gzip
import pickle
import time
from collections import Counter
import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold
from scripts.cache_precision_sites import DIR, DATA, ROOT, digest
from scripts.select_precision_sites import quality, NAMES
from scripts.evaluate_forward_candidates import interval
from scripts.train_hc_peak_learning import read_rows


def excluded():
    root = ROOT / ".runtime/forward-tuning"
    path = root / "hc-assigned.jsonl.gz"
    assert (
        digest(path)
        == json.loads(path.with_suffix(".manifest.json").read_text())["output_sha256"]
    )
    with gzip.open(path, "rt") as f:
        keys = {row[0] for row in map(json.loads, f)}
    path = root / "hc-peak-learning/train.pkl.gz"
    assert (
        digest(path)
        == json.loads((path.parent / "manifest.json").read_text())["files"]["train"]
    )
    keys.update(row[0] for row in read_rows(path))
    return keys


def block(matrices, groups, mask):
    u, v = (z[mask] for z in matrices)
    group = groups[mask]
    gain = v - u
    return dict(
        n=len(group),
        scaffolds=len(set(group)),
        scores={
            name: dict(zip(NAMES, values.mean(0).tolist()))
            for name, values in zip(("previous", "sites"), (u, v))
        },
        gain_ci95={
            k: interval(gain[:, j] * (-1 if j in (0, 4) else 1), group, 2000)
            for j, k in enumerate(NAMES[:-1])
        },
    )


def score():
    spec = json.loads((DIR / "ensemble.json").read_text())
    assert (
        digest(DIR / "ensemble.json")
        == json.loads((ROOT / "results/precision_sites_fresh.json").read_text())[
            "sha256"
        ]
    )
    path = ROOT.parents[1] / "data/benchmarks/NMRGym_test_balanced_dedup.pkl"
    expected = json.loads((DATA / "split.json").read_text())["sources"]["official_test"]
    assert digest(path) == expected
    trained = set(np.load(DIR / "train.npz")["keys"].astype(str))
    val = set(np.load(DIR / "val.npz")["keys"].astype(str))
    occupied = excluded()
    excluded_counts = Counter()
    keys, groups, truth, previous_preds, new_preds = [], [], [], [], []
    with path.open("rb") as f:
        data = pickle.load(f)
    assert len(data) == 27054
    print("ready", len(data), time.ctime(), flush=True)
    file = DIR / "full-predictions.jsonl.gz"
    with gzip.open(file, "rt") as f:
        serialized = map(json.loads, f)
        for i in range(0, len(data), 160):
            for row in data[i : i + 160]:
                mol = Chem.MolFromSmiles(row["smiles"])
                if not mol or not any(
                    a.GetAtomicNum() > 1 and a.GetTotalNumHs(includeNeighbors=True)
                    for a in mol.GetAtoms()
                ):
                    excluded_counts["invalid_or_no_sites"] += 1
                    continue
                key = Chem.MolToInchiKey(mol).split("-")[0]
                if (
                    not key
                    or not len(row["h_shift"])
                    or not np.isfinite(row["h_shift"]).all()
                ):
                    excluded_counts["missing"] += 1
                    continue
                k, old, new = next(serialized)
                assert (
                    key == k
                    and len(old) > 0
                    and len(new) > 0
                    and np.isfinite(old).all()
                    and np.isfinite(new).all()
                )
                previous_preds.append(np.asarray(old))
                new_preds.append(np.asarray(new))
                keys.append(key)
                truth.append(np.array(row["h_shift"], float))
                groups.append(MurckoScaffold.MurckoScaffoldSmiles(mol=mol) or key)
            if i % 4800 == 0:
                print("checked", i, time.ctime(), flush=True)
        assert next(serialized, None) is None
    size = len(data)
    del data
    assert len(keys) + sum(excluded_counts.values()) == size
    assert len(keys) == len(previous_preds) == len(new_preds)
    matrices = (quality(previous_preds, truth), quality(new_preds, truth))
    groups = np.array(groups)
    skip = trained | val | occupied
    seen = set()
    keep = []
    for k in keys:
        keep.append(k not in skip and k not in seen)
        seen.add(k)
    masks = {"all_scored": np.ones(len(keys), bool), "screened_unique": np.array(keep)}
    stats = dict(
        source=expected,
        predictions_sha256=digest(file),
        rows=size,
        coverage=len(keys) / size,
        excluded=dict(excluded_counts),
        previous=spec["previous"],
        sha256=digest(DIR / "ensemble.json"),
        training_overlap=sum(k in trained for k in keys),
        validation_overlap=sum(k in val for k in keys),
        known_backbone_or_reserved_overlap=sum(k in occupied for k in keys),
        duplicates=len(keys) - len(seen),
        stats={name: block(matrices, groups, mask) for name, mask in masks.items()},
    )
    for name, mask in masks.items():
        stats["stats"][name]["observed_count"] = float(
            np.mean(np.array(list(map(len, truth)))[mask])
        )
        stats["stats"][name]["anomalies_over_50ppm"] = sum(
            int(np.any(abs(v) > 50)) for v, ok in zip(truth, mask) if ok
        )
    np.savez_compressed(
        DIR / "full_metrics.npz",
        ik14=keys,
        previous=matrices[0],
        sites=matrices[1],
        **masks,
    )
    out = ROOT / "results/precision_sites_full.json"
    out.write_text(json.dumps(stats, indent=2) + "\n")
    print("finished", out, len(keys), sum(keep), time.ctime(), flush=True)


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    score()
