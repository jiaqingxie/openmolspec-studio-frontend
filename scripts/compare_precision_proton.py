"""Paired proton comparison on the prior frozen specialist panels."""

import gzip
import json

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold

from online_api.precision import REVISION, dispatch
from online_api.warm_worker import _run_peak_spectrum
from openmolspec_bench.nmr_cosine import peak_profile_cosine
from scripts.evaluate_forward_candidates import interval
from scripts.select_precision_hc import PROTON, ROOT, digest, excluded, metrics


def main():
    RDLogger.DisableLog("rdApp.*")
    prior = json.loads((ROOT / "results/nmrgym_proton_source_refit.json").read_text())
    occupied = excluded()
    report = {}
    for name, panel in prior["test"].items():
        path = (
            ROOT.parent / "runs/nmrgym-specialist/1H-source-v4" / (name + ".jsonl.gz")
        )
        assert digest(path) == panel["replay_sha256"]
        refs, groups = [], []
        models = ["v2", "v4"] + (
            ["nmrnet", "nmrnetpp"] if name == "published_980" else []
        )
        values = {k: [] for k in ["web", "precision", "nmrgym", *models]}
        with gzip.open(path, "rt") as source:
            for row in map(json.loads, source):
                key = row["connectivity"]
                if key in occupied:
                    continue
                mol = Chem.MolFromSmiles(row["smiles"])
                assert Chem.MolToInchiKey(mol).split("-")[0] == key
                occupied.add(key)
                groups.append(MurckoScaffold.MurckoScaffoldSmiles(mol=mol) or key)
                req = dict(
                    nucleus="1H",
                    model_dir=str(PROTON),
                    smiles=row["smiles"],
                    prediction_profile="precision",
                    proton_list=True,
                    prediction_revision=REVISION,
                )
                base = _run_peak_spectrum(req)
                result = dispatch("nmr.forward.1H", req, lambda _: base)
                assert result["prediction_profile"] == "precision"
                refs.append(row["reference"])
                values["nmrgym"].append(result["nmrgym"]["prediction_ppm"])
                values["web"].append(base["records"][0]["prediction_ppm"])
                values["precision"].append(result["records"][0]["prediction_ppm"])
                for k in models:
                    values[k].append(row[k])
        scores = {}
        for k, peaks in values.items():
            scores[k] = np.column_stack(
                [
                    metrics(peaks, refs, 1.0),
                    [peak_profile_cosine(a, b, 0.05) for a, b in zip(peaks, refs)],
                ]
            )
        stats = dict(
            n=len(refs),
            original_n=panel["official"]["molecules"],
            scaffolds=len(set(groups)),
            metrics={},
        )
        for i, metric in enumerate(
            ["penalized_ppm", "set_similarity", "vector_similarity", "cosine_fwhm_005"]
        ):
            stats["metrics"][metric] = {
                k: dict(
                    mean=float(a[:, i].mean()),
                    gain_ci95=interval(
                        (scores["precision"][:, i] - a[:, i]) * (-1 if i == 0 else 1),
                        groups,
                        2000,
                    ),
                )
                for k, a in scores.items()
            }
        stats["revision"] = REVISION
        stats["nmrgym_gain_ci95"] = {
            k: [
                interval(
                    (scores["nmrgym"][:, i] - a[:, i]) * (-1 if i == 0 else 1),
                    groups,
                    2000,
                )
                for i in range(4)
            ]
            for k, a in scores.items()
            if k != "nmrgym"
        }
        print(
            name,
            len(refs),
            {k: v.mean(0).round(4).tolist() for k, v in scores.items()},
            flush=True,
        )
        report[name] = stats
        (ROOT / "results/precision_proton_final_panels.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
