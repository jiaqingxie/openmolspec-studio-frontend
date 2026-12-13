"""Re-evaluate a GLACIER / ICEBERG blend on the original confirmation partition."""
from __future__ import annotations

import gzip
import hashlib
import json

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold

from openmolspec_bench.ms import apply_released_profile, released_profile, spectrum_metrics
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import ROOT, OUT, digest

CACHE = ROOT / ".runtime/forward-tuning"
MODELS = ("glacier", "iceberg")


def load(model, split):
    folder = CACHE / ("ms" if split=="val" else "ms-confirmation")
    plan = json.loads((CACHE / f"ms-confirmation/{model}-plan.json").read_text())
    path = folder / f"{model}-{split}.jsonl.gz"
    meta = json.loads(path.with_suffix(".manifest.json").read_text())
    if digest(path) != meta["output_sha256"] or plan["checkpoints"] != meta["checkpoints"]:
        raise ValueError("Checkpoint or prediction hash mismatch")
    profile = released_profile(model, meta["checkpoints"])
    if not profile:
        raise ValueError("Missing released calibration")
    rows = {}
    excluded = set(plan["excluded_original_test"])
    with gzip.open(path, "rt") as src:
        for row in map(json.loads, src):
            if row["status"] != "passed" or row["spec_id"] in excluded:
                continue
            key = row["key"]
            if key in rows:
                raise ValueError("Duplicated connectivity")
            peaks, _ = apply_released_profile(row.pop("predicted_peaks"), row, profile, row["heavy_atoms"])
            rows[key] = row, np.asarray(peaks)
    if split == "test":
        report = json.loads((ROOT / f"results/forward_confirmation_{model}.json").read_text())
        if hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest() != report["audited_ids_sha256"]:
            raise ValueError("Different confirmation identities")
    elif set(rows) != set(plan["validation_identities"]):
        raise ValueError("Different validation identities")
    return rows


def mass_bins(peaks):
    return np.floor(peaks[:, 0]*(149999/1500)).astype(int)+1


def blend(glacier, iceberg, glacier_weight):
    # Use one actual predicted m/z per bin and combine normalized intensities.
    joined = np.vstack([glacier, iceberg])
    bins, idx = np.unique(mass_bins(joined), return_inverse=True)
    parts = [p[:, 1]/max(1.e-12, np.linalg.norm(p[:, 1])) for p in (glacier, iceberg)]
    value = np.concatenate([glacier_weight*parts[0], (1-glacier_weight)*parts[1]])
    intensity = np.bincount(idx, weights=value, minlength=len(bins))
    order = np.lexsort((-value, idx))
    winners = order[np.unique(idx[order], return_index=True)[1]]
    keep = np.argsort(-intensity, kind="stable")[:100]
    keep = keep[intensity[keep]>0]
    return np.column_stack([joined[winners[keep], 0], intensity[keep]])


def evaluate(split, weights):
    left, right = (load(name, split) for name in MODELS)
    if set(left) != set(right):
        raise ValueError("Coverage mismatch")
    output, groups = [], []
    for key in sorted(left):
        row, a = left[key]
        other, b = right[key]
        for field in ("spec_id", "precursor_mz", "collision_energy", "instrument", "adduct", "reference_peaks"):
            if row[field] != other[field]:
                raise ValueError(f"Unmatched acquisition {key} {field}")
        reference = row["reference_peaks"]
        groups.append(MurckoScaffold.MurckoScaffoldSmiles(mol=Chem.MolFromSmiles(row["smiles"])) or key)
        values = []
        for w in weights:
            peaks = a if w==1 else b if w==0 else blend(a, b, w)
            score = spectrum_metrics(peaks, reference)
            values.append([score["cosine_similarity"], score["entropy_similarity"]])
        output.append(values)
    return np.asarray(output), set(left), np.asarray(groups)


def main():
    RDLogger.DisableLog("rdApp.*")
    grid = np.linspace(0, 1, 11)
    val, seen, vg = evaluate("val", grid)
    choice = int(val[:, :, 0].mean(axis=0).argmax())
    weight = float(grid[choice])
    result = dict(n_val=len(val), glacier_weight=weight, val_curve=val[:, :, 0].mean(0).tolist())
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ms_blend.json").write_text(json.dumps(result)+"\n")
    print(result, flush=True)
    test, keys, groups = evaluate("test", [1., 0., weight])
    if keys & seen:
        raise ValueError("Validation/test leakage")
    result.update(n_test=len(test), n_scaffolds=len(set(groups)), n_shared_scaffolds=len(set(vg)&set(groups)),
                  fraction_improved=float((test[:, 2, 0] > test[:, 0, 0]).mean()))
    distinct = ~np.isin(groups, vg)
    result["disjoint_from_validation"] = dict(n_test=int(distinct.sum()))
    for i, name in enumerate(("cosine_similarity", "entropy_similarity")):
        values = test[:, :, i]
        diff = values[:, 2]-values[:, 0]
        result[name] = dict(zip((*MODELS, "candidate"), values.mean(0).tolist()),
                            gain_vs_glacier=float(diff.mean()), ci95=interval(diff, groups))
        result["disjoint_from_validation"][name] = dict(
            zip((*MODELS, "candidate"), values[distinct].mean(0).tolist()),
            gain_vs_glacier=float(diff[distinct].mean()), ci95=interval(diff[distinct], groups[distinct]))
        for model in MODELS:
            report = json.loads((ROOT / f"results/forward_confirmation_{model}.json").read_text())
            np.testing.assert_allclose(result[name][model], report["candidate"][name], atol=1e-6)
    print(result, flush=True)
    np.savez_compressed(OUT / "ms_blend_paired.npz", scores=test, groups=groups, keys=sorted(keys))
    (ROOT / "results/ms_blend_20261213.json").write_text(json.dumps(result, indent=2)+"\n")


if __name__ == "__main__":
    main()
