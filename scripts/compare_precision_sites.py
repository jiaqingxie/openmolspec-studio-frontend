"""Recheck archived external predictions and quantify paired differences on identical structures."""

import json
import gzip
import pickle
from collections import defaultdict
from openmolspec_bench.data import readonly_lmdb
import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold
from scripts.cache_precision_sites import DATA, DIR, ROOT, digest
from scripts.select_precision_sites import quality, NAMES
from scripts.evaluate_forward_candidates import interval


def reduce_archived(rows, models):
    # Match each fold's atom ordering using the original input, not a
    # round-trip through a canonical SMILES. Do not use observed peak counts.
    path = ROOT.parents[1] / "models/nmrnetpp/data_ours/nmrgym_test_H/valid.lmdb"
    molecules = {}
    with readonly_lmdb(path) as env:
        with env.begin() as tx:
            for key, blob in tx.cursor():
                row = pickle.loads(blob)
                mol = Chem.MolFromSmiles(row["smiles"])
                molecules.setdefault(Chem.MolToSmiles(mol), (mol, row))
    for name in ("nmrnet", "nmrnetpp"):
        for policy in ("same_atom", "symmetry", "resolve_ch2"):
            models[name + "_" + policy] = []
    for row in rows:
        mol, source = molecules[row["smiles"]]
        explicit = Chem.AddHs(mol)
        assert [a.GetSymbol() for a in explicit.GetAtoms()] == list(source["atoms"])
        mask = source["atoms_target_mask"]
        assert np.array_equal(
            mask, [a.GetAtomicNum() == 1 for a in explicit.GetAtoms()]
        )
        ranks = Chem.CanonicalRankAtoms(mol, breakTies=False, includeChirality=True)
        protons = [explicit.GetAtomWithIdx(int(i)) for i in np.flatnonzero(mask)]
        for name in ("nmrnet", "nmrnetpp"):
            assert len(protons) == len(row[name])
            site = defaultdict(list)
            for h, value in zip(protons, row[name]):
                assert h.GetDegree() == 1
                atom = h.GetNeighbors()[0].GetIdx()
                assert atom < len(ranks)
                site[atom].append(value)
            grouped = defaultdict(list)
            for atom, values in site.items():
                grouped[ranks[atom]].append(values)
            models[name + "_same_atom"].append([np.mean(v) for v in site.values()])
            models[name + "_symmetry"].append([np.mean(v) for v in grouped.values()])
            resolved = []
            for group in grouped.values():
                a = np.sort(np.array(group), axis=1)
                if a.shape[1] == 2:
                    resolved.extend(a.mean(0))
                else:
                    resolved.append(a.mean())
            models[name + "_resolve_ch2"].append(resolved)
    return digest(path)


def main():
    source = DATA.parent / "1H-source-v4/published_980.jsonl.gz"
    results = ROOT / "results"
    receipt = json.loads((results / "precision_sites_replay.json").read_text())
    assert digest(DIR / "ensemble.json") == receipt["sha256"]
    reference = json.loads((results / "nmrgym_proton_source_refit.json").read_text())[
        "test"
    ]["published_980"]
    assert digest(source) == reference["replay_sha256"]
    with gzip.open(source, "rt") as f:
        rows = list(map(json.loads, f))
    with gzip.open(DIR / "published_980-predictions.jsonl.gz", "rt") as f:
        ours = list(map(json.loads, f))
    assert len(ours) == len(rows) == 980
    assert all(
        r["connectivity"] == p["key"] and r["smiles"] == p["smiles"]
        for r, p in zip(rows, ours)
    )
    groups = [
        MurckoScaffold.MurckoScaffoldSmiles(mol=Chem.MolFromSmiles(p["smiles"]))
        or p["key"]
        for p in ours
    ]
    truth = [r["reference"] for r in rows]
    models = {"sites": [r["sites"] for r in ours]}
    for name in ("nmrnet", "nmrnetpp"):
        models[name] = [r[name] for r in rows]
    input_sha = reduce_archived(rows, models)
    data = {name: quality(p, truth) for name, p in models.items()}
    out = dict(
        n=len(ours),
        reference=digest(source),
        model_input=input_sha,
        sha256=receipt["sha256"],
        observed=float(np.mean(list(map(len, truth)))),
        models={},
    )
    for name, v in data.items():
        expected = dict(zip(NAMES, v.mean(0).tolist()))
        if name in receipt["panels"]["published_980"]["scores"]:
            stored = receipt["panels"]["published_980"]["scores"][name]
            np.testing.assert_allclose(
                v.mean(0), [stored[k] for k in NAMES], atol=1e-10
            )
        coverage = [
            min(len(p), len(t)) / max(len(p), len(t))
            for p, t in zip(models[name], truth)
        ]
        out["models"][name] = dict(
            metrics=expected, mean_matched_fraction=float(np.mean(coverage))
        )
        if name != "sites":
            delta = data["sites"] - v
            out["models"][name]["sites_gain_ci95"] = {
                key: interval(delta[:, j] * (-1 if j in (0, 4) else 1), groups, 2000)
                for j, key in enumerate(NAMES[:-1])
            }
    (results / "precision_sites_external.json").write_text(
        json.dumps(out, indent=2) + "\n"
    )
    print(
        {
            k: (v["mean_matched_fraction"], v["metrics"]["penalized_ppm"])
            for k, v in out["models"].items()
        }
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    main()
