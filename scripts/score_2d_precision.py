"""Match reported experimental HMBC coordinates against actual served lists."""

import hashlib
import json
from collections import Counter

import numpy as np
import torch
from rdkit import Chem, RDLogger
from scipy.optimize import linear_sum_assignment

from online_api import v7_tasks as web
from online_api.hc_ensemble import HCEnsemble
from online_api.hmbc_ensemble import coordinates, revise
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import DATA, ROOT, digest
from scripts.train_2d_precision import FOLDER, reference_keys


def scores(peaks, observed):
    if not peaks:
        return 1.0, 0.0

    def array(p):
        return np.array([[v["h_ppm"], v["c_ppm"]] for v in p])

    a, b = array(peaks), array(observed)
    offsets = np.abs(a[:, None] - b[None, :])
    # Fixed scales, a unit penalty per missed or extra peak.
    d = np.linalg.norm(offsets / [1.0, 10.0], axis=2).clip(max=2)
    i, j = linear_sum_assignment(d)
    error = (d[i, j].sum() + abs(len(a) - len(b))) / max(len(a), len(b))
    misses = (offsets > [0.3, 3.0]).any(axis=2)
    i, j = linear_sum_assignment(misses)
    return error, 2 * (~misses[i, j]).sum() / (len(a) + len(b))


def records():
    rows = list(map(json.loads, (DATA / "public_bmrb_2d.jsonl").open()))
    # Guard against duplicate spectra, stereochemical aliases and repeated scaffolds.
    test_keys = {r["ik14"] for r in rows if r["split"] == "test"}
    scaffolds = {r["scaffold"] for r in rows if r["split"] == "test"}
    seen = set()
    for r in sorted(rows, key=lambda r: r["split"] != "test"):
        key = r["ik14"]
        if not r["exp_hmbc"] or key in seen:
            continue
        if r["split"] != "test" and (key in test_keys or r["scaffold"] in scaffolds):
            continue
        m = Chem.MolFromSmiles(r["smiles"])
        if not m or Chem.MolToInchiKey(m).split("-")[0] != key:
            continue
        seen.add(key)
        yield r


def evaluate():
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    config = json.loads((FOLDER / "training.json").read_text())
    excluded = reference_keys()
    assert (
        config["excluded_sha256"]
        == hashlib.sha256("\n".join(sorted(excluded)).encode()).hexdigest()
    )
    assert len(config["components"]) == 3 and all(
        digest(FOLDER / c["file"]) == c["sha256"] for c in config["components"]
    )
    model = HCEnsemble(FOLDER, config["components"])
    rows = list(records())
    print(Counter(r["split"] for r in rows), flush=True)
    summary = {}
    for split in ("calibration", "test"):
        data = [r for r in rows if (r["split"] == "test") == (split == "test")]
        groups = np.array([r["scaffold"] for r in data])
        weights = (
            np.linspace(0, 1, 11) if split == "calibration" else [0.0, config["weight"]]
        )
        trial = []
        for r in data:
            assert r["ik14"] in excluded
            base = web._task_hmbc_forward(r)
            atom = coordinates(r["smiles"], model) if base["peaks"] else {}
            trial.append(
                [
                    scores(revise(base, atom, float(w))["peaks"], r["exp_hmbc"])
                    for w in weights
                ]
            )
        matrix = np.array(trial)
        idx = int(matrix[:, :, 0].mean(0).argmin()) if split == "calibration" else 1
        if split == "calibration":
            config.update(
                weight=float(weights[idx]),
                base=digest(web.CPU_CKPT_DIR / "mindspec_2d_hmbc_cosy_gnn.pt"),
            )
            (FOLDER / "ensemble.json").write_text(json.dumps(config, indent=2) + "\n")
        report = dict(
            n=len(data), n_scaffolds=len(set(groups)), weight=config["weight"]
        )
        for k, name in enumerate(["normalized_error", "f1"]):
            a, b = matrix[:, 0, k], matrix[:, idx, k]
            report[name] = dict(
                web=a.mean(),
                selected=b.mean(),
                ci95=interval((b - a) * (1 if k else -1), groups),
            )
        print(split, report, flush=True)
        summary[split] = report
    (ROOT / "results/precision_hmbc.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )


if __name__ == "__main__":
    evaluate()
