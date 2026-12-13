"""Check the model selector and shared chemistry between quantum datasets."""

import json
from collections import Counter

import numpy as np
from rdkit import Chem
from scipy import sparse

from scripts.forward_benchmark_data import ROOT
from scripts.precision_data import WORK
from scripts.quantum_data import DEST, read_qm9s


def main():
    data = {k: np.load(DEST / (k + ".npz")) for k in ["qm9s", "chembl"]}
    report = {}
    for name, ds in data.items():
        smi, part = ds["smiles"], ds["split"]
        test = np.flatnonzero(part == "test")
        if name == "chembl":
            test = test[np.argsort(ds["ik14"][test])[:5000]]
        heavy = sparse.load_npz(DEST / (name + "_x.npz"))[:, 2058].toarray().flatten()
        elements = Counter(
            a.GetSymbol()
            for i in test
            for a in Chem.MolFromSmiles(str(smi[i])).GetAtoms()
        )
        report[name] = dict(
            test_n=len(test),
            min_heavy=float(heavy[test].min()),
            max_heavy=float(heavy[test].max()),
            elements=elements,
            small=int(np.sum(heavy[test] <= 9)),
        )
    report["overlap_by_connectivity"] = len(
        set(data["qm9s"]["ik14"]) & set(data["chembl"]["ik14"])
    )
    old = np.load(WORK / "qm9s_reference.npz")
    # Recover the other conformer of the one ambiguous reference from its recorded stride.
    ds = data["qm9s"]
    indices = np.where(
        (~ds["exact"]) & (ds["reference"]) & (ds["split"] != "excluded")
    )[0]
    discrep = []
    lookup = {s: i for i, s in enumerate(old["smiles"])}
    for i in indices:
        smi = ds["smiles"][i]
        if smi not in lookup:
            continue
        row = lookup[smi]
        for raw in range(max(row * 6 - 12, 1), row * 6 + 80):
            if raw % 6 != 1:
                continue
            obs = read_qm9s(str(raw).zfill(6))
            if obs and np.allclose(
                obs[-1], old["spectra"][row], rtol=1.0e-4, atol=1.0e-6
            ):
                discrep.append(
                    dict(
                        smiles=smi,
                        retained=ds["id"][i],
                        original=str(raw).zfill(6),
                        split=ds["split"][i],
                        same_smiles=Chem.MolToSmiles(Chem.MolFromSmiles(obs[0])) == smi,
                    )
                )
                break
    report["spectrum_discrepancy"] = discrep
    print(report, flush=True)
    (ROOT / "results/precision_quantum_domains.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
