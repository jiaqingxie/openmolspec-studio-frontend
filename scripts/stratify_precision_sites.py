"""Describe size strata, exclusions and paired changes, without changing the selected weights."""

import json
import pickle
import numpy as np
from rdkit import Chem, RDLogger
from scripts.cache_precision_sites import DIR, ROOT, digest


def main():
    path = ROOT.parents[1] / "data/benchmarks/NMRGym_test_balanced_dedup.pkl"
    info = json.loads((ROOT / "results/precision_sites_full.json").read_text())
    assert (
        digest(path) == info["source"]
        and digest(DIR / "ensemble.json") == info["sha256"]
    )
    with np.load(DIR / "full_metrics.npz") as f:
        keys = f["ik14"].astype(str)
        prev = f["previous"]
        sites = f["sites"]
        mask = f["screened_unique"]
    with path.open("rb") as f:
        data = pickle.load(f)
    details = []
    size = []
    repeats = []
    for i, row in enumerate(data):
        m = Chem.MolFromSmiles(row["smiles"])
        if not m:
            details.append(dict(row=i, reason="parse_error"))
            continue
        ranks = Chem.CanonicalRankAtoms(m, breakTies=False, includeChirality=True)
        env = {
            rank
            for rank, a in zip(ranks, m.GetAtoms())
            if a.GetAtomicNum() > 1 and a.GetTotalNumHs(includeNeighbors=True)
        }
        if not env:
            details.append(dict(row=i, smiles=row["smiles"], reason="no_proton_sites"))
            continue
        assert Chem.MolToInchiKey(m).split("-")[0] == keys[len(size)]
        size.append(len(env))
        labels = row["h_shift"]
        repeats.append(len(labels) != len(set(labels)))
    size = np.array(size)
    repeats = np.array(repeats)
    results = dict(sha256=info["sha256"], uncovered=details, strata={})
    assert len(size) == len(keys)
    for label, sub in [
        ("screened", mask),
        ("at_most_8", size <= 8),
        ("9_to_20", (size > 8) & (size <= 20)),
        ("over_20", size > 20),
        ("repeated_labels", repeats),
        ("no_repeated_labels", ~repeats),
    ]:
        valid = mask & sub
        gain = (prev - sites)[valid, 0]
        results["strata"][label] = dict(
            n=len(gain),
            previous=float(prev[valid, 0].mean()),
            sites=float(sites[valid, 0].mean()),
            improved=int(sum(gain > 1e-6)),
            degraded=int(sum(gain < -1e-6)),
            unchanged=int(sum(np.abs(gain) <= 1e-6)),
            median_gain_ppm=float(np.median(gain)),
            mean_count_error=[float(z[valid, 4].mean()) for z in [prev, sites]],
            mean_cosine=[float(z[valid, 3].mean()) for z in [prev, sites]],
        )
    assert sum(
        results["strata"][k]["n"] for k in ("at_most_8", "9_to_20", "over_20")
    ) == int(mask.sum())
    print(details, results["strata"]["screened"])
    (ROOT / "results/precision_sites_strata.json").write_text(
        json.dumps(results, indent=2) + "\n"
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    main()
