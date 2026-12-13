"""Check whether the frozen unassigned NMRGym specialist transfers to two external collections."""

import json
import time
import numpy as np
from rdkit import RDLogger, Chem
from rdkit.Chem.Scaffolds import MurckoScaffold
import torch
from online_api.hc_ensemble import HCEnsemble
from openmolspec.assigned_shifts import (
    PeakSpectrumPredictor,
    combine_sites,
    merge_peaks,
)
from scripts.cache_precision_sites import ROOT, DIR, GRAPH, digest, DATA
from scripts.full_precision_sites import batch
from scripts.fast_precision_sites import accelerate
from scripts.select_precision_sites import previous, quality, NAMES, read_models
from scripts.select_precision_hc import excluded, examples, order, PROTON
from scripts.evaluate_forward_candidates import interval


def main():
    spec = json.loads((DIR / "ensemble.json").read_text())
    manifest = json.loads((ROOT / "online_api/precision_models.json").read_text())
    assert digest(DIR / "ensemble.json") == manifest["proton_sites"]
    assert digest(GRAPH / "1H.json") == spec["graph"] == manifest["hc"]["1H"]
    graph = json.loads((GRAPH / "1H.json").read_text())
    assert all(digest(GRAPH / c["file"]) == c["sha256"] for c in graph["components"])
    assert all(digest(DIR / c["file"]) == c["sha256"] for c in spec["components"])
    assert digest(PROTON / "model.json") == graph["baseline"]
    hc = HCEnsemble(GRAPH, graph["components"])
    default = PeakSpectrumPredictor(PROTON)
    old = previous()
    accelerate(old)
    fitted = read_models(DIR, spec)
    split = json.loads((DATA / "split.json").read_text())
    skip = excluded()
    for role in ("train", "val"):
        skip.update(np.load(DIR / (role + ".npz"))["keys"].astype(str))
    for name in ("nmrspec_test", "nmrexp_exp_10k", "nmrgym_test", "val"):
        skip.update(np.load(GRAPH / (name + "_1H.npz"))["ik14"].astype(str))
    with np.load(DIR / "full_metrics.npz") as full:
        skip.update(full["ik14"].astype(str))
    result = dict(
        sha256=manifest["proton_sites"], ordinary=manifest["hc"]["1H"], corpora={}
    )
    for name in ("nmrspec_test", "nmrexp_exp_10k"):
        source = ROOT.parent / "data/align_eval" / name / "test.jsonl"
        assert digest(source) == split["sources"][name]
        eligible = sorted(examples(name, "1H", skip), key=lambda item: order(item[0]))
        rows = eligible[:1200]
        print(name, len(eligible), len(rows), time.ctime(), flush=True)
        assert len(rows) == 1200
        keys, smiles, truth, _ = zip(*rows)
        results = {"ordinary": [], "previous": [], "sites": []}
        groups = []
        for i in range(0, len(rows), 100):
            cases = []
            for key, smi, ref, _ in rows[i : i + 100]:
                mol = Chem.MolFromSmiles(smi)
                cases.append((key, mol, ref))
                groups.append(MurckoScaffold.MurckoScaffoldSmiles(mol=mol) or key)
                sites = combine_sites(
                    default.predict(smi)["sites"],
                    hc.predict(smi, "1H"),
                    graph["weight"],
                )
                results["ordinary"].append(
                    [r["shift_ppm"] for r in merge_peaks(sites, graph["gap"])]
                )
            p, q = batch(cases, old, hc, spec, fitted)
            results["previous"].extend(p)
            results["sites"].extend(q)
        matrices = {k: quality(v, truth) for k, v in results.items()}
        report = dict(
            n=len(rows),
            pool=len(eligible),
            scaffolds=len(set(groups)),
            source=digest(source),
            target_count=float(np.mean(list(map(len, truth)))),
            scores={},
        )
        for k, v in matrices.items():
            report["scores"][k] = dict(zip(NAMES, v.mean(0).tolist()))
            if k != "sites":
                gain = matrices["sites"] - v
                report["sites_gain_vs_" + k] = {
                    metric: interval(
                        (gain[:, j] * (-1 if j in (0, 4) else 1)), groups, 2000
                    )
                    for j, metric in enumerate(NAMES[:-1])
                }
        print(name, report["scores"], time.ctime(), flush=True)
        result["corpora"][name] = report
        np.savez_compressed(
            DIR / (name + "-transfer.npz"), ik14=keys, groups=groups, **matrices
        )
    (ROOT / "results/precision_sites_transfer.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
